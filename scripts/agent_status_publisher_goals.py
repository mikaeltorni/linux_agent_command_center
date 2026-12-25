"""agent_status_publisher.py — pane question detection, goal clocks, provider errors and waits.
"""
from __future__ import annotations
import sys

import json
import os
import re
import sqlite3
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from antigravity_status import (
    ACTIVE as ANTIGRAVITY_WORKING, antigravity_footer_model, antigravity_question_picker, read_launch_status,
)
from agent_phase_resolve import (
    PHASE_DONE,
    PHASE_DRAFT,
    PHASE_ATTN,
    DEFAULT_IDLE_DONE_THRESHOLD_SECONDS,
    DEFAULT_INACTIVE_DONE_SECONDS,
    LifecycleDecision,
    PHASE_INTERRUPTED,
    PHASE_RUNNING,
    PHASE_STOPPED,
    POSITIVE_RUN_EVIDENCE_REASONS,
    REASON_RECENT_PANE_ACTIVITY,
    codex_footer_elapsed_seconds,
    codex_footer_reasoning_effort,
    live_text_box_present,
    live_text_box_has_draft,
    pane_has_active_goal,
    pane_completed_footer,
    resolve_last_activity_at,
    resolve_lifecycle_decision,
    require_task_start,
    strip_live_text_box_draft,
)
from rate_limit_timer import (
    codex_weekly_restrictions,
    is_rate_limit_error,
    provider_quota_exhausted,
    read_status as read_rate_limit_status,
    terminal_banners_for_entries,
    timer_for_kind,
    window_phase,
)
from stale_pane_monitor import (
    _agents_by_feature_key,
    capture_pane_tail,
    codex_resume_seconds,
    list_acc_tmux_session_starts,
    list_live_acc_tmux_names,
    stale_pane_message,
    pane_model_at_capacity,
    parse_iso_timestamp,
)
from session_prompt_history import CODEX_TRANSCRIPT_KINDS, vibe_goal_for_session, vibe_session_effort




def claude_permission_prompt(pane_text: str) -> bool:
    """Detect an open Claude permission dialog at the bottom of the pane.

    Parameters: pane_text - captured pane text.
    Returns: whether a selected option is followed by the closing cancel shortcut.
    """
    print("pane_text=<redacted>")
    lines = [line for line in pane_text.splitlines() if line.strip()]
    # Only the last lines count, so a quoted dialog above the input box is ignored.
    result = bool(
        _CLAUDE_CANCEL_CONTROL.search(" ".join(line.strip() for line in lines[-3:]))
        and _CLAUDE_SELECTED_OPTION.search("\n".join(lines[-12:]))
    )
    print(result)
    return result


def pane_awaits_answer(
    kind: str, pane_text: str, previous: bool, native_state: str | None = None,
) -> bool:
    """Detect terminal-local question controls or retain the last successful capture.

    Parameters: kind - harness kind; pane_text - captured pane and nearby output;
        previous - preceding pane wait if capture is missing; native_state - latest launch status.
    Returns: whether this terminal is blocked on a user response.
    """
    print(f"kind={kind} pane_text=<redacted> previous={previous} native_state={native_state}")
    if native_state in {"reviewing", "idle", "error"}:
        result = native_state == "reviewing"
    elif not pane_text.strip():
        result = previous
    elif kind == "antigravity" and antigravity_question_picker(pane_text):
        result = True
    elif kind == "vibe":
        # A completed picker can remain above a newer status line in the same frame.
        live = re.split(r"(?m)^[ \t]*(?:[▾▸▼]\s+)?Answered\b", pane_text)[-1]
        result = bool(_VIBE_INPUT_LINE.search(live) and _VIBE_QUESTION_CHROME.search(live))
    else:
        tail = "\n".join([line for line in pane_text.splitlines() if line.strip()][-8:])
        if kind in CODEX_TRANSCRIPT_KINDS:
            result = bool(_CODEX_QUESTION_CONTROL.search(tail))
        elif kind == "claude":
            result = bool(_CLAUDE_QUESTION_CONTROL.search(tail)) or claude_permission_prompt(pane_text)
        else:
            result = bool(_NATIVE_QUESTION_STATUS.search(tail))
    print(result)
    return result


