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
    print(None)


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
    print(None)


@pytest.mark.parametrize("path, name", [
    ("scripts/install_standalone.sh", "preinstall_agent_command_center_runtime"),
    ("lib/codex_agent_tracker.sh", "configure_codex_agent_tracker"),
])
@pytest.mark.parametrize("installed", [None, "old"])
def test_failed_library_build_keeps_the_installed_scripts(tmp_path, path, name, installed):
    """A failed library build stops the install before any script is replaced.

    Parameters: tmp_path - test directory; path - installer file; name - its install function;
        installed - content of the present installation, or None for a new one.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} path={path} name={name} installed={installed}")
    root = LIB.parent.parent
    function = root / path
    if path.startswith("scripts/"):
        # This file installs when it is sourced, so take only the function from it.
        source = function.read_text()
        start = source.index(f"{name}() {{")
        function = tmp_path / "function.sh"
        function.write_text(source[start:source.index("\n}\n", start) + 3])
    target = tmp_path / "home/.local/bin"
    names = ("codex-agent-tracker", "tracker_sessions.py", "libacc_tools.so")
    if installed is not None:
        target.mkdir(parents=True)
        for item in names:
            (target / item).write_text(installed)
    result = run_lib(
        tmp_path,
        f"SCRIPT_DIR={root}; ACC_TRACKER_LIB_DIR={root}/lib; ACC_TRACKER_COMMAND=codex-agent-tracker; "
        f"ACC_COMMAND=acc; source {function}; "
        "acc_env_notices() { printf 'parameters=none\\n0\\n' >&2; }; "
        "apt_install() { printf 'packages=%s\\n0\\n' \"$*\" >&2; }; "
        "ACC_TRACKER_SERVICE_NAME=test.service; ACC_STATE_DIR=$TARGET_HOME/state; "
        "install_codex_token_counter_dependency() { printf 'parameters=none\\n0\\n' >&2; }; "
        f"{name}",
        {"cargo": "exit 1"},
    )
    assert result.returncode == 1, result.stderr
    assert "Could not build libacc_tools.so" in result.stdout
    found = {item.name: item.read_text() for item in target.iterdir()} if target.exists() else {}
    assert found == ({} if installed is None else dict.fromkeys(names, installed))
    print(None)
