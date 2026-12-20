"""codex-agent-tracker — runtime session capture, title and kitty description commands.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import select
import termios
import tty
import time
from pathlib import Path




def cmd_capture_runtime_session_id(args) -> int:
    """Poll for a new upstream runtime session id and persist it to the registry."""
    tmux_name = str(args.tmux_name or current_tmux_session_name() or "").strip()
    if not tmux_name:
        return 1
    entry = get_session_by_tmux_name(tmux_name)
    if not entry:
        return 1
    attempts = max(1, int(args.attempts))
    interval = max(0.5, float(args.interval))
    for _ in range(attempts):
        candidate = lookup_runtime_session_id(
            str(entry.get("kind") or args.kind or ""),
            str(entry.get("project_path") or args.project or ""),
            dict(entry.get("launch_env") or {}),
            entry=entry,
        )
        if persist_runtime_session_id_for_entry(
            entry,
            candidate,
            validator=runtime_session_id_exists,
        ):
            return 0
        time.sleep(interval)
        refreshed = get_session_by_tmux_name(tmux_name)
        if refreshed:
            entry = refreshed
    append_log(
        f"runtime session id capture timed out tmux={tmux_name} "
        f"kind={entry.get('kind') or args.kind or ''}"
    )
    return 1


def set_terminal_prompt_title(
    prompt: str,
    max_length: int = 255,
    kitty_window_id: str | None = None,
    terminal_device: str | None = None,
) -> None:
    """Set and, in Kitty, lock the window title to the user-supplied prompt."""
    target_kitty_window = kitty_window_id or os.environ.get("KITTY_WINDOW_ID", "")
    if not prompt or (not target_kitty_window and not terminal_device and not sys.stdout.isatty()) or os.environ.get("TERM") == "dumb":
        return
    title = " ".join(prompt.split())
    title = "".join(char for char in title if char.isprintable())
    if not title:
        return
    if len(title) > max_length:
        title = f"{title[:max_length - 3].rstrip()}..."
    if target_kitty_window and shutil.which("kitty"):
        commands = [
            [
                "kitty",
                "@",
                "set-tab-title",
                "--match",
                f"window_id:{target_kitty_window}",
                title,
            ],
            [
                "kitty",
                "@",
                "set-window-title",
                "--match",
                f"id:{target_kitty_window}",
                title,
            ],
        ]
        results = []
        try:
            for command in commands:
                results.append(
                    subprocess.run(
                        command,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        check=False,
                        timeout=1,
                    )
                )
        except subprocess.TimeoutExpired:
            append_log(f"kitty title command timed out window_id={target_kitty_window}")
        if len(results) == len(commands) and all(result.returncode == 0 for result in results):
            return
    title_sequence = f"\033]2;{title}\007"
    if terminal_device:
        try:
            with Path(terminal_device).open("w", encoding="utf-8") as terminal:
                terminal.write(title_sequence)
                terminal.flush()
            return
        except OSError as exc:
            append_log(f"terminal title write failed device={terminal_device} error={exc}")
    if sys.stdout.isatty():
        sys.stdout.write(title_sequence)
        sys.stdout.flush()


def parse_kitty_description_reply(stdout: str) -> dict[str, str]:
    """Decode the standalone title helper's machine reply.

    Parameters: stdout - complete helper reply.
    Returns: normalized status, label, title, detail and category fields.
    """
    print(f"stdout={stdout}", file=sys.stderr)
    payload = json.loads(stdout or "{}")
    if not isinstance(payload, dict):
        raise ValueError("non-object title reply")
    result = {key: str(payload.get(key) or "") for key in ("status", "label", "title", "detail", "category")}
    print(result, file=sys.stderr)
    return result


def kitty_description_rate_limited(payload: dict[str, str]) -> bool:
    """Classify explicit throttles from either supported helper version.

    Parameters: payload - parsed title helper reply.
    Returns: whether the provider explicitly reported a retryable rate limit.
    """
    print(f"payload={payload}", file=sys.stderr)
    result = payload["status"] == STATUS_RATE_LIMITED or (
        payload["status"] == "error"
        and re.match(r"HTTP 429\b", payload["detail"]) is not None
    )
    print(result, file=sys.stderr)
    return result


def kitty_description_executable() -> str | None:
    """Find the enabled standalone title helper.

    Parameters: none.
    Returns: the executable path, or None when disabled or unavailable.
    """
    print("parameters=none", file=sys.stderr)
    enabled = os.environ.get("AGENT_COMMAND_CENTER_USE_EXTERNAL_KITTY_DESCRIPTION", "1")
    result = None if enabled.strip().lower() in {"0", "false", "no", "off"} else shutil.which(
        "kitty-terminal-description"
    )
    print(result, file=sys.stderr)
    return result


def external_kitty_description(prompt: str, project_path: str = "") -> dict[str, str] | None:
    """Ask the standalone title helper when OpenRouter is configured, retrying an explicit throttle once.

    Parameters: prompt - task text; project_path - launch project for title context.
    Returns: parsed helper metadata, or None when OpenRouter is unconfigured or the helper is unavailable/invalid.
    """
    print(f"prompt={prompt} project_path={project_path}", file=sys.stderr)
    command = kitty_description_executable()
    if not command:
        print(None, file=sys.stderr)
        return None
    configured, child_env = openrouter_subprocess_env()
    if not configured:
        print(None, file=sys.stderr)
        return None
    for attempt in range(2):
        try:
            result = subprocess.run(
                [command, "describe", "--prompt", prompt, "--project-path", project_path, "--json"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=15,
                check=False,
                env=child_env,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            append_log(f"kitty description external failed: {exc}")
            print(None, file=sys.stderr)
            return None
        if result.returncode != 0:
            append_log(f"kitty description external rc={result.returncode}")
            print(None, file=sys.stderr)
            return None
        try:
            payload = parse_kitty_description_reply(result.stdout)
        except (TypeError, ValueError) as exc:
            append_log(f"kitty description external bad json: {exc}")
            print(None, file=sys.stderr)
            return None
        if attempt == 0 and kitty_description_rate_limited(payload):
            append_log("kitty description rate limited; retrying once")
            time.sleep(1)
            continue
        print(payload, file=sys.stderr)
        return payload


def read_pending_tty_paste(timeout: float = 0.08, max_bytes: int = 262144) -> str:
    """Read text already buffered by the terminal."""
    if not sys.stdin.isatty():
        return ""
    fd = sys.stdin.fileno()
    try:
        old_attrs = termios.tcgetattr(fd)
    except Exception:
        return ""
    chunks: list[str] = []
    remaining = max_bytes
    try:
        tty.setcbreak(fd)
        while remaining > 0:
            readable, _, _ = select.select([fd], [], [], timeout)
            if not readable:
                break
            data = os.read(fd, min(4096, remaining))
            if not data:
                break
            remaining -= len(data)
            chunks.append(data.decode("utf-8", "replace"))
    except Exception:
        return ""
    finally:
        try:
            termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)
        except Exception:
            pass
    return "".join(chunks)


def prompt_from_args_or_stdin(parts: list[str], allow_empty: bool = False) -> str:
    """Resolve a prompt from arguments, buffered input, or stdin.

    When ``allow_empty`` is set (e.g. bare commit-mode aliases like ``cac``),
    an absent prompt returns "" immediately instead of blocking on stdin, so
    the caller can run with no user instructions.
    """
    if parts:
        prompt = " ".join(parts)
        paste_tail = read_pending_tty_paste()
        if paste_tail:
            prompt = f"{prompt}\n{paste_tail}"
        return prompt.strip()
    if allow_empty:
        return ""
    if not sys.stdin.isatty():
        print("Error: no prompt provided and stdin is not a terminal. "
              "Pass the prompt as an argument.", file=sys.stderr)
        return ""
    return sys.stdin.read().strip()


def clipboard_command() -> list[str] | None:
    """Return the available Linux clipboard command for the current session.

    Wayland sessions prefer ``wl-copy``; X11 sessions prefer ``xclip`` and
    then ``xsel``. The final fallback in either case keeps the helper usable
    when a desktop exposes a clipboard backend different from its session
    variable.
    """
    if os.environ.get("WAYLAND_DISPLAY"):
        candidates = (
            ("wl-copy",),
            ("xclip", "-selection", "clipboard"),
            ("xsel", "--clipboard", "--input"),
        )
    else:
        candidates = (
            ("xclip", "-selection", "clipboard"),
            ("xsel", "--clipboard", "--input"),
            ("wl-copy",),
        )
    for candidate in candidates:
        executable = shutil.which(candidate[0])
        if executable:
            return [executable, *candidate[1:]]
    return None


def copy_prompt_to_clipboard(prompt: str) -> bool:
    """Copy one prompt to the desktop clipboard without exposing its contents.

    Args:
        prompt: The final prompt text, including any requested ``/goal`` prefix.

    Returns:
        ``True`` when the selected clipboard backend accepts the text.
    """
    command = clipboard_command()
    if command is None:
        append_log("clipboard copy unavailable: no supported clipboard command")
        print(
            "cap: clipboard command not found; install xclip, xsel, or wl-clipboard.",
            file=sys.stderr,
        )
        return False
    try:
        result = subprocess.run(
            command,
            input=prompt,
            text=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        append_log(f"clipboard copy failed command={command[0]} error={exc}")
        print("cap: failed to copy the prompt to the clipboard.", file=sys.stderr)
        return False
    if result.returncode != 0:
        append_log(f"clipboard copy failed command={command[0]} rc={result.returncode}")
        print("cap: failed to copy the prompt to the clipboard.", file=sys.stderr)
        return False
    return True


def notify_prompt_copied() -> bool:
    """Show the desktop confirmation for a successful prompt copy."""
    command = shutil.which("notify-send")
    if not command:
        append_log("clipboard notification unavailable: notify-send not found")
        print("cap: prompt copied, but notify-send is not installed.", file=sys.stderr)
        return False
    try:
        result = subprocess.run(
            [
                command,
                "--app-name=Agent Command Center",
                "Prompt copied",
                "The prompt has been copied to the clipboard.",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        append_log(f"clipboard notification failed error={exc}")
        return False
    if result.returncode != 0:
        append_log(f"clipboard notification failed rc={result.returncode}")
        return False
    return True
