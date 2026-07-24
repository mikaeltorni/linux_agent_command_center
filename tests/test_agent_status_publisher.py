"""Tests for ACC-owned lifecycle status derivation and publication."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent_phase_resolve import (
    PHASE_ATTN,
    PHASE_DONE,
    PHASE_DRAFT,
    PHASE_INTERRUPTED,
    PHASE_RUNNING,
    PHASE_STOPPED,
    resolve_lifecycle_phase,
)
from agent_status_publisher import (
    build_agent_status_entries,
    build_status_snapshot,
    pane_write_fingerprint,
    publish_agent_status_tick,
    read_status_snapshot,
    snapshot_path,
    update_pane_activity,
    write_status_snapshot,
)
from stale_pane_monitor import INTERRUPTED_RUN_PHASE, STOPPED_RUN_PHASE


def _now() -> datetime:
    return datetime(2026, 7, 23, 12, 0, 0, tzinfo=timezone.utc)


def test_resolve_lifecycle_phase_running_done_stopped_draft_attn():
    now = _now()
    recent = now - timedelta(seconds=0.1)
    idle = now - timedelta(seconds=5.0)

    assert (
        resolve_lifecycle_phase(
            alive=True,
            active_turn=True,
            last_activity_at=recent,
            pane_write_at=recent,
            now=now,
            pane_text="working…\n",
        )
        == PHASE_RUNNING
    )
    assert (
        resolve_lifecycle_phase(
            alive=False,
            last_activity_at=idle,
            now=now,
        )
        == PHASE_DONE
    )
    assert (
        resolve_lifecycle_phase(
            alive=True,
            agent={"run_phase": STOPPED_RUN_PHASE},
            last_activity_at=recent,
            now=now,
        )
        == PHASE_STOPPED
    )
    assert (
        resolve_lifecycle_phase(
            alive=True,
            agent={"run_phase": INTERRUPTED_RUN_PHASE},
            pane_text="Conversation interrupted\n› \n",
            last_activity_at=idle,
            now=now,
        )
        == PHASE_INTERRUPTED
    )
    assert (
        resolve_lifecycle_phase(
            alive=True,
            active_turn=False,
            pane_text="› draft text here\n",
            last_activity_at=idle,
            now=now,
        )
        == PHASE_DRAFT
    )
    assert (
        resolve_lifecycle_phase(
            alive=True,
            attention=True,
            attention_pulse_at=now - timedelta(seconds=1),
            last_activity_at=idle,
            now=now,
        )
        == PHASE_ATTN
    )


def test_build_and_write_snapshot_publishes_phases_for_live_and_done(
    tmp_path: Path, monkeypatch
):
    now = _now()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    state = {
        "agents": {
            "tok-live": {
                "token": "tok-live",
                "kind": "codex",
                "feature_key": "fk-live",
                "active_turn": True,
                "active_started_at": (now - timedelta(seconds=0.1)).isoformat(),
                "phrase_automation_note_id": "note-live",
            },
            "tok-done": {
                "token": "tok-done",
                "kind": "claude",
                "feature_key": "fk-done",
                "active_turn": False,
                "ended_at": (now - timedelta(minutes=5)).isoformat(),
                "phrase_automation_note_id": "note-done",
            },
            "tok-stopped": {
                "token": "tok-stopped",
                "kind": "grok",
                "feature_key": "fk-stopped",
                "active_turn": True,
                "run_phase": STOPPED_RUN_PHASE,
                "active_started_at": now.isoformat(),
                "phrase_automation_note_id": "note-stopped",
            },
        }
    }
    registry = [
        {
            "id": "sess-live",
            "kind": "codex",
            "tmux_name": "acc-codex-live",
            "launch_env": {
                "CODEX_AGENT_FEATURE_KEY": "fk-live",
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-live",
            },
        },
        {
            "id": "sess-stopped",
            "kind": "grok",
            "tmux_name": "acc-grok-stopped",
            "launch_env": {
                "CODEX_AGENT_FEATURE_KEY": "fk-stopped",
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-stopped",
            },
        },
    ]
    panes = {
        "acc-codex-live": "• Working…\n",
        "acc-grok-stopped": "Selected model is at capacity\n› \n",
    }
    activity: dict = {}

    entries = build_agent_status_entries(
        state,
        registry,
        now=now,
        capture_pane=lambda name: panes.get(name, ""),
        tmux_has_session=lambda name: name in panes,
        activity_state=activity,
    )
    by_note = {e.note_id: e for e in entries}
    assert by_note["note-live"].phase == PHASE_RUNNING
    assert by_note["note-stopped"].phase == PHASE_STOPPED
    assert by_note["note-done"].phase == PHASE_DONE
    assert by_note["note-live"].last_activity_at is not None

    snapshot = build_status_snapshot(entries, now=now)
    path = write_status_snapshot(snapshot, path=snapshot_path(tmp_path))
    loaded = read_status_snapshot(path)
    assert loaded["by_note_id"]["note-live"]["phase"] == PHASE_RUNNING
    assert loaded["by_note_id"]["note-stopped"]["phase"] == PHASE_STOPPED
    assert loaded["by_note_id"]["note-done"]["phase"] == PHASE_DONE
    assert "last_activity_at" in loaded["by_note_id"]["note-live"]


def test_publish_tick_writes_snapshot_without_outlines(tmp_path: Path, monkeypatch):
    now = _now()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    state = {
        "agents": {
            "tok": {
                "token": "tok",
                "kind": "codex",
                "feature_key": "fk",
                "active_turn": False,
                "started_at": (now - timedelta(seconds=30)).isoformat(),
                "phrase_automation_note_id": "n1",
            }
        }
    }
    registry = [
        {
            "id": "s1",
            "kind": "codex",
            "tmux_name": "acc-codex-s1",
            "launch_env": {
                "CODEX_AGENT_FEATURE_KEY": "fk",
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "n1",
            },
        }
    ]
    snap = publish_agent_status_tick(
        state,
        registry,
        now=now,
        capture_pane=lambda _n: "› \n",
        tmux_has_session=lambda n: n == "acc-codex-s1",
        state_dir=tmp_path,
        apply_outlines=False,
        activity_state={},
    )
    assert snap["by_note_id"]["n1"]["phase"] == PHASE_DONE
    assert snapshot_path(tmp_path).is_file()


def test_quiet_sample_between_ticks_does_not_end_a_running_run():
    """A busy run that goes quiet for one monitor tick must stay RUNNING.

    Regression for the phase-flap: pane activity is only observable once per
    tick and ticks land several seconds apart under load, so a RUNNING window
    narrower than the sampling period made a working agent alternate
    DONE/RUNNING on every tick. Because all sessions share a tick, whole batches
    flipped together — repainting every Kitty outline and re-firing the
    phrase_automation ready cue.
    """
    now = datetime(2026, 7, 24, 12, 0, 0, tzinfo=timezone.utc)
    # Last observed pane write was one ~6s monitor tick ago: still working.
    one_tick_ago = now - timedelta(seconds=6.5)
    # The agent CLIs keep an empty prompt box on screen *while working*, which
    # is exactly the branch that used to call this DONE after one quiet sample.
    phase = resolve_lifecycle_phase(
        alive=True,
        active_turn=True,
        pane_text="│ > ",
        last_activity_at=one_tick_ago,
        pane_write_at=one_tick_ago,
        now=now,
    )
    assert phase == "RUNNING"


def test_sustained_quiet_still_settles_to_done():
    """Quiet well past the window still reports DONE at an empty prompt."""
    now = datetime(2026, 7, 24, 12, 0, 0, tzinfo=timezone.utc)
    long_ago = now - timedelta(seconds=60)
    phase = resolve_lifecycle_phase(
        alive=True,
        active_turn=False,
        pane_text="│ > ",
        last_activity_at=long_ago,
        pane_write_at=long_ago,
        now=now,
    )
    assert phase == "DONE"


def test_typing_a_draft_does_not_count_as_agent_pane_activity():
    """Keystrokes in the input box must not look like the agent writing.

    Regression: pane_write_fingerprint hashed the raw capture, so every
    keystroke changed it and refreshed last_write_at. The run then read as
    freshly active (RUNNING/yellow) while the user typed, and only settled to
    DRAFT once typing paused long enough for the idle threshold to elapse.
    """
    empty_box = "some earlier output\n│ > \n"
    typing = "some earlier output\n│ > hello wor\n"
    typing_more = "some earlier output\n│ > hello world now\n"
    assert pane_write_fingerprint(empty_box) == pane_write_fingerprint(typing)
    assert pane_write_fingerprint(typing) == pane_write_fingerprint(typing_more)


def test_real_agent_output_still_changes_the_fingerprint():
    """Stripping the draft must not blind the fingerprint to real output."""
    before = "line one\n│ > draft\n"
    after = "line one\nline two from the agent\n│ > draft\n"
    assert pane_write_fingerprint(before) != pane_write_fingerprint(after)


def test_draft_typing_reports_draft_not_running():
    """A pane whose only change is draft text resolves to DRAFT, not RUNNING."""
    now = datetime(2026, 7, 24, 12, 0, 0, tzinfo=timezone.utc)
    state: dict = {}
    # First sample seeds the fingerprint.
    update_pane_activity("acc-x", "out\n│ > \n", now=now, state=state)
    # User types; the only pane change is the draft body.
    typed_at = now + timedelta(seconds=1)
    last_write = update_pane_activity(
        "acc-x", "out\n│ > hello\n", now=typed_at, state=state
    )
    # Typing produced no agent write, so there is still no activity instant.
    assert last_write is None
    phase = resolve_lifecycle_phase(
        alive=True,
        active_turn=False,
        pane_text="out\n│ > hello\n",
        last_activity_at=now - timedelta(seconds=30),
        pane_write_at=None,
        now=typed_at,
    )
    assert phase == "DRAFT"
