"""test_standalone_install checks: services scenarios (split from tests/test_standalone_install.py)."""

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


def test_command_center_service_keeps_tmux_session_alive():
    """Command-center service should keep a live monitor session instead of exiting once."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert "start_agent_command_center_session() {" in source
    assert 'runner_lock="\\${ACC_TRACKER_STATE_DIR}/tmux-runner.lock"' in source
    assert "flock -n 9" in source
    assert "trap stop_agent_command_center_runner TERM INT" in source
    assert 'kill "\\$sleep_pid" 2>/dev/null || true' in source
    assert "while true; do" in source
    assert 'sleep "\\${ACC_TMUX_KEEPALIVE_SECONDS:-10}" 9>&- &' in source
    assert 'wait "\\$sleep_pid" || true' in source
    assert "Type=simple" in source
    assert "Restart=always" in source
    assert "KillMode=process" in source
    assert "RemainAfterExit=yes" not in source


def test_command_center_runner_reloads_monitor_after_restart():
    """A restarted runner reloads the monitor through preservation.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert "reload_agent_command_center_monitor() {" in source
    assert (
        'start_recorded_monitor() {' in source
    ), "the monitor window must be respawned so it re-imports installed modules"
    assert "monitor_reloaded=0" in source
    assert "monitor_reloaded=1" in source
    assert "monitor_started_now=" in source, "a freshly started monitor must not be respawned"

    print(None)


def test_login_builds_do_not_hold_monitor_or_session_restore():
    """Check the login refresh contract with the monitor.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    tracker = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")

    assert 'ACC_HARNESS_REFRESH_SERVICE_NAME' in installer
    assert '--refresh-harnesses' in installer
    assert 'preinstall_agent_command_center_runtime' in installer
    assert 'refresh_installed_agent_wrappers' in installer
    assert 'refresh_installed_agent_tracker_runtime' in installer
    assert 'ExecStart=/bin/bash ${acc_dir}/scripts/install_standalone.sh --refresh-harnesses' in tracker
    # A oneshot ordered before default.target blocks even an unrelated
    # monitor ordered after that target. Restore also waits for unit startup.
    refresh = tracker.split('tee "$harness_refresh_service_file" >/dev/null <<EOF', 1)[1].split("\nEOF", 1)[0]
    assert "Before=" not in refresh
    assert "After=default.target ${ACC_SERVICE_NAME}" in refresh
    assert "Type=exec" in refresh
    assert "WantedBy=default.target" in refresh
    assert 'ACC_SKIP_SERVICE_START-0' in tracker
    print(None)


def test_login_refresh_skips_native_provider_builds(tmp_path):
    """Keep login refresh independent of native provider builds.

    Parameters: tmp_path - isolated home and marker directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    definitions = "\n".join(
        _extract_bash_function(installer, name)
        for name in ("refresh_installed_agent_wrappers", "refresh_harnesses_from_source")
    )
    shell = r'''
set -euo pipefail
TARGET_HOME="$1"
SCRIPT_DIR="$2"
source "$SCRIPT_DIR/lib/user_units.sh"
mkdir -p "$TARGET_HOME/.local/bin"
touch "$TARGET_HOME/.local/bin/nvidia"
chmod +x "$TARGET_HOME/.local/bin/nvidia"
msg() { :; }
detect_codex_wrapper() { return 1; }
detect_grok_wrapper() { return 1; }
detect_broken_generated_launcher() { return 1; }
detect_agent_sessions() { return 1; }
preinstall_agent_command_center_runtime() { echo dispatcher >> "$TARGET_HOME/calls"; }
refresh_installed_agent_tracker_runtime() { echo tracker >> "$TARGET_HOME/calls"; }
refresh_installed_afk_indicator() { :; }
setup_nvidia_notify_hook() { echo native-setup >> "$TARGET_HOME/calls"; }
refresh_nvidia_notify_hook() { echo nvidia-config >> "$TARGET_HOME/calls"; }
'''
    script = shell + definitions + r'''
refresh_harnesses_from_source
test "${ACC_HARNESS_REFRESH_ONLY-unset}" = unset
test "${ACC_SKIP_SERVICE_START-unset}" = unset
echo explicit >> "$TARGET_HOME/calls"
refresh_installed_agent_wrappers
rm "$TARGET_HOME/.local/bin/nvidia"
echo absent >> "$TARGET_HOME/calls"
refresh_harnesses_from_source
'''
    proc = subprocess.run(
        ["bash", "-c", script, "refresh-probe", str(tmp_path), str(ROOT_DIR)],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "calls").read_text(encoding="utf-8").splitlines() == [
        "dispatcher", "nvidia-config", "tracker", "explicit", "native-setup",
        "absent", "dispatcher", "tracker",
    ]
    print(None)


