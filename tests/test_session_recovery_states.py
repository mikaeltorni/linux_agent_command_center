"""How saved conversations report the state of their last turn after a restart."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

import agent_workflow_status
import session_worktree

SESSION = "0190a6ff-7c1e-7000-8000-00000000000a"
BOOT = 1_790_000_000
BOOT_NS = BOOT * 10**9


def write_rows(path: Path, rows: list[dict]) -> None:
    """Write one JSON object per line.

    Parameters: path - file to create; rows - its objects.
    Returns: None.
    """
    print(f"path={path} rows={len(rows)}", file=sys.stderr)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    print(None, file=sys.stderr)


@pytest.mark.parametrize(("outcome", "expected"), [
    (None, ("open", 0)),
    ({"outcome": "cancelled", "cancellation_context": {"trigger": "shutdown"}}, ("shutdown", 0)),
    ({"outcome": "cancelled", "cancellation_context": {"trigger": "user"}}, ("", 0)),
    ({"outcome": "interrupted"}, ("interrupted", (BOOT - 10) * 10**9)),
    ({"outcome": "done"}, ("", 0)),
])
def test_grok_turn_state(tmp_path, outcome, expected):
    """The last turn decides, and a conversation in two projects is ambiguous.

    Parameters: tmp_path - Grok home; outcome - end of the turn; expected - state and end time.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} outcome={outcome} expected={expected}")
    rows = [{"type": "turn_started", "ts": BOOT - 60, "session_id": SESSION}]
    if outcome:
        rows.append({"type": "turn_ended", "ts": BOOT - 10, **outcome})
    write_rows(tmp_path / "sessions/project" / SESSION / "events.jsonl", rows)

    def state(requested: int = BOOT - 90) -> tuple[str, int]:
        """Read the state.

        Parameters: requested - time of the recorded request.
        Returns: the state and end time.
        """
        print(f"requested={requested}")
        result = session_worktree.grok_recovery_turn_state(SESSION, str(tmp_path), requested * 10**9, BOOT_NS)
        print(result)
        return result

    assert state() == expected
    # A turn that ended before the request does not answer it.
    assert state(BOOT - 5) == (("", 0) if outcome else ("open", 0))
    write_rows(tmp_path / "sessions/other" / SESSION / "events.jsonl", rows)
    assert state() == ("", 0)
    print(None)


def test_codex_effort_uses_the_last_setting_of_this_conversation(tmp_path):
    """Other conversations and unknown efforts do not count.

    Parameters: tmp_path - Codex home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    rows = [{"type": "session_meta", "payload": {"id": SESSION}}]
    for second, thread, effort in ((1, SESSION, "low"), (2, SESSION, "high"), (3, "other", "low"), (4, SESSION, "odd")):
        rows.append({"type": "event_msg", "timestamp": f"2026-09-21T10:00:0{second}Z", "payload": {
            "type": "thread_settings_applied", "thread_id": thread, "thread_settings": {"reasoning_effort": effort}}})
    write_rows(tmp_path / f"sessions/2026/09/21/rollout-2026-09-21T10-00-00-{SESSION}.jsonl", rows)
    assert session_worktree.latest_codex_effort_checkpoint(SESSION, str(tmp_path)) == (1789984802.0, "high")
    print(None)


def save_vibe(home: Path, **turn: object) -> Path:
    """Save a Vibe conversation.

    Parameters: home - Vibe home; turn - fields of its last turn.
    Returns: the conversation folder.
    """
    print(f"home={home} turn={turn}", file=sys.stderr)
    root = home / "logs/session/unified" / SESSION
    write_rows(root / "CURRENT", [{"session_id": SESSION, "generation": "1"}])
    state = {"latestTurn": {"id": "turn", "sessionId": SESSION, "startedAt": (BOOT - 60) * 1000, **turn}}
    write_rows(root / "generations/1/projection-state.json", [{"snapshot": state, "snapshot_sequence": 1}])
    print(root, file=sys.stderr)
    return root


@pytest.mark.parametrize(("turn", "by_shutdown", "expected"), [
    ({"status": "completed", "completedAt": (BOOT - 10) * 1000}, False, ("complete", (BOOT - 10) * 10**9)),
    ({"status": "in_progress"}, False, ("open", 0)),
    ({"status": "failed", "completedAt": (BOOT - 10) * 1000, "error": {"code": "model_stream_incomplete"}}, True, ("prompt", 0)),
    ({"status": "failed", "completedAt": (BOOT - 10) * 1000, "error": {"code": "model_stream_incomplete"}}, False, ("", 0)),
    ({"status": "interrupted", "reason": "token_limit", "completedAt": (BOOT - 10) * 1000}, True, ("", 0)),
])
def test_vibe_turn_state(tmp_path, monkeypatch, turn, by_shutdown, expected):
    """Only turns that a shutdown cut off are continued.

    Parameters: tmp_path - Vibe home; monkeypatch - replaces the system journal; turn - saved
        turn; by_shutdown - what the journal says; expected - state and end time.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} turn={turn} by_shutdown={by_shutdown} expected={expected}")
    monkeypatch.setattr(agent_workflow_status, "previous_shutdown_interrupted", lambda ended, boot: by_shutdown)
    root = save_vibe(tmp_path, **turn)
    assert session_worktree.vibe_turn_recovery_state(SESSION, "turn", str(tmp_path), boot_ns=BOOT_NS) == expected
    assert session_worktree.vibe_turn_recovery_state(SESSION, "other", str(tmp_path), boot_ns=BOOT_NS) == ("", 0)
    assert session_worktree.vibe_projection_checkpoint(SESSION, str(tmp_path)) == (
        root, root / "generations/1/projection-state.json")
    print(None)


def test_vibe_journal_replaces_the_older_snapshot(tmp_path):
    """A newer journal entry wins over the snapshot.

    Parameters: tmp_path - Vibe home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    root = save_vibe(tmp_path, status="in_progress")
    newer = {"latestTurn": {"id": "turn", "sessionId": SESSION, "status": "completed",
                            "startedAt": (BOOT - 60) * 1000, "completedAt": (BOOT - 5) * 1000}}
    write_rows(root / "journal/1.jsonl", [{"sequence": 2, "type": "projection_delta", "payload": {"delta": [{"state": newer}]}}])
    assert session_worktree.vibe_turn_recovery_state(
        SESSION, "turn", str(tmp_path), boot_ns=BOOT_NS) == ("complete", (BOOT - 5) * 10**9)
    print(None)
