"""Publish ACC-owned agent lifecycle status snapshots and drive Kitty outlines.

The tracker runs :func:`publish_agent_status_tick` in a dedicated polling
worker so process scans, log watching, and TTS cannot delay input detection.
Consumers (phrase_automation badges, other tools) read the on-disk snapshot
under ``CODEX_AGENT_TRACKER_STATE_DIR`` and never own outline I/O.

Snapshot shape (additive/forward-compatible)::

    {
      "updated_at": "<iso>",
      "entries": [ {key, phase, last_activity_at, last_activity_ago,
                    project_path, worktree_path, last_change_at, last_change_ago,
                    run_started_at, run_active, paused_elapsed_seconds,
                    run_token, kind, tmux_name, note_id, active_turn}, ... ],
      "by_note_id": { "<note_id>": {phase, last_activity_at, ...} },
      "by_tmux": { "<tmux_name>": { ... } }
    }
"""

from __future__ import annotations

import hashlib
import fcntl
import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing, contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

import agent_phase_resolve as _agent_phase_resolve_module
import kitty_outline as _kitty_outline_module
from acc_cli_windows import remember_finished_cli_windows
from acc_logging_utils import get_logger, log_call
from agent_activity_age import (
    TASK_COLORS,
    ActivityAgeBanner,
    activity_age_text,
    activity_ages_for_entries,
)
from agent_note_tags import note_tags_for_entries
from agent_task_estimation import TaskTimeHistory, attach_task_estimates, task_time_dimensions
from antigravity_status import (
    ACTIVE as ANTIGRAVITY_WORKING, antigravity_footer_model, antigravity_question_picker, read_launch_status,
)
from tracker_sessions import read_task_category, save_observed_reasoning_efforts
from agent_workflow_status import assigned_workflow_path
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
from opencode_status import active_goal, native_turn, sync_terminal_clocks
from agent_run_start import (
    resolve_display_run_started_at, resolve_paused_run_clock, resolve_run_started_at,
    run_phase_is_active,
)
from agent_work_history import (
    WorkHistory,
    load_work_history,
    resolve_last_worked_at,
    run_evidence_survives_startup,
)
from kitty_outline import (
    KittyOutlineSync,
    OutlineNoteInput,
    outline_notes_from_status_entries,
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
    list_acc_tmux_session_starts,
    list_live_acc_tmux_names,
    stale_pane_message,
    pane_model_at_capacity,
)
from codex_account_instances import preferred_codex_instance, selected_instance_id
import codex_failover
from acc_daily_runtime import RuntimeLedger
from worktree_activity import newest_change_epochs
from worktree_behind import WorktreeBehindCache, compute_unpushed_commits
from session_prompt_history import CODEX_TRANSCRIPT_KINDS, vibe_goal_for_session, vibe_session_effort
from session_skills import attach_session_skills
from session_worktree import latest_worktree_for_kind, workflow_review_worktrees

_worktree_behind_cache = WorktreeBehindCache()
_review_commits_cache = WorktreeBehindCache(ttl_seconds=5, compute_count=compute_unpushed_commits)
_SESSION_WORKTREE_KINDS = frozenset(
    {"antigravity", "api", "claude", "codex", "grok", "nvidia", "openrouter", "qwen", "vibe"}
)

logger = get_logger(__name__)

SNAPSHOT_FILENAME = "agent_status_snapshot.json"
READINESS_FIELDS = (
    "ready_completed_at", "ready_run_seen", "ready_footer_last",
    "display_run_started_at", "awaiting_user_answer", "native_review", "run_clock",
    "rate_wait_active", "queued_reset_at", "model_at_capacity",
)
AWAITING_USER_ANSWER = "awaiting-user-answer"
_VIBE_INPUT_LINE = re.compile(
    r"^\s*[\u2800-\u28ff]+\s+User input required(?:…|\.\.\.)\s*\(",
    re.MULTILINE,
)
_VIBE_QUESTION_CHROME = re.compile(
    r"^\s*■\s+Asking \d+ questions?\b|^\s*│[^\n]*Enter (?:select|submit)[^\n]*Esc cancel",
    re.MULTILINE,
)
_CODEX_QUESTION_CONTROL = re.compile(r"\benter to submit (?:answer|all)\b", re.IGNORECASE)
_CLAUDE_QUESTION_CONTROL = re.compile(
    r"\benter to (?:select|submit|confirm)\b.*\besc to cancel\b", re.IGNORECASE
)
_NATIVE_QUESTION_STATUS = re.compile(
    r"^\s*[│┃◦•⠋ ]*\s*(?:waiting for (?:your answer|user input)|user input required)[.!… ]*$",
    re.IGNORECASE | re.MULTILINE,
)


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
        result = bool(_VIBE_INPUT_LINE.search(pane_text) and _VIBE_QUESTION_CHROME.search(pane_text))
    else:
        tail = "\n".join([line for line in pane_text.splitlines() if line.strip()][-8:])
        if kind in CODEX_TRANSCRIPT_KINDS:
            result = bool(_CODEX_QUESTION_CONTROL.search(tail))
        elif kind == "claude":
            result = bool(_CLAUDE_QUESTION_CONTROL.search(tail))
        else:
            result = bool(_NATIVE_QUESTION_STATUS.search(tail))
    print(result)
    return result


ATTENTION_PULSES_FILENAME = "attention_pulses.json"
DEFAULT_ATTENTION_TTL_SECONDS = 120.0
_RUNTIME_STARTED_AT = datetime.now(timezone.utc).isoformat()
_AUTO_CONTINUE_RE = re.compile(r"Resuming in\s+((?:(?:\d+)\s*[dhms]\s*)+)")
_DURATION_PART_RE = re.compile(r"(\d+)\s*([dhms])")


def _parse_grok_goal_clock(goal_state: Any) -> tuple[bool, datetime | None]:
    """Resolve active goal timing from Grok's native goal state.

    Parameters: goal_state - decoded per-session goal JSON, possibly malformed.
    Returns: active-goal flag and parsed UTC creation instant, when available.
    """
    print(f"goal_state={goal_state}")
    result = (False, None)
    if isinstance(goal_state, dict) and goal_state.get("status") == "active":
        result = (True, _parse_iso(goal_state.get("created_at")))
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