def _isolated_afk_refresh():
    """Prepare the installer entrypoints with simulated desktop services.
    Parameters: none.
    Returns: shell source for one isolated refresh.
    """
    print("parameters=none")
    installer = (ROOT_DIR / "scripts/install_standalone.sh").read_text()
    definitions = "\n".join(
        _extract_bash_function(installer, name)
        for name in ("main", "refresh_harnesses_from_source")
    )
    shell = r'''
set -euo pipefail
TARGET_HOME="$1"
TARGET_USER=test-user
SCRIPT_DIR="$2"
source "$SCRIPT_DIR/lib/user_units.sh"
source "$SCRIPT_DIR/lib/afk_indicator.sh"
ISC_ARGUMENT_MODE=select
ISC_ARGUMENT_ORIGIN=strict
ISC_ARGUMENT_IDS=()
ISC_ARGUMENT_CONFIG=
ISC_ARGUMENT_AUTH=0
source "$SCRIPT_DIR/.installer-support/component_runtime.sh"
# Execute only target-home filesystem and mocked service calls.
# Parameters: command and its arguments. Returns: command status.
run_as_target() { printf 'arguments=%s\n' "$*" >&2; local status=0; "$@" || status=$?; printf '%s\n' "$status" >&2; return "$status"; }
# Record the service action without touching the actual systemd instance.
# Parameters: service command arguments. Returns: zero.
systemctl() { printf 'arguments=%s\n' "$*" >&2; printf '%s\n' "$*" >> "$TARGET_HOME/service-calls"; printf '0\n' >&2; return 0; }
# Replace unrelated installer components with a successful no-op.
# Parameters: received installer arguments. Returns: zero.
skip() { printf 'arguments=%s\n0\n' "$*" >&2; return 0; }
for stub in msg apt_install install_window_selection_indicator_dependency preinstall_agent_command_center_runtime \
    install_tts_announcements _isc_apply_plan refresh_installed_agent_wrappers \
    refresh_installed_agent_tracker_runtime; do
  alias "$stub=skip"
done
shopt -s expand_aliases
ISC_COMPONENTS=('agent_tracker|Tracker|on|skip')
'''
    result = shell + definitions
    print("result=<isolated installer source>")
    return result


