"""Tests for ACC-owned Kitty outline color/plan builders."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from acc_window_index import read_window_index, window_index_path
from kitty_outline import (
    AGENT_PHASE_BADGE_COLORS,
    RATE_LIMIT_OUTLINE_HEX,
    SELECTED_WHITEN,
    TITLEBAR_BUTTON_ZONE_PX,
    KittyOutlineSync,
    KittyOutlineTarget,
    OutlineNoteInput,
    OutlinePlaceKey,
    banner_box_x,
    build_frame_age_line,
    build_frame_tags_line,
    build_outline_commands,
    build_outline_spec,
    outline_notes_from_status_entries,
    outline_place_needed,
    plan_outline_sync,
    rate_limited_outline_ids,
    resolve_outline_color,
    titlebar_button_zone_px,
    whiten_rgb,
)
from kitty_outline_helper import (
    BANNER_PAD_X,
    INDEX_BADGE_GAP_X,
    TAGS_GAP_X,
    AgeSpec,
    BannerSpec,
    FrameSpec,
    IndexSpec,
    MonitorRect,
    OutlineFrameHost,
    OutlineHelperApp,
    TagsSpec,
    TerminalBannerHost,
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


def test_resolve_outline_color_rate_limit_beats_every_phase():
    """A blocked account paints red even while its terminals look busy/idle."""
    for phase in ("RUNNING", "ATTN", "DONE", "DRAFT", "STOPPED", None):
        color = resolve_outline_color(
            project_color=(10, 20, 30), phase=phase, rate_limited=True
        )
        assert color.source == "rate-limit"
        assert color.hex_rgb == RATE_LIMIT_OUTLINE_HEX
    # Not the STOPPED red: a blocked terminal must not read as a dead one.
    assert RATE_LIMIT_OUTLINE_HEX != AGENT_PHASE_BADGE_COLORS["STOPPED"]


def test_rate_limited_outline_ids_reads_the_banner_limit_flag():
    """Only banners marked limited (a real countdown) turn a border red."""
    limited = SimpleNamespace(prefix="CX2 · reset", limited=True)
    healthy = SimpleNamespace(prefix="CX1", limited=False)
    legacy = SimpleNamespace(prefix="CX3")

    ids = rate_limited_outline_ids(
        {
            "n-limited": limited,
            "n-healthy": healthy,
            "n-legacy": legacy,
            "n-mapping": {"limited": True},
            "  ": limited,
        }
    )

    assert ids == {"n-limited", "n-mapping"}
    assert rate_limited_outline_ids(None) == set()


def test_sync_paints_rate_limited_terminals_red_on_both_surfaces():
    """The published banner map is what turns the visible frame red."""
    frames = MagicMock()
    syncer = KittyOutlineSync(
        which=lambda _name: None,  # no kitty binary: border path is a no-op
        frame_controller=frames,
    )

    syncer.sync(
        notes=[
            OutlineNoteInput(note_id="n-limited", project_color=(1, 2, 3)),
            OutlineNoteInput(note_id="n-free", project_color=(1, 2, 3)),
        ],
        phases={"n-limited": "RUNNING", "n-free": "RUNNING"},
        targets=[
            KittyOutlineTarget(
                note_id="n-limited",
                listen_on="unix:@t1",
                window_id="1",
                platform_window_id=111,
            ),
            KittyOutlineTarget(
                note_id="n-free",
                listen_on="unix:@t2",
                window_id="2",
                platform_window_id=222,
            ),
        ],
        rate_limit_timers={
            "n-limited": SimpleNamespace(prefix="CX2 · reset", limited=True),
            "n-free": SimpleNamespace(prefix="CX1", limited=False),
        },
    )

    desired = frames.sync_desired.call_args[0][0]
    assert desired["n-limited"][1].hex_rgb == RATE_LIMIT_OUTLINE_HEX
    assert desired["n-free"][1].hex_rgb == AGENT_PHASE_BADGE_COLORS["RUNNING"]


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
    host.selected = False
    host._warned_no_sibling = False
    host.index = TerminalBannerHost(display, "n1", align="left")
    host.banner = TerminalBannerHost(display, "n1", align="left")
    host.age = TerminalBannerHost(
        display, "n1", align="right", reserve=TITLEBAR_BUTTON_ZONE_PX
    )
    host.tags = TerminalBannerHost(
        display, "n1", align="right", reserve=TITLEBAR_BUTTON_ZONE_PX
    )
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
    *, prefix: str = "reset", deadline: int = 2_000_000_000
) -> tuple[TerminalBannerHost, MagicMock]:
    """Build a TerminalBannerHost whose X calls are recorded, not performed."""
    display = MagicMock()
    # (text_width, line_height, ascent) for the rendered countdown.
    display.text_extents.return_value = (120, 14, 11)
    banner = TerminalBannerHost(display, "n1", align="left")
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


def _age_banner_with_mock_display(
    *, since: int = 1_000_000, text_width: int = 60
) -> tuple[TerminalBannerHost, MagicMock]:
    """Build a right-aligned age host whose X calls are recorded, not performed."""
    display = MagicMock()
    display.text_extents.return_value = (text_width, 14, 11)
    banner = TerminalBannerHost(
        display, "n1", align="right", reserve=TITLEBAR_BUTTON_ZONE_PX
    )
    banner.spec = AgeSpec(since=since)
    banner.win = 8
    banner._draw = object()
    banner._ensure_window = lambda: True  # type: ignore[method-assign]
    banner._paint = lambda text, ascent: None  # type: ignore[method-assign]
    return banner, display


def test_activity_age_label_clears_the_window_control_buttons():
    """The grey age sits left of minimize/maximize/close, never under them."""
    banner, display = _age_banner_with_mock_display(text_width=60)

    banner.place(100, 200, 800, thickness=4, parent=None, offset=None, now=1_000_060)

    place_x, place_y = display.place.call_args[0][1:3]
    box_width = display.place.call_args[0][3]
    right_edge = place_x + box_width
    assert place_y == 204  # same top inset as the CX banner
    assert right_edge <= 100 + 800 - 4 - TITLEBAR_BUTTON_ZONE_PX


def test_activity_age_label_tracks_the_right_edge_of_a_wider_terminal():
    """Right alignment follows the frame width instead of hugging the left."""
    narrow, narrow_display = _age_banner_with_mock_display()
    narrow.place(0, 0, 400, thickness=4, parent=None, offset=None, now=1_000_060)
    wide, wide_display = _age_banner_with_mock_display()
    wide.place(0, 0, 2400, thickness=4, parent=None, offset=None, now=1_000_060)

    assert (
        wide_display.place.call_args[0][1] - narrow_display.place.call_args[0][1]
        == 2000
    )


def test_activity_age_label_never_overlaps_the_top_left_banner():
    """A tiny terminal clamps the age back to the left inset instead of off-frame."""
    banner, display = _age_banner_with_mock_display(text_width=60)

    banner.place(10, 20, 120, thickness=4, parent=None, offset=None, now=1_000_060)

    assert display.place.call_args[0][1] == 14


def test_activity_age_label_renders_the_notes_app_token():
    """The painted text is the same ``N ago`` token the notes rows show."""
    banner, _ = _age_banner_with_mock_display(since=1_000_000)
    painted: list[str] = []
    banner._paint = lambda text, ascent: painted.append(text)  # type: ignore[method-assign]

    banner.place(0, 0, 800, thickness=4, parent=None, offset=None, now=1_000_125)

    assert painted == ["2m ago"]


def test_age_label_is_hidden_without_a_known_activity_instant():
    """An unknown instant paints nothing at all."""
    banner, display = _age_banner_with_mock_display(since=0)

    banner.place(0, 0, 800, thickness=4, parent=None, offset=None, now=1_000_125)

    display.place.assert_not_called()


def test_banner_box_x_places_each_corner():
    """The shared geometry rule anchors left labels and insets right ones."""
    assert banner_box_x(100, 800, 60, 4, align="left") == 104
    assert banner_box_x(100, 800, 60, 4, align="right", reserve=132) == 704


def test_banner_box_x_indents_left_labels_past_the_number_badge():
    """The CX banner starts after the badge; the right corner ignores indent."""
    assert banner_box_x(100, 800, 60, 4, align="left", indent=30) == 134
    assert banner_box_x(100, 800, 60, 4, align="right", reserve=132, indent=30) == 704


def _index_badge_with_mock_display(
    *, number: int = 3, text_width: int = 20
) -> tuple[TerminalBannerHost, MagicMock]:
    """Build a number-badge host whose X calls are recorded, not performed."""
    display = MagicMock()
    display.text_extents.return_value = (text_width, 14, 11)
    banner = TerminalBannerHost(display, "n1", align="left")
    banner.spec = IndexSpec(number=number)
    banner.win = 9
    banner._draw = object()
    banner._ensure_window = lambda: True  # type: ignore[method-assign]
    banner._paint = lambda text, ascent: None  # type: ignore[method-assign]
    return banner, display


def test_index_badge_shows_the_plain_number_in_the_top_left_corner():
    """The badge is its own box hugging the corner, showing just the number."""
    badge, display = _index_badge_with_mock_display(number=4)

    width = badge.place(100, 200, 800, thickness=4, parent=None, offset=None, now=1.0)

    assert IndexSpec(number=4).text(1.0) == "4"
    place_x, place_y = display.place.call_args[0][1:3]
    assert (place_x, place_y) == (104, 204)
    assert width == 20 + 2 * BANNER_PAD_X


def test_place_returns_zero_width_when_nothing_is_shown():
    """A cleared badge reports no width, so the banner keeps the corner."""
    badge, _ = _index_badge_with_mock_display()
    badge.update_spec(None)

    assert badge.place(0, 0, 800, thickness=4, parent=None, offset=None, now=1.0) == 0


def test_frame_host_indents_the_cx_banner_past_the_badge_with_a_gap():
    """Badge and CX marker are two boxes with a small gap, badge first."""
    host, display = _host_with_mock_display()
    display.text_extents.return_value = (20, 14, 11)
    _prepare_corner_labels(host)
    host.set_index(IndexSpec(number=2))
    host.set_banner(BannerSpec(prefix="reset", deadline=2_000_000_000, rgb=(1, 2, 3)))

    host.place(100, 200, 800, 600)

    badge_width = 20 + 2 * BANNER_PAD_X
    assert host.banner.indent == badge_width + INDEX_BADGE_GAP_X
    assert host.index._last_box[0] == 104
    assert host.banner._last_box[0] == 104 + badge_width + INDEX_BADGE_GAP_X


def test_frame_host_without_a_badge_leaves_the_banner_in_the_corner():
    """Clearing the number restores the CX banner's original corner position."""
    host, display = _host_with_mock_display()
    display.text_extents.return_value = (20, 14, 11)
    _prepare_corner_labels(host)
    host.set_index(None)
    host.set_banner(BannerSpec(prefix="reset", deadline=2_000_000_000, rgb=(1, 2, 3)))

    host.place(100, 200, 800, 600)

    assert host.banner.indent == 0
    assert host.banner._last_box[0] == 104


