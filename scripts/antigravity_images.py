"""Submit initial images and /goal prompts through Antigravity's interactive TUI."""

import errno
import json
import os
import pty
import re
import select
import subprocess
import sys
import tempfile
import termios
import time
import tty
from pathlib import Path

INITIAL_IMAGES_OPTION = "--acc-initial-images="
INTERACTIVE_PROMPT_FLAGS = ("-i", "--prompt-interactive")
# Antigravity colors the footer and attachment count on capable terminals.
TERMINAL_STYLE = re.compile(rb"\x1b\[[0-9;:]*m")
COMPOSER_HINT = re.compile(rb"(?:^|[\r\n])\? for shortcuts\b")
MEDIA_COUNT = re.compile(rb"\b(\d+) media attached\b")
GOAL_COMMAND = b"/goal"
GOAL_READY_HINT = re.compile(rb"Run until the specified goal\b")
GOAL_PROBE_KEYS = b"\x7fl"
GOAL_PROBE_INTERVAL = 0.25
GOAL_READY_TIMEOUT = 6.0
PASTE_START = b"\x1b[200~"
PASTE_END = b"\x1b[201~"
ATTACH_TIMEOUT = 10


def _split_initial_command(command: list[str]) -> tuple[list[str], list[str], str]:
    """Separate ACC initial images and interactive prompt flags from native argv.

    Parameters: command - Antigravity wrapper argv.
    Returns: tuple of (native argv without startup flags, image paths, initial prompt text).
    """
    print(f"command_len={len(command)}", file=sys.stderr)
    native: list[str] = []
    paths: list[str] = []
    prompt = ""
    index = 0
    while index < len(command):
        arg = command[index]
        if arg.startswith(INITIAL_IMAGES_OPTION):
            paths = json.loads(arg.removeprefix(INITIAL_IMAGES_OPTION))
            index += 1
        elif arg in INTERACTIVE_PROMPT_FLAGS and index + 1 < len(command):
            prompt = command[index + 1]
            index += 2
        else:
            native.append(arg)
            index += 1
    result = (native, paths, prompt)
    print(f"native_len={len(native)} image_count={len(paths)} has_prompt={bool(prompt)}", file=sys.stderr)
    return result


def _split_goal_prompt(prompt: bytes) -> tuple[bool, bytes]:
    """Check whether an initial prompt invokes Antigravity's /goal slash command.

    Parameters: prompt - normalized UTF-8 prompt bytes.
    Returns: tuple of (is_goal_prompt, remaining_body_bytes).
    """
    print(f"prompt_len={len(prompt)}", file=sys.stderr)
    stripped = prompt.lstrip()
    if stripped == GOAL_COMMAND:
        result = (True, b"")
    elif stripped.startswith(GOAL_COMMAND + b" ") or stripped.startswith(GOAL_COMMAND + b"\n"):
        result = (True, stripped[len(GOAL_COMMAND) + 1:])
    else:
        result = (False, prompt)
    print(f"is_goal={result[0]} body_len={len(result[1])}", file=sys.stderr)
    return result


def needs_antigravity_initial_submit(command: list[str]) -> bool:
    """Return whether an Antigravity launch requires interactive PTY submission.

    Launches with initial images or a ``/goal`` initial prompt must wait for the
    TUI composer (and async ``/goal`` slash-command registration) before submitting.

    Parameters: command - candidate Antigravity wrapper argv.
    Returns: True when the launch should run through the PTY initial-submit relay.
    """
    print(f"command_len={len(command)}", file=sys.stderr)
    _, paths, prompt = _split_initial_command(command)
    is_goal, _ = _split_goal_prompt(prompt.replace("\r\n", "\n").replace("\r", "\n").encode())
    result = bool(paths) or is_goal
    print(result, file=sys.stderr)
    return result


def _goal_submit_bytes(goal_body: bytes) -> bytes:
    """Build the terminal payload that submits a ready /goal prompt.

    Parameters: goal_body - UTF-8 prompt body following ``/goal``, or empty bytes.
    Returns: bytes to write after ``/goal`` is already in the composer.
    """
    print(f"goal_body_len={len(goal_body)}", file=sys.stderr)
    result = (b" " + PASTE_START + goal_body + PASTE_END + b"\r") if goal_body else b"\r"
    print(f"payload_len={len(result)}", file=sys.stderr)
    return result


