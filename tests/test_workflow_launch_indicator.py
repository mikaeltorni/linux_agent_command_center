"""Check terminal workflow visibility before agents have written their plans."""


import pytest

from outline_panel import _host_with_mock_display
from test_workflow_stage_segments import expected_stage_section
from agent_workflow_status import read_workflow_progress


@pytest.mark.parametrize("content", [None, b"", b"not a plan", b"\xff"])
def test_initial_frame_shows_awaiting_plan(tmp_path, monkeypatch, content):
    """Show an honest startup indicator before a readable plan exists.

    Parameters: tmp_path - isolated project; monkeypatch - clock override;
        content - missing or invalid plan bytes.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} content={content}")
    plan = tmp_path / "tmp/workflow/task.md"
    plan.parent.mkdir(parents=True)
    if content is not None:
        plan.write_bytes(content)
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(plan))
    assert host.workflow.spec is not None
    assert host.workflow.spec.text() == "Awaiting plan"
    assert 'Awaiting plan' in host.workflow.spec.text()
    assert plan.exists() is (content is not None)
    if content is not None:
        assert plan.read_bytes() == content
    print(None)


def test_agent_plan_replaces_initial_indicator(tmp_path, monkeypatch):
    """Follow actual agent progress and return to awaiting when its plan vanishes.

    Parameters: tmp_path - isolated project; monkeypatch - controlled clock.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    plan = tmp_path / "task.md"
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(plan))
    assert host.workflow.spec.text() == "Awaiting plan"
    content = ("## Tasks\n| 1 | Establish worktree | complete | isolated |\n"
               "| 2 | Plan | complete | saved |\n"
               "| 3 | Write code | in_progress | editing |\n"
               "| 4 | Write documentation | pending | later |\n"
               "## Microsteps\n| 1 | Write code | Edit parser | complete | done |\n"
               "| 2 | Write code | Verify parser | in_progress | running |\n")
    plan.write_text(content)
    host._refresh_workflow()
    progress = read_workflow_progress(plan)
    assert host.workflow.spec.text().splitlines() == [
        "Write code 1 out of 2", *expected_stage_section(progress)]
    assert 'Awaiting plan' not in host.workflow.spec.text()
    plan.write_text(content.replace("in_progress", "complete").replace("pending", "complete"))
    host._refresh_workflow()
    progress = read_workflow_progress(plan)
    assert host.workflow.spec.text().splitlines() == [
        "Complete", *expected_stage_section(progress)]
    plan.unlink()
    host._refresh_workflow()
    assert host.workflow.spec.text() == "Awaiting plan"
    assert 'Awaiting plan' in host.workflow.spec.text()
    print(None)


def test_clearing_workflow_source_hides_indicator(tmp_path, monkeypatch):
    """Hide the workflow strip when its session is no longer assigned.

    Parameters: tmp_path - isolated project; monkeypatch - controlled clock.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(tmp_path / "task.md"))
    assert host.workflow.spec.text() == "Awaiting plan"
    host.set_workflow_project("")
    assert host.workflow.spec is None
    assert not (tmp_path / "task.md").exists()
    print(None)


def test_changing_session_source_resets_indicator(tmp_path, monkeypatch):
    """Keep a new session independent of an earlier session's completed plan.

    Parameters: tmp_path - shared temporary project; monkeypatch - fixed clock.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    first = tmp_path / "first.md"
    first.write_text("## Tasks\n| 1 | Plan | complete | saved |\n")
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(first))
    progress = read_workflow_progress(first)
    assert host.workflow.spec.text().splitlines() == [
        "Complete", *expected_stage_section(progress)]
    host.set_workflow_project(str(tmp_path / "second.md"))
    assert host.workflow.spec.text() == "Awaiting plan"
    assert first.read_text() == "## Tasks\n| 1 | Plan | complete | saved |\n"
    print(None)
