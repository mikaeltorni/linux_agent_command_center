"""Submit initial images through Antigravity's interactive file-paste support."""

import errno
import json
import os
import pty
import re
import select
import sys
import tempfile
import termios
import time
import tty
from pathlib import Path

INITIAL_IMAGES_OPTION = "--acc-initial-images="
# Antigravity colors the footer and attachment count on capable terminals.
TERMINAL_STYLE = re.compile(rb"\x1b\[[0-9;:]*m")
COMPOSER_HINT = re.compile(rb"(?:^|[\r\n])\? for shortcuts\b")
MEDIA_COUNT = re.compile(rb"\b(\d+) media attached\b")
PASTE_START = b"\x1b[200~"
PASTE_END = b"\x1b[201~"
ATTACH_TIMEOUT = 10


def _relay(master: int, terminal: int, files: list[bytes], prompt: bytes) -> None:
    """Relay a native TUI and paste each image after the previous one attaches.

    Parameters: master - PTY master; terminal - parent TTY; files - safe paths
        to paste; prompt - UTF-8 prompt to submit after all files attach.
    Returns: None.
    """
    print(f"master={master} terminal={terminal} files={files} prompt={prompt!r}", file=sys.stderr)
    settings = termios.tcgetattr(terminal)
    window_size = termios.tcgetwinsize(terminal)
    termios.tcsetwinsize(master, window_size)
    screen = b""
    sent = 0
    deadline = None
    pending = True
    try:
        tty.setraw(terminal)
        with os.fdopen(os.dup(master), "wb") as to_native, os.fdopen(os.dup(terminal), "wb") as to_terminal:
            while True:
                ready, _, _ = select.select([terminal, master], [], [], 0.25)
                new_size = termios.tcgetwinsize(terminal)
                if new_size != window_size:
                    termios.tcsetwinsize(master, new_size)
                    window_size = new_size
                if terminal in ready:
                    data = os.read(terminal, 4096)
                    if not data:
                        break
                    # Terminal-query replies begin with ESC. A user editing the initial
                    # composer during the attachment sequence takes over submission.
                    if deadline is not None and (not data.startswith(b"\x1b") or PASTE_START in data):
                        pending = False
                        deadline = None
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
                            else:
                                if prompt:
                                    to_native.write(PASTE_START + prompt + PASTE_END + b"\r")
                                    to_native.flush()
                                pending = False
                                deadline = None
                if deadline is not None and time.monotonic() >= deadline:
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
    """Start Antigravity with images pending in its native first-turn composer.

    Parameters: command - wrapper argv with ACC image paths and initial prompt;
        env - prepared child environment.
    Returns: native process exit status or an ACC launcher error.
    """
    print(f"command={command} env={object.__repr__(env)}", file=sys.stderr)
    paths = json.loads(command[1].removeprefix(INITIAL_IMAGES_OPTION))
    native = [command[0], *command[2:-2]]
    prompt = command[-1].replace("\r\n", "\n").replace("\r", "\n").encode()
    if re.search(rb"[\x00-\x08\x0b-\x1f\x7f]", prompt):
        print("aa: the initial image prompt contains terminal control characters.", file=sys.stderr)
        print(2, file=sys.stderr)
        return 2
    try:
        # Even with redirected stdin/stdout, use the same terminal the native
        # TUI uses. Wrapped launches have their own controlling pane terminal.
        terminal = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    except OSError:
        print("aa: launching Antigravity with images requires an interactive terminal.", file=sys.stderr)
        print(2, file=sys.stderr)
        return 2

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
