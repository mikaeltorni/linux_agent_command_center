"""Tests for ACC-owned Kitty outline color/plan builders."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from acc_window_index import read_window_index, window_index_path
from kitty_outline import (
    AGENT_PHASE_BADGE_COLORS,
    FOCUSED_OUTLINE_HEX,
    RATE_LIMIT_OUTLINE_HEX,
    TITLEBAR_BUTTON_ZONE_PX,
    active_x11_window_id,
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
    """Give lifecycle states their palette, with both blocked states red.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    seen = set()
    for phase in ("RUNNING", "ATTN", "DONE", "DRAFT", "STOPPED", "INTERRUPTED"):
        color = resolve_outline_color(project_color=(1, 2, 3), phase=phase)
        assert color.source == "phase"
        seen.add(color.hex_rgb)
    assert len(seen) == 5
    assert resolve_outline_color(None, "STOPPED").rgb == resolve_outline_color(None, "INTERRUPTED").rgb

    print(None)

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


def test_focused_outline_uses_teal_even_when_agent_is_rate_limited():
    color = resolve_outline_color(
        project_color=(10, 20, 30),
        phase="RUNNING",
        rate_limited=True,
        focused=True,
    )

    assert color.source == "focused"
    assert color.hex_rgb == FOCUSED_OUTLINE_HEX


def test_active_x11_window_id_reads_and_validates_root_property():
    result = active_x11_window_id(
        run=lambda *_args, **_kwargs: SimpleNamespace(
            stdout="_NET_ACTIVE_WINDOW(WINDOW): window id # 0x460000b\n",
            returncode=0,
        )
    )

    assert result == int("460000b", 16)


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


def test_sync_marks_only_the_focused_in_progress_window_teal():
    frames = MagicMock()
    remote_calls = []

    def run(argv, **_kwargs):
        remote_calls.append(list(argv))
        if argv[:2] == ["xprop", "-root"]:
            return SimpleNamespace(
                stdout="_NET_ACTIVE_WINDOW(WINDOW): window id # 0xde\n",
                returncode=0,
                stderr="",
            )
        return SimpleNamespace(stdout="", stderr="", returncode=0)

    syncer = KittyOutlineSync(
        run=run,
        which=lambda _name: "kitty",
        frame_controller=frames,
    )

    syncer.sync(
        notes=[
            OutlineNoteInput(note_id="n-focused"),
            OutlineNoteInput(note_id="n-other"),
        ],
        phases={"n-focused": "RUNNING", "n-other": "ATTN"},
        targets=[
            KittyOutlineTarget(
                note_id="n-focused",
                listen_on="unix:@focused",
                window_id="1",
                platform_window_id=222,
            ),
            KittyOutlineTarget(
                note_id="n-other",
                listen_on="unix:@other",
                window_id="2",
                platform_window_id=111,
            ),
        ],
        rate_limit_timers={
            "n-focused": SimpleNamespace(prefix="CX2 · reset", limited=True)
        },
    )

    desired = frames.sync_desired.call_args[0][0]
    assert desired["n-focused"][1].source == "focused"
    assert desired["n-focused"][1].hex_rgb == FOCUSED_OUTLINE_HEX
    assert desired["n-other"][1].hex_rgb == AGENT_PHASE_BADGE_COLORS["ATTN"]
    assert any(
        "active_border_color=#00ffe6" in argv
        for argv in remote_calls
    )
    assert any(
        f"active_border_color=#{AGENT_PHASE_BADGE_COLORS['ATTN']}" in argv
        for argv in remote_calls
    )