def test_apply_indexes_numbers_each_workspace_from_live_samples(tmp_path, monkeypatch):
    """The helper renumbers badges per workspace from the geometry it polled."""
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    app = object.__new__(OutlineHelperApp)
    app._index_map = {}
    app._published_index_signature = ()
    app.display = MagicMock()
    app.display.monitor_layout.return_value = ()
    app.frames = {}
    hosts = {}
    for note_id in ("a", "b", "c"):
        host, _ = _host_with_mock_display()
        host.set_index = MagicMock()
        hosts[note_id] = host
        app.frames[note_id] = host

    app._apply_indexes(
        {
            "a": (0, (640, 0, 640, 500)),
            "b": (0, (0, 0, 640, 500)),
            "c": (1, (640, 0, 640, 500)),
        }
    )

    assert hosts["b"].set_index.call_args[0][0] == IndexSpec(number=1)
    assert hosts["a"].set_index.call_args[0][0] == IndexSpec(number=2)
    assert hosts["c"].set_index.call_args[0][0] == IndexSpec(number=1)
    assert app._index_map == {"a": 2, "b": 1, "c": 1}


def test_apply_indexes_clears_the_badge_for_unmeasurable_frames(tmp_path, monkeypatch):
    """A frame without geometry shows no number instead of a stale one."""
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    app = object.__new__(OutlineHelperApp)
    app._index_map = {}
    app._published_index_signature = ()
    app.display = MagicMock()
    app.display.monitor_layout.return_value = ()
    app.frames = {}
    host, _ = _host_with_mock_display()
    host.set_index = MagicMock()
    app.frames["gone"] = host

    app._apply_indexes({"gone": (0, None)})

    assert host.set_index.call_args[0][0] is None


