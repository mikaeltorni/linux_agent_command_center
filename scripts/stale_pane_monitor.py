"""Detect blocked agent panes, publish run_phase, and announce STOPPED via agent-tts."""

from __future__ import annotations
import sys

import acc_native
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from acc_logging_utils import get_logger
from pane_text import (  # Callers import the banner checks from this module.
    codex_resume_seconds,
    interrupted_pane_message,
    pane_model_at_capacity,
    plain_text_without_suggestion,
    stale_pane_message,
)

logger = get_logger(__name__)

STOPPED_RUN_PHASE = "STOPPED"
INTERRUPTED_RUN_PHASE = "INTERRUPTED"
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def pane_run_phase(pane_text: str) -> tuple[str, str] | None:
    """Return ``(run_phase, reason)`` for INTERRUPTED/STOPPED pane UI, if any.
    Parameters: pane_text - captured terminal text.
    Returns: the phase and reason or None.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    interrupted = interrupted_pane_message(pane_text)
    if interrupted:
        result = INTERRUPTED_RUN_PHASE, interrupted
        print("result=<redacted>", file=sys.stderr)
        return result
    stopped = stale_pane_message(pane_text)
    if stopped:
        result = STOPPED_RUN_PHASE, stopped
        print("result=<redacted>", file=sys.stderr)
        return result
    result = None
    print("result=<redacted>", file=sys.stderr)
    return result


def capture_pane_tail(
    tmux_name: str,
    *,
    line_count: int = 40,
) -> str | None:
    """Capture the visible screen and requested scrollback of a live tmux pane.

    Parameters: tmux_name - tracked pane target; line_count - preceding lines,
        or zero for just the current visible screen.
    Returns: plain pane text without suggested composer text, or None when tmux
        cannot capture it.
    """
    print(f"tmux_name=<redacted> line_count={line_count}", file=sys.stderr)
    name = (tmux_name or "").strip()
    if not name or not shutil.which("tmux"):
        print(None, file=sys.stderr)
        return None
    try:
        result = subprocess.run(
            [
                "tmux",
                "capture-pane",
                "-p",
                "-e",
                "-t",
                name,
                "-S",
                str(-max(int(line_count), 0)),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        logger.warning("capture-pane failed tmux=%s: %s", name, exc)
        print(None, file=sys.stderr)
        return None
    pane = plain_text_without_suggestion(result.stdout) if result.returncode == 0 else None
    print(None if pane is None else f"<pane redacted, {len(pane)} characters>", file=sys.stderr)
    return pane


def list_acc_tmux_session_starts() -> dict[str, datetime]:
    """Return each live ``acc-*`` tmux session's creation instant.
    Parameters: none.
    Returns: live ACC names mapped to UTC creation times.
    """
    print("parameters=none", file=sys.stderr)
    if not shutil.which("tmux"):
        result = {}
        print("result=<redacted>", file=sys.stderr)
        return result
    try:
        result = subprocess.run(
            ["tmux", "list-sessions", "-F", "#{session_name}\t#{session_created}"],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        logger.warning("tmux list-sessions failed: %s", exc)
        result = {}
        print("result=<redacted>", file=sys.stderr)
        return result
    if result.returncode != 0:
        result = {}
        print("result=<redacted>", file=sys.stderr)
        return result
    result = parse_tmux_session_starts(result.stdout)
    print("result=<redacted>", file=sys.stderr)
    return result


def parse_tmux_session_starts(output: str) -> dict[str, datetime]:
    """Parse ``name<TAB>epoch`` lines into ``acc-*`` session start instants.
    Parameters: output - tab-separated tmux names and epochs.
    Returns: ACC names mapped to UTC creation times.
    """
    print("output=<redacted>", file=sys.stderr)
    rows = acc_native.call(None, "stale_pane", action="starts", output=output or "")
    result = {name: datetime.fromtimestamp(epoch, tz=timezone.utc) for name, epoch in rows}
    print("result=<redacted>", file=sys.stderr)
    return result


def list_live_acc_tmux_names(
    registry_rows: list[dict[str, Any]],
    *,
    tmux_has_session: Callable[[str], bool] | None = None,
) -> list[str]:
    """Return live registered ACC sessions using one tmux inventory per call.
    Parameters: registry_rows - session records; tmux_has_session - optional injected probe.
    Returns: sorted live ACC names.
    """
    print("registry_rows=<redacted> tmux_has_session=<redacted>", file=sys.stderr)
    names = acc_native.call(None, "stale_pane", action="names",
                            names=[str(entry.get("tmux_name") or "") for entry in registry_rows])
    result = names
    if names and tmux_has_session is None:
        result = acc_native.call(None, "stale_pane", action="names", names=names,
                                 live=list(list_acc_tmux_session_starts()))
    elif names:
        result = [name for name in names if tmux_has_session(name)]
    print(f"live_sessions={len(result)}", file=sys.stderr)
    return result


def _feature_key_for_registry_entry(entry: dict[str, Any]) -> str:
    """Return the launch-time feature key recorded for a registry entry, or ''.
    Parameters: entry - session row.
    Returns: launch feature key or empty text.
    """
    print("entry=<redacted>", file=sys.stderr)
    launch_env = entry.get("launch_env") or {}
    if not isinstance(launch_env, dict):
        result = ""
        print("result=<redacted>", file=sys.stderr)
        return result
    result = str(launch_env.get("ACC_FEATURE_KEY") or "").strip()
    print("result=<redacted>", file=sys.stderr)
    return result


def _agents_by_feature_key(agents: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Select the lifecycle owner per feature, preferring tracked hooks to scans.

    Parameters: agents - token-indexed tracked and discovered process records.
    Returns: feature keys mapped to their canonical lifecycle records.
    """
    print("agents=<redacted>", file=sys.stderr)
    rows = [agent for agent in agents.values() if isinstance(agent, dict)]
    owners = acc_native.call(None, "stale_pane", action="owners", entries=[
        (str(agent.get("feature_key") or ""), bool(agent.get("discovered"))) for agent in rows
    ])
    indexed = {key: rows[position] for key, position in owners.items()}
    print(f"features={len(indexed)}", file=sys.stderr)
    return indexed


