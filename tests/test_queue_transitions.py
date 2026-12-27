"""Local queue ownership, registration grace and stable idle timestamps."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from test_agent_tracker_runtime_common import load_tracker_module
from tracker_test_support import locked_state_stub


def test_queue_lifecycle(monkeypatch):
    """Preserve active jobs and let unregistered workers finish at ten seconds.
    Parameters: monkeypatch - controlled clock and logger.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    stamp = datetime.fromisoformat("2026-10-10T12:00:10+00:00")
    clock = SimpleNamespace(now=lambda tz: stamp, fromisoformat=datetime.fromisoformat)
    monkeypatch.setattr(tracker, "datetime", clock)
    monkeypatch.setattr(tracker, "append_log", lambda line: None)
    jobs = [{"id": name, "status": "running", "started_at": start} for name, start in [
        ("owned", "bad"), ("missing", "bad"), ("ready", "2026-10-10T12:00:00Z"),
        ("young", "2026-10-10T12:00:00.001Z")]]
    jobs[1]["finished_at"] = "previous"
    agents = {"one": {"kind": "qwen", "queue_id": "owned", "active_turn": True}}
    state = {"agents": agents, "qwen_queue": jobs, "all_done_announced": True}
    assert tracker.running_qwen_count(state) == 4
    tracker.mark_running_queue_done(state)
    assert [job["status"] for job in jobs] == ["running", "done", "done", "running"]
    assert jobs[1]["finished_at"] == "previous"
    assert tracker.queue_counts(state) == {"queued": 0, "running": 2, "done": 2, "cancelled": 0, "failed": 0}
    tracker.update_all_finished_announcement(state)
    assert state["all_done_since"] is None and not state["all_done_announced"]
    jobs.clear()
    assert tracker.running_qwen_count(state) == 1
    tracker.update_all_finished_announcement(state)
    assert state["all_done_since"] == stamp.isoformat()
    state.update(all_done_since="saved", all_done_announced=True)
    tracker.update_all_finished_announcement(state)
    assert state["all_done_since"] == "saved" and state["all_done_announced"]
    print(None)


@pytest.mark.parametrize("reason", ["missing", "cancelled", "earlier", "full"])
def test_slot_rejection(monkeypatch, reason):
    """Reject missing and cancelled jobs, waiting for priority and capacity.
    Parameters: monkeypatch - isolated queue and callbacks; reason - blocked scenario.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} reason={reason}")
    tracker = load_tracker_module()
    rows = [{"id": "test", "created_at": "b", "status": "queued"}]
    state = {"qwen_queue": rows, "settings": {"qwen_parallelism": 1}}
    if reason == "missing":
        rows.clear()
    elif reason == "cancelled":
        rows[0]["status"] = "cancelled"
    else:
        rows.append({"id": "other", "created_at": "a", "status": "queued" if reason == "earlier" else "running"})
    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))
    for name in ("clean_stale_agents", "scan_live_agents", "process_pending_qwen_interrupts",
                 "clean_stale_queue_items", "mark_running_queue_done"):
        monkeypatch.setattr(tracker, name, lambda state: None)
    waits = []
    monkeypatch.setattr(tracker.time, "sleep", lambda delay: waits.append(delay) or rows.clear())
    assert tracker.wait_for_qwen_slot_and_exec("test") == 1
    assert waits == ([2] if reason in {"earlier", "full"} else [])
    print(None)