def queued_reset_at(pane_text: str, *, now: datetime) -> datetime | None:
    """Read Codex's visible auto-continue countdown as an absolute reset instant.

    The pane itself owns this deadline. Its workspace limit can differ from the
    account-wide 5h window published by the rate-limit poller.

    Parameters: pane_text - terminal capture; now - observation time.
    Returns: the future resume time or None without a positive countdown.
    """
    print(f"pane_text=<redacted> now={now}")
    tail = "\n".join(pane_text.splitlines()[-32:])
    if "Auto-continue is enabled" not in tail:
        print(None)
        return None
    matches = list(_AUTO_CONTINUE_RE.finditer(tail))
    if not matches:
        print(None)
        return None
    parts = _DURATION_PART_RE.findall(matches[-1].group(1))
    seconds = sum(
        int(value) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[unit]
        for value, unit in parts
    )
    result = now + timedelta(seconds=seconds) if seconds > 0 else None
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
                r"(?:⎿\s*)?(?:you['’]ve|you have) hit your limit\b)",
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
    prior_limit = _parse_iso(previous_pane.get("rate_limit_deadline"))
    prior_reset = _parse_iso(previous_pane.get("queued_reset_at"))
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
    if not finished_work and decision.phase not in {PHASE_DRAFT, PHASE_INTERRUPTED}:
        if reset_at is not None:
            decision = LifecycleDecision("RATE", "auto-continue-reset")
        elif limit_timer is not None and not (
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


def _source_digest(path: Path) -> str:
    """Return a compact content digest for one loaded runtime source file."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return ""


_RUNTIME_SOURCE_PATHS = {
    "publisher": Path(__file__).resolve(),
    "phase_resolver": Path(_agent_phase_resolve_module.__file__).resolve(),
    "outline": Path(_kitty_outline_module.__file__).resolve(),
}
_LOADED_RUNTIME_DIGESTS = {
    name: _source_digest(path) for name, path in _RUNTIME_SOURCE_PATHS.items()
}


def _combined_digest(digests: dict[str, str]) -> str:
    """Return one stable digest for a named set of runtime source digests."""
    payload = "\n".join(f"{name}:{digests[name]}" for name in sorted(digests))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

_STATUS_LINE_RE = re.compile(
    r"("
    r"bypass permissions|"
    r"for agents|"
    r"^\s*⏵|"
    r"^[─━\-=]{8,}|"
    r"\d+\.\d*k/\d+\.\d*k|"
    r"\$\d+\.\d+\s*$|"
    r"^\s*✻\s+\w+\s+for\s+\d+[smhd]|"
    r"^\s*◎\s*/goal\s+active\s+\(|"
    r"^\s*•\s+You have \d+ usage limit reset available\.|"
    r"^\s*•\s+(?:Working|Waiting)\s+\(|"
    r"^\s*\?\s+for shortcuts(?:\s+⚠\s+\d+\s+warnings?\s+·\s+f2 to view)?\s*$"
    r")",
    re.MULTILINE | re.IGNORECASE,
)

# Module-level outline sync so the helper process survives across monitor ticks.
_outline_sync: KittyOutlineSync | None = None
_pane_activity: dict[str, dict[str, Any]] = {}
_published_phases: dict[str, tuple[str, str]] = {}


def default_state_dir() -> Path:
    """Return the tracker state directory."""
    return Path(
        os.environ.get(
            "CODEX_AGENT_TRACKER_STATE_DIR",
            Path.home() / ".local/state/codex-agent-tracker",
        )
    )


def snapshot_path(state_dir: Path | None = None) -> Path:
    """Return the on-disk agent status snapshot path."""
    return (state_dir or default_state_dir()) / SNAPSHOT_FILENAME


def _feature_key_for_registry_entry(entry: dict[str, Any]) -> str:
    """Return the launch-time feature key recorded for a registry entry, or ''."""
    launch_env = entry.get("launch_env") or {}
    if not isinstance(launch_env, dict):
        return ""
    return str(launch_env.get("CODEX_AGENT_FEATURE_KEY") or "").strip()


def _codex_instance_from_registry(entry: dict[str, Any]) -> str:
    """Return the ChatGPT account instance a registry entry was launched on.

    ACC registers extra ChatGPT logins as isolated ``CODEX_HOME`` directories
    and pins each launch with ``ACC_CODEX_INSTANCE``. Consumers need that id to
    read the right account's rate limits: the poller publishes one entry per
    login. Older or unwrapped rows without that pin follow the persisted
    account selected by ``caN``, matching a plain ``ca`` launch.

    Args:
        entry: One ACC session registry row.

    Returns:
        The explicit or persisted instance id as a string, or "" when the row
        is not a Codex row or account selection cannot be resolved.
    """
    if str(entry.get("kind") or "").strip().lower() != "codex":
        return ""
    launch_env = entry.get("launch_env") or {}
    if isinstance(launch_env, dict):
        explicit = str(launch_env.get("ACC_CODEX_INSTANCE") or "").strip()
        if explicit:
            return explicit
    try:
        return str(selected_instance_id())
    except (OSError, TypeError, ValueError):
        return ""


def _codex_instance_from_agent(agent: dict[str, Any] | None) -> str:
    """Return the direct record's CX account or the persisted Codex selection."""
    if not isinstance(agent, dict):
        return ""
    if str(agent.get("kind") or "").strip().lower() != "codex":
        return ""
    explicit = str(agent.get("codex_instance") or "").strip()
    if explicit:
        return explicit
    try:
        return str(selected_instance_id())
    except (OSError, TypeError, ValueError):
        return ""


def _note_id_from_registry(entry: dict[str, Any]) -> str:
    """Return the in-progress note id recorded in a registry entry's launch env."""
    launch_env = entry.get("launch_env") or {}
    if not isinstance(launch_env, dict):
        return ""
    return str(
        launch_env.get("PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID") or ""
    ).strip()


def _session_model_for_quota(
    agent: dict[str, Any] | None, registry_entry: dict[str, Any] | None,
) -> str:
    """Return the model one session runs on, to scope its provider quota pool.

    Antigravity publishes separate quota windows per model pool (e.g. a
    ``Claude/GPT 5h`` label), so a session is blocked only when its own pool
    is exhausted. The observed model wins over the launch-time label, matching
    the model the status bar displays.

    Parameters: agent - live tracker agent record, or None; registry_entry - ACC session registry row, or None.
    Returns: observed or launch-time model id/label, or "" when unknown.
    """
    print(f"agent={object.__repr__(agent)} registry_entry={object.__repr__(registry_entry)}")
    launch_env = (registry_entry or {}).get("launch_env")
    launch_env = launch_env if isinstance(launch_env, dict) else {}
    result = str(
        (registry_entry or {}).get("observed_model")
        or (agent or {}).get("model_name")
        or launch_env.get("CODEX_AGENT_MODEL_NAME")
        or ""
    ).strip()
    print(result)
    return result




# A monitor tick may arrive before the footer's next whole-second redraw. Keep
# a proven run through that gap, but stop it if the counter stays frozen.
CODEX_FOOTER_PROGRESS_HOLD_SECONDS = 15


def _parse_iso(value: object) -> datetime | None:
    """Parse an ISO-8601 timestamp into a UTC datetime, or None when unparsable."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


# Bare prompt glyphs left after strip_live_text_box_draft (not agent body).
_BARE_PROMPT_LINE_RE = re.compile(r"^[│┃]?\s*[>›❯]\s*$")


def _meaningful_pane_lines(text: str) -> list[str]:
    """Return non-empty pane lines with status-chrome noise removed.

    Args:
        text: Pane text after any draft normalization.

    Returns:
        Meaningful content lines in top-to-bottom order.
    """
    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        if _STATUS_LINE_RE.search(line):
            continue
        lines.append(line)
    return lines


def activity_content_lines(pane_text: str) -> list[str]:
    """Return draft-stripped meaningful lines used for pane activity tracking.

    Args:
        pane_text: Raw tmux pane capture.

    Returns:
        Ordered meaningful lines (prompt glyph kept; draft body removed).
    """
    without_draft = strip_live_text_box_draft(pane_text or "")
    return _meaningful_pane_lines(without_draft)


def _body_lines_without_bare_prompt(lines: list[str]) -> list[str]:
    """Drop a trailing bare prompt glyph so body-append detection is clean.

    Args:
        lines: Meaningful activity lines (may end with ``>`` / ``›`` / ``❯``).

    Returns:
        Body lines only; empty list when the pane is prompt-only.
    """
    if not lines:
        return []
    if _BARE_PROMPT_LINE_RE.match(lines[-1].strip()):
        return list(lines[:-1])
    return list(lines)


def is_agent_write_change(
    previous_lines: list[str],
    current_lines: list[str],
    *,
    empty_prompt_present: bool = False,
    seen_body_lines: set[str] | frozenset[str] | None = None,
) -> bool:
    """Return whether a pane-line change looks like agent output, not a scroll.

    Sticky-prompt TUIs keep an empty ``>`` while the user scrolls history, so the
    visible body near the box changes even though the agent wrote nothing. A
    naive full-capture hash treats that as a write and flips DONE back to
    RUNNING.

    Scroll **up** typically introduces older lines above a retained run (no
    trailing append). Scroll **down** / return-to-live-bottom re-shows lines
    that were already on screen earlier in the session; those must not count as
    writes either. Real agent output appends body lines that have **never** been
    observed for the session (``seen_body_lines``).

    Args:
        previous_lines: Prior ``activity_content_lines`` sample.
        current_lines: Latest ``activity_content_lines`` sample.
        empty_prompt_present: Whether a live input box is visible. When True and
            there is no retained body run, treat total replacement as scroll
            (browse history). When False, total replacement counts as a write
            (mid-stream full redraw without a settled empty prompt).
        seen_body_lines: Body lines observed earlier in this session. Trailing
            lines already in this set are treated as scroll-revealed history,
            not agent writes. When omitted, only the previous sample body is
            treated as known (scroll-down may false-positive without session
            state — callers that gate last-write must pass the accumulator).

    Returns:
        True when the change should refresh ``last_write_at``.
    """
    if not previous_lines or previous_lines == current_lines:
        return False
    prev_body = _body_lines_without_bare_prompt(previous_lines)
    curr_body = _body_lines_without_bare_prompt(current_lines)
    if prev_body == curr_body:
        return False
    known = set(seen_body_lines) if seen_body_lines is not None else set(prev_body)
    # Always treat the previous sample as known even if the accumulator lagged.
    known.update(prev_body)

    if not prev_body:
        # Seed had only a prompt; body that has never been seen is an agent write.
        if not curr_body:
            return False
        return any(line not in known for line in curr_body)
    if not curr_body:
        return False

    # Longest suffix of prev_body that occurs contiguously in curr_body.
    best_len = 0
    best_at = -1
    for start in range(len(prev_body)):
        suffix = prev_body[start:]
        n = len(suffix)
        if n == 0 or n < best_len:
            continue
        limit = len(curr_body) - n + 1
        for j in range(max(limit, 0)):
            if curr_body[j : j + n] == suffix:
                best_len = n
                best_at = j
                break
        if best_len == len(prev_body):
            break

    if best_len == 0:
        # No ordered body overlap. Empty-prompt browse → scroll-stable; mid-stream
        # full redraw without a settled prompt → treat as write only when the
        # replacement introduces never-seen body lines.
        if empty_prompt_present:
            is_write = False
        else:
            is_write = any(line not in known for line in curr_body)
        logger.debug(
            "pane activity classify overlap=0 empty_prompt=%s write=%s",
            empty_prompt_present,
            is_write,
        )
        return is_write

    trailing = curr_body[best_at + best_len :]
    if not trailing:
        # New material only above the retained run (scroll up) or pure shrink.
        logger.debug("pane activity classify retained=%s trailing=0 write=False", best_len)
        return False
    # True append: trailing material includes a line never seen this session.
    # Scroll-down re-shows prior live-bottom lines that are already in ``known``.
    if any(line not in known for line in trailing):
        logger.debug(
            "pane activity classify retained=%s trailing_unseen write=True",
            best_len,
        )
        return True
    logger.debug(
        "pane activity classify retained=%s trailing_seen_or_reshuffle write=False",
        best_len,
    )
    return False


def pane_write_fingerprint(pane_text: str) -> str:
    """Hash draft-stripped meaningful pane content for change detection.

    Live text-box draft edits are stripped before hashing so typing into the
    agent input box does not look like the agent actively writing — otherwise
    each keystroke refreshed the last-write instant and held the run on
    RUNNING (yellow) until typing paused, instead of showing DRAFT.

    A changed fingerprint alone is not enough to refresh last-write: in-app
    scrolls also change the body. :func:`update_pane_activity` gates writes with
    :func:`is_agent_write_change` so scroll-only viewport shifts stay idle.

    Args:
        pane_text: Raw tmux pane capture.

    Returns:
        Hex SHA-256 of the draft-stripped meaningful content.
    """
    meaningful = "\n".join(activity_content_lines(pane_text))
    return hashlib.sha256(meaningful.encode("utf-8")).hexdigest()


def _seen_body_from_state(raw: object) -> set[str]:
    """Coerce stored session body-line history into a set of strings.

    Args:
        raw: Value from activity state (``seen_body`` list or missing).

    Returns:
        Set of previously observed body lines for write-vs-scroll classification.
    """
    if not isinstance(raw, list):
        return set()
    return {str(item) for item in raw if str(item)}


def update_pane_activity(
    session: str,
    pane_text: str,
    *,
    now: datetime,
    state: dict[str, dict[str, Any]] | None = None,
) -> datetime | None:
    """Update per-session activity state; return last write instant when known.

    Scroll-only viewport changes (up, down, or return-to-live-bottom) update the
    stored content fingerprint and expand the session-seen body line set but do
    **not** refresh ``last_write_at``, so a quiet DONE session stays DONE while
    the user browses history. Real agent appends of never-seen body lines still
    set last-write.

    Args:
        session: Live ``acc-*`` tmux session name.
        pane_text: Latest pane capture.
        now: Reference clock.
        state: Mutable activity map (defaults to module-level store).

    Returns:
        Last observed write instant for the session, or ``None``.
    """
    store = _pane_activity if state is None else state
    name = (session or "").strip()
    if not name:
        return None
    lines = activity_content_lines(pane_text)
    body = _body_lines_without_bare_prompt(lines)
    fingerprint = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()
    previous = store.get(name) or {}
    last_fp = str(previous.get("fingerprint") or "")
    last_at = _parse_iso(previous.get("last_write_at"))
    prev_lines = previous.get("lines")
    if not isinstance(prev_lines, list):
        prev_lines = []
    prev_lines = [str(item) for item in prev_lines]
    seen_body = _seen_body_from_state(previous.get("seen_body"))
    # Include prior sample body so classification works even before seen_body
    # was persisted (older process state / first post-seed sample).
    seen_body.update(_body_lines_without_bare_prompt(prev_lines))

    def _persist(*, last_write_value: object) -> None:
        """Store the merged pane observation for this agent under the current fingerprint."""
        merged_seen = sorted(seen_body | set(body))
        store[name] = {
            "fingerprint": fingerprint,
            "lines": lines,
            "seen_body": merged_seen,
            "last_write_at": last_write_value,
        }

    if not last_fp:
        # First observation seeds content only — never invent activity.
        _persist(last_write_value=previous.get("last_write_at"))
        logger.debug("pane activity seed session=%s lines=%s", name, len(lines))
        return last_at
    if fingerprint != last_fp:
        # Sticky prompt chrome (empty or draft) means a settled input box is up;
        # mid-stream panes without that region may full-redraw as a write.
        empty_prompt = live_text_box_present(pane_text)
        if is_agent_write_change(
            prev_lines,
            lines,
            empty_prompt_present=empty_prompt,
            seen_body_lines=seen_body,
        ):
            last_at = now.astimezone(timezone.utc)
            _persist(last_write_value=last_at.isoformat())
            logger.debug("pane activity write session=%s", name)
            return last_at
        # Scroll / non-write body change: remember content, keep last_write.
        _persist(last_write_value=previous.get("last_write_at"))
        logger.debug("pane activity scroll-stable session=%s", name)
        return last_at
    return last_at


def load_attention_pulse_at(
    *,
    state_dir: Path | None = None,
    now: datetime | None = None,
    ttl_seconds: float = DEFAULT_ATTENTION_TTL_SECONDS,
) -> dict[str, datetime]:
    """Return note_id → newest in-TTL attention pulse instant."""
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    path = (state_dir or default_state_dir()) / ATTENTION_PULSES_FILENAME
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return {}
    pulses = raw.get("pulses") if isinstance(raw, dict) else None
    if not isinstance(pulses, list):
        return {}
    ttl = max(float(ttl_seconds), 1.0)
    latest: dict[str, datetime] = {}
    for entry in pulses:
        if not isinstance(entry, dict):
            continue
        note_id = str(entry.get("note_id") or "").strip()
        at = _parse_iso(entry.get("at"))
        if not note_id or at is None:
            continue
        if (reference - at).total_seconds() > ttl:
            continue
        previous = latest.get(note_id)
        if previous is None or at > previous:
            latest[note_id] = at
    return latest


@dataclass
class AgentStatusEntry:
    """One published lifecycle status row for an ACC agent terminal.

    ``run_started_at`` is the harness-neutral start of the live run behind this
    terminal (None for a dead session, which must show no timer at all).
    ``last_worked_at`` is when this terminal's agent last worked, read from the
    durable work history so it survives the reboot that ends the agent record.
    ``session_started_at`` is when this terminal itself was created, which is
    the floor for its age: a window restored minutes ago cannot report the
    hours-old checkout it happens to sit in as its last activity.
    ``ready_completed_at`` requires positive completion proof and drives the
    once-only border glow; quiet-pane DONE estimates never set it.
    ``project_path`` preserves the launch checkout while ``worktree_path``
    tracks the linked checkout found in validated provider tool activity.
    """

    key: str
    phase: str
    last_activity_at: datetime
    run_token: str = ""
    kind: str = ""
    tmux_name: str = ""
    note_id: str = ""
    active_turn: bool = False
    phase_reason: str = ""
    project_color: tuple[int, int, int] | None = None
    codex_instance: str = ""
    project_path: str = ""
    worktree_path: str = ""
    review_worktrees: tuple[str, ...] = ()
    run_started_at: datetime | None = None
    task_started_at: datetime | None = None
    last_worked_at: datetime | None = None
    session_started_at: datetime | None = None
    goal_active: bool = False
    queued_reset_at: datetime | None = None
    # A confirmed end event, distinct from quiet-pane DONE estimates.
    ready_completed_at: datetime | None = None
    task_time_estimate: dict[str, Any] | None = None
    reasoning_effort: str = ""
    live_reasoning_effort: str = ""
    paused_elapsed_seconds: int | None = None
    model_at_capacity: bool = False
    category: str = ""
    model: str = ""
    # Internal evidence only. A quota overlay can hide a running turn.
    running_before_quota: bool = False
    provider_exhausted: bool | None = None
    idle_phase: str = ""

    def as_dict(self, *, now: datetime | None = None) -> dict[str, Any]:
        """Serialize display state, task clocks, the selected model and reasoning label.

        Parameters: self - status entry; now - reference UTC time for derived ages.
        Returns: JSON-friendly status row with display state and task clocks.
        """
        print(f"self={object.__repr__(self)} now={now}")
        reference = now or datetime.now(timezone.utc)
        if reference.tzinfo is None:
            reference = reference.replace(tzinfo=timezone.utc)
        activity = self.last_activity_at.astimezone(timezone.utc)
        payload: dict[str, Any] = {
            "key": self.key,
            "phase": self.phase,
            "last_activity_at": activity.isoformat(),
            "last_activity_ago": activity_age_text(
                int(activity.timestamp()), reference.timestamp()
            ),
            "project_path": self.project_path,
            "worktree_path": self.worktree_path or self.project_path,
            "run_token": self.run_token,
            "kind": self.kind,
            "tmux_name": self.tmux_name,
            "note_id": self.note_id,
            "active_turn": bool(self.active_turn),
            "ready_completed_at": (
                self.ready_completed_at.isoformat() if self.ready_completed_at else ""
            ),
            "phase_reason": self.phase_reason,
            "run_started_at": (
                self.run_started_at.astimezone(timezone.utc).isoformat()
                if self.run_started_at is not None
                else ""
            ),
            "task_started_at": self.task_started_at.isoformat() if self.task_started_at else "",
            "run_active": run_phase_is_active(self.phase)
            and self.run_started_at is not None,
            "last_worked_at": (
                self.last_worked_at.astimezone(timezone.utc).isoformat()
                if self.last_worked_at is not None
                else ""
            ),
            "session_started_at": (
                self.session_started_at.astimezone(timezone.utc).isoformat()
                if self.session_started_at is not None
                else ""
            ),
            # A goal-driven run recolors its timer (see agent_activity_age), so
            # consumers read the flag instead of re-scanning the pane.
            "goal_active": bool(self.goal_active),
            "queued_reset_at": (
                self.queued_reset_at.astimezone(timezone.utc).isoformat()
                if self.queued_reset_at is not None else ""
            ),
        }
        payload["review_worktrees"] = list(self.review_worktrees)
        if self.paused_elapsed_seconds is not None:
            payload["paused_elapsed_seconds"] = self.paused_elapsed_seconds
        if self.model_at_capacity:
            payload["model_at_capacity"] = True
        if self.model:
            payload["model"] = self.model
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort
        if self.task_time_estimate is not None:
            payload["task_time_estimate"] = self.task_time_estimate
        if self.codex_instance:
            payload["codex_instance"] = self.codex_instance
        if self.provider_exhausted is not None:
            payload["provider_exhausted"] = self.provider_exhausted
        if self.idle_phase:
            payload["idle_phase"] = self.idle_phase
        if self.category in TASK_COLORS:
            payload["category"] = self.category
        if self.project_color is not None:
            payload["project_color"] = list(self.project_color)
        print(payload)
        return payload


def _project_path_for(
    registry_row: dict[str, Any] | None,
    agent: dict[str, Any] | None,
) -> str:
    """Return the checkout recorded when the agent session was launched.

    The launch registry records the session's checkout (a shared-store
    worktree for worktree launches, otherwise the plain project). The live
    agent record is consulted only as a fallback for sessions the registry
    never learned a path for.

    Args:
        registry_row: ACC session registry row, or ``{}``.
        agent: Tracker agent record, or ``None``.

    Returns:
        A directory path, or ``""`` when neither source knows one.
    """
    for source in (registry_row or {}, agent or {}):
        if not isinstance(source, dict):
            continue
        for field in ("project_path", "cwd"):
            value = str(source.get(field) or "").strip()
            if value:
                return value
    return ""


def _worktree_path_for(
    registry_row: dict[str, Any] | None,
    agent: dict[str, Any] | None,
) -> str:
    """Resolve the linked worktree used by the session's latest tool activity.

    ACC launch metadata often points at a shared main checkout even when the
    agent's tools operate in a linked worktree. The provider transcript resolver
    validates those tool paths against live Git worktrees and falls back to the
    recorded launch checkout when no linked worktree is known.
    """
    row = registry_row if isinstance(registry_row, dict) else {}
    live_agent = agent if isinstance(agent, dict) else {}
    project_path = _project_path_for(row, live_agent)
    kind = str(row.get("kind") or live_agent.get("kind") or "").strip().lower()
    runtime_id = str(
        row.get("runtime_session_id") or live_agent.get("runtime_session_id") or ""
    ).strip()
    if not project_path or not runtime_id or kind not in _SESSION_WORKTREE_KINDS:
        return project_path

    launch_env = row.get("launch_env") or live_agent.get("launch_env") or {}
    codex_home = (
        str(launch_env.get("CODEX_HOME") or "")
        if isinstance(launch_env, dict)
        else ""
    )
    try:
        return latest_worktree_for_kind(kind, runtime_id, project_path, codex_home)
    except Exception as exc:  # noqa: BLE001 - keep the published status best effort
        logger.warning(
            "session worktree resolution failed kind=%s session=%s: %s",
            kind,
            runtime_id,
            exc,
        )
        return project_path


@log_call(logger)
def annotate_worktree_changes(
    rows: list[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Attach file-change times and local Git counts for each agent checkout.

    Parameters: rows - status rows with a worktree or project path; now - reference clock.
    Returns: the same rows with file-change fields and cached behind and unpushed counts.
    """
    print(f"rows={rows}, now={now}")
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    worktree_paths = [
        str(row.get("worktree_path") or row.get("project_path") or "")
        for row in rows
    ]
    epochs = newest_change_epochs(worktree_paths)
    _worktree_behind_cache.prime(worktree_paths)
    _review_commits_cache.prime(path for row in rows for path in row.get("review_worktrees", ()))
    for row in rows:
        worktree_path = str(
            row.get("worktree_path") or row.get("project_path") or ""
        ).strip()
        row["worktree_behind"] = _worktree_behind_cache.peek(worktree_path)
        review_paths = row.get("review_worktrees")
        if review_paths:
            commits = [_review_commits_cache.peek(path) for path in review_paths]
            ready = [value for value in commits if isinstance(value, frozenset)]
            row["worktree_unpushed"] = len(frozenset().union(*ready)) if ready else None
        else:
            row["worktree_unpushed"] = 0
        epoch = epochs.get(worktree_path, 0)
        if epoch > 0:
            row["last_change_at"] = datetime.fromtimestamp(
                epoch, timezone.utc
            ).isoformat()
            row["last_change_ago"] = activity_age_text(epoch, reference.timestamp())
        else:
            row["last_change_at"] = ""
            row["last_change_ago"] = ""
    print(rows)
    return rows


