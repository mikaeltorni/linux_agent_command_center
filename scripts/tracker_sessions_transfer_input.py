"""Editing input for the desktop transfer picker: text shortcuts and focus."""
from __future__ import annotations

import sys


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