ATTENTION_PULSES_FILENAME = "attention_pulses.json"
DEFAULT_ATTENTION_TTL_SECONDS = 120.0
_RUNTIME_STARTED_AT = datetime.now(timezone.utc).isoformat()


def _parse_grok_goal_clock(goal_state: Any) -> tuple[bool, datetime | None]:
    """Resolve active goal timing from Grok's native goal state.

    Parameters: goal_state - decoded per-session goal JSON, possibly malformed.
    Returns: active-goal flag and parsed UTC creation instant, when available.
    """
    print(f"goal_state={goal_state}")
    result = (False, None)
    if isinstance(goal_state, dict) and goal_state.get("status") == "active":
        result = (True, parse_iso_timestamp(goal_state.get("created_at")))
    print(result)
    return result


def grok_thread_goal_clock(registry_entry: dict[str, Any]) -> tuple[bool, datetime | None]:
    """Read the selected Grok session's native goal creation clock.

    Parameters: registry_entry - session metadata with runtime id and native home.
    Returns: active-goal flag and UTC creation instant, or no goal if unavailable.
    """
    print(f"registry_entry={registry_entry}")
    result = (False, None)
    thread_id = str(registry_entry.get("runtime_session_id") or "").strip()
    env = registry_entry.get("launch_env") or {}
    home = Path(str(env.get("GROK_HOME") or env.get("CODEX_HOME")
                    or os.environ.get("GROK_HOME") or Path.home() / ".grok")).expanduser()
    # Use only the exact runtime id; parent/subagent goal state belongs to a
    # different clock. The encoded launch directory can outlive cwd changes.
    if thread_id and Path(thread_id).name == thread_id:
        try:
            for project_dir in (home / "sessions").glob("*"):
                state_file = project_dir / thread_id / "goal" / "state.json"
                if state_file.is_file():
                    result = _parse_grok_goal_clock(json.loads(state_file.read_text(encoding="utf-8")))
                    break
        except (OSError, ValueError, TypeError) as exc:
            print(f"Grok goal clock unavailable: {exc}")
    print(result)
    return result


def codex_thread_goal_clock(
    registry_entry: dict[str, Any], now: datetime | None = None,
    task_started_at: datetime | None = None, session_started_at: datetime | None = None,
) -> tuple[bool, datetime | None]:
    """Read the selected account thread's active goal and accumulated runtime.

    Parameters: registry_entry - session metadata; now - observation time;
        task_started_at - current turn start; session_started_at - terminal start.
    Returns: active-goal flag and synthetic start for accumulated active time, if available.
    """
    print(f"registry_entry={object.__repr__(registry_entry)} now={now} task_started_at={task_started_at} session_started_at={session_started_at}")
    result = (False, None)
    kind = str(registry_entry.get("kind") or "").strip().lower()
    thread_id = str(registry_entry.get("runtime_session_id") or "").strip()
    env = registry_entry.get("launch_env")
    home = str(env.get("CODEX_HOME") or "").strip() if isinstance(env, dict) else ""
    if kind in {"codex", "qwen", "openrouter", "nvidia", "api", "grok"} and thread_id and home:
        database = Path(home) / "goals_1.sqlite"
        if database.is_file():
            try:
                with closing(sqlite3.connect(
                    f"{database.as_uri()}?mode=ro", uri=True, timeout=0.1
                )) as connection:
                    columns = {row[1] for row in connection.execute("PRAGMA table_info(thread_goals)")}
                    clock_columns = ("time_used_seconds, updated_at_ms" if {"time_used_seconds", "updated_at_ms"} <= columns else "NULL, NULL")
                    row = connection.execute(
                        f"SELECT status, {clock_columns} FROM thread_goals WHERE thread_id = ?",
                        (thread_id,),
                    ).fetchone()
                if row is not None and row[0] == "active":
                    result = (True, None)
                    if row[1] is not None and row[2] is not None and now is not None and task_started_at is not None:
                        updated = datetime.fromtimestamp(int(row[2]) / 1000, timezone.utc)
                        baseline = max(moment for moment in (updated, task_started_at, session_started_at) if moment is not None)
                        elapsed = max(0, int(row[1])) + max(0, (now - baseline).total_seconds())
                        result = (True, now - timedelta(seconds=elapsed))
            except (sqlite3.Error, ValueError, TypeError, OverflowError, OSError) as exc:
                print(f"goal clock unavailable: {exc}")
    print(result)
    return result


