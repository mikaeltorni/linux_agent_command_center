"""Detect blocked agent panes, publish STOPPED run_phase, and announce via agent-tts."""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from datetime import datetime, timezone
from typing import Any, Callable

from acc_logging_utils import get_logger, log_call

logger = get_logger(__name__)

# Capacity/limit messages that mean the linked run is blocked, not merely idle.
_STOPPED_PANE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"selected model is at capacity", re.IGNORECASE),
    re.compile(r"stop and wait for limit to reset", re.IGNORECASE),
)

STOPPED_RUN_PHASE = "STOPPED"
_STOPPED_DEDUP_SECONDS = 3600.0


@log_call(logger)
def stale_pane_message(pane_text: str) -> str | None:
    """Return the first matched stale-pane snippet, or ``None`` when the pane is clear."""
    for line in (pane_text or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        for pattern in _STOPPED_PANE_PATTERNS:
            if pattern.search(stripped):
                return stripped
    for pattern in _STOPPED_PANE_PATTERNS:
        match = pattern.search(pane_text or "")
        if match:
            return match.group(0)
    return None


@log_call(logger)
def capture_pane_tail(
    tmux_name: str,
    *,
    line_count: int = 40,
) -> str | None:
    """Capture the bottom of one live tmux session pane."""
    name = (tmux_name or "").strip()
    if not name or not shutil.which("tmux"):
        return None
    try:
        result = subprocess.run(
            [
                "tmux",
                "capture-pane",
                "-p",
                "-t",
                name,
                "-S",
                f"-{max(int(line_count), 1)}",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        logger.warning("capture-pane failed tmux=%s: %s", name, exc)
        return None
    if result.returncode != 0:
        return None
    return result.stdout


@log_call(logger)
def list_live_acc_tmux_names(
    registry_rows: list[dict[str, Any]],
    *,
    tmux_has_session: Callable[[str], bool],
) -> list[str]:
    """Return sorted live ``acc-*`` tmux session names from registry rows."""
    names: set[str] = set()
    for entry in registry_rows:
        tmux_name = str(entry.get("tmux_name") or "").strip()
        if tmux_name.startswith("acc-") and tmux_has_session(tmux_name):
            names.add(tmux_name)
    return sorted(names)


def _feature_key_for_registry_entry(entry: dict[str, Any]) -> str:
    launch_env = entry.get("launch_env") or {}
    if not isinstance(launch_env, dict):
        return ""
    return str(launch_env.get("CODEX_AGENT_FEATURE_KEY") or "").strip()


def _agents_by_feature_key(agents: dict[str, Any]) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for agent in agents.values():
        if not isinstance(agent, dict):
            continue
        feature_key = str(agent.get("feature_key") or "").strip()
        if feature_key:
            indexed[feature_key] = agent
    return indexed


def _stopped_announcement_key(token: str, reason: str) -> str:
    material = f"{token}\0{reason}".encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def _parse_iso(value: object) -> datetime | None:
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


def _recently_announced_stopped(
    state: dict[str, Any],
    *,
    token: str,
    reason: str,
    now: datetime,
) -> bool:
    key = _stopped_announcement_key(token, reason)
    seen = state.setdefault("stopped_announcements", {})
    if not isinstance(seen, dict):
        seen = {}
        state["stopped_announcements"] = seen
    parsed = _parse_iso(seen.get(key))
    if parsed and (now - parsed).total_seconds() <= _STOPPED_DEDUP_SECONDS:
        return True
    seen[key] = now.isoformat()
    return False


def _clear_stopped_fields(agent: dict[str, Any]) -> None:
    agent.pop("run_phase", None)
    agent.pop("stopped_reason", None)
    agent.pop("stopped_at", None)


def _mark_agent_stopped(
    agent: dict[str, Any],
    *,
    reason: str,
    now: datetime,
) -> None:
    agent["run_phase"] = STOPPED_RUN_PHASE
    agent["stopped_reason"] = reason
    agent["stopped_at"] = now.isoformat()


@log_call(logger)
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
) -> int:
    """Observe live panes, publish STOPPED on blocked text, and announce once.

    Args:
        state: Mutable tracker ``state.json`` payload (``agents`` dict required).
        registry_rows: ACC session registry rows with ``tmux_name`` and launch env.
        now: Reference clock; defaults to UTC now.
        capture_pane: Injectable tmux capture for tests.
        tmux_has_session: Injectable tmux session probe; defaults to registry-only.
        run_agent_tts: Injectable Kokoro ``agent-tts`` delegate for tests.
        agent_tts_available: Injectable install probe for tests.
        append_log: Optional tracker log sink.

    Returns:
        Count of newly announced STOPPED events this tick.
    """
    from tracker_sessions import tmux_has_session as default_tmux_has_session

    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    has_session = tmux_has_session or default_tmux_has_session
    capture = capture_pane or capture_pane_tail
    agents = state.get("agents") or {}
    if not isinstance(agents, dict):
        return 0
    by_feature = _agents_by_feature_key(agents)
    live_names = list_live_acc_tmux_names(registry_rows, tmux_has_session=has_session)
    announced = 0
    matched_tokens: set[str] = set()

    for tmux_name in live_names:
        pane_text = capture(tmux_name)
        if pane_text is None:
            continue
        reason = stale_pane_message(pane_text)
        if not reason:
            continue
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
        matched_tokens.add(token)
        was_stopped = str(agent.get("run_phase") or "").strip().upper() == STOPPED_RUN_PHASE
        _mark_agent_stopped(agent, reason=reason, now=reference)
        if was_stopped:
            continue
        if append_log is not None:
            append_log(
                f"stopped agent token={token} tmux={tmux_name} reason={reason!r}"
            )
        if _recently_announced_stopped(
            state, token=token, reason=reason, now=reference
        ):
            continue
        voice = str(agent.get("voice") or "af_bella").strip() or "af_bella"
        codex_home = str(agent.get("codex_home") or "").strip()
        project_name = str(agent.get("project_name") or agent.get("label") or "Agent").strip()
        speech = f"{project_name} stopped. {reason}"
        if run_agent_tts is not None and (
            agent_tts_available is None or agent_tts_available()
        ):
            engine_args = [
                "voice",
                "--text",
                speech,
                "--voice",
                voice,
            ]
            if codex_home:
                engine_args.extend(["--codex-home", codex_home])
            run_agent_tts(engine_args)
            announced += 1

    for token, agent in list(agents.items()):
        if not isinstance(agent, dict):
            continue
        if token in matched_tokens:
            continue
        if str(agent.get("run_phase") or "").strip().upper() != STOPPED_RUN_PHASE:
            continue
        _clear_stopped_fields(agent)
        if append_log is not None:
            append_log(f"stopped cleared token={token}")
    return announced