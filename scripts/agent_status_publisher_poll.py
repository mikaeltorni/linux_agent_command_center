"""agent_status_publisher.py - one terminal's pane sample and tracked turn for a status poll."""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from agent_phase_resolve import codex_footer_elapsed_seconds, resolve_last_activity_at
from agent_work_history import WorkHistory
from antigravity_status import ACTIVE as ANTIGRAVITY_WORKING, read_launch_status
from opencode_status import native_turn
from stale_pane_monitor import capture_pane_tail, parse_iso_timestamp


@dataclass(frozen=True)
class _EntryPoll:
    """Inputs shared by every terminal in one status poll.

    ``pane_store`` and ``provider_limits`` are mutable: the first persists pane
    facts between polls and the second caches one quota answer per pool.
    """

    reference: datetime
    agents: dict[str, Any]
    by_feature: dict[str, dict[str, Any]]
    capture_pane: Callable[[str], str | None] | None
    pane_store: dict[str, dict[str, Any]]
    pulses: dict[str, datetime]
    session_starts: dict[str, datetime]
    idle_done_seconds: float
    inactive_done_seconds: float | None
    work_history: WorkHistory | None
    rate_limit_status: dict[str, Any] | None
    registered_codex: frozenset[str] | set[str]
    provider_limits: dict[tuple[str, str], bool]
    state_dir: Path | None
    captured: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class _PaneSample:
    """One captured pane beside the facts the previous poll stored for it.

    ``previous`` is the live stored row, not a copy, so facts written later in
    the same poll stay visible through it.
    """

    tmux_name: str
    kind: str
    text: str
    previous: dict[str, Any]
    footer_elapsed: int | None
    previous_footer_elapsed: int | None
    footer_advancing: bool
    footer_progress_at: datetime | None
    written_at: datetime | None


@dataclass(frozen=True)
class _TurnView:
    """The tracked agent overlaid with its provider's own turn state."""

    agent: dict[str, Any] | None
    active: bool
    native_state: str | None
    opencode_turn: tuple[datetime, datetime | None] | None
    observed_activity: datetime | None
    last_activity: datetime


def _terminal_agent(poll: _EntryPoll, reg: dict[str, Any], tmux_name: str) -> dict[str, Any] | None:
    """Find the tracker record that owns a live terminal.

    Parameters: poll - shared poll inputs; reg - terminal's registry row; tmux_name - live session.
    Returns: the agent matched by feature or tmux slug, or None.
    """
    feature_key = _feature_key_for_registry_entry(reg)
    agent = poll.by_feature.get(feature_key) if feature_key else None
    if agent is None:
        # Fall back: match agent by guessed tmux slug from token.
        for candidate in poll.agents.values():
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
    return agent


def pane_history(kind: str) -> int:
    """Choose how much scrollback the status of a terminal needs.
    Parameters: kind - agent provider.
    Returns: lines above the visible screen.
    """
    print(f"kind={kind}", file=sys.stderr)
    result = 0 if kind in {"vibe", "antigravity"} else 40
    print(result, file=sys.stderr)
    return result


def _sample_pane(poll: _EntryPoll, tmux_name: str, kind: str) -> _PaneSample:
    """Capture one pane and record its footer clock and write time.

    Parameters: poll - shared poll inputs; tmux_name - live session; kind - agent provider.
    Returns: the pane text and footer facts beside the previous poll's row.
    """
    if tmux_name in poll.captured:
        pane_sample = poll.captured[tmux_name]
    elif poll.capture_pane is None:
        pane_sample = capture_pane_tail(tmux_name, line_count=pane_history(kind))
    else:
        pane_sample = poll.capture_pane(tmux_name)
    pane_text = pane_sample or ""
    previous_pane = poll.pane_store.get(tmux_name) or {}
    previous_footer_elapsed = previous_pane.get("footer_elapsed_seconds")
    footer_elapsed = codex_footer_elapsed_seconds(pane_text)
    footer_advancing = (
        isinstance(footer_elapsed, int)
        and isinstance(previous_footer_elapsed, int)
        and footer_elapsed > previous_footer_elapsed
    )
    footer_progress_at = (
        poll.reference if footer_advancing else parse_iso_timestamp(previous_pane.get("footer_progress_at"))
    )
    pane_write_at = update_pane_activity(
        tmux_name,
        pane_text,
        now=poll.reference,
        state=poll.pane_store,
    )
    poll.pane_store.setdefault(tmux_name, {}).update({
        "footer_elapsed_seconds": footer_elapsed,
        "footer_progress_at": footer_progress_at.isoformat() if footer_progress_at else "",
    })
    return _PaneSample(
        tmux_name=tmux_name, kind=kind, text=pane_text, previous=previous_pane,
        footer_elapsed=footer_elapsed, previous_footer_elapsed=previous_footer_elapsed,
        footer_advancing=footer_advancing, footer_progress_at=footer_progress_at,
        written_at=pane_write_at,
    )


def _terminal_turn(
    poll: _EntryPoll, reg: dict[str, Any], agent: dict[str, Any] | None, pane: _PaneSample,
) -> _TurnView:
    """Overlay the provider's native turn state on the tracked agent.

    Parameters: poll - shared poll inputs; reg - registry row; agent - tracker record; pane - pane sample.
    Returns: the effective agent, active-turn flag and last observed activity.
    """
    record = agent if isinstance(agent, dict) else reg
    # Phase resolution gets the *known* instant only: an unknown one used to
    # default to now, which read as "active right now" and flashed RUNNING
    # on every terminal the first time this process saw it.
    observed_activity = resolve_last_activity_at(
        record if isinstance(record, dict) else {},
        now=poll.reference,
        tmux_last_write_at=pane.written_at,
        default_to_now=False,
    )
    last_activity = observed_activity or poll.reference
    active_turn = bool(agent.get("active_turn")) if isinstance(agent, dict) else False
    native_state = None
    opencode_turn = native_turn(reg, poll.reference) if pane.kind == "opencode" else None
    if opencode_turn:
        start, end = opencode_turn
        active_turn = end is None
        agent = {**(agent or {}), "kind": pane.kind, "active_turn": active_turn,
                 "active_started_at": start.isoformat(),
                 "active_completed_at": end.isoformat() if end else None}
    if pane.kind == "antigravity" and agent:
        sample = read_launch_status(
            poll.state_dir or default_state_dir(), str(agent.get("token") or ""), include_finish=True,
        )
        native_state = sample.get("state")
        started = parse_iso_timestamp(sample.get("started_at"))
        if started:
            agent = {**agent, "active_started_at": started.isoformat()}
        if native_state in ANTIGRAVITY_WORKING or native_state == "reviewing":
            active_turn = True
        elif native_state in {"idle", "error"}:
            active_turn = False
            completed = parse_iso_timestamp(sample.get("completed_at"))
            if completed and completed <= poll.reference:
                agent = {**agent, "active_completed_at": completed.isoformat()}
    return _TurnView(
        agent=agent, active=active_turn, native_state=native_state,
        opencode_turn=opencode_turn, observed_activity=observed_activity, last_activity=last_activity,
    )
