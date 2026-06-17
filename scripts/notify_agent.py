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

  * Claude Code — called by the ``SessionStart`` and ``Stop`` hooks with the JSON
    payload on stdin:
        {"hook_event_name": "SessionStart", "cwd": "...", …}
        {"hook_event_name": "Stop", "cwd": "...", …}
        {"hook_event_name": "UserPromptSubmit", "prompt": "...", "cwd": "...", …}

  Claude start/finish announcements are routed through the codex-agent-tracker
  ``announce`` command so the spoken wording matches the Codex/Local/Kilo
  session-log announcements exactly.
"""

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path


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


def play_tracker_announce(
    event: str,
    label: str,
    project_name: str,
    project_path: str,
    voice: str,
    codex_home: Path,
    model_name: str = "",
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

    if hook_event == "SessionStart":
        event = "start"
    elif hook_event == "Stop":
        event = "finish"
    else:
        return 0

    project_name = project_name_from(payload)
    project_path = os.environ.get("CODEX_AGENT_PROJECT_PATH", "") or payload.get("cwd", "")
    voice = os.environ.get("CODEX__TTS_VOICE") or os.environ.get("CLAUDE_TTS_VOICE", "af_sky")
    codex_home = Path(os.environ.get("CODEX_HOME", Path.home() / ".claude"))
    model_name = os.environ.get("CODEX_AGENT_MODEL_NAME", "").strip()

    append_line(
        repository_log_dir() / "notify.log",
        f"{datetime.now().isoformat()} Claude event={hook_event} "
        f"project={project_name} cwd={payload.get('cwd')}\n",
    )

    if play_tracker_announce(event, "claude", project_name, project_path, voice, codex_home, model_name):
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