def worktree_annotated_rows(
    entries: list[AgentStatusEntry],
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return published rows enriched with worktree change instants (best effort).

    A probe failure must never cost a terminal its outline or its snapshot, so
    the un-annotated rows are returned when the worktree cannot be read.

    Args:
        entries: Status rows for this tick.
        now: Reference clock.

    Returns:
        JSON-friendly rows, annotated when the probe succeeded.
    """
    rows = [entry.as_dict(now=now) for entry in entries]
    try:
        return annotate_worktree_changes(rows, now=now)
    except Exception as exc:  # noqa: BLE001 - probe is best effort
        logger.warning("worktree change probe unavailable: %s", exc)
        return rows


def running_for_handoff(decision: LifecycleDecision, kind: str, active_turn: bool) -> bool:
    """Require a submitted turn or positive live work on a hookless CLI.

    Parameters: decision - lifecycle before quota overrides; kind - runtime;
        active_turn - current native or tracker turn signal.
    Returns: whether this pane has running work eligible for automatic routing.
    """
    print(f"decision={decision} kind={kind} active_turn={active_turn}")
    result = decision.phase == PHASE_RUNNING and (
        active_turn or (kind != "codex" and decision.reason in POSITIVE_RUN_EVIDENCE_REASONS)
    )
    print(result)
    return result


def build_agent_status_entries(
    state: dict[str, Any],
    registry_rows: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    capture_pane: Callable[[str], str | None] | None = None,
    tmux_has_session: Callable[[str], bool] | None = None,
    attention_pulse_at: dict[str, datetime] | None = None,
    activity_state: dict[str, dict[str, Any]] | None = None,
    idle_done_threshold_seconds: float = DEFAULT_IDLE_DONE_THRESHOLD_SECONDS,
    inactive_done_seconds: float | None = DEFAULT_INACTIVE_DONE_SECONDS,
    work_history: WorkHistory | None = None,
    tmux_session_starts: Callable[[], dict[str, datetime]] | None = None,
    rate_limit_status: dict[str, Any] | None = None,
    state_dir: Path | None = None,
) -> list[AgentStatusEntry]:
    """Derive lifecycle status using the selected model quota of each live terminal.

    Parameters: state - Tracker ``state.json`` payload (``agents`` dict).
        registry_rows: ACC session registry rows.
        now: Reference clock.
        capture_pane: Injectable pane capture.
        tmux_has_session: Injectable live-session probe.
        attention_pulse_at: Optional note_id → pulse instant map.
        activity_state: Mutable pane activity store (tests).
        idle_done_threshold_seconds: Short idle threshold for RUNNING→DONE/DRAFT.
        inactive_done_seconds: Inactive-shell grace interval.
        work_history: Durable per-terminal work history, updated in place with
            this tick's observations. None keeps the tick history-free, which
            leaves ``last_worked_at`` unpublished (tests and one-shot callers).
        tmux_session_starts: Injectable probe for every live session's creation
            instant, called once per tick; defaults to the tmux probe.
        rate_limit_status: Poller document for account-specific blocks. None
            leaves one-shot direct builders independent of the live poller.
        state_dir - tracker state directory for native lifecycle samples.

    Returns: Live and tracked linked status rows with current capacity blocks and retained finishes.
    """
    print(f"state={object.__repr__(state)} registry_rows={object.__repr__(registry_rows)} now={now} capture_pane={capture_pane} tmux_has_session={tmux_has_session} attention_pulse_at={attention_pulse_at} activity_state={object.__repr__(activity_state)} idle_done_threshold_seconds={idle_done_threshold_seconds} inactive_done_seconds={inactive_done_seconds} work_history={work_history} tmux_session_starts={tmux_session_starts} rate_limit_status={object.__repr__(rate_limit_status)} state_dir={state_dir}")
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    capture = capture_pane or capture_pane_tail
    agents = state.get("agents") or {}
    if not isinstance(agents, dict):
        agents = {}
    from acc_model_status_bar import registered_codex_instance_ids

    registered_codex = registered_codex_instance_ids(state_dir) if state_dir else frozenset()
    provider_limits: dict[tuple[str, str], bool] = {}
    by_feature = _agents_by_feature_key(agents)
    live_names = list_live_acc_tmux_names(registry_rows, tmux_has_session=tmux_has_session)
    # One probe for every terminal's own start instant: the age of a restored
    # window must never predate the window (see agent_activity_age). Nothing
    # live means nothing to ask tmux about.
    session_starts = (
        (tmux_session_starts or list_acc_tmux_session_starts)() if live_names else {}
    )
    live_set = set(live_names)
    pulses = dict(attention_pulse_at or {})
    entries: list[AgentStatusEntry] = []
    seen_keys: set[str] = set()

    # Index registry by tmux for live terminals.
    registry_by_tmux: dict[str, dict[str, Any]] = {}
    for entry in registry_rows:
        tmux_name = str(entry.get("tmux_name") or "").strip()
        if tmux_name:
            registry_by_tmux[tmux_name] = entry

    for tmux_name in live_names:
        reg = registry_by_tmux.get(tmux_name) or {}
        feature_key = _feature_key_for_registry_entry(reg)
        agent = by_feature.get(feature_key) if feature_key else None
        if agent is None:
            # Fall back: match agent by guessed tmux slug from token.
            for candidate in agents.values():
                if not isinstance(candidate, dict):
                    continue
                kind = str(candidate.get("kind") or "").strip()
                token = str(candidate.get("token") or "").strip()
                if not token or not kind:
                    continue
                slug = "".join(ch for ch in token if ch.isalnum())[:12] or "session"
                if tmux_name == f"acc-{kind}-{slug}":
                    agent = candidate
                    break
        note_id = ""
        if agent is not None:
            note_id = str(agent.get("phrase_automation_note_id") or "").strip()
        if not note_id:
            note_id = _note_id_from_registry(reg)
        kind = str((agent or {}).get("kind") or reg.get("kind") or "").strip()
        pane_sample = (capture_pane_tail(tmux_name, line_count=0)
                       if kind in {"vibe", "antigravity"} and capture_pane is None else capture(tmux_name))
        pane_text = pane_sample or ""
        reset_at = (
            queued_reset_at(pane_text, now=reference)
            if str(reg.get("kind") or (agent or {}).get("kind") or "") == "codex"
            else None
        )
        pane_store = _pane_activity if activity_state is None else activity_state
        previous_pane = pane_store.get(tmux_name) or {}
        previous_footer_elapsed = previous_pane.get("footer_elapsed_seconds")
        footer_elapsed = codex_footer_elapsed_seconds(pane_text)
        footer_advancing = (
            isinstance(footer_elapsed, int)
            and isinstance(previous_footer_elapsed, int)
            and footer_elapsed > previous_footer_elapsed
        )
        footer_progress_at = (
            reference if footer_advancing else _parse_iso(previous_pane.get("footer_progress_at"))
        )
        pane_write_at = update_pane_activity(
            tmux_name,
            pane_text,
            now=reference,
            state=activity_state,
        )
        pane_store.setdefault(tmux_name, {}).update({
            "footer_elapsed_seconds": footer_elapsed,
            "footer_progress_at": footer_progress_at.isoformat() if footer_progress_at else "",
        })
        record = agent if isinstance(agent, dict) else reg
        # Phase resolution gets the *known* instant only: an unknown one used to
        # default to now, which read as "active right now" and flashed RUNNING
        # on every terminal the first time this process saw it.
        observed_activity = resolve_last_activity_at(
            record if isinstance(record, dict) else {},
            now=reference,
            tmux_last_write_at=pane_write_at,
            default_to_now=False,
        )
        last_activity = observed_activity or reference
        active_turn = bool(agent.get("active_turn")) if isinstance(agent, dict) else False
        native_state = None
        opencode_turn = native_turn(reg, reference) if kind == "opencode" else None
        if opencode_turn:
            start, end = opencode_turn
            active_turn = end is None
            agent = {**(agent or {}), "kind": kind, "active_turn": active_turn,
                     "active_started_at": start.isoformat(),
                     "active_completed_at": end.isoformat() if end else None}
        if kind == "antigravity" and agent:
            sample = read_launch_status(
                state_dir or default_state_dir(), str(agent.get("token") or ""), include_finish=True,
            )
            native_state = sample.get("state")
            started = _parse_iso(sample.get("started_at"))
            if started:
                agent = {**agent, "active_started_at": started.isoformat()}
            if native_state in ANTIGRAVITY_WORKING or native_state == "reviewing":
                active_turn = True
            elif native_state in {"idle", "error"}:
                active_turn = False
                completed = _parse_iso(sample.get("completed_at"))
                if completed and completed <= reference:
                    agent = {**agent, "active_completed_at": completed.isoformat()}
        pulse_at = pulses.get(note_id) if note_id else None
        decision = resolve_lifecycle_decision(
            alive=True,
            active_turn=active_turn,
            agent=agent if isinstance(agent, dict) else None,
            pane_text=pane_text,
            last_activity_at=observed_activity,
            pane_write_at=pane_write_at,
            now=reference,
            attention=pulse_at is not None,
            attention_pulse_at=pulse_at,
            idle_done_threshold_seconds=idle_done_threshold_seconds,
            inactive_done_seconds=inactive_done_seconds,
        )
        codex_instance = _codex_instance_from_registry(reg) or _codex_instance_from_agent(
            agent
        )
        if (
            kind == "codex"
            and active_turn
            and (decision.reason != "completed-footer" or (agent or {}).get("active_turn_id"))
            and decision.phase not in {PHASE_RUNNING, PHASE_STOPPED, PHASE_INTERRUPTED}
        ):
            # A native JSONL turn owns the run through task_complete/abort;
            # historical footers and redraws cannot end it. Without a bound
            # turn id, retain the final-footer fallback for missed Stop hooks.
            decision = LifecycleDecision(PHASE_RUNNING, "active-turn-hook")
        completed_footer = pane_completed_footer(pane_text)
        confirmed_completion = _parse_iso(previous_pane.get("ready_completed_at"))
        hook_start = _parse_iso((agent or {}).get("active_started_at"))
        completed_stale_hook = (
            confirmed_completion is not None and hook_start is not None
            and hook_start <= confirmed_completion
        )
        new_footer = bool(completed_footer) and completed_footer != previous_pane.get("ready_footer_last")
        if (
            (not active_turn or completed_stale_hook)
            and (
                (previous_pane.get("ready_run_seen") and new_footer)
                or previous_pane.get("ready_completed_at")
            )
            and (completed_footer or (confirmed_completion and reset_at is None))
            and decision.phase not in {PHASE_STOPPED, PHASE_INTERRUPTED, PHASE_DRAFT, PHASE_ATTN}
            and decision.reason != "in-flight-footer"
        ):
            # A proven finish survives a scrolled-away footer and idle redraws;
            # a fresh countdown, spinner, new hook, draft, or attention takes priority.
            decision = LifecycleDecision(PHASE_DONE, "completed-footer")
        hook_end = _parse_iso((agent or {}).get("active_completed_at"))
        hook_ended = (
            not active_turn and hook_end is not None
            and (hook_start is None or hook_end >= hook_start)
        )
        hook_just_ended = hook_ended and 0 <= (reference - hook_end).total_seconds() <= 10
        if (
            hook_just_ended
            and decision.reason in {
                "recent-pane-activity", "empty-prompt-grace", "inactive-shell-grace",
            }
        ):
            # A native end event supersedes inferred activity grace, while
            # current spinners, drafts, attention, and blocked states still win.
            decision = LifecycleDecision(PHASE_DONE, "completed-hook")
        if hook_ended and decision.reason == "in-flight-footer":
            # A finished turn can leave its last spinner frame on screen.
            if live_text_box_has_draft(pane_text):
                decision = LifecycleDecision(PHASE_DRAFT, "completed-hook-with-draft")
            elif kind == "vibe" and hook_just_ended:
                decision = LifecycleDecision(PHASE_DONE, "completed-hook")
        if decision.phase not in {PHASE_INTERRUPTED, PHASE_STOPPED}:
            if opencode_turn and decision.phase in {PHASE_RUNNING, PHASE_DONE, PHASE_DRAFT}:
                if active_turn:
                    decision = LifecycleDecision(PHASE_RUNNING, "opencode-native-turn")
                elif decision.phase == PHASE_RUNNING:
                    decision = LifecycleDecision(PHASE_DONE, "opencode-native-end")
            if native_state in ANTIGRAVITY_WORKING:
                decision = LifecycleDecision(PHASE_RUNNING, "antigravity-native-turn")
            elif native_state in {"idle", "error"} and decision.phase == PHASE_RUNNING:
                decision = LifecycleDecision(PHASE_DONE, "antigravity-native-end")
        model = ""
        if kind == "antigravity":
            # A picker or redraw can temporarily hide the footer. Never carry
            # the prior selection into a different session reusing this name.
            identity = (reg.get("id"), session_starts.get(tmux_name))
            model = antigravity_footer_model(pane_text)
            if not model and previous_pane.get("antigravity_identity") == identity:
                model = previous_pane.get("antigravity_model", "")
            pane_store[tmux_name].update(antigravity_identity=identity, antigravity_model=model)
        quota_model = model or _session_model_for_quota(agent if isinstance(agent, dict) else None, reg)
        limit_timer = (
            timer_for_kind(
                kind,
                instance=codex_instance,
                status=rate_limit_status,
                now=reference.timestamp(),
                model=quota_model,
            )
            if rate_limit_status is not None
            else None
        )
        pool = (kind, quota_model if kind == "antigravity" else "")
        if limit_timer is not None and pool not in provider_limits:
            provider_limits[pool] = provider_quota_exhausted(
                kind, rate_limit_status, reference.timestamp(),
                registered_codex=registered_codex, model=quota_model,
            )
        running_before_quota = running_for_handoff(decision, kind, active_turn)
        provider_exhausted = provider_limits.get(pool, False)
        ordinary = decision
        task_seen = bool(hook_start or hook_end or previous_pane.get("ready_run_seen")
                         or confirmed_completion or previous_pane.get("display_run_started_at"))
        decision, reset_at = resolve_provider_wait(
            decision, pane_text=pane_text, reset_at=reset_at,
            previous_pane=previous_pane, pane_state=pane_store.setdefault(tmux_name, {}),
            limit_timer=limit_timer, now=reference,
            native_turn_active=bool(active_turn and (agent or {}).get("active_turn_id")),
        )
        limited = decision.phase == "RATE"
        decision = require_task_start(decision, kind=kind, active_turn=active_turn, task_seen=task_seen)
        # Keep the account event for speech, without displaying a countdown
        # on a pane that has no work waiting for that account.
        idle_phase = ""
        if decision.reason == "rate-limit-poller" and not provider_exhausted and not running_before_quota:
            idle_phase = require_task_start(
                ordinary, kind=kind, active_turn=active_turn, task_seen=task_seen,
            ).phase
            reset_at = None
            pane_store[tmux_name].pop("queued_reset_at", None)
        # A resumed native review clears even without a capture. A pane-only
        # question can stay open while native status keeps reporting working.
        awaiting_answer = pane_awaits_answer(
            kind, pane_text,
            bool(previous_pane.get("awaiting_user_answer") and not previous_pane.get("native_review")),
            native_state,
        )
        pane_store[tmux_name]["native_review"] = native_state == "reviewing"
        pane_store[tmux_name]["awaiting_user_answer"] = awaiting_answer
        native_input_wait = (kind == "opencode" and active_turn
                             and bool((agent or {}).get("opencode_input_requests")))
        if awaiting_answer or native_input_wait:
            decision = LifecycleDecision(PHASE_ATTN, AWAITING_USER_ANSWER)
            limited = False
            reset_at = None
            pane_store[tmux_name]["rate_wait_active"] = False
        run_token = ""
        if isinstance(agent, dict):
            run_token = str(agent.get("token") or agent.get("queue_id") or "").strip()
            kind = str(agent.get("kind") or kind).strip()
        if not run_token:
            run_token = str(reg.get("id") or tmux_name).strip()
        key = run_token or tmux_name
        seen_keys.add(key)
        # Fold this terminal's work state into the durable history *before*
        # building the row: the record it returns is what tells a restored
        # terminal when its agent last worked, which no live record survives a
        # reboot to answer.
        turn_started_at = (agent or {}).get("active_started_at")
        turn_ended_at = (agent or {}).get("active_completed_at")
        last_worked_at: datetime | None = None
        working_since: datetime | None = None
        observed_codex_footer = False
        correct_observed_start = False
        if work_history is not None:
            # A session restore repaints its resumed transcript into the fresh
            # pane, which reads as a pane change and therefore as RUNNING. That
            # is not work: trust only positive run evidence until the terminal
            # has settled, or every restored window claims it worked just now.
            if kind == "codex":
                # After a confirmed start, a missing timestamp can be recovered
                # from the footer clock advancing across two
                # samples; then hold that proof briefly across redraw gaps.
                prior_start = work_history.get(tmux_name).working_since
                recorded_start = _parse_iso(turn_started_at) if active_turn else None
                inferred_start = (
                    reference - timedelta(seconds=footer_elapsed)
                    if decision.reason == "in-flight-footer"
                    and footer_advancing
                    else None
                )
                completed_at = _parse_iso(turn_ended_at)
                # A hook without its start timestamp can leave a provisional
                # history start at the first poll. The live footer's elapsed
                # counter corrects that start once its progress proves it live.
                correct_observed_start = (
                    inferred_start is not None
                    and (
                        prior_start is None
                        or abs((prior_start - inferred_start).total_seconds()) > 2
                    )
                )
                candidate_start = (
                    inferred_start
                    if correct_observed_start
                    else prior_start or inferred_start
                )
                recent_progress = (
                    footer_progress_at is not None
                    and (reference - footer_progress_at).total_seconds()
                    <= CODEX_FOOTER_PROGRESS_HOLD_SECONDS
                )
                observed_codex_footer = (
                    decision.reason == "in-flight-footer"
                    and isinstance(footer_elapsed, int)
                    and isinstance(previous_footer_elapsed, int)
                    and footer_elapsed >= previous_footer_elapsed
                    and recent_progress
                    and candidate_start is not None
                    and (
                        completed_at is None
                        or candidate_start > completed_at
                        or (
                            footer_progress_at is not None
                            and footer_progress_at > completed_at
                        )
                    )
                )
                correct_observed_start = (
                    correct_observed_start
                    and observed_codex_footer
                    and recorded_start is None
                )
                observed_working = (
                    (active_turn and recorded_start is not None)
                    or observed_codex_footer
                )
                if observed_codex_footer and recorded_start is None:
                    turn_started_at = candidate_start
                    if correct_observed_start:
                        logger.info(
                            "Codex run start inferred from advancing footer session=%s",
                            tmux_name,
                        )
            else:
                observed_working = run_phase_is_active(
                    decision.phase
                ) and run_evidence_survives_startup(
                    decision.reason,
                    active_turn=active_turn,
                    session_started_at=session_starts.get(tmux_name),
                    now=reference,
                )
            if limited or decision.reason == "completed-footer":
                # A missed Stop hook must not keep advancing the completion
                # identity and rearm every consumer's ready cue on each poll.
                observed_working = False
            work_record = work_history.observe(
                tmux_name,
                working=observed_working,
                turn_started_at=turn_started_at,
                turn_ended_at=turn_ended_at,
                correct_observed_start=correct_observed_start,
                now=reference,
            )
            working_since = work_record.working_since
            last_worked_at = resolve_last_worked_at(
                work_record,
                turn_started_at=turn_started_at if active_turn else None,
                turn_ended_at=turn_ended_at,
            )
        # A quiet prompt can briefly look DONE during launch or redraw. Only
        # an actual end hook or final footer after a proven run earns a glow.
        ready_run_seen = bool(previous_pane.get("ready_run_seen"))
        ready_stamp = _parse_iso(previous_pane.get("ready_completed_at"))
        run_proven = observed_codex_footer or (
            active_turn and decision.phase == PHASE_RUNNING
            and _parse_iso(turn_started_at) is not None
        )
        if decision.reason == "in-flight-footer":
            # The first spinner invalidates the prior finish immediately;
            # a fresh completion still needs advancing-clock proof below.
            ready_stamp = None
        if run_proven:
            ready_run_seen = True
            ready_stamp = None
        ready_completed_at = None
        if decision.phase == PHASE_DONE:
            hook_end = _parse_iso(turn_ended_at)
            hook_start = _parse_iso(turn_started_at)
            if completed_footer:
                if ready_run_seen and new_footer:
                    ready_stamp = reference
                    ready_run_seen = False
                    logger.info("ready completion confirmed by footer session=%s", tmux_name)
            if (not active_turn and hook_end is not None
                    and (hook_start is None or hook_end >= hook_start)
                    and (ready_stamp is None or (hook_start is not None and hook_start > ready_stamp))):
                ready_stamp = hook_end
                ready_run_seen = False
            ready_completed_at = ready_stamp
        pane_store.setdefault(tmux_name, {}).update({
            "ready_run_seen": ready_run_seen,
            "ready_completed_at": ready_stamp.isoformat() if ready_stamp else "",
            "ready_footer_last": completed_footer or previous_pane.get("ready_footer_last", ""),
            "display_run_started_at": previous_pane.get("display_run_started_at", ""),
        })
        task_started_at = resolve_display_run_started_at(
            decision.phase,
            None if limited else resolve_run_started_at(
                agent if isinstance(agent, dict) else None,
                active_turn=active_turn,
                working_since=working_since,
                allow_observed_codex=observed_codex_footer,
            ),
            pane_store.setdefault(tmux_name, {}),
            reference,
        )
        native_goal_active, goal_started_at = (
            grok_thread_goal_clock(reg) if kind == "grok" else codex_thread_goal_clock(
                reg, reference, task_started_at, session_starts.get(tmux_name)
            )
        )
        # Vibe has no native goal store; a goal-mode launch sends the
        # objective as "Goal: ..." text, which is that session's active goal.
        vibe_goal_active = kind == "vibe" and bool(vibe_goal_for_session(reg))
        display_started_at = (goal_started_at if native_goal_active and task_started_at is not None
                              and goal_started_at is not None else task_started_at)
        previous_clock = previous_pane.get("run_clock") or {}
        native_started_at = _parse_iso((agent or {}).get("active_started_at"))
        previous_turn = _parse_iso(previous_clock.get("native_started_at"))
        model_at_capacity = decision.phase in {"RATE", PHASE_STOPPED} and (
            pane_model_at_capacity(pane_text) if pane_text.strip() else (
                previous_pane.get("model_at_capacity") is True
                and (previous_turn is None or native_started_at is None or previous_turn == native_started_at)
                and not hook_ended
            )
        )
        display_started_at, paused_elapsed, clock_state = resolve_paused_run_clock(
            display_started_at, now=reference, running=run_phase_is_active(decision.phase),
            waiting=decision.phase in {PHASE_ATTN, "RATE"} or model_at_capacity,
            native_started_at=native_started_at, previous=previous_clock,
        )
        pane_store[tmux_name].update(run_clock=clock_state, model_at_capacity=model_at_capacity)
        live_effort = codex_footer_reasoning_effort(pane_text) if kind in CODEX_TRANSCRIPT_KINDS else ""
        if not live_effort and kind == "vibe":
            live_effort = vibe_session_effort(reg)
        _, launch_effort = task_time_dimensions(reg)
        review_worktrees = workflow_review_worktrees(reg)
        entries.append(
            AgentStatusEntry(
                key=key,
                category=read_task_category(
                    state_dir or default_state_dir(), str(reg.get("project_path") or ""), feature_key
                ),
                reasoning_effort=live_effort or str(reg.get("observed_reasoning_effort") or launch_effort),
                live_reasoning_effort=live_effort,
                model=model,
                phase=decision.phase,
                last_activity_at=last_activity,
                run_token=run_token,
                kind=kind,
                tmux_name=tmux_name,
                note_id=note_id,
                active_turn=active_turn,
                phase_reason=decision.reason,
                codex_instance=codex_instance,
                project_path=_project_path_for(reg, agent),
                worktree_path=review_worktrees[0] if review_worktrees else _worktree_path_for(reg, agent),
                review_worktrees=review_worktrees,
                run_started_at=display_started_at,
                paused_elapsed_seconds=paused_elapsed,
                task_started_at=task_started_at,
                last_worked_at=last_worked_at,
                ready_completed_at=ready_completed_at,
                session_started_at=session_starts.get(tmux_name),
                goal_active=(
                    pane_has_active_goal(pane_text)
                    or native_goal_active
                    or (kind == "opencode" and active_goal(
                        reg, pane_text, active_turn or run_phase_is_active(decision.phase),
                    ))
                    or vibe_goal_active
                ),
                queued_reset_at=reset_at,
                model_at_capacity=model_at_capacity,
                running_before_quota=running_before_quota,
                provider_exhausted=provider_exhausted,
                idle_phase=idle_phase,
            )
        )

    # Linked agents whose tmux is gone still publish DONE so badges survive restarts.
    for agent in agents.values():
        if not isinstance(agent, dict):
            continue
        token = str(agent.get("token") or agent.get("queue_id") or "").strip()
        if not token or token in seen_keys:
            continue
        note_id = str(agent.get("phrase_automation_note_id") or "").strip()
        if not note_id and not bool(agent.get("active_turn")):
            # Unlinked finished agents without note id are not consumer-facing.
            continue
        last_activity = resolve_last_activity_at(agent, now=reference)
        decision = resolve_lifecycle_decision(
            alive=False,
            active_turn=False,
            agent=agent,
            last_activity_at=last_activity,
            now=reference,
        )
        entries.append(
            AgentStatusEntry(
                key=token,
                phase=decision.phase,
                last_activity_at=last_activity,
                run_token=token,
                kind=str(agent.get("kind") or "").strip(),
                tmux_name="",
                note_id=note_id,
                active_turn=False,
                phase_reason=decision.reason,
                codex_instance=_codex_instance_from_agent(agent),
                project_path=_project_path_for({}, agent),
                worktree_path=_worktree_path_for({}, agent),
            )
        )
        seen_keys.add(token)

    print(entries)
    return entries


def log_phase_transitions(
    entries: list[AgentStatusEntry],
    *,
    state: dict[str, tuple[str, str]] | None = None,
) -> list[tuple[str, str, str]]:
    """Log initial phases and real transitions; return transitions for tests.

    Stable polls stay silent. A reason-only change is retained for the next
    transition and emitted at DEBUG, while a color-changing phase transition is
    emitted at INFO with its winning evidence.
    """
    store = _published_phases if state is None else state
    seen: set[str] = set()
    transitions: list[tuple[str, str, str]] = []
    for entry in entries:
        key = (entry.key or entry.tmux_name).strip()
        if not key:
            continue
        seen.add(key)
        current = (entry.phase, entry.phase_reason)
        previous = store.get(key)
        store[key] = current
        if previous is None:
            logger.info(
                "agent phase observed key=%s tmux=%s kind=%s phase=%s reason=%s",
                key,
                entry.tmux_name,
                entry.kind,
                entry.phase,
                entry.phase_reason,
            )
            continue
        if previous[0] != entry.phase:
            transitions.append((key, previous[0], entry.phase))
            logger.info(
                "agent phase transition key=%s tmux=%s kind=%s from=%s to=%s reason=%s",
                key,
                entry.tmux_name,
                entry.kind,
                previous[0],
                entry.phase,
                entry.phase_reason,
            )
        elif previous[1] != entry.phase_reason:
            logger.debug(
                "agent phase evidence changed key=%s tmux=%s phase=%s from=%s to=%s",
                key,
                entry.tmux_name,
                entry.phase,
                previous[1],
                entry.phase_reason,
            )
    for stale_key in set(store) - seen:
        store.pop(stale_key, None)
    return transitions


def publisher_runtime_metadata() -> dict[str, Any]:
    """Return observable identity for the code serving this snapshot."""
    current = {
        name: _source_digest(path) for name, path in _RUNTIME_SOURCE_PATHS.items()
    }
    sources = {
        name: {
            "path": str(_RUNTIME_SOURCE_PATHS[name]),
            "loaded_digest": _LOADED_RUNTIME_DIGESTS[name],
            "on_disk_digest": current[name],
            "current": bool(
                _LOADED_RUNTIME_DIGESTS[name]
                and current[name]
                and _LOADED_RUNTIME_DIGESTS[name] == current[name]
            ),
        }
        for name in sorted(_RUNTIME_SOURCE_PATHS)
    }
    return {
        "pid": os.getpid(),
        "started_at": _RUNTIME_STARTED_AT,
        "loaded_digest": _combined_digest(_LOADED_RUNTIME_DIGESTS),
        "on_disk_digest": _combined_digest(current),
        "source_current": all(row["current"] for row in sources.values()),
        "sources": sources,
    }


def _note_row_priority(row: dict[str, Any]) -> tuple[bool, bool]:
    """Rank a live run above idle duplicates in the published note index."""
    return (
        bool(row.get("run_active")) or row.get("phase") == PHASE_RUNNING,
        bool(str(row.get("tmux_name") or "").strip()),
    )


def build_status_snapshot(
    entries: list[AgentStatusEntry],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Assemble the published snapshot document from status entries.

    Args:
        entries: Derived status rows.
        now: Snapshot timestamp.

    Returns:
        Additive JSON document with ``entries``, ``by_note_id``, ``by_tmux``.
        When several entries link one note, the note index prefers a live run
        over a dead tracker duplicate regardless of entry order.
    """
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    rows = worktree_annotated_rows(entries, now=reference)
    by_note: dict[str, dict[str, Any]] = {}
    by_tmux: dict[str, dict[str, Any]] = {}
    for row in rows:
        note_id = str(row.get("note_id") or "").strip()
        tmux_name = str(row.get("tmux_name") or "").strip()
        if note_id:
            previous = by_note.get(note_id)
            if previous is None or _note_row_priority(row) > _note_row_priority(previous):
                by_note[note_id] = row
        if tmux_name:
            by_tmux[tmux_name] = row
    return {
        "updated_at": reference.astimezone(timezone.utc).isoformat(),
        "runtime": publisher_runtime_metadata(),
        "entries": rows,
        "by_note_id": by_note,
        "by_tmux": by_tmux,
    }


@log_call(logger)
def write_status_snapshot(
    snapshot: dict[str, Any],
    *,
    path: Path | None = None,
) -> Path:
    """Atomically write the status snapshot for consumers.

    Args:
        snapshot: Document from :func:`build_status_snapshot`.
        path: Destination path; defaults to tracker state dir.

    Returns:
        Path written.
    """
    target = path or snapshot_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(snapshot, indent=2, sort_keys=True) + "\n"
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, target)
    # Debug only: the monitor tick writes every second; avoid log spam.
    logger.debug(
        "agent_status_publisher: snapshot written path=%s entries=%s",
        target,
        len(snapshot.get("entries") or []),
    )
    return target


