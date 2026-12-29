"""Exercise tracker-only refreshes with isolated installer dependencies."""

import os
import subprocess
from pathlib import Path

import pytest

from test_acc_rust_tools import run_lib

ROOT = Path(__file__).resolve().parents[1]
TOOLS = set("""
acc-agent-run acc-antigravity-hook acc-codex-login acc-queue-worker
acc-rate-limit-worker acc-github-activity acc-opencode-free acc-focus-window
acc-outline-helper acc-workspace-placement acc-harness-rates acc-tracker
acc-limited-windows acc-vibe-usage acc-vibe-hook acc-window-icons
""".split())

CARGO = r'''
set -eu
printf '%s\n' "$*" >> "$TMPDIR/builds"
while (( $# )); do
    case "$1" in
        --target-dir) out="$2/release"; mkdir -p "$out"; shift ;;
        --lib) printf libacc_tools.so > "$out/libacc_tools.so" ;;
        --bin)
            if [[ "$2" == acc-tracker && -f "$TMPDIR/fail" ]]; then exit 1; fi
            printf '%s' "$2" > "$out/$2"
            shift ;;
    esac
    shift
done
'''


@pytest.mark.parametrize("failure", ["none", "installed", "missing"])
def test_tracker_tool_install(tmp_path, failure):
    """Build the whole tracker set together and isolate a broken binary on retry.

    Parameters: tmp_path - isolated installation; failure - prior state of a failing tool.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} failure={failure}")
    target = tmp_path / "tracker"
    source = tmp_path / "src & build"
    target.mkdir()
    if failure != "none":
        (tmp_path / "fail").touch()
        stale = source / "target/release"
        stale.mkdir(parents=True)
        (stale / "acc-tracker").write_text("stale")
    if failure == "installed":
        (target / "acc-tracker").write_text("working")
        (target / "acc-tracker").chmod(0o755)
    command = f'ACC_RUST_TOOLS_DIR="{source}"; acc_install_tracker_tools "{target}"'
    result = run_lib(tmp_path, command, {"cargo": CARGO})
    assert result.returncode == int(failure == "missing"), result.stderr
    if failure == "missing":
        assert not (target / "acc-tracker").exists()
        assert "ERROR" in result.stdout
    else:
        assert {file.name for file in target.iterdir()} == TOOLS | {"libacc_tools.so"}
        for file in target.iterdir():
            assert os.access(file, os.X_OK)
            expected = "working" if failure == "installed" and file.name == "acc-tracker" else file.name
            assert file.read_text() == expected
    if failure == "none":
        builds = (tmp_path / "builds").read_text().splitlines()
        assert len(builds) == 1
        assert {"build", "--release", "--locked", "--lib"} <= set(builds[0].split())
        assert "--quiet" not in builds[0].split()
    print(None)


SETUP = r'''
case "$1" in
    --list-components)
        printf 'codex_cli\tCodex\ton\tCLIs\nskill-init-project\tInit\ton\tSkills\nmodel\tModel\ton\tModels\n' ;;
    --detect)
        printf 'codex_cli\tinstalled\n'
        case "$DETECTION" in
            incomplete) ;;
            failed) printf 'skill-init-project\tinstalled\n'; exit 1 ;;
            *) printf 'skill-init-project\t%s\n' "$DETECTION" ;;
        esac ;;
    --select) echo "install $2" >> "$HOME/actions" ;;
    *) exit 2 ;;
esac
'''

# Keep real option parsing, planning, core and dispatch. Isolate other installer effects.
STUBS = r'''
TARGET_HOME="$HOME"
# Ignore unrelated side effects.
# Parameters: $@ - installer arguments. Returns: success.
skip() { printf 'arguments=%s\n0\n' "$*" >&2; return 0; }
# Record the chosen tracker component.
# Parameters: none. Returns: success.
record_tracker() {
    printf 'parameters=none\n' >&2
    echo tracker >> "$HOME/actions"
    printf '0\n' >&2
    return 0
}
ISC_COMPONENTS=('agent_tracker|Tracker|on|record_tracker' 'codex_wrapper|Wrapper|on|skip')
ISC_POSTFLIGHT=skip
shopt -s expand_aliases
for task in apt_install install_window_selection_indicator_dependency preinstall_agent_command_center_runtime \
    install_tts_announcements refresh_installed_agent_wrappers refresh_installed_agent_tracker_runtime \
    refresh_installed_afk_indicator; do
    alias "$task=skip"
done
'''


@pytest.mark.parametrize("args,existing,detection,reuse", [
    (["--select", "agent_tracker"], True, "installed", True),
    (["--reconfigure=agent_tracker"], True, "installed", True),
    (["--select", "agent_tracker"], False, "installed", False),
    (["--select", "agent_tracker"], True, "absent", False),
    (["--select", "agent_tracker"], True, "incomplete", False),
    (["--select", "agent_tracker"], True, "failed", False),
    (["--select", "agent_tracker,codex_wrapper"], True, "installed", False),
])
def test_tracker_refresh_setup(tmp_path, args, existing, detection, reuse):
    """Only reuse a complete provider setup on explicit tracker refreshes.

    Parameters: tmp_path - temporary checkout and home; args - install options;
        existing - whether the tracker is configured; detection - setup response;
        reuse - whether the dependency install should be skipped.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} args={args} existing={existing} detection={detection} reuse={reuse}")
    for directory in ("lib", "configs", "installer", ".installer-support"):
        (tmp_path / directory).symlink_to(ROOT / directory)
    (tmp_path / "install.sh").write_bytes((ROOT / "install.sh").read_bytes())
    (tmp_path / "scripts").mkdir()
    source = (ROOT / "scripts/install_standalone.sh").read_text()
    (tmp_path / "scripts/install_standalone.sh").write_text(source.replace("main() {", STUBS + "\nmain() {"))
    setup = tmp_path / "setup"
    (setup / ".git").mkdir(parents=True)
    (setup / "install.sh").write_text(SETUP)
    if existing:
        config = tmp_path / ".config/codex-agent-tracker"
        config.mkdir(parents=True)
        (config / "env").touch()
    result = subprocess.run(
        ["bash", "install.sh", *args], cwd=tmp_path, timeout=15, capture_output=True, text=True,
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "USER": os.environ["USER"],
             "CODEX_CLAUDE_SETUP_DIR": str(setup), "DETECTION": detection},
    )
    assert result.returncode == 0, result.stderr
    expected = [] if reuse else ["install codex_cli,skill-init-project"]
    assert (tmp_path / "actions").read_text().splitlines() == [*expected, "tracker"], result.stderr
    print(None)