def codex_thread_has_active_goal(registry_entry: dict[str, Any]) -> bool:
    """Read whether the exact selected account thread is pursuing a goal.

    Parameters: registry_entry - session metadata with runtime thread and account home.
    Returns: True only when that thread's native goal is active.
    """
    print(f"registry_entry={object.__repr__(registry_entry)}")
    result = codex_thread_goal_clock(registry_entry)[0]
    print(result)
    return result


_CLAUDE_AUTO_CONTINUE_RE = re.compile(
    r"^\s*Continuing automatically at\s+"
    r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<ampm>am|pm)?"
    r"(?:\s*\((?P<tz>[A-Za-z0-9_/+.-]+)\))?"
    r"\s*·\s*esc to cancel\b",
    re.IGNORECASE,
)
_CLAUDE_RESET_TZ_RE = re.compile(
    r"\bresets\b[^(\n]*\((?P<tz>[A-Za-z0-9_/+.-]+)\)",
    re.IGNORECASE,
)


def claude_queued_reset_at(pane_text: str, *, now: datetime) -> datetime | None:
    """Parse Claude Code's visible auto-continue reset time into a UTC deadline.

    Parameters: pane_text - terminal capture; now - observation time in UTC.
    Returns: future UTC reset instant, or None without a visible Claude auto-continue footer.
    """
    print(f"pane_text=<redacted> now={now}")
    result: datetime | None = None
    lines = (pane_text or "").splitlines()[-32:]
    match = None
    for line in reversed(lines[-20:]):
        match = _CLAUDE_AUTO_CONTINUE_RE.search(line)
        if match is not None:
            break
    if match is not None:
        hour = int(match.group("hour"))
        minute = int(match.group("minute") or 0)
        ampm = (match.group("ampm") or "").lower()
        valid = 0 <= minute <= 59 and (
            (1 <= hour <= 12) if ampm else (match.group("minute") is not None and 0 <= hour <= 23)
        )
        if valid:
            if ampm == "am":
                hour = 0 if hour == 12 else hour
            elif ampm == "pm":
                hour = 12 if hour == 12 else hour + 12
            tz_name = match.group("tz") or ""
            if not tz_name:
                for line in reversed(lines):
                    tz_match = _CLAUDE_RESET_TZ_RE.search(line)
                    if tz_match is not None:
                        tz_name = tz_match.group("tz")
                        break
            tzinfo = None
            if tz_name:
                try:
                    tzinfo = ZoneInfo(tz_name)
                except ZoneInfoNotFoundError:
                    tzinfo = None
            if tzinfo is None:
                tzinfo = now.astimezone().tzinfo or timezone.utc
            local_now = now.astimezone(tzinfo)
            local_candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            candidate = local_candidate.astimezone(timezone.utc)
            if candidate <= now:
                if (now - candidate) <= timedelta(minutes=2):
                    candidate = None
                else:
                    candidate = (local_candidate + timedelta(days=1)).astimezone(timezone.utc)
            result = candidate
    print(result)
    return result


