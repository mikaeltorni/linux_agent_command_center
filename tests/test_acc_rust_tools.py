"""Tests for building and installing the native tools (lib/acc_rust_tools.sh)."""

import os
import subprocess
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parent.parent / "lib" / "acc_rust_tools.sh"


def run_lib(tmp_path, command, tools):
    """Run one library call with fake programs and an empty home.

    Parameters: tmp_path - test directory; command - Bash to run; tools - fake program bodies by name.
    Returns: the finished process.
    """
    print(f"tmp_path={tmp_path} command={command} tools={sorted(tools)}")
    fake = tmp_path / "bin"
    fake.mkdir()
    for name, body in tools.items():
        (fake / name).write_text(f"#!/bin/bash\n{body}\n")
        (fake / name).chmod(0o755)
    script = f'msg() {{ echo "$*"; }}; run_as_target() {{ "$@"; }}; source {LIB}; ACC_RUST_TOOLS_DIR={tmp_path}/src; {command}'
    result = subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True, timeout=30,
        env={"PATH": f"{fake}:/usr/bin:/bin", "TARGET_HOME": str(tmp_path / "home"), "TMPDIR": str(tmp_path)},
    )
    print(result)
    return result


BUILD = 'while [[ "$1" != --target-dir ]]; do shift; done; mkdir -p "$2/release"; echo new > "$2/release/$4"'


@pytest.mark.parametrize("cargo, installed, code, content", [
    (BUILD, None, 0, "new\n"),
    (BUILD, "old", 0, "new\n"),
    ("exit 1", "old", 0, "old"),
    ("exit 1", None, 1, None),
])
def test_install_keeps_a_working_copy(tmp_path, cargo, installed, code, content):
    """A failed rebuild keeps the installed tool and fails only without one.

    Parameters: tmp_path - test directory; cargo - fake cargo body; installed - present tool; code - expected status; content - expected tool.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} cargo={cargo} installed={installed} code={code} content={content}")
    destination = tmp_path / "home" / "share" / "tool"
    if installed:
        destination.parent.mkdir(parents=True)
        destination.write_text(installed)
        destination.chmod(0o755)
    done = run_lib(tmp_path, f"acc_install_rust_tool tool {destination}", {"cargo": cargo})
    assert done.returncode == code, done.stderr
    assert (destination.read_text() if destination.exists() else None) == content
    if content == "new\n":
        assert os.access(destination, os.X_OK)


@pytest.mark.skipif(Path("/usr/bin/cargo").exists(), reason="a system cargo hides the bootstrap")
def test_tampered_toolchain_installer_never_runs(tmp_path):
    """A download with the wrong checksum is deleted and not executed.

    Parameters: tmp_path - test directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    curl = f'while [[ "$1" != -o ]]; do shift; done; printf "#!/bin/bash\\ntouch {tmp_path}/ran\\n" > "$2"'
    done = run_lib(tmp_path, "acc_ensure_cargo", {"curl": curl, "uname": "echo x86_64"})
    assert done.returncode == 1
    assert "SHA-256" in done.stdout
    assert not (tmp_path / "ran").exists()
    assert not list(tmp_path.glob("tmp.*"))
