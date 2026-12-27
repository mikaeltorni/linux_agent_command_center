"""Public session watch and process cleanup behavior."""
import os

from test_agent_tracker_runtime_common import load_tracker_module


def test_incremental_watch(tmp_path, monkeypatch):
    """Keep offsets in bytes, respect truncation and isolate missing files.
    Parameters: tmp_path - rollout folder; monkeypatch - controlled discovery and event callbacks.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    paths = [tmp_path / f"{index}.jsonl" for index in range(6)]
    for path in paths[:2]:
        path.write_text("before\n")
    seen = []
    monkeypatch.setattr(tracker, "list_session_files", lambda: paths)
    monkeypatch.setattr(tracker, "append_log", lambda text: None)
    monkeypatch.setattr(tracker, "recover_registered_session_turns", lambda state, files: None)
    monkeypatch.setattr(tracker, "process_session_line", lambda state, path, line: seen.append((path, line)) is None)
    state = {}
    assert tracker.watch_session_logs_once(state) == 0
    paths[0].write_text("before\né\n")
    paths[1].write_text("x\n")
    assert tracker.watch_session_logs_once(state) == 2
    assert seen == [(paths[0], "é\n"), (paths[1], "x\n")]
    assert state["session_offsets"] == {str(paths[0]): 10, str(paths[1]): 2}
    assert tracker.watch_session_logs_once(state) == 0
    long_line = "a" * 262145
    paths[2].write_bytes((long_line + "\r\nlast").encode())
    assert tracker.watch_session_logs_once(state) == 2
    assert seen[-2:] == [(paths[2], long_line + "\n"), (paths[2], "last")]
    assert state["session_offsets"][str(paths[2])] == len(long_line) + 6
    print(None)


def test_process_cleanup(monkeypatch):
    """Keep live agents, unowned queue items and prior terminal results intact.
    Parameters: monkeypatch - disable disk logging.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "append_log", lambda text: None)
    dead = 2 ** 22 + 7
    jobs = [{"status": status, "owner_pid": owner, "id": str(index)}
            for index, (status, owner) in enumerate([
                ("queued", dead), ("running", dead), ("done", "archived"),
                ("running", os.getpid()), ("queued", 0)])]
    agents = {"live": {"pid": os.getpid()}, "old": {"pid": dead, "label": "gone"}, "missing": {}}
    state = {"agents": agents, "qwen_queue": jobs}
    assert tracker.clean_stale_agents(state) == ["gone", "missing"]
    assert list(agents) == ["live"]
    assert tracker.clean_stale_queue_items(state) == ["0", "1"]
    assert [job["status"] for job in jobs] == ["cancelled", "failed", "done", "running", "queued"]
    assert all(job["finished_at"] and job["stale_reason"] == "owner process exited" for job in jobs[:2])
    assert tracker.clean_stale_queue_items(state) == []
    print(None)