def test_apply_indexes_publishes_the_numbering_for_the_focus_hotkeys(tmp_path, monkeypatch):
    """Ctrl+Super+N reads the same numbers the badges show, per workspace."""
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    app = object.__new__(OutlineHelperApp)
    app._index_map = {}
    app._published_index_signature = ()
    app.display = MagicMock()
    app.display.monitor_layout.return_value = ()
    app.frames = {}
    for note_id, x11_id in (("a", 0xAA), ("b", 0xBB)):
        host, _ = _host_with_mock_display(x11_id=x11_id)
        host.set_index = MagicMock()
        app.frames[note_id] = host

    app._apply_indexes(
        {"a": (0, (640, 0, 640, 500)), "b": (0, (0, 0, 640, 500))}
    )

    published = {
        window.number: window for window in read_window_index(window_index_path())
    }
    assert published[1].x11_id == 0xBB
    assert published[2].x11_id == 0xAA
    assert published[1].desktop == 0
    assert (published[2].x, published[2].width) == (640, 640)


def test_apply_indexes_numbers_the_left_stack_before_the_right_monitor(tmp_path, monkeypatch):
    """A head is numbered out completely before the head below it starts.

    The badge on the portrait head sits lower in root coordinates than the one
    on the top-left head, but higher than the bottom-left head's — only the
    layout can put them in the order the operator sees.
    """
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    app = object.__new__(OutlineHelperApp)
    app._index_map = {}
    app._published_index_signature = ()
    app.display = MagicMock()
    app.display.monitor_layout.return_value = (
        MonitorRect(x=0, y=0, width=3840, height=2160),
        MonitorRect(x=0, y=2160, width=3840, height=2160),
        MonitorRect(x=3840, y=1166, width=2160, height=3840),
    )
    app.frames = {}
    for note_id, x11_id in (("top", 0x11), ("portrait", 0x22), ("bottom", 0x33)):
        host, _ = _host_with_mock_display(x11_id=x11_id)
        host.set_index = MagicMock()
        app.frames[note_id] = host

    app._apply_indexes(
        {
            "bottom": (0, (0, 3531, 1280, 704)),
            "portrait": (0, (3840, 2393, 2160, 1264)),
            "top": (0, (100, 100, 1280, 704)),
        }
    )

    assert app._index_map == {"top": 1, "bottom": 2, "portrait": 3}
    published = {
        window.note_id: window for window in read_window_index(window_index_path())
    }
    assert published["top"].monitor == 0
    assert published["portrait"].monitor == 2
    assert published["bottom"].monitor == 1


