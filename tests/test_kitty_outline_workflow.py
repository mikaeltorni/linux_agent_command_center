"""test_kitty_outline checks: workflow scenarios (split from tests/test_kitty_outline.py)."""

from __future__ import annotations
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from acc_window_index import read_window_index, window_index_path
from kitty_outline import AGENT_PHASE_BADGE_COLORS, FOCUSED_OUTLINE_HEX, RATE_LIMIT_OUTLINE_HEX, TITLEBAR_BUTTON_ZONE_PX, active_x11_window_id, KittyOutlineSync, KittyOutlineTarget, OutlineNoteInput, OutlinePlaceKey, banner_box_x, build_frame_age_line, build_frame_tags_line, build_outline_commands, build_outline_spec, outline_notes_from_status_entries, outline_place_needed, plan_outline_sync, rate_limited_outline_ids, resolve_outline_color, titlebar_button_zone_px
from kitty_outline_helper import BANNER_PAD_X, INDEX_BADGE_GAP_X, TAGS_GAP_X, AgeSpec, BannerSpec, FrameSpec, IndexSpec, MonitorRect, OutlineFrameHost, OutlineHelperApp, TagsSpec, TerminalBannerHost

from test_kitty_outline_common import (
    _age_banner_with_mock_display,
    _banner_with_mock_display,
    _done_place_key,
    _host_with_mock_display,
    _index_badge_with_mock_display,
    _prepare_corner_labels,
)


def test_workflow_stage_parser_reads_the_active_row(tmp_path):
    """The panel uses the one active row in the workflow plan."""
    from agent_workflow_status import read_workflow_stage

    plan = tmp_path / "tmp" / "workflow.md"
    plan.parent.mkdir()
    plan.write_text(
        "# Workflow\n\n## Tasks\n"
        "| Order | Task | Status | Details |\n"
        "| --- | --- | --- | --- |\n"
        "| 1 | Plan | complete | ready |\n"
        "| 2 | Establish worktree | complete | ready \\| isolated |\n"
        "| 3 | Write code | in_progress | editing |\n"
        "| 4 | Write documentation | pending | later |\n"
    )
    assert read_workflow_stage(tmp_path) == "Write code"
    plan.write_text(
        plan.read_text()
        .replace("| 3 | Write code | in_progress", "| 3 | Write code | complete")
        .replace("| 4 | Write documentation | pending", "| 4 | Write documentation | in_progress")
    )
    assert read_workflow_stage(tmp_path) == "Write documentation"
    assert read_workflow_stage(tmp_path / "missing") == ""


def test_workflow_stage_panel_is_below_the_titlebar_controls(monkeypatch):
    """The stage follows the right edge inside the terminal content area.

    Parameters: monkeypatch - substitute the X11 button bindings.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import kitty_outline_helper as helper
    from kitty_outline_helper import WorkflowProgressSpec

    monkeypatch.setattr(helper, "_X11", MagicMock())
    display = MagicMock()
    display.text_extents.return_value = (120, 14, 11)
    banner = TerminalBannerHost(display, "n1", align="right", y_offset=42)
    banner.spec = WorkflowProgressSpec((("Write code", "in_progress"),))
    banner.win = 10
    banner._draw = object()
    banner._ensure_window = lambda: True  # type: ignore[method-assign]
    banner._paint = lambda text, ascent: None  # type: ignore[method-assign]

    banner.place(100, 200, 800, thickness=4, parent=None, offset=None, now=1)

    x, y, width = display.place.call_args[0][1:4]
    assert y == 246
    assert x + width == 896
    print(None)


def test_workflow_protocol_carries_only_a_project_path():
    """The helper reads the plan locally, so tracker ticks do not send tasks."""
    from kitty_outline import build_frame_workflow_line

    line = build_frame_workflow_line("n1", "/repo with spaces")
    assert line.startswith("WORKFLOW n1 ")
    assert "repo with spaces" not in line
    assert build_frame_workflow_line("n1", "") == "WORKFLOW n1 -"


def test_workflow_project_is_remembered_before_its_frame(tmp_path):
    """An early source update is applied when the terminal frame arrives."""
    from kitty_outline import build_frame_workflow_line

    app = object.__new__(OutlineHelperApp)
    app.frames = {}
    app._workflows = {}
    app._handle_workflow(build_frame_workflow_line("n1", str(tmp_path)).split())
    assert app._workflows == {"n1": str(tmp_path)}

    app._handle_workflow(["WORKFLOW", "n1", "-"])
    assert app._workflows == {}


def test_workflow_progress_colors_completed_active_and_pending_phases(tmp_path):
    """A session file becomes four colored phase segments without checkbox text.

    Parameters: tmp_path - isolated workflow directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from agent_workflow_status import read_workflow_tasks
    from kitty_outline_helper import WorkflowProgressSpec

    plan = tmp_path / "tmp" / "workflow" / "session-1.md"
    plan.parent.mkdir(parents=True)
    plan.write_text(
        "# Workflow\n\n## Tasks\n"
        "| Order | Task | Status | Details |\n"
        "| --- | --- | --- | --- |\n"
        "| 1 | Plan | complete | ready |\n"
        "| 2 | Establish worktree | complete | ready |\n"
        "| 3 | Write code | in_progress | editing |\n"
        "| 4 | Write documentation | pending | later |\n"
    )
    tasks = read_workflow_tasks(plan)
    spec = WorkflowProgressSpec(tasks)
    assert spec.text(details=False) == "Write code"
    rectangles = spec.rectangles(280)
    assert len(rectangles) == 4
    assert [item[1] for item in rectangles] == [64, 65, 65, 65]
    assert rectangles[0][2] == (92, 168, 255)
    assert rectangles[1][2] == (174, 129, 255)
    assert rectangles[2][2] == (55, 211, 190)  # active step keeps its phase hue
    assert rectangles[3][2] == (96, 73, 46)  # pending docs keeps its hue, dimmed
    assert "[" not in spec.text()
    print(None)


