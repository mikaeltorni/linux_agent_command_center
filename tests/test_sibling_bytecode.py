"""Require ACC commands to load their sibling modules from cached bytecode."""

import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def run_script(script, cache, *args):
    """Run one ACC script with an isolated bytecode cache.

    Parameters: script - script path; cache - bytecode directory; args - command arguments.
    Returns: the completed process.
    """
    print(f"script={script} cache={cache} args={args}")
    env = {**os.environ, "PYTHONPYCACHEPREFIX": str(cache)}
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    result = subprocess.run(
        [sys.executable, str(script), *args], env=env, capture_output=True, text=True, timeout=60,
    )
    print(result.returncode)
    return result


@pytest.mark.parametrize("script, args, siblings", [
    ("codex-agent-tracker", ("prompt-history", "--help"), ("cat_imports", "cat_transfer_cmds", "cat_pp_inject")),
    ("codex-agent-tracker", ("kitty-guide", "--help"), ("cat_title_kitty", "tracker_sessions_transfer_ui_b")),
    ("session_prompt_history.py", ("--help",), ("session_prompt_history_text", "session_prompt_history_popup")),
])
def test_command_saves_sibling_bytecode(tmp_path, script, args, siblings):
    """Save compiled siblings on the first run so later runs skip compiling.

    Parameters: tmp_path - cache directory; script - entrypoint; args - command; siblings - expected modules.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} script={script} args={args} siblings={siblings}")
    result = run_script(SCRIPTS / script, tmp_path, *args)
    assert result.returncode == 0, result.stderr
    cached = {path.name.split(".")[0] for path in tmp_path.rglob("*.pyc")}
    assert set(siblings) <= cached
    print(None)


def test_edited_sibling_is_recompiled(tmp_path):
    """Run new source after an update instead of the saved bytecode.

    Parameters: tmp_path - isolated script copy and cache.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    copy, cache = tmp_path / "scripts", tmp_path / "cache"
    shutil.copytree(SCRIPTS, copy, ignore=shutil.ignore_patterns("__pycache__"))
    script = copy / "session_prompt_history.py"
    assert run_script(script, cache, "--help").returncode == 0
    sibling = copy / "session_prompt_history_text.py"
    sibling.write_text(sibling.read_text() + "\nprint('UPDATED SIBLING')\n")
    assert "UPDATED SIBLING" in run_script(script, cache, "--help").stdout
    print(None)


def test_symlinked_script_loads_siblings(tmp_path):
    """Load siblings beside the real script when it is started through a symlink.

    Parameters: tmp_path - directory holding only the symlink and the bytecode cache.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    link = tmp_path / "bin" / "session_prompt_history.py"
    link.parent.mkdir()
    link.symlink_to(SCRIPTS / "session_prompt_history.py")
    result = run_script(link, tmp_path / "cache", "--help")
    assert result.returncode == 0, result.stderr
    print(None)


def test_sibling_loading_has_one_owner():
    """Keep sibling loading in ``sibling_loader.py`` instead of pasted blocks.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    owners = {
        path.name for path in SCRIPTS.iterdir()
        if path.is_file() and "SourceFileLoader(" in path.read_text(encoding="utf-8")
    }
    assert owners == {"sibling_loader.py"}
    print(None)
