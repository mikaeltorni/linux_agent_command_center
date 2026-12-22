"""test_kitty_outline checks: glow scenarios (split from tests/test_kitty_outline.py)."""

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


def test_ready_glow_is_once_per_completion_and_acknowledged_by_focus():
    from kitty_outline import ReadyGlow
    from datetime import datetime, timezone
    stamp = datetime.fromtimestamp(1000, timezone.utc).isoformat()
    pulse = ReadyGlow()
    assert pulse.sample(stamp, focused=False, now=0, wall_time=1000) is not None
    low = pulse.sample(stamp, focused=False, now=0, wall_time=1000)
    high = pulse.sample(stamp, focused=False, now=0.8, wall_time=1000.8)
    assert low == 0.4
    assert high == 1
    assert pulse.sample(stamp, focused=False, now=1.6, wall_time=1001.6) == low
    assert pulse.sample(stamp, focused=False, now=2.4, wall_time=1002.4) == high
    from kitty_outline import ready_glow_rgb
    peak = ready_glow_rgb((34, 197, 94), high)
    assert peak == (72, 255, 128)
    assert peak[1] > peak[0] and peak[1] > peak[2]
    trough = ready_glow_rgb((34, 197, 94), low)
    assert trough == (49, 220, 108)
    assert trough[1] > trough[0] and trough[1] > trough[2]
    assert pulse.sample(stamp, focused=True, now=2, wall_time=1002) is not None
    assert pulse.sample(stamp, focused=True, now=2.8, wall_time=1002.8) > 0.98
    assert pulse.sample(stamp, focused=False, now=4, wall_time=1004) is None
    # The publisher can repaint teal and green on focus changes; those
    # spec changes do not replay an already acknowledged completion.
    assert pulse.sample("", focused=True, now=4.5, wall_time=1004.5) is None
    assert pulse.sample(stamp, focused=False, now=5, wall_time=1005) is None
    newer = datetime.fromtimestamp(1006, timezone.utc).isoformat()
    assert pulse.sample(newer, focused=False, now=6, wall_time=1006) is not None
    assert pulse.sample(newer, focused=False, now=14, wall_time=1014) is not None
    assert pulse.sample(newer, focused=False, now=120, wall_time=1120) is not None
    assert pulse.sample(newer, focused=True, now=121, wall_time=1121) is not None
    assert pulse.sample(newer, focused=False, now=122, wall_time=1122) is None


def test_old_or_selected_completion_does_not_start_glowing():
    from kitty_outline import ReadyGlow
    from datetime import datetime, timezone
    stamp = datetime.fromtimestamp(1000, timezone.utc).isoformat()
    assert ReadyGlow().sample(stamp, focused=False, now=0, wall_time=1100) is None
    pulse = ReadyGlow()
    assert pulse.sample(stamp, focused=True, now=0, wall_time=1000) is not None
    assert pulse.sample(stamp, focused=True, now=0.8, wall_time=1000.8) > 0.98
    assert pulse.sample(stamp, focused=True, now=8, wall_time=1008) is None
    assert pulse.sample(stamp, focused=False, now=9, wall_time=1009) is None
    assert ReadyGlow().sample("bad timestamp", focused=False, now=0, wall_time=1000) is None
    assert resolve_outline_color(None, "DONE").hex_rgb == "22c55e"


