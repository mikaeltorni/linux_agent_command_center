"""OpenCode launch capture and login recovery through the ACC dispatcher."""

import json
import sqlite3
import time
from unittest.mock import Mock

import pytest

import tracker_sessions as sessions
from test_agent_sessions import load_tracker_module


@pytest.fixture
def desktop(monkeypatch, tmp_path):
    """Isolate Notes, the native database, the registry and terminal creation.

    Parameters: monkeypatch - environment and desktop replacements; tmp_path - temporary home.
    Returns: dispatcher, saved data home, live names, pane and window observers.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    data = tmp_path / "data"
    (data / "opencode").mkdir(parents=True)
    for key in ("PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID", "PHRASE_AUTOMATION_NOTES_FILE",
                "PHRASE_AUTOMATION_STARTUP_RESTORE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("TMUX", "test")
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS", "1")
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT", "0")
    tracker = load_tracker_module()
    live = set()
    create = Mock(side_effect=lambda name, *_: live.add(name) or 0)
    spawn = Mock(return_value=0)
    monkeypatch.setattr(sessions, "tmux_has_session", live.__contains__)
    monkeypatch.setattr(sessions, "create_tmux_agent_session", create)
    monkeypatch.setattr(sessions, "spawn_terminal_with_command", spawn)
    monkeypatch.setattr(sessions, "apply_session_window_title", Mock())
    monkeypatch.setattr(sessions, "spawn_detached_title_reassert", Mock())
    monkeypatch.setattr(sessions, "spawn_detached_runtime_session_id_capture", Mock())
    monkeypatch.setattr(sessions, "_tmux_clients_for_session", lambda _: [])
    result = tracker, data, live, create, spawn
    print(result)
    return result


def native_sessions(data, project, table="session_v2"):
    """Seed parallel conversations and a newer child in one native store.

    Parameters: data - saved XDG root; project - selected directory; table - native generation.
    Returns: None.
    """
    print(f"data={data} project={project} table={table}")
    now = int(time.time() * 1000)
    with sqlite3.connect(data / "opencode/opencode.db") as db:
        db.execute(f"CREATE TABLE {table}(id TEXT, directory TEXT, time_created INTEGER, "
                   "time_updated INTEGER, parent_id TEXT)")
        db.executemany(f"INSERT INTO {table} VALUES (?, ?, ?, ?, ?)", [
            ("ses_first", str(project), now - 9000, now - 9000, None),
            ("ses_second", str(project), now, now, None),
            ("ses_child", str(project), now, now + 1, "ses_second"),
            ("ses_other", str(data), now, now + 2, None),
        ])
        if table == "session_v2":
            db.execute("CREATE TABLE session AS SELECT * FROM session_v2 WHERE 0")
    print(None)


@pytest.mark.parametrize("mode,options,stored,expected", [
    ("notes", ["--session", "ses_first"], "", "ses_first"),
    ("attach", ["--session=ses_first"], "", "ses_first"),
    ("bulk", ["-s", "ses_first"], "ses_first", "ses_first"),
    ("notes", ["--continue"], "ses_second", "ses_second"),
    ("legacy", [], "ses_second", "ses_second"),
    ("notes", ["--session", "ses_missing"], "", ""),
    ("notes", ["--session"], "ses_second", ""),
    ("notes", ["--session", "ses_child"], "", ""),
    ("notes", [], "ses_first", ""),
    ("notes", ["--session", "ses_other"], "", ""),
    ("notes", ["--session", "ses_first"], "ses_second", ""),
    ("notes", ["--session", "ses_first", "-s", "ses_second"], "", ""),
    ("claimed", ["--session", "ses_first"], "", ""),
    ("notes", [], "", ""),
])
def test_open_saved_conversation(desktop, monkeypatch, tmp_path, mode, options, stored, expected):
    """Recreate only the unique saved conversation without replaying the initial goal.

    Parameters: desktop - isolated dispatcher and observers; monkeypatch - login settings;
        tmp_path - project; mode - entry path; options - original selectors; stored - saved ID;
        expected - requested native ID, empty for rejection.
    Returns: None.
    """
    print(f"desktop={desktop} monkeypatch={monkeypatch} tmp_path={tmp_path} mode={mode} "
          f"options={options} stored={stored} expected={expected}")
    tracker, data, live, create, spawn = desktop
    native_sessions(data, tmp_path, "session" if mode == "legacy" else "session_v2")
    prefix = ["opencode", "--standalone", "--auto"]
    env = {"XDG_DATA_HOME": str(data), "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note",
           "OPENCODE_MODEL": "opencode/test-free"}
    row = sessions.record_session(
        kind="opencode", project_path=str(tmp_path), project_name="repo", summary="work",
        tmux_name="acc-opencode-goal", session_id="goal", runtime_session_id=stored,
        launch_env=env, launch_command=prefix + options + ["--prompt", "/goal original task"],
        pre_launch_runtime_session_id="ses_first",
    )
    if mode == "claimed":
        sessions.record_session(kind="opencode", project_path=str(tmp_path), project_name="repo",
                                summary="existing", tmux_name="acc-opencode-other",
                                session_id="other", runtime_session_id="ses_first")
        live.add("acc-opencode-other")
    if mode == "bulk":
        monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT", "opencode")
        assert tracker.main(["sessions", "restore"]) == 0
    else:
        if mode != "attach":
            monkeypatch.setenv("PHRASE_AUTOMATION_STARTUP_RESTORE", "1")
        assert tracker.main(["sessions", "attach", "goal"]) == (0 if expected else 1)
    if expected:
        create.assert_called_once()
        name, cwd, pane = create.call_args.args
        assert (name, cwd) == (row["tmux_name"], str(tmp_path))
        index = pane.index("--env-json") + 1
        assert json.loads(pane[index]).items() >= env.items()
        assert pane[index + 1:] == prefix + ["--session", expected]
        assert sessions.get_session("goal")["runtime_session_id"] == expected
        assert spawn.call_count == int(mode != "bulk")
    else:
        create.assert_not_called()
        spawn.assert_not_called()
        assert sessions.get_session("goal") == row
    print(None)


@pytest.mark.parametrize("goal", [True, False])
def test_oca_capture_and_reboot(desktop, monkeypatch, tmp_path, goal):
    """Retain the native goal ID immediately or capture a fresh root after launch.

    Parameters: desktop - isolated ACC desktop; monkeypatch - launcher replacements;
        tmp_path - project; goal - whether the native conversation is preallocated.
    Returns: None.
    """
    print(f"desktop={desktop} monkeypatch={monkeypatch} tmp_path={tmp_path} goal={goal}")
    tracker, data, live, create, spawn = desktop
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: True)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda *_: str(project))
    monkeypatch.setattr(tracker, "verify_public_repository", lambda _: (True, "test/repo"))
    monkeypatch.setattr(tracker, "resolve_summary_label", Mock(return_value="Test"))
    monkeypatch.setattr(tracker, "set_launch_prompt_title", Mock())
    monkeypatch.setattr(tracker, "add_phrase_automation_in_progress_note",
                        Mock(return_value=("note", str(tmp_path / "notes.json"))))
    monkeypatch.setattr(tracker, "create_opencode_goal_session", Mock(return_value="ses_first"))
    monkeypatch.setattr(tracker, "_exec_agent_command_impl", lambda *_: pytest.fail("unwrapped launch"))
    with pytest.raises(SystemExit) as status:
        tracker.main(["oca", *([] if goal else ["-ng"]), "sample task"])
    assert status.value.code == 0
    row, = sessions.list_sessions()
    assert row["launch_env"]["PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID"] == "note"
    native_sessions(data, project)
    if goal:
        sessions.spawn_detached_runtime_session_id_capture.assert_not_called()
    else:
        assert tracker.main(["capture-runtime-session-id", "--tmux-name", row["tmux_name"],
                             "--attempts", "1"]) == 0
    expected = "ses_first" if goal else "ses_second"
    assert sessions.get_session(row["id"])["runtime_session_id"] == expected
    live.clear()
    create.reset_mock()
    spawn.reset_mock()
    monkeypatch.setenv("PHRASE_AUTOMATION_STARTUP_RESTORE", "1")
    assert tracker.main(["sessions", "attach", row["id"]]) == 0
    create.assert_called_once()
    spawn.assert_called_once()
    pane = create.call_args.args[2]
    assert pane[pane.index("--env-json") + 3:] == ["--standalone", "--auto", "--session", expected]
    print(None)
