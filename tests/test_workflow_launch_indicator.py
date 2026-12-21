"""Check terminal workflow visibility before agents have written their plans."""

from unittest.mock import MagicMock

import pytest

import kitty_outline_helper as helper
from test_kitty_outline import _host_with_mock_display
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
    monkeypatch.setattr(helper.time, "monotonic", lambda: 0)
    host.set_workflow_project(str(plan))
    assert host.workflow.spec is not None
    assert host.workflow.spec.text() == "Awaiting plan"
    assert host.workflow.spec.tasks == ()
    assert host.workflow.spec.microsteps == ()
    assert host.workflow.spec.rectangles(280) == ((0, 280, (48, 52, 64)),)
    assert host.workflow.spec.rectangles(0) == ()
    assert plan.exists() is (content is not None)
    if content is not None:
        assert plan.read_bytes() == content
    print(None)


def test_initial_indicator_is_painted(tmp_path, monkeypatch):
    """Paint the startup text and strip through the real banner placement API.

    Parameters: tmp_path - isolated project; monkeypatch - X11 and clock stubs.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    host, display = _host_with_mock_display()
    monkeypatch.setattr(helper.time, "monotonic", lambda: 10)
    host.set_workflow_project(str(tmp_path / "tmp/workflow/task.md"))
    display.text_extents.return_value = (120, 14, 11)
    display.xft_color.return_value = helper.XftColor()
    host.workflow.win, host.workflow._draw = 10, object()
    host.workflow._ensure_window = lambda: True
    xft = MagicMock()
    monkeypatch.setattr(helper, "_XFT", xft)
    monkeypatch.setattr(helper, "_X11", MagicMock())
    assert host.workflow.place(100, 200, 800, 4, None, None, now=1) > 0
    display.paint_progress.assert_called_once()
    assert xft.XftDrawStringUtf8.call_args.args[5] == b"Awaiting plan"
    print(None)


def test_agent_plan_replaces_initial_indicator(tmp_path, monkeypatch):
    """Follow actual agent progress and return to awaiting when its plan vanishes.

    Parameters: tmp_path - isolated project; monkeypatch - controlled clock.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    plan = tmp_path / "task.md"
    host, _ = _host_with_mock_display()
    monkeypatch.setattr(helper.time, "monotonic", lambda: 10)
    host.set_workflow_project(str(plan))
    assert host.workflow.spec.text() == "Awaiting plan"
    content = ("## Tasks\n| 1 | Establish worktree | complete | isolated |\n"
               "| 2 | Plan | complete | saved |\n"
               "| 3 | Write code | in_progress | editing |\n"
               "| 4 | Write documentation | pending | later |\n"
               "## Microsteps\n| 1 | Write code | Edit parser | complete | done |\n"
               "| 2 | Write code | Verify parser | in_progress | running |\n")
    plan.write_text(content)
    monkeypatch.setattr(helper.time, "monotonic", lambda: 11)
    host._refresh_workflow()
    progress = read_workflow_progress(plan)
    assert host.workflow.spec.text().splitlines() == [
        "Write code 1 out of 2", *expected_stage_section(progress)]
    assert not host.workflow.spec.awaiting_plan
    plan.write_text(content.replace("in_progress", "complete").replace("pending", "complete"))
    monkeypatch.setattr(helper.time, "monotonic", lambda: 12)
    host._refresh_workflow()
    progress = read_workflow_progress(plan)
    assert host.workflow.spec.text().splitlines() == [
        "Complete", *expected_stage_section(progress)]
    plan.unlink()
    monkeypatch.setattr(helper.time, "monotonic", lambda: 13)
    host._refresh_workflow()
    assert host.workflow.spec.text() == "Awaiting plan"
    assert host.workflow.spec.tasks == ()
    print(None)


def test_clearing_workflow_source_hides_indicator(tmp_path, monkeypatch):
    """Hide the workflow strip when its session is no longer assigned.

    Parameters: tmp_path - isolated project; monkeypatch - controlled clock.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    host, _ = _host_with_mock_display()
    monkeypatch.setattr(helper.time, "monotonic", lambda: 10)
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
    monkeypatch.setattr(helper.time, "monotonic", lambda: 10)
    host.set_workflow_project(str(first))
    progress = read_workflow_progress(first)
    assert host.workflow.spec.text().splitlines() == [
        "Complete", *expected_stage_section(progress)]
    host.set_workflow_project(str(tmp_path / "second.md"))
    assert host.workflow.spec.text() == "Awaiting plan"
    assert first.read_text() == "## Tasks\n| 1 | Plan | complete | saved |\n"
    print(None)


def test_workflow_panel_leaves_first_terminal_line_visible(tmp_path, monkeypatch):
    """Place the workflow panel below the terminal's first text line.

    Parameters: tmp_path - isolated project; monkeypatch - X11 stubs.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    fixture_host, display = _host_with_mock_display()
    host = helper.OutlineFrameHost(display, fixture_host.spec)
    host.set_workflow_project(str(tmp_path / "task.md"))
    display.text_extents.return_value = (120, 14, 11)
    display.xft_color.return_value = helper.XftColor()
    host.workflow.win, host.workflow._draw = 10, object()
    host.workflow._ensure_window = lambda: True
    monkeypatch.setattr(helper, "_XFT", MagicMock())
    monkeypatch.setattr(helper, "_X11", MagicMock())
    host.workflow.place(100, 200, 800, 4, None, None, now=1)
    assert display.place.call_args.args[2] == 266
    print(None)
