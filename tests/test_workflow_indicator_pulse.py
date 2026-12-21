"""Public rendering checks for the active workflow indicator's breathing cycle."""

from unittest.mock import MagicMock

import pytest

import kitty_outline_helper as helper
from agent_workflow_status import read_workflow_progress
from test_workflow_feature_cycle import cycle_plan
from test_workflow_stage_segments import expected_stage_section


@pytest.mark.parametrize("moment,wave", [(0, 1), (0.75, 0.5), (1.5, 0), (2.25, 0.5), (3, 1), (4.5, 0)])
def test_active_segment_flashes_toward_white_over_three_seconds(tmp_path, moment, wave):
    """Flash only the active segment toward white while its phase hue stays fixed.

    Parameters: tmp_path - independent plan directory; moment - cycle time;
        wave - independently expected zero-to-one-to-zero flash intensity.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} moment={moment} wave={wave}")
    progress = read_workflow_progress(cycle_plan(tmp_path))
    spec = helper.WorkflowProgressSpec(progress.tasks, progress.microsteps)
    baseline = spec.rectangles(280)
    assert baseline[2][2] == (55, 211, 190)  # active Write code stays teal at rest
    actual = spec.rectangles(280, now=moment)
    expected = tuple(round(channel + (255 - channel) * 0.85 * wave)
                     for channel in (55, 211, 190))
    assert actual[2][2] == expected
    assert [r[:2] for r in actual] == [r[:2] for r in baseline]
    assert actual[:2] == baseline[:2]
    assert actual[3:] == baseline[3:]
    assert spec.text(moment).splitlines() == [
        '3.2 Write code · 1 out of 6', *expected_stage_section(progress)]
    print(None)


@pytest.mark.parametrize("status", ["complete", "pending", "skipped", "in_progress", "awaiting"])
def test_phase_only_and_neutral_strips(tmp_path, status):
    """Animate phase-only progress while keeping all inactive and startup strips steady.

    Parameters: tmp_path - isolated test state; status - phase or startup status.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} status={status}")
    spec = helper.WorkflowProgressSpec((("Plan", status),), awaiting_plan=status == "awaiting")
    first = spec.rectangles(280, now=0)
    middle = spec.rectangles(280, now=1.5)
    assert (first != middle) is (status == "in_progress")
    assert spec.rectangles(0, now=1.5) == ()
    assert spec.rectangles(-1, now=1.5) == ()
    print(None)


def test_placement_animates_without_remapping_or_repainting_caption(tmp_path, monkeypatch):
    """Repaint changed bar pixels at frame cadence through the public placement API.

    Parameters: tmp_path - independent plan directory; monkeypatch - X11 stubs.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    progress = read_workflow_progress(cycle_plan(tmp_path))
    display = MagicMock()
    display.text_extents.return_value = (240, 14, 11)
    display.xft_color.return_value = helper.XftColor()
    banner = helper.TerminalBannerHost(display, "pulse", align="right", y_offset=42)
    banner.spec = helper.WorkflowProgressSpec(progress.tasks, progress.microsteps)
    banner.win, banner._draw = 10, object()
    banner._ensure_window = lambda: True
    xft = MagicMock()
    monkeypatch.setattr(helper, "_XFT", xft)
    monkeypatch.setattr(helper, "_X11", MagicMock())
    banner.place(100, 200, 800, 4, None, None, now=0)
    initial = display.paint_progress.call_args.args[1]
    display.place.reset_mock()
    display.paint_progress.reset_mock()
    xft.XftDrawStringUtf8.reset_mock()
    for moment in (0.25, 0.5, 0.75):
        banner.place(100, 200, 800, 4, None, None, now=moment)
    assert display.paint_progress.call_count == 3
    assert display.paint_progress.call_args.args[1][2][-1] != initial[2][-1]
    display.place.assert_not_called()
    xft.XftDrawStringUtf8.assert_not_called()
    display.paint_progress.reset_mock()
    banner.place(100, 200, 800, 4, None, None, now=0.75)
    display.paint_progress.assert_not_called()
    banner.update_spec(helper.WorkflowProgressSpec((("Plan", "complete"),)))
    banner.place(100, 200, 800, 4, None, None, now=0.8)
    display.place.reset_mock()
    display.paint_progress.reset_mock()
    banner.place(100, 200, 800, 4, None, None, now=0.9)
    display.paint_progress.assert_not_called()
    display.place.assert_not_called()
    print(None)
