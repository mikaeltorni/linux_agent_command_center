"""Public lifecycle rows retained after a terminal disappears."""

from agent_status_publisher import build_agent_status_entries
from test_agent_status_publisher_common import _now


def test_retained_entries_skip_hidden_and_duplicate_tokens():
    """Publish the first eligible badge for each absent terminal.
    Parameters: none
    Returns: None
    """
    print("parameters=none")
    agents = {
        "invalid": None,
        "empty": {"token": " ", "active_turn": True},
        "hidden": {"token": "done"},
        "linked": {"queue_id": " done ", "phrase_automation_note_id": " badge "},
        "duplicate": {"token": "done", "active_turn": True},
        "active": {"token": "running", "queue_id": "ignored", "active_turn": True},
    }
    rows = build_agent_status_entries({"agents": agents}, [], now=_now(),
                                      tmux_has_session=lambda name: False, activity_state={})
    assert [(row.key, row.run_token, row.note_id) for row in rows] == [
        ("done", "done", "badge"), ("running", "running", ""),
    ]
    for row in rows:
        assert (row.phase, row.phase_reason, row.active_turn) == ("DONE", "session-dead", False)
        assert row.last_activity_at == _now()
    print(None)
