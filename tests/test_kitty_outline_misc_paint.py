"""test_kitty_outline checks: misc_paint scenarios (split from tests/test_kitty_outline.py)."""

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


def test_behind_age_protocol_roundtrip_and_legacy_support():
    from agent_activity_age import ActivityAgeBanner
    banner = ActivityAgeBanner(since=1_000_000, behind=3)
    line = build_frame_age_line("n1", banner)
    assert line == "AGE n1 125 130 140 1000000 ago 3"
    app = object.__new__(OutlineHelperApp)
    app.frames = {}
    app._ages = {}
    app._handle_age(line.split())
    assert app._ages["n1"].text(1_000_125) == "↓3 · 2m ago"
    app._handle_age("AGE n1 125 130 140 1000000".split())
    assert app._ages["n1"].text(1_000_125) == "2m ago"
    app._handle_age("AGE n1 230 194 0 1000000 run 3".split())
    assert app._ages["n1"].text(1_000_007) == "↓3 · 0:07"
    app._handle_age("AGE n1 125 130 140 1000000 ago invalid".split())
    assert app._ages["n1"].text(1_000_007) == "7s ago"


def test_workflow_progress_paints_real_colored_rectangles(monkeypatch):
    """Paint live bar colors without moving the panel on animation ticks.

    Parameters: monkeypatch - isolated X11 substitutions.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import kitty_outline_helper as helper
    monkeypatch.setattr(helper, "_X11", MagicMock())
    display = MagicMock()
    display.text_extents.return_value = (120, 14, 11)
    banner = TerminalBannerHost(display, "n1", align="right", y_offset=42)
    banner.spec = helper.WorkflowProgressSpec((("Plan", "complete"), ("Write code", "in_progress")))
    banner._workflow_collapsed = True
    banner.win = 10
    banner._ensure_window = lambda: True
    banner.place(100, 200, 800, 4, None, None, now=1)
    assert display.paint_progress.call_count == 2  # progress strip and collapse chevron
    rectangles = display.paint_progress.call_args_list[0].args[1]
    assert len(rectangles) == 2
    assert all(rect[3] == 8 for rect in rectangles)
    assert rectangles[0][-1] != rectangles[1][-1]
    assert display.place.call_args.args[4] < 50
    display.paint_progress.reset_mock()
    display.place.reset_mock()
    banner.place(100, 200, 800, 4, None, None, now=1.1)
    display.paint_progress.assert_called_once()
    updated = display.paint_progress.call_args.args[1]
    assert updated[0] == rectangles[0]
    assert updated[1][:-1] == rectangles[1][:-1]
    assert updated[1][-1] != rectangles[1][-1]
    display.place.assert_not_called()
    print(None)


def test_titlebar_paints_checkout_counts_left_of_the_clock(monkeypatch):
    """Pass published checkout data through the AGE wire format and Xft paint.

    Parameters: monkeypatch - test-only replacements for X11 and cached Git data.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import ctypes
    from dataclasses import replace
    import agent_status_publisher as publisher
    import kitty_outline_helper as helper
    from agent_activity_age import activity_ages_for_entries
    from worktree_behind import WorktreeBehindCache

    behind = WorktreeBehindCache(thread_factory=lambda _target: None)
    outgoing = WorktreeBehindCache(thread_factory=lambda _target: None)
    behind.put("/repo/worktree", 3)
    outgoing.put("/repo/worktree", frozenset({"commit-one", "commit-two"}))
    outgoing.put("/repo/main", frozenset({"unrelated"}))
    monkeypatch.setattr(publisher, "_worktree_behind_cache", behind)
    monkeypatch.setattr(publisher, "_review_commits_cache", outgoing)
    monkeypatch.setattr(publisher, "newest_change_epochs", lambda _paths: {})
    entry = {
        "tmux_name": "n1", "project_path": "/repo/main", "worktree_path": "/repo/worktree",
        "last_activity_at": "2023-11-14T22:13:20+00:00",
    }
    rows = publisher.annotate_worktree_changes([
        dict(entry, review_worktrees=["/repo/worktree"]),
        dict(entry, tmux_name="idle", review_worktrees=[]),
    ])
    ages = activity_ages_for_entries(rows)
    driver_age = ages["n1"]
    app = object.__new__(OutlineHelperApp)
    app.frames = {}
    app._ages = {}
    app._handle_age(build_frame_age_line("n1", driver_age).split())
    age = app._ages["n1"]
    now = 1_700_000_125
    assert age.text(now) == "↑2 ↓3 · 2m ago"
    assert driver_age.text(now) == age.text(now)
    assert driver_age.fingerprint() != replace(driver_age, unpushed=0).fingerprint()
    running = replace(driver_age, running=True, behind=0, estimate_label="~5m left")
    app._handle_age(build_frame_age_line("n1", running).split())
    assert app._ages["n1"].text(now) == "↑2 · 2:05 · ~5m left"
    app._handle_age(build_frame_age_line("idle", ages["idle"]).split())
    assert app._ages["idle"].text(now) == "↓3 · 2m ago"

    xft, x11 = MagicMock(), MagicMock()
    monkeypatch.setattr(helper, "_XFT", xft)
    monkeypatch.setattr(helper, "_X11", x11)
    display = MagicMock()
    display.text_extents.side_effect = lambda value: (len(value) * 6, 14, 11)
    colors = {(94, 234, 174): ctypes.c_int(1), (255, 184, 92): ctypes.c_int(2),
              age.rgb: ctypes.c_int(3)}
    display.xft_color.side_effect = colors.__getitem__
    host = TerminalBannerHost(display, "n1", align="right")
    host.update_spec(age)
    host._ensure_window = lambda: True
    host._draw = object()

    text = age.text(now)
    assert host.place(0, 0, 400, 4, None, None, now=now) == len(text) * 6 + 2 * BANNER_PAD_X
    calls = [call.args for call in xft.XftDrawStringUtf8.call_args_list]
    assert [(args[1]._obj.value, args[3], args[5].decode()) for args in calls] == [
        (1, BANNER_PAD_X, "↑2 "),
        (2, BANNER_PAD_X + 18, "↓3 "),
        (3, BANNER_PAD_X + 36, "· 2m ago"),
    ]
    print(None)


