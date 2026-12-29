"""Persist Antigravity quota reset deadlines and auto-continue idle panes after reset."""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

from agent_phase_resolve import PHASE_ATTN, PHASE_RUNNING, live_text_box_has_draft
from agent_workflow_status import read_workflow_request_time, workflow_request_source
from stale_pane_monitor import capture_pane_tail
from tracker_sessions import BOOT_CONTINUATION_PROMPT

STATE_FILENAME = "antigravity_quota_continue.json"
MAX_RESUME_WINDOW_SECONDS = 24 * 3600

_QUOTA_RESET_RE = re.compile(
    r"(?:Individual\s+)?quota\s+reached[^\n]*?Resets\s+in\s+"
    r"(?:(?P<h>\d+)\s*h\s*)?(?:(?P<m>\d+)\s*m\s*)?(?:(?P<s>\d+)\s*s)?",
    re.IGNORECASE,
)
_ERROR_ID_RE = re.compile(r"Error\s+ID:\s*([A-Za-z0-9_.-]+)")
_IDLE_FOOTER_RE = re.compile(r"(?:\?\s+for\s+shortcuts|accept-edits)")


def auto_continue_enabled() -> bool:
    """Tell whether Antigravity quota countdown and auto-continue are enabled.

    Parameters: none.
    Returns: False only when ACC_ANTIGRAVITY_QUOTA_AUTOCONTINUE is "0".
    """
    print("parameters=none", file=sys.stderr)
    result = os.environ.get("ACC_ANTIGRAVITY_QUOTA_AUTOCONTINUE", "1").strip() != "0"
    print(result, file=sys.stderr)
    return result


def parse_quota_reset(pane_text: str) -> tuple[int, str] | None:
    """Extract the reset countdown and optional Error ID from an Antigravity quota notice.

    Parameters: pane_text - captured terminal text.
    Returns: (seconds_until_reset, error_id) when a positive quota reset is visible, else None.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    lines = [line.strip() for line in (pane_text or "").splitlines() if line.strip()][-40:]
    tail = "\n".join(lines)
    matches = list(_QUOTA_RESET_RE.finditer(tail))
    if not matches:
        print(None, file=sys.stderr)
        return None
    match = matches[-1]
    hours = int(match.group("h") or 0)
    minutes = int(match.group("m") or 0)
    seconds = int(match.group("s") or 0)
    total = hours * 3600 + minutes * 60 + seconds
    if total <= 0:
        print(None, file=sys.stderr)
        return None
    after = tail[match.end():]
    err_match = _ERROR_ID_RE.search(after[:200])
    error_id = err_match.group(1) if err_match else ""
    result = (total, error_id)
    print(result, file=sys.stderr)
    return result


def _state_path(state_dir: Path) -> Path:
    """Return the persisted Antigravity quota wait ledger path.

    Parameters: state_dir - tracker state directory.
    Returns: path to antigravity_quota_continue.json.
    """
    print(f"state_dir={state_dir}", file=sys.stderr)
    result = Path(state_dir) / STATE_FILENAME
    print(result, file=sys.stderr)
    return result


def _load_state(state_dir: Path) -> dict[str, dict[str, Any]]:
    """Load persisted Antigravity quota waits without failing on missing or corrupt files.

    Parameters: state_dir - tracker state directory.
    Returns: mapping of ACC session_id to wait metadata.
    """
    print(f"state_dir={state_dir}", file=sys.stderr)
    path = _state_path(state_dir)
    result: dict[str, dict[str, Any]] = {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        sessions = doc.get("sessions") if isinstance(doc, dict) else None
        if isinstance(sessions, dict):
            result = {
                str(k): dict(v) for k, v in sessions.items()
                if isinstance(k, str) and isinstance(v, dict)
            }
    except (OSError, ValueError):
        pass
    print(f"count={len(result)}", file=sys.stderr)
    return result


def _save_state(state_dir: Path, sessions: dict[str, dict[str, Any]]) -> bool:
    """Atomically save the Antigravity quota wait ledger.

    Parameters: state_dir - tracker state directory; sessions - wait records by session_id.
    Returns: True when written successfully, else False.
    """
    print(f"state_dir={state_dir} count={len(sessions)}", file=sys.stderr)
    path = _state_path(state_dir)
    tmp = path.with_suffix(".json.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"sessions": sessions}, indent=2, sort_keys=True) + "\n"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.replace(tmp, path)
        print(True, file=sys.stderr)
        return True
    except OSError:
        print(False, file=sys.stderr)
        return False


def _composer_idle_and_empty(pane_text: str) -> bool:
    """Check that an Antigravity pane is at its idle prompt with no typed user draft.

    Parameters: pane_text - captured terminal text.
    Returns: True when the idle footer is visible and no user draft is present.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    lines = [line.strip() for line in (pane_text or "").splitlines() if line.strip()]
    footer = "\n".join(lines[-3:])
    result = bool(lines and _IDLE_FOOTER_RE.search(footer) and not live_text_box_has_draft(pane_text))
    print(result, file=sys.stderr)
    return result


