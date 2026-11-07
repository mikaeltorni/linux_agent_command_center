"""Checks for the optional ``acc s`` graphical-login startup component."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FRAMEWORK_ROOT = Path(
    os.environ.get("ISC_COMPONENT_LIB_DIR")
    or os.environ.get("ISC_FUNCTIONS_DIR")
    or Path.home() / "projects" / "linux_installation_scripts_functions"
)


def test_component_listing_exposes_rate_limit_startup_as_opt_in():
    """Check that the installer lists the boot probe as disabled by default.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    result = subprocess.run(
        ["bash", str(ROOT / "install.sh"), "--list-components"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    rows = [
        line.split("\t")
        for line in result.stdout.splitlines()
        if line.startswith("rate_limit_startup\t")
    ]
    assert len(rows) == 1
    assert rows[0][1] == "Codex account boot rate-limit probes (acc s)"
    assert rows[0][2] == "off"
    installer = (ROOT / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    helper_source = 'source "$SCRIPT_DIR/lib/rate_limit_startup.sh"'
    manifest_source = 'source "$SCRIPT_DIR/installer/components.sh"'
    assert helper_source in installer
    assert installer.index(helper_source) < installer.index(manifest_source)
    print(None)


def test_component_installs_and_removes_graphical_login_service(tmp_path: Path):
    """Check the opt-in unit invokes ``acc s`` and is cleanly removable.

    Parameters: tmp_path - isolated directory for the simulated target home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    call_log = tmp_path / "systemctl-calls.txt"
    unit_snapshot = tmp_path / "unit-snapshot.service"
    script = r"""
set -euo pipefail
    root=$1
    target_home=$2
    call_log=$3
    unit_snapshot=$4
    framework=$5
TARGET_HOME="$target_home"
TARGET_USER=test-user
SCRIPT_DIR="$root"
AGENT_COMMAND_CENTER_DIR="$root"
AGENT_COMMAND_CENTER_SERVICE_NAME=agent-command-center-tmux.service
CALL_LOG="$call_log"
ISC_LOG_DIR="$target_home/.log"
TRACKER_PRESENT=0

# Record user-manager operations while allowing filesystem operations locally.
# Parameters: command - command/action; arguments - remaining command arguments.
# Returns: the command status or zero for a recorded systemd action.
run_as_target() {
  printf 'command=%s arguments=%s\n' "${1:-}" "${*:2}"
  if [ "${1:-}" = systemctl ]; then
    printf '%s\n' "$*" >> "$CALL_LOG"
    printf '0\n'
    return 0
  fi
  "$@"
  result=$?
  printf '%s\n' "$result"
  return "$result"
}

# Keep installer status messages silent during this isolated operation.
# Parameters: message - installer status severity and text.
# Returns: None.
msg() {
  printf 'message=%s\n' "$*"
  printf 'None\n'
}

# Simulate whether the dependency that installs the acc front end is present.
# Parameters: none.
# Returns: 0 when the tracker is present, otherwise 1.
detect_agent_tracker() {
  printf 'parameters=none\n'
  if [ "$TRACKER_PRESENT" = "1" ]; then
    printf '0\n'
    return 0
  fi
  printf '1\n'
  return 1
}

# Record the target manager reload without invoking the desktop user manager.
# Parameters: none.
# Returns: None.
reload_systemd_daemon() {
  printf 'parameters=none\n'
  run_as_target systemctl --user daemon-reload
  printf 'None\n'
}

source "$root/lib/rate_limit_startup.sh"
source "$framework/component_runtime.sh"
source "$root/installer/components.sh"
ISC_CORE=""
ISC_PREFLIGHT=""
ISC_POSTFLIGHT=""
if component_main --select rate_limit_startup; then
  printf 'selection unexpectedly succeeded without agent_tracker\n' >&2
  exit 1
fi
detected="$(component_main --detect)"
printf '%s\n' "$detected" | grep -Fq $'rate_limit_startup\tabsent'
TRACKER_PRESENT=1
component_main --select rate_limit_startup
component_main --select rate_limit_startup
service_file="$target_home/.config/systemd/user/acc-rate-limit-startup.service"
cp "$service_file" "$unit_snapshot"
detected="$(component_main --detect)"
printf '%s\n' "$detected" | grep -Fq $'rate_limit_startup\tinstalled'
component_main --uninstall rate_limit_startup
test ! -e "$service_file"
detected="$(component_main --detect)"
printf '%s\n' "$detected" | grep -Fq $'rate_limit_startup\tabsent'
"""
    result = subprocess.run(
        [
            "bash",
            "-c",
            script,
            "rate-limit-startup-test",
            str(ROOT),
            str(tmp_path),
            str(call_log),
            str(unit_snapshot),
            str(FRAMEWORK_ROOT),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    unit = unit_snapshot.read_text(encoding="utf-8")
    assert "After=graphical-session.target agent-command-center-tmux.service" in unit
    assert "Type=oneshot" in unit
    assert "Restart=on-failure" in unit
    assert "RestartSec=60" in unit
    assert "StartLimitBurst=5" in unit
    assert f"WorkingDirectory={ROOT}" in unit
    assert f'Environment="HOME={tmp_path}"' in unit
    assert f'Environment="PATH={tmp_path}/.local/bin:/usr/local/bin:/usr/bin:/bin"' in unit
    assert "/bin/bash -c" in unit
    assert f'if [ -f "{tmp_path}/.config/codex-agent-tracker/env" ]' in unit
    assert f'exec "{tmp_path}/.local/bin/acc" s' in unit
    assert "WantedBy=graphical-session.target" in unit
    calls = call_log.read_text(encoding="utf-8").splitlines()
    assert calls.count("systemctl --user daemon-reload") == 3
    assert calls.count("systemctl --user enable acc-rate-limit-startup.service") == 2
    assert calls.count("systemctl --user disable --now acc-rate-limit-startup.service") == 1
    assert not any("systemctl --user start acc-rate-limit-startup.service" in call for call in calls)
    print(None)
