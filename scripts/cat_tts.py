"""codex-agent-tracker — TTS announcement engine wiring (agent-tts).
"""
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path




def now() -> str:
    """Return the current local timestamp."""
    return datetime.now(timezone.utc).isoformat()


def boot_id() -> str:
    """Return the current Linux boot identifier."""
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()
    except Exception:
        return "unknown"


def default_state() -> dict:
    """Build a new empty tracker state."""
    return {
        "boot_id": boot_id(),
        "agents": {},
        "retired_end_hook_agents": {},
        "lmstudio": {},
        "usage": {},
        "qwen_queue": [],
        "pending_qwen_interrupts": {},
        "settings": {
            "qwen_parallelism": DEFAULT_QWEN_PARALLELISM,
        },
        "shutdown_requested": False,
        "shutdown_requested_at": None,
    }


def append_log(message: str) -> None:
    """Append a timestamped tracker event."""
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(f"{now()} {message}\n")
    except Exception:
        pass


def load_claude_oauth_token(env: dict[str, str]) -> dict[str, str]:
    """Load an optional private OAuth token into one Claude child environment.

    The file is intentionally read only at the final child-launch boundary.
    It is not added to agent metadata or the tmux session registry, so restored
    sessions can authenticate without persisting the secret in ACC state,
    command arguments, or logs. An explicitly supplied environment token wins
    over the file, matching Claude Code's auth precedence.

    Args:
        env: Environment that will be passed to one native Claude process.

    Returns:
        A copy of env with CLAUDE_CODE_OAUTH_TOKEN added when a valid, private
        token file is available.
    """
    result = dict(env)
    if result.get("CLAUDE_CODE_OAUTH_TOKEN", "").strip():
        return result

    configured = result.get(CLAUDE_CODE_OAUTH_TOKEN_FILE_ENV, "").strip()
    path = (
        Path(configured).expanduser()
        if configured
        else DEFAULT_CLAUDE_CODE_OAUTH_TOKEN_FILE
    )
    try:
        stat = path.stat()
    except OSError:
        return result
    if not path.is_file():
        append_log(f"Claude OAuth token file is not a regular file; ignoring path={path}")
        return result
    if path.is_symlink():
        append_log(f"Claude OAuth token file is a symlink; ignoring path={path}")
        return result
    if stat.st_uid != os.getuid() or stat.st_mode & 0o077:
        append_log(
            "Claude OAuth token file is not private to the current user; "
            f"ignoring path={path}"
        )
        return result
    try:
        token = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        append_log(f"Claude OAuth token file could not be read; ignoring path={path}")
        return result
    if not token or any(character.isspace() for character in token):
        append_log(f"Claude OAuth token file has invalid contents; ignoring path={path}")
        return result
    result["CLAUDE_CODE_OAUTH_TOKEN"] = token
    append_log(f"Loaded Claude OAuth token from private file path={path}")
    return result


def agent_tts_bin() -> str:
    """Return the `agent-tts` speech-engine executable to delegate speech to.

    All text-to-speech (synthesis, playback, speed/volume/silent, voice, and the
    spoken wording) lives in the standalone ``agent-tts`` engine from the
    linux_codex_claude_code_tts_announcements repository. The tracker only
    decides *when* and *what* to announce and shells out to that engine.

    Prefers ``~/.local/bin/agent-tts`` (the installed launcher) and falls back to
    the bare name resolved via ``PATH``.
    """
    local = Path.home() / ".local/bin/agent-tts"
    if local.is_file():
        return str(local)
    return "agent-tts"


def agent_tts_available() -> bool:
    """Return whether the `agent-tts` speech engine is installed/resolvable.

    The engine is an optional, recommended component: when it is absent the
    tracker stays fully functional and simply does not speak, so TTS is never a
    hard dependency.
    """
    return Path(agent_tts_bin()).is_file() or shutil.which("agent-tts") is not None


def agent_tts_state_environment() -> dict[str, str]:
    """Select the shared ACC settings directory for every speech delegation.

    Parameters: none.
    Returns: nonsecret state-directory environment overrides for the engine.
    """
    print("parameters=none", file=sys.stderr)
    result = {"CODEX_AGENT_TRACKER_STATE_DIR": str(STATE_DIR)}
    print(result, file=sys.stderr)
    return result