def _relay(master: int, terminal: int, files: list[bytes], prompt: bytes) -> None:
    """Relay a native TUI, attaching images and waiting for /goal readiness before submit.

    Parameters: master - PTY master; terminal - parent TTY; files - safe paths
        to paste; prompt - UTF-8 prompt to submit after attachments and /goal are ready.
    Returns: None.
    """
    print(f"master={master} terminal={terminal} file_count={len(files)} prompt_len={len(prompt)}", file=sys.stderr)
    settings = termios.tcgetattr(terminal)
    window_size = termios.tcgetwinsize(terminal)
    termios.tcsetwinsize(master, window_size)
    screen = b""
    sent = 0
    deadline = None
    is_goal, goal_body = _split_goal_prompt(prompt)
    waiting_goal = False
    goal_deadline = None
    next_goal_probe = None
    pending = True
    try:
        tty.setraw(terminal)
        with os.fdopen(os.dup(master), "wb") as to_native, os.fdopen(os.dup(terminal), "wb") as to_terminal:
            while True:
                ready, _, _ = select.select([terminal, master], [], [], 0.1)
                new_size = termios.tcgetwinsize(terminal)
                if new_size != window_size:
                    termios.tcsetwinsize(master, new_size)
                    window_size = new_size
                if terminal in ready:
                    data = os.read(terminal, 4096)
                    if not data:
                        break
                    # Terminal-query replies begin with ESC. A user editing the initial
                    # composer during attachment or /goal probing takes over submission.
                    if (deadline is not None or waiting_goal) and (not data.startswith(b"\x1b") or PASTE_START in data):
                        pending = False
                        waiting_goal = False
                        deadline = None
                        goal_deadline = None
                        next_goal_probe = None
                    to_native.write(data)
                    to_native.flush()
                if master in ready:
                    try:
                        data = os.read(master, 65536)
                    except OSError as exc:
                        if exc.errno != errno.EIO:
                            raise
                        break
                    if not data:
                        break
                    to_terminal.write(data)
                    to_terminal.flush()
                    if pending:
                        screen = (screen + data)[-65536:]
                        visible = TERMINAL_STYLE.sub(b"", screen)
                        if waiting_goal:
                            if GOAL_READY_HINT.search(visible):
                                to_native.write(_goal_submit_bytes(goal_body))
                                to_native.flush()
                                waiting_goal = False
                                pending = False
                                goal_deadline = None
                                next_goal_probe = None
                        else:
                            count = MEDIA_COUNT.findall(visible)
                            composer_ready = sent == 0 and COMPOSER_HINT.search(visible)
                            image_attached = sent > 0 and count and int(count[-1]) == sent
                            if composer_ready or image_attached:
                                if sent < len(files):
                                    to_native.write(PASTE_START + files[sent] + PASTE_END)
                                    to_native.flush()
                                    sent += 1
                                    deadline = time.monotonic() + ATTACH_TIMEOUT
                                    screen = b""
                                elif is_goal:
                                    to_native.write(GOAL_COMMAND)
                                    to_native.flush()
                                    waiting_goal = True
                                    deadline = None
                                    now = time.monotonic()
                                    goal_deadline = now + GOAL_READY_TIMEOUT
                                    next_goal_probe = now + GOAL_PROBE_INTERVAL
                                    screen = b""
                                else:
                                    if prompt:
                                        to_native.write(PASTE_START + prompt + PASTE_END + b"\r")
                                        to_native.flush()
                                    pending = False
                                    deadline = None
                now = time.monotonic()
                if waiting_goal and goal_deadline is not None and now >= goal_deadline:
                    to_native.write(_goal_submit_bytes(goal_body))
                    to_native.flush()
                    waiting_goal = False
                    pending = False
                    goal_deadline = None
                    next_goal_probe = None
                elif waiting_goal and next_goal_probe is not None and now >= next_goal_probe:
                    to_native.write(GOAL_PROBE_KEYS)
                    to_native.flush()
                    next_goal_probe = now + GOAL_PROBE_INTERVAL
                if deadline is not None and now >= deadline:
                    to_terminal.write(
                        b"\r\nACC could not confirm all Antigravity image attachments. "
                        b"Paste the images manually.\r\n"
                    )
                    to_terminal.flush()
                    pending = False
                    deadline = None
    finally:
        termios.tcsetattr(terminal, termios.TCSANOW, settings)
    print(None, file=sys.stderr)


def run_with_initial_images(command: list[str], env: dict[str, str]) -> int:
    """Start Antigravity and submit initial images and/or a /goal prompt via its TUI.

    Parameters: command - wrapper argv with optional ACC image paths and initial prompt;
        env - prepared child environment.
    Returns: native process exit status or an ACC launcher error.
    """
    print(f"command_len={len(command)} env={object.__repr__(env)}", file=sys.stderr)
    native, paths, prompt_text = _split_initial_command(command)
    prompt = prompt_text.replace("\r\n", "\n").replace("\r", "\n").encode()
    if re.search(rb"[\x00-\x08\x0b-\x1f\x7f]", prompt):
        print("aa: the initial prompt contains terminal control characters.", file=sys.stderr)
        print(2, file=sys.stderr)
        return 2
    try:
        # Even with redirected stdin/stdout, use the same terminal the native
        # TUI uses. Wrapped launches have their own controlling pane terminal.
        terminal = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    except OSError:
        if paths:
            print("aa: launching Antigravity with images requires an interactive terminal.", file=sys.stderr)
            print(2, file=sys.stderr)
            return 2
        fallback = subprocess.run(command, env=env, check=False)
        result = fallback.returncode if fallback.returncode >= 0 else 128 - fallback.returncode
        print(result, file=sys.stderr)
        return result

    try:
        with tempfile.TemporaryDirectory(prefix="acc-agy-images-", dir="/tmp") as directory:
            files = []
            for index, path in enumerate(map(Path, paths)):
                # Antigravity's drag-and-drop parser treats paths containing
                # whitespace as text. Use a private, simple alias for every file.
                suffix = re.match(r"\.[a-zA-Z0-9]+$", path.suffix)
                alias = Path(directory) / f"{index}{suffix[0] if suffix else ''}"
                alias.symlink_to(path)
                files.append(os.fsencode(alias))

            pid, master = pty.fork()
            if pid == 0:
                try:
                    os.execvpe(native[0], native, env)
                except OSError as exc:
                    print(f"aa: {exc}", file=sys.stderr)
                os._exit(127)
            try:
                _relay(master, terminal, files, prompt)
            finally:
                os.close(master)
                _, wait_status = os.waitpid(pid, 0)
    finally:
        os.close(terminal)
    status = os.waitstatus_to_exitcode(wait_status)
    result = status if status >= 0 else 128 - status
    print(result, file=sys.stderr)
    return result
