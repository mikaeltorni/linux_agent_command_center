"""GTK smoke check for the transfer picker. Run with system Python on a test display."""

import sys
from pathlib import Path

import cairo
import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_foreign("cairo")
from gi.repository import Gdk, GLib, Gtk

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from tracker_sessions import pick_focused_transfer_destination


def inspect_overlay(errors, image_path, cancel):
    """Capture the mapped overlay and exercise confirmation and cancellation.

    Parameters: errors - callback failures to report; image_path - PNG output; cancel - close the menu instead of choosing CX2.
    Returns: False to remove the GLib callback.
    """
    print(f"errors={errors} image_path={image_path} cancel={cancel}")
    dialog, = Gtk.Window.list_toplevels()
    try:
        width, height = dialog.get_size()
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
        dialog.draw(cairo.Context(surface))
        surface.write_to_png(str(image_path))
        pixels = memoryview(surface.get_data()).cast("I")
        # Cairo stores premultiplied components for the translucent palette.
        blue_pixels = sum(
            (pixel & 255) > 145
            and 50 < ((pixel >> 16) & 255) < 85
            and 70 < ((pixel >> 8) & 255) < 110
            for pixel in pixels
        )
        assert (dialog.get_decorated(), blue_pixels > width * height / 2) == (False, True), blue_pixels
        view = dialog.get_focus()
        assert isinstance(view, Gtk.TreeView)
        if cancel:
            assert Gtk.bindings_activate(dialog, Gdk.KEY_Escape, 0)
        else:
            path = Gtk.TreePath.new_from_indices([1])
            view.set_cursor(path)
            view.row_activated(path, view.get_column(0))
    except Exception as error:
        errors.append(error)
        dialog.response(Gtk.ResponseType.CANCEL)
    print(False)
    return False


if __name__ == "__main__":
    assert Gtk.init_check()[0], "Start a dedicated GTK test display first."
    errors = []
    rows = [("CX1", "ca", 1, [("5h", 0)]), ("CX2", "ca", 2, [("5h", 100)])]
    for cancel, expected in ((False, ("ca", 2, "")), (True, None)):
        GLib.timeout_add(200, inspect_overlay, errors, Path(sys.argv[1]), cancel)
        result = pick_focused_transfer_destination("Transfer example", rows)
        if errors:
            raise errors[0]
        assert result == expected, (result, expected)
