"""Tests for scripts/opencode_free_continue.py (free-limit auto-continue)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import opencode_free_continue as fc

NOW = 1_800_000_000.0

SCHEMA = """
CREATE TABLE session_v2 (id TEXT PRIMARY KEY, model TEXT, time_created INTEGER);
CREATE TABLE session_message (
  id TEXT PRIMARY KEY, session_id TEXT, type TEXT, seq INTEGER,
  time_created INTEGER, time_updated INTEGER, data TEXT
);
"""


def make_db(tmp_path: Path) -> Path:
    """Create a minimal opencode.db with one session and one user message.
    Parameters: tmp_path - pytest fixture.
    Returns: database path.
    """
    print(f"tmp_path={tmp_path}")
    path = tmp_path / "opencode.db"
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    db.execute("INSERT INTO session_v2 (id, model, time_created) VALUES ('ses_1', '{}', 1)")
    db.execute(
        "INSERT INTO session_message (id, session_id, type, seq, time_created, data)"
        " VALUES ('m1', 'ses_1', 'user', 1, 100, ?)",
        (json.dumps({"time": {"created": 100}, "text": "continue this task please"}),),
    )
    db.commit()
    db.close()
    print(path)
    return path


def make_state_dir(tmp_path: Path, rows: list[dict]) -> Path:
    """Write a registry fixture into a fake tracker state dir.
    Parameters: tmp_path - pytest fixture; rows - registry rows.
    Returns: state dir path.
    """
    print(f"tmp_path={tmp_path} rows={len(rows)}")
    state_dir = tmp_path / "tracker-state"
    (state_dir / "sessions").mkdir(parents=True)
    (state_dir / "sessions" / "registry.json").write_text(
        json.dumps({"sessions": {row["tmux_name"]: row for row in rows}})
    )
    print(state_dir)
    return state_dir


ROW = {
    "kind": "opencode",
    "tmux_name": "acc-opencode-abc",
    "runtime_session_id": "ses_1",
}
DIALOG = "Free limit reached\nYou've used today's free messages. They reset at 2:40 PM."


def reading(resets_at: float | None, last_reset_at: float | None = None) -> dict:
    """Build a reading fixture.
    Parameters: resets_at - next (future) reset epoch or None; last_reset_at - passed reset epoch or None.
    Returns: reading dict.
    """
    print(f"resets_at={resets_at} last_reset_at={last_reset_at}")
    result = {"free_tier": True, "resets_at": resets_at, "last_reset_at": last_reset_at,
              "windows": [{"label": "24h", "used_percent": 100.0}]}
    print(result)
    return result


def test_pane_dialog_detection() -> None:
    """The free-limit dialog text is recognized; ordinary text is not."""
    assert fc.pane_shows_free_limit(DIALOG) is True
    assert fc.pane_shows_free_limit("all good, working on it") is False
    assert fc.pane_shows_free_limit(None) is False
    print(None)


def test_last_user_prompt_reads_db(tmp_path: Path) -> None:
    """The session's latest user message text comes from opencode.db."""
    print(f"tmp_path={tmp_path}")
    db = make_db(tmp_path)
    assert fc.last_user_prompt(db, "ses_1") == "continue this task please"
    assert fc.last_user_prompt(db, "ses_missing") == ""
    assert fc.last_user_prompt(db, "") == ""
    print(None)


def test_run_once_sends_after_reset_and_dedups(tmp_path: Path) -> None:
    """After the reset passes, the blocked pane gets the prompt once.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    db = make_db(tmp_path)
    state_dir = make_state_dir(tmp_path, [ROW])
    sent: list[tuple[str, str]] = []
    resets_at = NOW - 60  # reset already passed
    actions = fc.run_once(
        now=NOW, db_path=db, state_dir=state_dir, reading=reading(resets_at + 86400, last_reset_at=resets_at),
        capture=lambda name: DIALOG, exists=lambda name: True,
        sender=lambda name, prompt: sent.append((name, prompt)) or True,
    )
    assert len(actions) == 1 and actions[0]["sent"] is True
    assert sent == [("acc-opencode-abc", "continue this task please")]
    # Second pass: already sent for this reset -> no action.
    actions2 = fc.run_once(
        now=NOW + 5, db_path=db, state_dir=state_dir, reading=reading(resets_at + 86400, last_reset_at=resets_at),
        capture=lambda name: DIALOG, exists=lambda name: True,
        sender=lambda name, prompt: sent.append((name, prompt)) or True,
    )
    assert actions2 == []
    assert len(sent) == 1
    # State file persisted.
    saved = json.loads((state_dir / fc.STATE_FILENAME).read_text())
    assert saved["acc-opencode-abc"]["resets_at"] == int(resets_at)
    print(None)


def test_run_once_waits_while_reset_in_future(tmp_path: Path) -> None:
    """Before the reset, nothing is sent.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    db = make_db(tmp_path)
    state_dir = make_state_dir(tmp_path, [ROW])
    actions = fc.run_once(
        now=NOW, db_path=db, state_dir=state_dir, reading=reading(NOW + 3600),
        capture=lambda name: DIALOG, exists=lambda name: True,
        sender=lambda name, prompt: True,
    )
    assert actions == []
    print(None)


def test_run_once_ignores_panes_without_dialog(tmp_path: Path) -> None:
    """A pane not showing the free-limit dialog is left alone.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    db = make_db(tmp_path)
    state_dir = make_state_dir(tmp_path, [ROW])
    actions = fc.run_once(
        now=NOW, db_path=db, state_dir=state_dir, reading=reading(NOW - 60 + 86400, last_reset_at=NOW - 60),
        capture=lambda name: "Build auto · deepseek · idle composer",
        exists=lambda name: True, sender=lambda name, prompt: True,
    )
    assert actions == []
    print(None)


def test_dry_run_reports_without_sending_or_persisting(tmp_path: Path) -> None:
    """--dry-run reports the action but never sends keys or records state.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    db = make_db(tmp_path)
    state_dir = make_state_dir(tmp_path, [ROW])
    sent: list[str] = []
    actions = fc.run_once(
        now=NOW, db_path=db, state_dir=state_dir, reading=reading(NOW - 60 + 86400, last_reset_at=NOW - 60),
        capture=lambda name: DIALOG, exists=lambda name: True,
        sender=lambda name, prompt: sent.append(prompt) or True,
        dry_run=True,
    )
    assert len(actions) == 1 and actions[0]["dry_run"] is True and actions[0]["sent"] is False
    assert sent == []
    assert not (state_dir / fc.STATE_FILENAME).exists()
    print(None)


def test_enabled_env_gate(monkeypatch) -> None:
    """The watcher is on unless ACC_OPENCODE_FREE_AUTOCONTINUE=0."""
    monkeypatch.delenv(fc.ENABLE_ENV, raising=False)
    assert fc.enabled() is True
    monkeypatch.setenv(fc.ENABLE_ENV, "0")
    assert fc.enabled() is False
    print(None)
