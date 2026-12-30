"""test_standalone_install checks: uninstall scenarios (split from tests/test_standalone_install.py)."""

from __future__ import annotations
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from test_standalone_install_common import (
    ROOT_DIR,
    _CORE_PROBE,
    _TRACKER_UNINSTALL_PROBE,
    _extract_bash_function,
    _local_imports,
    _python_modules_installed_by_tracker_config,
    _run_core_probe,
    _sibling_checkout,
)


def test_dispatcher_is_installed_for_every_selection(tmp_path):
    """Wrappers exec ~/.local/bin/agent-command-center, so it must be core.

    Deselecting the optional ``agent_tracker`` component previously skipped the
    only install of the dispatcher while the provider wrappers still pointed at
    it, leaving broken commands behind.

    Parameters: tmp_path - isolated target home.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    framework = _sibling_checkout('linux_installation_scripts_functions', 'component_loader.sh')
    assert framework is not None, 'dispatcher installation needs the shared framework fixture'
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    func = _extract_bash_function(
        installer, "preinstall_agent_command_center_runtime"
    )
    tracker_lib = (ROOT_DIR / "lib/codex_agent_tracker.sh").read_text(encoding="utf-8")
    script = f"""
set -euo pipefail
TARGET_HOME="{tmp_path}"
SCRIPT_DIR="{ROOT_DIR}"
ACC_TRACKER_COMMAND="codex-agent-tracker"
ISC_COMPONENT_LIB_DIR="{framework}"
PROGRAMMING_PROMPTS_DIR="{tmp_path / 'unused-prompts'}"
# Keep the token-counter component outside this staged runtime installation.
# Parameters: none. Returns: zero.
install_codex_token_counter_dependency() {{ printf 'parameters=none\\n0\\n'; }}
# Copy the tested native library and icon tool; omit unrelated tools. Parameters: $1 - directory. Returns: zero.
acc_install_tracker_library() {{ printf 'directory=%s\\n' "$1" >&2; install -D -m 0755 "$SCRIPT_DIR/target/release/libacc_tools.so" "$1/libacc_tools.so" && printf '0\\n' >&2; }}
acc_install_tracker_tools() {{ printf 'directory=%s\\n' "$1" >&2; acc_install_tracker_library "$1" && install -D -m 0755 "$SCRIPT_DIR/target/release/acc-window-icons" "$1/acc-window-icons" && printf '0\\n' >&2; }}
# Run the fixture installer. Parameters: command arguments. Returns: command status.
run_as_target() {{ printf 'parameters=%s\\n' "$*" >&2; local status=0; "$@" || status=$?; printf '%s\\n' "$status" >&2; return "$status"; }}
{_extract_bash_function(tracker_lib, "install_acc_entrypoint")}
{func}
preinstall_agent_command_center_runtime
"""
    proc = subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, proc.stderr
    dispatcher = tmp_path / ".local/bin/agent-command-center"
    assert dispatcher.exists(), "dispatcher missing from the unconditional preinstall"
    profile = tmp_path / ".local/share/agent-command-center/vibe-chrome"
    assert profile.is_dir() and profile.stat().st_mode & 0o777 == 0o700
    assert "acc vibe-login" in proc.stdout
    assert dispatcher.stat().st_mode & 0o111, "dispatcher must be executable"
    environment = {"HOME": str(tmp_path), "PATH": os.defpath}
    help_result = subprocess.run(
        [str(dispatcher), "help"], cwd=tmp_path, env=environment, capture_output=True, text=True,
    )
    assert help_result.returncode == 0, help_result.stderr
    assert "Agent Command Center" in help_result.stdout
    sessions = subprocess.run(
        [str(dispatcher), "sessions", "list"], cwd=tmp_path, env=environment, capture_output=True, text=True,
    )
    assert sessions.returncode == 0, sessions.stderr
    assert not (tmp_path / ".local/bin/pa").exists()
    plugin = tmp_path / ".config/opencode/plugins/acc-opencode-lifecycle.js"
    assert plugin.read_bytes() == (ROOT_DIR / "scripts/acc-opencode-lifecycle.js").read_bytes()
    print(None)


def test_workstation_owner_installs_gtk_and_uses_system_python(tmp_path):
    """Run ACC's default install in a staged home with a foreign Python on PATH.

    Parameters: tmp_path - isolated installation and fake virtual environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    framework = _sibling_checkout("linux_installation_scripts_functions", "component_loader.sh")
    assert framework is not None
    installer = (ROOT_DIR / "scripts/install_standalone.sh").read_text(encoding="utf-8")
    tracker_lib = (ROOT_DIR / "lib/codex_agent_tracker.sh").read_text(encoding="utf-8")
    install = f"""
set -euo pipefail
TARGET_USER=test
TARGET_HOME={str(tmp_path)!r}
SCRIPT_DIR={str(ROOT_DIR)!r}
ACC_TRACKER_COMMAND=codex-agent-tracker
ISC_COMPONENT_LIB_DIR={str(framework)!r}
PROGRAMMING_PROMPTS_DIR="$TARGET_HOME/unused-prompts"
# Keep the token-counter component outside this staged runtime installation.
# Parameters: none. Returns: zero.
install_codex_token_counter_dependency() {{ printf 'parameters=none\\n0\\n'; }}
# Copy the tested native library and icon tool; omit unrelated tools. Parameters: $1 - directory. Returns: zero.
acc_install_tracker_library() {{ printf 'directory=%s\\n' "$1" >&2; install -D -m 0755 "$SCRIPT_DIR/target/release/libacc_tools.so" "$1/libacc_tools.so" && printf '0\\n' >&2; }}
acc_install_tracker_tools() {{ printf 'directory=%s\\n' "$1" >&2; acc_install_tracker_library "$1" && install -D -m 0755 "$SCRIPT_DIR/target/release/acc-window-icons" "$1/acc-window-icons" && printf '0\\n' >&2; }}
run_as_target() {{ "$@"; }}
msg() {{ :; }}
apt_install() {{ printf '%s\\n' "$@" >> "$TARGET_HOME/packages"; }}
install_window_selection_indicator_dependency() {{ :; }}
install_tts_announcements() {{ :; }}
# Prepare the staged default plan. Parameters: none. Returns: zero.
isc_plan_install() {{ printf 'parameters=none\\n'; ISC_PLAN_ACTION=install; printf '0\\n'; return 0; }}
# Accept the staged plan. Parameters: $1 - selection origin. Returns: zero for defaults.
_isc_apply_plan() {{ printf 'origin=%s\\n' "$1"; local status=0; [[ "$1" == "derived" ]] || status=$?; printf '%s\\n' "$status"; return "$status"; }}
refresh_installed_agent_wrappers() {{ :; }}
refresh_installed_agent_tracker_runtime() {{ :; }}
refresh_installed_afk_indicator() {{ :; }}
{_extract_bash_function(tracker_lib, "install_acc_entrypoint")}
{_extract_bash_function(installer, "preinstall_agent_command_center_runtime")}
{_extract_bash_function(installer, "main")}
ISC_ARGUMENT_ORIGIN=derived
main
"""
    foreign_bin = tmp_path / "venv/bin"
    foreign_bin.mkdir(parents=True)
    foreign_python = foreign_bin / "python3"
    foreign_python.write_text("#!/bin/sh\nexit 91\n", encoding="utf-8")
    foreign_python.chmod(0o755)
    environment = {"HOME": str(tmp_path), "PATH": f"{foreign_bin}:{os.defpath}"}
    dispatcher = tmp_path / ".local/bin/agent-command-center"
    for _attempt in range(2):
        packages = tmp_path / "packages"
        packages.unlink(missing_ok=True)
        staged = subprocess.run(
            ["bash", "-c", install], env={**environment, "PATH": os.defpath},
            capture_output=True, text=True,
        )
        assert staged.returncode == 0, staged.stderr
        command = subprocess.run(
            [str(dispatcher), "help", "transfer-window"], env=environment,
            capture_output=True, text=True,
        )
        requested = set(packages.read_text(encoding="utf-8").splitlines()) if packages.exists() else set()
        assert (command.returncode, {"python3", "python3-gi", "gir1.2-gtk-3.0"} - requested) == (0, set())
        assert "--title TITLE" in command.stdout
    print(None)


