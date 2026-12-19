"""test_kitty_outline checks: commands scenarios (split from tests/test_kitty_outline.py)."""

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


def test_build_outline_commands_edge_only_no_geometry():
    color = resolve_outline_color(project_color=(0, 128, 255), phase="RUNNING")
    spec = build_outline_spec("note-1", color)
    assert spec.edge_only is True
    assert spec.changes_geometry is False
    commands = build_outline_commands(spec, kitty="kitty", listen_on="unix:@test")
    assert commands
    for command in commands:
        assert command.changes_geometry is False
        joined = " ".join(command.argv)
        assert "resize" not in joined
        assert "windowmove" not in joined
        assert "windowsize" not in joined


def test_hide_outline_commands_clear_only_native_border_color():
    spec = build_outline_spec("note-1", None, preserve_spacing=True)
    commands = build_outline_commands(spec, kitty="kitty", listen_on="unix:@test")

    assert spec.action == "hide"
    assert len(commands) == 1
    assert commands[0].action == "clear_colors"
    assert "active_border_color=none" in commands[0].argv
    assert "inactive_border_color=none" not in commands[0].argv
    assert "bell_border_color=none" not in commands[0].argv
    assert "set-spacing" not in commands[0].argv


def test_plan_outline_sync_phase_update_and_clear():
    running = resolve_outline_color(None, "RUNNING")
    done = resolve_outline_color(None, "DONE")
    plan = plan_outline_sync(
        desired={"n1": running, "n2": done},
        applied={"n1": running.fingerprint(), "n3": done.fingerprint()},
    )
    assert "n2" in plan.to_apply
    assert "n1" not in plan.to_apply
    assert plan.to_clear == ["n3"]


def test_outline_notes_from_status_entries_prefers_note_id():
    notes = outline_notes_from_status_entries(
        [
            {"note_id": "n1", "tmux_name": "acc-codex-x", "project_color": [1, 2, 3]},
            {"note_id": "", "tmux_name": "acc-grok-y"},
            {"note_id": "", "tmux_name": ""},
        ]
    )
    assert [n.note_id for n in notes] == ["n1", "acc-grok-y"]
    assert notes[0].project_color == (1, 2, 3)
