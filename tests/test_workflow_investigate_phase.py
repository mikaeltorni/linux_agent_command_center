"""Verify the investigation phase through the Kitty strip and taskbar payload."""

import kitty_outline_helper as helper
from acc_model_status_bar import agent_workflow_payload
from test_kitty_outline import _host_with_mock_display
from workflow_code_summaries import _ready_code_rows
from agent_workflow_status import read_workflow_progress
from test_workflow_stage_segments import expected_stage_section


def test_investigation_leads_workflow_display(tmp_path, monkeypatch):
    """Track real investigation, planning and worktree actions before the first code cycle.

    Parameters: tmp_path - isolated tracker directory; monkeypatch - display clock and state overrides.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path / "tracker"))
    plan = tmp_path / "tracker/workflow/session.md"
    plan.parent.mkdir(parents=True)
    project = tmp_path / "project"
    project.mkdir()
    registry = {"id": "session", "project_path": str(project),
                "launch_env": {"ACC_WORKFLOW_FILE": str(plan)}}
    host, _ = _host_with_mock_display()
    monkeypatch.setattr(helper.time, "monotonic", lambda: 10)
    source = """# Workflow
## Tasks
| 1 | Investigate | in_progress | Read-only discovery |
| 2 | Plan | pending | Scope and evidence |
| 3 | Establish worktree | pending | After planning |
| 4 | Write code | pending | Feature cycles |
| 5 | Write documentation | pending | README |
## Microsteps
| 1 | Investigate | - | - | Read the owning files | in_progress | owner found |
| 2 | Plan | - | - | Save the plan | pending | |
| 3 | Establish worktree | - | - | Isolate edits | pending | |
| 4 | Write code | acc/display | 3.1 | Check display | pending | |
| 5 | Write code | acc/display | 3.2 | Edit display | pending | |
| 6 | Write code | acc/display | 3.3 | Commit | pending | |
| 7 | Write documentation | - | - | Write README | pending | |
"""
    plan.write_text(source)
    host.set_workflow_project(str(plan))
    payload = agent_workflow_payload(registry)
    progress = read_workflow_progress(plan)
    assert host.workflow.spec.text().splitlines() == [
        payload["label"], *expected_stage_section(progress)]
    assert payload["label"] == "1 Investigate · 0 out of 1"
    assert [(s["phase"], s["status"]) for s in payload["segments"]] == [
        ("Investigate", "in_progress"), ("Plan", "pending"), ("Establish worktree", "pending"),
        ("Write code", "pending"),
        ("Write documentation", "pending"),
    ]
    assert host.workflow.spec.rectangles(280)[0][2] == (151, 196, 111)

    source = source.replace("in_progress", "complete").replace("| pending | Scope", "| in_progress | Scope")
    plan.write_text(source)
    monkeypatch.setattr(helper.time, "monotonic", lambda: 11)
    host._refresh_workflow()
    progress = read_workflow_progress(plan)
    assert host.workflow.spec.text().splitlines() == [
        agent_workflow_payload(registry)["label"], *expected_stage_section(progress)]
    assert agent_workflow_payload(registry)["label"] == "2 Plan · 0 out of 1"
    assert host.workflow.spec.rectangles(280)[0][2] == (151, 196, 111)

    source = source.replace("in_progress", "complete").replace(
        "Save the plan | pending", "Save the plan | complete"
    ).replace("pending | After planning", "in_progress | After planning")
    plan.write_text(source)
    assert agent_workflow_payload(registry)["label"] == "3 Establish worktree · 0 out of 1"

    source = source.replace("in_progress", "skipped").replace("Isolate edits | pending", "Isolate edits | skipped")
    plan.write_text(source)
    final = agent_workflow_payload(registry)
    assert final["label"] == "4.1 Write tests · 0 out of 3"
    assert final["segments"][2] == {
        "phase": "Establish worktree", "status": "skipped",
        "label": "Establish worktree", "description": "Create an isolated task checkout",
    }
    assert final["segments"][3] == {
        "phase": "Write code", "status": "pending",
        "steps": {"3.1": "pending", "3.2": "pending", "3.3": "pending"},
        "label": "Write code", "description": "○ Tests · ○ Implementation · ○ Commit",
    }
    assert _ready_code_rows(read_workflow_progress(plan))[0]["number"] == "4.2"
    print(None)