def test_workflow_bar_has_compact_height_instead_of_a_checklist(monkeypatch):
    """The bar occupies one slim strip at the same top-right position.

    Parameters: monkeypatch - substitute the X11 button bindings.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import kitty_outline_helper as helper
    from kitty_outline_helper import WorkflowProgressSpec

    monkeypatch.setattr(helper, "_X11", MagicMock())
    display = MagicMock()
    display.text_extents.return_value = (120, 14, 11)
    banner = TerminalBannerHost(display, "n1", align="right", y_offset=42)
    banner.spec = WorkflowProgressSpec((("Plan", "complete"), ("Write code", "in_progress")))
    banner.win = 10
    banner._draw = object()
    banner._ensure_window = lambda: True  # type: ignore[method-assign]
    banner._paint = lambda text, ascent: None  # type: ignore[method-assign]

    banner._workflow_collapsed = True
    banner.place(100, 200, 800, thickness=4, parent=None, offset=None, now=1)

    assert display.place.call_args[0][4] == 8 + 6 + 14 + 2 * helper.BANNER_PAD_Y
    print(None)


def test_workflow_panel_reloads_the_agents_edited_plan(tmp_path, monkeypatch):
    """Pick up changed phase rows without a tracker protocol resend.

    Parameters: tmp_path - isolated project; monkeypatch - controlled clock.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import kitty_outline_helper as helper

    plan = tmp_path / "tmp/workflow.md"
    plan.parent.mkdir()
    content = (
        "# Workflow\n\n## Tasks\n"
        "| Order | Task | Status | Details |\n"
        "| --- | --- | --- | --- |\n"
        "| 1 | Plan | complete | ready |\n"
        "| 2 | Establish worktree | in_progress | work |\n"
    )
    plan.write_text(content)
    host, _ = _host_with_mock_display()
    monkeypatch.setattr(helper.time, "monotonic", lambda: 10.0)
    host.set_workflow_project(str(tmp_path))
    host._refresh_workflow()
    assert host.workflow.spec.tasks[-1] == ("Establish worktree", "in_progress")

    plan.write_text(content.replace("in_progress", "complete"))
    monkeypatch.setattr(helper.time, "monotonic", lambda: 11.0)
    host._refresh_workflow()
    assert host.workflow.spec.tasks[-1] == ("Establish worktree", "complete")
    print(None)


def test_unchanged_plan_is_worked_out_once(monkeypatch, capsys):
    """Repeated placement neither repeats the plan analysis nor prints the plan.

    Parameters: monkeypatch - analysis counter; capsys - printed diagnostics.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} capsys={capsys}")
    import kitty_outline_helper as helper
    from agent_workflow_status import WorkflowMicrostep

    steps = tuple(WorkflowMicrostep(number + 1, "Write code", status=status, evidence="", stage=f"3.{number}", action=f"Do the secret part {number}", feature="app/export")
                  for number, status in enumerate(("complete", "in_progress", "pending", "pending", "pending")))
    spec = helper.WorkflowProgressSpec((("Write code", "in_progress"),), steps, loaded_skills=("testing",))
    names = spec.text.__globals__
    calls = []
    for name in ("workflow_progress_blocks", "workflow_description_lines"):
        original = names[name]
        monkeypatch.setitem(names, name, lambda *args, original=original, name=name: calls.append(name) or original(*args))
    first = (spec.text(1.0), spec.without_skills.text(1.0), spec.text(1.0, details=False), spec.rectangles(200))
    seen = list(calls)
    capsys.readouterr()
    assert (spec.text(2.0), spec.without_skills.text(2.0), spec.text(2.0, details=False), spec.rectangles(200)) == first
    assert calls == seen and "secret part" not in capsys.readouterr().out
    assert "testing" in first[0] and "testing" not in first[1] and "\n" not in first[2]
    print(None)
