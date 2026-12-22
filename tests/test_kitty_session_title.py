"""Exercise the silent Kitty title helper without opening a terminal."""

import runpy
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from test_standalone_install_common import installed_tracker_modules


def test_kitty_title_updates_locked_os_window_and_only_target(tmp_path, monkeypatch):
    calls = []
    handler = ModuleType("kittens.tui.handler")

    def result_handler(**kwargs):
        assert kwargs == {"no_ui": True}
        return lambda fn: fn

    handler.result_handler = result_handler
    native = ModuleType("kitty.fast_data_types")
    native.set_os_window_title = lambda *args: calls.append(("os", *args))
    monkeypatch.setitem(sys.modules, "kittens.tui.handler", handler)
    monkeypatch.setitem(sys.modules, "kitty.fast_data_types", native)
    helper = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/kitty_session_title.py"))
    tab = SimpleNamespace(set_title=lambda title: calls.append(("tab", title)))
    window = SimpleNamespace(os_window_id=42, tabref=lambda: tab,
                             set_title=lambda title: calls.append(("window", title)))
    boss = SimpleNamespace(window_id_map={7: window})
    title = "Draft state detection - project_fix-draft"
    helper["handle_result"](["helper", title], None, 7, boss)
    assert calls == [("window", title), ("tab", title), ("os", 42, title)]
    calls.clear()
    helper["handle_result"](["helper", title], None, 99, boss)
    assert calls == []


def test_kitty_title_helper_is_deployed_with_tracker(tmp_path):
    """Every tracker install path copies the helper idempotently to a clean home."""
    root = Path(__file__).resolve().parents[1]
    for name in ("lib/agent_sessions.sh",):
        source = (root / name).read_text()
        line = next(line for line in source.splitlines()
                    if "install -D" in line and '"$bin_dir/kitty_session_title.py"' in line)
        script = 'run_as_target() { "$@"; }\n' + line + "\n" + line
        subprocess.run(["bash", "-c", script], check=True, env={
            "PATH": "/usr/bin:/bin", "SCRIPT_DIR": str(root),
            "scripts_source": str(root / "scripts"), "bin_dir": str(tmp_path / "bin"),
        })
        assert (tmp_path / "bin/kitty_session_title.py").read_bytes() == (
            root / "scripts/kitty_session_title.py").read_bytes()
    assert "kitty_session_title.py" in installed_tracker_modules()
