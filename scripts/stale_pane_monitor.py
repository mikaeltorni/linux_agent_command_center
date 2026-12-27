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
    result = acc_native.call(None, "stale_pane", action="reason", phase=phase, reason=reason,
                             times=_block_times(agent))
    print("result=<redacted>", file=sys.stderr)
    return result


def _block_times(agent: dict[str, Any]) -> list[str | None]:
    """Normalize stored timestamps for the native per-turn identity.
    Parameters: agent - tracker record.
    Returns: UTC start, interruption and stop times or missing markers.
    """
    print("agent=<private>", file=sys.stderr)
    times = (parse_iso_timestamp(agent.get(key))
             for key in ("active_started_at", "interrupted_at", "stopped_at"))
    result = [value.isoformat() if value else None for value in times]
    print("result=<private times>", file=sys.stderr)
    return result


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
        None, "stale_pane", action="tick", token=str(agent["token"]).strip(),
        now=reference.isoformat(), times=_block_times(agent), has_anchor="interrupted_at" in agent,
        stopped=str(agent.get("stopped_at") or ""), voice=str(agent.get("voice") or ""),
        home=str(agent.get("codex_home") or ""), model=str(agent.get("model_name") or ""),
        project=str(agent.get("project_name") or agent.get("label") or "Agent"),
        observation=dict(
            start=_instant(agent.get("active_started_at")), native=_instant(native_end),
            anchor=_instant(agent.get("interrupted_at") or agent.get("stopped_at")),
            captured=pane is not None, banner=pane_run_phase(pane) if pane is not None else None,
            previous_phase=str(agent.get("run_phase") or ""),
            previous_reason=str(agent.get("stopped_reason") or ""),
        ),
    )
    for field in decision["remove"]:
        agent.pop(field, None)
    agent.update(decision["set"])
    print("decision=<redacted>", file=sys.stderr)
    return decision


def _recover_blocks(state, agents, protected, append_log):
    """Apply the native recovery batch to the original mutable records.
    Parameters: state - tracker snapshot; agents - tracker records; protected - active or unknown tokens;
        append_log - optional existing event sink.
    Returns: None
    """
    print("state=<private> agents=<private> protected=<private> append_log=<callback>", file=sys.stderr)
    records = [(token, agent) for token, agent in agents.items() if isinstance(agent, dict)]
    patch = acc_native.call(None, "stale_pane", action="recovery", protected=list(protected),
        records=[(str(token), str(agent.get("run_phase") or ""), str(agent.get("stopped_reason") or ""),
                  _block_times(agent)) for token, agent in records])
    for index, key in patch["rows"]:
        token, agent = records[index]
        if key:
            _stopped_announcements(state).pop(key, None)
        if append_log is not None:
            append_log(f"stopped tts rearmed token={token} reason=pane recovered")
        for field in patch["remove"]:
            agent.pop(field, None)
        if append_log is not None:
            append_log(f"blocked phase cleared token={token}")
    print(None, file=sys.stderr)


def _deliver_stop(state, agent, token, decision, reference, registry_rows, run_agent_tts,
                  agent_tts_available, resolve_agent_workspace, append_log):
    """Run speech only once per announcement and record successful delivery.
    Parameters: state - tracker snapshot; agent - owner; token - launcher; decision - native request;
        reference - poll time; registry_rows - session records; run_agent_tts - speech callback;
        agent_tts_available - availability probe; resolve_agent_workspace - workspace lookup;
        append_log - optional tracker event sink.
    Returns: one on successful delivery, zero when skipped or failed.
    """
    print(f"state=<private> agent=<private> token=<private> decision=<private> reference={reference} "
          "registry_rows=<private> run_agent_tts=<callback> agent_tts_available=<callback> "
          "resolve_agent_workspace=<callback> append_log=<callback>", file=sys.stderr)
    phase, reason = decision["active"]
    ledger = _stopped_announcements(state)
    if parse_iso_timestamp(ledger.get(decision["key"])) is not None:
        print(0, file=sys.stderr)
        return 0
    if run_agent_tts is None:
        print(0, file=sys.stderr)
        return 0
    if agent_tts_available is not None and not agent_tts_available():
        if append_log is not None:
            append_log(
                f"stopped tts skipped token={token} reason=agent-tts unavailable"
            )
        print(0, file=sys.stderr)
        return 0
    resolver = resolve_agent_workspace or resolve_agent_workspace_number
    workspace = resolver(agent, registry_rows)
    result = run_agent_tts([*decision["args"], workspace, *decision["extra"]])
    if result != 0:
        if append_log is not None:
            append_log(
                f"stopped tts failed token={token} exit={result} reason={reason!r}"
            )
        print(0, file=sys.stderr)
        return 0
    ledger[decision["key"]] = agent["stopped_tts_at"] = reference.isoformat()
    if append_log is not None:
        append_log(f"{phase.lower()} tts delivered token={token} text={decision['text']!r}")
    delivered = 1
    print(delivered, file=sys.stderr)
    return delivered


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

    targets = acc_native.call(
        None, "stale_pane", action="targets", live=live_names,
        registry=[(str(row.get("tmux_name") or "").strip(), _feature_key_for_registry_entry(row))
                  for row in registry_rows],
        tokens={key: str(agent.get("token") or "").strip() for key, agent in by_feature.items()},
    )
    for tmux_name, feature, token in targets:
        agent = by_feature[feature]
        previous_reason = str(agent.get("stopped_reason") or "").strip()
        decision = _observe(agent, native_ends.get(token), capture(tmux_name), reference)
        if decision["protected"]:
            blocked_or_unobserved_tokens.add(token)
        if not decision["active"]:
            continue
        phase, reason = decision["active"]
        if decision["rearm"]:
            if decision.get("forget"):
                _stopped_announcements(state).pop(decision["forget"], None)
            if append_log is not None:
                append_log(
                    f"stopped tts rearmed token={token} reason={previous_reason!r}"
                )
        if decision["log_phase"] and append_log is not None:
            append_log(
                f"{phase.lower()} agent token={token} tmux={tmux_name} reason={reason!r}"
            )
        announced += _deliver_stop(state, agent, token, decision, reference, registry_rows,
                                   run_agent_tts, agent_tts_available, resolve_agent_workspace, append_log)

    _recover_blocks(state, agents, blocked_or_unobserved_tokens, append_log)
    print(announced, file=sys.stderr)
    return announced
