"""Public runtime selection and environment access for shell wrappers."""
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from test_agent_tracker_runtime_common import load_tracker_module


def test_wrapper_discovery():
    """Check wrapper, profile and environment precedence before opening process data.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    tracker = load_tracker_module()
    root = Path.home() / ".local/bin"
    for name, extra, env, expected in [
        ("codex2", [], {}, ("codex", "Codex 2")),
        ("qwen7", [], {}, ("qwen", "Local 7")),
        ("api", ["--profile", "qwen"], {}, ("api", "API")),
        ("codex", ["--profile", "qwen"], {}, ("qwen", "Codex")),
        ("qwen", [], {"CODEX_HOME": "/tmp/.codex-api", "ACC_LABEL": "job"}, ("api", "job")),
        ("codex４", [], {}, ("codex", "Codex ４")),
        ("codex", ["codex-agent-tracker"], {}, None),
        ("other", [], {}, None),
    ]:
        proc = {"pid": os.getpid(), "cmdline": ["/bin/bash", "-x", str(root / name), *extra]}
        with patch.object(tracker, "read_environ", return_value=env) as read:
            found = tracker.classify_process(proc)
        assert (None if found is None else (found["kind"], found["label"])) == expected, name
        assert read.call_count == int(expected is not None), name
        assert ("env" in proc) == (expected is not None), name
    print(None)


def test_scan_uses_snapshot_and_preserves_existing_agents(monkeypatch):
    """Keep top-level agents in PID order and leave existing state objects intact.
    Parameters: monkeypatch - isolated process and logging callbacks.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    parents = {30: 1, 21: 20, 20: 10, 10: 1, 40: 1, 50: 40, 60: 60}
    snapshot = {pid: {"pid": pid, "ppid": parent, "start_ticks": pid + 100}
                for pid, parent in parents.items()}
    monkeypatch.setattr(tracker, "all_processes", lambda: snapshot)
    template = dict(kind="codex", started_at="now", cwd="/repo", command="agent",
                    voice="a", codex_home="/home/example")
    monkeypatch.setattr(tracker, "classify_process", lambda proc: None if proc["pid"] == 20
                        else dict(template, label=str(proc["pid"])))
    logs = []
    monkeypatch.setattr(tracker, "append_log", logs.append)
    original = {"pid": "40"}
    agents = {"existing": original}
    state = {"agents": agents}
    assert tracker.has_ancestor(21, {10}, parents)
    assert not tracker.has_ancestor(60, {10}, parents)
    assert tracker.scan_live_agents(state) == ["10", "30", "60"]
    assert state["agents"] is agents and agents["existing"] is original
    assert list(agents) == ["existing", "scan-10-110", "scan-30-130", "scan-60-160"]
    assert agents["scan-10-110"]["discovered"] is True
    assert agents["scan-10-110"]["feature_key"] == ""
    assert tracker.scan_live_agents(state) == []
    assert logs == ["discovered: 10, 30, 60"]
    print(None)


def test_lookup_uses_saved_storage_and_excludes_launch_ids(monkeypatch):
    """Route saved and current homes without exposing unrelated environment fields.
    Parameters: monkeypatch - lookup and claim callbacks.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "claimed_runtime_session_ids", lambda *args, **kwargs: {"claimed"})
    env = {"GROK_HOME": "current", "XDG_DATA_HOME": "current"}
    entry = {"pre_launch_runtime_session_id": " previous ",
             "launch_env": {"GROK_HOME": "saved", "XDG_DATA_HOME": "saved"}}
    for kind, expected in [("grok", "/repo/saved"), ("opencode", "saved")]:
        with patch.object(tracker, f"latest_{kind}_session_id", return_value="selected") as lookup:
            assert tracker.lookup_runtime_session_id(kind, "/repo", env, entry=entry) == "selected", kind
            args, kwargs = lookup.call_args
            assert (args[1] if kind == "grok" else kwargs["data_home"]) == expected, kind
            assert kwargs["exclude_ids"] == {"previous", "claimed"}, kind
    assert tracker.lookup_runtime_session_id("unknown", "/repo") == ""
    print(None)


def test_cline_restore_storage(monkeypatch, tmp_path):
    """Use the projected Cline local directories and reject a pre-launch ID first.
    Parameters: monkeypatch - isolated storage hook; tmp_path - disposable project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "cline_history_env", lambda *args: {"CLINE_DATA_DIR": "saved"})
    entry = {"kind": "cline", "project_path": str(tmp_path), "pre_launch_runtime_session_id": "old"}
    database = tmp_path / "saved/db/sessions.db"
    database.parent.mkdir(parents=True)
    with closing(sqlite3.connect(database)) as conn:
        conn.execute("CREATE TABLE sessions (session_id TEXT, is_subagent INTEGER)")
        conn.executemany("INSERT INTO sessions VALUES (?, 0)", [("old",), ("fresh",)])
        conn.commit()
    manifest = tmp_path / "saved/sessions/other/other.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{"session_id":"other"}')
    with patch.object(tracker.subprocess, "run", side_effect=AssertionError("unexpected provider call")):
        for candidate, expected in [(" old ", False), ("", False), (" fresh ", True), ("other", True)]:
            assert tracker.runtime_session_id_exists(entry, candidate) is expected, candidate
    print(None)
