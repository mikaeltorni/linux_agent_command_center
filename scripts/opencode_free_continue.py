#!/usr/bin/env python3
"""Auto-continue OpenCode sessions blocked by the free-tier daily limit.

Investigation result: OpenCode has NO native auto-continue for the free
limit. Codex's TUI offers "Auto-continue is enabled / Resuming in …", which
ACC already tracks as ``queued_reset_at``; OpenCode instead shows a
"Free limit reached" dialog ("You've used today's free messages. They reset
at …") and waits for the user. The same reset epoch is stored locally in
``opencode.db`` on every ``provider.free-limit`` error as ``retryAfterMs``
added to the message time (see opencode_free_usage).

This module fills that gap: it watches ACC's ``acc-opencode-*`` tmux panes;
when the session's own retry deadline passes and the limit is visible, it
submits the matching composer draft or restores the last prompt to an empty
composer. Other drafts are left alone. Each (pane, reset) pair is sent at most once, recorded in
``<tracker state>/opencode_free_continue.json``. Set
``ACC_OPENCODE_FREE_AUTOCONTINUE=0`` to disable the in-tracker watcher.

Components:
  - ``pane_shows_free_limit``: recognize the blocked dialog in pane text.
  - ``last_user_prompt``: read the session's latest user message from the DB.
  - ``run_once``: one watch pass; injectable capture/sender for tests.
  - ``main``: standalone CLI (``--watch`` loops, ``--dry-run`` prints only).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

import opencode_free_usage as ofu
from opencode_status import free_limit_state, session_id

FREE_LIMIT_DIALOG_RE = re.compile(
    r"Free (?:usage )?limit reached|You['’]ve used today's free messages", re.IGNORECASE
)
STATE_FILENAME = "opencode_free_continue.json"
ENABLE_ENV = "ACC_OPENCODE_FREE_AUTOCONTINUE"


def tracker_state_dir() -> Path:
    """Resolve the ACC tracker state directory.
    Parameters: none.
    Returns: CODEX_AGENT_TRACKER_STATE_DIR or the default state path.
    """
    print("parameters=none")
    override = os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR")
    result = Path(override) if override else Path.home() / ".local" / "state" / "codex-agent-tracker"
    print(result)
    return result


def state_file(state_dir: Path | None = None) -> Path:
    """Resolve the auto-continue dedup state file.
    Parameters: state_dir - tracker state dir override.
    Returns: ``<tracker state>/opencode_free_continue.json``.
    """
    print(f"state_dir={state_dir}")
    result = (state_dir or tracker_state_dir()) / STATE_FILENAME
    print(result)
    return result


def load_state(state_dir: Path | None = None) -> dict[str, Any]:
    """Load the dedup state mapping pane -> {resets_at, sent_at}.
    Parameters: state_dir - tracker state dir override.
    Returns: parsed state dict, empty when missing or corrupt.
    """
    print(f"state_dir={state_dir}")
    try:
        result = json.loads(state_file(state_dir).read_text())
        if not isinstance(result, dict):
            result = {}
    except (OSError, ValueError):
        result = {}
    print(f"entries={len(result)}")
    return result


def save_state(state: dict[str, Any], state_dir: Path | None = None) -> None:
    """Persist the dedup state atomically.
    Parameters: state - dedup mapping; state_dir - tracker state dir override.
    Returns: None.
    """
    print(f"entries={len(state)} state_dir={state_dir}")
    path = state_file(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1) + "\n")
    os.replace(tmp, path)
    print(None)


def registry_rows(state_dir: Path | None = None) -> list[dict[str, Any]]:
    """Read the ACC session registry rows.
    Parameters: state_dir - tracker state dir override.
    Returns: list of registry row dicts (empty when unavailable).
    """
    print(f"state_dir={state_dir}")
    path = (state_dir or tracker_state_dir()) / "sessions" / "registry.json"
    try:
        payload = json.loads(path.read_text())
    except (OSError, ValueError):
        print([])
        return []
    sessions = payload.get("sessions") if isinstance(payload, dict) else None
    rows = [row for row in (sessions or {}).values() if isinstance(row, dict)] if isinstance(sessions, dict) else []
    print(f"rows={len(rows)}")
    return rows


def opencode_pane_entries(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Filter registry rows to live OpenCode ACC panes.
    Parameters: rows - registry rows.
    Returns: rows whose kind is opencode and whose tmux_name starts with acc-opencode-.
    """
    print(f"rows={len(rows)}")
    result = [
        row for row in rows
        if str(row.get("kind") or "").strip().lower() == "opencode"
        and str(row.get("tmux_name") or "").startswith("acc-opencode-")
    ]
    print(f"opencode_panes={len(result)}")
    return result