def test_ready_glow_updates_opacity_without_remapping_and_restores_green(monkeypatch):
    import kitty_outline_helper as helper
    from datetime import datetime, timezone
    stamp = datetime.fromtimestamp(1000, timezone.utc).isoformat()
    host, display = _host_with_mock_display()
    host.spec.completion_id = stamp
    clock = [0.0]
    monkeypatch.setattr(helper.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(helper.time, "time", lambda: 1000 + clock[0])
    monkeypatch.setattr(helper._X11, "XFlush", lambda _display: None)
    monkeypatch.setattr(helper._X11, "XUnmapWindow", lambda *_args: None)
    host.place(10, 20, 800, 600)
    from kitty_outline import ready_glow_profile
    assert all(call.args[5] == ready_glow_profile((34, 197, 94), 0.4, 4)[0]
               for call in display.place.call_args_list)
    assert display.paint_ready_glow.call_count == 4
    display.paint_ready_glow.reset_mock()
    display.place.reset_mock()
    clock[0] = 1.3
    host.place(10, 20, 800, 600)
    assert display.place.call_count == 0
    assert display.paint_ready_glow.call_count == 4
    clock[0] = 2
    display.place.reset_mock()
    host.place(10, 20, 800, 600, focused_toplevel=0x100)
    assert getattr(host, "_outline_visible", True) is True
    assert host.ready_glow.focus_started == 2
    # GNOME's teal focus indicator covers the outer four frame pixels.
    # The green pulse needs its own inner lane or it disappears underneath.
    assert display.place.call_count == 4
    assert display.place.call_args_list[0].args[1:3] == (4, 4)
    clock[0] = 10
    host.place(10, 20, 800, 600, focused_toplevel=0x100)
    assert host._outline_visible is False
    clock[0] = 11
    host.place(10, 20, 800, 600)
    assert host.last_place_key.rgb == (34, 197, 94)
    assert host.ready_glow.started is None
    display.place.reset_mock()
    clock[0] = 12
    host.place(10, 20, 800, 600)
    assert display.place.call_count == 0


def test_ready_glow_has_visible_pixel_contrast_without_remapping(monkeypatch):
    """A green pulse needs a real brightness swing, not nearly equal colors."""
    import kitty_outline_helper as helper
    from datetime import datetime, timezone
    from kitty_outline import ready_glow_profile

    host, display = _host_with_mock_display()
    host.spec.completion_id = datetime.fromtimestamp(1000, timezone.utc).isoformat()
    clock = [0.0]
    monkeypatch.setattr(helper.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(helper.time, "time", lambda: 1000 + clock[0])
    monkeypatch.setattr(helper._X11, "XFlush", lambda *_args: None)
    profiles = []
    for elapsed in (0, 0.4, 0.8, 1.2, 1.6):
        clock[0] = elapsed
        display.paint_ready_glow.reset_mock()
        host.place(10, 20, 800, 600)
        assert display.paint_ready_glow.call_count == 4
        intensity = display.paint_ready_glow.call_args.args[-1]
        profiles.append(ready_glow_profile(host.spec.rgb, intensity, 4))

    trough, peak = profiles[0], profiles[2]
    # At least an 80% green-channel rise makes the four-pixel cue noticeable
    # against a dark terminal; testing the final pixels catches tiny RGB blends.
    assert peak[0][1] >= 1.8 * trough[0][1]
    assert profiles[-1] == trough
    assert len(set(profiles)) >= 3
    assert all(g > r and g > b for profile in profiles for r, g, b in profile)
    assert display.place.call_count == 4  # Initial placement only.


def test_focused_pulse_survives_upsert_without_completion_marker(monkeypatch):
    """A focus redraw must not turn an eight-second pulse into a brief flash."""
    import kitty_outline_helper as helper
    from dataclasses import replace
    from datetime import datetime, timezone

    host, display = _host_with_mock_display()
    host.spec.completion_id = datetime.fromtimestamp(1000, timezone.utc).isoformat()
    clock = [0.0]
    monkeypatch.setattr(helper.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(helper.time, "time", lambda: 1000 + clock[0])
    monkeypatch.setattr(helper._X11, "XFlush", lambda *_args: None)
    monkeypatch.setattr(helper._X11, "XUnmapWindow", lambda *_args: None)
    host.place(10, 20, 800, 600, focused_toplevel=0x100)
    assert host.ready_glow.focus_started == 0

    clock[0] = 0.2
    host.update_spec(replace(host.spec, rgb=(0, 255, 230), completion_id=""))
    host.place(10, 20, 800, 600, focused_toplevel=0x100)
    assert getattr(host, "_outline_visible", True) is True
    assert host.ready_glow.focus_started == 0
    clock[0] = 0.8
    display.paint_ready_glow.reset_mock()
    host.place(10, 20, 800, 600, focused_toplevel=0x100)
    assert display.paint_ready_glow.call_count == 4
    assert display.paint_ready_glow.call_args.args[-1] > 0.98
    clock[0] = 8
    host.place(10, 20, 800, 600, focused_toplevel=0x100)
    assert host._outline_visible is False
    clock[0] = 9
    host.place(10, 20, 800, 600)
    assert host.ready_glow.sample(host.ready_glow.seen, focused=False,
                                  now=9, wall_time=1009) is None


def test_completion_identity_is_carried_by_frame_protocol_and_fingerprint():
    from dataclasses import replace
    from kitty_outline import build_frame_upsert_line
    ready = replace(resolve_outline_color(None, "DONE"), completion_id="2026-09-29T00:00:00+00:00")
    assert build_frame_upsert_line("note", 42, ready).endswith(ready.completion_id)
    assert ready.fingerprint() != resolve_outline_color(None, "DONE").fingerprint()


def test_helper_reads_completion_identity_from_optional_upsert_field(monkeypatch):
    import kitty_outline_helper as helper
    app = object.__new__(OutlineHelperApp)
    app.display = MagicMock()
    app.frames = {}
    app._banners, app._ages, app._tags, app._workflows = {}, {}, {}, {}
    app._clickable = {}
    app._place_host = MagicMock()
    host = MagicMock()
    monkeypatch.setattr(helper, "OutlineFrameHost", lambda _display, spec, **_kwargs: host)
    app._handle_line("UPSERT note 42 34 197 94 0.780 4 2026-09-29T00:00:00+00:00")
    # Updating the existing host uses the parsed FrameSpec.
    app._handle_line("UPSERT note 42 34 197 94 0.780 4 2026-09-29T00:00:00+00:00")
    assert host.update_spec.call_args.args[0].completion_id == "2026-09-29T00:00:00+00:00"
    app._handle_line("UPSERT note 42 34 197 94 0.780 4")
    assert host.update_spec.call_args.args[0].completion_id == ""


def test_glow_received_while_hidden_waits_for_first_visible_sample():
    from kitty_outline import ReadyGlow
    from datetime import datetime, timezone
    stamp = datetime.fromtimestamp(1000, timezone.utc).isoformat()
    pulse = ReadyGlow()
    pulse.offer(stamp, wall_time=1001)
    assert pulse.sample(stamp, focused=False, now=100, wall_time=1100) is not None
    assert pulse.sample(stamp, focused=False, now=100.8, wall_time=1100.8) > 0.98
    assert pulse.sample(stamp, focused=False, now=108, wall_time=1108) is not None
    assert pulse.sample(stamp, focused=True, now=109, wall_time=1109) is not None


def test_unread_glow_and_focus_acknowledgement_survive_helper_restart(tmp_path):
    from datetime import datetime, timezone
    from kitty_outline_helper import ReadyGlowJournal
    path = tmp_path / "ready-outline-state.json"
    journal = ReadyGlowJournal(path)
    stamp = datetime.fromtimestamp(1000, timezone.utc).isoformat()
    pulse = journal.restore("note")
    pulse.offer(stamp, wall_time=1000)
    journal.remember("note", pulse)
    # A completion queued off-workspace must not expire on restart.
    pulse = ReadyGlowJournal(path).restore("note")
    pulse.offer(stamp, wall_time=2000)
    assert pulse.sample(stamp, focused=False, now=100, wall_time=2000) is not None
    journal.remember("note", pulse)
    # A transient missing marker pauses delivery without forgetting unread.
    assert pulse.sample("", focused=False, now=101, wall_time=2001) is None
    journal.remember("note", pulse)
    pulse = ReadyGlowJournal(path).restore("note")
    assert pulse.sample(stamp, focused=False, now=200, wall_time=3000) is not None
    assert pulse.sample(stamp, focused=True, now=201, wall_time=3001) is not None
    journal.remember("note", pulse)
    pulse = ReadyGlowJournal(path).restore("note")
    pulse.offer(stamp, wall_time=4000)
    assert pulse.sample(stamp, focused=False, now=300, wall_time=4000) is None


def test_ready_glow_journal_writes_only_on_state_transitions(tmp_path):
    from datetime import datetime, timezone
    from kitty_outline_helper import ReadyGlowJournal
    path = tmp_path / "ready-outline-state.json"
    journal = ReadyGlowJournal(path)
    stamp = datetime.fromtimestamp(1000, timezone.utc).isoformat()
    pulse = journal.restore("note")
    pulse.offer(stamp, wall_time=1000)
    journal.remember("note", pulse)
    first = path.stat().st_mtime_ns
    pulse.sample(stamp, focused=False, now=0, wall_time=1000)
    journal.remember("note", pulse)
    pulse.sample(stamp, focused=False, now=100, wall_time=1100)
    journal.remember("note", pulse)
    assert path.stat().st_mtime_ns == first
    pulse.sample(stamp, focused=True, now=101, wall_time=1101)
    journal.remember("note", pulse)
    assert path.stat().st_mtime_ns >= first
    assert ReadyGlowJournal(path).records["note"]["unread"] is False


def test_green_glow_is_blended_into_real_border_pixels():
    from kitty_outline import ready_glow_rgb
    base = (34, 197, 94)
    low = ready_glow_rgb(base, 0.25)
    high = ready_glow_rgb(base, 0.65)
    assert all(b < low_c < high_c for b, low_c, high_c in zip(base, low, high))
    assert all(pixel[1] > pixel[0] and pixel[1] > pixel[2]
               for pixel in (low, high))
    assert ready_glow_rgb(base, 0) == base
    assert ready_glow_rgb(base, 1) == (72, 255, 128)
    assert ready_glow_rgb((0, 255, 230), 0) == base


def test_ready_glow_pulses_from_done_green_to_bright_green():
    from kitty_outline import ready_glow_profile
    base = (34, 197, 94)
    colors = ready_glow_profile(base, 1, 4)
    assert len(colors) == 4
    assert colors[0] == (72, 255, 128)
    assert colors[1] == colors[0]
    assert colors[2][1] < colors[1][1]
    assert colors[-1] == base
    assert ready_glow_profile((0, 255, 230), 1, 4) == colors
    for intensity in (0, 0.2, 0.8, 1):
        pixels = ready_glow_profile(base, intensity, 4)
        assert all(pixel[1] >= pixel[0] and pixel[1] >= pixel[2]
                   for pixel in pixels)
    assert len(ready_glow_profile(base, 0.95, 1)) == 1


def test_x11_glow_paints_inward_on_each_edge_without_remapping(monkeypatch):
    import kitty_outline_helper as helper
    from kitty_outline import ready_glow_profile
    display = object.__new__(helper.X11Display)
    display.dpy, display.root = 1, 2
    display.pixel_for = lambda rgb: rgb[0]
    create_gc, foreground, fill, map_window = (MagicMock() for _ in range(4))
    create_gc.return_value = 3
    monkeypatch.setattr(helper._X11, "XCreateGC", create_gc)
    monkeypatch.setattr(helper._X11, "XSetForeground", foreground)
    monkeypatch.setattr(helper._X11, "XFillRectangle", fill)
    monkeypatch.setattr(helper._X11, "XMapWindow", map_window)
    for edge in ("top", "bottom", "left", "right"):
        horizontal = edge in ("top", "bottom")
        width, height = (100, 4) if horizontal else (4, 100)
        foreground.reset_mock()
        fill.reset_mock()
        display.paint_ready_glow(42, edge, width, height, (34, 197, 94), 0.95)
        assert [call.args[2] for call in foreground.call_args_list] == [
            rgb[0] for rgb in ready_glow_profile((34, 197, 94), 0.95, 4)
        ]
        coordinates = [call.args[3:] for call in fill.call_args_list]
        depths = range(3, -1, -1) if edge in ("bottom", "right") else range(4)
        assert coordinates == [(0, depth, 100, 1) if horizontal
                               else (depth, 0, 1, 100) for depth in depths]
    assert create_gc.call_count == 1
    map_window.assert_not_called()


def test_interrupted_red_edges_remain_visible_inside_focused_selector(monkeypatch):
    """Keep the red status lane visible underneath GNOME's outer focus indicator.

    Parameters: monkeypatch - isolated X11 call replacements.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import kitty_outline_helper as helper
    host, display = _host_with_mock_display()
    host.spec.rgb = (239, 68, 68)
    monkeypatch.setattr(helper._X11, "XFlush", lambda _: None)
    monkeypatch.setattr(helper._X11, "XUnmapWindow", lambda *_: None)
    for focused in (None, 0x100, 0x100, None):
        display.place.reset_mock()
        host.place(10, 20, 800, 600, focused_toplevel=focused)
        assert getattr(host, '_outline_visible', True)
        assert host.last_place_key.rgb == (239, 68, 68)
        if focused and display.place.call_count:
            assert display.place.call_args_list[0].args[1:3] == (4, 4)
    print(None)