def read_status_snapshot(path: Path | None = None) -> dict[str, Any]:
    """Load a published status snapshot; empty document when missing."""
    target = path or snapshot_path()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return {"entries": [], "by_note_id": {}, "by_tmux": {}}
    if not isinstance(raw, dict):
        return {"entries": [], "by_note_id": {}, "by_tmux": {}}
    raw.setdefault("entries", [])
    raw.setdefault("by_note_id", {})
    raw.setdefault("by_tmux", {})
    return raw


def _get_outline_sync() -> KittyOutlineSync:
    """Return the process-wide Kitty outline sync, creating it on first use."""
    global _outline_sync
    if _outline_sync is None:
        _outline_sync = KittyOutlineSync(logger=_OutlineLoggerAdapter())
    return _outline_sync


class _OutlineLoggerAdapter:
    """Adapt stdlib logger to the ``info/warn/error(source, **params)`` facade."""

    def info(self, source: str, **params: Any) -> None:
        """Forward an informational outline event to the module logger."""
        logger.info("%s %s", source, params)

    def warn(self, source: str, **params: Any) -> None:
        """Forward an outline warning to the module logger."""
        logger.warning("%s %s", source, params)

    def error(self, source: str, **params: Any) -> None:
        """Forward an outline error to the module logger."""
        logger.error("%s %s", source, params)