def queued_reset_at(pane_text: str, *, now: datetime) -> datetime | None:
    """Read Codex's visible auto-continue countdown as an absolute reset instant.

    The pane itself owns this deadline. Its workspace limit can differ from the
    account-wide 5h window published by the rate-limit poller.

    Parameters: pane_text - terminal capture; now - observation time.
    Returns: the future resume time or None without a positive countdown.
    """
    print(f"pane_text=<redacted> now={now}")
    seconds = codex_resume_seconds(pane_text)
    try:
        result = now + timedelta(seconds=seconds) if seconds else None
    except OverflowError:
        result = None
    print(result)
    return result



def provider_error_message(pane_text: str) -> str | None:
    """Read an actual provider error notice without matching task prose.

    Parameters: pane_text - captured terminal output.
    Returns: matching error notice, or None.
    """
    print("pane_text=<redacted>")
    result = stale_pane_message(pane_text)
    if result is None:
        for line in pane_text.splitlines()[-32:]:
            if re.match(
                r"^\s*(?:(?:■\s*|Error:\s*)(?:API Error|unexpected status|rate limit|"
                r"usage limit|insufficient (?:quota|credits)|quota exceeded|"
                r"error communicating with (?:the )?(?:API|server)|"
                r"stream disconnected|request failed|HTTP\s+[45]\d\d)|API Error:|"
                r"⚠\s+Usage limit reached\b|"
                r"(?:⎿\s*)?(?:you['’]ve|you have) hit your (?:\S+\s+)?limit\b)",
                line, re.IGNORECASE,
            ):
                result = line.strip()
    print(None if result is None else "<provider message redacted>")
    return result


def resolve_provider_wait(
    decision: LifecycleDecision, *, pane_text: str, reset_at: datetime | None,
    previous_pane: dict[str, Any], pane_state: dict[str, Any], limit_timer: Any,
    now: datetime, native_turn_active: bool = False,
) -> tuple[LifecycleDecision, datetime | None]:
    """Own provider-block classification and the frozen-countdown deadline.

    Thin wrapper delegating to _resolve_provider_wait_impl.
    Parameters: decision, pane_text, reset_at, previous_pane, pane_state, limit_timer, now, native_turn_active.
    Returns: the _resolve_provider_wait_impl result.
    """
    print(f"decision={decision}, pane_text={pane_text}, reset_at={reset_at}, previous_pane={previous_pane}, pane_state={pane_state}, limit_timer={limit_timer}, now={now}, native_turn_active={native_turn_active}", file=sys.stderr)
    _result = _resolve_provider_wait_impl(decision, pane_text=pane_text, reset_at=reset_at, previous_pane=previous_pane, pane_state=pane_state, limit_timer=limit_timer, now=now, native_turn_active=native_turn_active)
    print(_result, file=sys.stderr)
    return _result

