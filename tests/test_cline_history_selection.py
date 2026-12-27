"""Cline project discovery and menu selection."""
import io
import json
from types import SimpleNamespace

from test_agent_tracker_runtime_common import load_tracker_module, _TtyStdin


def test_history_project_order(monkeypatch, capsys):
    """Distinguish provider order from the picker order and retain wrapped user text.
    Parameters: monkeypatch - controlled Cline and launch; capsys - terminal output.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} capsys={capsys}")
    tracker = load_tracker_module()
    history = [
        {"sessionId": "foreign", "workspaceRoot": "/other", "cwd": "/repo"},
        {"sessionId": "old", "cwd": "/repo", "updatedAt": "2025-01-01"},
        {"sessionId": "new", "workspaceRoot": "/repo/.", "updatedAt": "2026-02-03T11:20:30Z",
         "prompt": '<user_input mode="act">  this\n  request </user_input>'},
        {"workspaceRoot": "/repo"}, None,
    ]
    reply = SimpleNamespace(returncode=0, stdout=json.dumps(history))
    monkeypatch.setattr(tracker.subprocess, "run", lambda *args, **kwargs: reply)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "repo")
    assert tracker.latest_cline_session_id("/repo") == "old"
    assert tracker.cline_project_sessions("/repo") == [history[2], history[1]]
    stdin = _TtyStdin()
    monkeypatch.setattr(stdin, "readline", lambda: "1\n", raising=False)
    monkeypatch.setattr(tracker.sys, "stdin", stdin)
    monkeypatch.setattr(tracker, "launch_agent", lambda *args, **kwargs: kwargs["session_id"])
    assert tracker.cmd_resume_cline(tracker.parse_args(["clr"])) == "new"
    assert "2026-02-03 11:20  this request" in capsys.readouterr().err
    reply.stdout = "not json"
    assert tracker.cline_project_sessions("/repo") == []
    print(None)


def test_numbered_menu(monkeypatch):
    """Select by one-based position and cancel invalid input.
    Parameters: monkeypatch - isolated terminal input.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    for raw, expected in [(" ２ ", "b"), ("+1", "a"), ("0", ""), ("3", ""), ("x", ""), ("", "")]:
        monkeypatch.setattr(tracker.sys, "stdin", io.StringIO(raw))
        assert tracker.pick_from_menu("test", [("a", "One"), ("b", "Two")]) == expected, raw
    print(None)


def test_cline_session_restore(tmp_path, monkeypatch):
    """Resolve relative storage from the project and consult history for remote backends.
    Parameters: tmp_path - disposable project; monkeypatch - controlled history provider.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    calls = []
    reply = SimpleNamespace(returncode=0, stdout='[{"sessionId":"remote"}]')
    monkeypatch.setattr(tracker.subprocess, "run", lambda command, **kwargs: calls.append(command) or reply)
    manifest = tmp_path / "store/sessions/local/local.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{"session_id":"local"}')
    settings = {"CLINE_SESSION_BACKEND_MODE": "local", "CLINE_DATA_DIR": "store",
                "CLINE_SESSION_DATA_DIR": "", "CLINE_DB_DATA_DIR": "", "CLINE_SANDBOX": "0"}
    entry = {"kind": "cline", "project_path": str(tmp_path), "launch_env": settings}
    assert tracker.runtime_session_id_exists(entry, "local")
    assert not calls
    settings["CLINE_SESSION_BACKEND_MODE"] = "remote"
    assert not tracker.runtime_session_id_exists(entry, "local")
    assert tracker.runtime_session_id_exists(entry, "remote")
    assert len(calls) == 2
    print(None)
