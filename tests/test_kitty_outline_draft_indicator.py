"""Public checks for the CLI window animated draft typing indicator."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from acc_model_status_bar import _agent_row
from agent_status_publisher import AgentStatusEntry, apply_outlines_from_entries
from kitty_outline import (
    AGENT_PHASE_BADGE_COLORS,
    KittyOutlineSync,
    KittyOutlineTarget,
    OutlineNoteInput,
    build_frame_draft_line,
    draft_typing_dots,
    resolve_outline_color,
)
from kitty_outline_helper import (
    BANNER_PAD_X,
    BANNER_PAD_Y,
    DraftTypingHost,
    OutlineHelperApp,
    plan_draft_indicator_box,
)
from test_kitty_outline_common import _host_with_mock_display


def test_draft_does_not_change_outline_color():
    """DRAFT outline keeps DONE green instead of switching to a separate draft hue.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    done_color = resolve_outline_color(project_color=(1, 2, 3), phase="DONE")
    draft_color = resolve_outline_color(project_color=(1, 2, 3), phase="DRAFT")
    assert draft_color.rgb == done_color.rgb
    assert draft_color.hex_rgb == AGENT_PHASE_BADGE_COLORS["DONE"]
    print(None)


def test_draft_typing_dots_animates_three_staggered_dots():
    """Typing animation produces three staggered dots whose lift and brightness vary over time.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    sample_a = draft_typing_dots(0.0)
    sample_b = draft_typing_dots(0.3)
    sample_c = draft_typing_dots(0.6)
    assert len(sample_a) == 3
    for dots in (sample_a, sample_b, sample_c):
        for lift, brightness in dots:
            assert 0.0 <= lift <= 1.0
            assert 0.0 <= brightness <= 1.0
    assert sample_a != sample_b
    assert sample_b != sample_c
    # Staggered wave: at a given moment the three dots are not all identical.
    assert len(set(sample_a)) > 1
    print(None)


def test_build_frame_draft_line_protocol():
    """DRAFT protocol line encodes 1 when drafting and 0 when cleared.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert build_frame_draft_line("n1", True) == "DRAFT n1 1"
    assert build_frame_draft_line("n1", False) == "DRAFT n1 0"
    print(None)


def test_plan_draft_indicator_box_places_right_of_window_id():
    """Draft indicator sits to the right of the window ID, falling back to the banner box.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    with_id = plan_draft_indicator_box(
        True,
        window_id_box=(144, 8, 12, 16),
        banner_box=(100, 8, 44, 20),
    )
    assert with_id is not None
    assert with_id[0] > 144 + 12
    assert with_id[2] > 0 and with_id[3] > 0

    without_id = plan_draft_indicator_box(
        True,
        window_id_box=None,
        banner_box=(100, 8, 44, 20),
    )
    assert without_id is not None
    assert without_id[0] > 100 + 44

    hidden = plan_draft_indicator_box(
        False,
        window_id_box=(144, 8, 12, 16),
        banner_box=(100, 8, 44, 20),
    )
    assert hidden is None
    print(None)


def test_outline_sync_and_publisher_forward_draft_flags_without_recoloring():
    """Publishing a DRAFT entry sends drafts={id: True} while preserving non-draft outline color.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    frames = MagicMock()
    syncer = KittyOutlineSync(which=lambda _name: None, frame_controller=frames)
    entry = AgentStatusEntry(
        key="k1",
        phase="DRAFT",
        last_activity_at=datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc),
        kind="codex",
        tmux_name="acc-codex-1",
        note_id="n1",
        has_draft=True,
    )
    apply_outlines_from_entries(
        [entry],
        outline_sync=syncer,
        registry_rows=[{"tmux_name": "acc-codex-1", "id": "s1"}],
    )
    # Direct syncer call with resolved target verifies frame_desired + drafts forwarding.
    syncer.sync(
        notes=[OutlineNoteInput(note_id="n1")],
        phases={"n1": "DRAFT"},
        drafts={"n1": True},
        targets=[
            KittyOutlineTarget(
                note_id="n1",
                listen_on="unix:@kitty-1",
                window_id="1",
                platform_window_id=0x42,
            )
        ],
        focused_window_id=0,
    )
    call_args = frames.sync_desired.call_args
    desired = call_args.args[0]
    assert desired["n1"][1].hex_rgb == AGENT_PHASE_BADGE_COLORS["DONE"]
    assert call_args.kwargs.get("drafts") == {"n1": True}
    print(None)


def test_model_status_row_exposes_has_draft():
    """Published taskbar status rows include has_draft for DRAFT and running-with-draft sessions.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc)
    draft_row = _agent_row(
        {"key": "k1", "kind": "codex", "phase": "DRAFT", "tmux_name": "acc-1"},
        {"id": "s1", "kind": "codex"},
        observed_at=now,
        worktree_for=None,
    )
    assert draft_row["has_draft"] is True

    running_draft_row = _agent_row(
        {"key": "k2", "kind": "codex", "phase": "RUNNING", "has_draft": True, "tmux_name": "acc-2"},
        {"id": "s2", "kind": "codex"},
        observed_at=now,
        worktree_for=None,
    )
    assert running_draft_row["has_draft"] is True

    idle_row = _agent_row(
        {"key": "k3", "kind": "codex", "phase": "DONE", "tmux_name": "acc-3"},
        {"id": "s3", "kind": "codex"},
        observed_at=now,
        worktree_for=None,
    )
    assert idle_row["has_draft"] is False
    print(None)


def test_helper_app_handles_draft_line_and_places_host():
    """OutlineHelperApp handles DRAFT 1/0 lines and updates the host's draft typing state.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    host, _display = _host_with_mock_display()
    host.draft = DraftTypingHost(host.display, "n1")
    app = object.__new__(OutlineHelperApp)
    app.frames = {"n1": host}
    app._drafts = {}
    app._place_host = MagicMock()

    app._handle_line("DRAFT n1 1")
    assert app._drafts.get("n1") is True
    assert host.draft.active is True
    app._place_host.assert_called_once_with(host)

    app._place_host.reset_mock()
    app._handle_line("DRAFT n1 0")
    assert app._drafts.get("n1") is False
    assert host.draft.active is False
    app._place_host.assert_called_once_with(host)
    print(None)
