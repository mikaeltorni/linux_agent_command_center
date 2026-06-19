#!/usr/bin/env python3
"""
notify_agent.py — Voice/TTS notification hook for Codex, Local and Claude turns.

Bash wraps the codex binary and sets the following env vars:
  CODEX_AGENT_LABEL        — human-readable display name (e.g. "Local", "Codex 3")
  CODEX_AGENT_PROJECT_NAME — human-readable project name (e.g. "agent_command_center")
  CODEX_AGENT_PROJECT_PATH — absolute project path assigned to the launch
  CODEX__TTS_VOICE         — Kokoro TTS voice id (e.g. "af_heart", "af_bella")
  CODEX_HOME               — config directory (e.g. ~/.codex-qwen, ~/.codex, ~/.claude)

Two invocation styles are supported so every runtime shares one hook script:

  * Codex / Local — called by codex via the config.toml ``notify`` hook with the
    JSON payload as the first CLI argument:
        python3 notify_agent.py '{"type": "agent-turn-complete", "cwd": "..."}'

  * Claude Code — called by several lifecycle hooks with the JSON payload on
    stdin:
        {"hook_event_name": "SessionStart", "cwd": "...", …}
        {"hook_event_name": "Stop", "cwd": "...", …}
        {"hook_event_name": "UserPromptSubmit", "prompt": "...", "cwd": "...", …}
        {"hook_event_name": "Notification", "message": "...", "cwd": "...", …}
        {"hook_event_name": "PreToolUse", "tool_name": "Bash",
         "tool_input": {"command": "..."}, "cwd": "...", …}

    The ``Notification`` hook is Claude Code's dedicated "needs your attention"
    signal — it fires for permission prompts, 60-second idle waits and MCP
    elicitation dialogs, i.e. exactly while a turn is paused waiting on the
    human (the ``Stop`` hook never fires then). ``PreToolUse`` fires before each
    tool call and is used to warn out loud about destructive operations.

  Claude start/finish announcements are routed through the codex-agent-tracker
  ``announce`` command so the spoken wording matches the Codex/Local/Kilo
  session-log announcements exactly.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path


# Energetic female Kokoro voice reserved for "asks for further input"
# clarification questions, so they are instantly distinguishable from the
# regular start/finish announcements. Overridable via CLAUDE_CLARIFY_VOICE.
DEFAULT_CLARIFY_VOICE = "af_jessica"

# Distinct, urgent Kokoro voice reserved for the dangerous-operation warning
# fired from the Claude Code ``PreToolUse`` hook, so a "Claude is about to run
# something destructive" alert is never confused with a routine announcement or
# a clarification question. Overridable via CLAUDE_DANGER_VOICE.
DEFAULT_DANGER_VOICE = "am_onyx"


def clarify_voice() -> str:
    """Return the energetic TTS voice id used for clarification questions."""
    return (os.environ.get("CLAUDE_CLARIFY_VOICE") or "").strip() or DEFAULT_CLARIFY_VOICE


def danger_voice() -> str:
    """Return the urgent TTS voice id used for dangerous-operation warnings."""
    return (os.environ.get("CLAUDE_DANGER_VOICE") or "").strip() or DEFAULT_DANGER_VOICE


def repository_log_dir(home: Path | None = None) -> Path:
    """Return the Agent Command Center repository-local log directory."""
    configured = os.environ.get("AGENT_COMMAND_CENTER_LOG_DIR", "")
    if configured:
        return Path(configured).expanduser()
    return (home or Path.home()) / "projects" / "agent_command_center" / ".log"


def run(cmd):
    """Execute a command silently, suppressing all output and errors.

    Args:
        cmd: Command list or string to execute.
    """
    try:
        subprocess.run(
            cmd,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        pass


def append_line(path: Path, line: str):
    """Append a line to a file, creating directories as needed."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