@log_call(logger)
def apply_outlines_from_entries(
    entries: list[AgentStatusEntry],
    *,
    outline_sync: KittyOutlineSync | None = None,
    registry_rows: list[dict[str, Any]] | None = None,
    quota: Mapping[str, Any] | None = None,
) -> dict[str, str]:
    """Apply Kitty edge outlines for published status entries.

    Parameters: entries - latest live status rows; outline_sync - optional test syncer;
        registry_rows - rows for notes and session-specific workflow plans; quota - optional status-poller snapshot.
    Returns: outline fingerprints keyed by outline identity.
    """
    print(f"entries={object.__repr__(entries)} outline_sync={outline_sync} registry_rows={object.__repr__(registry_rows)} quota={object.__repr__(quota)}")
    syncer = outline_sync or _get_outline_sync()
    live = [e for e in entries if (e.tmux_name or "").strip()]
    rows = worktree_annotated_rows(live)
    notes = outline_notes_from_status_entries(rows)
    phases: dict[str, str] = {}
    note_tmux: dict[str, str] = {}
    workflow_projects: dict[str, str] = {}
    workflow_by_tmux = {
        str(row.get("tmux_name") or "").strip(): row for row in registry_rows or ()
    }
    # Antigravity quota windows are scoped per model pool, so the terminal
    # banner needs the same session model the status bar displays.
    for row in rows:
        reg_row = workflow_by_tmux.get(str(row.get("tmux_name") or "").strip())
        if reg_row is not None and not str(row.get("model") or "").strip():
            row["model"] = _session_model_for_quota(None, reg_row)
    for entry in live:
        outline_id = (entry.note_id or entry.tmux_name or entry.key).strip()
        if not outline_id:
            continue
        phases[outline_id] = window_phase(entry.phase, entry.provider_exhausted, entry.idle_phase)
        if entry.tmux_name:
            note_tmux[outline_id] = entry.tmux_name
        if entry.project_path:
            row = workflow_by_tmux.get(entry.tmux_name, {})
            plan = assigned_workflow_path(row) if row.get("project_path") == entry.project_path else None
            workflow_projects[outline_id] = str(plan) if plan else entry.project_path
    try:
        failover_targets = codex_failover.failover_targets_by_outline_id(
            [workflow_by_tmux[name] for name in note_tmux.values() if name in workflow_by_tmux],
            status=quota,
        )
        banners = terminal_banners_for_entries(
            rows, status=quota, failover_targets=failover_targets,
            preferred_codex=preferred_codex_instance(),
        )
    except Exception as exc:  # pragma: no cover - defensive boundary
        logger.warning("terminal banners unavailable: %s", exc)
        banners = {}
    try:
        ages = activity_ages_for_entries(rows)
    except Exception as exc:  # pragma: no cover - defensive boundary
        logger.warning("activity ages unavailable: %s", exc)
        ages = {}
    try:
        tags = note_tags_for_entries(rows, registry_rows=registry_rows)
    except Exception as exc:  # pragma: no cover - defensive boundary
        logger.warning("note tags unavailable: %s", exc)
        tags = {}
    try:
        result = syncer.sync(
            notes=notes,
            phases=phases,
            note_tmux=note_tmux,
            rate_limit_timers=banners,
            activity_ages=ages,
            note_tags=tags,
            workflow_projects=workflow_projects,
            completion_ids={
                (e.note_id or e.tmux_name or e.key).strip(): e.ready_completed_at.isoformat()
                for e in live if e.phase == PHASE_DONE and e.ready_completed_at is not None
            },
        )
    except Exception as exc:  # pragma: no cover - defensive boundary
        logger.warning("outline apply failed: %s", exc)
        result = {}
    print(result)
    return result