@pytest.mark.parametrize("failure", ["none", "config", "hook", "missing"])
def test_notification_install(tmp_path, failure):
    """Build both notification programs before changing the installed hook.
    Parameters: tmp_path - isolated home and build tree; failure - unavailable target or missing hook.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} failure={failure}")
    directory = tmp_path / "home/.claude"
    directory.mkdir(parents=True)
    hook = directory / "load-project-agents"
    if failure != "missing":
        hook.write_text("working")
        hook.chmod(0o755)
    (tmp_path / "failure").write_text(failure)
    cargo = r"""
set -eu
printf '%s\n' "$*" >> "$TMPDIR/builds"
failure=$(cat "$TMPDIR/failure")
out="$TMPDIR/src/target/release"
mkdir -p "$out"
if [[ "$*" == *"--bin load-project-agents"* ]]; then
    [[ "$failure" != hook && "$failure" != missing ]] || exit 1
    printf new > "$out/load-project-agents"
fi
if [[ "$*" == *"--bin acc-installer-config"* ]]; then
    [[ "$failure" != config ]] || exit 1
    printf '%s\n' '#!/bin/bash' 'cat "$3" > "$2"' > "$out/acc-installer-config"
    chmod +x "$out/acc-installer-config"
fi
"""
    command = (f'source "{ROOT}/lib/codex_agent_tracker.sh"; '
               'ACC_RUST_TOOLS_DIR="$TMPDIR/src"; configure_claude_notifications')
    result = run_lib(tmp_path, command, {"cargo": cargo})
    settings = directory / "settings.json"
    assert result.returncode == int(failure in {"config", "missing"}), result.stderr
    if failure == "missing":
        assert not hook.exists()
    else:
        assert hook.read_text() == ("new" if failure == "none" else "working")
        assert os.access(hook, os.X_OK)
    if failure in {"config", "missing"}:
        assert not settings.exists()
    else:
        assert settings.read_text() == ("new" if failure == "none" else "working")
    builds = (tmp_path / "builds").read_text().splitlines()
    if failure == "none":
        assert len(builds) == 1
        assert {"--release", "--locked", "load-project-agents", "acc-installer-config"} <= set(builds[0].split())
    print(None)
