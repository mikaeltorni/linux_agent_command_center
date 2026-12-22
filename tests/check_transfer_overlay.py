"""GTK smoke check for the transfer picker. Run with system Python on a test display."""

import subprocess
import sys
from pathlib import Path

import cairo
import gi

gi.require_foreign("cairo")
from gi.repository import GLib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from tracker_sessions import pick_focused_transfer_destination


def press(dialog, key, modifiers=0):
    """Send a key through the mapped picker.
    Parameters: dialog - active GTK picker; key - GDK key value; modifiers - held modifier mask.
    Returns: None.
    """
    print(f"dialog={dialog} key={key} modifiers={modifiers}")
    from gi.repository import Gdk
    event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    event.window = dialog.get_window()
    event.keyval = key
    event.state = modifiers
    assert dialog.emit("key-press-event", event), key
    print(None)


def check_notes_keys(dialog, model, effort):
    """Check both directions, wraparound for models and bounded effort changes.
    Parameters: dialog - active picker; model - model dropdown; effort - reasoning dropdown.
    Returns: None.
    """
    print(f"dialog={dialog} model={model} effort={effort}")
    from gi.repository import Gdk
    for key, expected_model, expected_effort in (
        (Gdk.KEY_comma, "astra", "low"),
        (Gdk.KEY_comma, "astra", "low"),
        (Gdk.KEY_period, "astra", "medium"),
        (Gdk.KEY_k, "luna", "medium"),
        (Gdk.KEY_l, "astra", "medium"),
        (Gdk.KEY_l, "sol", "medium"),
        (Gdk.KEY_period, "sol", "high"),
        (Gdk.KEY_period, "sol", "high"),
        (Gdk.KEY_comma, "sol", "medium"),
        (Gdk.KEY_period, "sol", "high"),
    ):
        press(dialog, key, Gdk.ModifierType.MOD1_MASK)
        assert (model.get_active_id(), effort.get_active_id()) == (expected_model, expected_effort), key
    print(None)


