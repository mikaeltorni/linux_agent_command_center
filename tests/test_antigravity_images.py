"""Exercise Antigravity initial image and /goal submission through a real PTY."""

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _run_in_pty(tmp_path: Path, bridge: list[str], env: dict[str, str], timeout: float = 10) -> tuple[int, bytes]:
    """Run an Antigravity bridge command inside a real pseudoterminal.

    Parameters: tmp_path - test directory for terminal output capture;
        bridge - python command line invoking the bridge; env - child environment;
        timeout - maximum seconds to wait for exit.
    Returns: tuple of process exit status and captured terminal bytes.
    """
    print(f"tmp_path={tmp_path} bridge={bridge} env=<private> timeout={timeout}")
    script = shutil.which("script")
    if script is None:
        pytest.skip("util-linux script is needed for the PTY test")
    output_path = tmp_path / "terminal.log"
    with output_path.open("wb") as output:
        with subprocess.Popen(
            [script, "-qefc", shlex.join(bridge), "/dev/null"],
            stdin=subprocess.PIPE, stdout=output, stderr=subprocess.STDOUT, env=env,
        ) as process:
            try:
                status = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                raise
    result = (status, output_path.read_bytes())
    print(f"status={status} output_bytes={len(result[1])}")
    return result


@pytest.mark.parametrize("colored", [False, True])
@pytest.mark.parametrize("prompt", ["/goal Inspect both\nimages", "Inspect both\nimages", ""])
def test_antigravity_initial_paste_waits_for_each_attachment(tmp_path, prompt, colored):
    """Paste files individually, wait for /goal readiness when needed, then submit text.

    Parameters: tmp_path - isolated fake native runtime and image files;
        prompt - initial goal prompt, plain prompt, or empty draft;
        colored - emit terminal styling around the composer and media count.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} prompt={prompt!r} colored={colored}")
    first = tmp_path / "space and ' quote.png"
    second = tmp_path / "second.jpg"
    first.write_bytes(b"first image")
    second.write_bytes(b"second image")
    native = tmp_path / "antigravity"
    native.write_text(r"""#!/usr/bin/env python3
import os
import select
import sys
import tty
from pathlib import Path

assert sys.argv[1:] == ["--model", "test-model"]
tty.setraw(0)
os.write(1, b"Confirm workspace trust?\r\n")
assert not select.select([0], [], [], 0.1)[0], "pasted before composer was ready"
colored = os.environ["ACC_TEST_COLOR"] == "1"
if colored:
    os.write(1, b"> \r\n\x1b[38;2;154;160;166m? for shortcuts\x1b[39m\r\n")
else:
    os.write(1, b"> \r\n? for shortcuts\r\n")
assert select.select([0], [], [], 2)[0], "no image after composer appeared"
for count, expected in enumerate((b"first image", b"second image"), 1):
    received = b""
    while not received.endswith(b"\x1b[201~"):
        received += os.read(0, 4096)
    assert received.startswith(b"\x1b[200~"), received
    path = Path(os.fsdecode(received[6:-6]))
    assert path.read_bytes() == expected
    assert not select.select([0], [], [], 0.1)[0], "advanced before attachment acknowledgment"
    label = f"\x1b[38;5;146m{count}\x1b[m" if colored else str(count)
    os.write(1, f"{label} media attached".encode())

prompt = os.environ["ACC_TEST_IMAGE_PROMPT"].encode()
if prompt.startswith(b"/goal "):
    typed = b""
    while len(typed) < 5:
        typed += os.read(0, 4096)
    assert typed == b"/goal", typed
    os.write(1, b"/goal No matches\r\n")
    probe = b""
    while len(probe) < 2:
        probe += os.read(0, 4096)
    assert probe == b"\x7fl", probe
    os.write(1, b"/goal goal Run until the specified goal is completely finished.\r\n")
    received = b""
    while not received.endswith(b"\r"):
        received += os.read(0, 4096)
    assert received == b" \x1b[200~" + prompt[6:] + b"\x1b[201~\r", received
elif prompt:
    received = b""
    while not received.endswith(b"\r"):
        received += os.read(0, 4096)
    assert received == b"\x1b[200~" + prompt + b"\x1b[201~\r", received
else:
    assert not select.select([0], [], [], 0.1)[0], "submitted an image-only draft"