def antigravity_queued_reset_at(
    reg: Mapping[str, Any],
    pane_text: str,
    *,
    now: datetime,
    state_dir: Path | None,
    turn_active: bool,
) -> datetime | None:
    """Track an Antigravity quota reset deadline persistently without drifting across polls or reboots.

    Parameters: reg - ACC session registry row; pane_text - current terminal capture;
        now - reference UTC instant; state_dir - tracker state directory;
        turn_active - whether the session currently has an active turn.
    Returns: future UTC reset datetime while waiting for auto-continue, else None.
    """
    print(f"reg=<private> pane_text=<redacted> now={now} state_dir={state_dir} turn_active={turn_active}",
          file=sys.stderr)
    session_id = str(reg.get("id") or "").strip()
    tmux_name = str(reg.get("tmux_name") or "").strip()
    if not auto_continue_enabled() or not session_id or state_dir is None:
        print(None, file=sys.stderr)
        return None
    sessions = _load_state(state_dir)
    existing = sessions.get(session_id)
    now_ts = now.timestamp()
    if turn_active:
        if existing is not None and existing.get("sent_at") is None:
            sessions.pop(session_id, None)
            _save_state(state_dir, sessions)
        print(None, file=sys.stderr)
        return None
    parsed = parse_quota_reset(pane_text)
    if parsed is not None:
        seconds, error_id = parsed
        same_error = (
            existing is not None
            and ((bool(error_id) and existing.get("error_id") == error_id)
                 or (not error_id and existing.get("sent_at") is None))
        )
        if not same_error:
            existing = {
                "tmux_name": tmux_name,
                "resets_at": math.ceil(now_ts + seconds),
                "observed_at": now_ts,
                "error_id": error_id,
                "sent_at": None,
            }
            sessions[session_id] = existing
            _save_state(state_dir, sessions)
    if existing is None or existing.get("sent_at") is not None:
        print(None, file=sys.stderr)
        return None
    resets_at = existing.get("resets_at")
    if not isinstance(resets_at, (int, float)) or resets_at <= now_ts:
        print(None, file=sys.stderr)
        return None
    result = datetime.fromtimestamp(resets_at, timezone.utc)
    print(result, file=sys.stderr)
    return result


def _send_continuation(tmux_name: str, prompt: str) -> bool:
    """Send a literal continuation prompt and Enter to an idle Antigravity tmux pane.

    Parameters: tmux_name - exact ACC tmux session name; prompt - continuation prompt text.
    Returns: True when tmux accepted both key sequences.
    """
    print(f"tmux_name={tmux_name} prompt=<redacted>", file=sys.stderr)
    target = f"={tmux_name}:0.0"
    try:
        typed = subprocess.run(
            ["tmux", "send-keys", "-t", target, "-l", "--", prompt],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=2, check=False,
        )
        if typed.returncode != 0:
            print(False, file=sys.stderr)
            return False
        time.sleep(0.2)
        submitted = subprocess.run(
            ["tmux", "send-keys", "-t", target, "Enter"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=2, check=False,
        )
        result = submitted.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        result = False
    print(result, file=sys.stderr)
    return result


def continue_due_antigravity_sessions(
    entries: list[Any],
    registry_rows: list[dict[str, Any]],
    *,
    now: datetime,
    state_dir: Path,
    capture_pane: Callable[[str], str | None] | None = None,
    tmux_has_session: Callable[[str], bool] | None = None,
) -> list[str]:
    """Submit a one-shot continuation to idle Antigravity panes whose quota reset has elapsed.

    Parameters: entries - published status entries for this tick; registry_rows - ACC session rows;
        now - reference UTC instant; state_dir - tracker state directory;
        capture_pane - optional pane capture override; tmux_has_session - optional live probe.
    Returns: list of tmux session names that were continued.
    """
    print(f"entries={len(entries)} registry_rows={len(registry_rows)} now={now} state_dir={state_dir}",
          file=sys.stderr)
    if not auto_continue_enabled():
        print([], file=sys.stderr)
        return []
    sessions = _load_state(state_dir)
    if not sessions:
        print([], file=sys.stderr)
        return []
    by_tmux = {
        str(row.get("tmux_name") or "").strip(): row
        for row in registry_rows if row.get("tmux_name")
    }
    now_ts = now.timestamp()
    capture = capture_pane or capture_pane_tail
    continued: list[str] = []
    dirty = False
    for entry in entries:
        if getattr(entry, "kind", "") != "antigravity":
            continue
        tmux_name = str(getattr(entry, "tmux_name", "") or "").strip()
        if not tmux_name or getattr(entry, "phase", "") in {PHASE_RUNNING, PHASE_ATTN}:
            continue
        row = by_tmux.get(tmux_name)
        session_id = str((row or {}).get("id") or "").strip()
        record = sessions.get(session_id)
        if not record or record.get("sent_at") is not None:
            continue
        resets_at = record.get("resets_at")
        if not isinstance(resets_at, (int, float)) or resets_at > now_ts:
            continue
        if now_ts - resets_at > MAX_RESUME_WINDOW_SECONDS:
            sessions.pop(session_id, None)
            dirty = True
            continue
        if tmux_has_session is not None and not tmux_has_session(tmux_name):
            continue
        plan = workflow_request_source(row) if row else None
        observed_ns = int(float(record.get("observed_at") or 0) * 1_000_000_000)
        if plan is not None and read_workflow_request_time(plan) > observed_ns:
            sessions.pop(session_id, None)
            dirty = True
            continue
        pane_text = capture(tmux_name) or ""
        if not _composer_idle_and_empty(pane_text):
            continue
        record["sent_at"] = now_ts
        record["tmux_name"] = tmux_name
        if not _save_state(state_dir, sessions):
            record["sent_at"] = None
            continue
        if _send_continuation(tmux_name, BOOT_CONTINUATION_PROMPT):
            continued.append(tmux_name)
        else:
            record["sent_at"] = None
            _save_state(state_dir, sessions)
    if dirty:
        _save_state(state_dir, sessions)
    print(continued, file=sys.stderr)
    return continued
