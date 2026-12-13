"""Exercise the initial attachment sequence through a real pseudoterminal."""

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.mark.parametrize("colored", [False, True])
@pytest.mark.parametrize("prompt", ["/goal Inspect both\nimages", ""])
def test_antigravity_initial_paste_waits_for_each_attachment(tmp_path, prompt, colored):
    """Paste files individually, then submit text only when attachments are ready.

    Parameters: tmp_path - isolated fake native runtime and image files;
        prompt - initial prompt or empty text to leave the attached images as a draft;
        colored - emit terminal styling around the composer and media count.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} prompt={prompt!r} colored={colored}")
    script = shutil.which("script")
    if script is None:
        pytest.skip("util-linux script is needed for the PTY test")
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
if prompt:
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
    output_path = tmp_path / "terminal.log"
    env = dict(os.environ, PYTHONPATH=str(SCRIPTS), ACC_TEST_IMAGE_PROMPT=prompt,
               ACC_TEST_COLOR=str(int(colored)))
    with output_path.open("wb") as output:
        with subprocess.Popen(
            [script, "-qefc", shlex.join(bridge), "/dev/null"],
            stdin=subprocess.PIPE, stdout=output, stderr=subprocess.STDOUT, env=env,
        ) as process:
            try:
                status = process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                raise
    output = output_path.read_bytes()
    assert status == 0, output
    assert b"native media verified" in output
    print(None)
