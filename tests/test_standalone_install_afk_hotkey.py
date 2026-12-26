"""test_standalone_install checks: afk_hotkey scenarios (split from tests/test_standalone_install.py)."""

from __future__ import annotations
import ast
import json
import os
import re
import shutil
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


def test_afk_indicator_installs_status_hotkey_launcher_and_slot(tmp_path):
    """Register the AFK status hotkey slot with the env-configured binding.

    Parameters: tmp_path - isolated target home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    shell = r'''
set -euo pipefail
TARGET_HOME="$1"
TARGET_USER=test-user
SCRIPT_DIR="$2"
mkdir -p "$TARGET_HOME/stub-bin"
printf '%s\n' '#!/usr/bin/env bash' 'if [ "${1:-}" = "-c" ]; then exit 0; fi' 'exec /usr/bin/python3 "$@"' > "$TARGET_HOME/stub-bin/python3"
chmod +x "$TARGET_HOME/stub-bin/python3"
export PATH="$TARGET_HOME/stub-bin:$PATH"
source "$SCRIPT_DIR/lib/acc_hotkeys.sh"
acc_hotkey_register() { printf 'register|%s|%s|%s|%s\n' "$1" "$2" "$3" "$4" >> "$TARGET_HOME/hotkey-calls"; }
acc_hotkey_unregister() { printf 'unregister|%s\n' "$1" >> "$TARGET_HOME/hotkey-calls"; }
source "$SCRIPT_DIR/lib/afk_indicator.sh"
run_as_target() { local status=0; "$@" || status=$?; return "$status"; }
systemctl() { printf '%s\n' "$*" >> "$TARGET_HOME/service-calls"; return 0; }
reload_systemd_daemon() { :; }
enable_systemd_service() { :; }
msg() { printf 'msg: %s\n' "$*" >&2; }
note_sudo_required() { :; }
export ACC_AFK_STATUS_HOTKEY="<Super>b"
configure_afk_indicator
test -x "$TARGET_HOME/.local/bin/acc-afk-hotkey"
test -f "$TARGET_HOME/.local/bin/acc-afk-indicator"
test -x "$TARGET_HOME/.local/bin/acc-afk-windows"
cmp "$SCRIPT_DIR/target/release/acc-afk-windows" "$TARGET_HOME/.local/bin/acc-afk-windows"
test ! -e "$TARGET_HOME/.local/bin/afk_windows.py"
cp "$TARGET_HOME/.local/bin/acc-afk-status" "$TARGET_HOME/launcher-copy"
uninstall_afk_indicator
test ! -e "$TARGET_HOME/.local/bin/acc-afk-windows"
test ! -e "$TARGET_HOME/.local/bin/afk_windows.py"
'''
    result = subprocess.run(
        ["bash", "-c", shell, "afk-hotkey", str(tmp_path), str(ROOT_DIR)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    bin_dir = tmp_path / ".local" / "bin"
    launcher = (tmp_path / "launcher-copy").read_text(encoding="utf-8")
    assert "--show" in launcher and "afk-show.pid" in launcher
    # The launcher must pick a tkinter-capable interpreter, not rely on the
    # shebang (system python3 often lacks python3-tk).
    assert "import tkinter" in launcher and '"$afk_python"' in launcher and ".venv/bin/python3" in launcher
    key_path = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-afk-status/"
    calls = (tmp_path / "hotkey-calls").read_text(encoding="utf-8").splitlines()
    assert calls == [
        f"register|{key_path}|ACC AFK Status|<Super>b|/bin/bash {bin_dir}/acc-afk-status",
        f"unregister|{key_path}",
    ], calls
    settings = json.loads((tmp_path / ".local/state/codex-agent-tracker/settings.json").read_text(encoding="utf-8"))
    assert settings["afk_status_hotkey"] == "<Super>b"
    assert not (bin_dir / "acc-afk-status").exists()
    print(None)


def test_afk_indicator_default_binding_scans_free_super_letter(tmp_path):
    """Fall back to the scanned closest free <Super><letter> (d is reserved for hide-all-windows).

    Parameters: tmp_path - isolated target home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    shell = r'''
set -euo pipefail
TARGET_HOME="$1"
TARGET_USER=test-user
SCRIPT_DIR="$2"
mkdir -p "$TARGET_HOME/stub-bin" "$TARGET_HOME/fake-bin"
printf '%s\n' '#!/usr/bin/env bash' 'if [ "${1:-}" = "-c" ]; then exit 0; fi' 'exec /usr/bin/python3 "$@"' > "$TARGET_HOME/stub-bin/python3"
chmod +x "$TARGET_HOME/stub-bin/python3"
# gsettings stub: the same plain <Super><letter> set as the live system, so d is free.
cat > "$TARGET_HOME/fake-bin/gsettings" <<'STUB'
#!/usr/bin/env bash
if [ "$1" = "list-recursively" ]; then
  for L in a c e l m n o p q r s v w x z; do printf "k ['<Super>%s']\n" "$L"; done
  exit 0
fi
printf "@as []\n"
STUB
chmod +x "$TARGET_HOME/fake-bin/gsettings"
export PATH="$TARGET_HOME/stub-bin:$TARGET_HOME/fake-bin:$PATH"
source "$SCRIPT_DIR/lib/acc_hotkeys.sh"
acc_hotkey_register() { printf 'register|%s|%s|%s|%s\n' "$1" "$2" "$3" "$4" >> "$TARGET_HOME/hotkey-calls"; }
source "$SCRIPT_DIR/lib/afk_indicator.sh"
run_as_target() { local status=0; "$@" || status=$?; return "$status"; }
systemctl() { return 0; }
reload_systemd_daemon() { :; }
enable_systemd_service() { :; }
msg() { :; }
note_sudo_required() { :; }
unset ACC_AFK_STATUS_HOTKEY
configure_afk_indicator
'''
    result = subprocess.run(
        ["bash", "-c", shell, "afk-default", str(tmp_path), str(ROOT_DIR)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    calls = (tmp_path / "hotkey-calls").read_text(encoding="utf-8").splitlines()
    assert len(calls) == 1 and calls[0].split("|")[3] == "<Super>f", calls
    settings = json.loads((tmp_path / ".local/state/codex-agent-tracker/settings.json").read_text(encoding="utf-8"))
    assert settings["afk_status_hotkey"] == "<Super>f"
    print(None)


def test_afk_status_launcher_runs_show_with_tkinter_capable_python(tmp_path):
    """Run the generated AFK launcher with either Python candidate providing Tk.

    Parameters: tmp_path - isolated home and tracker state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "home"
    (home / ".local" / "bin").mkdir(parents=True)
    (home / "projects" / "fake" / ".venv" / "bin").mkdir(parents=True)
    venv_py = home / "projects" / "fake" / ".venv" / "bin" / "python3"
    shell = r'''
set -euo pipefail
TARGET_HOME="$1"
TARGET_USER=test-user
SCRIPT_DIR="$2"
source "$SCRIPT_DIR/lib/acc_hotkeys.sh"
acc_hotkey_register() { :; }
acc_hotkey_unregister() { :; }
source "$SCRIPT_DIR/lib/afk_indicator.sh"
run_as_target() { local status=0; "$@" || status=$?; return "$status"; }
systemctl() { return 0; }
reload_systemd_daemon() { :; }
enable_systemd_service() { :; }
msg() { :; }
note_sudo_required() { :; }
id() { if [ "$1" = "-u" ]; then printf '1000\n'; else command id "$@"; fi; }
unset ACC_AFK_STATUS_HOTKEY
configure_afk_indicator
'''
    venv_bin = str(Path(sys.executable).parent)
    result = subprocess.run(
        ["bash", "-c", shell, "afk-launcher", str(home), str(ROOT_DIR)],
        capture_output=True, text=True, check=False,
        env={**os.environ, "PATH": f"{venv_bin}:{Path(shutil.which('cargo')).parent}:/usr/bin:/bin"},
    )
    assert result.returncode == 0, result.stderr
    launcher = home / ".local" / "bin" / "acc-afk-status"
    assert launcher.is_file()
    indicator = home / ".local" / "bin" / "acc-afk-indicator"
    indicator.write_text(
        'import sys\nfrom pathlib import Path\n'
        'with (Path.home() / "record").open("a") as log:\n'
        '    print("SHOW", *sys.argv[1:], file=log)\n',
        encoding="utf-8",
    )
    preferred = indicator.with_name("python3")
    for candidate, label in ((preferred, "preferred"), (venv_py, "fallback")):
        candidate.write_text(
            "#!/usr/bin/env bash\n"
            f'if [ "${{1:-}}" = "-c" ]; then [ "$ACC_TEST_TK" = {label} ]; exit $?; fi\n'
            f'printf "PYTHON {label}\\n" >> "$HOME/record"\n'
            'exec "$ACC_TEST_PYTHON" "$@"\n',
            encoding="utf-8",
        )
        candidate.chmod(0o755)

    record = home / "record"
    for expected in ("preferred", "fallback"):
        record.unlink(missing_ok=True)
        run = subprocess.run(
            ["/bin/bash", str(launcher)], timeout=5, capture_output=True, text=True,
            env={"HOME": str(home), "PATH": os.defpath, "ACC_TEST_TK": expected,
                 "ACC_TEST_PYTHON": sys.executable},
        )
        assert run.returncode == 0, (expected, run.stderr)
        assert record.read_text(encoding="utf-8").splitlines() == [f"PYTHON {expected}", "SHOW --show"]
    print(None)