def _stopped_announcement_key(token: str, reason: str) -> str:
    """Return a stable digest identifying one stop announcement (token + reason).
    Parameters: token - lifecycle token; reason - blocker identity.
    Returns: persistent announcement digest.
    """
    print("token=<redacted> reason=<redacted>", file=sys.stderr)
    result = acc_native.call(None, "stale_pane", action="key", token=token, reason=reason)
    print("result=<redacted>", file=sys.stderr)
    return result


def parse_iso_timestamp(value: object) -> datetime | None:
    """Parse an ISO-8601 timestamp into a UTC datetime.

    Parameters: value - timestamp text or any stored value.
    Returns: the UTC datetime, or None when unparsable.
    """
    print("value=<redacted>", file=sys.stderr)
    text = str(value or "").strip()
    if not text:
        result = None
        print(result, file=sys.stderr)
        return result
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        result = None
        print(result, file=sys.stderr)
        return result
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    result = parsed.astimezone(timezone.utc)
    print(result, file=sys.stderr)
    return result


def _stopped_announcements(state: dict[str, Any]) -> dict[str, str]:
    """Return the mutable stop-announcement map from state, repairing bad types.
    Parameters: state - mutable tracker snapshot.
    Returns: mutable announcement timestamps.
    """
    print("state=<redacted>", file=sys.stderr)
    seen = state.setdefault("stopped_announcements", {})
    if not isinstance(seen, dict):
        seen = {}
        state["stopped_announcements"] = seen
    result = seen
    print("result=<redacted>", file=sys.stderr)
    return result


def _stopped_already_announced(
    state: dict[str, Any],
    *,
    token: str,
    reason: str,
) -> bool:
    """Return whether this unchanged STOPPED condition was already announced.
    Parameters: state - tracker snapshot; token - lifecycle token; reason - blocker identity.
    Returns: whether delivery was recorded.
    """
    print("state=<redacted> token=<redacted> reason=<redacted>", file=sys.stderr)
    key = _stopped_announcement_key(token, reason)
    parsed = parse_iso_timestamp(_stopped_announcements(state).get(key))
    result = parsed is not None
    print(result, file=sys.stderr)
    return result


