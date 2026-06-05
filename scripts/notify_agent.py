#!/usr/bin/env python3
"""
notify_agent.py — Voice/TTS notification hook for Codex and Local turns.

Bash wraps the codex binary and sets the following env vars:
  CODEX_AGENT_LABEL  — human-readable display name (e.g. "Local", "Codex 3")
  CODEX__TTS_VOICE   — Kokoro TTS voice id (e.g. "af_heart", "af_bella")
  CODEX_HOME         — config directory (e.g. ~/.codex-qwen or ~/.codex)

Usage (called by codex via the config.toml notify hook):
  python3 notify_agent.py [JSON-PAYLOAD]

Called with a JSON payload on stdin.  The codex CLI passes:
  {"type": "agent-turn-complete", "cwd": "...", …}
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


def notify_tracker_turn_complete(status: int = 0) -> bool:
    """Notify the codex-agent-tracker that a turn has completed.

    Args:
        status: Exit status of the completed turn (default 0).

    Returns:
        True if notification succeeded, False otherwise.
    """
    tracker = Path.home() / ".local/bin/codex-agent-tracker"
    queue_id = os.environ.get("CODEX_AGENT_QUEUE_ID", "")
    if not queue_id or not tracker.is_file():
        return False
    try:
        result = subprocess.run(
            [
                str(tracker),
                "turn-complete",
                "--queue-id",
                queue_id,
                "--status",
                str(status),
            ],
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


def main() -> int:
    """Main entry point — process agent-turn-complete notifications.

    Reads the JSON payload from command-line arguments, logs the event,
    and triggers TTS notification if configured.

    Returns:
        0 on success (always succeeds; errors are suppressed).
    """
    payload = {}
    if len(sys.argv) >= 2:
        try:
            payload = json.loads(sys.argv[1])
        except Exception:
            payload = {"type": "unknown", "raw": sys.argv[1]}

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