def test_installer_refreshes_only_existing_afk_indicators(tmp_path):
    """Keep installed AFK code current on reinstall and before graphical startup.

    Parameters: tmp_path - isolated homes and service command records.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    shell = _isolated_afk_refresh()
    renderer = (ROOT_DIR / "scripts/acc_afk_indicator.py").read_bytes()
    helper = ROOT_DIR / "target/release/acc-afk-windows"
    cases = (
        ("main", "stale", True, True),
        ("main", "missing_helper", True, True),
        ("main", "legacy_helper", True, True),
        ("main", "outdated_binary", True, True),
        ("main", None, True, True),
        ("main", "current", True, False),
        ("main", None, False, False),
        ("refresh_harnesses_from_source", "stale", True, False),
        ("refresh_harnesses_from_source", None, False, False),
    )
    for index, (entry, initial, installed, restart) in enumerate(cases):
        target = tmp_path / str(index)
        program = target / ".local/bin/acc-afk-indicator"
        unit = target / ".config/systemd/user/acc-afk-indicator.service"
        target.mkdir()
        if installed:
            unit.parent.mkdir(parents=True)
            unit.write_text("custom service configuration\n")
        if initial:
            program.parent.mkdir(parents=True)
            program.write_bytes(renderer if initial != "stale" else b"old renderer")
            if initial == "legacy_helper":
                (program.parent / "afk_windows.py").write_text("# previous version")
            if initial in {"current", "outdated_binary"}:
                (program.parent / helper.name).write_bytes(helper.read_bytes() if initial == "current" else b"old helper")
                (program.parent / helper.name).chmod(0o755)
            program.chmod(0o755)
        before = program.stat().st_mtime_ns if program.exists() else None
        command = shell + f"\n{entry}\n"
        result = subprocess.run(
            ["bash", "-c", command, "afk-refresh", str(target), str(ROOT_DIR)],
            capture_output=True, text=True, check=False,
        )
        case = (entry, initial, installed)
        assert result.returncode == 0, (case, result.stderr)
        assert program.exists() == installed, case
        assert unit.exists() == installed, case
        if installed:
            assert program.read_bytes() == renderer, case
            assert os.access(program.parent / helper.name, os.X_OK), case
            assert not (program.parent / "afk_windows.py").exists(), case
            assert (program.parent / helper.name).read_bytes() == helper.read_bytes(), case
            assert os.access(program, os.X_OK), case
            assert unit.read_text() == "custom service configuration\n", case
        if initial == "current":
            assert program.stat().st_mtime_ns == before, case
        calls = target / "service-calls"
        assert calls.exists() == restart, case
        if restart:
            assert calls.read_text().splitlines() == [
                "--user try-restart acc-afk-indicator.service",
            ], case
    print(None)


def test_graphify_component_keeps_claude_and_removes_codex_registration(tmp_path):
    """Graphify stays on Claude; leftover Codex/shared-agents/other platforms are removed."""
    components = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    lib = (ROOT_DIR / "lib" / "graphify.sh").read_text(encoding="utf-8")
    readme = (ROOT_DIR / "docs" / "installation.md").read_text(encoding="utf-8")

    line = next(
        line for line in components.splitlines() if line.strip().startswith('"graphify|')
    )
    fields = line.strip().strip('"').split("|")
    assert fields[0] == "graphify"
    assert fields[2] == "on", "graphify must install by default on every run"
    assert fields[3] == "install_graphify"
    assert fields[4] == "detect_graphify"
    assert fields[5] == "uninstall_graphify"

    assert 'source "$SCRIPT_DIR/lib/graphify.sh"' in installer
    assert "install_graphify()" in lib
    assert "detect_graphify()" in lib
    assert "uninstall_graphify()" in lib
    # CLI install goes through uv with an exact PyPI pin, matching the repo's
    # Python supply-chain policy. --upgrade is opt-in only (GRAPHIFY_UPGRADE=1).
    # The pin is a plain constant and any set GRAPHIFY_PACKAGE != pin fails closed.
    assert 'GRAPHIFY_PACKAGE_PIN="graphifyy==0.9.124"' in lib
    assert 'GRAPHIFY_PACKAGE="${GRAPHIFY_PACKAGE-$GRAPHIFY_PACKAGE_PIN}"' in lib
    assert "_graphify_require_pinned_package" in lib
    assert "uv tool install" in lib
    assert 'uv tool install ${upgrade_args[@]+"${upgrade_args[@]}"} "$GRAPHIFY_PACKAGE"' in lib
    assert '"$GRAPHIFY_UPGRADE" = "1"' in lib
    assert "uv --version" in lib
    assert "run_as_target command -v uv" not in lib
    # Claude Code is the only remaining registration target.
    assert "GRAPHIFY_PLATFORM_MARKERS" not in lib
    assert "install --platform claude" in lib
    assert "install --platform \"$platform\"" not in lib
    assert '"codex|' not in lib
    assert '"cursor|' not in lib
    assert '"agents|' not in lib
    for platform in ("gemini", "opencode", "aider", "copilot", "kimi", "amp"):
        assert f'"{platform}|' not in lib, f"must not register leftover platform: {platform}"
    assert "remove_graphify_non_claude_registration()" in lib
    assert "GRAPHIFY_LEFTOVER_PATHS" in lib
    assert ".agents/skills/graphify" in lib
    assert ".codex/skills/graphify" in lib
    assert ".opencode/plugins/graphify.js" in lib
    install_fn = _extract_bash_function(lib, "install_graphify")
    assert "remove_graphify_non_claude_registration" in install_fn
    assert "register_graphify_platforms" in install_fn
    register_fn = _extract_bash_function(lib, "register_graphify_platforms")
    assert "install --platform claude" in register_fn
    assert "GRAPHIFY_PLATFORM_MARKERS" not in register_fn
    # Always-on confirmation surface: the global Claude PreToolUse hook-guard.
    assert "hook-guard search" in lib
    assert "hook-guard read" in lib
    assert "| `graphify` |" in readme
    assert "graphify hook-guard" in readme, "installation docs must document how to confirm it is on"
    assert "supported AI coding CLIs" not in readme
    assert "Claude Code is always registered; Gemini CLI" not in readme

    claude_skill = tmp_path / ".claude" / "skills" / "graphify"
    claude_skill.mkdir(parents=True)
    (claude_skill / "SKILL.md").write_text("keep Claude registration\n", encoding="utf-8")
    settings = tmp_path / ".claude" / "settings.json"
    settings.write_text('{"hooks": {}}\n', encoding="utf-8")

    leftover_dirs = {
        "codex": tmp_path / ".codex" / "skills" / "graphify",
        "agents": tmp_path / ".agents" / "skills" / "graphify",
        "gemini": tmp_path / ".gemini" / "skills" / "graphify",
        "cursor_skill": tmp_path / ".cursor" / "skills" / "graphify",
    }
    for path in leftover_dirs.values():
        path.mkdir(parents=True)
        (path / "SKILL.md").write_text(f"legacy {path}\n", encoding="utf-8")
    cursor_rules_dir = tmp_path / ".cursor" / "rules"
    cursor_rules_dir.mkdir(parents=True)
    cursor_rule = cursor_rules_dir / "graphify.mdc"
    cursor_rule.write_text("legacy Cursor rule\n", encoding="utf-8")
    (cursor_rules_dir / "other.mdc").write_text("keep me\n", encoding="utf-8")
    sibling_agents_skill = tmp_path / ".agents" / "skills" / "commit"
    sibling_agents_skill.mkdir(parents=True)
    (sibling_agents_skill / "SKILL.md").write_text("keep sibling\n", encoding="utf-8")
    opencode_plugin = tmp_path / ".opencode" / "plugins" / "graphify.js"
    opencode_plugin.parent.mkdir(parents=True)
    opencode_plugin.write_text("legacy plugin\n", encoding="utf-8")

    invocations = tmp_path / "graphify-invocations.log"
    shell = f"""
