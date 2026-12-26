"""Public checks for the CLI window animated draft typing indicator."""

from __future__ import annotations

from datetime import datetime, timezone

from acc_model_status_bar import _agent_row


def test_model_status_row_exposes_has_draft():
    """Published taskbar status rows include has_draft for DRAFT and running-with-draft sessions.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc)
    draft_row = _agent_row(
        {"key": "k1", "kind": "codex", "phase": "DRAFT", "tmux_name": "acc-1"},
        {"id": "s1", "kind": "codex"},
        observed_at=now,
        worktree_for=None,
    )
    assert draft_row["has_draft"] is True

    running_draft_row = _agent_row(
        {"key": "k2", "kind": "codex", "phase": "RUNNING", "has_draft": True, "tmux_name": "acc-2"},
        {"id": "s2", "kind": "codex"},
        observed_at=now,
        worktree_for=None,
    )
    assert running_draft_row["has_draft"] is True

    idle_row = _agent_row(
        {"key": "k3", "kind": "codex", "phase": "DONE", "tmux_name": "acc-3"},
        {"id": "s3", "kind": "codex"},
        observed_at=now,
        worktree_for=None,
    )
    assert idle_row["has_draft"] is False
    print(None)
