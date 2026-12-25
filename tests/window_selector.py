"""Run the native window selector against a scripted xdotool."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from rust_tools import tool_path

FAKE_XDOTOOL = """#!/usr/bin/python3 -IS
import json, os, socket, sys
link = socket.socket(socket.AF_UNIX)
link.connect(os.environ["FAKE_XDOTOOL_SOCKET"])
link.sendall(json.dumps(sys.argv[1:]).encode() + b"\\n")
status, output = json.loads(link.makefile().readline())
sys.stdout.write(output)
sys.exit(status)
"""


def _serve(server, run, stop):
    """Answer each fake xdotool call with the test's own callable.

    Parameters: server - listening socket; run - test callable; stop - set when the selector has ended.
    Returns: None.
    """
    print(f"server={server} run={run} stop={stop}", file=sys.stderr)
    while not stop.is_set():
        try:
            link, _ = server.accept()
        except TimeoutError:
            continue
        with link, link.makefile() as lines:
            reply = run(["/usr/bin/xdotool", *json.loads(lines.readline())])
            link.sendall(json.dumps([reply.returncode, reply.stdout or ""]).encode() + b"\n")
    print(None, file=sys.stderr)


def main(args, which, run):
    """Run the selector like its shell wrapper does.

    Parameters: args - command arguments; which - returns None to hide xdotool; run - answers xdotool calls.
    Returns: the exit status; a usage error raises SystemExit.
    """
    print(f"args={args} which={which} run={run}", file=sys.stderr)
    program = tool_path("acc-focus-window")
    stop = threading.Event()
    with tempfile.TemporaryDirectory() as folder, socket.socket(socket.AF_UNIX) as server:
        root = Path(folder)
        (root / "bin").mkdir()
        if which("xdotool"):
            (root / "bin/xdotool").write_text(FAKE_XDOTOOL)
            (root / "bin/xdotool").chmod(0o755)
        server.bind(str(root / "link"))
        server.listen()
        server.settimeout(0.02)
        worker = threading.Thread(target=_serve, args=(server, run, stop))
        worker.start()
        try:
            result = subprocess.run(
                [program, *args], capture_output=True, text=True, timeout=30,
                env={**os.environ, "PATH": str(root / "bin"), "FAKE_XDOTOOL_SOCKET": str(root / "link")},
            )
        finally:
            stop.set()
            worker.join()
    print(result.stdout, end="")
    print(result.stderr, end="", file=sys.stderr)
    if result.returncode == 2:
        raise SystemExit(2)
    print(result.returncode, file=sys.stderr)
    return result.returncode
