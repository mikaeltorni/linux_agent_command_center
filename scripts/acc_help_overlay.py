#!/usr/bin/python3
"""Show ACC's compact command reference in a standalone GTK overlay."""
import subprocess
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402


CSS = b"""
window { background-color: transparent; }
.acc-help-panel {
    background-color: rgba(20, 20, 20, 0.90);
    color: #f5f5f5;
    border-radius: 8px;
    border: 1px solid rgba(255, 255, 255, 0.18);
    padding: 8px;
    font-family: monospace;
    font-size: 13pt;
}
.acc-help-panel textview, .acc-help-panel textview text {
    background-color: transparent;
    color: #f5f5f5;
}
"""


def load_reference(topic="overview"):
    """Read the current ACC overview from the adjacent dispatcher.

    Parameters: topic - ACC help topic to display.
    Returns: the compact help reference text.
    """
    print(f"topic={topic}", file=sys.stderr)
    directory = Path(__file__).resolve().parent
    dispatcher = directory / "agent-command-center"
    if not dispatcher.exists():
        dispatcher = directory / "codex-agent-tracker"
    result = subprocess.run([str(dispatcher), "help", topic], check=True, capture_output=True, text=True).stdout
    print(result, file=sys.stderr)
    return result


def on_key(window, event):
    """Close the overlay with Escape or Ctrl+F1.

    Parameters: window - help window; event - GTK key event.
    Returns: whether the key was handled.
    """
    print(f"window={window} event={event}", file=sys.stderr)
    handled = event.keyval == Gdk.KEY_Escape or (event.keyval == Gdk.KEY_F1 and bool(event.state & Gdk.ModifierType.CONTROL_MASK))
    if handled:
        window.destroy()
    print(handled, file=sys.stderr)
    return handled


def show_overlay(reference):
    """Display the reference in a centered, scrollable translucent panel.

    Parameters: reference - compact help text.
    Returns: None after the overlay closes.
    """
    print(f"reference={reference}", file=sys.stderr)
    window = Gtk.Window(title="ACC command help")
    window.set_decorated(False)
    window.set_keep_above(True)
    window.set_skip_taskbar_hint(True)
    window.set_skip_pager_hint(True)
    window.set_position(Gtk.WindowPosition.CENTER)
    window.set_default_size(1100, 800)
    screen = window.get_screen()
    visual = screen.get_rgba_visual()
    if visual is not None:
        window.set_visual(visual)
    window.set_app_paintable(True)
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    panel.get_style_context().add_class("acc-help-panel")
    heading = Gtk.Label(label="ACC command help    ↑/↓ scroll · Page Up/Down · Esc close")
    heading.set_xalign(0)
    panel.pack_start(heading, False, False, 0)
    scroll = Gtk.ScrolledWindow()
    scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
    text = Gtk.TextView()
    text.set_editable(False)
    text.set_cursor_visible(False)
    text.set_wrap_mode(Gtk.WrapMode.NONE)
    text.get_buffer().set_text(reference)
    scroll.add(text)
    panel.pack_start(scroll, True, True, 0)
    window.add(panel)
    window.connect("destroy", Gtk.main_quit)
    window.connect("key-press-event", on_key)
    window.show_all()
    text.grab_focus()
    Gtk.main()
    print(None, file=sys.stderr)


def main():
    """Load and show ACC help as a desktop overlay.

    Parameters: none.
    Returns: zero after the window closes.
    """
    print("parameters=none", file=sys.stderr)
    reference = load_reference("active" if sys.argv[1:] == ["--active"] else "overview")
    show_overlay(reference)
    result = 0
    print(result, file=sys.stderr)
    return result


if __name__ == "__main__":
    sys.exit(main())
