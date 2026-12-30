"""Public status-menu progress checks before task worktree or plan creation."""

from datetime import datetime, timezone

import pytest

from acc_model_status_bar import agent_workflow_payload, build_model_status_payload


@pytest.mark.parametrize("content", [None, "", "not a workflow plan", "## Tasks\n| 1 | Plan | invalid | ignored |\n"])
@pytest.mark.parametrize("worktree", [False, True])
def test_missing_plan_retains_indicator_without_invented_counts(tmp_path, content, worktree):
    """Show an awaiting-plan track without needing an editing checkout.

    Parameters: tmp_path - isolated launch project; content - absent or invalid
        private plan; worktree - whether a task checkout has been linked.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} content={content} worktree={worktree}")
    plan = tmp_path / "tmp" / "workflow" / "task.md"
    plan.parent.mkdir(parents=True)
    if content is not None:
        plan.write_text(content)
    registry = [{"id": "task", "kind": "codex", "tmux_name": "acc-task",
        "project_path": str(tmp_path), "launch_env": {"ACC_WORKFLOW_FILE": str(plan)}}]
    row = {"kind": "codex", "phase": "RUNNING", "tmux_name": "acc-task",
           "run_active": True, "run_started_at": "2026-10-07T12:00:00+00:00"}
    payload = build_model_status_payload([row], registry,
        now=datetime(2026, 10, 7, 12, 0, tzinfo=timezone.utc),
        worktree_for=lambda name: str(tmp_path / "task-checkout") if worktree else str(tmp_path))
    progress = payload["providers"][0]["agents"][0]["workflow"]
    assert progress is not None
    assert progress["label"] == "Awaiting plan"
    assert progress["available"] is False
    assert progress["completed"] == progress["total"] == 0
    assert progress["phase_completed"] == progress["phase_total"] == 0
    assert progress["fraction"] == 0
    assert progress["segments"] == [{"phase": "Investigate", "status": "pending"}]
    assert plan.exists() is (content is not None)
    print(None)


def test_plan_replaces_awaiting_indicator_before_worktree_creation(tmp_path):
    """Follow the task plan as soon as it exists, without checkout discovery.

    Parameters: tmp_path - isolated launch project.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    plan = tmp_path / "tmp" / "workflow" / "task.md"
    plan.parent.mkdir(parents=True)
    registry = {"id": "task", "project_path": str(tmp_path),
                "launch_env": {"ACC_WORKFLOW_FILE": str(plan)}}
    assert agent_workflow_payload(registry)["label"] == "Awaiting plan"
    plan.write_text("## Tasks\n| 1 | Establish worktree | pending | checkout |\n"
                    "| 2 | Plan | pending | plan |\n| 3 | Write code | pending | edit |\n"
                    "| 4 | Write documentation | pending | docs |\n")
    progress = agent_workflow_payload(registry)
    assert progress["label"] == "Establish worktree"
    assert progress["completed"] == 0
    assert progress["total"] == 4
    assert progress["segments"][0] == {
        "phase": "Establish worktree", "status": "pending",
        "label": "Establish worktree",
        "description": "Create an isolated task checkout",
    }
    assert progress["available"] is True
    assert not (tmp_path / "task-checkout").exists()
    print(None)


def test_unknown_project_retains_awaiting_indicator():
    """Keep a track when older sessions lack an absolute launch project.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    for registry in ({}, {"project_path": "relative"}):
        progress = agent_workflow_payload(registry)
        assert progress["label"] == "Awaiting plan"
        assert progress["available"] is False
    print(None)


def test_antigravity_compact_progress(tmp_path):
    """Read the three-column plan seen during a tracked Antigravity run.
    Parameters: tmp_path - isolated tracker and project.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from agent_workflow_status import read_workflow_progress

    plan = tmp_path / "tmp/workflow/session.md"
    plan.parent.mkdir(parents=True)
    entry = {"id": "session", "kind": "antigravity", "project_path": str(tmp_path),
             "launch_env": {"ACC_WORKFLOW_FILE": str(plan)}}
    plan.with_suffix(".request.json").write_text('{"requested_at_ns":1,"plan_requested_at_ns":1,"mode":"task"}')
    plan.write_text("")
    assert agent_workflow_payload(entry)["label"] == "Investigate · Awaiting plan"
    compact = """# Workflow Plan

## Tasks
| Task | Status | Evidence |
| --- | --- | --- |
| Investigate | done | inspected |
| Plan | done | scoped |
| Execute | in_progress | |

## Feature Queue
1. Change the display

## Microsteps
| Step | Status | Evidence |
| --- | --- | --- |
| Inspect existing behavior | done | checked |
| Plan change | done | recorded |
| Test behavior | in_progress | |
| Deliver | pending | |
"""
    planning = compact.replace("Execute | in_progress", "Execute | pending").replace("Plan | done", "Plan | in_progress")
    plan.write_text(planning)
    assert agent_workflow_payload(entry)["label"] == read_workflow_progress(plan).label == "2 Plan"
    assert not read_workflow_progress(plan).microsteps
    plan.write_text(compact)
    payload = agent_workflow_payload(entry)
    progress = read_workflow_progress(plan)
    assert payload["label"] == progress.label == "3 Write code · 2 out of 4"
    assert payload["segments"][-1]["owner"] == "A1"
    assert progress.tasks == (("Investigate", "complete"), ("Plan", "complete"), ("Write code", "in_progress"))
    assert progress.microsteps[2].action == "Test behavior"
    assert plan.read_text() == compact
    plan.write_text(compact.replace("in_progress", "done").replace("pending", "done"))
    assert agent_workflow_payload(entry)["label"] == read_workflow_progress(plan).label == "Complete"
    plan.write_text(compact.replace("Task | Status | Evidence", "Topic | Status | Evidence"))
    assert not agent_workflow_payload(entry)["available"]
    assert not read_workflow_progress(plan).tasks
    print(None)


def test_status_publishes_current_session_and_confirmed_worker_settings(tmp_path):
    """Use the current observation on the first status publication, including after a switch.
    Parameters: tmp_path - isolated tracker root.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    plan = tmp_path / "tmp" / "workflow" / "session.md"
    reports = plan.with_suffix(".agents")
    reports.mkdir(parents=True)
    plan.write_text("## Tasks\n| 1 | Write code | in_progress | - |\n"
                    "## Agent models\n- A1 | GPT-6 | unknown\n- S1 | Luna | low\n")
    (reports / "S1-edit.md").write_text(
        "## Microsteps\n| 1 | Write code | app/edit | 3.2 | Insert | in_progress | - |\n"
        "## Agent models\n- S1 | GPT-6 | unknown\n")
    owner = {"id": "session", "kind": "codex", "tmux_name": "acc-task", "project_path": str(tmp_path),
             "launch_env": {"ACC_WORKFLOW_FILE": str(plan)}}
    row = {"kind": "codex", "phase": "RUNNING", "tmux_name": "acc-task"}
    for observed, family, effort in [("gpt-6.3-astra", "Astra", "high"), ("gpt-6.2-sol", "Sol", "medium")]:
        owner["observed_model"] = observed
        row["reasoning_effort"] = effort
        payload = build_model_status_payload([row], [owner], worktree_for=lambda _: str(tmp_path))
        assert payload["providers"][0]["agents"][0]["workflow"]["agent_models"] == [
            {"agent": "A1", "model": family, "effort": effort},
            {"agent": "S1", "model": "Luna", "effort": "low"},
        ], observed
    print(None)