def _clear_stopped_announcement(
    state: dict[str, Any],
    *,
    token: str,
    reason: str,
) -> None:
    """Rearm STOPPED TTS after one agent's blocked condition has ended.
    Parameters: state - tracker snapshot; token - lifecycle token; reason - blocker identity.
    Returns: None.
    """
    print("state=<redacted> token=<redacted> reason=<redacted>", file=sys.stderr)
    if not token or not reason:
        print(None, file=sys.stderr)
        return
    key = _stopped_announcement_key(token, reason)
    _stopped_announcements(state).pop(key, None)
    print(None, file=sys.stderr)


def _record_stopped_announcement(
    state: dict[str, Any],
    *,
    token: str,
    reason: str,
    now: datetime,
) -> None:
    """Persist a successful STOPPED announcement for dedupe.
    Parameters: state - tracker snapshot; token - lifecycle token; reason - blocker identity; now - delivery time.
    Returns: None.
    """
    print(f"state=<redacted> token=<redacted> reason=<redacted> now={now}", file=sys.stderr)
    key = _stopped_announcement_key(token, reason)
    _stopped_announcements(state)[key] = now.isoformat()
    print(None, file=sys.stderr)


def resolve_agent_workspace_number(
    agent: dict[str, Any],
    registry_rows: list[dict[str, Any]],
) -> str:
    """Resolve the workspace hosting an agent, without touching the desktop.
    Parameters: agent - tracker record; registry_rows - session catalog.
    Returns: workspace number or empty text.
    """
    print("agent=<redacted> registry_rows=<redacted>", file=sys.stderr)
    project_path = str(agent.get("project_path") or agent.get("cwd") or "").strip()
    if not project_path:
        result = ""
        print("result=<redacted>", file=sys.stderr)
        return result
    try:
        from acc_model_status_bar import resolve_workspace, workspace_map_for_registry
    except ImportError as exc:  # pragma: no cover - depends on install layout
        logger.info(f"workspace catalog unavailable: {exc}")
        result = ""
        print("result=<redacted>", file=sys.stderr)
        return result
    try:
        mapping = workspace_map_for_registry(registry_rows)
        workspace = resolve_workspace(project_path, mapping)
    except (OSError, ValueError, TypeError) as exc:
        logger.warning(f"workspace resolution failed path={project_path}: {exc}")
        result = ""
        print("result=<redacted>", file=sys.stderr)
        return result
    result = "" if workspace is None else str(workspace)
    print("result=<redacted>", file=sys.stderr)
    return result


def stopped_announcement_text(agent: dict[str, Any], reason: str) -> str:
    """Build the spoken STOPPED message in the canonical announcement shape.
    Parameters: agent - tracker record; reason - blocked banner.
    Returns: spoken stop message.
    """
    print("agent=<redacted> reason=<redacted>", file=sys.stderr)
    result = _speech(agent, STOPPED_RUN_PHASE, reason)
    print("result=<redacted>", file=sys.stderr)
    return result


def interrupted_announcement_text(agent: dict[str, Any]) -> str:
    """Identify the interrupted agent and clearly state that its work stopped.

    Parameters: agent - tracked model, project and fallback launcher label.
    Returns: interruption speech without terminal help or quota notices.
    """
    print("agent=<redacted>", file=sys.stderr)
    result = _speech(agent, INTERRUPTED_RUN_PHASE, "")
    print("result=<redacted>", file=sys.stderr)
    return result


def blocked_announcement_reason(agent: dict[str, Any], phase: str, reason: str) -> str:
    """Give an interruption a stable per-turn identity for persistent speech dedupe.

    Parameters: agent - tracked start and interruption times; phase - stopped category;
        reason - captured stop reason for ordinary capacity blocks.
    Returns: the ordinary reason or a stable interrupted-turn identity.
    """
    print(f"agent=<redacted> phase={phase} reason=<redacted>", file=sys.stderr)
    times = (parse_iso_timestamp(agent.get(key))
             for key in ("active_started_at", "interrupted_at", "stopped_at"))
    result = acc_native.call(None, "stale_pane", action="reason", phase=phase, reason=reason,
                             times=[value.isoformat() if value else None for value in times])
    print("result=<redacted>", file=sys.stderr)
    return result


