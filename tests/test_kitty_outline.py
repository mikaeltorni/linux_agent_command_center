"""Tests for ACC-owned Kitty outline color/plan builders."""

from __future__ import annotations

from unittest.mock import MagicMock

from kitty_outline import (
    AGENT_PHASE_BADGE_COLORS,
    OutlinePlaceKey,
    build_outline_commands,
    build_outline_spec,
    outline_notes_from_status_entries,
    outline_place_needed,
    plan_outline_sync,
    resolve_outline_color,
)
from kitty_outline_helper import (
    BannerSpec,
    FrameSpec,
    OutlineFrameHost,
    RateLimitBannerHost,
)


def test_resolve_outline_color_phase_beats_project():
    color = resolve_outline_color(project_color=(10, 20, 30), phase="RUNNING")
    assert color.source == "phase"
    expected = AGENT_PHASE_BADGE_COLORS["RUNNING"]
    assert color.hex_rgb == expected
    assert color.rgb == (
        int(expected[0:2], 16),
        int(expected[2:4], 16),
        int(expected[4:6], 16),
    )


def test_resolve_outline_color_changes_with_each_status_phase():
    seen = set()
    for phase in ("RUNNING", "ATTN", "DONE", "DRAFT", "STOPPED", "INTERRUPTED"):
        color = resolve_outline_color(project_color=(1, 2, 3), phase=phase)
        assert color.source == "phase"
        seen.add(color.hex_rgb)
    assert len(seen) == 6


def test_resolve_outline_color_uses_project_when_phase_missing():
    color = resolve_outline_color(project_color=(10, 20, 30), phase=None)
    assert color.source == "project"
    assert color.rgb == (10, 20, 30)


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


def _done_place_key(
    frame: tuple[int, int, int, int] = (10, 20, 800, 600),
    *,
    parent: int | None = 0x100,
) -> OutlinePlaceKey:
    """Build a DONE-green place key matching the live phase palette."""
    done = resolve_outline_color(None, "DONE")
    return OutlinePlaceKey(
        frame=frame,
        rgb=done.rgb,
        opacity=done.opacity,
        thickness=4,
        parent=parent,
    )


def test_outline_place_needed_skips_identical_successive_frame_and_color():
    """Stable DONE geometry must not request another X11 place/clear/raise."""
    key = _done_place_key()
    assert outline_place_needed(key, key) is False
    # Second tick with equal values (poll loop case).
    again = _done_place_key()
    assert outline_place_needed(key, again) is False


def test_outline_place_needed_applies_first_show():
    """First show (no prior place) always redraws."""
    assert outline_place_needed(None, _done_place_key()) is True


def test_outline_place_needed_applies_on_color_change():
    """Phase transition (e.g. RUNNING → DONE) must re-place strips."""
    last = _done_place_key()
    running = resolve_outline_color(None, "RUNNING")
    desired = OutlinePlaceKey(
        frame=last.frame,
        rgb=running.rgb,
        opacity=running.opacity,
        thickness=last.thickness,
        parent=last.parent,
    )
    assert outline_place_needed(last, desired) is True


def test_outline_place_needed_applies_on_geometry_change():
    """Super+T retile / resize must re-place even when color is stable."""
    last = _done_place_key((10, 20, 800, 600))
    desired = _done_place_key((10, 20, 1200, 900))
    assert outline_place_needed(last, desired) is True


def test_outline_place_needed_applies_on_parent_or_thickness_change():
    """Reparent or thickness changes still force a place."""
    last = _done_place_key(parent=0x100)
    assert outline_place_needed(last, _done_place_key(parent=0x200)) is True
    thicker = OutlinePlaceKey(
        frame=last.frame,
        rgb=last.rgb,
        opacity=last.opacity,
        thickness=8,
        parent=last.parent,
    )
    assert outline_place_needed(last, thicker) is True