def test_wrapper_dispatcher_dependency_is_not_component_gated():
    """Every wrapper reference to the dispatcher is satisfied unconditionally."""
    referencing = [
        path.name
        for path in sorted((ROOT_DIR / "lib").glob("*.sh"))
        if "/.local/bin/agent-command-center" in path.read_text(encoding="utf-8")
        or "${HOME}/.local/bin/agent-command-center" in path.read_text(encoding="utf-8")
    ]
    assert referencing, "expected wrappers that exec the dispatcher"
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    func = _extract_bash_function(
        installer, "preinstall_agent_command_center_runtime"
    )
    assert '"$bin_dir/agent-command-center"' in func


def test_setup_dependency_installs_even_with_no_components_selected(tmp_path):
    """A blank selection must still install the Codex/Claude setup dependency.

    As ISC_PREFLIGHT this only fired in front of the first component that
    actually ran, so deselecting every row produced an ACC install whose
    tracking wrappers had no Codex CLIs to wrap.
    """
    assert _run_core_probe(tmp_path, "--select", "") == ["dependency"]


def test_setup_dependency_installs_before_components(tmp_path):
    """The core dependency must precede the wrappers that build on it."""
    assert _run_core_probe(tmp_path, "--select", "codex_wrapper") == [
        "dependency", "codex_wrapper",
    ]


