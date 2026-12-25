"""Workspace placement through the native library and the detached program."""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

import pytest

import acc_workspace_placement as placement
from test_standalone_install_common import installed_tracker_modules

ROOT = Path(__file__).resolve().parent.parent
PROGRAM = ROOT / "target/release/acc-workspace-placement"
HOTKEY = "org.gnome.shell.extensions.MonitorWindowHotkeys.PerformWindowAction"
FAKE = """#!/bin/bash
echo "${0##*/} $*" >> "$FAKE_DESKTOP/calls"
case $1 in
  search) cat "$FAKE_DESKTOP/windows" 2>/dev/null ;;
  set_desktop_for_window) echo "$3" > "$FAKE_DESKTOP/$2" ;;
  get_desktop_for_window) cat "$FAKE_DESKTOP/$2" ;;
  getactivewindow) echo 555 ;;
  -id) echo 'WM_CLASS(STRING) = "kitty", "kitty-claude"' ;;
esac
"""


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    """Replace the desktop programs with recording ones.

    Parameters: tmp_path - isolated folder; monkeypatch - environment fixture.
    Returns: folder with `windows`, the search answer, and `calls`, the recorded commands.
    """
    print(f"tmp_path={tmp_path}")
    folder = tmp_path / "desktop"
    folder.mkdir()
    for name in ("xdotool", "gdbus", "xprop"):
        program = folder / name
        program.write_text(FAKE, encoding="utf-8")
        program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_DESKTOP", str(folder))
    monkeypatch.delenv("WINDOWID", raising=False)
    print(folder)
    return folder


def calls(folder: Path) -> list[str]:
    """Read the recorded commands.

    Parameters: folder - fake desktop.
    Returns: one text per command.
    """
    print(f"folder={folder}")
    path = folder / "calls"
    result = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    print(result)
    return result


def write_notes(path: Path, project: str, workspace: object = 4, **settings: object) -> Path:
    """Write a notes document with one project.

    Parameters: path - document; project - checkout; workspace - its number; settings - monitor and tile.
    Returns: the document path.
    """
    print(f"path={path} project={project} workspace={workspace} settings={settings}")
    path.parent.mkdir(parents=True, exist_ok=True)
    document = {"projects": [{"id": "demo", "path": project, "workspace": workspace}],
                "workspace_placements": {str(workspace): settings}}
    path.write_text(json.dumps(document), encoding="utf-8")
    print(path)
    return path


@pytest.fixture(autouse=True)
def settings(tmp_path, monkeypatch):
    """Isolate the shared project settings.

    Parameters: tmp_path - isolated folder; monkeypatch - environment fixture.
    Returns: settings path, which does not exist yet.
    """
    print(f"tmp_path={tmp_path}")
    path = tmp_path / "projects.json"
    monkeypatch.setenv("ACC_PROJECTS_FILE", str(path))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for name in ("KBW_NOTES_FILE", "ACC_DEFAULT_WORKSPACE"):
        monkeypatch.delenv(name, raising=False)
    print(path)
    return path


@pytest.mark.parametrize(("settings_in", "monitor", "tile"), [
    ({"monitor": 3, "tile": " Left "}, 3, "left"),
    ({"tile": "top"}, None, "top"),
    ({"monitor": 7, "tile": "middle"}, None, None),
    ({"monitor": True}, None, None),
    ({}, None, None),
])
def test_resolves_valid_settings_only(tmp_path, settings_in, monitor, tile):
    """Unusable monitors and tiles are dropped while the workspace stays.

    Parameters: tmp_path - isolated folder; settings_in - stored settings; monitor, tile - expected parts.
    Returns: None.
    """
    print(f"settings_in={settings_in} monitor={monitor} tile={tile}")
    notes = write_notes(tmp_path / "notes.json", "/projects/demo", 5, **settings_in)
    found = placement.resolve_project_placement("/projects/demo/src", launch_env={"KBW_NOTES_FILE": str(notes)})
    assert found == placement.ProjectPlacement(5, monitor, tile)
    assert found
    print(None)


def test_worktree_uses_its_repository_and_a_broken_document_is_skipped(tmp_path):
    """A linked worktree finds its repository's project in the next readable document.

    Parameters: tmp_path - isolated folder.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    broken = tmp_path / "broken.json"
    broken.write_text("not-json", encoding="utf-8")
    valid = write_notes(tmp_path / "valid.json", "/projects/demo", 4, monitor=2)
    found = placement.resolve_project_placement(
        "/projects/.worktrees/demo-wt-task", notes_files=[broken, tmp_path / "missing.json", valid])
    assert found == placement.ProjectPlacement(4, 2)
    print(None)


def test_git_worktree_uses_its_main_checkout(tmp_path):
    """Git names the main checkout when the folder name does not.

    Parameters: tmp_path - isolated folder.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    main, linked = tmp_path / "main", tmp_path / "elsewhere"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", str(main)]
    subprocess.run(["git", "init", "-q", str(main)], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "start"], check=True)
    subprocess.run([*git, "worktree", "add", "-q", "--detach", str(linked)], check=True)
    notes = write_notes(tmp_path / "notes.json", str(main), 3)
    assert placement.resolve_project_placement(str(linked), notes_files=[notes]).workspace == 3
    print(None)


