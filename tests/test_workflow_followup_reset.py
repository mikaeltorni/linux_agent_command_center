"""Exercise prompt lifecycle through the menu and terminal workflow readers."""

import argparse
import copy
import threading
import json
import os
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest

import kitty_outline_helper as outline
import harness_rate_worker
import agent_status_publisher as publisher
import acc_model_status_bar as model
from agent_workflow_status import read_workflow_progress, read_workflow_request_time, record_workflow_request
import agent_workflow_status as workflow
from acc_model_status_bar import agent_workflow_payload, build_model_status_payload
from test_agent_tracker_runtime import load_tracker_module
from test_workflow_stage_segments import expected_stage_section
from test_kitty_outline import _host_with_mock_display


PLAN = """# Workflow
## Tasks
| Order | Task | Status | Details |
| --- | --- | --- | --- |
| 1 | Establish worktree | complete | verified checkout |
| 2 | Plan | complete | saved plan |
| 3 | Write code | {status} | current work |
| 4 | Write documentation | {docs} | documentation |
## Microsteps
| Step | Phase | Feature | Stage | Action | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Write code | current | 3.1 | Check public behavior | complete | retained baseline |
| 2 | Write code | current | 3.2 | Implement behavior | {status} | current revision |
| 3 | Write code | current | 3.3 | Deliver behavior | {docs} | local delivery |
"""


def write_plan(path, status, timestamp):
    """Save independently specified plan rows and their update instant.

    Parameters: path - private plan file; status - code status; timestamp - update epoch.
    Returns: saved Markdown content.
    """
    print(f"path={path} status={status} timestamp={timestamp}")
    content = PLAN.format(status=status, docs="complete" if status == "complete" else "pending")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    os.utime(path, (timestamp, timestamp))
    print(content)
    return content


def submit_prompt(tracker, turn_id, prompt):
    """Submit a prompt through the tracker's documented command parser.

    Parameters: tracker - isolated command module; turn_id - native turn; prompt - user text.
    Returns: command exit status.
    """
    print(f"tracker={tracker} turn_id={turn_id} prompt={prompt}")
    args = tracker.parse_args(["turn-start", "--token", "owned", "--turn-id", turn_id, "--prompt", prompt])
    result = args.func(args)
    print(result)
    return result