def test_manifest_uses_the_core_hook_not_the_preflight():
    """The required dependency must not regress to the preflight hook."""
    manifest = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")

    assert 'ISC_CORE="acc_core"' in manifest
    assert "ISC_PREFLIGHT=" not in manifest


def test_tracker_uninstall_keeps_the_core_tracker_binary(tmp_path):
    """The optional tracker service must not delete core-owned runtime.

    ~/.local/bin/codex-agent-tracker is installed by the always-on core
    (preinstall_agent_command_center_runtime) and is invoked at runtime by the
    codex/grok/qwen/openrouter/nvidia wrappers, which stay installed when only
    the tracker service is removed.
    """
    home = tmp_path
    (home / ".local/bin").mkdir(parents=True)
    (home / ".config/systemd/user").mkdir(parents=True)
    tracker = home / ".local/bin/codex-agent-tracker"
    tracker.write_text("#!/bin/sh\n")

    subprocess.run(
        ["bash", "-c", _TRACKER_UNINSTALL_PROBE, "probe", str(home), str(ROOT_DIR)],
        text=True, capture_output=True, check=True,
    )

    assert tracker.exists(), "core tracker binary must survive component uninstall"


def test_tracker_uninstall_preserves_unrelated_shared_config(tmp_path):
    """Sibling state in the shared config dir must outlive the tracker."""
    home = tmp_path
    (home / ".local/bin").mkdir(parents=True)
    (home / ".config/systemd/user").mkdir(parents=True)
    config_dir = home / ".config/codex-agent-tracker"
    config_dir.mkdir(parents=True)
    (config_dir / "env").write_text("export ACC_TRACKER_TMUX_SESSION=x\n")
    sibling = config_dir / "sibling-state.json"
    sibling.write_text("{}")

    subprocess.run(
        ["bash", "-c", _TRACKER_UNINSTALL_PROBE, "probe", str(home), str(ROOT_DIR)],
        text=True, capture_output=True, check=True,
    )

    assert not (config_dir / "env").exists(), "tracker-owned env should be removed"
    assert sibling.exists(), "unrelated shared state must not be wiped"


def test_tracker_uninstall_removes_its_own_services(tmp_path):
    """The component still fully reverses the units it installed."""
    home = tmp_path
    (home / ".local/bin").mkdir(parents=True)
    units = home / ".config/systemd/user"
    units.mkdir(parents=True)
    for unit in (
        "codex-agent-tracker-tmux.service",
        "agent-command-center-tmux.service",
        "acc-harness-refresh.service",
    ):
        (units / unit).write_text("[Unit]\n")

    subprocess.run(
        ["bash", "-c", _TRACKER_UNINSTALL_PROBE, "probe", str(home), str(ROOT_DIR)],
        text=True, capture_output=True, check=True,
    )

    assert list(units.iterdir()) == [], "both tmux units should be removed"


def test_tracker_uninstall_cleans_up_an_otherwise_empty_config_dir(tmp_path):
    """With nothing else left, the shared dir should not linger."""
    home = tmp_path
    (home / ".local/bin").mkdir(parents=True)
    (home / ".config/systemd/user").mkdir(parents=True)
    config_dir = home / ".config/codex-agent-tracker"
    config_dir.mkdir(parents=True)
    (config_dir / "env").write_text("export X=1\n")

    subprocess.run(
        ["bash", "-c", _TRACKER_UNINSTALL_PROBE, "probe", str(home), str(ROOT_DIR)],
        text=True, capture_output=True, check=True,
    )

    assert not config_dir.exists()