def _clear_blocked_fields(agent: dict[str, Any]) -> None:
    """Drop the stop/run-phase bookkeeping fields from a tracker agent record.
    Parameters: agent - mutable tracker record.
    Returns: None.
    """
    print("agent=<redacted>", file=sys.stderr)
    agent.pop("run_phase", None)
    agent.pop("stopped_reason", None)
    agent.pop("stopped_at", None)
    agent.pop("stopped_tts_at", None)
    print(None, file=sys.stderr)


def interruption_has_resumed(agent: dict[str, Any]) -> bool:
    """Compare the native start hook against the detected interruption.

    Parameters: agent - tracker record with interruption and native start times.
    Returns: True only when an accepted start is newer than the interruption.
    """
    print("agent=<redacted>", file=sys.stderr)
    result = acc_native.call(None, "stale_pane", action="resumed",
                             start=_instant(agent.get("active_started_at")),
                             end=_instant(agent.get("interrupted_at") or agent.get("stopped_at")))
    print(result, file=sys.stderr)
    return result


def native_interruption_times(state: dict[str, Any]) -> dict[str, datetime]:
    """Index validated interrupted ends of each session's current native turn.

    Parameters: state - tracker snapshot with exact lifecycle contexts.
    Returns: launcher tokens mapped to their latest matched native abort instant.
    """
    print(f"state={object.__repr__(state)}", file=sys.stderr)
    contexts = (state.get("session_context") or {}).values()
    ends = acc_native.call(None, "stale_pane", action="ends", contexts=[
        (str(row.get("workflow_outcome") or ""), str(row.get("lifecycle_agent_token") or ""),
         str(row.get("turn_id") or ""), str(row.get("last_completed_turn_id") or ""),
         _instant(row.get("task_completed_at"))) for row in contexts if isinstance(row, dict)
    ])
    result = {token: _EPOCH + timedelta(microseconds=value) for token, value in ends.items()}
    print("result=<redacted>", file=sys.stderr)
    return result


def _instant(value: object) -> int | None:
    """Convert tracker times to exact UTC microseconds for native comparison.
    Parameters: value - stored timestamp or datetime.
    Returns: microseconds since the epoch or None for unknown times.
    """
    print("value=<redacted>", file=sys.stderr)
    stamp = parse_iso_timestamp(value)
    result = (stamp - _EPOCH) // timedelta(microseconds=1) if stamp else None
    print(result, file=sys.stderr)
    return result


def _speech(agent: dict[str, Any], phase: str, reason: str) -> str:
    """Project only spoken labels for the native announcement formatter.
    Parameters: agent - tracker record; phase - blocker kind; reason - captured stop reason.
    Returns: spoken announcement.
    """
    print(f"agent=<redacted> phase={phase} reason=<redacted>", file=sys.stderr)
    result = acc_native.call(
        None, "stale_pane", action="speech", phase=phase, reason=reason or "",
        model=str(agent.get("model_name") or ""),
        project=str(agent.get("project_name") or agent.get("label") or "Agent"),
    )
    print("result=<redacted>", file=sys.stderr)
    return result


