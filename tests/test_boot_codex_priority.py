"""Public login restore coverage for the taskbar's preferred Codex account."""

import json
import sqlite3
from contextlib import closing
from unittest.mock import Mock

import pytest

import tracker_sessions
from test_agent_sessions import load_tracker_module


@pytest.mark.parametrize("route,preferred,case,expected", [
    ("notes", 1, "transfer", 1),
    ("bulk", 2, "transfer", 2),
    ("notes", 2, "same-home", 2),
    ("notes", 1, "inferred", 1),
    ("bulk", 1, "competing-restore", 1),
    ("notes", 1, "conflict", None),
    ("bulk", 2, "missing", None),
    ("notes", 0, "transfer", 2),
    ("manual", 1, "transfer", 2),
    ("notes", 1, "other-provider", 2),
])
def test_restore_launches_exact_codex_conversation_on_login_priority(
    monkeypatch, tmp_path, route, preferred, case, expected,
):
    """Run login and manual commands with isolated account homes and launch effects.

    Parameters: monkeypatch - isolated environment and desktop effects; tmp_path - temporary
        registry and accounts; route - public entrypoint; preferred - taskbar account choice;
        case - saved session condition; expected - launched account or None if restore is refused.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} route={route} "
          f"preferred={preferred} case={case} expected={expected}")
    tracker = load_tracker_module()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT", "1")
    monkeypatch.delenv("PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID", raising=False)
    monkeypatch.delenv("PHRASE_AUTOMATION_NOTES_FILE", raising=False)
    monkeypatch.delenv("PHRASE_AUTOMATION_STARTUP_RESTORE", raising=False)
    if route == "notes":
        monkeypatch.setenv("PHRASE_AUTOMATION_STARTUP_RESTORE", "1")
    monkeypatch.setenv("TMUX", "test")
    homes = {1: tmp_path / ".codex", 2: tmp_path / ".codex-account-2"}
    for home in homes.values():
        (home / "sessions").mkdir(parents=True)
    (tmp_path / "codex-instances.json").write_text(json.dumps({
        "selected": 2 if preferred == 1 else 1,
        "instances": [{"id": number, "home": str(home)} for number, home in homes.items()],
    }))
    (tmp_path / "codex-priority").write_text(str(preferred))

    original = 1 if preferred == 2 and case != "same-home" else 2
    runtime_id = "019abcd0-0000-7000-8000-000000000001"
    rollout_name = f"rollout-{runtime_id}.jsonl"
    source = homes[original] / "sessions" / rollout_name
    if case != "missing":
        source.write_text(json.dumps({
            "type": "session_meta", "payload": {"id": runtime_id, "cwd": str(tmp_path)},
        }) + "\n")
    if case == "conflict":
        (homes[preferred] / "sessions" / rollout_name).write_text("different file")
    with closing(sqlite3.connect(homes[original] / "goals_1.sqlite")) as db, db:
        db.execute("CREATE TABLE thread_goals (thread_id TEXT PRIMARY KEY, objective TEXT)")
        db.execute("INSERT INTO thread_goals VALUES (?, ?)", (runtime_id, "Complete the work"))

    kind = "qwen" if case == "other-provider" else "codex"
    row = tracker_sessions.record_session(
        kind=kind, project_path=str(tmp_path), project_name="demo", summary="Demo",
        tmux_name=f"acc-{kind}-demo", session_id="demo", launch_command=[kind],
        launch_env={"CODEX_HOME": str(homes[original]),
                    **({} if case == "same-home" else {"ACC_CODEX_INSTANCE": str(original)})},
        root=tmp_path,
    )
    if case == "inferred":
        monkeypatch.setattr(tracker, "resolve_runtime_session_id_for_restore", lambda _: runtime_id)
    else:
        tracker_sessions.update_runtime_session_id(row["id"], runtime_id, root=tmp_path)
    live = Mock(side_effect=[False, False, True]) if case == "competing-restore" else Mock(return_value=False)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", live)
    monkeypatch.setattr(tracker, "runtime_session_id_exists", lambda entry, ident: ident == runtime_id)
    launch = Mock(return_value=1 if case == "competing-restore" else 0)
    monkeypatch.setattr(tracker_sessions, "create_tmux_agent_session", launch)
    monkeypatch.setattr(tracker_sessions, "spawn_terminal_with_command", Mock(return_value=0))
    monkeypatch.setattr(tracker_sessions, "spawn_detached_title_reassert", Mock())

    argv = ["sessions", "restore"] if route == "bulk" else ["sessions", "attach", row["id"]]
    args = tracker.parse_args(argv)
    status = args.func(args)
    saved = tracker_sessions.get_session(row["id"], root=tmp_path)
    assert saved["runtime_session_id"] == runtime_id
    if expected is None:
        launch.assert_not_called()
        assert saved["launch_env"] == row["launch_env"]
        assert status == (0 if route == "bulk" else 1)
    else:
        assert status == 0
        launch.assert_called_once()
        pane = launch.call_args.args[2]
        env = json.loads(pane[pane.index("--env-json") + 1])
        assert pane[-2:] == ["resume", runtime_id]
        assert env["CODEX_HOME"] == str(homes[expected])
        assert env["ACC_CODEX_INSTANCE"] == str(expected)
        assert saved["launch_env"]["CODEX_HOME"] == str(homes[expected])
        assert saved["launch_env"]["ACC_CODEX_INSTANCE"] == str(expected)
        if expected != original:
            assert (homes[expected] / "sessions" / rollout_name).samefile(source)
            with closing(sqlite3.connect(homes[expected] / "goals_1.sqlite")) as db:
                assert db.execute("SELECT * FROM thread_goals").fetchall() == [
                    (runtime_id, "Complete the work"),
                ]
    print(None)
