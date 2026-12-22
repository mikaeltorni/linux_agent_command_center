"""scripts/session_prompt_history.py — popup_run slice.
"""
from __future__ import annotations
import sys




#: Maximum share of the screen (monitor work area) that the history popup may
#: cover. The popup is sized at this share of the focused window but hard-capped
#: at this share of the screen, so it never takes more than 3/4 of the screen;
#: taller content scrolls behind the always-visible right-edge scrollbar.
POPUP_SCREEN_SHARE = 0.75


def _screen_cap(screen_rect) -> tuple[int, int]:
    """Compute the hard maximum popup size from one monitor work area.

    Parameters: screen_rect - monitor work area exposing width and height.
    Returns: (max_width, max_height) at POPUP_SCREEN_SHARE of the work area.
    """
    print(f"screen_rect={screen_rect}")
    result = (
        max(1, int(screen_rect.width * POPUP_SCREEN_SHARE)),
        max(1, int(screen_rect.height * POPUP_SCREEN_SHARE)),
    )
    print(result)
    return result


def _popup_geometry(rect, screen_rect) -> tuple[int, int, int, int]:
    """Compute the popup size and top-left corner inside one reference rect.

    Parameters: rect - focused window frame extents exposing x, y, width, and height; screen_rect - monitor work area whose POPUP_SCREEN_SHARE share is the hard size cap.
    Returns: (width, height, popup_x, popup_y) at POPUP_SCREEN_SHARE of the rect, capped at POPUP_SCREEN_SHARE of screen_rect, centered within the rect.
    """
    print(f"rect={rect} screen_rect={screen_rect}")
    max_width, max_height = _screen_cap(screen_rect)
    width = min(max(1, int(rect.width * POPUP_SCREEN_SHARE)), max_width)
    height = min(max(1, int(rect.height * POPUP_SCREEN_SHARE)), max_height)
    popup_x = rect.x + (rect.width - width) // 2
    popup_y = rect.y + (rect.height - height) // 2
    result = (width, height, popup_x, popup_y)
    print(result)
    return result


def _run_history_popup(
    title: str, body: str, message_starts: list[int],
    images: list[tuple[int, list[str]]] | None = None,
) -> int:
    """Show conversation with live line counts and message navigation.

    Thin wrapper delegating to __run_history_popup_impl.
    Parameters: title, body, message_starts; images - insertion offsets and picture paths.
    Returns: the __run_history_popup_impl result.
    """
    print(f"title={title}, body={body}, message_starts={message_starts}", file=sys.stderr)
    _result = __run_history_popup_impl(title, body, message_starts, images or [])
    print(_result, file=sys.stderr)
    return _result

def __run_history_popup_impl(
    title: str, body: str, message_starts: list[int], images: list[tuple[int, list[str]]],
) -> int:
    """Show conversation with live line counts and message navigation.

    Parameters: title - popup title; body - formatted conversation; message_starts - offsets of each conversation entry;
        images - insertion offsets and picture paths.
    Returns: normalized GTK dismissal status.
    """
    print(f"title={title} body={body} message_starts={message_starts}")
    import gi

    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, Gtk, Pango

    dialog = Gtk.Dialog(title=title, flags=Gtk.DialogFlags.MODAL)
    display = Gdk.Display.get_default()
    active_window = Gdk.Screen.get_default().get_active_window()
    rect = active_window.get_frame_extents() if active_window is not None else None
    monitor = display.get_monitor_at_window(active_window) if active_window is not None else None
    screen_rect = monitor.get_workarea() if monitor is not None else None
    if screen_rect is None or screen_rect.width <= 0 or screen_rect.height <= 0:
        screen_rect = display.get_primary_monitor().get_workarea()
    if rect is None or rect.width <= 0 or rect.height <= 0:
        rect = screen_rect
    width, height, popup_x, popup_y = _popup_geometry(rect, screen_rect)
    dialog.set_default_size(width, height)
    # Hard cap: even when the window manager or the content's minimum size would
    # enlarge the dialog, never let it exceed POPUP_SCREEN_SHARE of the screen.
    max_width, max_height = _screen_cap(screen_rect)
    hints = Gdk.Geometry()
    hints.max_width = max_width
    hints.max_height = max_height
    dialog.set_geometry_hints(None, hints, Gdk.WindowHints.MAX_SIZE)
    dialog.add_button("Close", Gtk.ResponseType.CLOSE)

    scrolled = Gtk.ScrolledWindow()
    # Vertical scrollbar always visible on the right edge, like a web page;
    # word wrap makes the horizontal scrollbar unnecessary.
    scrolled.set_policy(Gtk.PolicyType.ALWAYS, Gtk.PolicyType.AUTOMATIC)
    scrolled.set_shadow_type(Gtk.ShadowType.IN)
    text_view = Gtk.TextView()
    text_view.set_editable(False)
    text_view.set_cursor_visible(True)
    text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
    text_view.set_left_margin(12)
    text_view.set_right_margin(12)
    text_view.modify_font(Pango.FontDescription("Monospace 11"))
    buffer = text_view.get_buffer()
    buffer.set_text(body.rstrip("\n"))
    message_starts = _insert_popup_images(text_view, message_starts, images)
    scrolled.add(text_view)

    above_label = Gtk.Label()
    above_label.set_xalign(0.0)
    above_label.set_margin_start(12)
    below_label = Gtk.Label()
    below_label.set_xalign(0.0)
    below_label.set_margin_start(12)
    content = dialog.get_content_area()
    content.pack_start(above_label, False, False, 0)
    content.pack_start(scrolled, True, True, 0)
    content.pack_start(below_label, False, False, 0)
    dialog.set_focus(text_view)

    adjustment = scrolled.get_vadjustment()

    def refresh(*_args) -> None:
        """Update the edge counters when scrolling or resizing the popup."""
        _update_prompt_history_navigation(
            text_view, adjustment, above_label, below_label,
        )

    adjustment.connect("value-changed", refresh)
    adjustment.connect("changed", refresh)
    text_view.connect("size-allocate", refresh)

    def move_cursor(offset: int) -> None:
        """Move the insertion point and scroll its turn into view."""
        target = buffer.get_iter_at_offset(offset)
        buffer.place_cursor(target)
        text_view.scroll_to_iter(target, 0.0, False, 0.0, 0.0)

    def on_key_press(_view: object, event: object) -> bool:
        """Handle message navigation before Gtk's default key binding."""
        return _handle_history_navigation(
            Gdk.keyval_name(event.keyval),
            bool(event.state & Gdk.ModifierType.CONTROL_MASK),
            buffer.get_iter_at_mark(buffer.get_insert()).get_offset(),
            message_starts,
            move_cursor,
        )

    text_view.connect("key-press-event", on_key_press)
    dialog.show_all()
    dialog.move(popup_x, popup_y)
    refresh()
    response = dialog.run()
    dialog.destroy()
    status = _popup_response_status(response, (
        Gtk.ResponseType.CLOSE,
        Gtk.ResponseType.DELETE_EVENT,
        Gtk.ResponseType.CANCEL,
        Gtk.ResponseType.NONE,
    ))
    print(status)
    return status
