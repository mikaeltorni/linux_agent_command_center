"""Tests for the shared GNOME hotkey registration helper and its consumers.

The helper is executed for real under bash with a fake ``gsettings`` on PATH,
so the assertions cover the actual dconf list merge instead of source text.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from test_standalone_install_common import installed_tracker_modules

ROOT = Path(__file__).resolve().parents[1]
BASH = "/bin/bash"
HOTKEYS = ROOT / "lib" / "acc_hotkeys.sh"
RATE_LIMIT = ROOT / "lib" / "acc_rate_limit_hotkeys.sh"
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

    Parameters: body - shell snippet appended to the harness; state - temporary directory backing the fake dconf store; extra_lib - optional consumer library to source after the helper.
    Returns: completed subprocess result from bash.
    """
    print(f"body={body!r}, state={state!r}, extra_lib={extra_lib!r}")
    prelude = HARNESS + (f'source "{extra_lib}"\n' if extra_lib else "")
    result = subprocess.run(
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
    print(result)
    return result


SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"


def _list_file(state: Path) -> str:
    """Read the fake dconf custom-keybindings list.

    Parameters: state - temporary directory backing the fake dconf store.
    Returns: raw custom-keybindings list string.
    """
    print(f"state={state!r}")
    result = (state / f"{SCHEMA}.custom-keybindings").read_text(encoding="utf-8")
    print(result)
    return result


def _slot_file(state: Path, path: str, field: str) -> Path:
    """Return the path of one stubbed per-slot field file.

    Parameters: state - temporary directory backing the fake dconf store; path - dconf slot path; field - gsettings key name.
    Returns: path to the stubbed field file.
    """
    print(f"state={state!r}, path={path!r}, field={field!r}")
    slot = f"{SCHEMA}.custom-keybinding:{path}".replace("/", "_")
    result = state / f"{slot}.{field}"
    print(result)
    return result


def test_register_adds_the_slot_and_its_three_fields(tmp_path):
    """Verify a fresh registration appends the path and writes name, binding, and command.

    Parameters: tmp_path - temporary directory fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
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
    print(None)


def test_register_preserves_keybindings_owned_by_other_features(tmp_path):
    """Verify merging never drops a shortcut owned by the user or another feature.

    Parameters: tmp_path - temporary directory fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
    (tmp_path / f"{SCHEMA}.custom-keybindings").write_text(
        "['/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/albert-aring/']",
        encoding="utf-8",
    )
    _bash(
        "acc_hotkey_register \"$(acc_hotkey_key_path acc-rate-limit-show)\" "
        "'ACC Restore' '<Super>dead_acute' '/bin/true'",
        tmp_path,
    )
    listed = _list_file(tmp_path)
    assert "albert-aring" in listed
    assert "acc-rate-limit-show" in listed
    print(None)


def test_registering_twice_does_not_duplicate_the_slot(tmp_path):
    """Verify re-running the installer keeps exactly one slot entry.

    Parameters: tmp_path - temporary directory fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
    call = (
        "acc_hotkey_register \"$(acc_hotkey_key_path acc-rate-limit-hide)\" "
        "'ACC Hide' 'section' '/bin/true'"
    )
    _bash(f"{call}\n{call}", tmp_path)
    assert _list_file(tmp_path).count("acc-rate-limit-hide") == 1
    print(None)


def test_register_updates_the_binding_of_an_existing_slot(tmp_path):
    """Verify a changed binding is written even when the slot already exists.

    Parameters: tmp_path - temporary directory fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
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
    print(None)


def test_unregister_removes_only_the_named_slot(tmp_path):
    """Verify uninstalling one ACC hotkey leaves other shortcuts registered.

    Parameters: tmp_path - temporary directory fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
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
    print(None)


def test_register_reports_missing_gsettings_without_failing(tmp_path):
    """Verify a headless install skips registration without aborting the installer.

    Parameters: tmp_path - temporary directory fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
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
    print(None)


def test_tracker_installs_the_nordic_hotkeys_through_the_shared_helper():
    """Verify the tracker component installs both bindings through the shared module.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    tracker = (ROOT / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    assert 'source "$ACC_TRACKER_LIB_DIR/acc_rate_limit_hotkeys.sh"' in tracker
    assert 'acc_install_rate_limit_window_hotkeys "$bin_dir"' in tracker

    source = (ROOT / "lib" / "acc_rate_limit_hotkeys.sh").read_text(encoding="utf-8")
    assert 'ACC_RATE_LIMIT_HIDE_BINDING="section"' in source
    assert 'ACC_RATE_LIMIT_SHOW_BINDING="<Super>dead_acute"' in source
    assert "acc-rate-limit-windows hide" in source
    assert "acc-rate-limit-windows show" in source
    assert "acc_hotkey_register" in source
    # The wrapper must reach the installed module, not the repository copy.
    assert 'exec python3 "${HOME}/.local/bin/acc_rate_limit_windows.py" "$@"' in source
    print(None)


def test_rate_limit_restore_binding_uses_super_dead_acute_to_preserve_nordic_backtick(tmp_path):
    """Verify rate-limit restore migrates off bare dead_acute to <Super>dead_acute and uninstalls cleanly.

    Parameters: tmp_path - temporary directory fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
    (tmp_path / "bin").mkdir(exist_ok=True)
    _bash(
        "acc_hotkey_register \"$(acc_hotkey_key_path acc-rate-limit-show)\" "
        "'ACC Restore Rate-Limited Windows' 'dead_acute' '/old/acc-rate-limit-windows show'\n"
        f'acc_install_rate_limit_window_hotkeys "{tmp_path}/bin"',
        tmp_path,
        extra_lib=RATE_LIMIT,
    )
    hide_slot = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-rate-limit-hide/"
    show_slot = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-rate-limit-show/"
    listed = _list_file(tmp_path)
    assert listed.count(show_slot) == 1
    assert hide_slot in listed
    assert _slot_file(tmp_path, show_slot, "binding").read_text(encoding="utf-8") == "<Super>dead_acute"
    assert _slot_file(tmp_path, hide_slot, "binding").read_text(encoding="utf-8") == "section"
    assert _slot_file(tmp_path, show_slot, "command").read_text(encoding="utf-8") == (
        f"{tmp_path}/bin/acc-rate-limit-windows show"
    )
    wrapper = tmp_path / "bin/acc-rate-limit-windows"
    assert wrapper.stat().st_mode & 0o111

    _bash(
        f'acc_uninstall_rate_limit_window_hotkeys "{tmp_path}/bin"',
        tmp_path,
        extra_lib=RATE_LIMIT,
    )
    listed_after = _list_file(tmp_path)
    assert show_slot not in listed_after
    assert hide_slot not in listed_after
    assert not wrapper.exists()
    print(None)


def test_uninstall_removes_the_rate_limit_hotkeys():
    """Verify removing the tracker component unregisters both rate-limit shortcuts.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = (ROOT / "lib" / "lifecycle.sh").read_text(encoding="utf-8")
    assert "acc_uninstall_rate_limit_window_hotkeys" in source
    print(None)


def test_installer_sources_the_shared_hotkey_helper():
    """Verify a clean install sources the shared hotkey helper before components run.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = (ROOT / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    assert 'source "$SCRIPT_DIR/lib/acc_hotkeys.sh"' in source
    print(None)


GNOME_SCHEMA = "org.gnome.shell.keybindings"


def _select_slot(number: int) -> str:
    """Return the dconf path of one window-select slot.

    Parameters: number - slot number or named suffix.
    Returns: full dconf path string for the window-select slot.
    """
    print(f"number={number!r}")
    result = (
        "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"
        f"acc-window-select-{number}/"
    )
    print(result)
    return result


def test_window_select_registers_the_full_number_row(tmp_path):
    """Verify Ctrl+Super+1..0 and the Shift row cover terminals 1..20.

    Parameters: tmp_path - temporary directory fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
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
    print(None)


def test_window_select_registers_the_arrow_steps(tmp_path):
    """Verify Ctrl+Super+arrow shortcuts walk the badge grid.

    Parameters: tmp_path - temporary directory fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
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
    print(None)


def test_window_select_wrapper_runs_the_installed_module(tmp_path):
    """Verify the window-select wrapper is executable and invokes the installed module.

    Parameters: tmp_path - temporary directory fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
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
    print(None)


def test_window_select_frees_the_row_from_gnome(tmp_path):
    """Verify GNOME dash new-window bindings are cleared so they do not swallow presses.

    Parameters: tmp_path - temporary directory fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
    (tmp_path / "bin").mkdir(exist_ok=True)
    _bash(
        f'acc_install_window_select_hotkeys "{tmp_path}/bin"',
        tmp_path,
        extra_lib=WINDOW_SELECT,
    )

    for app in range(1, 10):
        stored = tmp_path / f"{GNOME_SCHEMA}.open-new-window-application-{app}"
        assert stored.read_text(encoding="utf-8") == "@as []", app
    print(None)


def test_uninstall_window_select_restores_gnome_and_drops_every_slot(tmp_path):
    """Verify uninstalling window-select restores GNOME bindings and removes every slot.

    Parameters: tmp_path - temporary directory fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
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
    print(None)


def test_window_select_install_preserves_other_shortcuts(tmp_path):
    """Verify installing window-select slots preserves already registered shortcuts.

    Parameters: tmp_path - temporary directory fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
    (tmp_path / "bin").mkdir(exist_ok=True)
    _bash(
        "acc_hotkey_register \"$(acc_hotkey_key_path acc-agent-sessions)\" 'S' '<Super>s' "
        "'/bin/true'\n"
        f'acc_install_window_select_hotkeys "{tmp_path}/bin"',
        tmp_path,
        extra_lib=WINDOW_SELECT,
    )

    assert "acc-agent-sessions" in _list_file(tmp_path)
    print(None)


def test_tracker_installs_the_number_focus_hotkeys_and_modules():
    """Verify the tracker component ships the CLI, state modules, and focus row.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    tracker = (ROOT / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    assert 'source "$ACC_TRACKER_LIB_DIR/acc_window_select_hotkeys.sh"' in tracker
    assert 'acc_install_window_select_hotkeys "$bin_dir"' in tracker
    assert set(("acc_window_index.py", "acc_window_select.py", "acc_unviewed_tasks.py")) <= installed_tracker_modules()

    lifecycle = (ROOT / "lib" / "lifecycle.sh").read_text(encoding="utf-8")
    assert "acc_uninstall_window_select_hotkeys" in lifecycle
    print(None)


def test_unviewed_cycle_binding_install_and_uninstall(tmp_path):
    """Verify the unviewed cycle shares the selector wrapper and uninstalls cleanly.

    Parameters: tmp_path - temporary directory fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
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
    print(None)


def test_unread_chord_preserves_and_restores_gnome_group_alternatives(tmp_path):
    """Verify reserving Super+Above_Tab preserves custom GNOME switch-group alternatives.

    Parameters: tmp_path - temporary directory fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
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
    print(None)


def test_unread_chord_uninstall_preserves_new_user_group_shortcuts(tmp_path):
    """Verify uninstalling the unread chord preserves user-added switch-group shortcuts.

    Parameters: tmp_path - temporary directory fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
    (tmp_path / "bin").mkdir(exist_ok=True)
    group_file = tmp_path / "org.gnome.desktop.wm.keybindings.switch-group"
    group_file.write_text("['<Super>Above_Tab', '<Alt>Above_Tab']")
    _bash(f'acc_install_window_select_hotkeys "{tmp_path}/bin"',
          tmp_path, extra_lib=WINDOW_SELECT)
    group_file.write_text("['<Alt>Above_Tab', '<Control>F7']")
    _bash(f'acc_uninstall_window_select_hotkeys "{tmp_path}/bin"',
          tmp_path, extra_lib=WINDOW_SELECT)
    assert group_file.read_text() == "['<Alt>Above_Tab', '<Control>F7', '<Super>Above_Tab']"
    print(None)


def test_unread_chord_migrates_the_existing_slot_and_preserves_shift_switching(tmp_path):
    """Verify migrating the next-unviewed slot leaves backward switch-group intact.

    Parameters: tmp_path - temporary directory fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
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
    print(None)


def test_invalid_gnome_group_array_is_not_overwritten(tmp_path):
    """Verify an invalid GNOME switch-group value is left untouched and unviewed slot skipped.

    Parameters: tmp_path - temporary directory fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
    (tmp_path / "bin").mkdir(exist_ok=True)
    group_file = tmp_path / "org.gnome.desktop.wm.keybindings.switch-group"
    group_file.write_text("invalid-array")
    _bash(f'acc_install_window_select_hotkeys "{tmp_path}/bin"',
          tmp_path, extra_lib=WINDOW_SELECT)
    assert group_file.read_text() == "invalid-array"
    assert _select_slot("next-unviewed") not in _list_file(tmp_path)
    print(None)