def inspect_overlay(errors, image_path, action, windows):
    """Capture the mapped overlay and exercise confirmation and cancellation.

    Parameters: errors - callback failures to report; image_path - PNG output; action - confirmation or cancellation scenario; windows - captured X11 IDs.
    Returns: False to remove the GLib callback.
    """
    print(f"errors={errors} image_path={image_path} action={action} windows={windows}")
    # Let the picker choose the GTK and GDK versions before inspecting the dialog.
    from gi.repository import Gdk, Gtk
    dialog, = [w for w in Gtk.Window.list_toplevels() if isinstance(w, Gtk.Dialog)]
    try:
        windows.append(str(dialog.get_window().get_xid()))
        assert "IsViewable" in subprocess.check_output(["xwininfo", "-id", windows[0]], text=True)
        width, height = dialog.get_size()
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
        dialog.draw(cairo.Context(surface))
        surface.write_to_png(str(image_path))
        pixels = memoryview(surface.get_data()).cast("I")
        # The panel should mask text behind it even on a composited display.
        blue_pixels = sum(
            pixel >> 24 == 255 and (pixel & 255) > 145
            and 50 < ((pixel >> 16) & 255) < 85
            and 70 < ((pixel >> 8) & 255) < 110
            for pixel in pixels
        )
        assert (dialog.get_decorated(), blue_pixels > width * height / 2) == (False, True), blue_pixels
        heading, guide, entry, images, scroll, fields = dialog.get_content_area().get_children()[:6]
        assert not images.get_visible()
        assert isinstance(entry, Gtk.Entry) and entry == dialog.get_focus()
        assert dialog.get_widget_for_response(Gtk.ResponseType.OK) is None
        caption, hint = guide.get_children()
        assert "Instructions" in caption.get_text()
        assert "Enter" in hint.get_text() and "Esc" in hint.get_text()
        view = scroll.get_child()
        assert view.get_column(0).get_width() >= 120
        model, effort = fields.get_child_at(0, 1), fields.get_child_at(1, 1)
        assert model.get_active_id() == "astra"
        assert effort.get_active_id() == "medium"
        if action == "default":
            press(dialog, Gdk.KEY_Return)
        else:
            entry.set_text("Continue here")
            if action == "entry":
                check_notes_keys(dialog, model, effort)
            else:
                for key in (Gdk.KEY_m, Gdk.KEY_e):
                    press(dialog, key, Gdk.ModifierType.MOD1_MASK)
            assert (model.get_active_id(), effort.get_active_id()) == ("sol", "high")
            for key, index in ((Gdk.KEY_Up, 0), (Gdk.KEY_Down, 1), (Gdk.KEY_Up, 0), (Gdk.KEY_Down, 1)):
                press(dialog, key)
                assert view.get_cursor()[0].get_indices() == [index]
                assert dialog.get_focus() == entry
            assert (model.get_active_id(), effort.get_active_id()) == ("sol", "high")
            if action == "cancel":
                model.set_active_id("astra")
                assert effort.get_active_id() == "medium"
                press(dialog, Gdk.KEY_Down)
                for key in (Gdk.KEY_k, Gdk.KEY_l, Gdk.KEY_comma, Gdk.KEY_period):
                    press(dialog, key, Gdk.ModifierType.MOD1_MASK)
                assert model.get_active_id() == "orchestrator"
                assert not effort.get_sensitive() and not effort.get_active_id()
                press(dialog, Gdk.KEY_Escape)
            elif action == "row":
                view.row_activated(view.get_cursor()[0], view.get_column(0))
            elif action == "keypad":
                view.grab_focus()
                press(dialog, Gdk.KEY_KP_Enter)
            else:
                focus = Gdk.Event.new(Gdk.EventType.FOCUS_CHANGE)
                focus.window = dialog.get_window()
                focus.in_ = False
                dialog.emit("focus-out-event", focus)
                assert dialog.get_visible() and entry.get_text() == "Continue here"
                GLib.idle_add(lambda: press(dialog, Gdk.KEY_Return))
    except Exception as error:
        errors.append(error)
        dialog.response(Gtk.ResponseType.CANCEL)
    print(False)
    return False


if __name__ == "__main__":
    errors = []
    rows = [
        ("CX1 — primary — logged in", "ca", 1, [("5h", 95), ("weekly", 57)]),
        ("CX2 — main — logged in", "ca", 2, [("5h", 0), ("weekly", 100)]),
        ("Google Antigravity", "aa", None, [("5h", 99), ("weekly", 52), ("Claude/GPT 5h", 57), ("Claude/GPT weekly", 15)]),
    ]
    options = {
        "ca": [("GPT-6.3 Astra — default", "astra", True), ("GPT-6.1 Sol", "sol", False), ("GPT-6 Luna", "luna", False)],
        "aa": [("Orchestrator", "orchestrator", True)],
    }
    cx2 = ("ca", 2, "Continue here", "sol", "high", [])
    for action, expected in (
        ("default", ("ca", 1, "", "astra", "medium", [])),
        ("entry", cx2), ("keypad", cx2), ("row", cx2), ("cancel", None),
    ):
        windows = []
        GLib.timeout_add(200, inspect_overlay, errors, Path(sys.argv[1]), action, windows)
        result = pick_focused_transfer_destination(
            "Transfer Super T window sort modifier", rows, options,
            lambda harness, model: {
                "astra": [("Low", "low", False), ("Medium", "medium", True)],
                "luna": [("Medium", "medium", True)],
                "sol": [("Medium", "medium", True), ("High", "high", False)],
            }.get(model, []),
        )
        if errors:
            raise errors[0]
        assert result == expected, (action, result, expected)
        # Query X through another connection before the launcher can run another GTK iteration.
        state = subprocess.run(["xwininfo", "-id", windows[0]], capture_output=True, text=True)
        assert "IsViewable" not in state.stdout, state.stdout
