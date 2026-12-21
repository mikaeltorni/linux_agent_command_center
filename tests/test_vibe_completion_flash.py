"""Public tracker-to-taskbar checks for missing Vibe end hooks."""

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

import agent_status_publisher as publisher
from agent_workflow_status import record_workflow_request
from test_workflow_progress import PHASES


@pytest.mark.parametrize("case", [
    "missing-hook", "normal-hook", "other-turn", "in-progress", "queued", "future", "journal", "failed",
])
def test_vibe_completion_flash(tmp_path, monkeypatch, case):
    """Only a confirmed end of the current Vibe turn can light its taskbar tile.

    Parameters: tmp_path - isolated tracker root; monkeypatch - desktop isolation; case - native evidence.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} case={case}")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", lambda: {})
    monkeypatch.setattr(publisher, "announce_finished_transition", MagicMock())
    name = "acc-vibe-task"
    native = "00000000-0000-0000-0000-000000000001"
    root = tmp_path / native
    projection = root / "generations/1/projection-state.json"
    projection.parent.mkdir(parents=True)
    (root / "CURRENT").write_text(json.dumps({"session_id": native, "generation": "1"}))
    rows = [{"id": name, "kind": "vibe", "tmux_name": name, "runtime_session_id": native,
             "vibe_transcript_path": str(root), "launch_env": {"ACC_FEATURE_KEY": name}}]
    end = datetime.now(timezone.utc).replace(microsecond=0)
    start = end - timedelta(minutes=19)
    plan = tmp_path / "workflow" / "session.md"
    rows[0]["project_path"] = str(tmp_path)
    rows[0]["launch_env"]["ACC_WORKFLOW_FILE"] = str(plan)
    assert record_workflow_request(plan, start.timestamp(), turn_id="turn-a")
    plan.write_text(PHASES.replace("in_progress", "complete").replace("pending", "complete"))
    agent = {"token": name, "kind": "vibe", "feature_key": name, "active_turn": True,
             "active_turn_id": "turn-a", "active_started_at": start.isoformat()}
    state = {"agents": {name: agent}}
    composer = "\n────────── Mistral Large 4[high] · auto approve ──\n>\n"
    turn = {"id": "turn-b" if case == "other-turn" else "turn-a", "sessionId": native,
            "startedAt": int(start.timestamp() * 1000),
            "completedAt": int(end.timestamp() * 1000) + (600000 if case == "future" else 0),
            "status": "in_progress" if case == "in-progress" else "completed"}
    if case == "failed":
        turn["status"] = "failed"
    if case == "journal":
        (root / "journal").mkdir()
        (root / "journal/2.jsonl").write_text(json.dumps({
            "sequence": 2, "type": "projection_delta",
            "payload": {"delta": [{"state": {"latestTurn": turn}}]},
        }) + "\n")
        turn["status"] = "in_progress"
    projection.write_text(json.dumps({"snapshot_sequence": 1, "snapshot": {
        "latestTurn": turn, "turnQueue": {"items": [{}] if case == "queued" else []}}}))
    expected = end.isoformat() if case in {"missing-hook", "journal"} else ""
    if case == "normal-hook":
        expected = (end - timedelta(seconds=1)).isoformat()
    for seconds in (-5, 8, 68):
        pane = ("⠸  Generating… (18m55s Esc/Ctrl+C to interrupt)" if seconds < 0 else "Finished.") + composer
        if seconds > 0 and case == "normal-hook":
            agent.update(active_turn=False, active_turn_id="", active_completed_at=expected)
        snapshot = publisher.publish_agent_status_tick(
            state, rows, now=end + timedelta(seconds=seconds), capture_pane=lambda _: pane,
            tmux_has_session=lambda _: True, state_dir=tmp_path, activity_state={},
            apply_outlines=False, rate_limit_status={}, harness_rates=[],
        )
        display = json.loads((tmp_path / "model_status_bar.json").read_text())
        for row in (snapshot["by_tmux"][name], display["providers"][0]["agents"][0]):
            assert row["phase"] == ("RUNNING" if seconds < 0 else "DONE")
            if expected and seconds > 0:
                assert row.get("workflow") is None
                assert not row["active_turn"]
            assert row["ready_completed_at"] == ("" if seconds < 0 else expected)
    print(None)
