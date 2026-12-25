"""Detect blocked agent panes, publish run_phase, and announce STOPPED via agent-tts."""

from __future__ import annotations
import sys

import hashlib
import re
import shutil
import subprocess
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Callable

from acc_logging_utils import get_logger, log_call
from pane_ghost_text import plain_text_without_suggestion

logger = get_logger(__name__)

# Capacity/limit messages that mean the linked run is blocked, not merely idle.
_MODEL_CAPACITY_PATTERN = re.compile(r"(?:the )?selected model is at capacity\b", re.IGNORECASE)
_STOPPED_PANE_PATTERNS: tuple[re.Pattern[str], ...] = (
    _MODEL_CAPACITY_PATTERN,
    re.compile(r"stop and wait for limit to reset", re.IGNORECASE),
)
_INTERRUPTED_PANE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"conversation interrupted", re.IGNORECASE),
)
# Agent input prompt / text-box markers (Grok Build, Codex, Claude TUIs).
_TEXT_BOX_LINE_RE = re.compile(r"^[›❯>]\s*")
# Footer / chrome lines that may sit below (or just above) the text box.
_TRAILING_STATUS_CHROME_RE = re.compile(
    r"(?:"
    r"Context\s+\d+%\s+left|"
    r"^\s*(?:⚠\s*)?(?:Weekly|5h) limit(?: left)?:|"
    r"^\s*\? for shortcuts(?:\s+⚠\s*\d+ warnings? · f2 to view)?\s*$|"
    r"^\s*⚠\s+Usage limit reached\b|"
    r"^\s*Continuing automatically\b.*·\s*esc to cancel\b|"
    r"^\s*⚠\s*\d+ warnings? · f2 to view\s*$|"
    r"^\s*gpt-[\w.-]+\s+(?:low|medium|high|xhigh|max|ultra)\b.*$|"
    r"Goal achieved\s*\(|"
    r"bypass permissions|"
    r"Shift\+Tab:mode|"
    r"Ctrl\+x:shortcuts|"
    r"for agents|"
    r"^\s*─{8,}\s*$|"
    r"^\s*━{8,}\s*$"
    r")",
    re.IGNORECASE,
)
# Non-content notices that can sit between the interrupt banner and the prompt.
_PRE_PROMPT_STATUS_RE = re.compile(
    r"^\s*(?:•\s+You have \d+ usage limit resets? available\.|"
    r"(?:⚠\s*)?Heads up, you have less than \d+% of your (?:weekly|5h) limit left\.)",
    re.IGNORECASE,
)

STOPPED_RUN_PHASE = "STOPPED"
INTERRUPTED_RUN_PHASE = "INTERRUPTED"
_BLOCKED_RUN_PHASES = frozenset({STOPPED_RUN_PHASE, INTERRUPTED_RUN_PHASE})
# Ignore long scrollback/prompt lines that merely quote these phrases in a task.
_STOPPED_PANE_MAX_LINE_CHARS = 160
_CHAT_BULLET_PREFIX_RE = re.compile(r"^[•◆◇◈▪\-\*]\s")
_META_NARRATION_RE = re.compile(
    r"(?:Reason:|Evidence:|verifier|false positive|should have heard|"
    r"Re-ran|Fixed the|Audible verification)",
    re.IGNORECASE,
)


def _line_looks_like_status_ui(line: str) -> bool:
    """Return whether one pane line can be a real blocked-state UI message."""
    stripped = line.strip()
    if not stripped or len(stripped) > _STOPPED_PANE_MAX_LINE_CHARS:
        return False
    # Ignore pytest/log/source excerpts (numbered lines quoting the phrase).
    if re.match(r"^\d+\s+\S", stripped):
        return False
    # Ignore assistant/chat scrollback bullets and verifier narrative lines.
    if _CHAT_BULLET_PREFIX_RE.match(stripped):
        return False
    if _META_NARRATION_RE.search(stripped):
        return False
    if "we should make it STOPPED" in stripped:
        return False
    if re.search(r'stale like ["\']', stripped, re.IGNORECASE):
        return False
    if stripped.count('"') >= 2:
        return False
    return True