@log_call(logger)
def publish_model_status_bar(
    entries: list[AgentStatusEntry],
    registry_rows: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    state_dir: Path | None = None,
    harness_rates: list[dict[str, object]] | None = None,
) -> None:
    """Publish the provider-grouped dock indicator payload (best effort).

    The optional model status bar extension reads this document; a failure here
    must never break lifecycle publishing or outlines, so every error is logged
    and swallowed.

    Parameters: entries - status rows for this tick.
        registry_rows: ACC session registry rows.
        now: Reference clock.
        state_dir: Tracker state directory owning the payload file.
        harness_rates: Optional rates already collected outside lifecycle publication.
    Returns: None.
    """
    print(f"entries={object.__repr__(entries)} registry_rows={object.__repr__(registry_rows)} now={now} state_dir={state_dir} harness_rates={harness_rates}")
    try:
        from acc_model_status_bar import publish_model_status

        publish_model_status(entries, registry_rows, now=now, state_dir=state_dir,
                             harness_rates=harness_rates)
    except Exception as exc:  # noqa: BLE001 - indicator payload is best effort
        logger.warning("model status bar publish failed: %s", exc)
    print(None)


def awaiting_finish_hooks(
    state: dict[str, Any], snapshot: dict[str, Any]
) -> dict[str, str]:
    """Identify voiced completions that may still receive a native end hook.

    Parameters: state - tracker lifecycle state; snapshot - observed phases and completion evidence.
    Returns: run tokens and turn start timestamps, most recent completion first.
    """
    print(f"state={object.__repr__(state)} snapshot={object.__repr__(snapshot)}")
    agents = state.get("agents", {})
    retired = state.get("retired_end_hook_agents", {})
    completed = {
        row.get("run_token"): row.get("ready_completed_at")
        for row in snapshot.get("entries", [])
        if row.get("phase") == PHASE_DONE and row.get("phase_reason") in {"completed-footer", "settled-empty-prompt"}
    }
    pending = [
        (token, agent) for token, agent in {**retired, **agents}.items()
        if agent.get("voice") and (
            agent.get("session_completion_pending_hook")
            or (agent.get("active_turn") and token in completed)
        )
    ]
    pending.sort(
        key=lambda item: (
            item[1].get("active_completed_at") if item[1].get("session_completion_pending_hook")
            else completed.get(item[0])
        ) or item[1].get("active_started_at") or "",
        reverse=True,
    )
    result = {token: agent.get("active_started_at") or "" for token, agent in pending}
    print(result)
    return result


def rate_limit_announcement_deadline(row: dict, status: dict, at: datetime, *, capture: Callable[[str], str | None] = capture_pane_tail, model: str = "") -> float | None:
    """Resolve genuine throttling evidence and its optional reset deadline.

    Parameters: row - published lifecycle entry; status - account quota document;
        at - reference UTC instant; capture - pane reader for provider error evidence;
        model - session model scoping provider quota pools such as Antigravity's.
    Returns: reset epoch, zero for a limit without timing, or None without evidence.
    """
    print(f"row={row} status={object.__repr__(status)} at={at} capture={capture} model={model}")
    result = None
    if row.get("phase") == "RATE" and "rate_speech_deadline" in row:
        deadline = row["rate_speech_deadline"]
        if deadline is not None and (deadline == 0 or deadline > at.timestamp()):
            result = deadline
    elif row.get("phase") == "RATE":
        reason = row.get("phase_reason")
        if reason == "auto-continue-reset":
            try:
                deadline = datetime.fromisoformat(row.get("queued_reset_at") or "").timestamp()
                if deadline > at.timestamp():
                    result = deadline
            except (TypeError, ValueError):
                pass
        elif reason == "rate-limit-poller":
            timer = timer_for_kind(
                str(row.get("kind") or ""), instance=row.get("codex_instance"),
                status=status, now=at.timestamp(), model=model,
            )
            if timer is not None:
                result = float(timer.deadline)
        elif reason == "provider-error":
            pane = capture(str(row.get("tmux_name") or ""))
            if pane is not None:
                error = provider_error_message(pane)
                if error and is_rate_limit_error(error):
                    result = 0.0
    print(result)
    return result


def rate_limit_instance_key(row: dict) -> str:
    """Identify the shared harness account independently of terminal sessions.

    Parameters: row - lifecycle identity containing kind and optional CX account.
    Returns: stable harness/account key matching the terminal's instance identity.
    """
    print(f"row={row}")
    kind = str(row.get("kind") or "")
    instance = str(row.get("codex_instance") or "1") if kind == "codex" else "1"
    result = f"{kind}:{instance}"
    print(result)
    return result


def rate_limit_announcement_text(row: dict, deadline: float, at: datetime) -> str:
    """Compose a concise harness/account message with known reset timing.

    Parameters: row - lifecycle identity;
        deadline - reset epoch or zero when unknown; at - reference UTC instant.
    Returns: complete spoken rate-limit message.
    """
    print(f"row={row} deadline={deadline} at={at}")
    kind = str(row.get("kind") or "")
    names = {"codex": "Codex", "claude": "Claude", "grok": "Grok", "openrouter": "OpenRouter",
             "nvidia": "NVIDIA", "qwen": "Local", "opencode": "OpenCode", "antigravity": "Antigravity", "cline": "Cline", "api": "API"}
    instance = rate_limit_instance_key(row).rsplit(":", 1)[1]
    result = f"{names.get(kind, kind)} instance {instance} rate limited."
    remaining = max(0, deadline - at.timestamp()) if deadline else 0
    if remaining:
        minutes = max(1, math.ceil(remaining / 60))
        days, minutes = divmod(minutes, 1440)
        hours, minutes = divmod(minutes, 60)
        parts = [f"{value} {unit}{'s' if value != 1 else ''}" for value, unit in
                 ((days, "day"), (hours, "hour"), (minutes, "minute")) if value]
        clock = datetime.fromtimestamp(deadline).strftime("%H:%M")
        result += f" Reset in {' and '.join(parts)} at {clock}."
    print(result)
    return result


def rate_limit_clock_speech(deadline: float) -> str:
    """Express a local 24-hour reset time clearly for the speech engine.

    Parameters: deadline - reset instant as epoch seconds.
    Returns: naturally spoken 24-hour clock wording.
    """
    print(f"deadline={deadline}")
    local = datetime.fromtimestamp(deadline)
    hour, minute = local.hour, local.minute
    if hour == 0 and minute == 0:
        result = "midnight"
    elif minute == 0 and hour <= 12:
        result = "noon" if hour == 12 else f"{hour} o'clock"
    elif minute == 0:
        result = f"{hour} hundred"
    elif minute < 10:
        result = f"{hour} oh {minute}"
    else:
        result = f"{hour} {minute}"
    print(result)
    return result


def rate_limit_speech_text(message: str, deadline: float, at: datetime) -> str:
    """Convert the logged reset clock to speech-friendly wording.

    Parameters: message - alert containing a digital clock if timed; deadline - reset epoch or zero; at - reference UTC instant.
    Returns: spoken rate-limit alert.
    """
    print(f"message={message} deadline={deadline} at={at}")
    result = message
    if deadline and deadline > at.timestamp():
        digital_clock = datetime.fromtimestamp(deadline).strftime("%H:%M")
        result = message.removesuffix(f"at {digital_clock}.") + f"at {rate_limit_clock_speech(deadline)}."
    print(result)
    return result


def completion_running_tokens(
    entries: list[dict[str, Any]], *, was_running: bool, previous_tokens: list[str],
) -> set[str]:
    """Find the sessions that start or sustain a completion cycle.

    Parameters: entries - current lifecycle rows; was_running - whether a cycle is armed;
        previous_tokens - session identities from the last running observation.
    Returns: active work identities and turns held by model capacity or a pending answer.
    """
    print(f"entries={entries} was_running={was_running} previous_tokens={previous_tokens}")
    inferred_reasons = {REASON_RECENT_PANE_ACTIVITY, "empty-prompt-grace", "inactive-shell-grace"}
    # STOPPED/INTERRUPTED are deliberate endings and a RATE wait is announced
    # through the combined rate path, so an in-flight turn flag does not
    # sustain a cycle in those phases.
    terminal_phases = {PHASE_STOPPED, PHASE_INTERRUPTED, "RATE"}
    running = set()
    for row in entries:
        token = row.get("run_token") or row.get("key") or row.get("tmux_name") or ""
        phase = row.get("phase")
        reason = row.get("phase_reason")
        if row.get("model_at_capacity") is True:
            running.add(token)
        elif row.get("active_turn") and phase not in terminal_phases:
            # A hook-confirmed in-flight turn is direct evidence for every
            # harness, including Vibe: its pane can briefly show a completion
            # footer while the turn is still active, and its goal flag stays
            # set after that prompt completes.
            running.add(token)
        elif phase == PHASE_RUNNING and (
            reason not in inferred_reasons
            or (was_running and token in previous_tokens)
        ):
            running.add(token)
        elif reason == AWAITING_USER_ANSWER and was_running and token in previous_tokens:
            # A parked question can outlive a turn and reappear during restore
            # or redraw. It extends an observed turn but cannot start one.
            running.add(token)
        elif was_running and phase == PHASE_DONE and row.get("goal_active") and row.get("kind") != "vibe":
            # Native goals can resume between turns. Vibe's goal flag comes
            # from its last prompt and stays set after that prompt completes.
            running.add(token)
    print(running)
    return running


def claim_all_agents_finished(
    snapshot: dict[str, Any],
    *,
    state_dir: Path | None = None,
    awaiting_hooks: dict[str, str] | None = None,
    completed_hook: tuple[str, str] | None = None,
) -> bool | str | dict | None:
    """Claim the end of an observed work cycle once, allowing time for a native end hook.

    Parameters: snapshot - timestamped lifecycle rows; state_dir - isolated tracker directory; awaiting_hooks - voiced turns awaiting end hooks; completed_hook - token and start time of the delivered end hook.
    Returns: True for a generic claim, a rate-limited row or timed-out hook token for a combined claim, False without a claim, or None when this hook was already covered.
    """
    print(f"snapshot={snapshot} state_dir={state_dir} awaiting_hooks={awaiting_hooks} completed_hook={completed_hook}")
    base = state_dir or default_state_dir()
    base.mkdir(parents=True, exist_ok=True)
    stamp = _parse_iso(snapshot.get("updated_at")) or datetime.now(timezone.utc)
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    path = base / "all-finished-transition.json"
    result = False
    with (base / "all-finished-transition.lock").open("a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            previous = json.loads(path.read_text())
        except (OSError, ValueError):
            previous = {}
        if previous.get("boot_id") != boot:
            previous = {}
        prior_stamp = _parse_iso(previous.get("updated_at"))
        covered = previous.get("covered_hooks", {})
        already_covered = completed_hook is not None and covered.get(completed_hook[0]) == completed_hook[1]
        if already_covered:
            result = None
        elif prior_stamp is None or stamp > prior_stamp:
            was_running = bool(previous.get("running"))
            previous_tokens = previous.get("running_tokens", [])
            running = completion_running_tokens(
                snapshot.get("entries", []), was_running=was_running, previous_tokens=previous_tokens,
            )
            result = was_running and not running
            record = {"updated_at": stamp.isoformat(), "running": bool(running),
                      "running_tokens": sorted(running) if running else previous_tokens,
                      "boot_id": boot}
            combined_rates = previous.get("combined_rates", {})
            rate_row = next(
                (row for row in snapshot.get("entries", [])
                 if row.get("phase") == "RATE" and row.get("rate_speech_deadline") is not None
                 and (row.get("run_token") or row.get("key") or row.get("tmux_name")) in record["running_tokens"]),
                None,
            )
            pending = next(
                ((token, started_at) for token, started_at in (awaiting_hooks or {}).items()
                 if covered.get(token) != started_at),
                None,
            )
            if result and rate_row and not completed_hook:
                key = rate_limit_instance_key(rate_row)
                token = rate_row.get("run_token")
                if token and "turn_started_at" in rate_row:
                    covered[token] = rate_row["turn_started_at"]
                combined_rates[key] = {
                    "announced_at": stamp.isoformat(), "reset_at": rate_row["rate_speech_deadline"],
                    "sessions": [rate_row["tmux_name"]] if rate_row.get("tmux_name") else [],
                }
                result = rate_row
            elif result and pending:
                waiting_since = _parse_iso(previous.get("waiting_since")) or stamp
                if stamp - waiting_since < timedelta(seconds=10):
                    result = False
                    record.update(running=True, waiting_since=waiting_since.isoformat())
                else:
                    token, started_at = pending
                    covered[token] = started_at
                    result = token
            if combined_rates:
                record["combined_rates"] = combined_rates
            if covered:
                record["covered_hooks"] = covered
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps(record))
            temporary.replace(path)
    print(result)
    return result


