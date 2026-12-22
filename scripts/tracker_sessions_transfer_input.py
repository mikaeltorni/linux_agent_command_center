"""Editing input for the desktop transfer picker: text shortcuts, focus and pasted images."""
from __future__ import annotations

import sys
import threading
from pathlib import Path


def keep_editor_focus(view, selectors) -> None:
    """Let mouse choices leave the keyboard in the instructions field.

    Parameters: view - destination tree; selectors - model and effort dropdowns.
    Returns: None.
    """
    print(f"view={view} selectors={selectors}", file=sys.stderr)
    view.set_can_focus(False)
    for selector in selectors:
        selector.set_focus_on_click(False)
    print(None, file=sys.stderr)


def focus_editor_for_shortcut(editor, keyval, modifiers) -> None:
    """Send Ctrl+A/C/X/V to the instructions field from any focused control.

    Parameters: editor - instructions entry; keyval - pressed GDK key; modifiers - held modifier mask.
    Returns: None. GTK then delivers the same key press to the focused editor.
    """
    print(f"editor={editor} keyval={keyval} modifiers={modifiers}", file=sys.stderr)
    from gi.repository import Gdk

    editing_keys = (Gdk.KEY_a, Gdk.KEY_c, Gdk.KEY_x, Gdk.KEY_v)
    if modifiers == Gdk.ModifierType.CONTROL_MASK and Gdk.keyval_to_lower(keyval) in editing_keys:
        if not editor.has_focus():
            editor.grab_focus_without_selecting()
    print(None, file=sys.stderr)


def is_image_paste(keyval, modifiers) -> bool:
    """Recognize Ctrl+Shift+V.

    Parameters: keyval - pressed GDK key; modifiers - held modifier mask.
    Returns: whether the key press attaches a clipboard image.
    """
    print(f"keyval={keyval} modifiers={modifiers}", file=sys.stderr)
    from gi.repository import Gdk

    chord = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
    result = modifiers == chord and Gdk.keyval_to_lower(keyval) == Gdk.KEY_v
    print(result, file=sys.stderr)
    return result


class ImageAttachments:
    """Row of pasted images that will be handed to the receiving agent."""

    def __init__(self, capture_image) -> None:
        """Build the row, hidden until there is something to show.

        Parameters: self - attachment row; capture_image - saves the clipboard image and returns its path.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} capture_image={capture_image}", file=sys.stderr)
        from gi.repository import Gtk

        self.paths: list[str] = []
        self._capture_image = capture_image
        self._pending = 0
        self._failed = False
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self._thumbnails = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=8,
                                       column_spacing=6, row_spacing=6)
        self._status = Gtk.Label(xalign=0)
        self._status.get_style_context().add_class("transfer-field")
        self.box.pack_start(self._thumbnails, False, False, 0)
        self.box.pack_start(self._status, False, False, 0)
        self.box.show_all()
        self.box.hide()
        self.box.set_no_show_all(True)
        print(None, file=sys.stderr)

    def paste(self) -> None:
        """Read the clipboard image without blocking the picker.

        The picker may own the clipboard itself after Ctrl+C, so its main loop
        must keep running to answer the clipboard reader.
        Parameters: self - attachment row.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}", file=sys.stderr)
        if self._capture_image is not None:
            self._pending += 1
            self._failed = False
            self._refresh("Reading image…")
            threading.Thread(target=self._read, daemon=True).start()
        print(None, file=sys.stderr)

    def _read(self) -> None:
        """Capture on a worker thread and report back on the GTK thread.

        Parameters: self - attachment row.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}", file=sys.stderr)
        from gi.repository import GLib

        path, error = "", ""
        try:
            path = self._capture_image()
        except (OSError, ValueError) as exc:
            error = str(exc) or "could not read the clipboard image"
        GLib.idle_add(self._finish, path, error)
        print(None, file=sys.stderr)

    def _finish(self, path, error) -> bool:
        """Show one capture result.

        Parameters: self - attachment row; path - saved image, or empty; error - failure text, or empty.
        Returns: False to remove the idle callback.
        """
        print(f"self={object.__repr__(self)} path={path} error={error}", file=sys.stderr)
        self._pending -= 1
        if path:
            try:
                self._add_thumbnail(path)
            except Exception as exc:  # GdkPixbuf raises GLib.Error for undecodable data.
                print(f"thumbnail failed: {exc}", file=sys.stderr)
                error = "clipboard image data is invalid"
        if error:
            self._failed = True
        self._refresh(f"Image not added: {error}" if error else "")
        print(False, file=sys.stderr)
        return False

    def _add_thumbnail(self, path) -> None:
        """Attach an image and show it as a button that removes it.

        Parameters: self - attachment row; path - saved image.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} path={path}", file=sys.stderr)
        from gi.repository import GdkPixbuf, Gtk

        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 96, 54, True)
        button = Gtk.Button(image=Gtk.Image.new_from_pixbuf(pixbuf), always_show_image=True,
                            tooltip_text="Click to remove this image")
        button.set_can_focus(False)
        button.set_halign(Gtk.Align.START)
        button.connect("clicked", self._remove, path)
        self._thumbnails.add(button)
        button.get_parent().set_can_focus(False)
        button.get_parent().show_all()
        self.paths.append(path)
        print(None, file=sys.stderr)

    def _remove(self, button, path) -> None:
        """Detach a clicked image and delete its private copy.

        Parameters: self - attachment row; button - its thumbnail; path - saved image.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} button={button} path={path}", file=sys.stderr)
        self.paths.remove(path)
        button.get_parent().destroy()
        Path(path).unlink(missing_ok=True)
        self._refresh("")
        print(None, file=sys.stderr)

    def _refresh(self, message) -> None:
        """Update the caption and hide an empty row.

        Parameters: self - attachment row; message - status to show instead of the image count.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} message={message}", file=sys.stderr)
        count = len(self.paths)
        summary = f"{count} image{'s' if count != 1 else ''} attached — click one to remove it" if count else ""
        self._status.set_text(message or summary)
        self._thumbnails.set_visible(bool(count))
        self.box.set_visible(bool(message or count))
        window = self.box.get_toplevel()
        if window.is_toplevel():
            window.resize(window.get_size()[0], 1)  # GTK raises this to the content's minimum height.
        print(None, file=sys.stderr)

    def settle(self) -> bool:
        """Finish pending captures before the transfer is confirmed.

        Parameters: self - attachment row.
        Returns: whether to proceed; False keeps the picker open when a pending image failed.
        """
        print(f"self={object.__repr__(self)}", file=sys.stderr)
        from gi.repository import Gtk

        waited = self._pending > 0
        while self._pending:
            Gtk.main_iteration()
        result = not (waited and self._failed)
        print(result, file=sys.stderr)
        return result