def _observe(agent: dict[str, Any], native_end: datetime | None,
             pane: str | None, reference: datetime) -> dict[str, Any]:
    """Apply the lifecycle changes selected for this observation.
    Parameters: agent - mutable tracker record; native_end - matched abort; pane - capture or None;
        reference - detection clock.
    Returns: native speech and recovery decisions.
    """
    print(f"agent=<redacted> native_end={native_end} pane=<redacted> reference={reference}", file=sys.stderr)
    decision = acc_native.call(
        None, "stale_pane", action="observe", start=_instant(agent.get("active_started_at")),
        native=_instant(native_end), anchor=_instant(agent.get("interrupted_at") or agent.get("stopped_at")),
        captured=pane is not None, banner=pane_run_phase(pane) if pane is not None else None,
        previous_phase=str(agent.get("run_phase") or ""), previous_reason=str(agent.get("stopped_reason") or ""),
    )
    if decision["native"]:
        agent["native_interrupted_at"] = agent["interrupted_at"] = native_end.isoformat()
    else:
        agent.pop("native_interrupted_at", None)
    if decision["clear_anchor"]:
        agent.pop("interrupted_at", None)
    if decision["active"]:
        phase, reason = decision["active"]
        if decision["changed"]:
            agent["stopped_at"] = (native_end if decision["native"] else reference).isoformat()
        if phase == INTERRUPTED_RUN_PHASE:
            agent.setdefault("interrupted_at", agent.get("stopped_at") or reference.isoformat())
        agent["run_phase"] = phase
        agent["stopped_reason"] = reason
    print("decision=<redacted>", file=sys.stderr)
    return decision


def update_stopped_agents_from_panes(
    state: dict[str, Any],
    registry_rows: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    capture_pane: Callable[[str], str | None] | None = None,
    tmux_has_session: Callable[[str], bool] | None = None,
    run_agent_tts: Callable[[list[str]], int] | None = None,
    agent_tts_available: Callable[[], bool] | None = None,
    append_log: Callable[[str], None] | None = None,
    resolve_agent_workspace: Callable[
        [dict[str, Any], list[dict[str, Any]]], str
    ] | None = None,
) -> int:
    """Combine matched native aborts and live panes into stopped run phases.

    Parameters: state - mutable tracker snapshot; registry_rows - registered sessions;
        now - reference clock; capture_pane - pane capture; tmux_has_session - live probe;
        run_agent_tts - speech delegate; agent_tts_available - speech probe;
        append_log - existing tracker event sink; resolve_agent_workspace - workspace resolver.
    Returns: count of successfully announced stopped or interrupted events.
    """
    print(
        f"state={object.__repr__(state)} registry_rows={object.__repr__(registry_rows)} now={now} "
        f"capture_pane={capture_pane} tmux_has_session={tmux_has_session} "
        f"run_agent_tts={run_agent_tts} agent_tts_available={agent_tts_available} "
        f"append_log={append_log} resolve_agent_workspace={resolve_agent_workspace}",
        file=sys.stderr,
    )
    _result = _update_stopped_agents_from_panes_impl(state, registry_rows, now=now, capture_pane=capture_pane, tmux_has_session=tmux_has_session, run_agent_tts=run_agent_tts, agent_tts_available=agent_tts_available, append_log=append_log, resolve_agent_workspace=resolve_agent_workspace)
    print(_result, file=sys.stderr)
    return _result