def _first_matching_line(
    pane_text: str,
    patterns: tuple[re.Pattern[str], ...],
) -> str | None:
    """Return the first status-UI pane line matching any pattern, else None."""
    for line in (pane_text or "").splitlines():
        stripped = line.strip()
        if not _line_looks_like_status_ui(stripped):
            continue
        for pattern in patterns:
            if pattern.search(stripped):
                return stripped
    return None


def _is_trailing_status_chrome(line: str) -> bool:
    """Return whether *line* is footer chrome that can sit under the text box."""
    stripped = line.strip()
    if not stripped:
        return True
    if _TRAILING_STATUS_CHROME_RE.search(stripped):
        return True
    # Model/stats footers: "gpt-… · Context … · … used"
    if stripped.count("·") >= 2 and re.search(
        r"(?:Context|tokens|used|always-approve|\bhigh\b|\bmedium\b|\blow\b)",
        stripped,
        re.IGNORECASE,
    ):
        return True
    return False


def _last_line_before_text_box(pane_text: str) -> str | None:
    """Return the last non-empty content line above the agent input text box.

    Walks upward from the pane bottom, skipping footer chrome, the newest text
    box prompt (``›`` / ``❯`` / ``>``), and pre-prompt status notices. The first
    remaining content line is the only candidate for a live interrupt banner —
    historical banners buried under newer assistant output are ignored.

    Args:
        pane_text: Raw tmux pane capture, typically including the bottom prompt.

    Returns:
        The stripped pre-prompt content line, or ``None`` when the pane has no
        usable content above the text box.
    """
    lines = [ln.rstrip() for ln in (pane_text or "").splitlines()]
    skipped_text_box = False
    for index in range(len(lines) - 1, -1, -1):
        stripped = lines[index].strip()
        if not stripped:
            continue
        if _is_trailing_status_chrome(stripped):
            continue
        if _TEXT_BOX_LINE_RE.match(stripped):
            if skipped_text_box:
                # Older user prompts are content history, not the live text box.
                return stripped
            skipped_text_box = True
            continue
        if _PRE_PROMPT_STATUS_RE.match(stripped):
            continue
        return stripped
    return None


@log_call(logger)
def interrupted_pane_message(pane_text: str) -> str | None:
    """Return the conversation-interrupted banner only when it is pre-prompt.

    Historical interrupt banners remain in scrollback after the user continues.
    Only the last non-empty line before the text box may mark INTERRUPTED.

    Args:
        pane_text: Raw tmux pane capture used for blocked-phase detection.

    Returns:
        The matched interrupt line, or ``None`` when the banner is absent or
        buried above newer content.
    """
    candidate = _last_line_before_text_box(pane_text)
    if candidate is None or not _line_looks_like_status_ui(candidate):
        return None
    for pattern in _INTERRUPTED_PANE_PATTERNS:
        if pattern.search(candidate):
            return candidate
    return None


@lru_cache(maxsize=256)
@log_call(logger)
def stale_pane_message(pane_text: str) -> str | None:
    """Return the first matched stale-pane snippet, or ``None`` when the pane is clear."""
    return _first_matching_line(pane_text, _STOPPED_PANE_PATTERNS)


_RESUME_COUNTDOWN = re.compile(
    r"(?P<spinner>[◦•]\s+)?Resuming in\s+(?P<duration>(?:\d+\s*[dhms]\s*)+)"
    r"(?P<hint>[•·]\s*esc to interrupt)?"
)


