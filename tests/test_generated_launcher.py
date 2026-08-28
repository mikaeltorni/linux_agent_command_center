"""Behavior tests for atomic, verified generated-launcher installation.

The launchers ACC generates shadow the real CLI on PATH, so an interrupted write
that leaves a truncated-but-executable file makes every invocation fail with
``Exec format error``. These tests pin the two halves of the guard: the installer
never publishes an unusable launcher, and the boot refresh rebuilds one that was
already corrupted.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Sources the helper with run_as_target/msg stubbed, the way the installer uses
# it. `$1` is the destination; the launcher body arrives on stdin.
_INSTALL_PROBE = (
    'set -uo pipefail; run_as_target() { "$@"; }; msg() { printf "%s\\n" "$*"; }; '
    f'source {str(ROOT / "lib" / "generated_launcher.sh")!r}; '
    'install_generated_launcher "$1"'
)


def _install(destination: Path, body: str) -> subprocess.CompletedProcess[str]:
    """Run install_generated_launcher with ``body`` on stdin.

    Args:
        destination: Launcher path to install to.
        body: Launcher content piped into the helper.

    Returns:
        The completed bash process, so callers can assert on status and output.
    """
    return subprocess.run(
        ["bash", "-c", _INSTALL_PROBE, "probe", str(destination)],
        input=body,
        text=True,
        capture_output=True,
        check=False,
    )


def test_installs_an_executable_launcher(tmp_path: Path) -> None:
    """A complete body lands executable at the destination."""
    destination = tmp_path / "bin" / "codex"

    result = _install(destination, "#!/usr/bin/env bash\nprintf 'ok\\n'\n")

    assert result.returncode == 0, result.stderr
    assert os.access(destination, os.X_OK)
    run = subprocess.run([str(destination)], text=True, capture_output=True, check=False)
    assert run.stdout == "ok\n"


def test_empty_body_leaves_the_previous_launcher_in_place(tmp_path: Path) -> None:
    """An interrupted write must never publish a zero-byte launcher.

    This is the regression: a truncated ~/.local/bin/codex still shadows the real
    binary on PATH and dies with `Exec format error` on every launch.
    """
    destination = tmp_path / "bin" / "codex"
    destination.parent.mkdir(parents=True)
    destination.write_text("#!/usr/bin/env bash\nprintf 'previous\\n'\n", encoding="utf-8")
    destination.chmod(0o755)

    result = _install(destination, "")

    assert result.returncode == 1
    assert "Refusing to install empty" in result.stdout
    assert destination.read_text(encoding="utf-8").endswith("printf 'previous\\n'\n")
    assert not list(destination.parent.glob("codex.acc-install.*"))


def test_malformed_body_leaves_the_previous_launcher_in_place(tmp_path: Path) -> None:
    """A body that is not valid shell is rejected before it replaces a working one."""
    destination = tmp_path / "bin" / "codex"
    destination.parent.mkdir(parents=True)
    destination.write_text("#!/usr/bin/env bash\nprintf 'previous\\n'\n", encoding="utf-8")
    destination.chmod(0o755)

    result = _install(destination, "#!/usr/bin/env bash\nif [ 1 = 1 ]; then\n")

    assert result.returncode == 1
    assert "Refusing to install malformed" in result.stdout
    assert destination.read_text(encoding="utf-8").endswith("printf 'previous\\n'\n")
    assert not list(destination.parent.glob("codex.acc-install.*"))


def test_replaces_a_plain_symlink_without_touching_the_raw_binary(tmp_path: Path) -> None:
    """Installing over the plain launcher replaces the symlink, not its target."""
    raw = tmp_path / "raw-codex"
    raw_body = "#!/usr/bin/env bash\nprintf 'raw\\n'\n"
    raw.write_text(raw_body, encoding="utf-8")
    raw.chmod(0o755)
    destination = tmp_path / "bin" / "codex"
    destination.parent.mkdir(parents=True)
    destination.symlink_to(raw)

    result = _install(destination, "#!/usr/bin/env bash\nprintf 'wrapper\\n'\n")

    assert result.returncode == 0, result.stderr
    assert not destination.is_symlink()
    assert raw.read_text(encoding="utf-8") == raw_body


def _detect(launcher: Path) -> int:
    """Return detect_broken_generated_launcher's exit status for ``launcher``.

    Args:
        launcher: Path handed to the detector.

    Returns:
        The shell exit status (0 when the launcher is broken).
    """
    return subprocess.run(
        [
            "bash",
            "-c",
            f'source {str(ROOT / "lib" / "lifecycle.sh")!r}; '
            'detect_broken_generated_launcher "$1"',
            "probe",
            str(launcher),
        ],
        capture_output=True,
        check=False,
    ).returncode


def test_detects_only_launchers_that_cannot_run(tmp_path: Path) -> None:
    """Empty and malformed launchers are broken; missing, symlink, and valid are not."""
    empty = tmp_path / "empty"
    empty.touch()
    malformed = tmp_path / "malformed"
    malformed.write_text("#!/usr/bin/env bash\nif [ 1 = 1 ]; then\n", encoding="utf-8")
    valid = tmp_path / "valid"
    valid.write_text("#!/usr/bin/env bash\nprintf 'ok\\n'\n", encoding="utf-8")
    plain = tmp_path / "plain"
    plain.symlink_to(valid)

    assert _detect(empty) == 0
    assert _detect(malformed) == 0
    # A deliberate uninstall leaves nothing or a symlink to the raw binary;
    # neither may be reported as broken, or the refresh would resurrect it.
    assert _detect(valid) == 1
    assert _detect(plain) == 1
    assert _detect(tmp_path / "missing") == 1


def test_boot_refresh_rebuilds_a_corrupted_wrapper(tmp_path: Path) -> None:
    """A truncated launcher fails the marker test but is still refreshed.

    Without this the repair is permanently disabled for the one file that needs
    it: detect_codex_wrapper greps for the tracker marker, which a zero-byte
    launcher can never match.
    """
    from tests.test_standalone_install import _extract_bash_function

    installer = (ROOT / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    func = _extract_bash_function(installer, "refresh_installed_agent_wrappers")
    bin_dir = tmp_path / ".local/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "codex").touch()  # truncated wrapper
    (bin_dir / "codex").chmod(0o755)

    script = f"""
set -uo pipefail
TARGET_HOME="{tmp_path}"
msg() {{ :; }}
source {str(ROOT / "lib" / "lifecycle.sh")!r}
detect_codex_wrapper() {{ return 1; }}
detect_grok_wrapper() {{ return 1; }}
install_tracking_codex_wrapper() {{ echo codex >> "$TARGET_HOME/calls"; }}
install_tracking_grok_wrapper() {{ echo grok >> "$TARGET_HOME/calls"; }}
setup_qwen_notify_hook() {{ :; }}
setup_openrouter_notify_hook() {{ :; }}
setup_nvidia_notify_hook() {{ :; }}
{func}
refresh_installed_agent_wrappers
"""
    subprocess.run(["bash", "-c", script], check=True)

    assert (tmp_path / "calls").read_text(encoding="utf-8").splitlines() == ["codex"]
