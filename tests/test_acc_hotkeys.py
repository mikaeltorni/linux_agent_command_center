"""Tests for the shared GNOME hotkey registration helper and its consumers.

The helper is executed for real under bash with a fake ``gsettings`` on PATH,
so the assertions cover the actual dconf list merge instead of source text.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASH = "/bin/bash"
HOTKEYS = ROOT / "lib" / "acc_hotkeys.sh"
WINDOW_SELECT = ROOT / "lib" / "acc_window_select_hotkeys.sh"

# A stub gsettings storing the keybinding list and every per-slot write in a
# flat state directory (slot paths flattened with ``_``), plus the
# run_as_target/msg shims installer libs expect.
HARNESS = r"""
set -euo pipefail
export PATH="$STATE/bin:$PATH"
mkdir -p "$STATE/bin"
cat > "$STATE/bin/gsettings" <<'STUB'
#!/usr/bin/env bash
state="$GS_STATE"
key="${2//\//_}"
case "$1" in
  get)
    file="$state/${key}.${3}"
    if [ -f "$file" ]; then cat "$file"; else echo "@as []"; fi ;;
  set)
    printf '%s' "$4" > "$state/${key}.${3}" ;;
  reset-recursively)
    rm -f "$state/${key}."* ;;
  reset)
    rm -f "$state/${key}.${3}" ;;