def test_apply_indexes_without_a_layout_keeps_one_global_grid(tmp_path, monkeypatch):
    """No Xinerama means no monitor ranks, not a broken numbering."""
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    app = object.__new__(OutlineHelperApp)
    app._index_map = {}
    app._published_index_signature = ()
    app.display = MagicMock()
    app.display.monitor_layout.return_value = ()
    app.frames = {}
    for note_id in ("a", "b"):
        host, _ = _host_with_mock_display()
        host.set_index = MagicMock()
        app.frames[note_id] = host

    app._apply_indexes(
        {"a": (0, (640, 0, 640, 500)), "b": (0, (0, 0, 640, 500))}
    )

    assert app._index_map == {"b": 1, "a": 2}
    assert all(
        window.monitor is None for window in read_window_index(window_index_path())
    )


def test_apply_indexes_rewrites_the_published_file_only_on_change(tmp_path, monkeypatch):
    """The poll runs at refresh rate; an unchanged numbering must not rewrite."""
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    app = object.__new__(OutlineHelperApp)
    app._index_map = {}
    app._published_index_signature = ()
    app.display = MagicMock()
    app.display.monitor_layout.return_value = ()
    app.frames = {}
    host, _ = _host_with_mock_display()
    host.set_index = MagicMock()
    app.frames["a"] = host
    samples = {"a": (0, (0, 0, 640, 500))}

    app._apply_indexes(samples)
    stamp = window_index_path().stat().st_mtime_ns
    app._apply_indexes(samples)
    assert window_index_path().stat().st_mtime_ns == stamp

    # A move to another workspace is a change, so it is published again.
    app._apply_indexes({"a": (1, (0, 0, 640, 500))})
    assert read_window_index(window_index_path())[0].desktop == 1