def _resolve_provider_wait_impl(
    decision: LifecycleDecision, *, pane_text: str, reset_at: datetime | None,
    previous_pane: dict[str, Any], pane_state: dict[str, Any], limit_timer: Any,
    now: datetime, native_turn_active: bool = False,
) -> tuple[LifecycleDecision, datetime | None]:
    """Own provider-block classification and the frozen-countdown deadline.

    Parameters: decision - ordinary lifecycle result; pane_text - live capture;
        reset_at - parsed countdown deadline; previous_pane - preceding tick;
        pane_state - mutable deadline memory; limit_timer - account block;
        now - reference UTC instant; native_turn_active - bound native open turn.
    Returns: provider-aware decision and future queued deadline, if any.
    """
    print(f"decision={decision} pane_text=<redacted> reset_at={reset_at} "
          f"previous_pane={object.__repr__(previous_pane)} pane_state={object.__repr__(pane_state)} "
          f"limit_timer={limit_timer} now={now} native_turn_active={native_turn_active}")
    expired = False
    provider_error = provider_error_message(pane_text)
    prior_limit = parse_iso_timestamp(previous_pane.get("rate_limit_deadline"))
    prior_reset = parse_iso_timestamp(previous_pane.get("queued_reset_at"))
    if not pane_text.strip() and reset_at is None and prior_reset is not None and prior_reset > now:
        reset_at = prior_reset
    if limit_timer is not None and limit_timer.deadline > now.timestamp():
        pane_state["rate_limit_deadline"] = datetime.fromtimestamp(
            limit_timer.deadline, timezone.utc
        ).isoformat()
        pane_state["rate_limit_error"] = provider_error
    elif prior_limit is not None and prior_limit <= now:
        # Only release the error that accompanied this account's old block.
        expired = provider_error == previous_pane.get("rate_limit_error")
        if not expired:
            pane_state.pop("rate_limit_deadline", None)
            pane_state.pop("rate_limit_error", None)
    if reset_at is not None:
        if prior_reset is not None:
            reset_at = min(reset_at, prior_reset)
        if limit_timer is not None and limit_timer.deadline > now.timestamp():
            polled_reset = datetime.fromtimestamp(limit_timer.deadline, timezone.utc)
            if abs((reset_at - polled_reset).total_seconds()) <= 900:
                reset_at = min(reset_at, polled_reset)
        pane_state["queued_reset_at"] = reset_at.isoformat()
        expired = expired or reset_at <= now
        if reset_at <= now:
            reset_at = None
    else:
        pane_state.pop("queued_reset_at", None)
    finished_work = decision.phase == PHASE_DONE and (
        decision.reason in {"completed-footer", "completed-hook"}
        or bool(pane_completed_footer(pane_text))
    )
    if reset_at is not None and decision.phase not in {PHASE_DRAFT, PHASE_INTERRUPTED}:
        decision = LifecycleDecision("RATE", "auto-continue-reset")
    elif not finished_work and decision.phase not in {PHASE_DRAFT, PHASE_INTERRUPTED}:
        if limit_timer is not None and not (
            native_turn_active and decision.phase == PHASE_RUNNING and not provider_error
        ):
            # Account quota describes the next request's availability; an
            # exact native turn can still be working. A visible wait/error
            # remains authoritative for this particular terminal.
            decision = LifecycleDecision("RATE", "rate-limit-poller")
            if reset_at is None and limit_timer.deadline > now.timestamp():
                # A session queued on a blocked account shows no auto-continue
                # countdown of its own yet, so the account window's reset is
                # the only deadline the tile and window can count down to.
                # Credit blocks carry deadline 0 and stay countdown-free.
                reset_at = datetime.fromtimestamp(limit_timer.deadline, timezone.utc)
                pane_state["queued_reset_at"] = reset_at.isoformat()
        elif not expired and provider_error and is_rate_limit_error(provider_error):
            # A provider can leave the turn open and the spinner visible while
            # it waits to retry. The terminal's own quota error wins.
            decision = LifecycleDecision("RATE", "provider-error")
        elif (not pane_text.strip() and previous_pane.get("rate_wait_active")
              and not expired and (prior_reset is None or prior_reset > now)):
            decision = LifecycleDecision("RATE", "provider-wait-capture-unavailable")
        elif expired and decision.reason not in {"in-flight-footer", "active-turn-hook"}:
            decision = LifecycleDecision(PHASE_DONE, "rate-limit-reset")
        elif provider_error and decision.reason not in {"completed-footer", "in-flight-footer", "active-turn-hook"}:
            decision = LifecycleDecision("RATE", "provider-error")
    if decision.phase == PHASE_INTERRUPTED:
        # A retry clock describes quota availability, not resumed work.
        reset_at = None
    pane_state["rate_wait_active"] = decision.phase == "RATE"
    result = decision, reset_at
    print(result)
    return result