@pytest.fixture
def session(tmp_path, monkeypatch):
    """Create isolated registered sessions and a controlled lifecycle clock.

    Parameters: tmp_path - isolated project; monkeypatch - side-effect and clock overrides.
    Returns: tracker, state, owning row, plan, independent plan, and mutable clock.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    plan = tmp_path / "tmp/workflow/first.md"
    second = tmp_path / "tmp/workflow/second.md"
    row = {"id": "first", "project_path": str(tmp_path), "launch_env": {
        "ACC_WORKFLOW_FILE": str(plan), "ACC_FEATURE_KEY": "owned-feature"}}
    other = {"id": "second", "project_path": str(tmp_path), "launch_env": {
        "ACC_WORKFLOW_FILE": str(second), "ACC_FEATURE_KEY": "other-feature"}}
    agent = {"token": "owned", "kind": "codex", "feature_key": "owned-feature",
             "active_turn": True, "active_turn_id": "old", "project_path": str(tmp_path)}
    state = {"agents": {"owned": agent}, "settings": {}, "qwen_queue": []}
    clock = {"epoch": datetime(2026, 6, 10, 12, tzinfo=timezone.utc).timestamp(), "poll": 10.0}

    @contextmanager
    def locked_state():
        """Expose only this test's tracker state.

        Parameters: none.
        Returns: context yielding the isolated state.
        """
        print("parameters=none")
        yield state
        print(None)

    monkeypatch.setattr(tracker, "locked_state", locked_state)
    monkeypatch.setattr(tracker, "load_state", lambda: copy.deepcopy(state))
    monkeypatch.setattr(tracker, "list_sessions", lambda: [row, other])
    monkeypatch.setattr(tracker, "best_agent_for_session", lambda *args: agent)
    monkeypatch.setattr(tracker, "now", lambda: datetime.fromtimestamp(clock["epoch"], timezone.utc).isoformat())
    monkeypatch.setattr(tracker, "append_log", lambda *args: None)
    monkeypatch.setattr(tracker, "announce_prompt_start_async", lambda *args: None)
    monkeypatch.setattr(tracker, "announce_finish_async", lambda *args, **kwargs: None)
    monkeypatch.setattr(tracker, "stored_completion_message", lambda *args, **kwargs: "")
    monkeypatch.setattr(tracker, "update_all_finished_announcement", lambda *args: None)
    monkeypatch.setattr(outline.time, "monotonic", lambda: clock["poll"])
    monkeypatch.setattr(workflow.time, "time_ns", lambda: int(clock["epoch"] * 10**9))
    result = tracker, state, row, plan, second, clock
    print(result)
    return result


@pytest.mark.parametrize("kind", ["codex", "claude", "grok"])
@pytest.mark.parametrize("finished", [False, True])
def test_new_prompt_resets_old_plan_in_menu_and_terminal(session, kind, finished):
    """Reset both consumers mid-task and after a public completion event.

    Parameters: session - isolated lifecycle; kind - tracked harness; finished - completed prior turn.
    Returns: None.
    """
    print(f"session={session} kind={kind} finished={finished}")
    tracker, state, row, plan, second, clock = session
    state["agents"]["owned"]["kind"] = kind
    original = write_plan(plan, "complete" if finished else "in_progress", clock["epoch"] - 10)
    second_original = write_plan(second, "complete", clock["epoch"] - 10)
    before = agent_workflow_payload(row)
    assert before["label"] == ("Complete" if finished else "3.2 Write code · 1 out of 3")
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(plan))
    if finished:
        assert tracker.cmd_turn_complete(argparse.Namespace(token="owned", queue_id="", turn_id="old", status=0)) == 0
    assert submit_prompt(tracker, "new", "Implement the follow-up") == 0
    clock["poll"] += 1
    host._refresh_workflow()
    progress = agent_workflow_payload(row)
    assert progress["label"] == "Investigate · Awaiting plan"
    assert progress["available"] is False
    assert progress["completed"] == progress["total"] == progress["fraction"] == 0
    snapshot = build_model_status_payload(
        [{"kind": kind, "phase": "RUNNING", "tmux_name": "acc-first", "run_active": True}],
        [dict(row, kind=kind, tmux_name="acc-first")], worktree_for=lambda name: row["project_path"])
    assert snapshot["providers"][0]["agents"][0]["workflow"] == progress
    assert host.workflow.spec.text() == progress["label"]
    assert host.workflow.spec.tasks == ()
    assert host.workflow.spec.rectangles(100, now=0) == ((0, 100, (255, 198, 79)),)
    assert plan.read_text() == ""
    archives = list(plan.parent.glob("first.*.previous.md"))
    assert len(archives) == 1 and archives[0].read_text() == original
    assert second.read_text() == second_original
    other = dict(row, id="second", launch_env={"ACC_WORKFLOW_FILE": str(second)})
    assert agent_workflow_payload(other)["label"] == "Complete"
    write_plan(plan, "in_progress", clock["epoch"] + 1)
    clock["poll"] += 1
    host._refresh_workflow()
    assert agent_workflow_payload(row)["label"] == "3.2 Write code · 1 out of 3"
    assert host.workflow.spec.text().splitlines() == [
        "3.2 Write code · 1 out of 3", *expected_stage_section(read_workflow_progress(plan))]
    assert "retained baseline" in plan.read_text()
    assert submit_prompt(tracker, "new", "Implement the follow-up") == 0
    assert agent_workflow_payload(row)["available"] is True
    print(None)


def test_completion_then_another_prompt_works_again_at_the_same_path(session):
    """Keep repeated completion/follow-up cycles independent in one conversation.

    Parameters: session - isolated registered lifecycle and private plan.
    Returns: None.
    """
    print(f"session={session}")
    tracker, state, row, plan, second, clock = session
    write_plan(plan, "complete", clock["epoch"] - 10)
    for turn in ("first-followup", "second-followup"):
        assert submit_prompt(tracker, turn, "Implement another change") == 0
        assert agent_workflow_payload(row)["available"] is False
        write_plan(plan, "complete", clock["epoch"] + 1)
        assert tracker.cmd_turn_complete(argparse.Namespace(token="owned", queue_id="", turn_id=turn, status=0)) == 0
        assert agent_workflow_payload(row)["label"] == "Complete"
        clock["epoch"] += 2
    print(None)


def test_midturn_hook_without_native_turn_id_requires_a_plan_update(session):
    """Accept a distinct steering prompt without restarting its lifecycle timer.

    Parameters: session - isolated registered session and active old turn.
    Returns: None.
    """
    print(f"session={session}")
    tracker, state, row, plan, second, clock = session
    original = write_plan(plan, "in_progress", clock["epoch"] - 10)
    state["agents"]["owned"]["active_started_at"] = "preserved timer"
    args = tracker.parse_args(["turn-start", "--token", "owned", "--prompt", "Handle another case"])
    assert args.func(args) == 0
    assert agent_workflow_payload(row)["label"] == "Updating plan · 3.2 Write code · 1 out of 3"
    assert state["agents"]["owned"]["active_started_at"] == "preserved timer"
    assert plan.read_text() == original + "\n\n> Follow-up received: Handle another case\n"
    write_plan(plan, "in_progress", clock["epoch"] + 1)
    clock["epoch"] += 2
    assert args.func(args) == 0
    assert agent_workflow_payload(row)["available"] is True
    args.prompt = "A different follow-up"
    assert args.func(args) == 0
    assert agent_workflow_payload(row)["label"] == "Updating plan · 3.2 Write code · 1 out of 3"
    print(None)


def test_unknown_token_and_unassigned_plan_cannot_reset_another_session(session):
    """Ignore unowned prompt hooks and keep foreign plan files untouched.

    Parameters: session - isolated registered session and independent plan.
    Returns: None.
    """
    print(f"session={session}")
    tracker, state, row, plan, second, clock = session
    original = write_plan(plan, "complete", clock["epoch"] - 10)
    other = write_plan(second, "complete", clock["epoch"] - 10)
    args = tracker.parse_args(["turn-start", "--token", "unknown", "--turn-id", "new"])
    assert args.func(args) == 0
    assert agent_workflow_payload(row)["label"] == "Complete"
    row["launch_env"]["ACC_WORKFLOW_FILE"] = str(second)
    assert submit_prompt(tracker, "new", "Wrong assigned file") == 0
    assert plan.read_text() == original
    assert second.read_text() == other
    assert not list(plan.parent.glob("*.request.json"))
    print(None)


def test_native_user_message_preserves_progress_during_an_active_turn(session):
    """Recognize a steering prompt even when no new turn-start hook arrives.

    Parameters: session - isolated tracked session and its owning plan.
    Returns: None.
    """
    print(f"session={session}")
    tracker, state, row, plan, second, clock = session
    original = write_plan(plan, "in_progress", clock["epoch"] - 10)
    line = json.dumps({"timestamp": tracker.now(), "type": "event_msg",
                       "payload": {"type": "user_message", "message": "Also handle this case"}})
    path = plan.parent / "rollout.jsonl"
    tracker.process_session_line(state, path, line)
    assert agent_workflow_payload(row)["label"] == "Updating plan · 3.2 Write code · 1 out of 3"
    assert plan.read_text() == original + "\n\n> Follow-up received: Also handle this case\n"
    revised = write_plan(plan, "in_progress", clock["epoch"] + 1)
    tracker.process_session_line(state, path, line)
    assert agent_workflow_payload(row)["available"] is True
    assert plan.read_text() == revised
    print(None)


@pytest.mark.parametrize("content", [None, "not a workflow", "## Tasks\n| 1 | Plan | invalid | bad |\n"])
def test_followup_waits_for_a_valid_agent_plan(session, content):
    """Keep reset visible through missing/invalid plans and follow later valid rows.

    Parameters: session - isolated lifecycle; content - missing or invalid Markdown.
    Returns: None.
    """
    print(f"session={session} content={content}")
    tracker, state, row, plan, second, clock = session
    assert agent_workflow_payload(row)["label"] == "Awaiting plan"
    assert submit_prompt(tracker, "new", "Start the work") == 0
    if content is not None:
        plan.write_text(content)
        os.utime(plan, (clock["epoch"] + 1, clock["epoch"] + 1))
    assert agent_workflow_payload(row)["label"] == "Investigate · Awaiting plan"
    write_plan(plan, "in_progress", clock["epoch"] + 2)
    assert agent_workflow_payload(row)["available"] is True
    print(None)


def test_late_native_event_does_not_hide_a_fresh_plan(session):
    """Use submission time rather than watcher time when the agent updates first.

    Parameters: session - isolated registered lifecycle and clock.
    Returns: None.
    """
    print(f"session={session}")
    tracker, state, row, plan, second, clock = session
    original = write_plan(plan, "in_progress", clock["epoch"] + 1)
    tracker.process_session_line(state, plan.parent / "rollout.jsonl", json.dumps({
        "timestamp": tracker.now(), "type": "event_msg",
        "payload": {"type": "user_message", "message": "Already planned"}}))
    assert agent_workflow_payload(row)["available"] is True
    assert plan.read_text() == original
    print(None)


@pytest.mark.parametrize("kind", ["codex", "claude", "grok"])
@pytest.mark.parametrize("update_while_blocked", [False, True])
def test_prompt_resets_ui_before_tracker_lock_is_available(session, monkeypatch, kind, update_while_blocked):
    """Reset terminal and taskbar presentation while lifecycle work waits on a lock.

    Parameters: session - isolated lifecycle; monkeypatch - tracker lock replacement;
        kind - tracked harness owning the prompt; update_while_blocked - save a
        fresh plan while the lifecycle hook is waiting.
    Returns: None.
    """
    print(f"session={session} monkeypatch={monkeypatch} kind={kind} update_while_blocked={update_while_blocked}")
    tracker, state, row, plan, second, clock = session
    state["agents"]["owned"].update(kind=kind, active_turn=False)
    original = write_plan(plan, "complete", clock["epoch"] - 10)
    other = write_plan(second, "complete", clock["epoch"] - 10)
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(plan))
    assert host.workflow.spec.text().splitlines() == [
        "Complete", *expected_stage_section(read_workflow_progress(plan))]
    entered = threading.Event()
    release = threading.Event()
    result = []

    @contextmanager
    def blocked_state():
        """Hold the lifecycle lock until UI observations finish.

        Parameters: none.
        Returns: context yielding private tracker state.
        """
        print("parameters=none")
        entered.set()
        assert release.wait(3)
        yield state
        print(None)

    def submit():
        """Run the public hook command on the blocked tracker.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        result.append(submit_prompt(tracker, "next", "Fix the display"))
        print(None)

    monkeypatch.setattr(tracker, "locked_state", blocked_state)
    worker = threading.Thread(target=submit)
    worker.start()
    try:
        assert entered.wait(1)
        assert agent_workflow_payload(row)["label"] == "Investigate · Awaiting plan"
        # This is the next display frame, without advancing the old half-second timer.
        host._refresh_workflow()
        assert host.workflow.spec.text() == "Investigate · Awaiting plan"
        snapshot = build_model_status_payload(
            [{"kind": kind, "phase": "DONE", "tmux_name": "acc-first",
              "ready_completed_at": datetime.fromtimestamp(clock["epoch"] - 5, timezone.utc).isoformat(),
              "run_active": False, "task_time_estimate": {"label": "old estimate"}}],
            [dict(row, kind=kind, tmux_name="acc-first")],
            worktree_for=lambda name: row["project_path"])
        visible = snapshot["providers"][0]["agents"][0]
        assert visible["workflow"]["label"] == "Investigate · Awaiting plan"
        assert visible["phase"] == "RUNNING"
        assert visible["ready_completed_at"] == ""
        assert visible["task_time_estimate"] is None
        assert state["agents"]["owned"]["active_turn"] is False
        assert agent_workflow_payload(dict(row, id="second", launch_env={"ACC_WORKFLOW_FILE": str(second)}))["label"] == "Complete"
        assert plan.read_text() == ""
        archives = list(plan.parent.glob("first.*.previous.md"))
        assert len(archives) == 1 and archives[0].read_text() == original
        assert second.read_text() == other
        if update_while_blocked:
            write_plan(plan, "in_progress", clock["epoch"] + 1)
            assert agent_workflow_payload(row)["available"] is True
    finally:
        release.set()
        worker.join(3)
    assert not worker.is_alive()
    assert result == [0]
    assert state["agents"]["owned"]["active_turn"] is True
    if update_while_blocked:
        assert agent_workflow_payload(row)["available"] is True
    revised = write_plan(plan, "in_progress", clock["epoch"] + 1)
    host._refresh_workflow()
    assert host.workflow.spec.text().splitlines() == [
        "3.2 Write code · 1 out of 3", *expected_stage_section(read_workflow_progress(plan))]
    assert submit_prompt(tracker, "next", "Fix the display") == 0
    assert agent_workflow_payload(row)["available"] is True
    assert plan.read_text() == revised
    print(None)