esac
STUB
chmod +x "$STATE/bin/gsettings"
export GS_STATE="$STATE"
run_as_target() { "$@"; }
msg() { printf 'MSG %s\n' "$*"; }
source "$HOTKEYS"
"""


def _bash(body: str, state: Path, *, extra_lib: Path | None = None) -> subprocess.CompletedProcess:
    """Run one harness snippet with the helper sourced and a fake gsettings.

    Args:
        body: Shell snippet appended to the harness.
        state: Temporary directory backing the fake dconf store.
        extra_lib: Optional consumer library to source after the helper.
    """
    prelude = HARNESS + (f'source "{extra_lib}"\n' if extra_lib else "")
    return subprocess.run(
        [BASH, "-c", prelude + body],
        capture_output=True,
        text=True,
        env={
            "PATH": "/usr/bin:/bin",
            "STATE": str(state),
            "HOTKEYS": str(HOTKEYS),
        },
        check=True,
    )


SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"


def _list_file(state: Path) -> str:
    """Read the fake dconf custom-keybindings list."""
    return (state / f"{SCHEMA}.custom-keybindings").read_text(encoding="utf-8")


def _slot_file(state: Path, path: str, field: str) -> Path:
    """Path of one stubbed per-slot field file (slot path flattened)."""
    slot = f"{SCHEMA}.custom-keybinding:{path}".replace("/", "_")
    return state / f"{slot}.{field}"


def test_register_adds_the_slot_and_its_three_fields(tmp_path):
    """A fresh registration appends the path and writes name/binding/command."""
    _bash(
        "acc_hotkey_register \"$(acc_hotkey_key_path acc-rate-limit-hide)\" "
        "'ACC Hide' 'section' '/home/u/.local/bin/acc-rate-limit-windows hide'",
        tmp_path,
    )
    path = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-rate-limit-hide/"
    assert _list_file(tmp_path) == f"['{path}']"
    assert _slot_file(tmp_path, path, "binding").read_text(encoding="utf-8") == "section"
    assert _slot_file(tmp_path, path, "name").read_text(encoding="utf-8") == "ACC Hide"
    assert _slot_file(tmp_path, path, "command").read_text(encoding="utf-8").endswith("hide")


def test_register_preserves_keybindings_owned_by_other_features(tmp_path):
    """Merging never drops a shortcut the user or another feature registered."""
    (tmp_path / f"{SCHEMA}.custom-keybindings").write_text(
        "['/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/albert-aring/']",
        encoding="utf-8",
    )
    _bash(
        "acc_hotkey_register \"$(acc_hotkey_key_path acc-rate-limit-show)\" "
        "'ACC Restore' 'dead_acute' '/bin/true'",
        tmp_path,
    )
    listed = _list_file(tmp_path)
    assert "albert-aring" in listed
    assert "acc-rate-limit-show" in listed


def test_registering_twice_does_not_duplicate_the_slot(tmp_path):
    """Re-running the installer keeps exactly one entry (idempotence)."""
    call = (
        "acc_hotkey_register \"$(acc_hotkey_key_path acc-rate-limit-hide)\" "
        "'ACC Hide' 'section' '/bin/true'"
    )
    _bash(f"{call}\n{call}", tmp_path)
    assert _list_file(tmp_path).count("acc-rate-limit-hide") == 1


def test_register_updates_the_binding_of_an_existing_slot(tmp_path):
    """A changed binding is written even though the slot already exists."""
    _bash(
        "acc_hotkey_register \"$(acc_hotkey_key_path acc-rate-limit-hide)\" 'ACC Hide' "
        "'section' '/bin/true'\n"
        "acc_hotkey_register \"$(acc_hotkey_key_path acc-rate-limit-hide)\" 'ACC Hide' "
        "'<Super>section' '/bin/true'",
        tmp_path,
    )
    path = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-rate-limit-hide/"
    binding = _slot_file(tmp_path, path, "binding").read_text(encoding="utf-8")
    assert binding == "<Super>section"


def test_unregister_removes_only_the_named_slot(tmp_path):
    """Uninstalling one ACC hotkey leaves the other shortcuts registered."""
    _bash(
        "acc_hotkey_register \"$(acc_hotkey_key_path acc-agent-sessions)\" 'S' '<Super>s' "
        "'/bin/true'\n"
        "acc_hotkey_register \"$(acc_hotkey_key_path acc-rate-limit-hide)\" 'H' 'section' "
        "'/bin/true'\n"
        "acc_hotkey_unregister \"$(acc_hotkey_key_path acc-rate-limit-hide)\"",
        tmp_path,
    )
    listed = _list_file(tmp_path)
    assert "acc-agent-sessions" in listed
    assert "acc-rate-limit-hide" not in listed


def test_register_reports_missing_gsettings_without_failing(tmp_path):
    """A headless install skips registration instead of aborting the installer."""
    result = subprocess.run(
        [
            BASH,
            "-c",
            "run_as_target() { \"$@\"; }\nmsg() { printf 'MSG %s\\n' \"$*\"; }\n"
            f"source {HOTKEYS}\n"
            "acc_hotkey_register /slot/ 'ACC Hide' 'section' '/bin/true' || echo SKIPPED",
        ],
        capture_output=True,
        text=True,
        env={"PATH": str(tmp_path)},
        check=True,
    )
    assert "SKIPPED" in result.stdout
    assert "skipped 'ACC Hide' hotkey registration" in result.stdout


def test_tracker_installs_the_nordic_hotkeys_through_the_shared_helper():
    """The tracker component installs both bindings through the shared module."""
    tracker = (ROOT / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    assert 'source "$ACC_TRACKER_LIB_DIR/acc_rate_limit_hotkeys.sh"' in tracker
    assert 'acc_install_rate_limit_window_hotkeys "$bin_dir"' in tracker

    source = (ROOT / "lib" / "acc_rate_limit_hotkeys.sh").read_text(encoding="utf-8")
    assert 'ACC_RATE_LIMIT_HIDE_BINDING="section"' in source
    assert 'ACC_RATE_LIMIT_SHOW_BINDING="dead_acute"' in source
    assert "acc-rate-limit-windows hide" in source
    assert "acc-rate-limit-windows show" in source
    assert "acc_hotkey_register" in source
    # The wrapper must reach the installed module, not the repository copy.
    assert 'exec python3 "${HOME}/.local/bin/acc_rate_limit_windows.py" "$@"' in source


def test_uninstall_removes_the_rate_limit_hotkeys():
    """Removing the tracker component takes both shortcuts with it."""
    source = (ROOT / "lib" / "lifecycle.sh").read_text(encoding="utf-8")
    assert "acc_uninstall_rate_limit_window_hotkeys" in source


def test_installer_sources_the_shared_hotkey_helper():
    """A clean install has the helper available before the components run."""
    source = (ROOT / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    assert 'source "$SCRIPT_DIR/lib/acc_hotkeys.sh"' in source


GNOME_SCHEMA = "org.gnome.shell.keybindings"


def _select_slot(number: int) -> str:
    """Return the dconf path of one number-focus slot."""
    return (
        "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"
        f"acc-window-select-{number}/"
    )


def test_window_select_registers_the_full_number_row(tmp_path):
    """Ctrl+Super+1..0 and the Shift row cover terminals 1..20."""
    (tmp_path / "bin").mkdir(exist_ok=True)
    _bash(
        f'acc_install_window_select_hotkeys "{tmp_path}/bin"',
        tmp_path,
        extra_lib=WINDOW_SELECT,
    )

    listed = _list_file(tmp_path)
    for number in range(1, 21):
        assert _select_slot(number) in listed, number
    assert (
        _slot_file(tmp_path, _select_slot(1), "binding").read_text(encoding="utf-8")
        == "<Control><Super>1"
    )
    # Key `0` is the tenth badge, not badge zero.
    assert (
        _slot_file(tmp_path, _select_slot(10), "binding").read_text(encoding="utf-8")
        == "<Control><Super>0"
    )
    assert (
        _slot_file(tmp_path, _select_slot(11), "binding").read_text(encoding="utf-8")
        == "<Shift><Control><Super>1"
    )
    assert (
        _slot_file(tmp_path, _select_slot(20), "binding").read_text(encoding="utf-8")
        == "<Shift><Control><Super>0"
    )
    command = _slot_file(tmp_path, _select_slot(7), "command").read_text(encoding="utf-8")
    assert command == f"{tmp_path}/bin/acc-window-select 7"


def test_window_select_registers_the_arrow_steps(tmp_path):
    """Ctrl+Super+<arrow> walks the same grid the badges number."""
    (tmp_path / "bin").mkdir(exist_ok=True)
    _bash(
        f'acc_install_window_select_hotkeys "{tmp_path}/bin"',
        tmp_path,
        extra_lib=WINDOW_SELECT,
    )

    listed = _list_file(tmp_path)
    expected = {
        "left": "<Control><Super>Left",
        "right": "<Control><Super>Right",
        "up": "<Control><Super>Up",
        "down": "<Control><Super>Down",
    }
    for direction, binding in expected.items():
        slot = _select_slot(f"move-{direction}")
        assert slot in listed, direction
        assert (
            _slot_file(tmp_path, slot, "binding").read_text(encoding="utf-8") == binding
        )
        assert _slot_file(tmp_path, slot, "command").read_text(encoding="utf-8") == (
            f"{tmp_path}/bin/acc-window-select --move {direction}"
        )


def test_window_select_wrapper_runs_the_installed_module(tmp_path):
    """The hotkey wrapper is executable and reaches ~/.local/bin, not the repo."""
    (tmp_path / "bin").mkdir(exist_ok=True)
    _bash(
        f'acc_install_window_select_hotkeys "{tmp_path}/bin"',
        tmp_path,
        extra_lib=WINDOW_SELECT,
    )

    wrapper = tmp_path / "bin/acc-window-select"
    assert wrapper.stat().st_mode & 0o111
    body = wrapper.read_text(encoding="utf-8")
    assert 'exec python3 "${HOME}/.local/bin/acc_window_select.py" "$@"' in body


def test_window_select_frees_the_row_from_gnome(tmp_path):
    """GNOME's dash "new window of app N" would swallow the presses."""
    (tmp_path / "bin").mkdir(exist_ok=True)
    _bash(
        f'acc_install_window_select_hotkeys "{tmp_path}/bin"',
        tmp_path,
        extra_lib=WINDOW_SELECT,
    )

    for app in range(1, 10):
        stored = tmp_path / f"{GNOME_SCHEMA}.open-new-window-application-{app}"
        assert stored.read_text(encoding="utf-8") == "@as []", app


