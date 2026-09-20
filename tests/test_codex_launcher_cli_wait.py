"""The generated `codex` launcher must survive an in-flight CLI swap.

linux_codex_claude_code_setup installs and auto-updates the Codex npm prefix by
swapping it atomically, but its two-rename fallback leaves a brief window where
`.../npm/bin/codex` does not resolve. The launcher used to exec that path bare,
so a launch landing in the window died with bash's "No such file or directory"
and exit 127 instead of simply waiting the moment out.
"""

from __future__ import annotations

import subprocess
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WRAPPER_LIB = ROOT / "lib" / "codex_wrapper.sh"
WAIT_LIB = ROOT / "lib" / "cli_wait.sh"


def _generate(home: Path, raw_codex: Path) -> subprocess.CompletedProcess[str]:
    """Generate the codex launcher into a throwaway HOME.

    Args:
        home: Fake TARGET_HOME to install under.
        raw_codex: Path the launcher should exec.

    Returns:
        The completed bash process.
    """
    harness = textwrap.dedent(
        f"""\
        set -uo pipefail
        TARGET_HOME={str(home)!r}
        run_as_target() {{ "$@"; }}
        msg() {{ printf '%s\\n' "$*"; }}
        source {str(WRAPPER_LIB)!r}
        install_tracking_codex_wrapper
        """
    )
    return subprocess.run(
        ["bash", "-c", harness], text=True, capture_output=True, check=False
    )


def _fake_prefix(home: Path) -> Path:
    """Create an executable stand-in for the raw Codex binary."""
    raw = home / ".local" / "share" / "linux_codex_claude_code_setup" / "npm" / "bin"
    raw.mkdir(parents=True)
    binary = raw / "codex"
    binary.write_text('#!/bin/sh\necho "raw codex $*"\n', encoding="utf-8")
    binary.chmod(0o755)
    return binary


def test_launcher_waits_for_the_binary_instead_of_exiting_127(tmp_path: Path) -> None:
    """A launch during the rename window pauses, then runs the new binary."""
    home = tmp_path / "home"
    (home / ".local" / "bin").mkdir(parents=True)
    binary = _fake_prefix(home)
    assert _generate(home, binary).returncode == 0

    launcher = home / ".local" / "bin" / "codex"
    # Simulate the swap window: the binary is absent when the launch starts and
    # reappears a moment later, exactly as the second rename completes.
    staged = tmp_path / "staged-codex"
    staged.write_bytes(binary.read_bytes())
    staged.chmod(0o755)
    binary.unlink()
    restore = tmp_path / "restore.sh"
    restore.write_text(
        f"#!/bin/sh\nsleep 0.5\ncp -p {str(staged)!r} {str(binary)!r}\n",
        encoding="utf-8",
    )
    restore.chmod(0o755)
    swapper = subprocess.Popen(["sh", str(restore)])
    try:
        result = subprocess.run(
            [str(launcher), "--version"],
            text=True,
            capture_output=True,
            check=False,
            timeout=30,
            env={
                "HOME": str(home),
                "PATH": "/usr/bin:/bin",
                "AGENT_COMMAND_CENTER_RAW_LAUNCH": "1",
            },
        )
    finally:
        swapper.wait()

    assert result.returncode == 0, result.stderr
    assert "raw codex" in result.stdout
    assert "waiting for a CLI update" in result.stderr


def test_launcher_reports_a_genuinely_missing_binary(tmp_path: Path) -> None:
    """A binary that never returns gets an actionable message, not exit 127."""
    home = tmp_path / "home"
    (home / ".local" / "bin").mkdir(parents=True)
    binary = _fake_prefix(home)
    assert _generate(home, binary).returncode == 0
    binary.unlink()

    result = subprocess.run(
        [str(home / ".local" / "bin" / "codex")],
        text=True,
        capture_output=True,
        check=False,
        timeout=60,
        env={
            "HOME": str(home),
            "PATH": "/usr/bin:/bin",
            "AGENT_COMMAND_CENTER_RAW_LAUNCH": "1",
        },
    )

    assert result.returncode == 127
    assert "CLI binary not found" in result.stderr
    assert "Agent Command Center installer" in result.stderr
    assert "No such file or directory" not in result.stderr


def test_generation_pulls_in_the_guard_without_install_ordering(tmp_path: Path) -> None:
    """Sourcing codex_wrapper.sh alone must still embed the guard body.

    `$(declare -f acc_wait_for_cli)` silently expands to an empty string when
    the guard was never defined, producing a launcher that dies with
    "acc_wait_for_cli: command not found" on every run.
    """
    home = tmp_path / "home"
    (home / ".local" / "bin").mkdir(parents=True)
    _fake_prefix(home)
    assert _generate(home, home).returncode == 0

    body = (home / ".local" / "bin" / "codex").read_text(encoding="utf-8")
    assert "acc_wait_for_cli ()" in body or "acc_wait_for_cli()" in body
    assert "waiting for a CLI update to finish" in body


def test_require_cli_wait_guard_rejects_a_missing_guard() -> None:
    """The install-time check converts a missing guard into a loud failure."""
    result = subprocess.run(
        [
            "bash",
            "-c",
            f"source {str(WAIT_LIB)!r}; unset -f acc_wait_for_cli; "
            "require_cli_wait_guard && echo UNEXPECTED",
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert "cli_wait.sh must be sourced" in result.stderr
    assert "UNEXPECTED" not in result.stdout


def test_codex_launcher_preserves_full_history_and_argument_boundaries(tmp_path: Path) -> None:
    """Every numbered account shares uncapped replay, including resume and fork."""
    home = tmp_path / "home with spaces"
    (home / ".local/bin").mkdir(parents=True)
    binary = _fake_prefix(home)
    binary.write_text('#!/bin/sh\nprintf "%s\\0" "$@"\n', encoding="utf-8")
    assert _generate(home, binary).returncode == 0
    defaults = ["-c", "tui.terminal_resize_reflow_max_rows=2147483647"]
    cases = [
        [],
        ["a prompt with spaces and $literal characters"],
        ["resume", "thread-id", "follow up with spaces"],
        ["fork", "--last"],
        ["--model", "selected-model", "-c", 'model_reasoning_effort="high"', "prompt"],
        ["--", "--help is prompt text"],
    ]
    for launcher in ["codex", *(f"codex{i}" for i in range(1, 10))]:
        for args in cases:
            result = subprocess.run(
                [str(home / ".local/bin" / launcher), *args],
                env={"HOME": str(home), "PATH": "/usr/bin:/bin", "AGENT_COMMAND_CENTER_RAW_LAUNCH": "1"},
                capture_output=True, check=False,
            )
            assert result.returncode == 0, result.stderr
            assert result.stdout.decode().rstrip("\0").split("\0") == defaults + args
