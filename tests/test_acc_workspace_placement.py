#!/usr/bin/env python3
"""Tests for project workspace, monitor, and tile placement discovery."""

from __future__ import annotations

import inspect
import json
import subprocess
from pathlib import Path

import pytest

import acc_workspace_placement
from acc_workspace_placement import (
    candidate_notes_files,
    place_terminal_process,
    place_terminal_process_on_monitor,
    resolve_project_monitor,
    resolve_project_placement,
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
    """Only Phrase Automation's monitor range 1 through 6 is routable."""
    project = tmp_path / "projects" / "demo"
    notes = tmp_path / "notes.json"
    for value in (None, 0, 7, True, "2"):
        _write_notes(notes, project_path=str(project), monitor=value)
        assert resolve_project_monitor(
            str(project),
            launch_env={"PHRASE_AUTOMATION_NOTES_FILE": str(notes)},
        ) is None


def test_candidate_notes_files_prefers_launch_link_and_canonical_project_store(
    tmp_path, monkeypatch
):
    """Prefer linked and canonical note paths while retaining the former checkout.

    Parameters: tmp_path - isolated home; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}, monkeypatch={monkeypatch}")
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

    assert candidates[:3] == [
        linked,
        home / "projects" / "linux_keyboard_workflows" / ".notes-session" / "notes.json",
        home / "projects" / "phrase_automation" / ".notes-session" / "notes.json",
    ]
    assert candidates[-1] == Path("/stale/notes.json")
    print(None)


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


def test_place_terminal_process_on_monitor_targets_windows_without_activation():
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
    assert len(calls) == 5
    for call, window in zip((calls[1], calls[3]), ["4101", "4102"]):
        assert call[-3:] == [
            "org.gnome.shell.extensions.MonitorWindowHotkeys.PerformWindowAction",
            window, "MoveToMonitor3",
        ]
    assert [call[-1] for call in (calls[2], calls[4])] == ["4101", "4102"]
    assert not any("windowactivate" in call or "set_desktop" in call for call in calls)


def test_place_terminal_process_on_monitor_soft_fails_without_desktop_tools():
    """Missing X11/D-Bus helpers leave the terminal untouched."""
    assert place_terminal_process_on_monitor(
        987,
        2,
        which=lambda _name: None,
    ) is False


def test_new_terminal_without_project_placement_grids_current_workspace():
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(list(command))
        if command[1] == "search":
            return subprocess.CompletedProcess(command, 0, "0x2a\n", "")
        return subprocess.CompletedProcess(command, 0, "()", "")

    assert place_terminal_process(
        123, which=lambda name: f"/usr/bin/{name}", run=fake_run,
        sleep=lambda _seconds: None,
    )
    assert calls[-1][-2:] == [
        "org.gnome.shell.extensions.AutomaticWindowTiling.TileWindowGroup", "0x2a"
    ]
    assert not any("set_desktop_for_window" in command for command in calls)


def test_resolve_project_placement_returns_workspace_and_monitor(tmp_path):
    """A tagged project resolves both its workspace and its monitor."""
    project = tmp_path / "projects" / "demo"
    notes = tmp_path / "notes.json"
    _write_notes(notes, project_path=str(project), workspace=5, monitor=3)

    placement = resolve_project_placement(
        str(project / "src"),
        launch_env={"PHRASE_AUTOMATION_NOTES_FILE": str(notes)},
    )

    assert (placement.workspace, placement.monitor) == (5, 3)


def test_resolve_project_placement_keeps_workspace_without_monitor(tmp_path):
    """A workspace with no placement row still routes the window's workspace."""
    project = tmp_path / "projects" / "demo"
    notes = tmp_path / "notes.json"
    notes.write_text(
        json.dumps(
            {
                "projects": [
                    {"id": "p", "path": str(project), "workspace": 5}
                ],
                "workspace_placements": {},
            }
        ),
        encoding="utf-8",
    )

    placement = resolve_project_placement(
        str(project),
        launch_env={"PHRASE_AUTOMATION_NOTES_FILE": str(notes)},
    )

    assert placement.workspace == 5
    assert placement.monitor is None
    assert bool(placement) is True


def test_resolve_project_placement_unassigned_project_uses_default(tmp_path):
    """Route an untagged project to the shared default workspace.

    Parameters: tmp_path - temporary notes directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    notes = tmp_path / "notes.json"
    notes.write_text(
        json.dumps({"projects": [], "workspace_placements": {}}), encoding="utf-8"
    )

    placement = resolve_project_placement(
        str(tmp_path / "projects" / "other"),
        launch_env={"PHRASE_AUTOMATION_NOTES_FILE": str(notes)},
    )

    assert placement.workspace == 6
    assert bool(placement) is True
    print(None)


def test_place_terminal_process_moves_window_to_workspace_before_monitor():
    """Workspace moves use 0-based desktops and run before the monitor call."""
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(list(command))
        if command[1] == "search":
            return subprocess.CompletedProcess(command, 0, "111\n", "")
        if command[1] == "get_desktop_for_window":
            return subprocess.CompletedProcess(command, 0, "4\n", "")
        return subprocess.CompletedProcess(command, 0, "", "")

    assert place_terminal_process(
        321,
        workspace=5,
        monitor=2,
        which=lambda name: f"/usr/bin/{name}",
        run=fake_run,
    )

    verbs = [command[1] for command in calls if command[0].endswith("xdotool")]
    assert "set_desktop_for_window" in verbs
    move = next(c for c in calls if c[1] == "set_desktop_for_window")
    assert move[2:] == ["111", "4"]
    gdbus_index = next(i for i, c in enumerate(calls) if c[0].endswith("gdbus"))
    move_index = calls.index(move)
    assert move_index < gdbus_index


def test_place_terminal_process_without_monitor_still_moves_workspace():
    """A workspace-only placement never calls the monitor D-Bus interface."""
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(list(command))
        if command[1] == "search":
            return subprocess.CompletedProcess(command, 0, "222\n", "")
        if command[1] == "get_desktop_for_window":
            return subprocess.CompletedProcess(command, 0, "2\n", "")
        return subprocess.CompletedProcess(command, 0, "", "")

    assert place_terminal_process(
        99,
        workspace=3,
        monitor=None,
        which=lambda name: f"/usr/bin/{name}",
        run=fake_run,
        sleep=lambda _seconds: None,
    )

    assert [c[-1] for c in calls if c[0].endswith("gdbus")] == ["222"]
    move = next(c for c in calls if c[1] == "set_desktop_for_window")
    assert move[2:] == ["222", "2"]


def test_place_terminal_process_soft_fails_without_xdotool():
    """A desktop without xdotool skips placement instead of raising."""
    assert not place_terminal_process(
        7,
        workspace=2,
        monitor=1,
        which=lambda _name: None,
        run=lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""),
    )


def test_resolve_project_placement_reads_the_workspace_tile(tmp_path):
    """A tiled workspace carries its half-screen mode into the placement."""
    project = tmp_path / "projects" / "demo"
    notes = tmp_path / "notes.json"
    notes.write_text(
        json.dumps(
            {
                "projects": [{"id": "p", "path": str(project), "workspace": 6}],
                "workspace_placements": {"6": {"monitor": 5, "tile": "Right"}},
            }
        ),
        encoding="utf-8",
    )

    placement = resolve_project_placement(
        str(project),
        launch_env={"PHRASE_AUTOMATION_NOTES_FILE": str(notes)},
    )

    assert (placement.workspace, placement.monitor, placement.tile) == (6, 5, "right")


def test_resolve_project_placement_drops_unsupported_tile_modes(tmp_path):
    """An unknown tile mode is ignored instead of aborting the placement."""
    project = tmp_path / "projects" / "demo"
    notes = tmp_path / "notes.json"
    notes.write_text(
        json.dumps(
            {
                "projects": [{"id": "p", "path": str(project), "workspace": 2}],
                "workspace_placements": {"2": {"monitor": 1, "tile": "diagonal"}},
            }
        ),
        encoding="utf-8",
    )

    placement = resolve_project_placement(
        str(project),
        launch_env={"PHRASE_AUTOMATION_NOTES_FILE": str(notes)},
    )

    assert placement.tile is None
    assert placement.monitor == 1


def test_place_terminal_process_tiles_after_the_monitor_move():
    """Tiling reuses the shared MonitorWindowHotkeys half-screen methods."""
    methods: list[str] = []

    def fake_run(command, **_kwargs):
        if command[0].endswith("gdbus"):
            methods.append(command[-1])
        elif command[1] == "get_desktop_for_window":
            return subprocess.CompletedProcess(command, 0, "0\n", "")
        return subprocess.CompletedProcess(command, 0, "555\n", "")

    assert place_terminal_process(
        42,
        workspace=1,
        monitor=6,
        tile="left",
        which=lambda name: f"/usr/bin/{name}",
        run=fake_run,
        sleep=lambda _seconds: None,
    )

    assert methods == [
        "MoveToMonitor6",
        "TileLeftHalf",
        "555",
    ]


def test_place_terminal_process_tiles_without_a_monitor():
    """A tile-only placement still needs gdbus and reaches the tile method."""
    methods: list[str] = []

    def fake_run(command, **_kwargs):
        if command[0].endswith("gdbus"):
            methods.append(command[-1])
        return subprocess.CompletedProcess(command, 0, "556\n", "")

    assert place_terminal_process(
        43,
        tile="bottom",
        which=lambda name: f"/usr/bin/{name}",
        run=fake_run,
    )

    assert methods == [
        "TileBottomHalf",
        "556",
    ]


def test_schedule_terminal_placement_spawns_a_detached_runner(monkeypatch):
    """Placement must outlive the launcher, which execs or exits immediately."""
    spawned: list[tuple[list[str], dict]] = []
    monkeypatch.setattr(
        acc_workspace_placement.subprocess,
        "Popen",
        lambda command, **kwargs: spawned.append((list(command), kwargs)),
    )
    monkeypatch.setattr(
        acc_workspace_placement,
        "place_terminal_process",
        lambda *a, **k: pytest.fail("placement must not run inside the launcher"),
    )

    acc_workspace_placement.schedule_terminal_placement(
        4242, workspace=5, monitor=2, tile="right"
    )

    assert len(spawned) == 1
    command, kwargs = spawned[0]
    assert command[1].endswith("acc_workspace_placement.py")
    assert command[2:] == [
        "--pid",
        "4242",
        "--workspace",
        "5",
        "--monitor",
        "2",
        "--tile",
        "right",
    ]
    assert kwargs["start_new_session"] is True


def test_schedule_terminal_placement_omits_unset_placement_fields(monkeypatch):
    """A workspace-only placement passes no monitor or tile to the runner."""
    spawned: list[list[str]] = []
    monkeypatch.setattr(
        acc_workspace_placement.subprocess,
        "Popen",
        lambda command, **_kwargs: spawned.append(list(command)),
    )

    acc_workspace_placement.schedule_terminal_placement(7, workspace=3)

    assert spawned[0][2:] == ["--pid", "7", "--workspace", "3"]


def test_schedule_terminal_placement_grids_an_unassigned_window(monkeypatch):
    """A new terminal still gets a grid on its current workspace."""
    spawned: list[list[str]] = []
    monkeypatch.setattr(
        acc_workspace_placement.subprocess,
        "Popen",
        lambda command, **_kwargs: spawned.append(list(command)),
    )

    acc_workspace_placement.schedule_terminal_placement(7)

    assert spawned[0][2:] == ["--pid", "7"]


def test_schedule_terminal_placement_falls_back_when_spawn_fails(monkeypatch):
    """A runner that cannot be spawned still attempts an in-process placement."""
    placed: list[tuple] = []

    def failing_popen(*_args, **_kwargs):
        raise OSError("no fork available")

    monkeypatch.setattr(acc_workspace_placement.subprocess, "Popen", failing_popen)
    monkeypatch.setattr(
        acc_workspace_placement,
        "place_terminal_process",
        lambda pid, **kwargs: placed.append((pid, kwargs)),
    )

    acc_workspace_placement.schedule_terminal_placement(11, workspace=4)

    assert placed == [(11, {"workspace": 4, "monitor": None, "tile": None})]


def test_placement_runner_cli_places_the_requested_process(monkeypatch):
    """The detached runner maps its arguments onto one placement call."""
    calls: list[tuple] = []
    monkeypatch.setattr(
        acc_workspace_placement,
        "place_terminal_process",
        lambda pid, **kwargs: calls.append((pid, kwargs)) or True,
    )

    assert acc_workspace_placement.main(
        ["--pid", "9", "--workspace", "5", "--tile", "left"]
    ) == 0
    assert calls == [(9, {"workspace": 5, "monitor": None, "tile": "left"})]


def test_placement_runner_cli_reports_a_failed_placement(monkeypatch):
    """An unplaceable window exits non-zero so the log records the failure."""
    monkeypatch.setattr(
        acc_workspace_placement, "place_terminal_process", lambda *a, **k: False
    )

    assert acc_workspace_placement.main(["--pid", "9", "--workspace", "5"]) == 1


def test_placement_logger_name_survives_running_as_the_detached_runner():
    """Runner records must land in the component log, not a stray __main__ log."""
    assert acc_workspace_placement.LOGGER_NAME == "acc_workspace_placement"
    assert acc_workspace_placement.logger.name == "acc_workspace_placement"
    assert "__main__" not in inspect.getsource(acc_workspace_placement).split(
        "logger = get_logger("
    )[1].split(")")[0]


def test_workspace_move_is_verified_and_retried_until_the_window_set_settles():
    """A transient window that moves late must not end the placement early."""
    scans = [["101"], ["101", "202"], ["101", "202"], ["101", "202"]]
    desktops: dict[str, int] = {}
    slept: list[float] = []

    def fake_run(command, **_kwargs):
        verb = command[1]
        if verb == "search":
            ids = scans.pop(0) if scans else ["101", "202"]
            return subprocess.CompletedProcess(command, 0, "\n".join(ids) + "\n", "")
        if verb == "set_desktop_for_window":
            desktops[command[2]] = int(command[3])
            return subprocess.CompletedProcess(command, 0, "", "")
        if verb == "get_desktop_for_window":
            return subprocess.CompletedProcess(
                command, 0, f"{desktops.get(command[2], -1)}\n", ""
            )
        return subprocess.CompletedProcess(command, 0, "", "")

    assert place_terminal_process(
        77,
        workspace=4,
        which=lambda name: f"/usr/bin/{name}",
        run=fake_run,
        sleep=slept.append,
    )

    # The first scan saw only the transient window, so the loop kept rescanning
    # until two consecutive scans agreed on the verified set.
    assert desktops == {"101": 3, "202": 3}
    assert len(slept) >= 2


def test_workspace_move_that_never_verifies_gives_up_and_warns(monkeypatch):
    """A window the WM keeps yanking back is reported instead of looping forever."""
    slept: list[float] = []
    warnings: list[str] = []
    monkeypatch.setattr(
        acc_workspace_placement.logger,
        "warning",
        lambda message, *args: warnings.append(message % args if args else message),
    )

    def fake_run(command, **_kwargs):
        if command[1] == "search":
            return subprocess.CompletedProcess(command, 0, "303\n", "")
        if command[1] == "get_desktop_for_window":
            return subprocess.CompletedProcess(command, 0, "0\n", "")
        return subprocess.CompletedProcess(command, 0, "", "")

    assert not place_terminal_process(
        88,
        workspace=5,
        which=lambda name: f"/usr/bin/{name}",
        run=fake_run,
        sleep=slept.append,
        attempts=4,
    )

    assert len(slept) == 3
    assert any("workspace placement unverified" in text for text in warnings)


def test_place_terminal_window_targets_only_the_given_window():
    """An in-place launch moves its own window and never searches by pid."""
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(list(command))
        if command[1] == "get_desktop_for_window":
            return subprocess.CompletedProcess(command, 0, "3\n", "")
        return subprocess.CompletedProcess(command, 0, "", "")

    assert acc_workspace_placement.place_terminal_window(
        "0x4000012",
        workspace=4,
        monitor=2,
        which=lambda name: f"/usr/bin/{name}",
        run=fake_run,
        sleep=lambda _seconds: None,
    )

    # The window is already mapped, so no pid search may happen.
    assert not [c for c in calls if c[1:2] == ["search"]]
    move = next(c for c in calls if c[1] == "set_desktop_for_window")
    assert move[2:] == ["0x4000012", "3"]
    gdbus = next(c for c in calls if c[0].endswith("gdbus"))
    assert "MoveToMonitor2" in " ".join(gdbus)


def test_place_terminal_window_retries_until_the_move_verifies():
    """A workspace move rejected once is retried like the pid placement."""
    desktops = iter(["9\n", "9\n", "3\n", "3\n"])

    def fake_run(command, **_kwargs):
        if command[1] == "get_desktop_for_window":
            return subprocess.CompletedProcess(command, 0, next(desktops, "3\n"), "")
        return subprocess.CompletedProcess(command, 0, "", "")

    assert acc_workspace_placement.place_terminal_window(
        "55",
        workspace=4,
        which=lambda name: f"/usr/bin/{name}",
        run=fake_run,
        sleep=lambda _seconds: None,
    )


def test_place_terminal_window_rejects_a_blank_window_id():
    """A missing WINDOWID soft-fails instead of moving an arbitrary window."""
    assert not acc_workspace_placement.place_terminal_window(
        "",
        workspace=4,
        which=lambda name: f"/usr/bin/{name}",
        run=lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""),
    )


def test_current_window_id_prefers_the_environment(monkeypatch):
    """The launching terminal is identified by its own WINDOWID."""
    monkeypatch.setenv("WINDOWID", "67108878")
    assert acc_workspace_placement.current_window_id(
        which=lambda name: f"/usr/bin/{name}",
        run=lambda *a, **k: subprocess.CompletedProcess([], 0, "999\n", ""),
    ) == "67108878"


def test_current_window_id_falls_back_to_the_active_window(monkeypatch):
    """Emulators without WINDOWID fall back to the focused window."""
    monkeypatch.delenv("WINDOWID", raising=False)
    assert acc_workspace_placement.current_window_id(
        which=lambda name: f"/usr/bin/{name}",
        run=lambda *a, **k: subprocess.CompletedProcess([], 0, "999\n", ""),
    ) == "999"


def test_read_window_wm_class_parses_xprop_class_string():
    """xprop reports instance then class; the class is what GNOME matches."""
    captured: list[list[str]] = []

    def fake_run(argv, **_kwargs):
        captured.append(list(argv))
        return subprocess.CompletedProcess(
            argv,
            0,
            'WM_CLASS(STRING) = "kitty", "kitty-acc-agent-grok"\n',
            "",
        )

    assert (
        acc_workspace_placement.read_window_wm_class("144703499", run=fake_run)
        == "kitty-acc-agent-grok"
    )
    assert captured[0][:3] == ["xprop", "-id", "144703499"]


def test_read_window_wm_class_returns_empty_on_failure():
    """A missing window must not be treated as already branded."""
    def fake_run(argv, **_kwargs):
        return subprocess.CompletedProcess(argv, 1, "", "xprop: error")

    assert acc_workspace_placement.read_window_wm_class("0", run=fake_run) == ""
    assert acc_workspace_placement.read_window_wm_class("", run=fake_run) == ""


def test_current_window_id_returns_empty_without_xdotool(monkeypatch):
    """No WINDOWID and no xdotool means no window is guessed at."""
    monkeypatch.delenv("WINDOWID", raising=False)
    assert acc_workspace_placement.current_window_id(
        which=lambda _name: None,
        run=lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""),
    ) == ""


def test_placement_runner_argv_carries_the_window():
    """The detached runner is told which window to place."""
    argv = acc_workspace_placement._placement_runner_argv(
        0, 4, 2, None, window_id="0x123"
    )
    assert "--window" in argv
    assert argv[argv.index("--window") + 1] == "0x123"
    assert "--pid" not in argv


def test_main_places_a_window_when_given_one(monkeypatch):
    """``--window`` routes the runner to window-targeted placement."""
    seen: dict[str, object] = {}

    def fake_place(window_id, **kwargs):
        seen["window_id"] = window_id
        seen.update(kwargs)
        return True

    monkeypatch.setattr(acc_workspace_placement, "place_terminal_window", fake_place)
    assert acc_workspace_placement.main(["--window", "0x9", "--workspace", "4"]) == 0
    assert seen["window_id"] == "0x9"
    assert seen["workspace"] == 4


def test_main_requires_a_pid_or_a_window():
    """The runner refuses an invocation that names no target."""
    with pytest.raises(SystemExit):
        acc_workspace_placement.main(["--workspace", "4"])


def test_background_placement_does_not_activate_when_extension_api_is_unavailable():
    from acc_workspace_placement import place_terminal_window
    calls = []
    def run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 1, "", "UnknownMethod")
    assert not place_terminal_window("0x2a", monitor=2,
                                     which=lambda name: name, run=run)
    assert len(calls) == 1
    assert calls[0][-2:] == ["0x2a", "MoveToMonitor2"]


def test_startup_placement_finds_iconified_terminal_without_activating_it():
    """Place an exact minimized terminal and report it ready without applying a grid.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    calls = []

    def run(command, **options):
        """Respond as X11 and the monitor bridge for one minimized window.

        Parameters: command - desktop command and operands; options - subprocess options.
        Returns: successful subprocess response.
        """
        print(f"command={command} options={options}")
        calls.append(command)
        output = "321\n" if command[1] == "search" and "--onlyvisible" not in command else ""
        result = subprocess.CompletedProcess(command, 0, output, "")
        print(result)
        return result

    ready = []
    assert place_terminal_process(
        987, monitor=2, ready_windows=ready, include_minimized=True,
        which=lambda name: name, run=run, attempts=1,
    )
    assert ready == ["321"]
    assert calls[0] == ["xdotool", "search", "--pid", "987"]
    assert calls[1][-3:] == [
        "org.gnome.shell.extensions.MonitorWindowHotkeys.PerformWindowAction", "321", "MoveToMonitor2",
    ]
    assert len(calls) == 2
    print(None)