def hook_running_snapshot(state: dict[str, Any], *, state_dir: Path | None = None) -> dict[str, Any]:
    """Overlay synchronous hook state on the latest shared lifecycle view.

    Parameters: state - locked tracker state after a hook; state_dir - tracker directory.
    Returns: timestamped running rows, preserving untracked sessions, blocked statuses and current goal deferrals.
    """
    print(f"state={object.__repr__(state)} state_dir={state_dir}")
    snapshot = read_status_snapshot(snapshot_path(state_dir or default_state_dir()))
    observed_at = _parse_iso(snapshot.get("updated_at"))
    boot_at = time.time() - time.clock_gettime(time.CLOCK_BOOTTIME)
    if observed_at is not None and observed_at.timestamp() < boot_at:
        # The first wrapper can register before the new monitor publishes.
        snapshot = {}
        observed_at = None
    agents = state.get("agents", {})
    rows = [dict(row) for row in snapshot.get("entries", []) if row.get("run_token") not in agents]
    published = {row.get("run_token"): row for row in snapshot.get("entries", []) if row.get("run_token")}
    for token, agent in agents.items():
        row = published.get(token) or {}
        started = _parse_iso(agent.get("active_started_at"))
        ended = _parse_iso(agent.get("active_completed_at"))
        # A new prompt overrides an older blocked/idle snapshot. For the same
        # turn, preserve the publisher's blocked presentation.
        newer_turn = started is not None and (observed_at is None or started > observed_at)
        newer_end = ended is not None and (observed_at is None or ended > observed_at)
        running = bool(agent.get("active_turn")) and (not row or newer_turn or row.get("phase") == PHASE_RUNNING)
        goal_active = bool(agent.get("goal_completion_deferred"))
        checked_at = _parse_iso(agent.get("goal_completion_checked_at"))
        # A newer native observation may see a paused/deleted goal even when
        # no further Stop hook arrives. Do not keep an old hook deferral alive.
        if row and observed_at is not None and checked_at is not None and observed_at > checked_at:
            goal_active = bool(row.get("goal_active"))
        stopped_by_limit = started is not None and agent.get("rate_limited_turn_at") == agent.get("active_started_at")
        if (row.get("kind") == "vibe" and not newer_turn and not newer_end
                and (row.get("phase_reason") == AWAITING_USER_ANSWER
                     or (row.get("phase") == PHASE_RUNNING and row.get("phase_reason") == "in-flight-footer"))):
            # A native Vibe replay can run before ACC observes its start.
            # The live spinner or question is evidence even on an idle hook record.
            rows.append(row)
        elif row.get("model_at_capacity") is True and not newer_turn and not newer_end:
            rows.append(row)
        elif not newer_turn and ((row.get("phase") == "RATE" and row.get("model_at_capacity") is not True) or (
                agent.get("active_turn") and row.get("phase_reason") == AWAITING_USER_ANSWER)):
            rows.append(row)
        elif not running and stopped_by_limit:
            rows.append({**row, "run_token": token, "phase": "RATE", "kind": agent.get("kind"),
                         "codex_instance": agent.get("codex_instance"), "turn_started_at": agent["active_started_at"],
                         "rate_speech_deadline": agent["rate_limited_turn_deadline"]})
        else:
            rows.append({"run_token": token, "phase": PHASE_RUNNING if running else PHASE_DONE,
                         "kind": agent.get("kind") or row.get("kind"),
                         "active_turn": bool(agent.get("active_turn")),
                         "phase_reason": "" if newer_turn or row.get("phase_reason") == AWAITING_USER_ANSWER
                         else row.get("phase_reason", ""),
                         "ready_completed_at": "" if newer_turn else row.get("ready_completed_at", ""),
                         "goal_active": goal_active})
    result = {"updated_at": datetime.now(timezone.utc).isoformat(), "entries": rows}
    print(result)
    return result


def all_agents_finished_message(completion_message: str) -> str:
    """Build one announcement from optional final-agent completion text.

    Parameters: completion_message - final agent's spoken completion text.
    Returns: punctuated text for a single announcement.
    """
    print(f"completion_message={completion_message}")
    text = completion_message.strip()
    result = f"All agents finished with {text}" if text else "All agents finished"
    if not result.endswith((".", "!", "?")):
        result += "."
    print(result)
    return result


