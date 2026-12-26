"""test_agent_status_publisher checks: snapshot scenarios (split from tests/test_agent_status_publisher.py)."""

from __future__ import annotations
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock
import pytest
import agent_status_publisher as publisher
from agent_phase_resolve import PHASE_ATTN, PHASE_DONE, PHASE_DRAFT, PHASE_INTERRUPTED, PHASE_RUNNING, PHASE_STOPPED, codex_footer_elapsed_seconds, live_text_box_draft_text, live_text_box_has_draft, live_text_box_present, pane_has_active_goal, pane_turn_completed, pane_turn_in_progress
from agent_activity_age import GOAL_TIMER_RGB, RUN_TIMER_RGB, activity_ages_for_entries
from agent_status_publisher import AgentStatusEntry, apply_outlines_from_entries, activity_content_lines, build_agent_status_entries, build_status_snapshot, is_agent_write_change, log_phase_transitions, pane_write_fingerprint, publish_agent_status_tick, publisher_runtime_metadata, read_status_snapshot, snapshot_path, update_pane_activity, write_status_snapshot
from stale_pane_monitor import INTERRUPTED_RUN_PHASE, STOPPED_RUN_PHASE

from test_agent_status_publisher_common import (
    ANTIGRAVITY_PICKER,
    VIBE_PICKER,
    _antigravity_pools_quota,
    _claude_pane,
    _claude_working_pane,
    _codex_registry_row,
    _codex_working_pane,
    _grok_pane,
    _grok_working_pane,
    _isolate_rate_limit_poller,
    _now,
    _realistic_sticky_prompt_scroll_pair,
    _restore_history,
    assert_question_speech,
)


def test_build_and_write_snapshot_publishes_phases_for_live_and_done(
    tmp_path: Path, monkeypatch
):
    """Publish retained running, provider-blocked and finished phases.

    Parameters: tmp_path - temporary snapshot directory; monkeypatch - isolated environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    now = _now()
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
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
                "ACC_FEATURE_KEY": "fk-live",
                "KBW_IN_PROGRESS_NOTE_ID": "note-live",
            },
        },
        {
            "id": "sess-stopped",
            "kind": "grok",
            "tmux_name": "acc-grok-stopped",
            "launch_env": {
                "ACC_FEATURE_KEY": "fk-stopped",
                "KBW_IN_PROGRESS_NOTE_ID": "note-stopped",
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
    assert by_note["note-live"].phase_reason == "recent-pane-activity"
    assert by_note["note-stopped"].phase == "RATE"
    assert by_note["note-done"].phase == PHASE_DONE
    assert by_note["note-live"].last_activity_at is not None

    snapshot = build_status_snapshot(entries, now=now)
    path = write_status_snapshot(snapshot, path=snapshot_path(tmp_path))
    loaded = read_status_snapshot(path)
    assert loaded["by_note_id"]["note-live"]["phase"] == PHASE_RUNNING
    assert loaded["by_note_id"]["note-live"]["phase_reason"] == "recent-pane-activity"
    assert loaded["by_note_id"]["note-stopped"]["phase"] == "RATE"
    assert loaded["by_note_id"]["note-done"]["phase"] == PHASE_DONE
    assert "last_activity_at" in loaded["by_note_id"]["note-live"]
    assert loaded["runtime"]["source_current"] is True
    print(None)


@pytest.mark.parametrize("reverse", [False, True])
def test_snapshot_note_index_keeps_live_run_when_dead_duplicate_follows(reverse):
    """A dead tracker duplicate must not replace its live ACC terminal."""
    now = _now()
    live = AgentStatusEntry(
        key="live",
        note_id="note-shared",
        tmux_name="acc-codex-live",
        phase=PHASE_RUNNING,
        last_activity_at=now,
        run_started_at=now - timedelta(minutes=2),
    )
    dead = AgentStatusEntry(
        key="dead",
        note_id="note-shared",
        phase=PHASE_DONE,
        last_activity_at=now - timedelta(hours=1),
    )
    entries = [dead, live] if reverse else [live, dead]

    snapshot = build_status_snapshot(entries, now=now)

    assert len(snapshot["entries"]) == 2
    assert snapshot["by_note_id"]["note-shared"]["phase"] == PHASE_RUNNING
    assert snapshot["by_note_id"]["note-shared"]["run_started_at"] == live.run_started_at.isoformat()
    assert snapshot["by_tmux"]["acc-codex-live"]["phase"] == PHASE_RUNNING


def test_publish_tick_writes_snapshot_without_outlines(tmp_path: Path, monkeypatch):
    """Publish initialization status without applying real window outlines.

    Parameters: tmp_path - isolated snapshot directory; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    now = _now()
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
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
                "ACC_FEATURE_KEY": "fk",
                "KBW_IN_PROGRESS_NOTE_ID": "n1",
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
    assert snap["by_note_id"]["n1"]["phase"] == "INIT"
    assert snap["by_note_id"]["n1"]["phase_reason"] == "awaiting-task-start"
    assert snapshot_path(tmp_path).is_file()
    print(None)


