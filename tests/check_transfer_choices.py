"""Run the real GTK picker on a private Broadway display without a desktop session."""
import os
from unittest.mock import patch

from check_transfer_overlay import check_notes_keys, pick_focused_transfer_destination


def inspect_choices(dialog):
    """Exercise model and effort changes on the displayed picker.
    Parameters: dialog - current transfer dialog.
    Returns: GTK confirmation response.
    """
    print(f"dialog={dialog}")
    from gi.repository import Gtk

    fields = dialog.get_content_area().get_children()[5]
    model, effort = fields.get_child_at(0, 1), fields.get_child_at(1, 1)
    assert model.get_active_text() == "Astra"
    assert effort.get_active_id() == "medium"
    check_notes_keys(dialog, model, effort)
    dialog.get_content_area().get_children()[4].get_child().set_cursor(1)
    assert model.get_active_text() == "Configured — custom"
    assert effort.get_active_text() == "Default"
    assert effort.get_sensitive()
    print(Gtk.ResponseType.OK)
    return Gtk.ResponseType.OK


if __name__ == "__main__":
    assert os.environ["GDK_BACKEND"] == "broadway"
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    models = [
        ("Astra — default", "astra", True),
        ("Sol", "sol", False),
        ("Luna", "luna", False),
    ]
    tiers = {
        "astra": [("Low", "low", False), ("Medium", "medium", True)],
        "luna": [("Medium", "medium", True)],
        "sol": [("Medium", "medium", True), ("High", "high", False)],
        "custom": [("High", "high", False)],
    }
    with patch.object(Gtk.Dialog, "run", inspect_choices):
        result = pick_focused_transfer_destination(
            "Transfer", [("Example", "ca", 2, []), ("Other", "ga", None, [])],
            {"ca": models, "ga": [("Configured — custom", "custom", True)]},
            lambda harness, model: tiers[model],
        )
    assert result == ("ga", None, "", "custom", None, [])