def test_completed_question_box_toggles_details_from_x11_click(monkeypatch):
    """Click the completed panel and inspect the resulting draw calls.

    Parameters: monkeypatch - isolated X11 and Xft bindings.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import ctypes
    from types import SimpleNamespace

    import kitty_outline_helper as helper
    from summary_inline_x11 import Event, InlineSummaryController

    x11, display = MagicMock(), MagicMock()
    monkeypatch.setattr(helper, "_X11", x11)
    display.text_extents.side_effect = lambda text: (len(text) * 7, 14, 11)
    panel = TerminalBannerHost(display, "question", align="right")
    panel.win = 10
    panel._ensure_window = lambda: True
    panel._paint = MagicMock()
    spec = helper.WorkflowProgressSpec(
        (("Write code", "complete"),), ended="Complete",
        interaction_mode="question", interaction_state="complete",
        code_summaries=({"number": "1.2", "summary": "Workstation profile", "status": "complete"},),
        loaded_skills=("setup-repository-guidelines",),
    )
    panel.update_spec(spec)
    host = SimpleNamespace(spec=SimpleNamespace(x11_id=42), workflow=panel)
    controller = InlineSummaryController(display, x11, MagicMock(), MagicMock())
    panel.place(0, 0, 800, 4, None, None, now=1)
    expanded = panel._paint.call_args.args[0]
    assert expanded.splitlines()[0] == "Question answered · Complete"
    assert "Completed:\n1 · Workstation profile" in expanded
    assert "setup-repository-guidelines" in expanded
    assert display.paint_progress.call_count == 1
    expanded_height = display.place.call_args.args[4]

    event = Event()
    event.type = 4
    event.button.x, event.button.y = 2, expanded_height - 2
    x11.XNextEvent.side_effect = lambda dpy, pointer: ctypes.memmove(pointer, ctypes.byref(event), ctypes.sizeof(event))
    for button, window, expected in (
        (1, 11, expanded),
        (3, 10, expanded),
        (1, 10, "Question answered · Complete"),
        (1, 10, expanded),
    ):
        event.button.button = button
        event.button.window = window
        display.paint_progress.reset_mock()
        x11.XPending.side_effect = [1, 0]
        controller.poll({"question": host})
        panel.place(0, 0, 800, 4, None, None, now=1.1)
        assert panel._paint.call_args.args[0] == expected, (button, window)
        if expected != expanded:
            width, height = display.place.call_args.args[3:5]
            assert height == 8 + 6 + 14 + 2 * helper.BANNER_PAD_Y
            pixels = display.paint_progress.call_args.args[1]
            center = width // 2
            assert tuple((x - center, y - height, span, size) for x, y, span, size, _ in pixels) == (
                (-3, -3, 2, 1), (2, -3, 2, 1), (-2, -2, 2, 1), (1, -2, 2, 1), (-1, -1, 3, 1),
            )
            assert all(rect[3] == 8 for rect in display.paint_progress.call_args_list[0].args[1])
            event.button.x, event.button.y = width - 2, 1
        elif display.paint_progress.called:
            assert display.paint_progress.call_count == 1
            assert display.place.call_args.args[4] == expanded_height

    x11.XGrabButton.assert_called_once()
    print(None)


def test_age_box_is_clickable_for_review_only_when_unpushed_commits_exist(monkeypatch):
    """Make the top-right age/git-status box clickable for review only with unpushed session commits.

    Parameters: monkeypatch - pytest monkeypatch fixture for isolating X11 grab calls.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import kitty_outline_helper as helper

    assert not hasattr(helper, "ReviewBadgeSpec")
    assert not hasattr(helper, "REVIEW_BACKGROUND_RGB")

    host, display = _host_with_mock_display()
    assert not hasattr(host, "review")
    display.text_extents.return_value = (120, 14, 11)
    _prepare_corner_labels(host)
    host.age.win = 91
    x11_mock = MagicMock()
    monkeypatch.setattr(helper, "_X11", x11_mock)

    host.set_age(AgeSpec(since=1_000_000, unpushed=3, behind=29))
    host.place(100, 200, 800, 600)

    assert host.age.clickable
    assert host.age.spec.text(1_000_000 + 4 * 3600) == "↑3 ↓29 · 4h ago"
    assert host.age._click_window == 91
    x11_mock.XGrabButton.assert_called_once()
    age_width = host.age._last_box[2]
    assert host.tags.reserve == host.age.reserve + age_width + helper.TAGS_GAP_X

    host.set_age(AgeSpec(since=1_000_000, unpushed=0, behind=29))
    assert not host.age.clickable
    assert host.age._click_window == 0
    x11_mock.XUngrabButton.assert_called_once()

    host.set_age(AgeSpec(since=1_000_000, unpushed=None, behind=29))
    assert not host.age.clickable
    print(None)
