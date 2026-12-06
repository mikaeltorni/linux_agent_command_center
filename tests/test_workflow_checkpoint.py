"""Regression for a live Vibe turn whose plan still shows worktree setup."""

import json
import os
from pathlib import Path
import subprocess
import sys
import time

from agent_workflow_status import read_workflow_progress
from test_kitty_outline import _host_with_mock_display


PLAN = """# Workflow

## Tasks
| Order | Task | Status | Details |
| --- | --- | --- | --- |
| 1 | Establish worktree | pending | Open the isolated checkout |
| 2 | Plan | complete | Click handling scope recorded |
| 3 | Write code | pending | Click handling improvements |
| 4 | Write documentation | pending | README |

## Microsteps
| Step | Phase | Feature | Stage | Action | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Establish worktree | - | - | Verify checkout | pending | |
| 2 | Plan | - | - | Inspect report | complete | Read back scope |
| 3 | Write code | clicks | 3.1 | Reproduce broken clicks | pending | |
| 4 | Write code | clicks | 3.2 | Fix clicks | pending | |
| 5 | Write code | clicks | 3.3 | Commit fix | pending | |
"""
HOOK = Path(__file__).resolve().parents[1] / "scripts/vibe_session_hook.py"


def test_overdue_plan_is_distinguished_from_current_outline_progress(tmp_path):
    """Mark old measurements as overdue during the owning turn.

    Parameters: tmp_path - isolated assigned-plan directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    now = time.time_ns()
    previous = now - 20 * 60 * 10**9
    plan = tmp_path / "session.md"
    request = plan.with_suffix(".request.json")
    request.write_text(json.dumps({"requested_at_ns": previous - 1, "mode": "task"}))
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(plan))
    assert host.workflow.spec.text() == "Establish worktree · Awaiting plan"

    plan.write_text("invalid workflow")
    host._refresh_workflow()
    assert host.workflow.spec.text() == "Establish worktree · Awaiting plan"
    plan.write_text(PLAN)
    os.utime(plan, ns=(previous, previous))
    host._refresh_workflow()
    assert host.workflow.spec.text(details=False) == "1 Establish worktree · 0 out of 1 · Plan update overdue"
    sibling, _ = _host_with_mock_display()
    sibling.set_workflow_project(str(tmp_path / "other-session.md"))
    assert sibling.workflow.spec.text() == "Awaiting plan"

    progress = read_workflow_progress(plan)
    assert progress.label == "1 Establish worktree · 0 out of 1 · Plan update overdue"
    assert progress.phase_counts("Establish worktree") == (0, 1)
    assert plan.read_text() == PLAN

    os.utime(plan, ns=(now, now))
    assert read_workflow_progress(plan).label == "1 Establish worktree · 0 out of 1"
    os.utime(plan, ns=(previous, previous))
    request.write_text(json.dumps({"requested_at_ns": now, "plan_requested_at_ns": previous - 1, "mode": "continue"}))
    assert not read_workflow_progress(plan).checkpoint_due

    request.write_text(json.dumps({"requested_at_ns": previous - 1, "mode": "task"}))
    plan.with_suffix(".completion.json").write_text(json.dumps({
        "requested_at_ns": previous - 1, "completed_at_ns": now, "outcome": "Complete",
    }))
    assert not read_workflow_progress(plan).checkpoint_due
    print(None)


def test_native_vibe_shell_completion_reminds_once_to_update_overdue_plan(tmp_path):
    """Remind the active main agent while leaving saved workflow evidence intact.

    Parameters: tmp_path - isolated Vibe state and plan.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    plan = tmp_path / "session.md"
    plan.write_text(PLAN)
    now = time.time_ns()
    previous = now - 20 * 60 * 10**9
    request = plan.with_suffix(".request.json")
    request.write_text(json.dumps({"requested_at_ns": previous - 1, "mode": "task"}))
    os.utime(plan, ns=(previous, previous))
    env = {**os.environ, "ACC_WORKFLOW_FILE": str(plan)}
    event = {"hook_event_name": "post_tool", "session_id": "vibe-session",
             "parent_session_id": None, "tool_name": "file_system.bash",
             "tool_status": "success", "duration_ms": 10408}
    cases = (
        ("child", {**event, "parent_session_id": "vibe-session"}, False),
        ("failed tool", {**event, "tool_status": "failure"}, False),
        ("shell completed", event, True),
        ("next tool", event, False),
        ("plan refreshed", event, False),
        ("next overdue checkpoint", event, True),
    )
    for name, payload, expected in cases:
        if name == "plan refreshed":
            os.utime(plan, ns=(now, now))
        if name == "next overdue checkpoint":
            newer = previous + 60 * 10**9
            os.utime(plan, ns=(newer, newer))
        result = subprocess.run(
            [sys.executable, str(HOOK), "--workflow-checkpoint"],
            input=json.dumps(payload), env=env, capture_output=True, text=True, timeout=5,
        )
        assert result.returncode == 0, (name, result.stderr)
        if expected:
            output = json.loads(result.stdout)
            assert output["system_message"] == "Plan update overdue"
            assert output["hook_specific_output"]["additional_context"] == (
                f"ACC reports an overdue workflow checkpoint for `{plan}`."
            )
        else:
            assert not result.stdout, name
        assert plan.read_text() == PLAN
    print(None)