def play_tracker_voice(text: str, voice: str, codex_home: Path) -> bool:
    """Ask codex-agent-tracker to speak the given text via the configured TTS voice."""
    tracker = Path.home() / ".local/bin/codex-agent-tracker"
    if not text or not voice or not tracker.is_file():
        return False
    try:
        result = subprocess.run(
            [
                str(tracker),
                "voice",
                "--text",
                text,
                "--voice",
                voice,
                "--codex-home",
                str(codex_home),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except Exception:
        return False
    return result.returncode == 0


def last_user_prompt_from_transcript(transcript_path: str) -> str:
    """Return the most recent genuine user prompt from a Claude transcript.

    Claude Code Stop hooks carry a ``transcript_path`` to the session JSONL.
    Each genuine user turn is a ``type: user`` line whose ``promptSource`` is
    ``"typed"`` (the common case), ``"user"`` or absent, and whose
    ``message.content`` is the prompt (a string, or a list of text blocks). Tool
    results and sidechain entries are also ``type: user`` and are skipped. The
    latest matching prompt is the task that just completed and is what the finish
    announcement summarizes — and it must be the *same* text the title hook saw
    at submit time so both resolve to one cached OpenRouter summary.

    Args:
        transcript_path: Filesystem path to the session JSONL transcript.

    Returns:
        The latest user prompt text, or an empty string when unavailable.
    """
    if not transcript_path:
        return ""
    try:
        lines = Path(transcript_path).read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return ""
    for raw in reversed(lines):
        raw = raw.strip()
        if not raw:
            continue
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        if entry.get("type") != "user" or entry.get("isSidechain"):
            continue
        if entry.get("promptSource") not in (None, "user", "typed"):
            continue
        message = entry.get("message")
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        content = message.get("content")
        text = ""
        if isinstance(content, str):
            text = content
        elif isinstance(content, list):
            parts = [
                block.get("text", "")
                for block in content
                if isinstance(block, dict) and block.get("type") == "text"
            ]
            # A list that carried any tool_result block is a tool turn, not a
            # genuine prompt; skip it.
            if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
                continue
            text = " ".join(p for p in parts if p)
        text = " ".join(text.split())
        # Skip slash-command envelopes and empty prompts.
        if text and not text.startswith("<"):
            return text
    return ""


def last_assistant_message_from_transcript(transcript_path: str) -> str:
    """Return the most recent assistant text turn from a Claude transcript.

    Used to decide whether a completed turn ended by asking the human a
    clarifying question. Reads the session JSONL backwards for the latest
    ``{"type": "assistant"}`` entry and joins its text blocks; tool-call-only
    turns yield an empty string.

    Args:
        transcript_path: Filesystem path to the session JSONL transcript.

    Returns:
        The latest assistant message text, or an empty string when unavailable.
    """
    if not transcript_path:
        return ""
    try:
        lines = Path(transcript_path).read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return ""
    for raw in reversed(lines):
        raw = raw.strip()
        if not raw:
            continue
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        if entry.get("type") != "assistant" or entry.get("isSidechain"):
            continue
        message = entry.get("message")
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        content = message.get("content")
        if isinstance(content, str):
            text = content
        elif isinstance(content, list):
            parts = [
                block.get("text", "")
                for block in content
                if isinstance(block, dict) and block.get("type") == "text"
            ]
            text = " ".join(p for p in parts if p)
        else:
            text = ""
        return " ".join(text.split())
    return ""


def is_clarification_question(text: str) -> bool:
    """Return whether an assistant turn ended by asking for further input.

    A turn that finishes on a question mark is treated as a request for
    clarification rather than completed work, so the finish announcement is
    swapped for the energetic clarification question.

    Args:
        text: The assistant's final spoken/visible message.

    Returns:
        True when the message ends with a question mark.
    """
    return text.strip().endswith("?")


# Tools whose use marks a turn as a request for human input. AskUserQuestion is
# Claude Code's structured "ask the user" mechanism; a turn that ends on it is a
# clarification even though it emits no trailing question-mark text.
CLARIFY_TOOL_NAMES = frozenset({"AskUserQuestion"})


def last_assistant_turn(transcript_path: str) -> tuple[str, list[str]]:
    """Return the assistant's final uninterrupted output as ``(text, tools)``.

    This is the contiguous run of assistant entries at the very end of the
    transcript — everything the assistant emitted since its last input of any
    kind. The scan walks backward and stops at the first user entry, whether a
    typed prompt or a ``tool_result`` carrying a tool's (or an answered
    ``AskUserQuestion``'s) output. That boundary matters: it means a turn which
    *asked* a question and then received an answer and kept working is judged by
    what it did last, not by the now-answered question — so a mid-turn
    ``AskUserQuestion`` is not mistaken for a pending clarification.

    A single emission is often split across several entries (separate
    ``thinking``, ``text`` and ``tool_use`` blocks), so the blocks are gathered
    together; looking at only the last entry would miss the question when the
    output ends on a tool call (e.g. ``AskUserQuestion``) or a thinking block.

    Args:
        transcript_path: Filesystem path to the session JSONL transcript.

    Returns:
        A ``(text, tool_names)`` pair for the trailing assistant output. Both
        are empty when the transcript is unavailable.
    """
    if not transcript_path:
        return "", []
    try:
        lines = Path(transcript_path).read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return "", []
    texts: list[str] = []
    tools: list[str] = []
    for raw in reversed(lines):
        raw = raw.strip()
        if not raw:
            continue
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        etype = entry.get("type")
        if entry.get("isSidechain"):
            continue
        message = entry.get("message")
        if not isinstance(message, dict):
            # Skip bookkeeping entries (last-prompt, mode, system, …) that carry
            # no chat message; they do not interrupt the assistant's output.
            continue
        if etype == "user":
            # Any user entry — typed prompt or tool_result — ends the trailing
            # assistant run.
            break
        if etype != "assistant":
            continue
        content = message.get("content")
        if isinstance(content, str):
            texts.append(content)
        elif isinstance(content, list):
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text" and block.get("text"):
                    texts.append(block["text"])
                elif block.get("type") == "tool_use" and block.get("name"):
                    tools.append(block["name"])
    texts.reverse()
    tools.reverse()
    return " ".join(" ".join(texts).split()), tools


def is_clarification_turn(text: str, tool_names: list[str]) -> bool:
    """Return whether the final assistant turn is a request for human input.

    True when the turn used a clarification tool (e.g. ``AskUserQuestion``) or
    its visible text ends on a question mark.

    Args:
        text: The combined assistant text for the turn.
        tool_names: Tool names invoked during the turn.

    Returns:
        True when the turn asks the human for further input.
    """
    if any(name in CLARIFY_TOOL_NAMES for name in tool_names):
        return True
    return is_clarification_question(text)


# (compiled regex, short spoken reason) pairs for destructive shell operations
# the PreToolUse hook should warn about out loud. Kept deliberately
# high-signal — a false alarm trains the human to ignore the alert, which is
# worse than missing one. Patterns are matched case-insensitively against the
# Bash ``command`` string.
_DANGEROUS_COMMAND_PATTERNS = (
    (re.compile(r"\brm\s+(-\w*\s+)*-?\w*[rf]\w*[rf]\w*", re.I), "recursive force remove"),
    (re.compile(r"\brm\s+-[rfRF]+\s+(/|~|\$HOME|\*)", re.I), "remove of a root or home path"),
    (re.compile(r"\b(mkfs|fdisk|parted|wipefs)\b", re.I), "disk format or partition"),
    (re.compile(r"\bdd\s+.*\bof=/dev/", re.I), "raw write to a device"),
    (re.compile(r">\s*/dev/(sd|nvme|vd|mmcblk)", re.I), "overwrite of a block device"),
    (re.compile(r"\bgit\s+push\b.*(--force\b|--force-with-lease\b|\s-f\b)", re.I), "force push"),
    (re.compile(r"\bgit\s+reset\s+--hard\b", re.I), "hard git reset"),
    (re.compile(r"\bgit\s+clean\s+-\w*[fd]", re.I), "git clean of untracked files"),
    (re.compile(r"\bchmod\s+-R\s+0*777\b", re.I), "recursive world-writable chmod"),
    (re.compile(r"\bchown\s+-R\b.*\s/(\s|$)", re.I), "recursive chown of root"),
    (re.compile(r"\b(shutdown|reboot|halt|poweroff)\b", re.I), "shutdown or reboot"),
    (re.compile(r":\s*\(\s*\)\s*\{.*\|.*&\s*\}\s*;", re.I), "fork bomb"),
    (re.compile(r"\bcurl\b.*\|\s*(sudo\s+)?(ba)?sh\b", re.I), "pipe a download straight into a shell"),
    (re.compile(r"\bwget\b.*\|\s*(sudo\s+)?(ba)?sh\b", re.I), "pipe a download straight into a shell"),
    (re.compile(r"\btruncate\b.*-s\s*0", re.I), "truncate a file to zero"),
    (re.compile(r"\bDROP\s+(TABLE|DATABASE)\b", re.I), "drop a database table"),
)


def dangerous_tool_reason(tool_name: str, tool_input: dict) -> str:
    """Return a short spoken reason when a tool call looks destructive.

    Inspects a Claude Code ``PreToolUse`` payload's ``tool_name`` / ``tool_input``
    and returns a brief human description (e.g. ``"force push"``) when the call
    matches a known destructive pattern, or an empty string otherwise. Only Bash
    commands are scanned today, plus a blanket warning when a write/edit targets
    an obviously system path.

    Args:
        tool_name: The tool about to run (e.g. ``"Bash"``, ``"Write"``).
        tool_input: The tool arguments dict from the hook payload.

    Returns:
        A short reason string, or ``""`` when nothing dangerous is detected.
    """
    if not isinstance(tool_input, dict):
        return ""
    if tool_name == "Bash":
        command = tool_input.get("command", "")
        if not isinstance(command, str) or not command.strip():
            return ""
        for pattern, reason in _DANGEROUS_COMMAND_PATTERNS:
            if pattern.search(command):
                return reason
        return ""
    if tool_name in ("Write", "Edit", "NotebookEdit"):
        path = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
        if isinstance(path, str) and re.match(r"^(/etc|/boot|/usr|/bin|/sbin|/lib)\b", path):
            return "write to a system path"
    return ""


def play_tracker_clarify(
    project_name: str,
    project_path: str,
    task_description: str,
    voice: str,
    codex_home: Path,
) -> bool:
    """Speak an energetic "what should we do next?" clarification question.

    Args:
        project_name: Human-readable project name spoken in the question.
        project_path: Absolute project path assigned to the launch.
        task_description: User prompt summarized into the spoken feature.
        voice: Energetic Kokoro TTS voice id for clarification questions.
        codex_home: Config directory used for the TTS voice cache.

    Returns:
        True if the tracker handled the question, False otherwise.
    """
    tracker = Path.home() / ".local/bin/codex-agent-tracker"
    if not voice or not tracker.is_file():
        return False
    try:
        result = subprocess.run(
            [
                str(tracker),
                "clarify",
                "--voice",
                voice,
                "--codex-home",
                str(codex_home),
                "--project-name",
                project_name,
                "--project-path",
                project_path,
                "--task-description",
                task_description,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except Exception:
        return False
    return result.returncode == 0


def play_tracker_announce(
    event: str,
    label: str,
    project_name: str,
    project_path: str,
    voice: str,
    codex_home: Path,
    model_name: str = "",
    task_description: str = "",
) -> bool:
    """Speak a shared start/finish announcement via codex-agent-tracker.

    Args:
        event: Either "start" or "finish".
        label: Runtime label passed to the tracker (e.g. "claude").
        project_name: Human-readable project name spoken in the announcement.
        project_path: Absolute project path assigned to the launch.
        voice: Kokoro TTS voice id.
        codex_home: Config directory used for the TTS voice cache.
        model_name: Spoken model name announced before the message, if known.
        task_description: User prompt summarized into the finish announcement.

    Returns:
        True if the tracker handled the announcement, False otherwise.
    """
    tracker = Path.home() / ".local/bin/codex-agent-tracker"
    if not voice or not tracker.is_file():
        return False
    try:
        result = subprocess.run(
            [
                str(tracker),
                "announce",
                "--event",
                event,
                "--label",
                label,
                "--project-name",
                project_name,
                "--project-path",
                project_path,
                "--voice",
                voice,
                "--codex-home",
                str(codex_home),
                "--model-name",
                model_name,
                "--task-description",
                task_description,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except Exception:
        return False
    return result.returncode == 0


def user_prompt_from_payload(payload: dict) -> str:
    """Return the user prompt text from a Claude hook payload."""
    for key in ("prompt", "message", "input"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())
    return ""


def update_tracker_title(prompt: str, project_path: str, codex_home: Path) -> bool:
    """Ask the tracker to summarize ``prompt`` and write the terminal title."""
    tracker = Path.home() / ".local/bin/codex-agent-tracker"
    if not prompt or not tracker.is_file():
        return False
    try:
        command = [
            str(tracker),
            "title",
            "--prompt",
            prompt,
            "--project-path",
            project_path,
            "--codex-home",
            str(codex_home),
            "--kitty-window-id",
            os.environ.get("KITTY_WINDOW_ID", ""),
            "--kitty-listen-on",
            os.environ.get("KITTY_LISTEN_ON", ""),
            "--kitty-pid",
            os.environ.get("KITTY_PID", ""),
        ]
        terminal_device = os.environ.get("CODEX_AGENT_TERMINAL_DEVICE", "")
        if terminal_device:
            command.extend(["--terminal-device", terminal_device])
        result = subprocess.run(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except Exception:
        return False
    return result.returncode == 0


def notify_tracker_turn_complete(status: int = 0) -> bool:
    """Notify the codex-agent-tracker that a turn has completed.

    Args:
        status: Exit status of the completed turn (default 0).

    Returns:
        True if notification succeeded, False otherwise.
    """
    tracker = Path.home() / ".local/bin/codex-agent-tracker"
    queue_id = os.environ.get("CODEX_AGENT_QUEUE_ID", "")
    token = os.environ.get("CODEX_AGENT_RUN_ID", "")
    if (not queue_id and not token) or not tracker.is_file():
        return False
    try:
        command = [
            str(tracker),
            "turn-complete",
            "--status",
            str(status),
        ]
        if queue_id:
            command.extend(["--queue-id", queue_id])
        if token:
            command.extend(["--token", token])
        result = subprocess.run(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return result.returncode == 0
    except Exception:
        return False


def notification_label(agent_display: str, agent_label: str) -> str:
    """Return the compact runtime label used for fallback TTS speech.

    Args:
        agent_display: Runtime display name from CODEX_AGENT_DISPLAY.
        agent_label: Session label from CODEX_AGENT_LABEL.

    Returns:
        The short spoken runtime name.
    """
    display = (agent_display or "").strip()
    label = (agent_label or "").strip()
    normalized = display or label
    if normalized == "Codex Agent":
        return "codex"
    if normalized == "Kilo Agent":
        return "kilo"
    if normalized.startswith("Local"):
        return "Local"
    if normalized == "API":
        return "API"
    return normalized or "Local"


def read_payload() -> dict:
    """Read the hook JSON payload from CLI args (Codex) or stdin (Claude).

    Returns:
        The decoded payload dict, or an empty dict when none is supplied.
    """
    if len(sys.argv) >= 2:
        try:
            return json.loads(sys.argv[1])
        except Exception:
            return {"type": "unknown", "raw": sys.argv[1]}
    if not sys.stdin.isatty():
        try:
            raw = sys.stdin.read()
        except Exception:
            raw = ""
        if raw.strip():
            try:
                return json.loads(raw)
            except Exception:
                return {}
    return {}


def project_name_from(payload: dict) -> str:
    """Resolve the human-readable project name for an announcement.

    Prefers the launcher-provided env metadata and falls back to the basename
    of the hook's working directory.

    Args:
        payload: The decoded hook payload.

    Returns:
        The project name, or an empty string when none can be derived.
    """
    name = os.environ.get("CODEX_AGENT_PROJECT_NAME", "").strip()
    if name:
        return name
    cwd = (
        os.environ.get("CODEX_AGENT_PROJECT_PATH", "")
        or payload.get("cwd", "")
        or os.getcwd()
    )
    return Path(cwd).name if cwd else ""


def speak_with_fallback(text: str, voice: str, codex_home: Path) -> bool:
    """Speak ``text`` via the tracker TTS voice, falling back to system engines.

    Args:
        text: The phrase to speak.
        voice: Kokoro TTS voice id for the tracker.
        codex_home: Config directory used for the TTS voice cache.

    Returns:
        True when something spoke the phrase, False otherwise.
    """
    if not text:
        return False
    if play_tracker_voice(text, voice, codex_home):
        return True
    if shutil.which("spd-say"):
        run(["spd-say", text])
        return True
    if shutil.which("espeak-ng"):
        run(["espeak-ng", text])
        return True
    return False


def handle_notification(payload: dict, project_name: str, codex_home: Path) -> int:
    """Speak an attention alert for a Claude Code ``Notification`` hook event.

    Claude Code fires the ``Notification`` hook when it needs the human — a
    permission dialog appeared, it has gone idle waiting for input, or an MCP
    server is requesting input. Unlike ``Stop``, this fires *while the turn is
    paused*, which is exactly the "Claude is waiting on me" moment that the
    transcript-based ``Stop`` clarification detection cannot catch. The alert is
    spoken in the energetic clarification voice so it is instantly
    distinguishable from routine start/finish announcements.

    Args:
        payload: The decoded hook payload (carries a ``message`` field).
        project_name: Human-readable project name spoken in the alert.
        codex_home: Config directory used for the TTS voice cache.

    Returns:
        0 always.
    """
    message = ""
    raw = payload.get("message")
    if isinstance(raw, str):
        message = " ".join(raw.split())
    where = f"Project {project_name}. " if project_name else ""
    spoken = f"{where}Claude needs your attention. {message}".strip()
    append_line(
        repository_log_dir() / "notify.log",
        f"{datetime.now().isoformat()} Claude event=Notification "
        f"project={project_name} cwd={payload.get('cwd')} message={message[:80]!r}\n",
    )
    speak_with_fallback(spoken, clarify_voice(), codex_home)
    return 0


def handle_pretooluse(payload: dict, project_name: str, codex_home: Path) -> int:
    """Speak a warning before Claude Code runs a destructive tool call.

    Fires from the ``PreToolUse`` hook. When the pending ``tool_name`` /
    ``tool_input`` matches a known destructive pattern (see
    :func:`dangerous_tool_reason`) an urgent spoken warning is emitted so the
    human can intervene — important because this machine runs Claude in
    ``bypassPermissions`` mode, where no permission dialog would otherwise
    appear. The hook is non-blocking: it exits 0 and lets the tool proceed,
    only adding awareness (set ``CLAUDE_DANGER_BLOCK=1`` to deny instead).

    Args:
        payload: The decoded hook payload (carries ``tool_name`` / ``tool_input``).
        project_name: Human-readable project name spoken in the warning.
        codex_home: Config directory used for the TTS voice cache.

    Returns:
        0 always (the warning never blocks the tool call).
    """
    tool_name = payload.get("tool_name", "")
    tool_input = payload.get("tool_input", {})
    reason = dangerous_tool_reason(tool_name, tool_input)
    if not reason:
        return 0

    where = f"on project {project_name}" if project_name else ""
    spoken = " ".join(f"Warning. Claude is about to {reason} {where}.".split())
    append_line(
        repository_log_dir() / "notify.log",
        f"{datetime.now().isoformat()} Claude event=PreToolUse danger "
        f"project={project_name} tool={tool_name} reason={reason!r}\n",
    )
    speak_with_fallback(spoken, danger_voice(), codex_home)

    # Opt-in hard block: emit the PreToolUse deny decision so Claude Code stops
    # the call and surfaces the reason. Off by default — awareness only.
    if (os.environ.get("CLAUDE_DANGER_BLOCK") or "").strip() in ("1", "true", "yes"):
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": f"Blocked by notify_agent: {reason}.",
                    }
                }
            )
        )
    return 0


def handle_claude_hook(hook_event: str, payload: dict) -> int:
    """Announce Claude Code session start/finish via the shared tracker wording.

    Args:
        hook_event: The Claude ``hook_event_name`` (e.g. "SessionStart", "Stop").
        payload: The decoded hook payload from stdin.

    Returns:
        0 always; announcement failures fall back to a plain TTS engine.
    """
    project_name = project_name_from(payload)
    project_path = os.environ.get("CODEX_AGENT_PROJECT_PATH", "") or payload.get("cwd", "")
    voice = os.environ.get("CODEX__TTS_VOICE") or os.environ.get("CLAUDE_TTS_VOICE", "af_sky")
    codex_home = Path(os.environ.get("CODEX_HOME", Path.home() / ".claude"))

    if hook_event == "UserPromptSubmit":
        prompt = user_prompt_from_payload(payload)
        update_tracker_title(prompt, project_path, codex_home)
        append_line(
            repository_log_dir() / "notify.log",
            f"{datetime.now().isoformat()} Claude event={hook_event} "
            f"project={project_name} cwd={payload.get('cwd')} prompt={prompt[:60]!r}\n",
        )
        return 0

    if hook_event == "Notification":
        return handle_notification(payload, project_name, codex_home)

    if hook_event == "PreToolUse":
        return handle_pretooluse(payload, project_name, codex_home)

    if hook_event == "SessionStart":
        event = "start"
    elif hook_event == "Stop":
        event = "finish"
    else:
        return 0

    model_name = os.environ.get("CODEX_AGENT_MODEL_NAME", "").strip()
    transcript_path = payload.get("transcript_path", "")
    # Detect the prompt that drove this turn so the finish announcement can
    # summarize it into a feature label. Only needed for the finish event.
    task_description = (
        last_user_prompt_from_transcript(transcript_path) if event == "finish" else ""
    )

    # A turn that ends by asking the human a question is a request for further
    # input, not finished work: swap the finish announcement for the energetic
    # clarification question ("What should we do on project X with the …?").
    if event == "finish":
        turn_text, turn_tools = last_assistant_turn(transcript_path)
        if is_clarification_turn(turn_text, turn_tools):
            detail = turn_text or ("+".join(turn_tools))
            append_line(
                repository_log_dir() / "notify.log",
                f"{datetime.now().isoformat()} Claude event={hook_event} clarify "
                f"project={project_name} cwd={payload.get('cwd')} "
                f"question={detail[:60]!r}\n",
            )
            if play_tracker_clarify(
                project_name, project_path, task_description, clarify_voice(), codex_home
            ):
                return 0

    append_line(
        repository_log_dir() / "notify.log",
        f"{datetime.now().isoformat()} Claude event={hook_event} "
        f"project={project_name} cwd={payload.get('cwd')} prompt={task_description[:60]!r}\n",
    )

    if play_tracker_announce(
        event, "claude", project_name, project_path, voice, codex_home, model_name, task_description
    ):
        return 0

    # Fallback when the tracker is unavailable: keep the wording project-aware.
    prefix = f"{model_name}. " if model_name else ""
    if event == "start":
        text = f"{prefix}Project {project_name} started" if project_name else ""
    else:
        text = f"{prefix}Finished working on Project {project_name}" if project_name else f"{prefix}Claude ended"
    if text:
        if shutil.which("spd-say"):
            run(["spd-say", text])
        elif shutil.which("espeak-ng"):
            run(["espeak-ng", text])
    return 0


def main() -> int:
    """Main entry point — process agent start/finish notifications.

    Reads the JSON payload from CLI args (Codex/Local) or stdin (Claude Code),
    logs the event, and triggers a TTS notification if configured.

    Returns:
        0 on success (always succeeds; errors are suppressed).
    """
    payload = read_payload()

    # Claude Code hooks carry hook_event_name and route through the shared
    # tracker announcement so wording matches the other runtimes.
    hook_event = payload.get("hook_event_name", "")
    if hook_event:
        return handle_claude_hook(hook_event, payload)

    # Only act on agent-turn-complete (or untyped call with no args)
    if payload.get("type") not in (None, "agent-turn-complete"):
        return 0

    agent_label = os.environ.get("CODEX_AGENT_LABEL", "Local")
    agent = notification_label(os.environ.get("CODEX_AGENT_DISPLAY", ""), agent_label)
    text = f"{agent} ended"
    voice = os.environ.get("CODEX__TTS_VOICE", "af_heart")
    codex_home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex-qwen"))

    # Debug log
    line = (
        f"{datetime.now().isoformat()} {agent} "
        f"type={payload.get('type')} cwd={payload.get('cwd')}\n"
    )
    append_line(repository_log_dir() / "notify.log", line)
    if notify_tracker_turn_complete(0):
        return 0
    if codex_home.name == ".codex-qwen":
        return 0

    if play_tracker_voice(text, voice, codex_home):
        return 0
    elif shutil.which("spd-say"):
        run(["spd-say", text])
    elif shutil.which("espeak-ng"):
        run(["espeak-ng", text])

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