def announce_finished_transition(
    state: dict[str, Any],
    snapshot: dict[str, Any],
    state_dir: Path,
    completion_text: Callable[[dict[str, Any]], str] | None = None,
    *,
    guard_tracker_write: bool = False,
) -> bool:
    """Queue a running-to-zero announcement from a lifecycle observer.

    Parameters: state - tracker's lifecycle state; snapshot - current phases;
        state_dir - tracker directory; completion_text - optional final-agent wording resolver;
        guard_tracker_write - defer the claim while a tracker transaction is open.
    Returns: True after observing the transition, or False if the tracker is writing.
    """
    print(f"state={object.__repr__(state)} snapshot={object.__repr__(snapshot)} state_dir={state_dir} completion_text={completion_text} guard_tracker_write={guard_tracker_write}")
    awaiting_hooks = awaiting_finish_hooks(state, snapshot)
    with ((state_dir / "state.lock").open("a+") if guard_tracker_write else nullcontext()) as tracker_lock:
        if tracker_lock is not None:
            try:
                # The scanner can arm the speech ledger before saving the
                # active turn. Let the writer or a later poll observe saved
                # state while display updates continue.
                fcntl.flock(tracker_lock.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                print(False)
                return False
        claim = claim_all_agents_finished(
            snapshot, state_dir=state_dir, awaiting_hooks=awaiting_hooks,
        )
    if isinstance(claim, dict):
        agent = state.get("agents", {}).get(claim.get("run_token")) or {}
        at = _parse_iso(snapshot["updated_at"])
        deadline = claim["rate_speech_deadline"]
        message = rate_limit_announcement_text(claim, deadline, at)
        announce_zero_running_agents(state_dir, rate_limit_speech_text(message, deadline, at),
                                     agent.get("voice", ""), rate_limited=True)
    elif isinstance(claim, str):
        agent = state.get("agents", {}).get(claim) or state["retired_end_hook_agents"][claim]
        message = completion_text(agent) if completion_text else agent.get("completion_message", "")
        announce_zero_running_agents(state_dir, message, agent.get("voice", ""))
    elif claim:
        announce_zero_running_agents(state_dir)
    print(True)
    return True


def announce_zero_running_agents(state_dir: Path, completion_message: str = "", voice: str = "", *, rate_limited: bool = False) -> None:
    """Queue the global completion sentence without delaying lifecycle polling.

    Parameters: state_dir - tracker directory owning mute, speed and volume controls; completion_message - optional last-agent text; voice - optional final agent voice; rate_limited - speak a rate notice after the finish prefix.
    Returns: None.
    """
    print(f"state_dir={state_dir} completion_message={completion_message} voice={voice} rate_limited={rate_limited}")
    message = (f"All agents finished. {completion_message}" if rate_limited
               else all_agents_finished_message(completion_message))
    local = Path.home() / ".local/bin/agent-tts"
    engine = str(local) if local.is_file() else shutil.which("agent-tts")
    if engine:
        environment = dict(os.environ)
        environment["CODEX_AGENT_TRACKER_STATE_DIR"] = str(state_dir)
        environment["ATTS_STATE_DIR"] = os.environ.get("ATTS_STATE_DIR") or str(state_dir)
        environment["ATTS_ANNOUNCE_WORKSPACE"] = "0"
        # Observer claims carry no native turn identity. Keep the engine's
        # replay guard even when the launching process inherited a bypass.
        environment.pop("ATTS_PLAYBACK_ALREADY_DEDUPED", None)
        try:
            subprocess.Popen(
                [engine, "announce", "--event", "finish", "--completion-message", message,
                 "--voice", voice or os.environ.get("CODEX_TTS_VOICE") or os.environ.get("CODEX__TTS_VOICE") or "af_aoede"],
                env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True,
            )
        except OSError:
            pass  # An unavailable engine never prevents lifecycle publication.
    print(None)


def announce_terminal_question(registry_entry: dict[str, Any], state_dir: Path) -> None:
    """Queue shared clarification speech with the asking terminal as its context.

    Parameters: registry_entry - asking session's metadata; state_dir - tracker
        state used by the speech engine for shared audio settings.
    Returns: None after queuing speech or when the engine is unavailable.
    """
    print(f"registry_entry={object.__repr__(registry_entry)} state_dir={state_dir}")
    local = Path.home() / ".local/bin/agent-tts"
    engine = str(local) if local.is_file() else shutil.which("agent-tts")
    if engine:
        environment = dict(os.environ)
        environment["CODEX_AGENT_TRACKER_STATE_DIR"] = str(state_dir)
        environment["ATTS_STATE_DIR"] = os.environ.get("ATTS_STATE_DIR") or str(state_dir)
        environment.pop("WINDOWID", None)
        environment.pop("TMUX_PANE", None)
        environment["TMUX"] = environment.get("TMUX") or "tracked"
        name = str(registry_entry.get("tmux_name") or "")
        try:
            result = subprocess.run(
                ["tmux", "display-message", "-p", "-t", f"={name}:", "#{pane_id}"],
                capture_output=True, text=True, check=False, timeout=1,
            )
            pane = result.stdout.strip()
            if result.returncode == 0 and re.fullmatch(r"%\d+", pane):
                environment["TMUX_PANE"] = pane
        except (OSError, subprocess.TimeoutExpired):
            pass  # The engine can still speak with an unknown workspace.
        launch_env = registry_entry.get("launch_env") or {}
        voice = (str(launch_env.get("CLAUDE_CLARIFY_VOICE") or "").strip()
                 or os.environ.get("CLAUDE_CLARIFY_VOICE", "").strip() or "af_jessica")
        try:
            subprocess.Popen(
                [engine, "clarify", "--voice", voice,
                 "--project-name", str(registry_entry.get("project_name") or ""),
                 "--project-path", str(registry_entry.get("project_path") or "")],
                env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True,
            )
        except OSError:
            pass
    print(None)


def announce_new_questions(registry_rows, previous_questions, quiet, pane_store, snapshot, base):
    """Speak once when a supported terminal starts waiting for an answer.

    Parameters: registry_rows - tracked sessions; previous_questions - already waiting names;
        quiet - muted names; pane_store - current waits; snapshot - published rows; base - tracker state path.
    Returns: None.
    """
    print(f"registry_rows={object.__repr__(registry_rows)} previous_questions={previous_questions} quiet={quiet} "
          f"pane_store={object.__repr__(pane_store)} snapshot={object.__repr__(snapshot)} base={base}")
    for session in registry_rows:
        name = session.get("tmux_name")
        if (session.get("kind") in {"vibe", "antigravity"} and name not in previous_questions and name not in quiet
                and pane_store.get(name, {}).get("awaiting_user_answer")
                and snapshot["by_tmux"].get(name, {}).get("phase_reason") == AWAITING_USER_ANSWER):
            announce_terminal_question(session, base)
    print(None)


def publish_agent_status_tick(
    state: dict[str, Any],
    registry_rows: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    capture_pane: Callable[[str], str | None] | None = None,
    tmux_has_session: Callable[[str], bool] | None = None,
    state_dir: Path | None = None,
    apply_outlines: bool = True,
    outline_sync: KittyOutlineSync | None = None,
    activity_state: dict[str, dict[str, Any]] | None = None,
    work_history: WorkHistory | None = None,
    rate_limit_status: dict[str, Any] | None = None,
    harness_rates: list[dict[str, object]] | None = None,
    completion_text: Callable[[dict[str, Any]], str] | None = None,
    persist_effort: bool = True,
    guard_tracker_write: bool = False,
) -> dict[str, Any]:
    """Publish lifecycle status and share live model selections across this tick.

    Parameters: state - Mutable tracker state (``agents``).
        registry_rows: ACC session registry rows.
        now: Reference clock.
        capture_pane: Injectable pane capture.
        tmux_has_session: Injectable live probe.
        state_dir: Tracker directory for snapshots, durable readiness, and attention pulses.
        apply_outlines: When True, drive ACC-owned Kitty outlines.
        outline_sync: Injectable outline syncer for tests.
        activity_state: Injectable activity store for tests.
        work_history: Injectable work-history store for tests; the cached
            per-process store for this state directory is used otherwise.
        rate_limit_status: Optional poller document for tests. Runtime reads
            the same status file as the terminal's rate-limit banner.
        harness_rates: Latest background rate rows, avoiding a synchronous scan.
        completion_text: Optional resolver for final-agent speech when the end hook times out.
        persist_effort: Persist effort in a standalone tick. The continuous publisher
            delegates this to its independent effort poller.
        guard_tracker_write - defer speech claims while a tracker transaction is open.

    Returns: The snapshot document that was written. Persists changed live Codex effort
        and queues a completion sentence on a running-to-zero transition.
    """
    print(f"state={object.__repr__(state)} registry_rows={object.__repr__(registry_rows)} now={now} capture_pane={capture_pane} tmux_has_session={tmux_has_session} state_dir={state_dir} apply_outlines={apply_outlines} outline_sync={outline_sync} activity_state={object.__repr__(activity_state)} work_history={work_history} rate_limit_status={object.__repr__(rate_limit_status)} harness_rates={harness_rates} completion_text={completion_text} persist_effort={persist_effort} guard_tracker_write={guard_tracker_write}")
    base = state_dir or default_state_dir()
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    pulses = load_attention_pulse_at(state_dir=base, now=reference)
    history = work_history if work_history is not None else load_work_history(
        state_dir=base
    )
    pane_store = _pane_activity if activity_state is None else activity_state
    registered = {
        str(row["tmux_name"]).strip(): str(row.get("id") or "")
        for row in registry_rows if row.get("tmux_name")
    }
    for name in tuple(pane_store):
        if (name not in registered
                or pane_store[name].get("session_id", registered[name]) != registered[name]):
            del pane_store[name]
    missing = registered.keys() - pane_store.keys() - {""}
    if missing:
        previous = read_status_snapshot(snapshot_path(base))
        saved = previous.get("readiness") or {}
        for name in missing:
            row = saved.get(name) if isinstance(saved, dict) else None
            row = row if isinstance(row, dict) else {}
            if row.get("session_id", registered[name]) != registered[name]:
                continue
            readiness = {key: row[key] for key in READINESS_FIELDS if key in row}
            if not readiness.get("ready_completed_at") and "session_id" not in row:
                # Older publishers exposed hook-only proof in the live row
                # without copying it to the readiness record.
                entry = (previous.get("by_tmux") or {}).get(name) or {}
                if _parse_iso(entry.get("ready_completed_at")) is not None:
                    readiness["ready_completed_at"] = entry["ready_completed_at"]
            if readiness:
                pane_store[name] = {**readiness, "session_id": registered[name]}
        restored = sum(name in pane_store for name in missing)
        if restored:
            logger.info("restored readiness state sessions=%d", restored)
    previous_questions = {name for name, pane in pane_store.items() if pane.get("awaiting_user_answer")}
    quota = read_rate_limit_status() if rate_limit_status is None else rate_limit_status
    entries = build_agent_status_entries(
        state,
        registry_rows,
        now=reference,
        capture_pane=capture_pane,
        tmux_has_session=tmux_has_session,
        attention_pulse_at=pulses,
        activity_state=activity_state,
        work_history=history,
        rate_limit_status=quota,
        state_dir=base,
    )
    # Handoffs, announcements and the taskbar read registry metadata. Give
    # them the same observation without changing the saved launch or resume.
    live_models = {entry.tmux_name: entry.model for entry in entries if entry.model}
    if live_models:
        registry_rows = [
            {**row, "observed_model": live_models[row["tmux_name"]]}
            if row.get("tmux_name") in live_models else row
            for row in registry_rows
        ]
    if persist_effort:
        previous_efforts = {
            row.get("tmux_name"): row.get("observed_reasoning_effort") for row in registry_rows
        }
        effort_changes = {
            (registered[entry.tmux_name], entry.tmux_name): entry.live_reasoning_effort
            for entry in entries
            if entry.live_reasoning_effort and registered.get(entry.tmux_name)
            and entry.live_reasoning_effort != previous_efforts.get(entry.tmux_name)
        }
        if effort_changes:
            save_observed_reasoning_efforts(effort_changes, base, reference.timestamp())
    history.flush(now=reference)
    try:
        queued = {
            entry.tmux_name: entry.queued_reset_at.timestamp()
            for entry in entries
            if entry.phase == "RATE" and entry.phase_reason == "auto-continue-reset"
            and entry.queued_reset_at is not None
        }
        running = {
            entry.tmux_name for entry in entries
            if entry.running_before_quota and entry.phase in {PHASE_RUNNING, "RATE"}
        }
        sources = running.union(queued)
        failovers = codex_failover.auto_failover_once(
            [row for row in registry_rows if row.get("tmux_name") in sources],
            quota=quota,
            now=reference.timestamp(),
            root=base,
            tmux_has_session=tmux_has_session,
            queued_resets=queued,
            still_queued=lambda name: queued_reset_at(
                (capture_pane or capture_pane_tail)(name) or "", now=reference
            ) is not None,
        )
        for item in failovers:
            logger.info(
                "CLI auto failover session=%s from=%s to=%s status=%s",
                item.get("session_id"),
                item.get("from_instance"),
                item.get("to_instance"),
                item.get("status"),
            )
    except Exception as exc:  # pragma: no cover - defensive boundary
        logger.warning("CLI auto failover failed: %s", exc)
    log_phase_transitions(entries)
    sync_terminal_clocks(entries)
    snapshot = build_status_snapshot(entries, now=reference)
    snapshot["codex_weekly_restricted"] = {
        str(instance): reset for instance, reset in
        codex_weekly_restrictions(quota, now=reference.timestamp(), state_dir=base).items()
    }
    attach_session_skills(snapshot, registry_rows, state_dir=base)
    try:
        attach_task_estimates(snapshot, registry_rows, state_dir=base, now=reference)
        for entry in entries:
            row = snapshot["by_tmux"].get(entry.tmux_name) or {}
            entry.task_time_estimate = row.get("task_time_estimate")
    except (OSError, sqlite3.Error, ValueError) as exc:
        logger.warning("task time estimates unavailable: %s", exc)
    # A boot poll can run before the terminals are reopened. Keep completion
    # proof for registered conversations even while their live rows are absent.
    snapshot["readiness"] = {}
    for name, session_id in registered.items():
        pane = pane_store.get(name)
        if pane is None:
            continue
        if name not in snapshot["by_tmux"]:
            # Drop in-flight evidence from the old process.
            completed_at = pane.get("ready_completed_at")
            if not completed_at:
                del pane_store[name]
                continue
            pane = pane_store[name] = {"ready_completed_at": completed_at}
        pane["session_id"] = session_id
        snapshot["readiness"][name] = {
            "session_id": session_id,
            **{key: pane.get(key) for key in READINESS_FIELDS},
        }
    quiet = {row.get("tmux_name") for row in registry_rows
             if str((row.get("launch_env") or {}).get("ATTS_SUPPRESS_ANNOUNCEMENTS") or "").lower()
             in {"1", "true", "yes", "y", "on", "shutdown", "poweroff"}}
    registry_by_tmux = {
        str(row.get("tmux_name") or "").strip(): row for row in registry_rows or ()
    }
    for row in snapshot["entries"]:
        name = row.get("tmux_name")
        if row.get("phase") == "RATE" and name and name not in quiet and not name.startswith("acc-ratelimit-"):
            agent = state.get("agents", {}).get(row.get("run_token"))
            if agent:
                row["turn_started_at"] = agent.get("active_started_at") or ""
            row["rate_speech_deadline"] = rate_limit_announcement_deadline(
                row, quota, reference, capture=capture_pane or capture_pane_tail,
                model=_session_model_for_quota(
                    agent if isinstance(agent, dict) else None,
                    registry_by_tmux.get(str(name or "").strip()),
                ),
            )
    # Keep the separate rate watcher behind the combined announcement claim.
    if not announce_finished_transition(state, snapshot, base, completion_text, guard_tracker_write=guard_tracker_write):
        snapshot["completion_claim_deferred"] = True
    write_status_snapshot(snapshot, path=snapshot_path(base))
    announce_new_questions(registry_rows, previous_questions, quiet, pane_store, snapshot, base)
    publish_model_status_bar(entries, registry_rows, now=reference, state_dir=base,
                             harness_rates=harness_rates)
    if apply_outlines:
        apply_outlines_from_entries(
            entries, outline_sync=outline_sync, registry_rows=registry_rows, quota=quota,
        )
    try:
        remember_finished_cli_windows(entries, state_dir=base)
    except OSError as exc:
        logger.warning("finished CLI window record failed: %s", exc)
    print(object.__repr__(snapshot))
    return snapshot


def _refresh_harness_rates(stop: threading.Event, rate_state: dict[str, Any]) -> None:
    """Collect optional token history without holding lifecycle publication.

    Parameters: stop - monitor shutdown event; rate_state - atomic latest rate rows.
    Returns: None.
    """
    print(f"stop={stop} rate_state={rate_state}")
    from acc_model_status_bar import build_published_harness_rates

    while not stop.is_set():
        try:
            rows = build_published_harness_rates()
            rate_state["rows"] = rows
        except Exception as exc:
            print(f"harness rate collection unavailable: {exc}")
        stop.wait(5.0)
    print(None)


def _poll_live_reasoning_efforts(registry: list[dict[str, Any]], root: Path, observed_at: float) -> None:
    """Capture only the visible Codex-family panes and save changed selections.

    Parameters: registry - current rows; root - tracker state directory;
        observed_at - epoch when this round of pane capture started.
    Returns: None.
    """
    print(f"registry={object.__repr__(registry)} root={root} observed_at={observed_at}")
    rows_by_name = {
        row["tmux_name"]: row for row in registry
        if row.get("kind") in CODEX_TRANSCRIPT_KINDS and row.get("tmux_name") and row.get("id")
    }
    changes = {}
    for name in list_live_acc_tmux_names(list(rows_by_name.values())):
        row = rows_by_name[name]
        effort = codex_footer_reasoning_effort(capture_pane_tail(name, line_count=0) or "")
        if effort and effort != row.get("observed_reasoning_effort"):
            changes[(row["id"], name)] = effort
    if changes:
        save_observed_reasoning_efforts(changes, root, observed_at)
    print(None)


@contextmanager
def background_status_publisher(
    read_state: Callable[[], dict[str, Any]],
    read_registry: Callable[[], list[dict[str, Any]]],
    completion_text: Callable[[dict[str, Any]], str] | None = None,
):
    """Publish lifecycle status and sample live effort on independent workers.

    Parameters: read_state - read an atomically saved tracker snapshot without acquiring
            the scanner's long-held write lock. The worker never saves it.
        read_registry: Read the current session registry, including new panes.
        completion_text: Optional final-agent speech resolver for a missing end hook.

    Returns: Context yielding the sole status-publishing thread owned by this monitor. The caller
        must not also publish ticks while it is alive. Shutdown wakes its wait
        immediately; a blocked external probe cannot prevent process exit.
    """
    print(f"read_state={read_state} read_registry={read_registry} completion_text={completion_text}")
    stop = threading.Event()
    rate_state: dict[str, Any] = {"rows": []}

    def observe_starts() -> None:
        """Refresh workflow UI directly from native starts while slow ticks run.

        Parameters: none.
        Returns: None.
        """
        print('parameters=none')
        from agent_workflow_status import NativeWorkflowStarts
        observer = NativeWorkflowStarts(default_state_dir())
        refresh_at = 0.0
        while not stop.is_set():
            try:
                instant = time.perf_counter()
                if instant >= refresh_at:
                    observer.refresh(read_state(), read_registry())
                    refresh_at = instant + 1.0
                observer.poll()
            except (OSError, ValueError, TypeError):
                pass  # best-effort UI observation never mutates lifecycle state
            stop.wait(0.05)
        print(None)

    def observe_efforts() -> None:
        """Save Codex effort every two seconds independently of dashboard work.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        print("ACC reasoning effort polling started (2-second interval)", file=sys.stderr)
        root = default_state_dir()
        while not stop.is_set():
            started = time.monotonic()
            observed_at = time.time()
            try:
                _poll_live_reasoning_efforts(read_registry(), root, observed_at)
            except (OSError, TypeError, ValueError) as exc:
                print(f"ACC reasoning effort poll failed: {exc}", file=sys.stderr)
            stop.wait(max(0.02, 2.0 - (time.monotonic() - started)))
        print(None)

    def run() -> None:
        """Keep lifecycle polling independent of slow optional collectors.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        ledger = RuntimeLedger(default_state_dir())
        logger.info("background status publisher started interval=0.2s")
        while not stop.is_set():
            started = time.monotonic()
            try:
                reference = datetime.now(timezone.utc)
                snapshot = publish_agent_status_tick(
                    read_state(), read_registry(), now=reference,
                    harness_rates=rate_state["rows"], completion_text=completion_text,
                    persist_effort=False, guard_tracker_write=True,
                )
                active_counts: dict[str, int] = {}
                for entry in snapshot["entries"]:
                    if entry["run_active"]:
                        kind = entry["kind"]
                        active_counts[kind] = active_counts.get(kind, 0) + 1
                ledger.observe(reference.timestamp(), active_counts)
            except Exception as exc:  # best-effort display boundary
                logger.warning("background status publish failed: %s", exc)
            # Avoid busy-spinning when a tick itself takes longer than 200 ms.
            stop.wait(max(0.02, 0.2 - (time.monotonic() - started)))
        logger.info("background status publisher stopped")
        print(None)

    def calibrate() -> None:
        """Scan completed local transcripts outside the responsive status worker."""
        history = TaskTimeHistory(default_state_dir(), timeout=5.0)
        while not stop.is_set():
            try:
                imported = history.backfill(read_registry(), stop=stop.is_set)
                if imported:
                    logger.info("task time history imported samples=%d", imported)
            except Exception as exc:
                logger.warning("task time calibration unavailable: %s", exc)
            stop.wait(60.0)

    def refresh_opencode_free() -> None:
        """Republish the local OpenCode free-tier reading for the taskbar poller.

        The agentic-cli-status poller embeds ``opencode_free.json`` as
        ``clis.opencode_free``; recomputing it from the local opencode.db here
        keeps the bar current without any network use or quota consumption.
        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        while not stop.is_set():
            try:
                import opencode_free_usage
                opencode_free_usage.publish_reading(opencode_free_usage.compute_reading())
            except Exception as exc:  # best-effort display boundary
                print(f"opencode free usage publish failed: {exc}")
            stop.wait(15.0)
        print(None)

    calibration = threading.Thread(target=calibrate, name="acc-task-time-calibration", daemon=True)
    calibration.start()
    rates_worker = threading.Thread(target=_refresh_harness_rates, args=(stop, rate_state),
                                    name="acc-harness-rate-collector", daemon=True)
    rates_worker.start()
    free_worker = threading.Thread(target=refresh_opencode_free,
                                   name="acc-opencode-free-usage", daemon=True)
    free_worker.start()

    def run_opencode_free_continue() -> None:
        """Auto-continue opencode panes once the free-tier daily reset passes.

        OpenCode has no native auto-continue for the free limit (unlike
        Codex's "Resuming in …"), so this watcher dismisses the free-limit
        dialog and re-sends the session's last prompt after the reset.
        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        import opencode_free_continue
        while not stop.is_set():
            try:
                if opencode_free_continue.enabled():
                    opencode_free_continue.run_once()
            except Exception as exc:  # best-effort watcher boundary
                print(f"opencode free-continue pass failed: {exc}")
            stop.wait(5.0)
        print(None)

    continue_worker = threading.Thread(target=run_opencode_free_continue,
                                       name="acc-opencode-free-continue", daemon=True)
    continue_worker.start()
    worker = threading.Thread(target=run, name="acc-status-publisher", daemon=True)
    starts_worker = threading.Thread(target=observe_starts, name="acc-workflow-starts", daemon=True)
    starts_worker.start()
    effort_worker = threading.Thread(target=observe_efforts, name="acc-reasoning-effort", daemon=True)
    effort_worker.start()
    worker.start()
    try:
        yield worker
    finally:
        stop.set()
        worker.join(timeout=2.0)
        starts_worker.join(timeout=0.2)
        effort_worker.join(timeout=0.2)
        calibration.join(timeout=0.2)
        rates_worker.join(timeout=0.2)
        free_worker.join(timeout=0.2)
        continue_worker.join(timeout=0.2)
    print(None)