def test_whiten_rgb_brightens_every_channel_but_keeps_the_identity_hue():
    """The selected tint blends toward white without reordering the channels."""
    phase = (0xE6, 0xC2, 0x00)  # RUNNING yellow
    tinted = whiten_rgb(phase)

    assert tinted != phase
    for original, lit in zip(phase, tinted):
        assert lit >= original
    # Same hue order (r > g > b) so the phase color still reads through.
    assert tinted[0] > tinted[1] > tinted[2]
    assert whiten_rgb((255, 255, 255)) == (255, 255, 255)


def test_whiten_rgb_clamps_the_blend_amount():
    """A junk or out-of-range amount can never leave the 0..255 channel range."""
    assert whiten_rgb((0, 0, 0), amount=0.0) == (0, 0, 0)
    assert whiten_rgb((0, 0, 0), amount=1.0) == (255, 255, 255)
    assert whiten_rgb((0, 0, 0), amount=5.0) == (255, 255, 255)
    assert whiten_rgb((10, 20, 30), amount=-1.0) == (10, 20, 30)


def test_selected_frame_paints_the_whitened_identity_color():
    """Selecting a frame repaints its strips in the whitened phase color."""
    host, display = _host_with_mock_display(rgb=(0xE6, 0xC2, 0x00))
    host.place(10, 20, 800, 600)
    assert display.place.call_args[0][5] == (0xE6, 0xC2, 0x00)
    display.place.reset_mock()

    host.set_selected(True)
    host.place(10, 20, 800, 600)

    assert display.place.call_count == 4  # every edge repainted on selection
    assert display.place.call_args[0][5] == whiten_rgb((0xE6, 0xC2, 0x00))

    display.place.reset_mock()
    host.set_selected(False)
    host.place(10, 20, 800, 600)

    assert display.place.call_count == 4
    assert display.place.call_args[0][5] == (0xE6, 0xC2, 0x00)


def test_selected_frame_keeps_its_place_cache_while_selection_is_unchanged():
    """A stable selected frame must not repaint its strips on every poll."""
    host, display = _host_with_mock_display()
    host.set_selected(True)
    host.place(10, 20, 800, 600)
    display.place.reset_mock()

    host.place(10, 20, 800, 600)

    assert display.place.call_count == 0


def test_apply_selection_whitens_only_the_focused_terminal():
    """The focused agent terminal is the only frame marked as selected."""
    app = object.__new__(OutlineHelperApp)
    app._selected_note_id = None
    app.frames = {}
    hosts = {}
    for note_id, x11_id in (("a", 0x11), ("b", 0x22)):
        host, _ = _host_with_mock_display(x11_id=x11_id)
        hosts[note_id] = host
        app.frames[note_id] = host

    app._apply_selection(0x22)

    assert hosts["b"].selected is True
    assert hosts["a"].selected is False
    assert app._selected_note_id == "b"

    app._apply_selection(None)

    assert hosts["b"].selected is False
    assert app._selected_note_id is None


def test_apply_selection_matches_a_focused_wm_frame_window():
    """Focus reported as the WM frame still selects the terminal inside it."""
    app = object.__new__(OutlineHelperApp)
    app._selected_note_id = None
    app.frames = {}
    host, display = _host_with_mock_display(x11_id=0x11)
    app.display = display
    app.frames["a"] = host
    host.place(10, 20, 800, 600)  # caches parent 0x100 in last_place_key
    display.toplevel_ancestor.return_value = 0x100

    app._apply_selection(0x999)  # the frame window, not the kitty client

    assert host.selected is True
    assert app._selected_note_id == "a"


def test_poll_selects_the_frame_holding_the_x11_input_focus():
    """The geometry poll reads focus from X11 itself, never from a subprocess."""
    app = object.__new__(OutlineHelperApp)
    app.frames = {}
    app._selected_note_id = None
    app._index_map = {}
    host, display = _host_with_mock_display(x11_id=0x11)
    app.display = display
    app.frames["a"] = host
    display.input_focus.return_value = 0x11
    app._place_all = MagicMock(return_value=False)

    with patch("kitty_outline_helper.read_current_desktop", return_value=0):
        app._poll_geometries()

    display.input_focus.assert_called_once_with()
    assert host.selected is True
    assert app._selected_note_id == "a"