def speech_engine_args(args: list[str]) -> list[str]:
    """Format the spoken text in an engine invocation.

    Parameters: args - engine subcommand and arguments.
    Returns: engine arguments with numeric dots spelled out in model names or voice text.
    """
    print(f"args={args}", file=sys.stderr)
    speech_option = {"announce": "--model-name", "voice": "--text"}.get(args[0]) if args else None
    result = list(args)
    if speech_option:
        index = 1
        while index < len(args) - 1:
            if args[index] == "--no-play":
                index += 1
                continue
            if args[index] == speech_option:
                result[index + 1] = pronounce_decimal_points(args[index + 1])
            index += 2
    print(result, file=sys.stderr)
    return result


def run_agent_tts(
    args: list[str],
    *,
    inherit_output: bool = False,
    announce_workspace: bool = True,
) -> int:
    """Run the `agent-tts` engine synchronously, degrading gracefully.

    Parameters: args - engine command arguments; inherit_output - allow engine output for settings commands;
        announce_workspace - retain the configured workspace suffix when true, suppress it for this call when false.
    Returns: engine exit code, or 0 when the optional engine is absent or cannot launch.
    """
    print(
        f"args={args} inherit_output={inherit_output} "
        f"announce_workspace={announce_workspace}",
        file=sys.stderr,
    )
    if not agent_tts_available():
        append_log("agent-tts not installed; skipping speech delegation")
        print(0, file=sys.stderr)
        return 0
    streams = {} if inherit_output else {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    try:
        result = subprocess.run(
            [agent_tts_bin(), *speech_engine_args(args)], check=False,
            env={
                **os.environ,
                **agent_tts_state_environment(),
                **({"ATTS_PLAYBACK_ALREADY_DEDUPED": "1"} if args[:1] == ["announce"] else {}),
                **({"ATTS_ANNOUNCE_WORKSPACE": "0"} if not announce_workspace else {}),
            },
            **streams,
        )
    except Exception as exc:
        append_log(f"agent-tts launch failed: {exc}")
        print(0, file=sys.stderr)
        return 0
    print(result.returncode, file=sys.stderr)
    return result.returncode


def spawn_agent_tts(args: list[str], *, terminal_pid: int | None = None,
                    announce_workspace: bool = True, playback_deduped: bool = False) -> None:
    """Detach speech, optionally using a tracked process's terminal context.

    Parameters: args - engine arguments; terminal_pid - optional agent process supplying desktop identity only;
        announce_workspace - retain configured suffix when true, suppress it for this call when false;
        playback_deduped - the tracker already claimed this event.
    Returns: None.
    """
    print(f"args={args} terminal_pid={terminal_pid} announce_workspace={announce_workspace} playback_deduped={playback_deduped}", file=sys.stderr)
    if not agent_tts_available():
        append_log("agent-tts not installed; skipping async speech delegation")
        print(None, file=sys.stderr)
        return
    env = {**os.environ, **agent_tts_state_environment()}
    if playback_deduped:
        env["ATTS_PLAYBACK_ALREADY_DEDUPED"] = "1"
    if not announce_workspace:
        env["ATTS_ANNOUNCE_WORKSPACE"] = "0"
    if terminal_pid is not None:
        for name in ("TMUX", "TMUX_PANE", "WINDOWID"):
            env.pop(name, None)
        terminal_env = read_environ(terminal_pid)
        for name in ("TMUX", "TMUX_PANE", "WINDOWID", "DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY"):
            if terminal_env.get(name):
                env[name] = terminal_env[name]
        if str(terminal_env.get("ATTS_SUPPRESS_ANNOUNCEMENTS") or "").lower() in TRUTHY:
            print(None, file=sys.stderr)
            return
        if not env.get("TMUX") and not env.get("WINDOWID"):
            # The engine treats a tmux context without a pane as unknown.
            env["TMUX"] = "unresolved"
        append_log(
            f"speech terminal context pid={terminal_pid} "
            f"pane={env.get('TMUX_PANE', '')} window={env.get('WINDOWID', '')}"
        )
    try:
        subprocess.Popen(
            [agent_tts_bin(), *speech_engine_args(args)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            env=env,
        )
    except Exception as exc:
        append_log(f"agent-tts async launch failed: {exc}")
    print(None, file=sys.stderr)