# Codex draws these panels between its live status line and the composer.
# A terminal broadcast scrolls the screen unseen by Codex, which then paints its
# spinner (column 0) and timer (column 14 on) over a lower row. Match only the
# header and composer text between those columns.
_CODEX_INPUT_PANEL_HEADER = re.compile(
    r"^(?:[\u2022\u25e6] (?:Queued follo|Messages to )|  ! Approval needed in )"
)
_CODEX_COMPOSER_RE = re.compile(r"^(?:\u203a|[\u2022\u25e6] Ask Codex to)")
_CODEX_TRANSCRIPT_RE = re.compile(r"^[\u2022\u25e6\u2500]")


def _with_bare_codex_composer(pane_text: str) -> str:
    """Reduce the composer and any footer or broadcast text below it to a bare prompt.

    Parameters: pane_text - terminal capture including the composer.
    Returns: the rows above the composer plus one empty prompt row, or the full capture
        when new output follows the composer.
    """
    print("pane_text=<redacted>")
    lines = pane_text.splitlines()
    result = pane_text
    for index in range(len(lines) - 1, -1, -1):
        if _CODEX_COMPOSER_RE.match(lines[index]):
            result = "\n".join([*lines[:index], "›"])
            break
        if _CODEX_TRANSCRIPT_RE.match(lines[index]):
            break
    print("<redacted>")
    return result


def _without_codex_input_panels(pane_text: str) -> str:
    """Drop Codex's pending-input and approval panels from a capture.

    Parameters: pane_text - terminal capture including the composer.
    Returns: the capture without panel headers and their indented rows.
    """
    print("pane_text=<redacted>")
    kept = []
    in_panel = False
    for line in pane_text.splitlines():
        if _CODEX_INPUT_PANEL_HEADER.match(line):
            in_panel = True
        elif line.strip() and not line.startswith("  "):
            # The composer and transcript start at the left edge and end a panel.
            in_panel = False
        if not in_panel:
            kept.append(line)
    result = "\n".join(kept)
    print("<redacted>")
    return result


def codex_resume_seconds(pane_text: str) -> int | None:
    """Parse the current Codex retry footer, including older banner-backed waits.

    Parameters: pane_text - terminal capture including the composer and status lines.
    Returns: remaining seconds, or None without a confirmed live countdown.
    """
    print("pane_text=<redacted>")
    if "Resuming in" not in (pane_text or ""):
        print(None)
        return None
    # Queued input can be taller than the tail, so drop its panels first.
    tail = _without_codex_input_panels(_with_bare_codex_composer(pane_text)).rstrip().splitlines()[-32:]
    # Codex can replace the quota banner with a tip below the live spinner.
    body = "\n".join(line for line in tail if not line.lstrip().startswith("└ Tip:"))
    candidate = _last_line_before_text_box(body) or ""
    match = _RESUME_COUNTDOWN.fullmatch(candidate)
    if not match or not (
        (match["spinner"] and match["hint"]) or "Auto-continue is enabled" in body
    ):
        print(None)
        return None
    units = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    parts = re.findall(r"(\d+)\s*([dhms])", match["duration"])
    try:
        result = sum(int(value) * units[unit] for value, unit in parts)
    except ValueError:
        result = None
    print(result)
    return result


def pane_model_at_capacity(pane_text: str) -> bool:
    """Recognize the current model capacity banner above the composer.

    Parameters: pane_text - captured terminal output.
    Returns: whether the pane currently displays a model capacity banner.
    """
    print("pane_text=<redacted>")
    candidate = _last_line_before_text_box(pane_text)
    result = bool(
        candidate
        and _line_looks_like_status_ui(candidate)
        and _MODEL_CAPACITY_PATTERN.match(candidate.lstrip("└■ "))
    )
    print(result)
    return result


def pane_run_phase(pane_text: str) -> tuple[str, str] | None:
    """Return ``(run_phase, reason)`` for INTERRUPTED/STOPPED pane UI, if any."""
    interrupted = interrupted_pane_message(pane_text)
    if interrupted:
        return INTERRUPTED_RUN_PHASE, interrupted
    stopped = stale_pane_message(pane_text)
    if stopped:
        return STOPPED_RUN_PHASE, stopped
    return None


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
    print(f"tmux_name={tmux_name} line_count={line_count}")
    name = (tmux_name or "").strip()
    if not name or not shutil.which("tmux"):
        print(None)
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
        print(None)
        return None
    pane = plain_text_without_suggestion(result.stdout) if result.returncode == 0 else None
    print(None if pane is None else f"<pane redacted, {len(pane)} characters>")
    return pane