def _update_stopped_agents_from_panes_impl(
    state: dict[str, Any],
    registry_rows: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    capture_pane: Callable[[str], str | None] | None = None,
    tmux_has_session: Callable[[str], bool] | None = None,
    run_agent_tts: Callable[[list[str]], int] | None = None,
    agent_tts_available: Callable[[], bool] | None = None,
    append_log: Callable[[str], None] | None = None,
    resolve_agent_workspace: Callable[
        [dict[str, Any], list[dict[str, Any]]], str
    ] | None = None,
) -> int:
    """Combine matched native aborts and live panes into stopped run phases.

    Native abort evidence persists across hidden banners and transient capture
    failures until this exact launcher accepts a newer native start. Both
    capacity stops and interrupted turns announce once after successful TTS.

    Parameters: state - mutable tracker snapshot; registry_rows - registered sessions;
        now - reference clock; capture_pane - pane capture; tmux_has_session - live probe;
        run_agent_tts - speech delegate; agent_tts_available - speech probe;
        append_log - existing tracker event sink; resolve_agent_workspace - workspace resolver.
    Returns: count of successfully announced stopped or interrupted events.
    """
    print(
        f"state={object.__repr__(state)} registry_rows={object.__repr__(registry_rows)} now={now} "
        f"capture_pane={capture_pane} tmux_has_session={tmux_has_session} "
        f"run_agent_tts={run_agent_tts} agent_tts_available={agent_tts_available} "
        f"append_log={append_log} resolve_agent_workspace={resolve_agent_workspace}",
        file=sys.stderr,
    )
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    capture = capture_pane or capture_pane_tail
    agents = state.get("agents") or {}
    if not isinstance(agents, dict):
        print(0, file=sys.stderr)
        return 0
    by_feature = _agents_by_feature_key(agents)
    live_names = list_live_acc_tmux_names(registry_rows, tmux_has_session=tmux_has_session)
    announced = 0
    blocked_or_unobserved_tokens: set[str] = set()
    native_ends = native_interruption_times(state)

    for tmux_name in live_names:
        agent: dict[str, Any] | None = None
        for entry in registry_rows:
            if str(entry.get("tmux_name") or "").strip() != tmux_name:
                continue
            feature_key = _feature_key_for_registry_entry(entry)
            if feature_key:
                agent = by_feature.get(feature_key)
            break
        if agent is None:
            continue
        token = str(agent.get("token") or "").strip()
        if not token:
            continue
        previous_reason = str(agent.get("stopped_reason") or "").strip()
        decision = _observe(agent, native_ends.get(token), capture(tmux_name), reference)
        if decision["protected"]:
            blocked_or_unobserved_tokens.add(token)
        if not decision["active"]:
            continue
        phase, reason = decision["active"]
        if decision["rearm"]:
            _clear_stopped_announcement(
                state, token=token, reason=previous_reason
            )
            if append_log is not None:
                append_log(
                    f"stopped tts rearmed token={token} reason={previous_reason!r}"
                )
        if decision["log_phase"] and append_log is not None:
            append_log(
                f"{phase.lower()} agent token={token} tmux={tmux_name} reason={reason!r}"
            )
        announcement_reason = blocked_announcement_reason(agent, phase, reason)
        if _stopped_already_announced(state, token=token, reason=announcement_reason):
            continue
        voice = str(agent.get("voice") or "af_aoede").strip() or "af_aoede"
        codex_home = str(agent.get("codex_home") or "").strip()
        speech = (interrupted_announcement_text(agent) if phase == INTERRUPTED_RUN_PHASE
                  else stopped_announcement_text(agent, reason))
        if run_agent_tts is None:
            continue
        if agent_tts_available is not None and not agent_tts_available():
            if append_log is not None:
                append_log(
                    f"stopped tts skipped token={token} reason=agent-tts unavailable"
                )
            continue
        resolver = resolve_agent_workspace or resolve_agent_workspace_number
        workspace = resolver(agent, registry_rows)
        # Always pass the flag, even when empty: an omitted --workspace makes
        # agent-tts probe the focused desktop, naming where the human is rather
        # than where the agent is. An explicit "" speaks "unknown workspace".
        engine_args = [
            "voice",
            "--text",
            speech,
            "--voice",
            voice,
            "--workspace",
            workspace,
        ]
        if codex_home:
            engine_args.extend(["--codex-home", codex_home])
        result = run_agent_tts(engine_args)
        if result != 0:
            if append_log is not None:
                append_log(
                    f"stopped tts failed token={token} exit={result} reason={reason!r}"
                )
            continue
        _record_stopped_announcement(
            state, token=token, reason=announcement_reason, now=reference
        )
        agent["stopped_tts_at"] = reference.isoformat()
        if append_log is not None:
            append_log(f"{phase.lower()} tts delivered token={token} text={speech!r}")
        announced += 1

    for token, agent in list(agents.items()):
        if not isinstance(agent, dict):
            continue
        previous_phase = str(agent.get("run_phase") or "").strip().upper()
        if not acc_native.call(None, "stale_pane", action="recover", phase=previous_phase,
                               protected=token in blocked_or_unobserved_tokens):
            continue
        _clear_stopped_announcement(
            state, token=token, reason=blocked_announcement_reason(
                agent, previous_phase, str(agent.get("stopped_reason") or "").strip()),
        )
        if append_log is not None:
            append_log(f"stopped tts rearmed token={token} reason=pane recovered")
        _clear_blocked_fields(agent)
        if append_log is not None:
            append_log(f"blocked phase cleared token={token}")
    print(announced, file=sys.stderr)
    return announced
