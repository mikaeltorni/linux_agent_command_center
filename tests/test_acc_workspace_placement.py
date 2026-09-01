#!/usr/bin/env python3
"""Tests for project-workspace monitor placement discovery."""

from __future__ import annotations

import json
from pathlib import Path

from acc_workspace_placement import (
    candidate_notes_files,
    place_terminal_process_on_monitor,
    resolve_project_monitor,
)


ROOT = Path(__file__).resolve().parent.parent


def _write_notes(
    path: Path,
    *,
    project_path: str,
    workspace: int = 4,
    monitor: object = 2,
) -> None:
    """Write the minimal Phrase Automation placement document used by tests."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "projects": [
                    {
                        "id": "project-demo",
                        "path": project_path,
                        "workspace": workspace,
                    }
                ],
                "workspace_placements": {
                    str(workspace): {"monitor": monitor, "tile": None}
                },
            }
        ),
        encoding="utf-8",
    )


def test_resolve_project_monitor_uses_explicit_notes_document(tmp_path):
    """A linked launch resolves its project workspace's 1-based monitor."""
    project = tmp_path / "projects" / "demo"
    notes = tmp_path / "notes.json"
    _write_notes(notes, project_path=str(project), monitor=3)

    assert resolve_project_monitor(
        str(project / "src"),
        launch_env={"PHRASE_AUTOMATION_NOTES_FILE": str(notes)},
    ) == 3


def test_resolve_project_monitor_maps_shared_worktree_to_project(tmp_path):
    """Task worktrees inherit the canonical project's workspace monitor."""
    projects = tmp_path / "projects"
    project = projects / "demo"
    worktree = projects / ".worktrees" / "demo-wt-feat-example"
    notes = tmp_path / "notes.json"
    _write_notes(notes, project_path=str(project), monitor=4)

    assert resolve_project_monitor(
        str(worktree),
        launch_env={"PHRASE_AUTOMATION_NOTES_FILE": str(notes)},
    ) == 4


def test_resolve_project_monitor_rejects_invalid_or_unassigned_monitors(tmp_path):
    """Only the requested monitor range 1 through 4 is routable."""
    project = tmp_path / "projects" / "demo"
    notes = tmp_path / "notes.json"
    for value in (None, 0, 5, True, "2"):
        _write_notes(notes, project_path=str(project), monitor=value)
        assert resolve_project_monitor(
            str(project),
            launch_env={"PHRASE_AUTOMATION_NOTES_FILE": str(notes)},
        ) is None


def test_candidate_notes_files_prefers_launch_link_and_canonical_project_store(
    tmp_path, monkeypatch
):
    """Discovery prefers exact session linkage and keeps a clean-install fallback."""
    home = tmp_path / "home"
    project = home / "projects" / "demo"
    linked = tmp_path / "linked.json"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("PHRASE_AUTOMATION_NOTES_FILE", raising=False)

    candidates = candidate_notes_files(
        str(project),
        launch_env={"PHRASE_AUTOMATION_NOTES_FILE": str(linked)},
        registry_rows=[
            {
                "launch_env": {
                    "PHRASE_AUTOMATION_NOTES_FILE": "/stale/notes.json"
                }
            }
        ],
    )

    assert candidates[:2] == [
        linked,
        home / "projects" / "phrase_automation" / ".notes-session" / "notes.json",
    ]
    assert candidates[-1] == Path("/stale/notes.json")


def test_resolve_project_monitor_skips_broken_document_for_later_candidate(tmp_path):
    """A stale registry document cannot mask a valid canonical placement."""
    project = tmp_path / "projects" / "demo"
    broken = tmp_path / "broken.json"
    valid = tmp_path / "valid.json"
    broken.write_text("not-json", encoding="utf-8")
    _write_notes(valid, project_path=str(project), monitor=2)

    assert resolve_project_monitor(
        str(project),
        launch_env={"PHRASE_AUTOMATION_NOTES_FILE": str(broken)},
        notes_files=[broken, valid],
    ) == 2


def test_installers_deploy_workspace_placement_module():
    """Every tracker/session install path must ship the imported helper."""
    for relative in (
        "scripts/install_standalone.sh",
        "lib/codex_agent_tracker.sh",
        "lib/agent_sessions.sh",
    ):
        source = (ROOT / relative).read_text(encoding="utf-8")
        assert "acc_workspace_placement.py" in source, relative


def test_place_terminal_process_on_monitor_activates_each_window_before_move():
    """PID placement targets only its windows and uses the shared GNOME API."""
    calls: list[list[str]] = []

    class Result:
        returncode = 0
        stdout = "4101\n4102\n"

    def fake_run(command, **_kwargs):
        calls.append(list(command))
        return Result()

    assert place_terminal_process_on_monitor(
        987,
        3,
        which=lambda name: f"/usr/bin/{name}",
        run=fake_run,
    ) is True
    assert calls[0] == [
        "/usr/bin/xdotool",
        "search",
        "--sync",
        "--onlyvisible",
        "--pid",
        "987",
    ]
    assert calls[1] == [
        "/usr/bin/xdotool",
        "windowactivate",
        "--sync",
        "4101",
    ]
    assert calls[2][-2:] == [
        "--method",
        "org.gnome.shell.extensions.MonitorWindowHotkeys.MoveToMonitor3",
    ]
    assert calls[3][-1] == "4102"
    assert calls[4][-1].endswith(".MoveToMonitor3")


def test_place_terminal_process_on_monitor_soft_fails_without_desktop_tools():
    """Missing X11/D-Bus helpers leave the terminal untouched."""
    assert place_terminal_process_on_monitor(
        987,
        2,
        which=lambda _name: None,
    ) is False
