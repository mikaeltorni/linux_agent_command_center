"""test_kitty_outline checks: colors scenarios (split from tests/test_kitty_outline.py)."""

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
    assert len(seen) == 4
    assert resolve_outline_color(None, "DRAFT").rgb == resolve_outline_color(None, "DONE").rgb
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