print("native media verified")
""")
    native.chmod(0o700)
    bridge = [
        sys.executable,
        "-c",
        "import os, sys; from antigravity_images import run_with_initial_images; "
        "sys.exit(run_with_initial_images(sys.argv[1:], os.environ.copy()))",
        str(native),
        "--acc-initial-images=" + json.dumps([str(first), str(second)]),
        "--model", "test-model", "-i", prompt,
    ]
    env = dict(os.environ, PYTHONPATH=str(SCRIPTS), ACC_TEST_IMAGE_PROMPT=prompt,
               ACC_TEST_COLOR=str(int(colored)))
    status, output = _run_in_pty(tmp_path, bridge, env)
    assert status == 0, output
    assert b"native media verified" in output
    print(None)


def test_antigravity_initial_goal_without_images_waits_for_slash_command(tmp_path):
    """Submit a text-only /goal launch through the TUI after /goal registers.

    Parameters: tmp_path - isolated fake native runtime directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    native = tmp_path / "antigravity"
    native.write_text(r"""#!/usr/bin/env python3
import os
import select
import sys
import tty

assert sys.argv[1:] == ["--model", "test-model"], sys.argv
tty.setraw(0)
os.write(1, b"> \r\n? for shortcuts\r\n")
assert select.select([0], [], [], 2)[0], "no /goal probe after composer appeared"
typed = b""
while len(typed) < 5:
    typed += os.read(0, 4096)
assert typed == b"/goal", typed
os.write(1, b"/goal No matches\r\n")
probe = b""
while len(probe) < 2:
    probe += os.read(0, 4096)
assert probe == b"\x7fl", probe
os.write(1, b"/goal goal Run until the specified goal is completely finished.\r\n")
received = b""
while not received.endswith(b"\r"):
    received += os.read(0, 4096)
assert received == b" \x1b[200~Fix the bug\nnow\x1b[201~\r", received
print("native goal verified")
""")
    native.chmod(0o700)
    bridge = [
        sys.executable,
        "-c",
        "import os, sys; from antigravity_images import run_with_initial_images; "
        "sys.exit(run_with_initial_images(sys.argv[1:], os.environ.copy()))",
        str(native),
        "--model", "test-model", "-i", "/goal Fix the bug\nnow",
    ]
    env = dict(os.environ, PYTHONPATH=str(SCRIPTS))
    status, output = _run_in_pty(tmp_path, bridge, env)
    assert status == 0, output
    assert b"native goal verified" in output
    print(None)


def test_antigravity_initial_goal_timeout_still_submits(tmp_path):
    """Submit the remaining prompt body if /goal readiness text never appears.

    Parameters: tmp_path - isolated fake native runtime directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    native = tmp_path / "antigravity"
    native.write_text(r"""#!/usr/bin/env python3
import os
import select
import sys
import tty

assert sys.argv[1:] == ["--model", "test-model"], sys.argv
tty.setraw(0)
os.write(1, b"> \r\n? for shortcuts\r\n")
received = b""
while not received.endswith(b"\r"):
    assert select.select([0], [], [], 3)[0], f"timed out waiting for submit; got {received!r}"
    received += os.read(0, 4096)
assert received.startswith(b"/goal"), received
assert received.endswith(b" \x1b[200~Fallback body\x1b[201~\r"), received
print("native timeout fallback verified")
""")
    native.chmod(0o700)
    bridge = [
        sys.executable,
        "-c",
        "import os, sys, antigravity_images; "
        "antigravity_images.GOAL_READY_TIMEOUT = 0.4; "
        "antigravity_images.GOAL_PROBE_INTERVAL = 0.15; "
        "sys.exit(antigravity_images.run_with_initial_images(sys.argv[1:], os.environ.copy()))",
        str(native),
        "--model", "test-model", "-i", "/goal Fallback body",
    ]
    env = dict(os.environ, PYTHONPATH=str(SCRIPTS))
    status, output = _run_in_pty(tmp_path, bridge, env)
    assert status == 0, output
    assert b"native timeout fallback verified" in output
    print(None)


@pytest.mark.parametrize("command,expected", [
    (["antigravity-acc", "--acc-initial-images=[\"/a.png\"]", "--model", "m", "-i", "hi"], True),
    (["antigravity-acc", "--model", "m", "-i", "/goal fix it"], True),
    (["antigravity-acc", "--model", "m", "-i", "/goal"], True),
    (["antigravity-acc", "--model", "m", "--prompt-interactive", "  /goal fix it"], True),
    (["antigravity-acc", "--model", "m", "-i", "plain prompt"], False),
    (["antigravity-acc", "--model", "m", "--conversation", "abc"], False),
    (["antigravity-acc", "--model", "m"], False),
])
def test_needs_antigravity_initial_submit(command, expected):
    """Detect Antigravity commands that require PTY initial submission.

    Parameters: command - candidate Antigravity wrapper argv; expected - whether PTY submit is needed.
    Returns: None.
    """
    print(f"command={command} expected={expected}")
    sys.path.insert(0, str(SCRIPTS))
    from antigravity_images import needs_antigravity_initial_submit

    assert needs_antigravity_initial_submit(command) is expected
    print(None)