def test_uninstall_window_select_restores_gnome_and_drops_every_slot(tmp_path):
    """Removing the component gives Ctrl+Super+<number> back to GNOME."""
    (tmp_path / "bin").mkdir(exist_ok=True)
    _bash(
        f'acc_install_window_select_hotkeys "{tmp_path}/bin"\n'
        f'acc_uninstall_window_select_hotkeys "{tmp_path}/bin"',
        tmp_path,
        extra_lib=WINDOW_SELECT,
    )

    listed = _list_file(tmp_path)
    for number in range(1, 21):
        assert _select_slot(number) not in listed, number
    for direction in ("left", "right", "up", "down"):
        assert _select_slot(f"move-{direction}") not in listed, direction
    assert not (tmp_path / "bin/acc-window-select").exists()
    for app in range(1, 10):
        assert not (tmp_path / f"{GNOME_SCHEMA}.open-new-window-application-{app}").exists()


def test_window_select_install_preserves_other_shortcuts(tmp_path):
    """Twenty new slots must not drop the shortcuts already registered."""
    (tmp_path / "bin").mkdir(exist_ok=True)
    _bash(
        "acc_hotkey_register \"$(acc_hotkey_key_path acc-agent-sessions)\" 'S' '<Super>s' "
        "'/bin/true'\n"
        f'acc_install_window_select_hotkeys "{tmp_path}/bin"',
        tmp_path,
        extra_lib=WINDOW_SELECT,
    )

    assert "acc-agent-sessions" in _list_file(tmp_path)