def pane_shows_free_limit(pane_text: str | None) -> bool:
    """Recognize the free-limit dialog in captured pane text.
    Parameters: pane_text - captured pane tail or None.
    Returns: True when the free-limit dialog is visible.
    """
    print(f"pane_text={None if pane_text is None else len(pane_text)}")
    result = bool(pane_text) and bool(FREE_LIMIT_DIALOG_RE.search(pane_text or ""))
    print(result)
    return result


def capture_pane_tail(tmux_name: str, *, line_count: int = 40) -> str | None:
    """Capture a tmux pane's recent text.
    Parameters: tmux_name - tmux session target; line_count - scrollback lines.
    Returns: captured text, or None when tmux cannot capture.
    """
    print(f"tmux_name={tmux_name} line_count={line_count}")
    try:
        result = subprocess.run(
            ["tmux", "capture-pane", "-p", "-t", tmux_name, "-S", str(-max(int(line_count), 0))],
            check=False, capture_output=True, text=True, timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        print(None)
        return None
    pane = result.stdout if result.returncode == 0 else None
    print(None if pane is None else f"<pane redacted, {len(pane)} characters>")
    return pane


def pane_exists(tmux_name: str) -> bool:
    """Check a tmux session still exists.
    Parameters: tmux_name - tmux session name.
    Returns: True when ``tmux has-session`` succeeds.
    """
    print(f"tmux_name={tmux_name}")
    try:
        result = subprocess.run(
            ["tmux", "has-session", "-t", tmux_name],
            check=False, capture_output=True, timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        print(False)
        return False
    print(result.returncode == 0)
    return result.returncode == 0


def last_user_prompt(db_path: Path, session_id: str) -> str:
    """Read the session's most recent user message text from opencode.db.
    Parameters: db_path - database file; session_id - native opencode session id.
    Returns: the prompt text, or an empty string when unknown.
    """
    print(f"db_path={db_path} session_length={len(session_id)}")
    if not session_id:
        print("")
        return ""
    try:
        db = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)
    except (OSError, sqlite3.Error):
        print("")
        return ""
    try:
        row = db.execute(
            "SELECT json_extract(data,'$.text') FROM session_message "
            "WHERE session_id=? AND type='user' AND json_extract(data,'$.text') IS NOT NULL "
            "ORDER BY time_created DESC LIMIT 1",
            (session_id,),
        ).fetchone()
    except sqlite3.Error:
        row = None
    finally:
        db.close()
    result = str(row[0]) if row and row[0] else ""
    print(f"prompt_length={len(result)}")
    return result


def send_continue(tmux_name: str, prompt: str | None) -> bool:
    """Dismiss the free-limit dialog and re-send the prompt in the pane.
    Parameters: tmux_name - tmux session target; prompt - text to re-send or None to submit a matching draft.
    Returns: True when tmux accepted every key.
    """
    print(f"tmux_name={tmux_name} prompt={None if prompt is None else len(prompt)}")
    if prompt is not None and not prompt.strip():
        print(False)
        return False
    target = f"={tmux_name}:0.0"
    steps = [["tmux", "send-keys", "-t", target, "Enter"]] if prompt is None else [
        ["tmux", "send-keys", "-t", target, "Escape"],
        ["tmux", "send-keys", "-t", target, "-l", prompt],
        ["tmux", "send-keys", "-t", target, "Enter"],
    ]
    try:
        for step in steps:
            subprocess.run(step, check=True, capture_output=True, timeout=2)
            time.sleep(0.3)
    except (OSError, subprocess.SubprocessError):
        print(False)
        return False
    print(True)
    return True


def composer_text(pane: str) -> str:
    """Read the OpenCode composer above the mode/model footer, excluding history.
    Parameters: pane - captured OpenCode screen.
    Returns: visible draft or empty text.
    """
    print(f"pane={len(pane)}")
    draft = []
    for line in reversed(pane.splitlines()):
        line = line.strip()
        if line.startswith("┃") and " · " in line and not draft:
            draft.append("")
        elif draft:
            if not line.startswith("┃"):
                break
            draft.append(line[1:].strip())
    result = "\n".join(reversed(draft)).strip()
    print(f"draft_length={len(result)}")
    return result


def due_reset(row, db, reading, now):
    """Use the exact error deadline, reserving shared reset data for legacy schemas.
    Parameters: row - launch binding; db - native path; reading - shared usage; now - epoch seconds.
    Returns: due reset epoch or None if no attempt is due.
    """
    print(f"row={object.__repr__(row)} db={db} reading={object.__repr__(reading)} now={now}")
    state, deadline = free_limit_state(row, db)
    result = None
    if state == "legacy":
        result = current_reset(reading, now)
    elif deadline and 0 <= now - deadline.timestamp() <= ofu.WINDOW_SECONDS:
        result = deadline.timestamp()
    print(result)
    return result


def current_reset(reading: dict[str, Any], now_s: float) -> float | None:
    """Return the actionable free-tier reset epoch from a reading.

    The watcher acts on the reset that has just passed: ``last_reset_at`` from
    the reading, falling back to a past ``resets_at``. A reset is actionable
    only inside the 24h window that follows it.

    Parameters: reading - opencode_free.json content; now_s - current epoch seconds.
    Returns: the passed reset epoch when actionable now, else None.
    """
    print(f"now_s={now_s}")
    candidates = []
    for key in ("last_reset_at", "resets_at"):
        raw = reading.get(key)
        try:
            value = float(raw) if raw is not None else None
        except (TypeError, ValueError):
            value = None
        if value is not None and value <= now_s:
            candidates.append(value)
    result = None
    if candidates:
        latest = max(candidates)
        if now_s - latest <= ofu.WINDOW_SECONDS:
            result = latest
    print(result)
    return result


def run_once(
    *,
    now: float | None = None,
    db_path: Path | None = None,
    state_dir: Path | None = None,
    reading: dict[str, Any] | None = None,
    capture: Callable[[str], str | None] = capture_pane_tail,
    exists: Callable[[str], bool] = pane_exists,
    sender: Callable[[str, str | None], bool] = send_continue,
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    """Run one watch pass over blocked OpenCode panes.

    Parameters: now - epoch seconds override; db_path/state_dir - overrides;
        reading - preloaded opencode_free.json content; capture/exists/sender -
        injectable tmux probes (sender receives None for a matching draft); dry_run - report without sending keys.
    Returns: list of action records {tmux_name, resets_at, sent, dry_run}.
    """
    print(f"now={now} db_path={db_path} state_dir={state_dir} reading={object.__repr__(reading)} "
          f"capture={capture} exists={exists} sender={sender} dry_run={dry_run}")
    now_s = time.time() if now is None else float(now)
    if reading is None:
        try:
            reading = json.loads(ofu.reading_path().read_text())
        except (OSError, ValueError):
            reading = {}
    actions: list[dict[str, Any]] = []
    state = load_state(state_dir)
    for row in opencode_pane_entries(registry_rows(state_dir)):
        name = str(row.get("tmux_name") or "")
        if not exists(name):
            continue
        db = db_path or ofu.opencode_db_path((row.get("launch_env") or {}).get("XDG_DATA_HOME"))
        resets_at = due_reset(row, db, reading, now_s)
        if resets_at is None:
            continue
        pane = capture(name)
        if not pane_shows_free_limit(pane):
            continue
        record = state.get(name) if isinstance(state.get(name), dict) else {}
        if record.get("resets_at") == int(resets_at) and record.get("sent_at"):
            continue  # already continued for this reset
        prompt = last_user_prompt(db, session_id(row))
        draft = composer_text(pane)
        if draft and draft != prompt.strip():
            continue
        sent = not dry_run and bool(prompt) and sender(name, None if draft else prompt)
        actions.append({
            "tmux_name": name,
            "resets_at": int(resets_at),
            "sent": sent,
            "dry_run": dry_run,
            "prompt_length": len(prompt),
        })
        if sent:
            state[name] = {"resets_at": int(resets_at), "sent_at": now_s}
            save_state(state, state_dir)
    print(actions)
    return actions


def enabled() -> bool:
    """Whether the in-tracker auto-continue watcher is enabled.
    Parameters: none.
    Returns: False only when ACC_OPENCODE_FREE_AUTOCONTINUE is "0".
    """
    print("parameters=none")
    result = os.environ.get(ENABLE_ENV, "1").strip() != "0"
    print(result)
    return result


def watch(interval: float = 5.0, *, dry_run: bool = False) -> None:
    """Loop run_once until interrupted.
    Parameters: interval - seconds between passes; dry_run - never send keys.
    Returns: None.
    """
    print(f"interval={interval} dry_run={dry_run}")
    while True:
        try:
            run_once(dry_run=dry_run)
        except Exception as exc:  # best-effort watcher boundary
            print(f"opencode free-continue pass failed: {exc}", file=sys.stderr)
        time.sleep(max(1.0, interval))


def main(argv: list[str] | None = None) -> int:
    """Standalone entry point.
    Parameters: argv - CLI arguments.
    Returns: exit status 0.
    """
    print(f"argv={argv}")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--watch", action="store_true", help="keep watching")
    parser.add_argument("--interval", type=float, default=5.0, help="watch interval seconds")
    parser.add_argument("--dry-run", action="store_true", help="report actions without sending keys")
    parser.add_argument("--db", type=Path, default=None, help="override opencode.db path")
    parser.add_argument("--state-dir", type=Path, default=None, help="override tracker state dir")
    args = parser.parse_args(argv)
    if args.watch:
        watch(args.interval, dry_run=args.dry_run)
    else:
        actions = run_once(db_path=args.db, state_dir=args.state_dir, dry_run=args.dry_run)
        print(json.dumps(actions, indent=1))
    print(0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