set -euo pipefail
TARGET_HOME={str(tmp_path)!r}
TARGET_USER=test-user
run_as_target() {{ "$@"; }}
msg() {{ printf '%s\\n' "$*" >&2; }}
_isc_clear_receipt() {{ :; }}
source {str(ROOT_DIR / 'lib' / 'graphify.sh')!r}
install_graphify_cli() {{
  mkdir -p "$TARGET_HOME/.local/bin"
  cat > "$TARGET_HOME/.local/bin/graphify" <<'EOF'
#!/usr/bin/env bash
printf '%s\\n' "$*" >> {str(invocations)!r}
if [ "${{1:-}}" = "install" ] && [ "${{2:-}}" = "--platform" ] && [ "${{3:-}}" = "claude" ]; then
  mkdir -p "$HOME/.claude/skills/graphify"
  exit 0
fi
mkdir -p "$HOME/.graphify-unexpected/$3"
exit 0
EOF
  chmod +x "$TARGET_HOME/.local/bin/graphify"
}}
install_graphify
"""
    completed = subprocess.run(
        ["bash", "-c", shell], check=True, capture_output=True, text=True
    )
    assert "Removing leftover graphify registration" in completed.stderr
    assert leftover_dirs["codex"].exists() is False
    assert leftover_dirs["agents"].exists() is False
    assert leftover_dirs["gemini"].exists() is False
    assert leftover_dirs["cursor_skill"].exists() is False
    assert cursor_rule.exists() is False
    assert opencode_plugin.exists() is False
    assert not (tmp_path / ".graphify-unexpected").exists()
    assert (claude_skill / "SKILL.md").read_text(encoding="utf-8") == "keep Claude registration\n"
    assert (cursor_rules_dir / "other.mdc").read_text(encoding="utf-8") == "keep me\n"
    assert (sibling_agents_skill / "SKILL.md").read_text(encoding="utf-8") == "keep sibling\n"
    recorded = invocations.read_text(encoding="utf-8").splitlines() if invocations.exists() else []
    assert recorded == ["install --platform claude"]