def test_titlebar_button_zone_is_configurable_and_fails_safe():
    """A themed control cluster can widen the reserve; junk falls back."""
    assert titlebar_button_zone_px({}) == TITLEBAR_BUTTON_ZONE_PX
    assert titlebar_button_zone_px({"ACC_OUTLINE_BUTTON_ZONE_PX": "180"}) == 180
    assert titlebar_button_zone_px({"ACC_OUTLINE_BUTTON_ZONE_PX": "-5"}) == 0
    assert (
        titlebar_button_zone_px({"ACC_OUTLINE_BUTTON_ZONE_PX": "wide"})
        == TITLEBAR_BUTTON_ZONE_PX
    )


def test_age_protocol_line_carries_only_the_absolute_instant():
    """The helper ticks ``N ago`` locally, so the pipe stays quiet."""
    assert build_frame_age_line("n1", AgeSpec(since=1_700_000_000)) == (
        "AGE n1 125 130 140 1700000000"
    )
    assert build_frame_age_line("n1", None) == "AGE n1 -"


def test_age_protocol_line_marks_a_live_run_timer():
    """A running terminal ticks a ``12:34`` clock instead of a file age."""
    spec = AgeSpec(since=1_700_000_000, rgb=(230, 194, 0), running=True)

    assert build_frame_age_line("n1", spec) == "AGE n1 230 194 0 1700000000 run"


def test_helper_reads_the_run_mode_from_an_age_line():
    """The helper renders the run timer only when the line asks for it."""
    app = object.__new__(OutlineHelperApp)
    app.frames = {}
    app._banners = {}
    app._ages = {}

    app._handle_age(["AGE", "n1", "230", "194", "0", "1700000000", "run"])
    assert app._ages["n1"].running is True
    assert app._ages["n1"].text(1_700_000_754) == "12:34"

    # A line without the mode token keeps the historical age rendering.
    app._handle_age(["AGE", "n1", "125", "130", "140", "1700000000"])
    assert app._ages["n1"].running is False
    assert app._ages["n1"].text(1_700_000_754) == "12m ago"


def test_helper_applies_an_age_line_that_arrives_before_its_frame():
    """An AGE pushed ahead of UPSERT is remembered and applied to the frame."""
    app = object.__new__(OutlineHelperApp)
    app.frames = {}
    app._banners = {}
    app._ages = {}

    app._handle_age(["AGE", "n1", "125", "130", "140", "1700000000"])
    assert app._ages["n1"] == AgeSpec(since=1_700_000_000, rgb=(125, 130, 140))

    app._handle_age(["AGE", "n1", "-"])
    assert "n1" not in app._ages


def test_frame_client_writes_each_age_once_until_it_changes():
    """Unchanged ages are not re-sent; the helper keeps ticking its own clock."""
    from agent_activity_age import ActivityAgeBanner
    from kitty_outline import OutlineFrameController

    client = object.__new__(OutlineFrameController)
    client._active = set()
    client._labels = {}
    client._ages = {}
    written: list[str] = []
    client._write = lambda line: (written.append(line), True)[1]  # type: ignore[method-assign]

    assert client.age("n1", ActivityAgeBanner(since=1_700_000_000)) is True
    assert client.age("n1", ActivityAgeBanner(since=1_700_000_000)) is True
    assert client.age("n1", ActivityAgeBanner(since=1_700_000_060)) is True
    assert client.age("n1", None) is True

    assert written == [
        "AGE n1 125 130 140 1700000000",
        "AGE n1 125 130 140 1700000060",
        "AGE n1 -",
    ]
    assert client._ages == {}


def _prepare_corner_labels(host: OutlineFrameHost) -> None:
    """Give every corner label a fake window so place() records X calls."""
    for label in (host.index, host.banner, host.age, host.tags):
        label._ensure_window = lambda: True  # type: ignore[method-assign]
        label._paint = lambda text, ascent: None  # type: ignore[method-assign]
        label.win = 11
        label._draw = object()


