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


def inspect_overlay(errors, image_path, cancel, windows):
    """Capture the mapped overlay and exercise confirmation and cancellation.

    Parameters: errors - callback failures to report; image_path - PNG output; cancel - close the menu instead of choosing CX2; windows - captured X11 IDs.
    Returns: False to remove the GLib callback.
    """
    print(f"errors={errors} image_path={image_path} cancel={cancel} windows={windows}")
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
        view = dialog.get_focus()
        assert isinstance(view, Gtk.TreeView)
        fields = dialog.get_content_area().get_children()[2]
        model, effort = fields.get_child_at(0, 1), fields.get_child_at(1, 1)
        assert model.get_active_id() == "astra"
        assert effort.get_active_id() == "medium"
        for key in (Gdk.KEY_m, Gdk.KEY_e):
            event = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
            event.window = dialog.get_window()
            event.keyval = key
            event.state = Gdk.ModifierType.MOD1_MASK
            assert dialog.emit("key-press-event", event)
        assert (model.get_active_id(), effort.get_active_id()) == ("sol", "high")
        view.set_cursor(1)
        assert (model.get_active_id(), effort.get_active_id()) == ("sol", "high")
        if cancel:
            model.set_active_id("astra")
            assert effort.get_active_id() == "medium"
            view.set_cursor(2)
            assert model.get_active_id() == "orchestrator"
            assert not effort.get_sensitive() and not effort.get_active_id()
            assert Gtk.bindings_activate(dialog, Gdk.KEY_Escape, 0)
        else:
            dialog.get_content_area().get_children()[3].set_text("Continue here")
            path = Gtk.TreePath.new_from_indices([1])
            view.set_cursor(path)
            view.row_activated(path, view.get_column(0))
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
        ("Google Antigravity", "aa", None, [("5h", 99), ("weekly", 52)]),
    ]
    options = {
        "ca": [("GPT-6.3 Astra — default", "astra", True), ("GPT-6.1 Sol", "sol", False)],
        "aa": [("Orchestrator", "orchestrator", True)],
    }
    for cancel, expected in ((False, ("ca", 2, "Continue here", "sol", "high")), (True, None)):
        windows = []
        GLib.timeout_add(200, inspect_overlay, errors, Path(sys.argv[1]), cancel, windows)
        result = pick_focused_transfer_destination(
            "Transfer Super T window sort modifier", rows, options,
            lambda harness, model: {
                "astra": [("Low", "low", False), ("Medium", "medium", True)],
                "sol": [("Medium", "medium", True), ("High", "high", False)],
            }.get(model, []),
        )
        if errors:
            raise errors[0]
        assert result == expected, (result, expected)
        # Query X through another connection before the launcher can run another GTK iteration.
        state = subprocess.run(["xwininfo", "-id", windows[0]], capture_output=True, text=True)
        assert "IsViewable" not in state.stdout, state.stdout