def test_sync_hides_native_done_border_but_keeps_primary_green_outline():
    frames = MagicMock()
    remote_calls = []

    def run(argv, **_kwargs):
        remote_calls.append(list(argv))
        if any(
            arg in {"inactive_border_color=none", "bell_border_color=none"}
            for arg in argv
        ):
            return SimpleNamespace(
                stdout="", stderr="Error: inactive_border_color cannot be set to none", returncode=1
            )
        return SimpleNamespace(stdout="", stderr="", returncode=0)

    syncer = KittyOutlineSync(
        run=run,
        which=lambda _name: "kitty",
        frame_controller=frames,
    )
    target = KittyOutlineTarget(
        note_id="n-done",
        listen_on="unix:@done",
        window_id="1",
        platform_window_id=111,
    )

    syncer.sync(
        notes=[OutlineNoteInput(note_id="n-done")],
        phases={"n-done": "DONE"},
        targets=[target],
        focused_window_id=999,
    )

    primary = frames.sync_desired.call_args.args[0]["n-done"][1]
    assert primary.source == "phase"
    assert primary.hex_rgb == AGENT_PHASE_BADGE_COLORS["DONE"]
    assert any("active_border_color=none" in argv for argv in remote_calls)
    assert not any(
        arg in {"inactive_border_color=none", "bell_border_color=none"}
        for argv in remote_calls for arg in argv
    )
    assert not any(
        f"active_border_color=#{AGENT_PHASE_BADGE_COLORS['DONE']}" in argv
        for argv in remote_calls
    )
    assert not any("set-spacing" in argv for argv in remote_calls)

    remote_calls.clear()
    syncer.sync(
        notes=[OutlineNoteInput(note_id="n-done")],
        phases={"n-done": "DONE"},
        targets=[target],
        focused_window_id=999,
    )
    assert remote_calls == []

    remote_calls.clear()
    syncer.sync(
        notes=[OutlineNoteInput(note_id="n-done")],
        phases={"n-done": "RUNNING"},
        targets=[target],
        focused_window_id=999,
    )
    assert any(
        f"active_border_color=#{AGENT_PHASE_BADGE_COLORS['RUNNING']}" in argv
        for argv in remote_calls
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


def _done_place_key(
    frame: tuple[int, int, int, int] = (10, 20, 800, 600),
    *,
    parent: int | None = 0x100,
) -> OutlinePlaceKey:
    """Build a ready-window place key using the live outline resolver."""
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
    """Build an OutlineFrameHost without opening a real X display.

    Parameters: rgb - outline color; opacity - outline opacity; thickness - strip width;
        x11_id - simulated terminal window.
    Returns: frame host and mock display.
    """
    print(f"rgb={rgb} opacity={opacity} thickness={thickness} x11_id={x11_id}")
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
    host.index = TerminalBannerHost(display, "n1", align="left")
    host.banner = TerminalBannerHost(display, "n1", align="left")
    host.age = TerminalBannerHost(
        display, "n1", align="right", reserve=TITLEBAR_BUTTON_ZONE_PX
    )
    host.tags = TerminalBannerHost(
        display, "n1", align="right", reserve=TITLEBAR_BUTTON_ZONE_PX
    )
    host.workflow = TerminalBannerHost(
        display, "n1", align="right", y_offset=42
    )
    host.workflow_project = ""
    host._workflow_checked_at = 0.0
    print(host, display)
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


def test_waiting_reset_age_protocol_ticks_negative_countdown():
    spec = AgeSpec(since=1_700_000_082, rgb=(181, 215, 71), waiting_reset=True)
    assert build_frame_age_line("n1", spec) == "AGE n1 181 215 71 1700000082 wait"
    app = object.__new__(OutlineHelperApp)
    app.frames = {}
    app._banners = {}
    app._ages = {}
    app._handle_age(["AGE", "n1", "181", "215", "71", "1700000082", "wait"])
    assert app._ages["n1"].text(1_700_000_000) == "-1:22"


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
    for label in (host.index, host.banner, host.age, host.tags, host.workflow):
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


def test_workflow_stage_panel_is_below_the_titlebar_controls():
    """The stage follows the right edge inside the terminal content area."""
    import kitty_outline_helper as helper
    from kitty_outline_helper import WorkflowProgressSpec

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
    """A session file becomes four colored phase segments without checkbox text."""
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
    assert spec.text() == "Write code"
    rectangles = spec.rectangles(280)
    assert len(rectangles) == 4
    assert [item[1] for item in rectangles] == [64, 65, 65, 65]
    assert rectangles[0][2] == (92, 168, 255)
    assert rectangles[1][2] == (174, 129, 255)
    assert rectangles[2][2] == (55, 211, 190)  # active step keeps its phase hue
    assert rectangles[3][2] == (96, 73, 46)  # pending docs keeps its hue, dimmed
    assert "[" not in spec.text()

def test_workflow_bar_has_compact_height_instead_of_a_checklist():
    """The bar occupies one slim strip at the same top-right position."""
    import kitty_outline_helper as helper
    from kitty_outline_helper import WorkflowProgressSpec

    display = MagicMock()
    display.text_extents.return_value = (120, 14, 11)
    banner = TerminalBannerHost(display, "n1", align="right", y_offset=42)
    banner.spec = WorkflowProgressSpec((("Plan", "complete"), ("Write code", "in_progress")))
    banner.win = 10
    banner._draw = object()
    banner._ensure_window = lambda: True  # type: ignore[method-assign]
    banner._paint = lambda text, ascent: None  # type: ignore[method-assign]

    banner.place(100, 200, 800, thickness=4, parent=None, offset=None, now=1)

    assert display.place.call_args[0][4] == 8 + 6 + 14 + 2 * helper.BANNER_PAD_Y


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
    display = MagicMock()
    display.text_extents.return_value = (120, 14, 11)
    banner = TerminalBannerHost(display, "n1", align="right", y_offset=42)
    banner.spec = helper.WorkflowProgressSpec((("Plan", "complete"), ("Write code", "in_progress")))
    banner.win = 10
    banner._ensure_window = lambda: True
    banner.place(100, 200, 800, 4, None, None, now=1)
    assert display.paint_progress.call_count == 1
    rectangles = display.paint_progress.call_args.args[1]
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
