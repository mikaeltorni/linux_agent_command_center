"""Tests for ACC-owned Kitty outline color/plan builders."""

from __future__ import annotations

from kitty_outline import (
    AGENT_PHASE_BADGE_COLORS,
    build_outline_commands,
    build_outline_spec,
    outline_notes_from_status_entries,
    plan_outline_sync,
    resolve_outline_color,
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
