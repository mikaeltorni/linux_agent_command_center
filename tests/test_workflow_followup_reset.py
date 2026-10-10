"""Exercise prompt lifecycle through the menu and terminal workflow readers."""

import argparse
import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone

import pytest

import kitty_outline_helper as outline
from acc_model_status_bar import agent_workflow_payload, build_model_status_payload
from test_agent_tracker_runtime import load_tracker_module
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
        "ACC_WORKFLOW_FILE": str(plan), "CODEX_AGENT_FEATURE_KEY": "owned-feature"}}
    other = {"id": "second", "project_path": str(tmp_path), "launch_env": {
        "ACC_WORKFLOW_FILE": str(second), "CODEX_AGENT_FEATURE_KEY": "other-feature"}}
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
    monkeypatch.setattr(tracker, "list_sessions", lambda: [row, other])
    monkeypatch.setattr(tracker, "best_agent_for_session", lambda *args: agent)
    monkeypatch.setattr(tracker, "now", lambda: datetime.fromtimestamp(clock["epoch"], timezone.utc).isoformat())
    monkeypatch.setattr(tracker, "append_log", lambda *args: None)
    monkeypatch.setattr(tracker, "announce_prompt_start_async", lambda *args: None)
    monkeypatch.setattr(tracker, "announce_finish_async", lambda *args, **kwargs: None)
    monkeypatch.setattr(tracker, "stored_completion_message", lambda *args, **kwargs: "")
    monkeypatch.setattr(tracker, "update_all_finished_announcement", lambda *args: None)
    monkeypatch.setattr(outline.time, "monotonic", lambda: clock["poll"])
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
    assert before["label"] == ("Complete" if finished else "3.2 Write code · current · 1 out of 3")
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(plan))
    if finished:
        assert tracker.cmd_turn_complete(argparse.Namespace(token="owned", queue_id="", turn_id="old", status=0)) == 0
    assert submit_prompt(tracker, "new", "Implement the follow-up") == 0
    clock["poll"] += 1
    host._refresh_workflow()
    progress = agent_workflow_payload(row)
    assert progress["label"] == "Establish worktree · Awaiting plan"
    assert progress["available"] is False
    assert progress["completed"] == progress["total"] == progress["fraction"] == 0
    snapshot = build_model_status_payload(
        [{"kind": kind, "phase": "RUNNING", "tmux_name": "acc-first", "run_active": True}],
        [dict(row, kind=kind, tmux_name="acc-first")], worktree_for=lambda name: row["project_path"])
    assert snapshot["providers"][0]["agents"][0]["workflow"] == progress
    assert host.workflow.spec.text() == progress["label"]
    assert host.workflow.spec.tasks == ()
    assert host.workflow.spec.rectangles(100, now=0) == ((0, 100, (255, 198, 79)),)
    assert plan.read_text() == original
    assert second.read_text() == second_original
    other = dict(row, id="second", launch_env={"ACC_WORKFLOW_FILE": str(second)})
    assert agent_workflow_payload(other)["label"] == "Complete"
    if finished:
        archive = plan.with_name("first.finished.md")
        plan.rename(archive)
        assert archive.read_text() == original
    write_plan(plan, "in_progress", clock["epoch"] + 1)
    clock["poll"] += 1
    host._refresh_workflow()
    assert agent_workflow_payload(row)["label"] == "3.2 Write code · current · 1 out of 3"
    assert host.workflow.spec.text() == "3.2 Write code · current · 1 out of 3"
    assert "retained baseline" in plan.read_text()
    assert submit_prompt(tracker, "new", "Duplicate hook") == 0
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
    assert agent_workflow_payload(row)["label"] == "Establish worktree · Awaiting plan"
    assert state["agents"]["owned"]["active_started_at"] == "preserved timer"
    assert plan.read_text() == original
    write_plan(plan, "in_progress", clock["epoch"] + 1)
    clock["epoch"] += 2
    assert args.func(args) == 0
    assert agent_workflow_payload(row)["available"] is True
    args.prompt = "A different follow-up"
    assert args.func(args) == 0
    assert agent_workflow_payload(row)["available"] is False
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


def test_native_user_message_resets_during_an_active_turn(session):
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
    assert agent_workflow_payload(row)["label"] == "Establish worktree · Awaiting plan"
    assert plan.read_text() == original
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
    assert agent_workflow_payload(row)["label"] == "Establish worktree · Awaiting plan"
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