@pytest.mark.parametrize("completed_offset", [-1, 0, 1])
def test_pending_plan_does_not_hide_a_new_completion(session, completed_offset):
    """Hide only completion proof older than the submitted prompt.

    Parameters: session - isolated prompt lifecycle; completed_offset - completion
        seconds relative to the prompt checkpoint.
    Returns: None.
    """
    print(f"session={session} completed_offset={completed_offset}")
    tracker, state, row, plan, second, clock = session
    write_plan(plan, "complete", clock["epoch"] - 10)
    assert submit_prompt(tracker, "next", "Implement another change") == 0
    completed_at = datetime.fromtimestamp(clock["epoch"] + completed_offset, timezone.utc).isoformat()
    source = {"kind": "codex", "phase": "DONE", "tmux_name": "acc-first",
              "run_started_at": "2026-06-10T11:00:00+00:00", "run_active": False,
              "ready_completed_at": completed_at}
    snapshot = build_model_status_payload([source], [dict(row, kind="codex", tmux_name="acc-first")],
                                          worktree_for=lambda name: row["project_path"])
    visible = snapshot["providers"][0]["agents"][0]
    if completed_offset < 0:
        assert visible["phase"] == "RUNNING"
        assert visible["run_started_at"] == ""
        assert visible["ready_completed_at"] == ""
        assert visible["workflow"]["available"] is False
    else:
        assert visible["phase"] == "DONE"
        assert visible["ready_completed_at"] == completed_at
        assert visible["workflow"] is None
    assert source["phase"] == "DONE"
    assert source["ready_completed_at"] == completed_at
    print(None)