def test_tracker_installs_the_number_focus_hotkeys_and_modules():
    """The tracker component ships the CLI, its state module, and the row."""
    tracker = (ROOT / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    assert 'source "$ACC_TRACKER_LIB_DIR/acc_window_select_hotkeys.sh"' in tracker
    assert 'acc_install_window_select_hotkeys "$bin_dir"' in tracker
    for module in ("acc_window_index.py", "acc_window_select.py", "acc_unviewed_tasks.py"):
        assert f'"$bin_dir/{module}"' in tracker, module

    lifecycle = (ROOT / "lib" / "lifecycle.sh").read_text(encoding="utf-8")
    assert "acc_uninstall_window_select_hotkeys" in lifecycle


def test_unviewed_cycle_binding_install_and_uninstall(tmp_path):
    """The cycle shares the selector wrapper and is removed with its component."""
    (tmp_path / "bin").mkdir(exist_ok=True)
    _bash(f'acc_install_window_select_hotkeys "{tmp_path}/bin"',
          tmp_path, extra_lib=WINDOW_SELECT)
    slot = _select_slot("next-unviewed")
    assert slot in _list_file(tmp_path)
    assert _slot_file(tmp_path, slot, "binding").read_text() == "<Super>Above_Tab"
    assert _slot_file(tmp_path, slot, "command").read_text() == (
        f"{tmp_path}/bin/acc-window-select --next-unviewed")
    _bash(f'acc_uninstall_window_select_hotkeys "{tmp_path}/bin"',
          tmp_path, extra_lib=WINDOW_SELECT)
    assert slot not in _list_file(tmp_path)


def test_unread_chord_preserves_and_restores_gnome_group_alternatives(tmp_path):
    """Reserve only the matching Super chord, without losing custom alternatives."""
    (tmp_path / "bin").mkdir(exist_ok=True)
    original = "['<Super>Above_Tab', '<Alt>Above_Tab', '<Control>F6']"
    group_file = tmp_path / "org.gnome.desktop.wm.keybindings.switch-group"
    group_file.write_text(original)
    # A repeated install must preserve the pre-ACC restoration value.
    _bash(f'acc_install_window_select_hotkeys "{tmp_path}/bin"\n'
          f'acc_install_window_select_hotkeys "{tmp_path}/bin"',
          tmp_path, extra_lib=WINDOW_SELECT)
    assert group_file.read_text() == "['<Alt>Above_Tab', '<Control>F6']"
    _bash(f'acc_uninstall_window_select_hotkeys "{tmp_path}/bin"',
          tmp_path, extra_lib=WINDOW_SELECT)
    assert group_file.read_text() == original


def test_unread_chord_uninstall_preserves_new_user_group_shortcuts(tmp_path):
    (tmp_path / "bin").mkdir(exist_ok=True)
    group_file = tmp_path / "org.gnome.desktop.wm.keybindings.switch-group"
    group_file.write_text("['<Super>Above_Tab', '<Alt>Above_Tab']")
    _bash(f'acc_install_window_select_hotkeys "{tmp_path}/bin"',
          tmp_path, extra_lib=WINDOW_SELECT)
    group_file.write_text("['<Alt>Above_Tab', '<Control>F7']")
    _bash(f'acc_uninstall_window_select_hotkeys "{tmp_path}/bin"',
          tmp_path, extra_lib=WINDOW_SELECT)
    assert group_file.read_text() == "['<Alt>Above_Tab', '<Control>F7', '<Super>Above_Tab']"


def test_unread_chord_migrates_the_existing_slot_and_preserves_shift_switching(tmp_path):
    (tmp_path / "bin").mkdir(exist_ok=True)
    backwards = tmp_path / "org.gnome.desktop.wm.keybindings.switch-group-backward"
    original = "['<Shift><Super>Above_Tab', '<Shift><Alt>Above_Tab']"
    backwards.write_text(original)
    _bash('acc_hotkey_register "$(acc_window_select_slot next-unviewed)" '
          '\'ACC old cycle\' \'<Control><Super>n\' \'old-command\'\n'
          f'acc_install_window_select_hotkeys "{tmp_path}/bin"',
          tmp_path, extra_lib=WINDOW_SELECT)
    slot = _select_slot("next-unviewed")
    assert _list_file(tmp_path).count(slot) == 1
    assert _slot_file(tmp_path, slot, "binding").read_text() == "<Super>Above_Tab"
    assert backwards.read_text() == original


def test_invalid_gnome_group_array_is_not_overwritten(tmp_path):
    (tmp_path / "bin").mkdir(exist_ok=True)
    group_file = tmp_path / "org.gnome.desktop.wm.keybindings.switch-group"
    group_file.write_text("invalid-array")
    _bash(f'acc_install_window_select_hotkeys "{tmp_path}/bin"',
          tmp_path, extra_lib=WINDOW_SELECT)
    assert group_file.read_text() == "invalid-array"
    assert _select_slot("next-unviewed") not in _list_file(tmp_path)
