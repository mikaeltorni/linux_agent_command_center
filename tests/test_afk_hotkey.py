"""Public checks for the AFK status hotkey resolver."""
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "acc_afk_hotkey.py"


def _load():
    """Load the resolver module from its script path.

    Parameters: none.
    Returns: the imported module.
    """
    print("parameters=none")
    spec = importlib.util.spec_from_file_location("acc_afk_hotkey", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    print(module)
    return module


LIST_RECURSIVELY = """org.gnome.Shell.Keybindings toggle-message-tray ['<Super>v', '<Super>m']
org.gnome.desktop.wm.keybindings switch-to-workspace-1 ['<Super>1']
org.gnome.desktop.wm.keybindings show-desktop ['<Super>d2']
org.gnome.settings-daemon.plugins.media-keys custom-keybindings ['/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-agent-sessions/', '/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-window-select-1/']
org.gnome.desktop.wm.keybindings panel-main-menu ['<Super><Shift>a', '<Alt>F2']
"""

CUSTOM_LIST = "['/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-agent-sessions/', '/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-window-select-1/', '/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-afk-status/']"


def _fake_run(outputs):
    """Build a fake subprocess runner keyed by gsettings arguments.

    Parameters: outputs - mapping from joined gsettings arguments to stdout.
    Returns: a runner callable returning SimpleNamespace results.
    """
    print(f"outputs={outputs}")

    def run(cmd, **kwargs):
        """Return the canned stdout for the requested gsettings call.

        Parameters: cmd - full command list; kwargs - runner options.
        Returns: a CompletedProcess-like namespace.
        """
        print(f"cmd={cmd} kwargs={kwargs}")
        key = " ".join(cmd[1:])
        result = SimpleNamespace(stdout=outputs.get(key, ""), returncode=0)
        print(result)
        return result

    print(run)
    return run


def test_split_binding_and_super_letter():
    """Classify accelerators into modifiers plus key and detect Super letters.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    module = _load()
    assert module.split_binding("<Ctrl><Super>1") == (frozenset({"Ctrl", "Super"}), "1")
    assert module.split_binding("<Super>d") == (frozenset({"Super"}), "d")
    assert module.split_binding("<Super>") == (frozenset({"Super"}), "")
    assert module.super_letter_of("<Super>s") == "s"
    assert module.super_letter_of("<Super><Shift>a") == "a"
    assert module.super_letter_of("<Ctrl><Super>1") is None
    assert module.super_letter_of("<Super>") is None
    assert module.super_letter_of("<Super>Above_Tab") is None
    assert module.super_letter_of("aring") is None
    print(None)


def test_collect_bindings_includes_custom_slots():
    """Merge list-recursively values with every custom keybinding slot binding.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    module = _load()
    outputs = {
        "list-recursively": LIST_RECURSIVELY,
        f"get {module.MEDIA_KEYS_SCHEMA} {module.CUSTOM_KEYBINDINGS_KEY}": CUSTOM_LIST,
        f"get {module.MEDIA_KEYS_SCHEMA}.custom-keybinding:/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-agent-sessions/ binding": "'<Super>s'",
        f"get {module.MEDIA_KEYS_SCHEMA}.custom-keybinding:/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-window-select-1/ binding": "'<Control><Super>1'",
        f"get {module.MEDIA_KEYS_SCHEMA}.custom-keybinding:{module.OWN_SLOT} binding": "'<Super>f'",
    }
    bindings = module.collect_bindings(_fake_run(outputs))
    assert "<Super>s" in bindings and "<Control><Super>1" in bindings and "<Super>v" in bindings
    letters = module.used_super_letters(bindings)
    # The feature's own slot never counts as "in use" when scanning for a free key.
    assert letters == {"v", "m", "s", "a"}, letters
    assert "f" not in letters
    print(None)


def test_closest_free_letter_uses_keyboard_distance():
    """Pick the physically closest unused letter to the left Super key.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    module = _load()
    assert module.closest_free_super_letter(set()) == "x"
    assert module.closest_free_super_letter({"x", "z", "c", "v", "s", "a", "w", "e", "d"}) == "f"
    # <Super>d is reserved for the system hide-all-windows hotkey even when no
    # gsettings binding lists it.
    assert module.RESERVED_SUPER_LETTERS == frozenset({"d"})
    assert module.reserved_super_letter_of("<Super>d") == "d"
    assert module.reserved_super_letter_of("<Super>D") == "d"
    assert module.reserved_super_letter_of("<Super>f") is None
    assert module.reserved_super_letter_of("<Ctrl><Super>d") is None
    assert module.closest_free_super_letter({"x", "z", "c", "v", "s", "a", "w", "e", "f"}) == "g"
    try:
        module.closest_free_super_letter(set(module.LETTER_POSITIONS) - {"d"})
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError when only the reserved letter is free")
    assert module.letter_distance("d") < module.letter_distance("s") < module.letter_distance("b")
    print(None)


def test_default_binding_matches_live_scan():
    """Return <Super>f for the live system profile, skipping the reserved <Super>d.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    module = _load()
    used = {"a", "c", "e", "l", "m", "n", "o", "p", "q", "r", "s", "v", "w", "x", "z"}
    assert module.default_binding(used) == "<Super>f"
    assert module.default_binding(used | {"d"}) == "<Super>f"
    print(None)


def test_normalize_and_validate_binding():
    """Accept friendly and GTK forms, reject malformed bindings.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    module = _load()
    assert module.require_valid_binding("super+d") == "<Super>d"
    assert module.require_valid_binding("<Super>D") == "<Super>D"
    assert module.require_valid_binding("ctrl+super+shift+1") == "<Control><Super><Shift>1"
    for bad in ("", "super+", "<Super", "<Super> "):
        try:
            module.require_valid_binding(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted invalid binding {bad!r}")
    print(None)


def test_resolve_binding_priority_order():
    """Prefer the env override, then the persisted value, then the scan.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    module = _load()
    used = {"a", "c", "e", "l", "m", "n", "o", "p", "q", "r", "s", "v", "w", "x", "z"}
    assert module.resolve_binding("super+b", None, used) == "<Super>b"
    assert module.resolve_binding("<Super>b", None, used) == "<Super>b"
    assert module.resolve_binding("auto", "<Super>t", used) == "<Super>t"
    assert module.resolve_binding("", "<Super>t", used) == "<Super>t"
    assert module.resolve_binding("", None, used) == "<Super>f"
    assert module.resolve_binding("", "not a binding <", used) == "<Super>f"
    # A persisted or requested <Super>d is reserved for hide-all-windows: the
    # persisted value falls through to the scan, an explicit env value raises.
    assert module.resolve_binding("", "<Super>d", used) == "<Super>f"
    for bad_env in ("<Super>d", "super+d"):
        try:
            module.resolve_binding(bad_env, None, used)
        except ValueError:
            pass
        else:
            raise AssertionError(f"reserved env binding {bad_env!r} must raise")
    try:
        module.resolve_binding("<broken", None, used)
    except ValueError:
        pass
    else:
        raise AssertionError("invalid explicit env binding must raise")
    print(None)


def test_persist_binding_preserves_other_settings(tmp_path):
    """Store afk_status_hotkey without dropping unrelated settings.

    Parameters: tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    module = _load()
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"afk_timeout_seconds": 60, "other": True}))
    assert module.persist_binding(settings, "super+t") == "<Super>t"
    document = json.loads(settings.read_text())
    assert document["afk_status_hotkey"] == "<Super>t"
    assert document["afk_timeout_seconds"] == 60 and document["other"] is True
    assert module.read_persisted_binding(settings) == "<Super>t"
    settings.write_text("{broken")
    assert module.read_persisted_binding(settings) is None
    assert module.persist_binding(settings, "<Super>y") == "<Super>y"
    assert json.loads(settings.read_text())["afk_status_hotkey"] == "<Super>y"
    print(None)


def test_main_default_and_scan_with_fake_gsettings(capsys):
    """Drive the public CLI entrypoints with a canned gsettings runner.

    Parameters: capsys - captured output.
    Returns: None.
    """
    print(f"capsys={capsys}")
    module = _load()
    outputs = {
        "list-recursively": LIST_RECURSIVELY,
        f"get {module.MEDIA_KEYS_SCHEMA} {module.CUSTOM_KEYBINDINGS_KEY}": CUSTOM_LIST,
        f"get {module.MEDIA_KEYS_SCHEMA}.custom-keybinding:/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-agent-sessions/ binding": "'<Super>s'",
        f"get {module.MEDIA_KEYS_SCHEMA}.custom-keybinding:/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-window-select-1/ binding": "'<Control><Super>1'",
    }
    run = _fake_run(outputs)
    assert module.main(["scan"], run=run) == 0
    scan_lines = capsys.readouterr().out.strip().splitlines()
    assert scan_lines[-5:-1] == ["a", "m", "s", "v"] and scan_lines[-1] == "0"
    assert module.main(["default"], run=run) == 0
    default_lines = capsys.readouterr().out.strip().splitlines()
    assert default_lines[-2] == "<Super>x" and default_lines[-1] == "0"
    print(None)


def test_main_resolve_honors_env_and_settings(tmp_path, monkeypatch, capsys):
    """Resolve through env override and persisted settings from the CLI.

    Parameters: tmp_path - isolated state dir; monkeypatch - env patcher; capsys - captured output.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} capsys={capsys}")
    module = _load()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    run = _fake_run({"list-recursively": LIST_RECURSIVELY, f"get {module.MEDIA_KEYS_SCHEMA} {module.CUSTOM_KEYBINDINGS_KEY}": "@as []"})
    monkeypatch.setenv("ACC_AFK_STATUS_HOTKEY", "super+t")
    assert module.main(["resolve"], run=run) == 0
    assert "<Super>t" in capsys.readouterr().out.strip().splitlines()
    monkeypatch.setenv("ACC_AFK_STATUS_HOTKEY", "")
    assert module.main(["persist", "<Super>y"], run=run) == 0
    capsys.readouterr()
    assert module.main(["resolve"], run=run) == 0
    assert "<Super>y" in capsys.readouterr().out.strip().splitlines()
    assert json.loads((tmp_path / "settings.json").read_text())["afk_status_hotkey"] == "<Super>y"
    print(None)