def test_background_taskbar_publication_does_not_wait_for_lifecycle_lock(session, monkeypatch):
    """Deliver the reset to the taskbar file while the prompt hook waits.

    Parameters: session - private tracker and workflow; monkeypatch - external
        probes and lifecycle lock isolation.
    Returns: None.
    """
    print(f"session={session} monkeypatch={monkeypatch}")
    tracker, state, row, plan, second, clock = session
    completed_at = datetime.fromtimestamp(clock["epoch"] - 5, timezone.utc).isoformat()
    state["agents"]["owned"].update(active_turn=False, active_completed_at=completed_at)
    write_plan(plan, "complete", clock["epoch"] - 10)
    registry = [dict(row, kind="codex", tmux_name="acc-first")]
    destination = plan.parent / "display-state"
    entered = threading.Event()
    reset_visible = threading.Event()
    release = threading.Event()
    original = publisher.publish_agent_status_tick

    @contextmanager
    def blocked_state():
        """Wait for the UI assertion before allowing lifecycle mutation.

        Parameters: none.
        Returns: private state context.
        """
        print("parameters=none")
        entered.set()
        assert release.wait(3)
        yield state
        print(None)

    def publish(received_state, received_rows, **options):
        """Publish real taskbar JSON with independent lifecycle observations.

        Parameters: received_state - frozen tracker snapshot; received_rows -
            owning sessions; options - background cached rates.
        Returns: real published lifecycle snapshot.
        """
        print(f"received_state={received_state} received_rows={received_rows} options={options}")
        options["now"] = datetime.fromtimestamp(clock["epoch"], timezone.utc)
        result = original(received_state, received_rows, state_dir=destination,
                          capture_pane=lambda name: "› Ask Codex to do anything\n",
                          tmux_has_session=lambda name: True, apply_outlines=False,
                          activity_state={}, rate_limit_status={}, **options)
        document = json.loads((destination / model.PAYLOAD_FILENAME).read_text())
        visible = document["providers"][0]["agents"][0]
        if visible["workflow"] and visible["workflow"]["label"] == "Investigate · Awaiting plan":
            reset_visible.set()
        print(result)
        return result

    def submit():
        """Submit the next prompt through the actual command parser.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        assert submit_prompt(tracker, "next", "Reset the UI") == 0
        print(None)

    monkeypatch.setattr(tracker, "locked_state", blocked_state)
    monkeypatch.setattr(publisher, "publish_agent_status_tick", publish)
    monkeypatch.setattr(publisher, "default_state_dir", lambda: destination)
    monkeypatch.setattr(publisher.TaskTimeHistory, "backfill", lambda *args, **kwargs: 0)
    monkeypatch.setattr(harness_rate_worker, 'relay_rates', lambda stop, state: state.update(rows=[]))
    worker = threading.Thread(target=submit)
    try:
        with publisher.background_status_publisher(lambda: copy.deepcopy(state), lambda: registry):
            worker.start()
            assert entered.wait(1)
            assert reset_visible.wait(1), "taskbar publication waited for the scanner's lock"
            assert state["agents"]["owned"]["active_turn"] is False
            visible = json.loads((destination / model.PAYLOAD_FILENAME).read_text())["providers"][0]["agents"][0]
            assert visible["phase"] == "RUNNING"
            assert visible["ready_completed_at"] == ""
    finally:
        release.set()
        worker.join(3)
    assert not worker.is_alive()
    print(None)


def test_concurrent_prompt_checkpoints_keep_the_latest_submission(session):
    """Keep UI freshness monotonic across unlocked hooks and scanner writes.

    Parameters: session - private workflow and controlled submission clock.
    Returns: None.
    """
    print(f"session={session}")
    tracker, state, row, plan, second, clock = session
    original = write_plan(plan, "complete", clock["epoch"] - 10)
    submissions = [clock["epoch"] + offset for offset in (1, 7, 2, 9, 3, 8, 6, 4, 5)]
    with ThreadPoolExecutor(max_workers=9) as pool:
        results = list(pool.map(lambda timestamp: record_workflow_request(plan, timestamp), submissions))
    assert any(results)
    assert read_workflow_request_time(plan) == int((clock["epoch"] + 9) * 1_000_000_000)
    # The saved plan stays visible even when the newest checkpoint is newer than it.
    assert agent_workflow_payload(row)["label"] == "Complete"
    assert agent_workflow_payload(row)["available"] is True
    assert plan.read_text() == original
    assert record_workflow_request(plan, clock["epoch"] + 1) is False
    assert read_workflow_request_time(plan) == int((clock["epoch"] + 9) * 1_000_000_000)
    assert agent_workflow_payload(row)["available"] is True
    write_plan(plan, "in_progress", clock["epoch"] + 10)
    assert agent_workflow_payload(row)["available"] is True
    print(None)


def test_prompt_updates_existing_taskbar_payload_before_any_poll(session, monkeypatch):
    """Publish a prompt reset directly even when the full publisher is paused.

    Parameters: session - isolated lifecycle; monkeypatch - owning state root.
    Returns: None.
    """
    print(f"session={session} monkeypatch={monkeypatch}")
    tracker, state, row, plan, second, clock = session
    state["agents"]["owned"].update(active_turn=False)
    write_plan(plan, "complete", clock["epoch"] - 10)
    registry = [dict(row, kind="codex", tmux_name="acc-first")]
    old = {"kind": "codex", "phase": "DONE", "tmux_name": "acc-first",
           "ready_completed_at": datetime.fromtimestamp(clock["epoch"] - 5, timezone.utc).isoformat(),
           "run_active": False}
    destination = plan.parent / "display-state"
    monkeypatch.setattr(tracker, "STATE_DIR", destination)
    payload = build_model_status_payload([old], registry, worktree_for=lambda name: row["project_path"])
    model.write_model_status_payload(payload, path=destination / model.PAYLOAD_FILENAME)
    assert submit_prompt(tracker, "next", "Refresh immediately") == 0
    published = json.loads((destination / model.PAYLOAD_FILENAME).read_text())
    visible = published["providers"][0]["agents"][0]
    assert visible["workflow"]["label"] == "Investigate · Awaiting plan"
    assert visible["phase"] == "RUNNING"
    assert visible["ready_completed_at"] == ""
    # An already built old tick must not erase the prompt when it eventually writes.
    model.write_model_status_payload(payload, path=destination / model.PAYLOAD_FILENAME, registry_rows=registry)
    published = json.loads((destination / model.PAYLOAD_FILENAME).read_text())
    assert published["providers"][0]["agents"][0]["workflow"]["available"] is False
    write_plan(plan, "in_progress", clock["epoch"] + 1)
    model.write_model_status_payload(payload, path=destination / model.PAYLOAD_FILENAME, registry_rows=registry)
    visible = json.loads((destination / model.PAYLOAD_FILENAME).read_text())["providers"][0]["agents"][0]
    assert visible["phase"] == "RUNNING"
    assert visible["workflow"]["label"] == "3.2 Write code · 1 out of 3"
    print(None)


def test_promptless_hook_turn_retains_saved_plan(session):
    """An automatic promptless turn keeps the saved plan instead of awaiting.

    Regression: Antigravity-style lifecycle hooks carry no prompt text, and
    wiping the plan at every such turn left the console stuck on
    ``Investigate · Awaiting plan`` while work continued.

    Parameters: session - isolated registered lifecycle and private plan.
    Returns: None.
    """
    print(f"session={session}")
    tracker, state, row, plan, second, clock = session
    write_plan(plan, "in_progress", clock["epoch"] - 10)
    state["agents"]["owned"]["active_turn"] = False
    state["agents"]["owned"]["active_turn_id"] = ""
    assert submit_prompt(tracker, "old", "Initial task") == 0
    assert plan.read_text() == ""
    clock["epoch"] += 2
    write_plan(plan, "in_progress", clock["epoch"] - 1)
    assert agent_workflow_payload(row)["available"] is True
    original = plan.read_text()
    archives_before = list(plan.parent.glob("first.*.previous.md"))
    state["agents"]["owned"]["active_turn"] = True
    state["agents"]["owned"]["active_turn_id"] = "old"
    clock["epoch"] += 2
    args = tracker.parse_args(["turn-start", "--token", "owned", "--turn-id", "auto-1"])
    assert args.func(args) == 0
    assert plan.read_text() == original
    assert list(plan.parent.glob("first.*.previous.md")) == archives_before
    payload = agent_workflow_payload(row)
    assert payload["available"] is True
    assert "3.2 Write code" in payload["label"]
    # A real user prompt still starts a fresh plan.
    clock["epoch"] += 2
    assert submit_prompt(tracker, "new", "Start the next task") == 0
    assert plan.read_text() == ""
    assert agent_workflow_payload(row)["label"] == "Investigate · Awaiting plan"
    print(None)