def test_frame_host_places_tags_box_left_of_age_with_a_gap():
    """Tags sit in their own right-side box, left of ``N ago``, with a gap."""
    host, display = _host_with_mock_display()
    display.text_extents.return_value = (60, 14, 11)
    _prepare_corner_labels(host)
    host.set_age(AgeSpec(since=1_000_000))
    host.set_tags(TagsSpec(names=("urgent", "review")))

    host.place(100, 200, 800, 600)

    age_box = host.age._last_box
    tags_box = host.tags._last_box
    assert age_box is not None
    assert tags_box is not None
    tags_right = tags_box[0] + tags_box[2]
    assert tags_right + TAGS_GAP_X == age_box[0]
    assert age_box[0] + age_box[2] <= 100 + 800 - 4 - TITLEBAR_BUTTON_ZONE_PX
    assert host.tags._last_text == "urgent · review"
    # CX/rate-limit stay on the left; tags must not replace them.
    host.set_banner(BannerSpec(prefix="CX2", deadline=0, rgb=(1, 2, 3)))
    host.place(100, 200, 800, 600)
    assert host.banner._last_box is not None
    assert host.banner._last_box[0] == 104


def test_empty_tags_spec_takes_no_width_and_leaves_age_unmoved():
    """No tags (or an empty spec) paints nothing and does not shift ``N ago``."""
    host, display = _host_with_mock_display()
    display.text_extents.return_value = (60, 14, 11)
    _prepare_corner_labels(host)
    host.set_age(AgeSpec(since=1_000_000))
    host.set_tags(None)

    host.place(100, 200, 800, 600)

    age_x = host.age._last_box[0]
    assert host.tags.place(100, 200, 800, 4, None, None, now=1.0) == 0
    assert host.age._last_box[0] == age_x
    expected_age_x = banner_box_x(
        100,
        800,
        60 + 2 * BANNER_PAD_X,
        4,
        align="right",
        reserve=TITLEBAR_BUTTON_ZONE_PX,
    )
    assert age_x == expected_age_x

    host.set_tags(TagsSpec(names=()))
    host.place(100, 200, 800, 600)
    assert host.tags.place(100, 200, 800, 4, None, None, now=1.0) == 0
    assert host.age._last_box[0] == expected_age_x


def test_tags_protocol_line_carries_the_joined_display_names():
    """Unchanged names stay off the pipe; a clear uses the AGE-style dash."""
    spec = TagsSpec(names=("urgent", "review"), rgb=(232, 236, 244))
    line = build_frame_tags_line("n1", spec)
    assert line.startswith("TAGS n1 232 236 244 ")
    assert build_frame_tags_line("n1", None) == "TAGS n1 -"
    assert build_frame_tags_line("n1", TagsSpec(names=())) == "TAGS n1 -"


def test_helper_applies_a_tags_line_that_arrives_before_its_frame():
    """TAGS pushed ahead of UPSERT is remembered and applied to the frame."""
    app = object.__new__(OutlineHelperApp)
    app.frames = {}
    app._banners = {}
    app._ages = {}
    app._tags = {}

    app._handle_tags(["TAGS", "n1", "232", "236", "244", "dXJnZW50"])
    assert app._tags["n1"].text(0) == "urgent"

    app._handle_tags(["TAGS", "n1", "-"])
    assert "n1" not in app._tags


def test_frame_client_writes_each_tags_line_once_until_it_changes():
    """Unchanged tag names are not re-sent on every tracker poll."""
    from agent_note_tags import NoteTagsBanner
    from kitty_outline import OutlineFrameController

    client = object.__new__(OutlineFrameController)
    client._active = set()
    client._labels = {}
    client._ages = {}
    client._tags = {}
    written: list[str] = []
    client._write = lambda line: (written.append(line), True)[1]  # type: ignore[method-assign]

    first = NoteTagsBanner(names=("urgent",))
    renamed = NoteTagsBanner(names=("hot",))
    assert client.tags("n1", first) is True
    assert client.tags("n1", first) is True
    assert client.tags("n1", renamed) is True
    assert client.tags("n1", None) is True

    assert written[0].startswith("TAGS n1 ")
    assert written[-2].startswith("TAGS n1 ")
    assert written[0] != written[-2]
    assert written[-1] == "TAGS n1 -"
    assert client._tags == {}