def _host_with_mock_display(
    *,
    rgb: tuple[int, int, int] = (0x22, 0xC5, 0x5E),
    opacity: float = 0.78,
    thickness: int = 4,
    x11_id: int = 0x42,
) -> tuple[OutlineFrameHost, MagicMock]:
    """Build an OutlineFrameHost without opening a real X display."""
    display = MagicMock()
    display.toplevel_ancestor.return_value = 0x100
    display.window_geometry.return_value = (10, 20, 800, 600)
    display.window_exists.return_value = True
    host = object.__new__(OutlineFrameHost)
    host.display = display
    host.spec = FrameSpec(
        note_id="n1",
        x11_id=x11_id,
        rgb=rgb,
        opacity=opacity,
        thickness=thickness,
    )
    host.wins = {name: i + 1 for i, name in enumerate(OutlineFrameHost.EDGES)}
    host.last_frame = None
    host.last_place_key = None
    host._warned_no_sibling = False
    host.banner = RateLimitBannerHost(display, "n1")
    return host, display


def test_outline_frame_host_place_skips_x11_when_unchanged():
    """Shipped place() must not call display.place when the place key matches."""
    host, display = _host_with_mock_display()
    host.place(10, 20, 800, 600)
    assert display.place.call_count == 4  # one per edge on first show
    display.place.reset_mock()
    host.place(10, 20, 800, 600)
    assert display.place.call_count == 0
    assert host.last_frame == (10, 20, 800, 600)


def test_outline_frame_host_place_redraws_when_color_or_geometry_changes():
    """Color or geometry change still drives display.place on the real path."""
    host, display = _host_with_mock_display()
    host.place(10, 20, 800, 600)
    display.place.reset_mock()
    host.spec = FrameSpec(
        note_id="n1",
        x11_id=0x42,
        rgb=(0xE6, 0xC2, 0x00),  # RUNNING yellow
        opacity=0.78,
        thickness=4,
    )
    host.place(10, 20, 800, 600)
    assert display.place.call_count == 4
    display.place.reset_mock()
    host.place(50, 60, 900, 700)
    assert display.place.call_count == 4
    assert host.last_frame == (50, 60, 900, 700)


def test_outline_frame_host_place_recreates_stale_strip_before_cached_skip():
    """A WM-destroyed child strip must recover when its workspace returns."""
    host, display = _host_with_mock_display()
    host.place(10, 20, 800, 600)
    display.place.reset_mock()

    display.window_exists.side_effect = lambda window: window != host.wins["top"]
    display.create_strip.return_value = 99

    host.place(10, 20, 800, 600)

    assert host.wins["top"] == 99
    display.create_strip.assert_called_once_with(host.spec.rgb, host.spec.opacity)
    assert display.place.call_count == 4


def _banner_with_mock_display(
    *, prefix: str = "RATE LIMITED · 5h reset", deadline: int = 2_000_000_000
) -> tuple[RateLimitBannerHost, MagicMock]:
    """Build a RateLimitBannerHost whose X calls are recorded, not performed."""
    display = MagicMock()
    # (text_width, line_height, ascent) for the rendered countdown.
    display.text_extents.return_value = (120, 14, 11)
    banner = RateLimitBannerHost(display, "n1")
    banner.spec = BannerSpec(prefix=prefix, deadline=deadline, rgb=(255, 0, 0))
    banner.win = 7
    banner._draw = object()
    banner._ensure_window = lambda: True  # type: ignore[method-assign]
    banner._paint = lambda text, ascent: None  # type: ignore[method-assign]
    return banner, display


def test_rate_limit_banner_sits_in_the_top_left_corner():
    """The banner hugs the frame's top-left corner, just inside the outline."""
    banner, display = _banner_with_mock_display()

    banner.place(100, 200, 800, thickness=4, parent=None, offset=None, now=1.0)

    display.place.assert_called_once()
    place_x, place_y = display.place.call_args[0][1:3]
    assert (place_x, place_y) == (104, 204)


def test_rate_limit_banner_stays_left_when_the_terminal_is_wide():
    """A wider terminal must not push the banner toward the center."""
    narrow, narrow_display = _banner_with_mock_display()
    narrow.place(0, 0, 400, thickness=4, parent=None, offset=None, now=1.0)
    wide, wide_display = _banner_with_mock_display()
    wide.place(0, 0, 2400, thickness=4, parent=None, offset=None, now=1.0)

    assert narrow_display.place.call_args[0][1] == wide_display.place.call_args[0][1]
