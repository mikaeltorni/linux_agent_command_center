"""Exercise terminal launch and Notes login against an isolated ACC registry."""

import json
from unittest.mock import Mock

import pytest

import tracker_sessions
from test_agent_sessions import load_tracker_module


@pytest.mark.parametrize("command,flags,prefix", [
    ("aa", ["-ng"], ""),
    ("ag", [], "/goal "),
])
def test_antigravity_login(monkeypatch, tmp_path, command, flags, prefix):
    """Persist distinct note links and reopen each exact native conversation once.

    Parameters: monkeypatch - isolate Notes, tmux and desktop effects; tmp_path - temporary home;
        command - public launcher; flags - goal options; prefix - native prompt prefix.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} command={command} flags={flags} prefix={prefix}")
    monkeypatch.setenv("HOME", str(tmp_path))
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS", "1")
    monkeypatch.setenv("TMUX", "test")
    note_key = "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID"
    path_key = "PHRASE_AUTOMATION_NOTES_FILE"
    for key in (note_key, path_key, "PHRASE_AUTOMATION_STARTUP_RESTORE"):
        monkeypatch.delenv(key, raising=False)
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: True)
    notes = str(tmp_path / "notes.json")
    add = Mock(side_effect=[("one", notes), ("two", notes)])
    monkeypatch.setattr(tracker, "add_phrase_automation_in_progress_note", add)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda *_: str(project))
    monkeypatch.setattr(tracker, "set_launch_prompt_title", Mock())
    monkeypatch.setattr(tracker, "resolve_summary_label", Mock(return_value="Test"))
    monkeypatch.setattr(tracker, "lookup_runtime_session_id", Mock(return_value=""))
    monkeypatch.setattr(tracker, "_exec_agent_command_impl", lambda *_: pytest.fail("unwrapped launch"))
    live = set()
    create = Mock(side_effect=lambda name, *_: live.add(name) or 0)
    spawn = Mock(return_value=0)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", live.__contains__)
    monkeypatch.setattr(tracker_sessions, "create_tmux_agent_session", create)
    monkeypatch.setattr(tracker_sessions, "spawn_terminal_with_command", spawn)
    monkeypatch.setattr(tracker_sessions, "apply_session_window_title", Mock())
    monkeypatch.setattr(tracker_sessions, "spawn_detached_title_reassert", Mock())
    monkeypatch.setattr(tracker_sessions, "_tmux_clients_for_session", lambda _: [])
    history = tmp_path / ".gemini/antigravity-cli/conversations"
    history.mkdir(parents=True)
    bookmarks = []
    for number, note in enumerate(("one", "two"), 1):
        raw = (f"Workspace 8 Antigravity{number} reboot check. Reply only 'Antigravity{number} ready' "
               "and leave the session open. No project changes.")
        with pytest.raises(SystemExit) as exit_status:
            tracker.main([command, "-hydo", "-l", *flags, raw])
        assert exit_status.value.code == 0
        assert add.call_count == number
        assert add.call_args.args == (raw,)
        assert add.call_args.kwargs["harness"] == "aa"
        assert add.call_args.kwargs["model"] == "gemini-4-hydrogen-low"
        row, = [r for r in tracker_sessions.list_sessions() if r["launch_env"].get(note_key) == note]
        assert row["launch_env"][path_key] == notes
        assert row["launch_command"][-2:] == ["-i", prefix + raw]
        native = f"12345678-1111-2222-3333-{number:012d}"
        (history / f"{native}.db").touch()
        tracker_sessions.update_runtime_session_id(row["id"], native)
        bookmarks.append((row, native, note))

    live.clear()
    create.reset_mock()
    spawn.reset_mock()
    monkeypatch.setenv("PHRASE_AUTOMATION_STARTUP_RESTORE", "1")
    for number, (row, native, note) in enumerate(bookmarks, 1):
        assert tracker.main(["sessions", "attach", row["id"]]) == 0
        assert create.call_count == spawn.call_count == number
        name, _, pane = create.call_args.args
        assert name == row["tmux_name"]
        index = pane.index("--env-json") + 1
        assert json.loads(pane[index])[note_key] == note
        assert pane[index + 2:] == ["--model", "gemini-4-hydrogen-low", "--conversation", native]
        assert spawn.call_args.args[0].endswith(f"exec tmux attach -t {name}")
    assert add.call_count == 2
    print(None)


@pytest.mark.parametrize("argv", [
    ["aa"], ["ag"], ["aa", "-nn", "skip", "note"], ["ag", "-nn", "skip", "note"],
    ["aa", "linked", "prompt"],
])
def test_antigravity_note_exceptions(monkeypatch, tmp_path, argv):
    """Keep opted-out and empty runs unlinked and reuse Notes-originated links.

    Parameters: monkeypatch - isolate launch effects; tmp_path - test project; argv - launcher arguments.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} argv={argv}")
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: True)
    note_key = "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID"
    path_key = "PHRASE_AUTOMATION_NOTES_FILE"
    linked = "linked" in argv
    monkeypatch.setenv(note_key, "existing" if linked else "")
    monkeypatch.setenv(path_key, str(tmp_path / "notes.json") if linked else "")
    monkeypatch.setattr(tracker, "set_launch_prompt_title", Mock())
    monkeypatch.setattr(tracker, "resolve_project_root", lambda *_: str(tmp_path))
    add = Mock(return_value=("unexpected", "unexpected"))
    launch = Mock()
    monkeypatch.setattr(tracker, "add_phrase_automation_in_progress_note", add)
    monkeypatch.setattr(tracker, "exec_agent_command", launch)
    assert tracker.main(argv) == 127
    add.assert_not_called()
    launch.assert_called_once()
    _, _, env, native = launch.call_args.args
    assert (env.get(note_key) or "") == ("existing" if linked else "")
    if "-nn" in argv:
        assert native[-2:] == ["-i", "/goal skip note"]
    print(None)
