"""agent_status_publisher.py — pane question detection, goal clocks, provider errors and waits.
"""
from __future__ import annotations
import sys

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import acc_native
from antigravity_status import (
    ACTIVE as ANTIGRAVITY_WORKING, antigravity_footer_model, read_launch_status,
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
    pane_turn_in_progress,
    resolve_last_activity_at,
    require_task_start,
    strip_live_text_box_draft,
)
from pane_text import pane_in_history, pane_provider_error, pane_questions, pane_restart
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
    else:
        questions = pane_questions(pane_text)
        control = "codex" if kind in CODEX_TRANSCRIPT_KINDS else kind
        result = questions.get(control, False) if control in {"codex", "claude", "vibe"} else (
            questions["other"] or (kind == "antigravity" and questions["antigravity"])
        )
    print(result)
    return result


ATTENTION_PULSES_FILENAME = "attention_pulses.json"
DEFAULT_ATTENTION_TTL_SECONDS = 120.0
_RUNTIME_STARTED_AT = datetime.now(timezone.utc).isoformat()


def _goal_clock(*, grok: bool, home: Path | str, thread: str, **times: datetime | None) -> tuple[bool, datetime | None]:
    """Read a session's goal with the native library.

    Parameters: grok - whether Grok owns the session; home - its data folder; thread - its session ID;
        times - known times: now, task_started and session_started.
    Returns: whether a goal is active, and its start in UTC when known.
    """
    print(f"grok={grok} home={home} thread={thread} times={times}")
    active, started = acc_native.call(
        logger, "goal_clock", grok=grok, home=str(home), thread=thread,
        **{name: value.isoformat() if value is not None else None for name, value in times.items()},
    )
    result = (active, parse_iso_timestamp(started))
    print(result)
    return result


def grok_thread_goal_clock(registry_entry: dict[str, Any]) -> tuple[bool, datetime | None]:
    """Read the selected Grok session's goal and when it was made.

    Parameters: registry_entry - session metadata with runtime id and native home.
    Returns: active-goal flag and UTC creation instant, or no goal if unavailable.
    """
    print(f"registry_entry={object.__repr__(registry_entry)}")
    env = registry_entry.get("launch_env")
    env = env if isinstance(env, dict) else {}
    home = Path(str(env.get("GROK_HOME") or env.get("CODEX_HOME")
                    or os.environ.get("GROK_HOME") or Path.home() / ".grok")).expanduser()
    thread_id = str(registry_entry.get("runtime_session_id") or "").strip()
    result = _goal_clock(grok=True, home=home, thread=thread_id)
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
    print(f"registry_entry={object.__repr__(registry_entry)} now={now} task_started_at={task_started_at} "
          f"session_started_at={session_started_at}")
    result: tuple[bool, datetime | None] = (False, None)
    kind = str(registry_entry.get("kind") or "").strip().lower()
    env = registry_entry.get("launch_env")
    home = str(env.get("CODEX_HOME") or "").strip() if isinstance(env, dict) else ""
    if kind in CODEX_TRANSCRIPT_KINDS | {"grok"} and home:
        result = _goal_clock(
            grok=False, home=home, thread=str(registry_entry.get("runtime_session_id") or "").strip(),
            now=now, task_started=task_started_at, session_started=session_started_at,
        )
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


def claude_queued_reset_at(
    pane_text: str, *, now: datetime, fallback_zone: str = "", pane_state: dict[str, Any] | None = None,
) -> datetime | None:
    """Parse Claude Code's visible auto-continue reset time into a UTC deadline.

    Parameters: pane_text - terminal capture; now - observation time in UTC;
        fallback_zone - remembered IANA zone when scrolling hides the transcript reset notice;
        pane_state - optional mutable pane store updated with the observed zone.
    Returns: future UTC reset instant, or None without a visible Claude auto-continue footer.
    """
    print(f"pane_text=<redacted> now={now} fallback_zone={fallback_zone!r} pane_state={object.__repr__(pane_state)}")
    result: datetime | None = None
    restart = pane_restart(pane_text)
    if restart is not None:
        zone_name = restart["zone"] or fallback_zone
        if pane_state is not None and zone_name:
            pane_state["claude_reset_zone"] = zone_name
        tzinfo = None
        if zone_name:
            try:
                tzinfo = ZoneInfo(zone_name)
            except (ZoneInfoNotFoundError, ValueError):
                # Terminal text can name a zone that does not exist or is not a valid name.
                tzinfo = None
        if tzinfo is None:
            tzinfo = now.astimezone().tzinfo or timezone.utc
        local_candidate = now.astimezone(tzinfo).replace(
            hour=restart["hour"], minute=restart["minute"], second=0, microsecond=0)
        candidate = local_candidate.astimezone(timezone.utc)
        if candidate <= now:
            if (now - candidate) <= timedelta(minutes=2):
                candidate = None
            else:
                candidate = (local_candidate + timedelta(days=1)).astimezone(timezone.utc)
        result = candidate
    print(result)
    return result


def retained_scrolled_reset(
    pane_text: str, *, previous_pane: Mapping[str, Any], now: datetime,
) -> datetime | None:
    """Keep a pane-sourced auto-continue deadline while scrolling or capture hides the footer.

    Parameters: pane_text - current terminal capture; previous_pane - preceding poll's pane facts;
        now - reference UTC instant.
    Returns: retained future UTC deadline, or None when the live screen owns the current state.
    """
    print(f"pane_text=<redacted> previous_pane={object.__repr__(previous_pane)} now={now}")
    prior_reset = parse_iso_timestamp(previous_pane.get("queued_reset_at"))
    result: datetime | None = None
    if prior_reset is not None and prior_reset > now:
        if not pane_text.strip():
            result = prior_reset
        elif (
            previous_pane.get("pane_reset_active")
            and (pane_in_history(pane_text) or not live_text_box_present(pane_text))
            and not pane_turn_in_progress(pane_text)
        ):
            result = prior_reset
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
        result = pane_provider_error(pane_text)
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
    print(
        f"decision={decision}, pane_text=<redacted>, reset_at={reset_at}, "
        f"previous_pane={object.__repr__(previous_pane)}, pane_state={object.__repr__(pane_state)}, "
        f"limit_timer={limit_timer}, now={now}, native_turn_active={native_turn_active}",
        file=sys.stderr,
    )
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
    pane_reset = reset_at is not None
    if (
        reset_at is None
        and decision.phase not in {PHASE_DRAFT, PHASE_INTERRUPTED}
        and decision.reason not in {"in-flight-footer", "completed-hook"}
    ):
        retained = retained_scrolled_reset(pane_text, previous_pane=previous_pane, now=now)
        if retained is not None:
            reset_at = retained
            pane_reset = bool(previous_pane.get("pane_reset_active"))
            prior_zone = str(previous_pane.get("claude_reset_zone") or "")
            if prior_zone and not pane_state.get("claude_reset_zone"):
                pane_state["claude_reset_zone"] = prior_zone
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
            pane_reset = False
            pane_state.pop("claude_reset_zone", None)
    else:
        pane_reset = False
        pane_state.pop("queued_reset_at", None)
        pane_state.pop("claude_reset_zone", None)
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
        pane_reset = False
        pane_state.pop("claude_reset_zone", None)
    pane_state["rate_wait_active"] = decision.phase == "RATE"
    pane_state["pane_reset_active"] = bool(pane_reset and decision.phase == "RATE")
    result = decision, reset_at
    print(result)
    return result