def test_unassigned_project_uses_the_default_workspace(tmp_path, settings, monkeypatch):
    """The default is 6, a saved value, or an environment override, in rising priority.

    Parameters: tmp_path - isolated folder; settings - shared settings path; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} settings={settings}")
    notes = write_notes(tmp_path / "notes.json", "/projects/demo", 2, monitor=3)
    resolve = lambda: placement.resolve_project_placement("/projects/other", notes_files=[notes])
    assert resolve() == placement.ProjectPlacement(6)
    settings.write_text('{"default_workspace": 2}', encoding="utf-8")
    assert resolve() == placement.ProjectPlacement(2, 3)
    settings.write_text('{"default_workspace": null}', encoding="utf-8")
    assert not resolve()
    monkeypatch.setenv("ACC_DEFAULT_WORKSPACE", "9")
    assert resolve().workspace == 9
    print(None)


def test_shared_settings_override_the_document(tmp_path, settings):
    """A saved workspace choice wins, and unusable settings are an error.

    Parameters: tmp_path - isolated folder; settings - shared settings path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} settings={settings}")
    project = str(tmp_path / "demo")
    notes = write_notes(tmp_path / "notes.json", project, 2)
    settings.write_text(json.dumps({"workspace_overrides": {project: 8}}), encoding="utf-8")
    assert placement.resolve_project_placement(project, notes_files=[notes]).workspace == 8
    settings.write_text("[]", encoding="utf-8")
    with pytest.raises(RuntimeError, match="JSON object"):
        placement.resolve_project_placement(project, notes_files=[notes])
    print(None)


def test_candidates_prefer_the_launch_link(tmp_path):
    """The launch's own document comes first and other sessions' documents last.

    Parameters: tmp_path - isolated folder.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    projects = tmp_path / "home/projects"
    found = placement.candidate_notes_files(
        str(projects / "demo"), launch_env={"KBW_NOTES_FILE": "/own.json"},
        registry_rows=[{"launch_env": {"KBW_NOTES_FILE": "/stale.json"}}, {"launch_env": None}, None])
    stores = [projects / name / ".notes-session/notes.json" for name in ("linux_keyboard_workflows", "phrase_automation")]
    assert found == [Path("/own.json"), *stores, Path("/stale.json")]
    print(None)


def test_program_places_a_process_in_order(desktop):
    """The program settles the workspace, then moves the monitor, tiles, and joins the grid.

    Parameters: desktop - fake desktop.
    Returns: None.
    """
    print(f"desktop={desktop}")
    (desktop / "windows").write_text("808\n", encoding="utf-8")
    run = subprocess.run([str(PROGRAM), "--pid", "7", "--workspace", "3", "--monitor", "2", "--tile", "top"], check=False)
    assert run.returncode == 0
    done = calls(desktop)
    assert done[:2] == ["xdotool search --sync --onlyvisible --pid 7", "xdotool set_desktop_for_window 808 2"]
    assert done[-3].endswith(f"{HOTKEY} 808 MoveToMonitor2")
    assert done[-2].endswith(f"{HOTKEY} 808 TileTopHalf")
    assert done[-1].endswith("TileWindowGroup 808")
    print(None)


@pytest.mark.parametrize("arguments", [[], ["--pid", "1", "--window", "2"], ["--pid", "1", "--tile", "middle"]])
def test_program_rejects_a_wrong_command_line(desktop, arguments):
    """A wrong command line is explained and moves nothing.

    Parameters: desktop - fake desktop; arguments - command line.
    Returns: None.
    """
    print(f"desktop={desktop} arguments={arguments}")
    run = subprocess.run([str(PROGRAM), *arguments], check=False, capture_output=True, text=True)
    assert run.returncode == 2 and "usage:" in run.stderr
    assert calls(desktop) == []
    print(None)


def test_startup_reports_ready_minimized_windows(desktop):
    """Startup receives the placed windows and keeps its own grid.

    Parameters: desktop - fake desktop.
    Returns: None.
    """
    print(f"desktop={desktop}")
    (desktop / "windows").write_text("321\n", encoding="utf-8")
    ready: list[str] = []
    assert placement.place_terminal_process(987, monitor=2, ready_windows=ready, include_minimized=True)
    assert ready == ["321"]
    assert [call.split()[-1] for call in calls(desktop)] == ["987", "MoveToMonitor2"]
    assert not placement.place_terminal_process(0, workspace=2)
    print(None)


def test_schedule_moves_the_window_from_a_detached_program(desktop):
    """An in-place launch moves only its own window; an empty target starts nothing.

    Parameters: desktop - fake desktop.
    Returns: None.
    """
    print(f"desktop={desktop}")
    placement.schedule_window_placement("", workspace=4)
    placement.schedule_window_placement("0x2a")
    placement.schedule_terminal_placement(0, workspace=4)
    placement.schedule_window_placement("0x2a", workspace=4)
    deadline = time.monotonic() + 10
    while len(calls(desktop)) < 4 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert calls(desktop) == ["xdotool set_desktop_for_window 0x2a 3", "xdotool get_desktop_for_window 0x2a"] * 2
    print(None)


def test_schedule_survives_a_missing_program(monkeypatch):
    """An agent launch continues when the program is missing.

    Parameters: monkeypatch - replacement for the program name.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    monkeypatch.setattr(placement, "PROGRAM", "acc-missing-program")
    assert placement.schedule_terminal_placement(7, workspace=2) is None
    print(None)


def test_current_window_prefers_the_environment(desktop, monkeypatch):
    """`WINDOWID` names the terminal; the focused window is the fallback.

    Parameters: desktop - fake desktop; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"desktop={desktop}")
    assert placement.current_window_id() == "555"
    monkeypatch.setenv("WINDOWID", "77")
    assert placement.current_window_id() == "77"
    assert placement.current_window_wm_class() == "kitty-claude"
    assert calls(desktop) == ["xdotool getactivewindow", "xprop -id 77 WM_CLASS"]
    print(None)


def test_installer_deploys_the_bridge_only():
    """The former helper modules are no longer installed.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    names = {name for name in installed_tracker_modules() if name.startswith("acc_workspace_placement")}
    assert names == {"acc_workspace_placement.py"}
    print(None)