def test_publish_tick_records_a_finished_instance_and_skips_a_running_one(
    tmp_path: Path, monkeypatch,
):
    """Record the finished note and leave the running sibling out of the env file.

    Parameters: tmp_path - pytest temporary directory; monkeypatch - pytest
        environment patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from acc_cli_windows import DONE_ENV_NAME

    now = _now()
    env_file = tmp_path / "env"
    env_file.write_text("export ACC_KEEP='stay'\n", encoding="utf-8")
    monkeypatch.setenv("ACC_CLI_WINDOW_ENV_FILE", str(env_file))
    monkeypatch.setenv(DONE_ENV_NAME, "")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    state = {
        "agents": {
            "tok": {
                "token": "tok",
                "kind": "codex",
                "feature_key": "fk",
                "active_turn": False,
                "active_completed_at": (now - timedelta(seconds=20)).isoformat(),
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
                "ACC_FEATURE_KEY": "fk",
                "KBW_IN_PROGRESS_NOTE_ID": "n1",
            },
        },
        {
            "id": "sess-grok",
            "kind": "grok",
            "tmux_name": "acc-grok-live",
            "created_at": (now - timedelta(days=3)).isoformat(),
            "launch_env": {"KBW_IN_PROGRESS_NOTE_ID": "note-grok"},
        },
    ]
    pane = _grok_working_pane(
        "     ⠸ Thinking… 15s                          5m5s ⇣79.7k [stop]"
    )

    def capture(name):
        """Return the running Grok pane or the settled Codex prompt.

        Parameters: name - tmux session name being captured.
        Returns: pane text for that session.
        """
        print(f"name={name}")
        if name == "acc-grok-live":
            print(pane)
            return pane
        print("› \n")
        return "› \n"

    snap = publish_agent_status_tick(
        state,
        registry,
        now=now,
        capture_pane=capture,
        tmux_has_session=lambda name: name in {"acc-codex-s1", "acc-grok-live"},
        state_dir=tmp_path,
        apply_outlines=False,
        activity_state={},
    )
    assert snap["by_note_id"]["n1"]["phase"] == PHASE_DONE
    assert snap["by_note_id"]["note-grok"]["phase"] == PHASE_RUNNING
    inactive = snap["readiness"]["acc-codex-s1"]
    assert inactive["display_run_started_at"] is None
    assert inactive["run_clock"] == {}
    assert snap["readiness"]["acc-grok-live"]["run_clock"]["offset"] == 0
    text = env_file.read_text(encoding="utf-8")
    assert "export ACC_KEEP='stay'" in text
    assert f"export {DONE_ENV_NAME}='n1'" in text.splitlines()
    print(None)


def test_phase_transition_tracking_is_stable_and_prunes_missing_entries():
    """Only actual phase changes are transitions; disappeared rows are forgotten."""
    now = _now()
    state: dict[str, tuple[str, str]] = {}
    running = AgentStatusEntry(
        key="agent-1",
        phase=PHASE_RUNNING,
        phase_reason="in-flight-footer",
        last_activity_at=now,
        tmux_name="acc-codex-agent-1",
    )
    done = AgentStatusEntry(
        key="agent-1",
        phase=PHASE_DONE,
        phase_reason="settled-empty-prompt",
        last_activity_at=now,
        tmux_name="acc-codex-agent-1",
    )

    assert log_phase_transitions([running], state=state) == []
    assert log_phase_transitions([running], state=state) == []
    assert log_phase_transitions([done], state=state) == [
        ("agent-1", PHASE_RUNNING, PHASE_DONE)
    ]
    assert log_phase_transitions([], state=state) == []
    assert state == {}


def test_publisher_runtime_metadata_identifies_loaded_source_generation():
    """Snapshots expose enough identity to spot stale in-memory publisher code."""
    metadata = publisher_runtime_metadata()

    assert metadata["pid"] > 0
    assert metadata["started_at"]
    assert metadata["loaded_digest"]
    assert metadata["loaded_digest"] == metadata["on_disk_digest"]
    assert metadata["source_current"] is True
    assert set(metadata["sources"]) == {"outline", "phase_resolver", "publisher"}
    assert all(row["current"] for row in metadata["sources"].values())


def test_published_rows_carry_the_live_run_start(monkeypatch, tmp_path):
    """Consumers read one published run clock instead of resolving their own."""
    now = _now()
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    state = {
        "agents": {
            "tok-live": {
                "token": "tok-live",
                "kind": "claude",
                "feature_key": "fk-live",
                "active_turn": True,
                # The session opened days ago; this turn started 12 minutes ago.
                "started_at": (now - timedelta(days=2)).isoformat(),
                "active_started_at": (now - timedelta(minutes=12)).isoformat(),
                "phrase_automation_note_id": "note-live",
            }
        }
    }
    registry = [
        {
            "id": "sess-live",
            "kind": "claude",
            "tmux_name": "acc-claude-live",
            # A record created days ago; the run started 12 minutes ago.
            "created_at": (now - timedelta(days=2)).isoformat(),
            "last_opened_at": (now - timedelta(minutes=12)).isoformat(),
            "launch_env": {
                "ACC_FEATURE_KEY": "fk-live",
                "KBW_IN_PROGRESS_NOTE_ID": "note-live",
            },
        }
    ]

    entries = build_agent_status_entries(
        state,
        registry,
        now=now,
        capture_pane=lambda name: "• Working… (12s · esc to interrupt)\n",
        tmux_has_session=lambda name: name == "acc-claude-live",
        activity_state={},
    )

    assert entries[0].run_started_at == now - timedelta(minutes=12)
    row = build_status_snapshot(entries, now=now)["entries"][0]
    assert row["run_started_at"] == (now - timedelta(minutes=12)).isoformat()
    assert row["run_active"] is True


def test_default_outline_consumer_constructs_native_syncer(monkeypatch):
    """Construct the default native outline syncer without an injected logger.

    Parameters: monkeypatch - pytest fixture isolating external outline helpers.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    calls = []

    def fake_sync(self, **kwargs):
        """Capture native syncer inputs without performing display I/O.

        Parameters: self - native syncer instance; kwargs - outline sync fields.
        Returns: the submitted phase fingerprint.
        """
        print(f"self={object.__repr__(self)} fields={sorted(kwargs)}")
        calls.append(kwargs)
        result = dict(kwargs["phases"])
        print(result)
        return result

    entry = AgentStatusEntry(
        key="repair",
        note_id="note-repair",
        tmux_name="acc-repair",
        phase=PHASE_RUNNING,
        last_activity_at=_now(),
    )
    background = MagicMock()
    monkeypatch.setattr(publisher, "_outline_sync", None)
    monkeypatch.setattr(publisher.KittyOutlineSync, "sync", fake_sync)
    monkeypatch.setattr(
        publisher,
        "worktree_annotated_rows",
        lambda entries, now=None: [
            {"note_id": item.note_id, "tmux_name": item.tmux_name}
            for item in entries
        ],
    )
    monkeypatch.setattr(publisher, "resolve_kitty_targets_for_tmux", lambda note_tmux: [])
    monkeypatch.setattr(publisher, "get_default_background_logo_sync", lambda: background)
    monkeypatch.setattr(publisher.codex_failover, "failover_targets_by_outline_id", lambda *args, **kwargs: {})
    monkeypatch.setattr(publisher, "terminal_banners_for_entries", lambda *args, **kwargs: {})
    monkeypatch.setattr(publisher, "activity_ages_for_entries", lambda rows: {})
    monkeypatch.setattr(publisher, "note_tags_for_entries", lambda rows, registry_rows=None: {})
    monkeypatch.setattr(publisher, "preferred_codex_instance", lambda: None)

    result = publisher.apply_outlines_from_entries([entry])

    assert result == {"note-repair": "RUNNING"}
    assert len(calls) == 1
    assert calls[0]["note_tmux"] == {"note-repair": "acc-repair"}
    default_sync = publisher._get_outline_sync()
    assert default_sync is publisher._outline_sync
    assert isinstance(default_sync, publisher.KittyOutlineSync)
    print(None)