@log_call(logger)
def list_acc_tmux_session_starts() -> dict[str, datetime]:
    """Return each live ``acc-*`` tmux session's creation instant.

    One ``list-sessions`` call answers for every terminal at once, so a tick
    that already captures each pane does not add a probe per session.

    Returns:
        Mapping of tmux session name to its UTC creation datetime. Empty when
        tmux is unavailable or the probe fails; callers treat a missing name as
        "start unknown" rather than as a fresh session.
    """
    if not shutil.which("tmux"):
        return {}
    try:
        result = subprocess.run(
            ["tmux", "list-sessions", "-F", "#{session_name}\t#{session_created}"],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        logger.warning("tmux list-sessions failed: %s", exc)
        return {}
    if result.returncode != 0:
        return {}
    return parse_tmux_session_starts(result.stdout)


def parse_tmux_session_starts(output: str) -> dict[str, datetime]:
    """Parse ``name<TAB>epoch`` lines into ``acc-*`` session start instants.

    Args:
        output: Raw ``tmux list-sessions`` output in the tab-separated format
            requested by :func:`list_acc_tmux_session_starts`.

    Returns:
        Mapping of tmux session name to its UTC creation datetime. Rows whose
        epoch is missing or unparsable are skipped.
    """
    starts: dict[str, datetime] = {}
    for line in (output or "").splitlines():
        name, separator, raw_epoch = line.partition("\t")
        name = name.strip()
        if not separator or not name.startswith("acc-"):
            continue
        try:
            epoch = int(float(raw_epoch.strip()))
        except ValueError:
            logger.debug("unparsable tmux session start name=%s raw=%r", name, raw_epoch)
            continue
        if epoch <= 0:
            continue
        starts[name] = datetime.fromtimestamp(epoch, tz=timezone.utc)
    return starts


@log_call(logger)
def list_live_acc_tmux_names(
    registry_rows: list[dict[str, Any]],
    *,
    tmux_has_session: Callable[[str], bool] | None = None,
) -> list[str]:
    """Return live registered ACC sessions using one tmux inventory per call.

    Closed bookmarks can number in the thousands. Querying each separately
    delays every input/status update. The optional per-name probe is retained
    for callers with an existing inventory and for isolated tests.
    """
    names = {
        str(entry.get("tmux_name") or "").strip() for entry in registry_rows
    }
    names = {name for name in names if name.startswith("acc-")}
    if not names:
        return []
    if tmux_has_session is None:
        live = list_acc_tmux_session_starts()
        return sorted(names.intersection(live))
    return sorted(name for name in names if tmux_has_session(name))


def _feature_key_for_registry_entry(entry: dict[str, Any]) -> str:
    """Return the launch-time feature key recorded for a registry entry, or ''."""
    launch_env = entry.get("launch_env") or {}
    if not isinstance(launch_env, dict):
        return ""
    return str(launch_env.get("ACC_FEATURE_KEY") or "").strip()


def _agents_by_feature_key(agents: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Select the lifecycle owner per feature, preferring tracked hooks to scans.

    Parameters: agents - token-indexed tracked and discovered process records.
    Returns: feature keys mapped to their canonical lifecycle records.
    """
    print(f"agents={agents}")
    indexed: dict[str, dict[str, Any]] = {}
    for agent in agents.values():
        if not isinstance(agent, dict):
            continue
        feature_key = str(agent.get("feature_key") or "").strip()
        current = indexed.get(feature_key)
        if feature_key and (current is None or
                (bool(current.get("discovered")) and not bool(agent.get("discovered")))):
            indexed[feature_key] = agent
    print(indexed)
    return indexed


def _stopped_announcement_key(token: str, reason: str) -> str:
    """Return a stable digest identifying one stop announcement (token + reason)."""
    material = f"{token}\0{reason}".encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def parse_iso_timestamp(value: object) -> datetime | None:
    """Parse an ISO-8601 timestamp into a UTC datetime.

    Parameters: value - timestamp text or any stored value.
    Returns: the UTC datetime, or None when unparsable.
    """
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


def _stopped_announcements(state: dict[str, Any]) -> dict[str, str]:
    """Return the mutable stop-announcement map from state, repairing bad types."""
    seen = state.setdefault("stopped_announcements", {})
    if not isinstance(seen, dict):
        seen = {}
        state["stopped_announcements"] = seen
    return seen


def _stopped_already_announced(
    state: dict[str, Any],
    *,
    token: str,
    reason: str,
) -> bool:
    """Return whether this unchanged STOPPED condition was already announced.

    A blocked pane can remain unchanged for hours. Its warning stays suppressed
    until the pane recovers or reports a different stop reason; elapsed wall
    time alone must never turn an old blocked state into a new event.
    """
    key = _stopped_announcement_key(token, reason)
    parsed = parse_iso_timestamp(_stopped_announcements(state).get(key))
    return parsed is not None


def _clear_stopped_announcement(
    state: dict[str, Any],
    *,
    token: str,
    reason: str,
) -> None:
    """Rearm STOPPED TTS after one agent's blocked condition has ended."""
    if not token or not reason:
        return
    key = _stopped_announcement_key(token, reason)
    _stopped_announcements(state).pop(key, None)


def _record_stopped_announcement(
    state: dict[str, Any],
    *,
    token: str,
    reason: str,
    now: datetime,
) -> None:
    """Persist a successful STOPPED announcement for dedupe."""
    key = _stopped_announcement_key(token, reason)
    _stopped_announcements(state)[key] = now.isoformat()


def resolve_agent_workspace_number(
    agent: dict[str, Any],
    registry_rows: list[dict[str, Any]],
) -> str:
    """Resolve the workspace hosting an agent, without touching the desktop.

    The tmux monitor runs as a systemd user service with no ``DISPLAY``, so
    agent-tts cannot probe X11 for a workspace from here (and the focused
    workspace would name where the *human* is looking anyway). ACC already keeps
    a headless ``project path -> workspace`` catalog for the model status bar, so
    that same mapping is reused here.

    Args:
        agent: Tracker agent record; ``project_path`` selects the workspace.
        registry_rows: ACC session registry rows used to build the catalog view.

    Returns:
        The workspace number as a string, or ``""`` when no project claims the
        agent's path (callers pass that through so TTS says "unknown workspace").
    """
    project_path = str(agent.get("project_path") or agent.get("cwd") or "").strip()
    if not project_path:
        return ""
    try:
        from acc_model_status_bar import resolve_workspace, workspace_map_for_registry
    except ImportError as exc:  # pragma: no cover - depends on install layout
        logger.info(f"workspace catalog unavailable: {exc}")
        return ""
    try:
        mapping = workspace_map_for_registry(registry_rows)
        workspace = resolve_workspace(project_path, mapping)
    except (OSError, ValueError, TypeError) as exc:
        logger.warning(f"workspace resolution failed path={project_path}: {exc}")
        return ""
    return "" if workspace is None else str(workspace)


def stopped_announcement_text(agent: dict[str, Any], reason: str) -> str:
    """Build the spoken STOPPED message in the canonical announcement shape.

    Mirrors ``agent_tts.engine.agent_announcement_text`` so a blocked run sounds
    like every other event: the model name is spoken first, then the project.
    Without this the stopped path spoke a bare folder name ("mk stopped"), which
    identifies neither the model nor the project when several agents run at once.

    Args:
        agent: Tracker agent record; ``model_name`` and ``project_name`` are read
            when present, falling back to the agent label.
        reason: The blocked-state pane message explaining why the run stopped.

    Returns:
        The spoken message, e.g.
        ``"GPT 6 Astra. Project mk stopped. Selected model is at capacity"``.
        The model prefix is omitted when the record has no model name.
    """
    model_name = str(agent.get("model_name") or "").strip()
    prefix = f"{model_name}. " if model_name else ""
    project_name = str(
        agent.get("project_name") or agent.get("label") or "Agent"
    ).strip()
    message = f"{prefix}Project {project_name} stopped."
    reason_text = " ".join((reason or "").split())
    return f"{message} {reason_text}".strip()


def interrupted_announcement_text(agent: dict[str, Any]) -> str:
    """Identify the interrupted agent and clearly state that its work stopped.

    Parameters: agent - tracked model, project and fallback launcher label.
    Returns: interruption speech without terminal help or quota notices.
    """
    print(f"agent={agent}")
    model = str(agent.get("model_name") or "").strip()
    project = str(agent.get("project_name") or agent.get("label") or "Agent").strip()
    prefix = f"{model}. " if model else ""
    result = f"{prefix}Project {project} was interrupted. Work has stopped."
    print(result)
    return result


def blocked_announcement_reason(agent: dict[str, Any], phase: str, reason: str) -> str:
    """Give an interruption a stable per-turn identity for persistent speech dedupe.

    Parameters: agent - tracked start and interruption times; phase - stopped category;
        reason - captured stop reason for ordinary capacity blocks.
    Returns: the ordinary reason or a stable interrupted-turn identity.
    """
    print(f"agent={agent} phase={phase} reason={reason}")
    result = reason
    if phase == INTERRUPTED_RUN_PHASE:
        # A pane can detect an abort before JSONL catches up. Its native start
        # remains the same, so receiving the exact abort cannot repeat speech.
        event = (parse_iso_timestamp(agent.get("active_started_at"))
                 or parse_iso_timestamp(agent.get("interrupted_at"))
                 or parse_iso_timestamp(agent.get("stopped_at")))
        result = f"INTERRUPTED:{event.isoformat() if event else reason}"
    print(result)
    return result


def _clear_blocked_fields(agent: dict[str, Any]) -> None:
    """Drop the stop/run-phase bookkeeping fields from a tracker agent record."""
    agent.pop("run_phase", None)
    agent.pop("stopped_reason", None)
    agent.pop("stopped_at", None)
    agent.pop("stopped_tts_at", None)


def interruption_has_resumed(agent: dict[str, Any]) -> bool:
    """Compare the native start hook against the detected interruption.

    Parameters: agent - tracker record with interruption and native start times.
    Returns: True only when an accepted start is newer than the interruption.
    """
    print(f"agent={agent}")
    interrupted_at = parse_iso_timestamp(agent.get("interrupted_at") or agent.get("stopped_at"))
    started_at = parse_iso_timestamp(agent.get("active_started_at"))
    result = bool(interrupted_at and started_at and started_at > interrupted_at)
    print(result)
    return result


def native_interruption_times(state: dict[str, Any]) -> dict[str, datetime]:
    """Index validated interrupted ends of each session's current native turn.

    Parameters: state - tracker snapshot with exact lifecycle contexts.
    Returns: launcher tokens mapped to their latest matched native abort instant.
    """
    print(f"state={object.__repr__(state)}")
    result: dict[str, datetime] = {}
    for context in (state.get("session_context") or {}).values():
        if not isinstance(context, dict) or context.get("workflow_outcome") != "Interrupted":
            continue
        token = context.get("lifecycle_agent_token")
        turn = context.get("turn_id")
        if not token or not turn or context.get("last_completed_turn_id") != turn:
            continue
        ended = parse_iso_timestamp(context.get("task_completed_at"))
        if ended is not None and (token not in result or ended > result[token]):
            result[token] = ended
    print(result)
    return result


def _mark_agent_run_phase(
    agent: dict[str, Any],
    *,
    phase: str,
    reason: str,
    now: datetime,
) -> None:
    """Record a blocker while retaining its first detection instant.

    Parameters: agent - tracker record; phase - blocked phase; reason - pane banner; now - detection clock.
    Returns: None.
    """
    print(f"agent={agent} phase={phase} reason={reason} now={now}")
    if agent.get("run_phase") != phase or agent.get("stopped_reason") != reason:
        agent["stopped_at"] = now.isoformat()
    if phase == INTERRUPTED_RUN_PHASE:
        agent.setdefault("interrupted_at", agent.get("stopped_at") or now.isoformat())
    agent["run_phase"] = phase
    agent["stopped_reason"] = reason
    print(None)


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
        f"append_log={append_log} resolve_agent_workspace={resolve_agent_workspace}"
    )
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    capture = capture_pane or capture_pane_tail
    agents = state.get("agents") or {}
    if not isinstance(agents, dict):
        print(0)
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
        native_end = native_ends.get(token)
        started = parse_iso_timestamp(agent.get("active_started_at"))
        native_blocked = native_end is not None and (started is None or started <= native_end)
        if native_blocked:
            agent["native_interrupted_at"] = native_end.isoformat()
            agent["interrupted_at"] = native_end.isoformat()
            _mark_agent_run_phase(agent, phase=INTERRUPTED_RUN_PHASE,
                reason="Conversation interrupted", now=native_end)
            blocked_or_unobserved_tokens.add(token)
        else:
            agent.pop("native_interrupted_at", None)
        pane_text = capture(tmux_name)
        if pane_text is None and not native_blocked:
            # A transient tmux capture failure says nothing about pane state.
            # Preserve STOPPED dedupe until a later successful capture proves
            # that the blocker changed or recovered.
            blocked_or_unobserved_tokens.add(token)
            continue
        phase_match = ((INTERRUPTED_RUN_PHASE, "Conversation interrupted")
                       if native_blocked else pane_run_phase(pane_text or ""))
        if not phase_match or phase_match[0] != INTERRUPTED_RUN_PHASE:
            agent.pop("interrupted_at", None)
        elif interruption_has_resumed(agent):
            # Keep the detection anchor until new content displaces this
            # banner; otherwise the same stale frame relatches next tick.
            phase_match = None
        if not phase_match:
            continue
        phase, reason = phase_match
        blocked_or_unobserved_tokens.add(token)
        previous_phase = str(agent.get("run_phase") or "").strip().upper()
        previous_reason = str(agent.get("stopped_reason") or "").strip()
        if previous_phase == STOPPED_RUN_PHASE and (
            phase != STOPPED_RUN_PHASE or previous_reason != reason
        ):
            _clear_stopped_announcement(
                state, token=token, reason=previous_reason
            )
            if append_log is not None:
                append_log(
                    f"stopped tts rearmed token={token} reason={previous_reason!r}"
                )
        _mark_agent_run_phase(agent, phase=phase, reason=reason, now=reference)
        if previous_phase != phase and append_log is not None:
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
        if token in blocked_or_unobserved_tokens:
            continue
        if str(agent.get("run_phase") or "").strip().upper() not in _BLOCKED_RUN_PHASES:
            continue
        previous_phase = str(agent.get("run_phase") or "").strip().upper()
        if previous_phase in _BLOCKED_RUN_PHASES:
            _clear_stopped_announcement(
                state,
                token=token,
                reason=blocked_announcement_reason(agent, previous_phase,
                    str(agent.get("stopped_reason") or "").strip()),
            )
            if append_log is not None:
                append_log(
                    f"stopped tts rearmed token={token} reason=pane recovered"
                )
        _clear_blocked_fields(agent)
        if append_log is not None:
            append_log(f"blocked phase cleared token={token}")
    print(announced)
    return announced
