"""Tests for ACC-owned lifecycle status derivation and publication."""

from __future__ import annotations

import json

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import agent_status_publisher as publisher


def test_codex_auto_continue_publishes_reset_countdown_without_note():
    """A visible queued resume keeps its own deadline and reaches the model row."""
    from acc_model_status_bar import build_model_status_payload, format_agent_phase_label

    now = datetime(2026, 9, 27, 10, 0, tzinfo=timezone.utc)
    registry = [{
        "id": "queued", "kind": "codex", "tmux_name": "acc-codex-queued",
        "summary": "Say hello", "launch_env": {"CODEX_AGENT_INSTANCE": "2"},
    }]
    pane = (
        "Personal usage limit reached (Auto-continue is enabled)\n"
        "Your turn will resume automatically.\n"
        "◦ Resuming in 4h 01m 42s • esc to interrupt\n"
    )
    activity_state = {}
    entries = build_agent_status_entries(
        {"agents": {}}, registry, now=now, capture_pane=lambda _: pane,
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status={}, activity_state=activity_state,
    )
    row = entries[0].as_dict(now=now)
    assert row["note_id"] == ""
    assert row["phase_reason"] == "auto-continue-reset"
    assert row["queued_reset_at"] == (now + timedelta(hours=4, minutes=1, seconds=42)).isoformat()
    agent = build_model_status_payload([row], registry, now=now)["providers"][0]["agents"][0]
    assert format_agent_phase_label(agent, now=now) == "-4:01:42"
    assert agent["queued_reset_at"] == row["queued_reset_at"]
    later = build_agent_status_entries(
        {"agents": {}}, registry, now=now + timedelta(seconds=30),
        capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
        tmux_session_starts=lambda: {}, rate_limit_status={},
        activity_state=activity_state,
    )[0]
    assert later.queued_reset_at == entries[0].queued_reset_at


def test_queued_reset_requires_visible_auto_continue():
    now = datetime(2026, 9, 27, tzinfo=timezone.utc)
    assert publisher.queued_reset_at("Resuming in 20m", now=now) is None
    assert publisher.queued_reset_at("Auto-continue is enabled\nResuming in 20m", now=now) == now + timedelta(minutes=20)

from agent_phase_resolve import (
    PHASE_ATTN,
    PHASE_DONE,
    PHASE_DRAFT,
    PHASE_INTERRUPTED,
    PHASE_RUNNING,
    PHASE_STOPPED,
    codex_footer_elapsed_seconds,
    live_text_box_draft_text,
    live_text_box_has_draft,
    live_text_box_present,
    pane_has_active_goal,
    pane_turn_completed,
    pane_turn_in_progress,
    resolve_lifecycle_decision,
    resolve_lifecycle_phase,
)
from agent_activity_age import (
    GOAL_TIMER_RGB,
    RUN_TIMER_RGB,
    activity_ages_for_entries,
)
from agent_work_history import WORK_HISTORY_FILENAME, WorkHistory
from agent_status_publisher import (
    AgentStatusEntry,
    apply_outlines_from_entries,
    activity_content_lines,
    build_agent_status_entries,
    build_status_snapshot,
    is_agent_write_change,
    log_phase_transitions,
    pane_write_fingerprint,
    publish_agent_status_tick,
    publisher_runtime_metadata,
    read_status_snapshot,
    snapshot_path,
    update_pane_activity,
    write_status_snapshot,
)
from stale_pane_monitor import INTERRUPTED_RUN_PHASE, STOPPED_RUN_PHASE


@pytest.fixture(autouse=True)
def _isolate_rate_limit_poller(monkeypatch):
    """Keep status tests independent of whichever account is blocked live."""
    monkeypatch.setattr(publisher, "read_rate_limit_status", lambda: {})


def _now() -> datetime:
    return datetime(2026, 7, 23, 12, 0, 0, tzinfo=timezone.utc)


def test_outline_publisher_sends_terminal_banners_to_the_shared_frame_host(
    monkeypatch,
):
    """CXn and rate-limit text travel through the existing top-left label input."""
    banner = object()
    monkeypatch.setattr(
        publisher,
        "terminal_banners_for_entries",
        lambda _entries, **_kwargs: {"note-2": banner},
    )
    syncer = MagicMock()
    syncer.sync.return_value = {"note-2": "fingerprint"}
    entry = AgentStatusEntry(
        key="session-2",
        phase="RUNNING",
        last_activity_at=_now(),
        kind="codex",
        tmux_name="acc-codex-two",
        note_id="note-2",
        codex_instance="2",
    )

    assert apply_outlines_from_entries([entry], outline_sync=syncer) == {
        "note-2": "fingerprint"
    }
    assert syncer.sync.call_args.kwargs["rate_limit_timers"] == {"note-2": banner}


def test_outline_publisher_sends_note_tags_to_the_shared_frame_host(
    monkeypatch, tmp_path
):
    """Linked-note catalog names travel through the outline tags input."""
    from agent_note_tags import NoteTagsBanner

    banner = NoteTagsBanner(names=("urgent", "review"))
    monkeypatch.setattr(
        publisher,
        "note_tags_for_entries",
        lambda _entries, **_kwargs: {"note-2": banner},
    )
    syncer = MagicMock()
    syncer.sync.return_value = {"note-2": "fingerprint"}
    entry = AgentStatusEntry(
        key="session-2",
        phase="RUNNING",
        last_activity_at=_now(),
        kind="codex",
        tmux_name="acc-codex-two",
        note_id="note-2",
    )

    assert apply_outlines_from_entries([entry], outline_sync=syncer) == {
        "note-2": "fingerprint"
    }
    assert syncer.sync.call_args.kwargs["note_tags"] == {"note-2": banner}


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


def test_in_flight_footer_beats_a_project_wide_attention_pulse():
    """A terminal painting an in-flight turn must stay RUNNING, not go orange.

    Attention pulses are raised per project, so one agent's question pulses
    every sibling terminal of that project. A sibling that is demonstrably
    mid-turn must keep its running color.
    """
    now = _now()
    decision = resolve_lifecycle_decision(
        alive=True,
        pane_text="• Working (3m 12s • esc to interrupt)\n\n› \n",
        last_activity_at=now - timedelta(minutes=10),
        attention=True,
        attention_pulse_at=now - timedelta(seconds=1),
        now=now,
    )

    assert (decision.phase, decision.reason) == (PHASE_RUNNING, "in-flight-footer")


def test_typed_draft_beats_a_project_wide_attention_pulse():
    """Unsent text in this terminal's box means the user is already here."""
    now = _now()
    decision = resolve_lifecycle_decision(
        alive=True,
        active_turn=False,
        pane_text="› draft text here\n",
        last_activity_at=now - timedelta(minutes=10),
        attention=True,
        attention_pulse_at=now - timedelta(seconds=1),
        now=now,
    )

    assert (decision.phase, decision.reason) == (PHASE_DRAFT, "typed-draft")


def test_attention_pulse_still_wins_on_a_quiet_terminal():
    """Without contradicting on-screen evidence the pulse must still show ATTN."""
    now = _now()
    decision = resolve_lifecycle_decision(
        alive=True,
        pane_text="› \n",
        last_activity_at=now - timedelta(minutes=10),
        attention=True,
        attention_pulse_at=now - timedelta(seconds=1),
        now=now,
    )

    assert (decision.phase, decision.reason) == (PHASE_ATTN, "attention-pulse")


def test_completed_turn_clears_an_older_attention_pulse():
    """A project pulse cannot keep a finished turn orange after its Stop hook."""
    now = _now()
    agent = {"active_completed_at": (now - timedelta(seconds=2)).isoformat()}
    decision = resolve_lifecycle_decision(
        alive=True,
        active_turn=False,
        agent=agent,
        pane_text="› Ask Codex to do anything\n",
        last_activity_at=now - timedelta(minutes=2),
        attention=True,
        attention_pulse_at=now - timedelta(seconds=3),
        now=now,
    )
    assert (decision.phase, decision.reason) == (PHASE_DONE, "settled-empty-prompt")

    newer_pulse = resolve_lifecycle_decision(
        alive=True,
        active_turn=False,
        agent=agent,
        pane_text="› Ask Codex to do anything\n",
        last_activity_at=now - timedelta(minutes=2),
        attention=True,
        attention_pulse_at=now - timedelta(seconds=1),
        now=now,
    )
    assert newer_pulse.phase == PHASE_ATTN


def test_finished_footer_supersedes_a_stale_spinner_and_active_hook():
    """A final Codex footer wins if a prior Working line remains in the tail."""
    pane = (
        "• Working (3m 12s • esc to interrupt)\n"
        "─ Worked for 3m ─\n\n"
        "› Ask Codex to do anything\n"
    )
    assert pane_turn_in_progress(pane) is False
    assert codex_footer_elapsed_seconds(pane) is None
    decision = resolve_lifecycle_decision(
        alive=True,
        active_turn=True,
        pane_text=pane,
        last_activity_at=_now() - timedelta(minutes=5),
        now=_now(),
    )
    assert (decision.phase, decision.reason) == (PHASE_DONE, "completed-footer")


def test_current_codex_worked_for_footer_settles_a_missed_stop_hook():
    """The newer plain Codex footer also ends a stale tracked turn."""
    pane = (
        "• Working (5m 40s • esc to interrupt)\n"
        "  Worked for 5m 40s · 1:33 AM\n\n"
        "› Ask Codex to do anything\n"
    )
    assert pane_turn_completed(pane)
    assert not pane_turn_in_progress(pane)
    decision = resolve_lifecycle_decision(
        alive=True,
        active_turn=True,
        agent={"active_started_at": (_now() - timedelta(minutes=5)).isoformat()},
        pane_text=pane,
        last_activity_at=_now() - timedelta(minutes=5),
        now=_now(),
    )
    assert (decision.phase, decision.reason) == (PHASE_DONE, "completed-footer")


def test_a_new_turn_is_not_hidden_by_the_previous_completed_footer():
    """A fresh prompt hook wins until the new turn has painted its own footer."""
    pane = "─ Worked for 3m ─\n\n› Ask Codex to do anything\n"
    decision = resolve_lifecycle_decision(
        alive=True,
        active_turn=True,
        agent={"active_started_at": _now().isoformat()},
        pane_text=pane,
        last_activity_at=_now(),
        now=_now(),
    )
    assert decision.phase == PHASE_RUNNING
    assert pane_turn_in_progress(pane + "• Working (2s • esc to interrupt)\n")


def test_codex_warning_footer_keeps_the_empty_composer_detectable():
    """The right-aligned warning count is footer chrome, not a draft or output."""
    pane = (
        "─ Worked for 3m ─\n\n"
        "› Ask Codex to do anything\n\n"
        "  GPT-6-Luna xhigh · Context 25% left\n"
        "  ? for shortcuts                  ⚠ 4 warnings · f2 to view\n"
    )
    assert live_text_box_present(pane) is True
    assert live_text_box_draft_text(pane) == ""
    decision = resolve_lifecycle_decision(
        alive=True,
        active_turn=False,
        pane_text=pane,
        last_activity_at=_now() - timedelta(minutes=5),
        now=_now(),
    )
    assert (decision.phase, decision.reason) == (PHASE_DONE, "settled-empty-prompt")
    assert pane_write_fingerprint(pane) == pane_write_fingerprint(
        pane.replace("⚠ 4 warnings", "⚠ 5 warnings")
    )


@pytest.mark.parametrize("footer", ["─ Worked for 3m ─", "Worked for 6m 17s · Sep 27 at 10:39 AM"])
def test_publisher_respects_completed_footer_when_stop_hook_was_missed(footer):
    """A stale active_turn flag cannot repaint an on-screen final footer yellow."""
    now = _now()
    pane = (
        "• Working (3m 12s • esc to interrupt)\n"
        f"{footer}\n\n"
        "› Ask Codex to do anything\n\n"
        "  GPT-6-Luna xhigh · Context 25% left\n"
        "  ? for shortcuts                  ⚠ 4 warnings · f2 to view\n"
    )
    state = {
        "agents": {
            "tok": {
                "token": "tok",
                "kind": "codex",
                "feature_key": "fk",
                "active_turn": True,
                "active_started_at": (now - timedelta(minutes=5)).isoformat(),
            }
        }
    }
    registry = [
        {
            "id": "session",
            "kind": "codex",
            "tmux_name": "acc-codex-final",
            "launch_env": {"CODEX_AGENT_FEATURE_KEY": "fk"},
        }
    ]

    entry = build_agent_status_entries(
        state,
        registry,
        now=now,
        capture_pane=lambda _: pane,
        tmux_has_session=lambda _: True,
        activity_state={},
        tmux_session_starts=lambda: {},
    )[0]
    assert (entry.phase, entry.phase_reason) == (PHASE_DONE, "completed-footer")


def test_finished_session_stays_done_while_the_account_is_rate_limited():
    """A completed task stays done. RATE remains for a session still waiting to start.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = _now()
    status = {"clis": {"codex": {"enabled": True, "instances": [
        {"id": 1, "selected": True, "windows": [{
            "label": "week", "used_percent": 100.0,
            "resets_at": now.timestamp() + 3600,
        }]},
    ]}}}
    finished_pane = (
        "• Working (3m 12s • esc to interrupt)\n"
        "─ Worked for 3m ─\n\n"
        "› Ask Codex to do anything\n\n"
        "  GPT-6-Luna xhigh · Context 25% left\n"
        "  ? for shortcuts                  ⚠ 4 warnings · f2 to view\n"
    )
    waiting_pane = "› Ask Codex to do anything\n"
    panes = {
        "acc-codex-finished": finished_pane,
        "acc-codex-waiting": waiting_pane,
    }
    state = {"agents": {
        "finished": {
            "token": "finished", "kind": "codex", "feature_key": "fk-finished",
            "active_turn": False,
            "active_started_at": (now - timedelta(minutes=5)).isoformat(),
            "active_completed_at": (now - timedelta(minutes=1)).isoformat(),
        },
    }}
    registry = [
        {"id": "finished", "kind": "codex", "tmux_name": "acc-codex-finished",
         "launch_env": {"CODEX_AGENT_FEATURE_KEY": "fk-finished", "ACC_CODEX_INSTANCE": "1"}},
        {"id": "waiting", "kind": "codex", "tmux_name": "acc-codex-waiting",
         "launch_env": {"ACC_CODEX_INSTANCE": "1"}},
    ]
    entries = build_agent_status_entries(
        state, registry, now=now, capture_pane=lambda name: panes[name],
        tmux_has_session=lambda _: True, activity_state={},
        tmux_session_starts=lambda: {}, rate_limit_status=status,
    )
    by_tmux = {entry.tmux_name: entry for entry in entries}
    assert by_tmux["acc-codex-finished"].phase == PHASE_DONE
    assert by_tmux["acc-codex-waiting"].phase == "RATE"
    print(None)


def test_lifecycle_decision_records_the_winning_running_evidence():
    """A yellow running phase must explain which current signal selected it."""
    decision = resolve_lifecycle_decision(
        alive=True,
        active_turn=False,
        pane_text="• Working (3m 12s • esc to interrupt)\n\n› Write tests for @filename\n",
        last_activity_at=_now() - timedelta(minutes=10),
        pane_write_at=None,
        now=_now(),
    )

    assert decision.phase == PHASE_RUNNING
    assert decision.reason == "in-flight-footer"


def test_build_and_write_snapshot_publishes_phases_for_live_and_done(
    tmp_path: Path, monkeypatch
):
    """Publish retained running, provider-blocked and finished phases.

    Parameters: tmp_path - temporary snapshot directory; monkeypatch - isolated environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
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
    assert snap["by_note_id"]["n1"]["phase"] == "INIT"
    assert snap["by_note_id"]["n1"]["phase_reason"] == "awaiting-task-start"
    assert snapshot_path(tmp_path).is_file()
    print(None)


def test_publish_tick_refreshes_codex_reasoning_effort(tmp_path, monkeypatch):
    """Publish each live effort change while retaining the saved launch selector.

    Parameters: tmp_path - isolated tracker state; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    name = "acc-codex-effort"
    launch = ['codex', '-c', 'model_reasoning_effort="high"']
    registry = [{"id": "effort", "kind": "codex", "tmux_name": name, "launch_command": launch}]
    activity = {}
    prompt = "› Ask Codex to do anything\n\n"
    status = "  GPT-6.2-Sol {} · Context 66% left · No changes\n  ? for shortcuts\n"
    cases = [
        (prompt + status.format("high"), "high"),
        (prompt + status.format("xhigh"), "xhigh"),
        (prompt + "  GPT-6.2-Sol medium Fast · +2 -1\n  ⚠ 4 warnings · f2 to view\n", "medium"),
        (prompt + "  GPT-6.2-Sol default\n  ? for shortcuts\n", "default"),
        (status.format("xhigh") + prompt, "high"),
        ("› Draft begins here\n  GPT-6.2-Sol xhigh · Context 66% left · No changes\n", "high"),
    ]
    for offset, (pane, expected) in enumerate(cases):
        snapshot = publish_agent_status_tick(
            {"agents": {}}, registry, now=_now() + timedelta(seconds=offset),
            capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
            state_dir=tmp_path, apply_outlines=False, activity_state=activity,
            harness_rates=[],
        )
        status_row = snapshot["by_tmux"][name]
        bar = json.loads((tmp_path / "model_status_bar.json").read_text())
        bar_row = bar["providers"][0]["agents"][0]
        assert status_row.get("reasoning_effort") == expected, pane
        assert bar_row.get("reasoning_effort") == expected, pane
    assert launch == ['codex', '-c', 'model_reasoning_effort="high"']
    print(None)


def test_publish_tick_publishes_vibe_reasoning_effort_from_session_journal(tmp_path, monkeypatch):
    """Publish the vibe session's live thinking level into snapshot and taskbar rows.

    Parameters: tmp_path - isolated tracker state; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    vibe_home = tmp_path / "vibe-home"
    journal = vibe_home / "logs" / "session" / "unified" / "vibe-effort" / "journal"
    journal.mkdir(parents=True)
    (journal / "0000000000000001.jsonl").write_text(
        json.dumps({"type": "projection_delta", "payload": {"session_api": {"agent_config": {"completion": {"model": "mistral-large-4-0", "reasoning_effort": "high"}}}}}) + "\n",
        encoding="utf-8",
    )
    name = "acc-vibe-effort"
    registry = [{
        "id": "vibe-effort", "kind": "vibe", "tmux_name": name,
        "runtime_session_id": "vibe-effort",
        "launch_env": {"VIBE_HOME": str(vibe_home)},
        "launch_command": ["/home/mk/.local/bin/vibe-acc", "--yolo", "Goal: show effort"],
    }]
    pane = "⠋ working on the task\n"
    snapshot = publish_agent_status_tick(
        {"agents": {}}, registry, now=_now(),
        capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
        state_dir=tmp_path, apply_outlines=False, activity_state={},
        harness_rates=[],
    )
    status_row = snapshot["by_tmux"][name]
    bar = json.loads((tmp_path / "model_status_bar.json").read_text())
    bar_row = bar["providers"][0]["agents"][0]
    assert status_row.get("reasoning_effort") == "high"
    assert bar_row.get("reasoning_effort") == "high"
    assert bar_row.get("model") == "Mistral Large 4"
    print(None)


def test_publish_tick_prefers_vibe_launch_env_thinking_over_journal(tmp_path, monkeypatch):
    """An explicit Vibe thinking override in the launch env wins over the journal value.

    Parameters: tmp_path - isolated tracker state; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    vibe_home = tmp_path / "vibe-home"
    journal = vibe_home / "logs" / "session" / "unified" / "vibe-env-effort" / "journal"
    journal.mkdir(parents=True)
    (journal / "0000000000000001.jsonl").write_text(
        json.dumps({"type": "projection_delta", "payload": {"session_api": {"agent_config": {"completion": {"reasoning_effort": "high"}}}}}) + "\n",
        encoding="utf-8",
    )
    name = "acc-vibe-env-effort"
    registry = [{
        "id": "vibe-env-effort", "kind": "vibe", "tmux_name": name,
        "runtime_session_id": "vibe-env-effort",
        "launch_env": {"VIBE_HOME": str(vibe_home), "VIBE_MODELS__mistral-large-4-0__THINKING": "low"},
        "launch_command": ["/home/mk/.local/bin/vibe-acc", "--yolo", "Goal: show effort"],
    }]
    snapshot = publish_agent_status_tick(
        {"agents": {}}, registry, now=_now(),
        capture_pane=lambda _: "idle\n", tmux_has_session=lambda _: True,
        state_dir=tmp_path, apply_outlines=False, activity_state={},
        harness_rates=[],
    )
    assert snapshot["by_tmux"][name].get("reasoning_effort") == "low"
    print(None)


@pytest.mark.parametrize(("kind", "model", "effort", "expected"), [
    ("codex", "GPT-6.2-Sol", "low", "low"),
    ("codex", "GPT-6.2-Sol", "default", "none"),
    ("qwen", "qwen3.8-27b", "medium", "medium"),
    ("openrouter", "stealth/ox-alpha", "high", "high"),
    ("nvidia", "deepseek-ai/deepseek-v4-pro", "low", "low"),
    ("api", "auto", "minimal", "minimal"),
])
def test_live_effort_survives_session_recovery(tmp_path, monkeypatch, kind, model, effort, expected):
    """Recover the last live setting after the footer and tmux pane disappear.

    Parameters: tmp_path - isolated state; monkeypatch - runtime overrides;
        kind - harness; model - rendered name; effort - last live label;
        expected - native config value on resume.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} kind={kind} model={model} effort={effort} expected={expected}")
    from tracker_sessions import list_sessions, record_session, restore_session
    import tracker_sessions

    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    name = f"acc-{kind}-effort"
    account = tmp_path / "account-2"
    runtime_id = "019f43ba-b518-76e1-8e18-42818648729e"
    launch = [
        kind, "--config", 'model_reasoning_effort="xhigh"', "-c", 'feature.name="test"',
        '-c=model_reasoning_effort="medium"', "--", "initial prompt",
    ]
    record_session(
        kind=kind, project_path=str(tmp_path), project_name="repo", summary="Effort",
        tmux_name=name, session_id="effort", runtime_session_id=runtime_id,
        launch_env={"CODEX_HOME": str(account)}, launch_command=launch, root=tmp_path,
    )
    for pane, visible in [
        (f"› Ask Codex to do anything\n\n  {model} xhigh · Context 66% left\n", "xhigh"),
        (f"› Ask Codex to do anything\n\n  {model} {effort} · Context 66% left\n", effort),
        (f"  {model} ultra · Context 66% left\n\n› Ask Codex to do anything\n", effort),
        ("› Menu hides the status line\n", effort),
    ]:
        snapshot = publish_agent_status_tick(
            {"agents": {}}, list_sessions(root=tmp_path),
            capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
            state_dir=tmp_path, apply_outlines=False, activity_state={}, harness_rates=[],
        )
        assert snapshot["by_tmux"][name]["reasoning_effort"] == visible, pane

    assert list_sessions(root=tmp_path)[0]["launch_command"] == launch
    create = MagicMock(return_value=0)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _: False)
    monkeypatch.setattr(tracker_sessions, "create_tmux_agent_session", create)
    assert restore_session(
        "effort", root=tmp_path, boot_restore=True,
        runtime_id_validator=lambda entry, native_id: native_id == runtime_id,
    )
    inner = create.call_args.args[2]
    assert json.loads(inner[inner.index("--env-json") + 1])["CODEX_HOME"] == str(account)
    assert inner[-2:] == ["resume", runtime_id]
    assert 'feature.name="test"' in inner
    assert "initial prompt" not in inner
    assert [arg for arg in inner if "model_reasoning_effort=" in arg] == [
        f'model_reasoning_effort="{expected}"',
    ]
    print(None)


def test_restore_uses_newer_native_effort_before_next_pane_sample(tmp_path, monkeypatch):
    """Recover an exact native checkpoint written after the latest pane sample.

    Parameters: tmp_path - isolated tracker and Codex account roots;
        monkeypatch - runtime overrides.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import tracker_sessions

    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    account = tmp_path / "account-2"
    runtime_id = "019f43ba-b518-76e1-8e18-42818648729e"
    name = "acc-codex-native-effort"
    tracker_sessions.record_session(
        kind="codex", project_path=str(tmp_path), project_name="repo", summary="Effort",
        tmux_name=name, session_id="effort", runtime_session_id=runtime_id,
        launch_env={"CODEX_HOME": str(account)},
        launch_command=["codex", "-c", 'model_reasoning_effort="xhigh"'], root=tmp_path,
    )
    now = _now()
    publish_agent_status_tick(
        {"agents": {}}, tracker_sessions.list_sessions(root=tmp_path), now=now,
        capture_pane=lambda _: "› Ask Codex to do anything\n\n  GPT-6.2-Sol low\n",
        tmux_has_session=lambda _: True, state_dir=tmp_path, apply_outlines=False,
        activity_state={}, harness_rates=[],
    )
    rollout = account / "sessions" / f"rollout-{runtime_id}.jsonl"
    rollout.parent.mkdir(parents=True)
    records = [
        {"type": "session_meta", "payload": {"id": runtime_id}},
        {
            "type": "event_msg", "timestamp": (now + timedelta(seconds=1)).isoformat(),
            "payload": {"type": "thread_settings_applied", "thread_id": runtime_id,
                        "thread_settings": {"reasoning_effort": "high"}},
        },
        {
            "type": "event_msg", "timestamp": (now + timedelta(seconds=2)).isoformat(),
            "payload": {"type": "thread_settings_applied", "thread_id": "foreign-thread",
                        "thread_settings": {"reasoning_effort": "ultra"}},
        },
    ]
    rollout.write_text("".join(json.dumps(row) + "\n" for row in records))
    create = MagicMock(return_value=0)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _: False)
    monkeypatch.setattr(tracker_sessions, "create_tmux_agent_session", create)
    for delta, expected in [(1, "high"), (-1, "low")]:
        records[1]["timestamp"] = (now + timedelta(seconds=delta)).isoformat()
        rollout.write_text("".join(json.dumps(row) + "\n" for row in records))
        assert tracker_sessions.restore_session("effort", root=tmp_path)
        inner = create.call_args.args[2]
        assert [arg for arg in inner if "model_reasoning_effort=" in arg] == [
            f'model_reasoning_effort="{expected}"',
        ]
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
    from acc_cli_windows import DONE_ENV_NAME, parse_done_instance_ids

    now = _now()
    env_file = tmp_path / "env"
    env_file.write_text("export ACC_KEEP='stay'\n", encoding="utf-8")
    monkeypatch.setenv("ACC_CLI_WINDOW_ENV_FILE", str(env_file))
    monkeypatch.setenv(DONE_ENV_NAME, "")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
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
                "CODEX_AGENT_FEATURE_KEY": "fk",
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "n1",
            },
        },
        {
            "id": "sess-grok",
            "kind": "grok",
            "tmux_name": "acc-grok-live",
            "created_at": (now - timedelta(days=3)).isoformat(),
            "launch_env": {"PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-grok"},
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
    text = env_file.read_text(encoding="utf-8")
    assert "export ACC_KEEP='stay'" in text
    done = parse_done_instance_ids(text)
    assert done == ("n1",)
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


def test_codex_rate_limit_headsup_advances_terminal_activity_age():
    """A new Codex quota notice is pane output and refreshes the window age."""
    now = _now()
    state: dict = {}
    session = "acc-codex-idle"
    initial = "Agent finished the requested edit\n› \n"
    notice = (
        "⚠ Heads up, you have less than 25% of your weekly limit left. "
        "Run /status for a breakdown."
    )
    assert update_pane_activity(session, initial, now=now, state=state) is None
    assert update_pane_activity(
        session,
        f"Agent finished the requested edit\n{notice}\n› \n",
        now=now + timedelta(seconds=30),
        state=state,
    ) == now + timedelta(seconds=30)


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


def _realistic_sticky_prompt_scroll_pair() -> tuple[str, str]:
    """Ordinary in-app scroll: fixed empty prompt, different body near the box.

    Sticky-prompt TUIs keep ``│ >`` at the bottom while history above it is
    replaced. The line(s) immediately above the box change — unlike fixtures that
    artificially freeze a shared live tail.
    """
    at_bottom = (
        "• Earlier turn summary about the scheduler design\n"
        "• Follow-up with the concrete file list\n"
        "• Latest agent reply near the bottom of the thread\n"
        "│ > \n"
    )
    scrolled_up = (
        "• Ancient scrollback from the start of the session\n"
        "• Mid-thread tool result the user scrolled back to\n"
        "• Earlier turn summary about the scheduler design\n"
        "│ > \n"
    )
    return at_bottom, scrolled_up


def test_ordinary_scroll_is_not_classified_as_agent_write():
    """Classifier: sticky-prompt scroll up/down must not look like an agent append."""
    from agent_status_publisher import _body_lines_without_bare_prompt

    at_bottom, scrolled_up = _realistic_sticky_prompt_scroll_pair()
    bottom_lines = activity_content_lines(at_bottom)
    up_lines = activity_content_lines(scrolled_up)
    # Body near the box really changed (skeptic case).
    assert bottom_lines != up_lines
    seen_body = set(_body_lines_without_bare_prompt(bottom_lines))
    assert (
        is_agent_write_change(
            bottom_lines,
            up_lines,
            empty_prompt_present=True,
            seen_body_lines=seen_body,
        )
        is False
    )
    # Scroll back down: re-show live-bottom lines already in the session set.
    seen_body |= set(_body_lines_without_bare_prompt(up_lines))
    assert (
        is_agent_write_change(
            up_lines,
            bottom_lines,
            empty_prompt_present=True,
            seen_body_lines=seen_body,
        )
        is False
    )


def test_scroll_only_does_not_refresh_pane_last_write():
    """update_pane_activity must not invent a write from ordinary scroll."""
    now = datetime(2026, 7, 28, 12, 0, 0, tzinfo=timezone.utc)
    state: dict = {}
    at_bottom, scrolled = _realistic_sticky_prompt_scroll_pair()

    # Fingerprint may differ (viewport body changed); that alone is not a write.
    assert pane_write_fingerprint(at_bottom) != pane_write_fingerprint(scrolled)

    update_pane_activity("acc-scroll", at_bottom, now=now, state=state)
    later = now + timedelta(seconds=20)
    last_write = update_pane_activity(
        "acc-scroll", scrolled, now=later, state=state
    )
    assert last_write is None
    # Content store advances so a later real append can still be detected.
    assert state["acc-scroll"]["fingerprint"] == pane_write_fingerprint(scrolled)


def test_real_agent_line_near_box_still_updates_activity():
    """New agent content just above the live box must still count as a write."""
    now = datetime(2026, 7, 28, 12, 0, 0, tzinfo=timezone.utc)
    state: dict = {}
    before = "context line\nprior agent line\n│ > \n"
    after = "context line\nprior agent line\nbrand new agent output\n│ > \n"

    assert pane_write_fingerprint(before) != pane_write_fingerprint(after)
    assert is_agent_write_change(
        activity_content_lines(before),
        activity_content_lines(after),
        empty_prompt_present=True,
    )

    update_pane_activity("acc-write", before, now=now, state=state)
    wrote_at = now + timedelta(seconds=2)
    last_write = update_pane_activity(
        "acc-write", after, now=wrote_at, state=state
    )
    assert last_write == wrote_at


def test_window_slide_agent_append_still_counts_as_write():
    """Capture window sliding off old lines while appending still counts."""
    now = datetime(2026, 7, 28, 12, 30, 0, tzinfo=timezone.utc)
    state: dict = {}
    before = (
        "line A falls out of window next\n"
        "line B stays\n"
        "line C stays\n"
        "│ > \n"
    )
    after = (
        "line B stays\n"
        "line C stays\n"
        "line D brand new from agent\n"
        "│ > \n"
    )
    update_pane_activity("acc-slide", before, now=now, state=state)
    wrote_at = now + timedelta(seconds=1)
    last_write = update_pane_activity(
        "acc-slide", after, now=wrote_at, state=state
    )
    assert last_write == wrote_at


def test_scroll_only_keeps_done_phase_after_idle_seed():
    """DONE-eligible idle empty-prompt stays DONE across ordinary scroll.

    Drives the same path the monitor uses: update_pane_activity then
    resolve_lifecycle_phase / build_agent_status_entries with injectable capture.
    """
    now = datetime(2026, 7, 28, 15, 0, 0, tzinfo=timezone.utc)
    idle_started = now - timedelta(seconds=90)
    state = {
        "agents": {
            "tok-done": {
                "token": "tok-done",
                "kind": "claude",
                "feature_key": "fk-scroll",
                "active_turn": False,
                "started_at": idle_started.isoformat(),
                "ended_at": idle_started.isoformat(),
                "phrase_automation_note_id": "note-scroll",
            }
        }
    }
    registry = [
        {
            "id": "sess-scroll",
            "kind": "claude",
            "tmux_name": "acc-claude-scroll",
            "launch_env": {
                "CODEX_AGENT_FEATURE_KEY": "fk-scroll",
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-scroll",
            },
        }
    ]
    at_bottom, scrolled = _realistic_sticky_prompt_scroll_pair()
    activity: dict = {}
    panes = {"acc-claude-scroll": at_bottom}

    # Seed activity from the bottom view (no last_write invented).
    entries = build_agent_status_entries(
        state,
        registry,
        now=now,
        capture_pane=lambda name: panes.get(name, ""),
        tmux_has_session=lambda name: name in panes,
        activity_state=activity,
    )
    assert entries[0].phase == PHASE_DONE

    # Ordinary scroll: body near the box changes; phase must stay DONE.
    panes["acc-claude-scroll"] = scrolled
    later = now + timedelta(seconds=5)
    entries2 = build_agent_status_entries(
        state,
        registry,
        now=later,
        capture_pane=lambda name: panes.get(name, ""),
        tmux_has_session=lambda name: name in panes,
        activity_state=activity,
    )
    assert entries2[0].phase == PHASE_DONE
    assert activity.get("acc-claude-scroll", {}).get("last_write_at") in (
        None,
        "",
    )


def test_scroll_down_return_to_bottom_does_not_refresh_last_write():
    """Return-to-live-bottom after scroll-up must not invent a write.

    Regression: trailing body lines reappear when scrolling back down; relative
    to the scrolled-up sample they look like an append, which flipped DONE→RUNNING.
    Session-seen body lines distinguish re-shown history from true agent output.
    """
    now = datetime(2026, 7, 28, 16, 0, 0, tzinfo=timezone.utc)
    state: dict = {}
    at_bottom, scrolled_up = _realistic_sticky_prompt_scroll_pair()

    update_pane_activity("acc-roundtrip", at_bottom, now=now, state=state)
    t_up = now + timedelta(seconds=3)
    assert (
        update_pane_activity("acc-roundtrip", scrolled_up, now=t_up, state=state)
        is None
    )
    t_down = now + timedelta(seconds=6)
    last_write = update_pane_activity(
        "acc-roundtrip", at_bottom, now=t_down, state=state
    )
    assert last_write is None


def test_scroll_roundtrip_keeps_done_via_build_entries():
    """Monitor path: DONE → scroll up → scroll down still DONE, never RUNNING."""
    now = datetime(2026, 7, 28, 16, 30, 0, tzinfo=timezone.utc)
    idle_started = now - timedelta(seconds=90)
    state = {
        "agents": {
            "tok": {
                "token": "tok",
                "kind": "claude",
                "feature_key": "fk-rt",
                "active_turn": False,
                "started_at": idle_started.isoformat(),
                "ended_at": idle_started.isoformat(),
                "phrase_automation_note_id": "note-rt",
            }
        }
    }
    registry = [
        {
            "id": "sess-rt",
            "kind": "claude",
            "tmux_name": "acc-claude-rt",
            "launch_env": {
                "CODEX_AGENT_FEATURE_KEY": "fk-rt",
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-rt",
            },
        }
    ]
    at_bottom, scrolled_up = _realistic_sticky_prompt_scroll_pair()
    activity: dict = {}
    panes = {"acc-claude-rt": at_bottom}

    def _tick(when: datetime) -> str:
        entries = build_agent_status_entries(
            state,
            registry,
            now=when,
            capture_pane=lambda name: panes.get(name, ""),
            tmux_has_session=lambda name: name in panes,
            activity_state=activity,
        )
        return entries[0].phase

    assert _tick(now) == PHASE_DONE
    panes["acc-claude-rt"] = scrolled_up
    assert _tick(now + timedelta(seconds=4)) == PHASE_DONE
    panes["acc-claude-rt"] = at_bottom
    assert _tick(now + timedelta(seconds=8)) == PHASE_DONE
    assert activity.get("acc-claude-rt", {}).get("last_write_at") in (None, "")


def test_agent_append_after_scroll_roundtrip_still_counts():
    """After browsing history, a genuine new agent line still refreshes last_write."""
    now = datetime(2026, 7, 28, 17, 0, 0, tzinfo=timezone.utc)
    state: dict = {}
    at_bottom, scrolled_up = _realistic_sticky_prompt_scroll_pair()
    with_new = (
        "• Earlier turn summary about the scheduler design\n"
        "• Follow-up with the concrete file list\n"
        "• Latest agent reply near the bottom of the thread\n"
        "• brand new agent output after the user returned\n"
        "│ > \n"
    )

    update_pane_activity("acc-after", at_bottom, now=now, state=state)
    update_pane_activity(
        "acc-after", scrolled_up, now=now + timedelta(seconds=2), state=state
    )
    update_pane_activity(
        "acc-after", at_bottom, now=now + timedelta(seconds=4), state=state
    )
    wrote_at = now + timedelta(seconds=6)
    last_write = update_pane_activity(
        "acc-after", with_new, now=wrote_at, state=state
    )
    assert last_write == wrote_at


def _grok_pane(draft: str = "", *, placeholder: bool = False) -> str:
    """Build a realistic Grok pane capture around its live input box.

    Grok closes the input box with a *labelled* bottom border that carries the
    model/approval status inline (``╰─── Grok 4.5 (high) · always-approve ─╯``)
    rather than a bare rule, which is the shape that regressed draft detection.

    Args:
        draft: Body to place after the prompt glyph; empty means an idle box.
        placeholder: Render Grok's empty-box placeholder instead of a draft.

    Returns:
        Pane text with history, the input box, and the trailing hint bar.
    """
    body = "Build anything" if placeholder else draft
    return (
        "     ◆ session_start  [hooks: 2]\n"
        "     ◆ stop  [hooks: 1]\n"
        "\n"
        "  ╭────────────────────────────────────────────────────────╮\n"
        f"  │ ❯ {body}".rstrip() + "                                  │\n"
        "  ╰──────────────────────── Grok 4.5 (high) · always-approve ─╯\n"
        "\n"
        "  Shift+Tab:mode  │  Ctrl+x:shortcuts\n"
    )


def test_grok_empty_box_placeholder_is_not_draft_text():
    """Grok's grey ``Build anything`` hint is chrome, not a typed draft."""
    pane = _grok_pane(placeholder=True)
    assert live_text_box_present(pane) is True
    assert live_text_box_draft_text(pane) == ""
    assert live_text_box_has_draft(pane) is False


def test_grok_placeholder_box_reports_done_not_draft():
    """An idle Grok box showing only its placeholder settles to DONE."""
    now = datetime(2026, 8, 5, 12, 0, 0, tzinfo=timezone.utc)
    phase = resolve_lifecycle_phase(
        alive=True,
        active_turn=True,
        pane_text=_grok_pane(placeholder=True),
        last_activity_at=now - timedelta(hours=3),
        pane_write_at=now - timedelta(hours=3),
        now=now,
    )
    assert phase == PHASE_DONE


def test_placeholder_text_typed_with_more_words_still_counts_as_draft():
    """A placeholder used as a prefix of real typing stays a genuine draft."""
    pane = _grok_pane("Build anything that ships today")
    assert live_text_box_draft_text(pane) == "Build anything that ships today"
    assert live_text_box_has_draft(pane) is True


@pytest.mark.parametrize(
    "hint",
    [
        "Ask Codex to do anything",
        "Ask Codex to do\n  anything",
        "Explain this codebase",
        "Summarize recent commits",
        "Implement {feature}",
        "Find and fix a bug in @filename",
        "Write tests for @filename",
        "Improve documentation in @filename",
        "Run /review on my current changes",
        "Use /skills to list available skills",
    ],
)
def test_codex_composer_placeholders_are_not_draft_text(hint):
    """Codex's rotating dim hints are empty-box chrome after tmux capture."""
    pane = f"─ Worked for 3m ─\n\n› {hint}\n\n  gpt-6-astra high · Context 25% left\n"

    assert live_text_box_present(pane) is True
    assert live_text_box_draft_text(pane) == ""
    decision = resolve_lifecycle_decision(
        alive=True,
        active_turn=False,
        pane_text=pane,
        last_activity_at=_now() - timedelta(minutes=5),
        pane_write_at=_now() - timedelta(minutes=5),
        now=_now(),
    )
    assert decision.phase == PHASE_DONE
    assert decision.reason == "settled-empty-prompt"


@pytest.mark.parametrize(
    ("body", "expected_phase"),
    [
        ("x", PHASE_DRAFT),
        ("", PHASE_DONE),
        (" ", PHASE_DONE),
        ("Ask Codex to do anything", PHASE_DONE),
    ],
)
@pytest.mark.parametrize(
    ("footer", "notice"),
    [
        ("gpt-6.1-sol high · +4 -2", "⚠ 1 update available"),
        ("gpt-6.1-sol high · +4 -2", "⚠ 1 warning · f2 to view"),
        (
            "gpt-6-astra xhigh · Context 34% left · +104 -32 · 100k used",
            " " * 60 + "⚠ 1 warning · f2 to view",
        ),
        (
            "gpt-6-astra xhigh · Context 34% left · +104 -32 · 100k used",
            " " * 60 + "⚠ 2 warnings · f2 to view",
        ),
    ],
)
def test_codex_status_footer_below_composer_keeps_one_character_threshold(
    body, expected_phase, footer, notice
):
    """Full and compact footer warnings must not hide or invent composer text."""
    pane = (
        "• Previous response.\n\n"
        f"› {body}\n\n"
        f"  {footer}\n"
        f"{notice}\n"
    )

    assert live_text_box_present(pane) is True
    has_draft = live_text_box_has_draft(pane)
    assert has_draft is (expected_phase == PHASE_DRAFT)
    assert pane_write_fingerprint(pane) == pane_write_fingerprint(
        pane.replace(f"› {body}\n", "› \n", 1)
    )
    assert resolve_lifecycle_decision(
        alive=True,
        active_turn=False,
        pane_text=pane,
        last_activity_at=_now() - timedelta(minutes=5),
        pane_write_at=_now() - timedelta(minutes=5),
        now=_now(),
    ).phase == expected_phase


@pytest.mark.parametrize(
    ("body", "attention", "spinner", "expected"),
    [
        ("Ask Codex to do anything", False, False, PHASE_DONE),
        ("Ask Codex to do anything", True, False, PHASE_ATTN),
        ("Ask Codex to do anything", True, True, PHASE_RUNNING),
        ("x", False, False, PHASE_DRAFT),
        ("Ask Codex to do anything useful", False, False, PHASE_DRAFT),
        ("Ask Codex to do anything useful", True, False, PHASE_DRAFT),
        ("Ask Codex to do anything useful", False, True, PHASE_RUNNING),
        ("", False, False, PHASE_DONE),
    ],
)
def test_restored_codex_input_preserves_lifecycle_precedence(
    body, attention, spinner, expected
):
    """Cold-start detection separates idle hints, typing, attention and work."""
    pane = "• Previous response.\n\n"
    if spinner:
        pane += "• Working (17s • esc to interrupt)\n\n"
    pane += f"› {body}\n\n  gpt-6-astra high · Context 34% left\n"
    decision = resolve_lifecycle_decision(
        alive=True,
        pane_text=pane,
        attention=attention,
        last_activity_at=None,
        pane_write_at=None,
        now=_now(),
    )
    assert decision.phase == expected
    # Typing/clearing the composer must not create agent-output activity.
    empty_pane = pane.replace(f"› {body}", "› ")
    assert pane_write_fingerprint(pane) == pane_write_fingerprint(empty_pane)


def test_codex_placeholder_prefix_with_real_typing_stays_a_draft():
    """Exact matching must not hide a user extending a suggested prompt."""
    pane = "› Write tests for @filename covering the reload race\n"

    assert live_text_box_draft_text(pane) == (
        "Write tests for @filename covering the reload race"
    )
    assert live_text_box_has_draft(pane) is True


def test_grok_labelled_box_border_is_not_draft_text():
    """Grok's status-labelled bottom border must not read as a typed draft."""
    pane = _grok_pane()
    assert live_text_box_present(pane) is True
    assert live_text_box_draft_text(pane) == ""
    assert live_text_box_has_draft(pane) is False


def test_grok_idle_empty_box_reports_done_not_draft():
    """An idle Grok run with an empty box settles to DONE, not sticky DRAFT."""
    now = datetime(2026, 8, 5, 12, 0, 0, tzinfo=timezone.utc)
    phase = resolve_lifecycle_phase(
        alive=True,
        active_turn=True,
        pane_text=_grok_pane(),
        last_activity_at=now - timedelta(hours=3),
        pane_write_at=now - timedelta(hours=3),
        now=now,
    )
    assert phase == PHASE_DONE


def test_grok_real_draft_still_reports_draft():
    """The border fix must not blind detection to genuinely typed text."""
    pane = _grok_pane("ship the release notes")
    assert live_text_box_draft_text(pane) == "ship the release notes"
    now = datetime(2026, 8, 5, 12, 0, 0, tzinfo=timezone.utc)
    phase = resolve_lifecycle_phase(
        alive=True,
        active_turn=False,
        pane_text=pane,
        last_activity_at=now - timedelta(hours=3),
        pane_write_at=now - timedelta(hours=3),
        now=now,
    )
    assert phase == PHASE_DRAFT


def _claude_pane(body: str = "") -> str:
    """Build a realistic Claude Code pane capture around its live input box.

    Args:
        body: Text rendered after the prompt glyph — either a typed draft or
            one of Claude's grey empty-box hints.

    Returns:
        Pane text with history, the input box, and the trailing shortcut bar.
    """
    rule = "─" * 141
    return (
        "  ⎿  Tip: Use Plan Mode to prepare for a complex request before making"
        " changes. Press shift+tab twice to enable.\n"
        "\n"
        f"{rule}\n"
        f"❯ {body}".rstrip() + "\n"
        f"{rule}\n"
        "  Opus 5 (1M context) · high | 68.2k/1.0M (7%) | +181/-14 | $8.53\n"
        "  ⏵⏵ bypass permissions on (shift+tab to cycle) · ← for agents\n"
    )


@pytest.mark.parametrize(
    "hint",
    [
        'Try "fix lint errors"',
        'Try "fix typecheck errors"',
        'Try "how do I log an error?"',
        'Try "create a util logging.py that..."',
        'Try "how does scripts/agent_phase_resolve.py work?"',
        'Try "refactor scripts/agent_phase_resolve.py"',
        'Try "edit scripts/agent_phase_resolve.py to..."',
        'Try "write a test for scripts/agent_phase_resolve.py"',
        'Try "edit <filepath> to..."',
        "Press up to edit queued messages",
        "Message @reviewer…",
    ],
)
def test_claude_empty_box_hints_are_not_draft_text(hint):
    """Every Claude empty-box hint is chrome; it never survives a keystroke."""
    pane = _claude_pane(hint)
    assert live_text_box_present(pane) is True
    assert live_text_box_draft_text(pane) == ""
    assert live_text_box_has_draft(pane) is False


def test_claude_prompt_suggestion_reports_done_not_draft():
    """An idle Claude box showing only its suggestion settles to DONE."""
    now = datetime(2026, 8, 5, 12, 0, 0, tzinfo=timezone.utc)
    phase = resolve_lifecycle_phase(
        alive=True,
        active_turn=True,
        pane_text=_claude_pane('Try "fix lint errors"'),
        last_activity_at=now - timedelta(hours=3),
        pane_write_at=now - timedelta(hours=3),
        now=now,
    )
    assert phase == PHASE_DONE


def test_wrapped_prompt_suggestion_is_still_chrome():
    """A suggestion that wrapped across two box rows is still not a draft."""
    pane = (
        "╭──────────────────────────────────────────╮\n"
        '│ > Try "write a test for                  │\n'
        '│ scripts/agent_phase_resolve.py"          │\n'
        "╰──────────────────────────────────────────╯\n"
    )
    assert live_text_box_draft_text(pane) == ""


@pytest.mark.parametrize(
    "typed",
    [
        'Try "fix lint errors" please',
        'Try "fix lint errors',
        "Try fix lint errors",
        "refactor scripts/agent_phase_resolve.py",
        "Message @reviewer to look at this",
        "Press up to edit queued messages now",
    ],
)
def test_text_resembling_a_hint_still_counts_as_draft(typed):
    """Near-miss bodies are real typing and must keep reporting DRAFT."""
    pane = _claude_pane(typed)
    assert live_text_box_draft_text(pane) == typed
    assert live_text_box_has_draft(pane) is True


# --- In-flight turn footers (spinner / interrupt hint) -----------------------
#
# Shapes below are transcribed from live ACC panes that the status bar wrongly
# reported as idle while the agents were visibly working.


def _claude_working_pane(spinner_line: str, draft: str = "") -> str:
    """Build a Claude Code pane whose footer carries a spinner line.

    Args:
        spinner_line: Footer line to render under the transcript.
        draft: Optional body typed into the input box.

    Returns:
        Pane text with transcript, spinner footer, input box, and status bar.
    """
    return (
        "● Let me do a fast triage so my recommendation is actually informed.\n"
        "\n"
        "● Running 2 shell commands…\n"
        "  ⎿  $ cd /home/mk/projects/phrase_automation && git log --oneline\n"
        "\n"
        f"{spinner_line}\n"
        "\n"
        "─────────────────────────────────────────────────────────\n"
        f"❯ {draft}".rstrip() + "\n"
        "─────────────────────────────────────────────────────────\n"
        "  Opus 5 (1M context) · medium | 102.4k/1.0M (10%) | $37.78\n"
        "  ⏵⏵ bypass permissions on (shift+tab to cycle) · ← for agents\n"
    )


def _codex_working_pane(footer: str, body: str = "") -> str:
    """Build a Codex-family pane with a footer line and input box body.

    Args:
        footer: Footer line rendered above the input box.
        body: Body rendered after the input box's ``›`` glyph.

    Returns:
        Pane text shaped like a live Codex session capture.
    """
    return (
        "\n"
        "─────────────────────────────────────────────────────────\n"
        "\n"
        "• The endpoint is still actively rate-limited: a direct read now\n"
        "  returns HTTP 429 with Retry-After: 303 seconds.\n"
        "\n"
        f"{footer}\n"
        "\n"
        "\n"
        f"› {body}".rstrip() + "\n"
        "\n"
        "  gpt-6-astra high · Context 28% left · +54 -7 · 1.02M used\n"
    )


def _grok_working_pane(footer: str, draft: str = "") -> str:
    """Build a Grok CLI pane with a footer line and input box body.

    Grok renders its own TUI: the transcript quotes the verb without a spinner
    (``┃  ◆ Thinking…``), the live footer carries the braille spinner and the
    turn's elapsed counter, and the input box closes with the model written into
    its bottom border.

    Args:
        footer: Footer line rendered between the transcript and the input box.
        draft: Text typed after the input box's ``❯`` glyph.

    Returns:
        Pane text shaped like a live Grok session capture.
    """
    return (
        "      Load at 02:40 is not overloaded (73% idle). Next I’ll inspect the\n"
        "      input capture and the audit flood.                        2:46 AM\n"
        "\n"
        "      ◆ Run Capture present-tense lag snapshot: units, ps, top  [hooks: 1]\n"
        "\n"
        "   ┃  ◆ Thinking…\n"
        "   ┃\n"
        "   ┃  The logs paint a clear picture: the lag lines up with the detach.\n"
        "\n"
        f"{footer}\n"
        "\n"
        "   ╭────────────────────────────────────────────────────────────────╮\n"
        f"   │ ❯ {draft}".rstrip() + "                                    │\n"
        "   ╰──────────────────── Grok 4.6 (high) · always-approve ─╯\n"
        "\n"
        "   Shift+Tab:mode  │  Ctrl+c:cancel  │  Ctrl+x:shortcuts\n"
    )


def test_claude_spinner_line_marks_a_turn_in_progress():
    """A gerund-with-ellipsis spinner plus elapsed counter means RUNNING."""
    pane = _claude_working_pane(
        "✻ Lollygagging… (52s · ↓ 1.0k tokens · thinking with medium effort)"
    )
    assert pane_turn_in_progress(pane) is True


def test_claude_finished_turn_summary_is_not_in_progress():
    """``✻ Churned for 14m 28s`` is a completed-turn summary, not a spinner."""
    pane = _claude_working_pane("✻ Churned for 14m 28s")
    assert pane_turn_in_progress(pane) is False


def test_codex_working_footer_marks_a_turn_in_progress():
    """Codex's timed ``esc to interrupt`` hint means a turn is in flight."""
    pane = _codex_working_pane(
        "• Working (17s • esc to interrupt) · 1 background terminal running"
    )
    assert pane_turn_in_progress(pane) is True


def test_codex_waiting_footer_marks_a_turn_in_progress():
    """Waiting on a background terminal is still an in-flight turn."""
    pane = _codex_working_pane(
        "◦ Waiting for background terminal (1m 15s • esc to interrupt)"
    )
    assert pane_turn_in_progress(pane) is True


def test_codex_footer_elapsed_uses_only_the_live_counter():
    """The observed clock accepts hours and ignores transcript prose."""
    pane = _codex_working_pane(
        "◦ Waiting for background terminal (1h 2m 3s • esc to interrupt)"
    )
    assert codex_footer_elapsed_seconds(pane) == 3723
    assert codex_footer_elapsed_seconds("Done in 1h 2m 3s") is None


def test_grok_spinner_footer_marks_a_turn_in_progress():
    """Grok's braille spinner and elapsed counter mean a turn is in flight.

    Regression: Grok prints no ``esc to interrupt`` hint, so its working pane
    matched nothing, settled to DONE behind its empty prompt box, and never
    started a run timer while the agent was demonstrably working.
    """
    pane = _grok_working_pane(
        "     ⠸ Thinking… 15s                          5m5s ⇣79.7k [stop]"
    )
    assert pane_turn_in_progress(pane) is True


def test_grok_footer_reads_every_verb_label_and_counter_shape():
    """The verb, a subagent label, and compact counters all read as busy."""
    for footer in (
        "     ⠋ Responding… 0.4s                       5m47s ⇣103k [stop]",
        "     ⠧ Running tool… 1m 4s                    6m12s ⇣103k [stop]",
        "     ⠦ Subagent (goal plan writer): Thinking… 2m41s  2m41s ⇣1.48k [stop]",
    ):
        assert pane_turn_in_progress(_grok_working_pane(footer)) is True


def test_grok_transcript_verb_without_a_counter_is_not_in_progress():
    """The transcript's own ``◆ Thinking…`` echo must not fake a live turn."""
    pane = _grok_working_pane("   ┃  ◆ Thinking…")
    assert pane_turn_in_progress(pane) is False


def test_an_idle_grok_pane_is_not_in_progress():
    """A finished Grok turn leaves the shortcuts bar and an empty prompt."""
    pane = _grok_working_pane("      ◆ Done in 4m 12s")
    assert pane_turn_in_progress(pane) is False


def test_a_working_grok_terminal_publishes_a_running_run_clock(monkeypatch, tmp_path):
    """End to end: the Grok terminal an untracked harness left unlinked ticks."""
    now = _now()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    registry = [
        {
            "id": "sess-grok",
            "kind": "grok",
            "tmux_name": "acc-grok-live",
            "created_at": (now - timedelta(days=3)).isoformat(),
            "launch_env": {"PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-grok"},
        }
    ]
    pane = _grok_working_pane(
        "     ⠸ Thinking… 15s                          5m5s ⇣79.7k [stop]"
    )
    history = WorkHistory.load(state_dir=tmp_path)

    entries = build_agent_status_entries(
        {"agents": {}},
        registry,
        now=now,
        capture_pane=lambda _name: pane,
        tmux_has_session=lambda name: name == "acc-grok-live",
        activity_state={},
        work_history=history,
    )

    assert entries[0].phase == PHASE_RUNNING
    assert entries[0].phase_reason == "in-flight-footer"
    # The monitor's own observation starts the clock: no turn hook wrote one.
    assert entries[0].run_started_at == now
    row = build_status_snapshot(entries, now=now)["entries"][0]
    assert row["run_active"] is True


def test_codex_goal_store_marks_only_active_matching_thread(tmp_path):
    """Codex goal state comes from the selected account and exact thread."""
    import sqlite3

    from agent_status_publisher import codex_thread_has_active_goal

    home = tmp_path / "account"
    home.mkdir()
    with sqlite3.connect(home / "goals_1.sqlite") as db:
        db.execute("CREATE TABLE thread_goals (thread_id TEXT PRIMARY KEY, status TEXT)")
        db.executemany("INSERT INTO thread_goals VALUES (?, ?)", [
            ("active-thread", "active"), ("paused-thread", "paused"),
            ("complete-thread", "complete"),
        ])
    registry = {"kind": "codex", "runtime_session_id": "active-thread",
                "launch_env": {"CODEX_HOME": str(home)}}
    assert codex_thread_has_active_goal(registry) is True
    registry["runtime_session_id"] = "paused-thread"
    assert codex_thread_has_active_goal(registry) is False
    registry["runtime_session_id"] = "complete-thread"
    assert codex_thread_has_active_goal(registry) is False
    registry["runtime_session_id"] = "unknown-thread"
    assert codex_thread_has_active_goal(registry) is False
    registry["launch_env"]["CODEX_HOME"] = str(tmp_path / "other")
    assert codex_thread_has_active_goal(registry) is False


def test_codex_goal_state_reaches_published_run(tmp_path):
    """The exact account goal reaches ACC's published terminal row."""
    import sqlite3

    home = tmp_path / "account"
    home.mkdir()
    with sqlite3.connect(home / "goals_1.sqlite") as db:
        db.execute("CREATE TABLE thread_goals (thread_id TEXT PRIMARY KEY, status TEXT)")
        db.execute("INSERT INTO thread_goals VALUES (?, ?)", ("thread-1", "active"))
    now = _now()
    registry = [{"id": "session-1", "kind": "codex",
                 "tmux_name": "acc-codex-goal", "runtime_session_id": "thread-1",
                 "launch_env": {"CODEX_HOME": str(home)}}]
    entries = build_agent_status_entries(
        {"agents": {}}, registry, now=now,
        capture_pane=lambda _: _codex_working_pane("Working (21s • esc to interrupt)"),
        tmux_has_session=lambda _: True,
        tmux_session_starts=lambda: {},
        activity_state={},
    )
    row = entries[0].as_dict(now=now)
    assert row["goal_active"] is True


def test_the_goal_status_line_marks_a_run_as_goal_driven():
    """Claude's armed ``/goal`` hook paints its own right-aligned status line."""
    pane = _claude_working_pane(
        "✻ Harmonizing… (2m 33s · ↓ 8.0k tokens)"
    ) + "                                      ◎ /goal active (19m)\n"
    assert pane_has_active_goal(pane) is True


def test_prose_mentioning_a_goal_is_not_a_goal_driven_run():
    """Only the rendered status line counts; transcript chatter never does."""
    pane = _claude_working_pane(
        "● Reminder: run /goal active work through the ledger first."
    )
    assert pane_has_active_goal(pane) is False
    assert pane_has_active_goal("") is False


def test_a_goal_driven_terminal_publishes_the_goal_flag(monkeypatch, tmp_path):
    """End to end: the published row tells consumers to paint the timer purple."""
    now = _now()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    registry = [
        {
            "id": "sess-goal",
            "kind": "claude",
            "tmux_name": "acc-claude-goal",
            "created_at": (now - timedelta(minutes=30)).isoformat(),
        }
    ]
    pane = _claude_working_pane(
        "✻ Harmonizing… (2m 33s · ↓ 8.0k tokens)"
    ) + "                                      ◎ /goal active (19m)\n"

    entries = build_agent_status_entries(
        {"agents": {}},
        registry,
        now=now,
        capture_pane=lambda _name: pane,
        tmux_has_session=lambda name: name == "acc-claude-goal",
        activity_state={},
        work_history=WorkHistory.load(state_dir=tmp_path),
    )

    assert entries[0].goal_active is True
    row = build_status_snapshot(entries, now=now)["entries"][0]
    assert row["run_active"] is True
    assert row["goal_active"] is True
    assert activity_ages_for_entries([row])["acc-claude-goal"].rgb == GOAL_TIMER_RGB


def test_a_terminal_without_a_goal_publishes_the_plain_yellow_timer():
    """The purple must stay opt-in: an ordinary run keeps RUNNING yellow."""
    now = _now()
    entries = [
        AgentStatusEntry(
            key="k",
            phase=PHASE_RUNNING,
            last_activity_at=now,
            tmux_name="acc-claude-plain",
            run_started_at=now,
        )
    ]

    row = build_status_snapshot(entries, now=now)["entries"][0]

    assert row["goal_active"] is False
    assert activity_ages_for_entries([row])["acc-claude-plain"].rgb == RUN_TIMER_RGB


def test_a_vibe_goal_mode_launch_publishes_an_active_goal(tmp_path):
    """Vibe has no native goal store; its ``Goal:`` launch prompt is the goal.

    Parameters: tmp_path - isolated ACC state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    now = _now()
    registry = [
        {
            "id": "sess-vibe-goal",
            "kind": "vibe",
            "tmux_name": "acc-vibe-goal",
            "created_at": (now - timedelta(minutes=30)).isoformat(),
            "copy_prompt": "Goal: fix tests",
        }
    ]
    pane = _claude_working_pane("✻ Harmonizing… (2m 33s · ↓ 8.0k tokens)")

    entries = build_agent_status_entries(
        {"agents": {}},
        registry,
        now=now,
        capture_pane=lambda _name: pane,
        tmux_has_session=lambda name: name == "acc-vibe-goal",
        activity_state={},
        work_history=WorkHistory.load(state_dir=tmp_path),
    )

    assert entries[0].goal_active is True
    row = build_status_snapshot(entries, now=now)["entries"][0]
    assert row["run_active"] is True
    assert row["goal_active"] is True
    assert activity_ages_for_entries([row])["acc-vibe-goal"].rgb == GOAL_TIMER_RGB
    print(None)


def test_a_vibe_launch_without_goal_mode_keeps_the_yellow_timer(tmp_path):
    """Only a ``Goal:`` prompt drives a vibe session; plain launches stay yellow.

    Parameters: tmp_path - isolated ACC state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    now = _now()
    registry = [
        {
            "id": "sess-vibe-plain",
            "kind": "vibe",
            "tmux_name": "acc-vibe-plain",
            "created_at": (now - timedelta(minutes=30)).isoformat(),
            "copy_prompt": "fix tests",
        }
    ]
    pane = _claude_working_pane("✻ Harmonizing… (2m 33s · ↓ 8.0k tokens)")

    entries = build_agent_status_entries(
        {"agents": {}},
        registry,
        now=now,
        capture_pane=lambda _name: pane,
        tmux_has_session=lambda name: name == "acc-vibe-plain",
        activity_state={},
        work_history=WorkHistory.load(state_dir=tmp_path),
    )

    assert entries[0].goal_active is False
    row = build_status_snapshot(entries, now=now)["entries"][0]
    assert row["goal_active"] is False
    assert activity_ages_for_entries([row])["acc-vibe-plain"].rgb == RUN_TIMER_RGB
    print(None)


def test_prose_mentioning_the_interrupt_key_is_not_in_progress():
    """Transcript prose quoting the hint must not fake a running turn."""
    pane = _codex_working_pane(
        "• The docs say to press esc to interrupt a long run."
    )
    assert pane_turn_in_progress(pane) is False


def test_spinner_high_in_scrollback_is_not_in_progress():
    """Only the live footer counts; old spinners scrolled up do not."""
    pane = (
        "✻ Lollygagging… (52s · ↓ 1.0k tokens)\n"
        + "● replayed transcript line\n" * 20
        + "❯ \n"
    )
    assert pane_turn_in_progress(pane) is False


def test_quiet_claude_spinner_pane_stays_running():
    """A thinking agent with no meaningful pane writes must not read DONE."""
    now = _now()
    phase = resolve_lifecycle_phase(
        alive=True,
        active_turn=True,
        pane_text=_claude_working_pane(
            "✻ Harmonizing… (2m 33s · ↓ 8.0k tokens)"
        ),
        last_activity_at=now - timedelta(minutes=9),
        pane_write_at=now - timedelta(minutes=9),
        now=now,
    )
    assert phase == PHASE_RUNNING


def test_working_codex_pane_with_placeholder_stays_running():
    """An untouched hint in the box must not mask a working Codex run."""
    now = _now()
    phase = resolve_lifecycle_phase(
        alive=True,
        active_turn=True,
        pane_text=_codex_working_pane(
            "• Working (2m 17s • esc to interrupt)",
            body="Write tests for @filename",
        ),
        last_activity_at=now - timedelta(minutes=4),
        pane_write_at=now - timedelta(minutes=4),
        now=now,
    )
    assert phase == PHASE_RUNNING


def test_finished_claude_pane_with_draft_still_reports_draft():
    """After the active turn ends, typed text can show as a draft."""
    now = _now()
    phase = resolve_lifecycle_phase(
        alive=True,
        active_turn=False,
        pane_text=_claude_working_pane(
            "✻ Churned for 14m 28s",
            draft="yes, add the filter and --json to acc help env",
        ),
        last_activity_at=now - timedelta(minutes=6),
        pane_write_at=now - timedelta(minutes=6),
        now=now,
    )
    assert phase == PHASE_DRAFT


def test_published_row_carries_the_chatgpt_account_it_was_launched_on(monkeypatch):
    """Consumers need ACC_CODEX_INSTANCE to read the right account's limits."""
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    registry = [
        {
            "id": "sess-ca2",
            "kind": "codex",
            "tmux_name": "acc-codex-ca2",
            "launch_env": {
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-ca2",
                "ACC_CODEX_INSTANCE": "2",
                "CODEX_HOME": "/home/mk/.codex-account-2",
            },
        },
        {
            "id": "sess-default",
            "kind": "codex",
            "tmux_name": "acc-codex-default",
            "launch_env": {
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-default",
            },
        },
    ]
    panes = {"acc-codex-ca2": "› \n", "acc-codex-default": "› \n"}
    monkeypatch.setattr(publisher, "selected_instance_id", lambda: 2)
    entries = build_agent_status_entries(
        {},
        registry,
        now=now,
        capture_pane=lambda name: panes.get(name, ""),
        tmux_has_session=lambda name: name in panes,
        activity_state={},
    )
    by_note = {e.note_id: e for e in entries}
    assert by_note["note-ca2"].codex_instance == "2"
    assert by_note["note-ca2"].as_dict()["codex_instance"] == "2"
    # An unpinned launch follows the same persisted account as bare ``ca``.
    assert by_note["note-default"].codex_instance == "2"
    assert by_note["note-default"].as_dict()["codex_instance"] == "2"


def test_published_unpinned_codex_row_defaults_to_primary_account(monkeypatch):
    """A primary-only setup still publishes the CX1 identity."""
    now = _now()
    registry = [
        {
            "id": "sess-primary",
            "kind": "codex",
            "tmux_name": "acc-codex-primary",
            "launch_env": {
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-primary",
            },
        }
    ]
    monkeypatch.setattr(publisher, "selected_instance_id", lambda: 1)

    entries = build_agent_status_entries(
        {},
        registry,
        now=now,
        capture_pane=lambda _name: "› \n",
        tmux_has_session=lambda _name: True,
        activity_state={},
    )

    assert len(entries) == 1
    assert entries[0].codex_instance == "1"
    assert entries[0].as_dict()["codex_instance"] == "1"


def test_published_direct_codex_row_carries_the_chatgpt_account_it_was_launched_on():
    """Direct Codex wrapper registrations publish their explicit CX account."""
    now = _now()
    state = {
        "agents": {
            "direct-ca2": {
                "token": "direct-ca2",
                "kind": "codex",
                "active_turn": False,
                "started_at": (now - timedelta(minutes=1)).isoformat(),
                "phrase_automation_note_id": "note-direct-ca2",
                "codex_instance": "2",
            }
        }
    }

    entries = build_agent_status_entries(
        state,
        [],
        now=now,
        capture_pane=lambda _name: "",
        tmux_has_session=lambda _name: False,
        activity_state={},
    )

    assert len(entries) == 1
    assert entries[0].codex_instance == "2"
    assert entries[0].as_dict()["codex_instance"] == "2"


def test_published_direct_unpinned_codex_row_follows_selected_account(monkeypatch):
    """Legacy direct rows follow the latest account selected by ``caN``."""
    now = _now()
    state = {
        "agents": {
            "direct-default": {
                "token": "direct-default",
                "kind": "codex",
                "active_turn": False,
                "started_at": (now - timedelta(minutes=1)).isoformat(),
                "phrase_automation_note_id": "note-direct-default",
            }
        }
    }
    monkeypatch.setattr(publisher, "selected_instance_id", lambda: 2)

    entries = build_agent_status_entries(
        state,
        [],
        now=now,
        capture_pane=lambda _name: "",
        tmux_has_session=lambda _name: False,
        activity_state={},
    )

    assert len(entries) == 1
    assert entries[0].codex_instance == "2"
    assert entries[0].as_dict()["codex_instance"] == "2"


def test_instance_rows_carry_the_grey_last_activity_age():
    """Published instance data ships the same ``N ago`` token the notes app shows."""
    activity = _now() - timedelta(minutes=5)
    entry = AgentStatusEntry(
        key="session-9",
        phase=PHASE_RUNNING,
        last_activity_at=activity,
        tmux_name="acc-codex-nine",
        note_id="note-9",
    )

    row = entry.as_dict(now=_now())

    assert row["last_activity_at"] == activity.isoformat()
    assert row["last_activity_ago"] == "5m ago"


def test_snapshot_ages_are_rendered_against_the_snapshot_clock():
    """Every row's age is measured from the tick's own reference time."""
    entry = AgentStatusEntry(
        key="session-9",
        phase=PHASE_DONE,
        last_activity_at=_now() - timedelta(hours=3),
        tmux_name="acc-codex-nine",
        note_id="note-9",
    )

    snapshot = build_status_snapshot([entry], now=_now())

    assert snapshot["entries"][0]["last_activity_ago"] == "3h ago"
    assert snapshot["by_note_id"]["note-9"]["last_activity_ago"] == "3h ago"


def test_outline_publisher_sends_activity_ages_to_the_top_right_label(monkeypatch):
    """The grey ``N ago`` label rides the same outline sync as the CX banner."""
    monkeypatch.setattr(
        publisher, "terminal_banners_for_entries", lambda _entries: {}
    )
    syncer = MagicMock()
    syncer.sync.return_value = {}
    entry = AgentStatusEntry(
        key="session-2",
        phase=PHASE_RUNNING,
        last_activity_at=_now() - timedelta(minutes=2),
        kind="codex",
        tmux_name="acc-codex-two",
        note_id="note-2",
    )

    apply_outlines_from_entries([entry], outline_sync=syncer)

    ages = syncer.sync.call_args.kwargs["activity_ages"]
    assert set(ages) == {"note-2"}
    assert ages["note-2"].text(_now().timestamp()) == "2m ago"


def test_outline_publisher_survives_an_activity_age_failure(monkeypatch):
    """A broken age source must never cost the terminal its outline."""
    monkeypatch.setattr(
        publisher, "terminal_banners_for_entries", lambda _entries: {}
    )

    def _boom(_rows):
        raise RuntimeError("no ages")

    monkeypatch.setattr(publisher, "activity_ages_for_entries", _boom)
    syncer = MagicMock()
    syncer.sync.return_value = {"note-2": "fingerprint"}
    entry = AgentStatusEntry(
        key="session-2",
        phase=PHASE_RUNNING,
        last_activity_at=_now(),
        tmux_name="acc-codex-two",
        note_id="note-2",
    )

    assert apply_outlines_from_entries([entry], outline_sync=syncer) == {
        "note-2": "fingerprint"
    }
    assert syncer.sync.call_args.kwargs["activity_ages"] == {}


def test_instance_rows_carry_the_worktree_file_change_instant(monkeypatch):
    """Instance data records when the session's files last changed."""
    changed = _now() - timedelta(minutes=45)
    monkeypatch.setattr(
        publisher,
        "newest_change_epochs",
        lambda paths: {"/repo/wt": int(changed.timestamp())},
    )
    entry = AgentStatusEntry(
        key="session-3",
        phase=PHASE_RUNNING,
        last_activity_at=_now(),
        tmux_name="acc-codex-three",
        note_id="note-3",
        project_path="/repo/wt",
    )

    snapshot = build_status_snapshot([entry], now=_now())
    row = snapshot["entries"][0]

    assert row["project_path"] == "/repo/wt"
    assert row["last_change_at"] == changed.isoformat()
    assert row["last_change_ago"] == "45m ago"
    # The terminal-activity age stays published beside it, unchanged.
    assert row["last_activity_ago"] == "0s ago"


def test_rows_without_a_worktree_report_no_change_instant(monkeypatch):
    """An unprobeable session leaves the change fields empty, not guessed."""
    monkeypatch.setattr(publisher, "newest_change_epochs", lambda paths: {})
    entry = AgentStatusEntry(
        key="session-3",
        phase=PHASE_DONE,
        last_activity_at=_now(),
        tmux_name="acc-codex-three",
    )

    row = build_status_snapshot([entry], now=_now())["entries"][0]

    assert row["last_change_at"] == ""
    assert row["last_change_ago"] == ""


def test_snapshot_survives_a_failing_worktree_probe(monkeypatch):
    """A broken probe must not stop lifecycle publishing."""

    def _boom(_paths):
        raise RuntimeError("git exploded")

    monkeypatch.setattr(publisher, "newest_change_epochs", _boom)
    entry = AgentStatusEntry(
        key="session-3",
        phase=PHASE_DONE,
        last_activity_at=_now(),
        tmux_name="acc-codex-three",
    )

    row = build_status_snapshot([entry], now=_now())["entries"][0]

    assert row["phase"] == PHASE_DONE
    assert "last_change_at" not in row


def test_outline_age_label_uses_the_worktree_change_time(monkeypatch):
    """The terminal label ages by file changes, not by terminal activity."""
    changed = _now() - timedelta(hours=2)
    monkeypatch.setattr(
        publisher, "terminal_banners_for_entries", lambda _entries: {}
    )
    monkeypatch.setattr(
        publisher,
        "newest_change_epochs",
        lambda paths: {"/repo/wt": int(changed.timestamp())},
    )
    syncer = MagicMock()
    syncer.sync.return_value = {}
    entry = AgentStatusEntry(
        key="session-3",
        phase=PHASE_RUNNING,
        last_activity_at=_now(),
        tmux_name="acc-codex-three",
        note_id="note-3",
        project_path="/repo/wt",
    )

    apply_outlines_from_entries([entry], outline_sync=syncer)

    ages = syncer.sync.call_args.kwargs["activity_ages"]
    assert ages["note-3"].text(_now().timestamp()) == "2h ago"


def test_live_entries_learn_their_worktree_from_the_registry():
    """The published path is the session's worktree, so the probe reads the right tree."""
    registry = [
        {
            "tmux_name": "acc-codex-four",
            "kind": "codex",
            "id": "session-4",
            "project_path": "/home/mk/projects/.worktrees/repo-wt-feat-x",
        }
    ]

    entries = build_agent_status_entries(
        {"agents": {}},
        registry,
        now=_now(),
        capture_pane=lambda _name: "",
        tmux_has_session=lambda _name: True,
    )

    assert [e.project_path for e in entries] == [
        "/home/mk/projects/.worktrees/repo-wt-feat-x"
    ]
    assert [e.worktree_path for e in entries] == [
        "/home/mk/projects/.worktrees/repo-wt-feat-x"
    ]


def test_live_entries_resolve_tool_worktree_separately_from_launch_checkout(
    monkeypatch,
):
    """A CLI status row uses transcript worktree evidence for lag probes."""
    calls = []

    def resolve(kind, session_id, project_path, codex_home):
        calls.append((kind, session_id, project_path, codex_home))
        return "/repo/.worktrees/task"

    monkeypatch.setattr(publisher, "latest_worktree_for_kind", resolve)
    registry = [{
        "id": "session-5",
        "kind": "codex",
        "tmux_name": "acc-codex-five",
        "project_path": "/repo",
        "runtime_session_id": "thread-5",
        "launch_env": {"CODEX_HOME": "/codex-account-2"},
    }]

    entries = build_agent_status_entries(
        {"agents": {}}, registry, now=_now(), capture_pane=lambda _name: "",
        tmux_has_session=lambda _name: True, tmux_session_starts=lambda: {},
    )

    assert calls == [("codex", "thread-5", "/repo", "/codex-account-2")]
    assert entries[0].project_path == "/repo"
    assert entries[0].worktree_path == "/repo/.worktrees/task"
    assert entries[0].as_dict(now=_now())["worktree_path"] == "/repo/.worktrees/task"


def test_live_entries_resolve_antigravity_tool_worktree(tmp_path, monkeypatch):
    """Antigravity status rows resolve linked worktrees via latest_worktree_for_kind.

    Parameters: tmp_path - isolated empty Antigravity home; monkeypatch - pytest monkeypatch fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("ANTIGRAVITY_HOME", str(tmp_path / "empty-ag-home"))
    calls = []

    def resolve(kind, session_id, project_path, codex_home):
        """Record resolver arguments and return a fake linked worktree path.

        Parameters: kind - agent kind; session_id - runtime session id;
            project_path - launch checkout; codex_home - provider home override.
        Returns: fake linked worktree path.
        """
        print(f"kind={kind} session_id={session_id} project_path={project_path} codex_home={codex_home}")
        calls.append((kind, session_id, project_path, codex_home))
        result = "/repo/.worktrees/ag-task"
        print(result)
        return result

    monkeypatch.setattr(publisher, "latest_worktree_for_kind", resolve)
    registry = [{
        "id": "session-ag-1",
        "kind": "antigravity",
        "tmux_name": "acc-antigravity-one",
        "project_path": "/repo",
        "runtime_session_id": "4370679c-7dfc-4aee-a9bf-991b90862e28",
        "launch_env": {},
    }]

    entries = build_agent_status_entries(
        {"agents": {}}, registry, now=_now(), capture_pane=lambda _name: "",
        tmux_has_session=lambda _name: True, tmux_session_starts=lambda: {},
    )

    assert calls == [("antigravity", "4370679c-7dfc-4aee-a9bf-991b90862e28", "/repo", "")]
    assert entries[0].project_path == "/repo"
    assert entries[0].worktree_path == "/repo/.worktrees/ag-task"
    assert entries[0].as_dict(now=_now())["worktree_path"] == "/repo/.worktrees/ag-task"
    print(None)


def test_session_worktree_resolution_failure_falls_back_and_logs(monkeypatch):
    """A transcript probe failure leaves status publishing on the launch path."""
    warnings = []

    def fail(*_args):
        raise OSError("transcript unavailable")

    monkeypatch.setattr(publisher, "latest_worktree_for_kind", fail)
    monkeypatch.setattr(
        publisher.logger, "warning", lambda *args: warnings.append(args)
    )

    assert publisher._worktree_path_for(
        {
            "kind": "codex",
            "project_path": "/repo",
            "runtime_session_id": "thread-5",
        },
        None,
    ) == "/repo"
    assert warnings and "session worktree resolution failed" in warnings[0][0]


def test_status_publisher_import_dependencies_are_installed():
    """The publisher's local session-worktree import reaches installed runtime."""
    install_source = (
        Path(__file__).resolve().parents[1] / "scripts" / "install_standalone.sh"
    ).read_text(encoding="utf-8")

    for module in ("session_worktree", "agent_status_publisher"):
        assert (
            f'"$SCRIPT_DIR/scripts/{module}.py" "$bin_dir/{module}.py"'
            in install_source
        )


def test_published_rows_carry_the_live_run_start(monkeypatch, tmp_path):
    """Consumers read one published run clock instead of resolving their own."""
    now = _now()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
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
                "CODEX_AGENT_FEATURE_KEY": "fk-live",
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-live",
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


def test_codex_timer_follows_hooks_through_pane_phase_changes(tmp_path):
    """A Codex spinner cannot reset or resurrect a turn's hook-owned clock."""
    now = _now()
    started = now - timedelta(minutes=8)
    agent = {
        "token": "codex-run",
        "kind": "codex",
        "feature_key": "codex-feature",
        "active_turn": True,
        "active_started_at": started.isoformat(),
    }
    state = {"agents": {"codex-run": agent}}
    registry = [{
        "id": "codex-session",
        "kind": "codex",
        "tmux_name": "acc-codex-run",
        "launch_env": {"CODEX_AGENT_FEATURE_KEY": "codex-feature"},
    }]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    quiet_pane = "Earlier output\n› drafted follow-up\n"

    def entries(at, pane):
        return build_agent_status_entries(
            state, registry, now=at, capture_pane=lambda _: pane,
            tmux_has_session=lambda _: True, work_history=history,
            activity_state={}, tmux_session_starts=lambda: {},
        )

    first = entries(now, quiet_pane)[0]
    assert first.phase == PHASE_RUNNING
    assert first.run_started_at == started
    assert history.get("acc-codex-run").working_since == started

    agent["active_turn"] = False
    agent["active_completed_at"] = (now + timedelta(seconds=30)).isoformat()
    finished = entries(now + timedelta(seconds=30), "• Working (30s · esc to interrupt)\n› \n")[0]
    assert finished.run_started_at is None
    assert history.get("acc-codex-run").working_since is None


def test_codex_footer_progress_restores_terminal_and_summary_clocks(tmp_path):
    """A progressing footer times a run after a confirmed start with a missing timestamp.

    Parameters: tmp_path - isolated test directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from acc_model_status_bar import build_model_status_payload, format_agent_phase_label

    now = _now()
    tracked = {
        "token": "codex-run", "kind": "codex", "feature_key": "fk",
        "active_turn": True, "active_started_at": "",
    }
    scan = {"token": "scan-run", "kind": "codex", "feature_key": "fk", "discovered": True}
    state = {"agents": {"codex-run": tracked, "scan-run": scan}}
    registry = [{
        "id": "session", "kind": "codex", "tmux_name": "acc-codex-run",
        "launch_env": {"CODEX_AGENT_FEATURE_KEY": "fk", "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-run"},
    }]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    activity_state = {}

    def sample(at, seconds):
        """Check the public task clock behavior.

        Parameters: at - UTC observation time; seconds - footer elapsed seconds.
        Returns: public status result.
        """
        print(f"at={at} seconds={seconds}")
        entries = build_agent_status_entries(
            state, registry, now=at,
            capture_pane=lambda _: f"• Working ({seconds}s • esc to interrupt)\n› \n",
            tmux_has_session=lambda _: True, work_history=history,
            activity_state=activity_state, tmux_session_starts=lambda: {},
        )
        result = entries[0]
        print(result)
        return result

    first = sample(now, 17)
    assert first.key == "codex-run"
    assert first.run_started_at == now

    second_at = now + timedelta(seconds=6)
    second = sample(second_at, 23)
    assert second.run_started_at == now - timedelta(seconds=17)
    row = build_status_snapshot([second], now=second_at)["entries"][0]
    assert activity_ages_for_entries([row])["note-run"].text(second_at.timestamp()) == "0:23"
    payload = build_model_status_payload([row], registry, now=second_at)
    agent = payload["providers"][0]["agents"][0]
    assert format_agent_phase_label(agent, now=second_at) == "0:23"

    # The monitor can sample twice inside one footer-clock second. Keep the
    # proven run start stable until that counter has had time to advance again.
    third_at = second_at + timedelta(milliseconds=500)
    third = sample(third_at, 23)
    assert third.run_started_at == second.run_started_at
    assert activity_ages_for_entries([third.as_dict(now=third_at)])["note-run"].text(
        third_at.timestamp()
    ) == "0:23"

    frozen = sample(second_at + timedelta(seconds=16), 23)
    assert frozen.run_started_at == second.run_started_at
    print(None)


def test_codex_resumed_turn_without_start_hook_uses_its_working_counter(tmp_path):
    """A resumed turn replaces its provisional clock with the advancing counter.

    Parameters: tmp_path - isolated test directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from acc_model_status_bar import build_model_status_payload, format_agent_phase_label

    now = _now()
    state = {"agents": {"codex-run": {
        "token": "codex-run", "kind": "codex", "feature_key": "fk",
        "active_turn": True, "active_started_at": "",
        # The rate-limit stop was recorded, but the resumed console counter
        # continues from the same turn and predates that stop timestamp.
        "active_completed_at": (now - timedelta(seconds=10)).isoformat(),
    }}}
    registry = [{
        "id": "session", "kind": "codex", "tmux_name": "acc-codex-run",
        "launch_env": {"CODEX_AGENT_FEATURE_KEY": "fk"},
    }]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    activity_state = {}

    def sample(at, seconds):
        """Check the public task clock behavior.

        Parameters: at - UTC observation time; seconds - footer elapsed seconds.
        Returns: public status result.
        """
        print(f"at={at} seconds={seconds}")
        result = build_agent_status_entries(
            state, registry, now=at,
            capture_pane=lambda _: f"• Working ({seconds}s • esc to interrupt)\n› \n",
            tmux_has_session=lambda _: True, work_history=history,
            activity_state=activity_state, tmux_session_starts=lambda: {},
        )[0]
        print(result)
        return result

    assert sample(now, 17).run_started_at == now
    second_at = now + timedelta(seconds=6)
    resumed = sample(second_at, 23)
    assert resumed.phase == PHASE_RUNNING
    assert resumed.run_started_at == now - timedelta(seconds=17)
    row = build_status_snapshot([resumed], now=second_at)["entries"][0]
    payload = build_model_status_payload([row], registry, now=second_at)
    assert format_agent_phase_label(payload["providers"][0]["agents"][0], now=second_at) == "0:23"
    print(None)


def test_codex_finished_turn_does_not_restart_from_stale_footer(tmp_path):
    """Keep a completed turn idle through arbitrarily old spinner frames.

    Parameters: tmp_path - isolated work-history directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    now = _now()
    completed = now - timedelta(seconds=6)
    state = {"agents": {"codex-run": {
        "token": "codex-run", "kind": "codex", "feature_key": "fk",
        "active_turn": False, "active_started_at": (now - timedelta(seconds=36)).isoformat(),
        "active_completed_at": completed.isoformat(),
    }}}
    registry = [{
        "id": "session", "kind": "codex", "tmux_name": "acc-codex-run",
        "launch_env": {"CODEX_AGENT_FEATURE_KEY": "fk"},
    }]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    activity_state = {}
    for at in (now, now + timedelta(seconds=6), now + timedelta(seconds=90)):
        entry = build_agent_status_entries(
            state, registry, now=at,
            capture_pane=lambda _: "• Working (30s • esc to interrupt)\n› \n",
            tmux_has_session=lambda _: True, work_history=history,
            activity_state=activity_state, tmux_session_starts=lambda: {},
        )[0]
        assert entry.phase == PHASE_DONE
        assert entry.run_started_at is None
    print(None)


def test_rate_limit_stops_the_timer_before_the_hook_finalizes(tmp_path):
    """A blocked account stops ticking even if Codex still paints a spinner.

    Parameters: tmp_path - injected test input.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    now = _now()
    started = now - timedelta(minutes=5)
    agent = {
        "token": "codex-run", "kind": "codex", "feature_key": "fk",
        "codex_instance": "2", "active_turn": True,
        "active_started_at": started.isoformat(),
    }
    registry = [{
        "id": "session", "kind": "codex", "tmux_name": "acc-codex-run",
        "launch_env": {"CODEX_AGENT_FEATURE_KEY": "fk", "ACC_CODEX_INSTANCE": "2"},
    }]
    status = {"clis": {"codex": {"enabled": True, "instances": [
        {"id": 2, "selected": True, "windows": [{
            "label": "week", "used_percent": 100.0,
            "resets_at": now.timestamp() + 3600,
        }]},
    ]}}}
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    history.observe("acc-codex-run", working=True, turn_started_at=started, now=started)

    row = build_agent_status_entries(
        {"agents": {"codex-run": agent}}, registry, now=now,
        capture_pane=lambda _: "• Working (5m · esc to interrupt)\n› \n",
        tmux_has_session=lambda _: True, work_history=history,
        activity_state={}, tmux_session_starts=lambda: {},
        rate_limit_status=status,
    )[0]

    assert row.phase == "RATE"
    assert row.phase_reason == "rate-limit-poller"
    assert row.run_started_at is None
    assert build_status_snapshot([row], now=now)["entries"][0]["run_active"] is False
    assert history.get("acc-codex-run").working_since is None
    print(None)


def test_rate_limit_poller_preserves_a_typed_console_draft():
    """A live unsent prompt stays visible when the account is rate-limited."""
    now = _now()
    registry = [{
        "id": "session",
        "kind": "codex",
        "tmux_name": "acc-codex-draft",
        "launch_env": {"ACC_CODEX_INSTANCE": "2"},
    }]
    status = {"clis": {"codex": {"enabled": True, "instances": [
        {"id": 2, "selected": True, "windows": [{
            "label": "week", "used_percent": 100.0,
            "resets_at": now.timestamp() + 3600,
        }]},
    ]}}}

    row = build_agent_status_entries(
        {"agents": {}}, registry, now=now,
        capture_pane=lambda _: "› continue the system lag investigation\n",
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status=status, activity_state={},
    )[0]

    assert (row.phase, row.phase_reason) == (PHASE_DRAFT, "typed-draft")
    assert row.run_started_at is None


@pytest.mark.parametrize(
    ("composer_line", "expected_phase"),
    [
        ("› Ask Codex to do anything", "RATE"),
        ("› x", PHASE_DRAFT),
        ("›  ", "RATE"),
    ],
)
def test_rate_limited_draft_starts_after_one_nonspace_character(
    composer_line, expected_phase
):
    """One real typed character activates DRAFT; empty composer chrome does not.

    Parameters: composer_line - injected test input; expected_phase - injected test input.
    Returns: None.
    """
    print(f"composer_line={composer_line} expected_phase={expected_phase}")
    now = _now()
    registry = [{
        "id": "session",
        "kind": "codex",
        "tmux_name": "acc-codex-draft",
        "launch_env": {"ACC_CODEX_INSTANCE": "2"},
    }]
    status = {"clis": {"codex": {"enabled": True, "instances": [
        {"id": 2, "selected": True, "windows": [{
            "label": "week", "used_percent": 100.0,
            "resets_at": now.timestamp() + 3600,
        }]},
    ]}}}

    row = build_agent_status_entries(
        {"agents": {}}, registry, now=now,
        capture_pane=lambda _: f"{composer_line}\n",
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status=status, activity_state={},
    )[0]

    assert row.phase == expected_phase
    assert row.phase_reason == (
        "typed-draft" if expected_phase == PHASE_DRAFT else "rate-limit-poller"
    )
    print(None)


def test_draft_status_stays_on_its_console_among_same_workspace_windows(monkeypatch):
    """Only the System Lag console with typed text gets the DRAFT outline.

    Parameters: monkeypatch - injected test input.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    now = _now()
    workspace = "/workspace/installation_scripts"
    names = [
        "acc-codex-system-lag",
        "acc-codex-sibling-one",
        "acc-codex-sibling-two",
    ]
    note_ids = ["note-system-lag", "note-sibling-one", "note-sibling-two"]
    registry = [
        {
            "id": f"session-{index}",
            "kind": "codex",
            "tmux_name": name,
            "summary": (
                "System lag investigation" if index == 0 else f"Sibling {index}"
            ),
            "project_path": workspace,
            "launch_env": {
                "ACC_CODEX_INSTANCE": "2",
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": note_ids[index],
            },
        }
        for index, name in enumerate(names)
    ]
    panes = {
        names[0]: "› x\n",
        names[1]: "› Ask Codex to do anything\n",
        names[2]: "› \n",
    }
    status = {"clis": {"codex": {"enabled": True, "instances": [
        {"id": 2, "selected": True, "windows": [{
            "label": "week", "used_percent": 100.0,
            "resets_at": now.timestamp() + 3600,
        }]},
    ]}}}

    entries = build_agent_status_entries(
        {"agents": {}}, registry, now=now,
        capture_pane=lambda name: panes[name],
        tmux_has_session=lambda name: name in panes,
        tmux_session_starts=lambda: {}, rate_limit_status=status,
        activity_state={},
    )

    phases_by_name = {entry.tmux_name: entry.phase for entry in entries}
    assert phases_by_name == {
        names[0]: PHASE_DRAFT,
        names[1]: "RATE",
        names[2]: "RATE",
    }

    monkeypatch.setattr(publisher, "newest_change_epochs", lambda _paths: {})
    monkeypatch.setattr(publisher, "terminal_banners_for_entries", lambda _rows: {})
    monkeypatch.setattr(publisher, "activity_ages_for_entries", lambda _rows: {})
    monkeypatch.setattr(
        publisher, "note_tags_for_entries", lambda _rows, registry_rows=None: {}
    )
    syncer = MagicMock()
    syncer.sync.return_value = {}
    apply_outlines_from_entries(entries, outline_sync=syncer, registry_rows=registry)

    assert syncer.sync.call_args.kwargs["phases"] == {
        note_ids[0]: PHASE_DRAFT,
        note_ids[1]: "RATE",
        note_ids[2]: "RATE",
    }
    assert syncer.sync.call_args.kwargs["note_tmux"] == dict(zip(note_ids, names))
    print(None)


def test_a_registry_only_session_invents_no_run_clock(monkeypatch, tmp_path):
    """Regression: opening a terminal started a timer for a run nobody ran.

    The session's own age (tmux creation, ``created_at``, ``last_opened_at``)
    times the *terminal*, not a run, so it may never answer the run clock.
    """
    now = _now()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    registry = [
        {
            "id": "sess-orphan",
            "kind": "claude",
            "tmux_name": "acc-claude-orphan",
            "created_at": (now - timedelta(days=2)).isoformat(),
            "last_opened_at": (now - timedelta(minutes=7)).isoformat(),
            "launch_env": {
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-orphan",
            },
        }
    ]

    entries = build_agent_status_entries(
        {"agents": {}},
        registry,
        now=now,
        capture_pane=lambda name: "",
        tmux_has_session=lambda name: name == "acc-claude-orphan",
        activity_state={},
    )

    assert entries[0].run_started_at is None
    row = build_status_snapshot(entries, now=now)["entries"][0]
    assert row["run_started_at"] == ""
    assert row["run_active"] is False


def test_a_finished_run_publishes_a_frozen_clock():
    """DONE keeps the start so consumers can show a final duration, not a timer."""
    started = _now() - timedelta(minutes=30)
    entry = AgentStatusEntry(
        key="session-done",
        phase=PHASE_DONE,
        last_activity_at=_now(),
        tmux_name="acc-claude-done",
        note_id="note-done",
        run_started_at=started,
    )

    row = build_status_snapshot([entry], now=_now())["entries"][0]

    assert row["run_started_at"] == started.isoformat()
    assert row["run_active"] is False


def test_a_session_without_a_known_start_publishes_no_run_clock():
    """An unknown start stays empty so no consumer invents an elapsed time."""
    entry = AgentStatusEntry(
        key="session-x",
        phase=PHASE_RUNNING,
        last_activity_at=_now(),
        tmux_name="acc-claude-x",
        note_id="note-x",
    )

    row = build_status_snapshot([entry], now=_now())["entries"][0]

    assert row["run_started_at"] == ""
    assert row["run_active"] is False


def test_outline_label_shows_the_run_timer_while_the_run_is_live(monkeypatch):
    """The terminal label times the live run instead of the checkout's age."""
    started = _now() - timedelta(minutes=12, seconds=34)
    monkeypatch.setattr(
        publisher, "terminal_banners_for_entries", lambda _entries: {}
    )
    # Files untouched for two days: the old label read "2d ago" on a fresh run.
    monkeypatch.setattr(
        publisher,
        "newest_change_epochs",
        lambda paths: {"/repo/wt": int((_now() - timedelta(days=2)).timestamp())},
    )
    syncer = MagicMock()
    syncer.sync.return_value = {}
    entry = AgentStatusEntry(
        key="session-live",
        phase=PHASE_RUNNING,
        last_activity_at=_now(),
        tmux_name="acc-claude-live",
        note_id="note-live",
        project_path="/repo/wt",
        run_started_at=started,
    )

    apply_outlines_from_entries([entry], outline_sync=syncer)
    ages = syncer.sync.call_args.kwargs["activity_ages"]

    assert ages["note-live"].running is True
    assert ages["note-live"].text(_now().timestamp()) == "12:34"


def test_outline_label_returns_to_the_file_age_when_the_run_ends(monkeypatch):
    """A finished run stops ticking and reports when the files last changed."""
    monkeypatch.setattr(
        publisher, "terminal_banners_for_entries", lambda _entries: {}
    )
    monkeypatch.setattr(
        publisher,
        "newest_change_epochs",
        lambda paths: {"/repo/wt": int((_now() - timedelta(days=2)).timestamp())},
    )
    syncer = MagicMock()
    syncer.sync.return_value = {}
    entry = AgentStatusEntry(
        key="session-done",
        phase=PHASE_DONE,
        last_activity_at=_now(),
        tmux_name="acc-claude-done",
        note_id="note-done",
        project_path="/repo/wt",
        # A long-lived session, so the file change stays the newer instant.
        run_started_at=_now() - timedelta(days=3),
    )

    apply_outlines_from_entries([entry], outline_sync=syncer)
    ages = syncer.sync.call_args.kwargs["activity_ages"]

    assert ages["note-done"].running is False
    assert ages["note-done"].text(_now().timestamp()) == "2d ago"


def _codex_registry_row() -> dict:
    """Return one live codex registry row linked to note ``n1``."""
    return {
        "id": "s1",
        "kind": "codex",
        "tmux_name": "acc-codex-s1",
        "launch_env": {
            "CODEX_AGENT_FEATURE_KEY": "fk",
            "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "n1",
        },
    }


def test_work_history_survives_a_reboot_and_is_published(
    tmp_path: Path, monkeypatch
):
    """Regression: a restored terminal reported the restore, not its last work.

    The first ticks watch a run happen two days ago and end. The last tick is
    the restore after a reboot: the tracker has a brand-new agent record whose
    ``started_at`` is minutes old and no turn history at all, yet the row must
    still publish the two-day-old work instant so the grey label reads
    ``2d ago`` instead of resetting to the restore.
    """
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    worked = _now() - timedelta(days=2, minutes=5)
    registry = [_codex_registry_row()]
    working_state = {
        "agents": {
            "tok": {
                "token": "tok",
                "kind": "codex",
                "feature_key": "fk",
                "active_turn": True,
                "active_started_at": worked.isoformat(),
                "started_at": worked.isoformat(),
                "phrase_automation_note_id": "n1",
            }
        }
    }
    history = WorkHistory.load(state_dir=tmp_path)
    activity: dict[str, dict[str, object]] = {}
    busy_pane = "\u2022 Working (17s \u2022 esc to interrupt)\n\n\u203a \n"
    idle_pane = "\u203a \n"

    def _tick(state, moment, pane):
        return publish_agent_status_tick(
            state,
            registry,
            now=moment,
            capture_pane=lambda _n: pane,
            tmux_has_session=lambda n: n == "acc-codex-s1",
            state_dir=tmp_path,
            apply_outlines=False,
            activity_state=activity,
            work_history=history,
        )

    _tick(working_state, worked, busy_pane)
    _tick(working_state, worked + timedelta(seconds=30), idle_pane)
    ended_state = json.loads(json.dumps(working_state))
    ended_state["agents"]["tok"]["active_turn"] = False
    ended_state["agents"]["tok"]["active_completed_at"] = (
        worked + timedelta(seconds=45)
    ).isoformat()
    _tick(ended_state, worked + timedelta(seconds=60), idle_pane)

    stored = json.loads((tmp_path / WORK_HISTORY_FILENAME).read_text())
    assert stored["sessions"]["acc-codex-s1"]["working_since"] == ""
    assert stored["sessions"]["acc-codex-s1"]["last_worked_at"]

    restored = _now()
    restored_state = {
        "agents": {
            "tok2": {
                "token": "tok2",
                "kind": "codex",
                "feature_key": "fk",
                "active_turn": False,
                "started_at": (restored - timedelta(minutes=5)).isoformat(),
                "phrase_automation_note_id": "n1",
            }
        }
    }
    snap = _tick(restored_state, restored, idle_pane)

    row = snap["by_note_id"]["n1"]
    assert row["phase"] == PHASE_DONE
    assert row["last_worked_at"][:10] == worked.isoformat()[:10]
    banner = activity_ages_for_entries([row])["n1"]
    assert banner.text(restored.timestamp()) == "2d ago"


def test_an_idle_terminal_never_writes_the_work_history(tmp_path: Path, monkeypatch):
    """A fleet of idle terminals must cost no history writes at all."""
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    history = WorkHistory.load(state_dir=tmp_path)
    now = _now()
    state = {
        "agents": {
            "tok": {
                "token": "tok",
                "kind": "codex",
                "feature_key": "fk",
                "active_turn": False,
                "started_at": (now - timedelta(minutes=10)).isoformat(),
                "phrase_automation_note_id": "n1",
            }
        }
    }
    publish_agent_status_tick(
        state,
        [_codex_registry_row()],
        now=now,
        capture_pane=lambda _n: "\u203a \n",
        tmux_has_session=lambda n: n == "acc-codex-s1",
        state_dir=tmp_path,
        apply_outlines=False,
        activity_state={},
        work_history=history,
    )
    assert not (tmp_path / WORK_HISTORY_FILENAME).exists()


def test_a_restored_window_publishes_its_own_session_start(
    tmp_path: Path, monkeypatch
):
    """Regression: reopened windows read the checkout's overnight file age.

    A window restored after a reboot is idle and has no work record yet, so
    before the session start was published the only instant its row carried was
    the worktree's last file change — hours old on a window opened minutes ago.
    """
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    now = _now()
    opened = now - timedelta(minutes=4)
    monkeypatch.setattr(
        publisher,
        "list_acc_tmux_session_starts",
        lambda: {"acc-codex-s1": opened},
    )
    state = {
        "agents": {
            "tok": {
                "token": "tok",
                "kind": "codex",
                "feature_key": "fk",
                "active_turn": False,
                "started_at": opened.isoformat(),
                "phrase_automation_note_id": "n1",
            }
        }
    }

    snap = publish_agent_status_tick(
        state,
        [_codex_registry_row()],
        now=now,
        capture_pane=lambda _n: "› \n",
        tmux_has_session=lambda n: n == "acc-codex-s1",
        state_dir=tmp_path,
        apply_outlines=False,
        activity_state={},
    )

    row = snap["by_note_id"]["n1"]
    assert row["session_started_at"] == opened.isoformat()
    # The checkout was last written overnight; the window is four minutes old.
    row["last_change_at"] = (now - timedelta(hours=15)).isoformat()
    row["last_worked_at"] = ""
    banner = activity_ages_for_entries([row])["n1"]
    assert banner.text(now.timestamp()) == "4m ago"


def test_the_session_start_probe_runs_once_for_the_whole_fleet(
    tmp_path: Path, monkeypatch
):
    """Efficiency: one tmux call per tick, not one per terminal."""
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    now = _now()
    calls: list[int] = []

    def _probe() -> dict:
        calls.append(1)
        return {}

    registry = [
        dict(_codex_registry_row(), id=f"s{i}", tmux_name=f"acc-codex-s{i}")
        for i in range(1, 4)
    ]
    build_agent_status_entries(
        {"agents": {}},
        registry,
        now=now,
        capture_pane=lambda _n: "› \n",
        tmux_has_session=lambda n: n.startswith("acc-codex-s"),
        activity_state={},
        tmux_session_starts=_probe,
    )

    assert calls == [1]


def test_no_live_terminal_asks_tmux_for_nothing(tmp_path: Path, monkeypatch):
    """A fleet with nothing live must not spawn the probe at all."""
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    calls: list[int] = []

    def _probe() -> dict:
        calls.append(1)
        return {}

    build_agent_status_entries(
        {"agents": {}},
        [_codex_registry_row()],
        now=_now(),
        capture_pane=lambda _n: "",
        tmux_has_session=lambda _n: False,
        activity_state={},
        tmux_session_starts=_probe,
    )

    assert calls == []


def _restore_history(tmp_path: Path, worked: datetime) -> WorkHistory:
    """Return a store whose one terminal last worked at ``worked``."""
    history = WorkHistory.load(state_dir=tmp_path)
    history.observe("acc-codex-s1", working=True, now=worked)
    history.observe("acc-codex-s1", working=False, now=worked)
    history.flush(now=worked)
    return history


def test_a_restored_transcript_repaint_is_not_recorded_as_work(
    tmp_path: Path, monkeypatch
):
    """Regression: every restored window claimed it worked at the restore.

    Parameters: tmp_path - isolated test directory; monkeypatch - dependency patch fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    now = _now()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    now = _now()
    worked = now - timedelta(hours=6)
    opened = now - timedelta(seconds=20)
    monkeypatch.setattr(
        publisher,
        "list_acc_tmux_session_starts",
        lambda: {"acc-codex-s1": opened},
    )
    history = _restore_history(tmp_path, worked)
    state = {
        "agents": {
            "tok": {
                "token": "tok",
                "kind": "codex",
                "feature_key": "fk",
                "active_turn": False,
                "started_at": opened.isoformat(),
                "phrase_automation_note_id": "n1",
            }
        }
    }
    activity: dict[str, dict[str, object]] = {}
    replay = ["  Reading the project instructions and skills first.\n"]

    def _tick(moment):
        # Each tick paints one more line of the resumed transcript.
        """Check the public task clock behavior.

        Parameters: moment - UTC tick time.
        Returns: public status result.
        """
        print(f"moment={moment}")
        replay.append(f"  restored transcript line {len(replay)}\n")
        result = publish_agent_status_tick(
            state,
            [_codex_registry_row()],
            now=moment,
            capture_pane=lambda _n: "".join(replay),
            tmux_has_session=lambda n: n == "acc-codex-s1",
            state_dir=tmp_path,
            apply_outlines=False,
            activity_state=activity,
            work_history=history,
        )
        print(result)
        return result

    _tick(opened + timedelta(seconds=5))
    snap = _tick(now)

    row = snap["by_note_id"]["n1"]
    # The bug's own evidence path: RUNNING inferred purely from the repaint.
    assert row["phase"] == "INIT"
    assert row["phase_reason"] == "awaiting-task-start"
    # ... which must not touch the one fact that outlives the reboot.
    assert row["last_worked_at"][:19] == worked.isoformat()[:19]
    assert row["run_started_at"] == ""
    banner = activity_ages_for_entries([row])["n1"]
    assert banner.text(now.timestamp()) == "6h ago"
    print(None)


def test_a_codex_restore_stays_idle_until_task_start(
    tmp_path: Path, monkeypatch
):
    """A restored spinner stays idle until a native task-start event.

    Parameters: tmp_path - isolated test directory; monkeypatch - dependency patch fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    now = _now()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    now = _now()
    opened = now - timedelta(seconds=20)
    monkeypatch.setattr(
        publisher,
        "list_acc_tmux_session_starts",
        lambda: {"acc-codex-s1": opened},
    )
    history = _restore_history(tmp_path, now - timedelta(hours=6))
    state = {
        "agents": {
            "tok": {
                "token": "tok",
                "kind": "codex",
                "feature_key": "fk",
                "active_turn": False,
                "started_at": opened.isoformat(),
                "phrase_automation_note_id": "n1",
            }
        }
    }
    busy_pane = "• Working (17s • esc to interrupt)\n\n› \n"
    snap = publish_agent_status_tick(
        state,
        [_codex_registry_row()],
        now=now,
        capture_pane=lambda _n: busy_pane,
        tmux_has_session=lambda n: n == "acc-codex-s1",
        state_dir=tmp_path,
        apply_outlines=False,
        activity_state={},
        work_history=history,
    )

    row = snap["by_note_id"]["n1"]
    assert row["phase"] == "INIT"
    assert row["phase_reason"] == "awaiting-task-start"
    assert row["run_started_at"] == ""
    assert row["last_worked_at"][:19] != now.isoformat()[:19]
    print(None)


@pytest.mark.parametrize("active_turn", [False, True])
def test_first_keystroke_does_not_wait_for_recent_activity_grace(active_turn):
    """Idle typing shows a draft immediately; an active task keeps running."""
    decision = resolve_lifecycle_decision(
        alive=True, active_turn=active_turn, pane_text="› x\n",
        last_activity_at=_now(), pane_write_at=_now(), now=_now(),
    )
    assert (decision.phase, decision.reason) == (
        (PHASE_RUNNING, "active-turn-with-draft") if active_turn
        else (PHASE_DRAFT, "typed-draft")
    )


def test_background_status_publisher_keeps_polling_while_monitor_is_busy(monkeypatch):
    """The main thread can wait on a slow scan while drafts publish and recover.

    Parameters: monkeypatch - replace the public tick with a recovery observer.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import threading

    observed = threading.Event()
    calls = []
    state = {"agents": {}}
    rows = [{"tmux_name": "acc-test"}]

    def publish(received_state, received_rows, **options):
        """Observe continued ticks after a transient failure.

        Parameters: received_state - fixture state; received_rows - registry;
            options - cached optional rates passed by the worker.
        Returns: None.
        """
        print(f"received_state={object.__repr__(received_state)} received_rows={object.__repr__(received_rows)} options={options}")
        assert received_state is state
        assert received_rows is rows
        calls.append(1)
        if len(calls) == 1:
            raise OSError("temporary snapshot failure")
        observed.set()
        print(None)

    monkeypatch.setattr(publisher, "publish_agent_status_tick", publish)
    with publisher.background_status_publisher(lambda: state, lambda: rows) as worker:
        assert observed.wait(1.0), "status polling waited for the main monitor"
        assert worker.is_alive()
    assert not worker.is_alive()
    assert len(calls) >= 2
    print(None)



def test_effort_poll_saves_changes_while_dashboard_tick_is_blocked(tmp_path, monkeypatch):
    """Persist consecutive pane selections on schedule while publication waits.

    Parameters: tmp_path - isolated tracker state; monkeypatch - runtime overrides.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import threading
    import time
    import tracker_sessions

    name = "acc-codex-effort-poll"
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="codex", project_path=str(tmp_path), project_name="repo", summary="Effort poll",
        tmux_name=name, session_id="poll", launch_command=["codex"], root=tmp_path,
    )
    entered = threading.Event()
    release = threading.Event()
    hotkey_selection = ["medium"]

    def blocked_tick(state, rows, **options):
        """Hold dashboard publication until the two independent polls finish.

        Parameters: state - tracker state; rows - registry; options - tick parameters.
        Returns: an empty dashboard snapshot.
        """
        print(f"state={state} rows={rows} options={options}")
        entered.set()
        release.wait(8.0)
        result = {"entries": []}
        print(result)
        return result

    monkeypatch.setattr(publisher, "publish_agent_status_tick", blocked_tick)
    monkeypatch.setattr(publisher, "list_live_acc_tmux_names", lambda rows: [name])
    monkeypatch.setattr(
        publisher, "capture_pane_tail",
        lambda *_args, **_kwargs: f"› Ask Codex to do anything\n\n  GPT-6.2-Sol {hotkey_selection[0]}\n",
    )
    with publisher.background_status_publisher(lambda: {"agents": {}}, tracker_sessions.list_sessions):
        try:
            assert entered.wait(1.0), "the dashboard did not start"
            for effort in ("medium", "high"):
                hotkey_selection[0] = effort
                deadline = time.monotonic() + 3.5
                while time.monotonic() < deadline:
                    current = tracker_sessions.list_sessions(root=tmp_path)[0]
                    if current.get("observed_reasoning_effort") == effort:
                        break
                    time.sleep(0.05)
                else:
                    pytest.fail(f"{effort} was not saved while the dashboard was blocked")
        finally:
            release.set()
    print(None)


def test_draft_latency_through_isolated_tmux_and_publisher(monkeypatch, tmp_path):
    """Real pane keystrokes reach snapshots and outline dispatch within a second.

    Parameters: monkeypatch - isolate external dependencies; tmp_path - fixture files.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import shutil
    import subprocess
    import threading
    import time
    import stale_pane_monitor

    if not shutil.which("tmux"):
        pytest.skip("tmux required for isolated terminal integration")
    socket = str(tmp_path / "tmux.sock")
    editor = tmp_path / "editor.py"
    editor.write_text(
        "import os, tty\n"
        "tty.setraw(0)\n"
        "body = ''\n"
        "while True:\n"
        "    os.write(1, ('\\r\\x1b[2K› ' + (body or 'Ask Codex to do anything')).encode())\n"
        "    key = os.read(0, 1)\n"
        "    body = '' if key == b'\\x7f' else body + key.decode()\n"
    )
    run = subprocess.run

    def isolated_run(argv, **kwargs):
        """Route tmux probes only to this test's private background server."""
        if argv[0] == "tmux":
            argv = ["tmux", "-S", socket, *argv[1:]]
        return run(argv, **kwargs)

    monkeypatch.setattr(stale_pane_monitor.subprocess, "run", isolated_run)
    ready = threading.Event()
    expected = [PHASE_DONE]
    observed = []

    class Outline:
        """Capture the final outline protocol input without opening windows."""
        def sync(self, **kwargs):
            """Signal only after the expected phase reaches the outline boundary."""
            if kwargs["phases"].get("acc-latency") == expected[0]:
                observed.append(expected[0])
                ready.set()
            return {}

    original_publish = publisher.publish_agent_status_tick
    def publish(state, registry, **options):
        """Exercise the real publisher with its destination and GUI isolated.

        Parameters: state - tracker state; registry - live fixture rows;
            options - optional cached rate rows forwarded by the worker.
        Returns: the written status snapshot.
        """
        print(f"state={object.__repr__(state)} registry={object.__repr__(registry)} options={options}")
        result = original_publish(
            state, registry, state_dir=tmp_path, outline_sync=Outline(),
            activity_state=activity, **options,
        )
        print(result)
        return result

    monkeypatch.setattr(publisher, "publish_agent_status_tick", publish)
    activity = {}
    registry = [{"tmux_name": f"acc-closed-{i}"} for i in range(1200)]
    registry.append({"tmux_name": "acc-latency", "id": "latency"})
    latencies = []
    try:
        isolated_run(
            ["tmux", "-f", "/dev/null", "new-session", "-d", "-s", "acc-latency",
             "-x", "80", "-y", "24", "python3", str(editor)], check=True,
        )
        # Seed only after the fake TUI is ready; its initial screen paint is
        # genuine output and otherwise introduces an unrelated activity grace.
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            pane = isolated_run(
                ["tmux", "capture-pane", "-p", "-t", "acc-latency"],
                capture_output=True, text=True, check=True,
            ).stdout
            if "› Ask Codex to do anything" in pane:
                break
            time.sleep(0.01)
        else:
            pytest.fail("isolated composer did not start")
        with publisher.background_status_publisher(lambda: {"agents": {}}, lambda: registry):
            assert ready.wait(2), "initial empty composer was not published"
            for key, phase in [("x", PHASE_DRAFT), ("BSpace", PHASE_DONE)]:
                expected[0] = phase
                ready.clear()
                started = time.monotonic()
                isolated_run(["tmux", "send-keys", "-t", "acc-latency", key], check=True)
                assert ready.wait(1), "keystroke waited for a slow monitor scan"
                latencies.append(time.monotonic() - started)
                snapshot = read_status_snapshot(tmp_path / "agent_status_snapshot.json")
                assert snapshot["by_tmux"]["acc-latency"]["phase"] == phase
        assert observed[0] == PHASE_DONE
        print("tmux input to snapshot/outline latency ms:", [round(v * 1000, 1) for v in latencies])
    finally:
        run(["tmux", "-S", socket, "kill-server"], capture_output=True, check=False)
    print(None)


def test_outline_publisher_routes_each_project_workflow_to_its_terminal(tmp_path):
    """Two agents receive the workflow path for their own launch project."""
    syncer = MagicMock()
    syncer.sync.return_value = {}
    projects = [tmp_path / "one", tmp_path / "two"]
    entries = [
        AgentStatusEntry(
            key=f"session-{index}",
            phase="RUNNING",
            last_activity_at=_now(),
            kind="codex",
            tmux_name=f"acc-codex-{index}",
            project_path=str(project),
        )
        for index, project in enumerate(projects)
    ]

    apply_outlines_from_entries(entries, outline_sync=syncer)

    assert syncer.sync.call_args.kwargs["workflow_projects"] == {
        f"acc-codex-{index}": str(project)
        for index, project in enumerate(projects)
    }


def test_outline_publisher_prefers_the_sessions_own_workflow_file(tmp_path, monkeypatch):
    """Route the external plan to the registered session's outline.

    Parameters: tmp_path - isolated project and state root; monkeypatch - environment override.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    project = tmp_path / "project"
    state = tmp_path / "state"
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(state))
    syncer = MagicMock()
    entry = AgentStatusEntry(
        key="session-one", phase="RUNNING", last_activity_at=_now(),
        kind="codex", tmux_name="acc-codex-one", project_path=str(project),
    )
    plan = state / "workflow/session-one.md"
    registry = [{
        "id": "session-one", "tmux_name": "acc-codex-one", "project_path": str(project),
        "launch_env": {"ACC_WORKFLOW_FILE": str(plan)},
    }]

    apply_outlines_from_entries([entry], outline_sync=syncer, registry_rows=registry)

    assert syncer.sync.call_args.kwargs["workflow_projects"] == {
        "acc-codex-one": str(plan)
    }
    registry[0]["launch_env"]["ACC_WORKFLOW_FILE"] = str(
        state / "workflow/another-session.md"
    )
    apply_outlines_from_entries([entry], outline_sync=syncer, registry_rows=registry)
    assert syncer.sync.call_args.kwargs["workflow_projects"] == {
        "acc-codex-one": str(project)
    }
    print(None)


@pytest.mark.parametrize("date", ["Sep 27 at 10:39 AM", "Yesterday at 10:39 AM", "1:33 AM"])
def test_dated_completion_footer_ends_stale_codex_hook(date):
    """Restored Codex footers include the completion date before its time."""
    pane = f"Worked for 6m 17s · {date}\n› Ask Codex to do anything\n"
    assert pane_turn_completed(pane)
    decision = resolve_lifecycle_decision(
        alive=True, active_turn=True,
        agent={"active_started_at": (_now() - timedelta(minutes=2)).isoformat()},
        pane_text=pane, last_activity_at=_now(), now=_now(),
    )
    assert (decision.phase, decision.reason) == (PHASE_DONE, "completed-footer")


@pytest.mark.parametrize("active_turn", [False, True])
def test_codex_history_browsing_is_not_new_agent_work(active_turn):
    """Changing the historical viewport cannot start an inactive turn."""
    pane = (
        "• Reviewing the benchmark results\n"
        "↓ Back to bottom · esc\n› Ask Codex to do anything\n"
        "GPT-6.1-Sol high · Goal achieved (2h 9m)\n"
        "Earlier messages available. enter/esc latest · ? shortcuts\n"
    )
    decision = resolve_lifecycle_decision(
        alive=True, active_turn=active_turn, pane_text=pane,
        last_activity_at=_now(), pane_write_at=_now(), now=_now(),
    )
    assert decision.phase == (PHASE_RUNNING if active_turn else PHASE_DONE)


def test_outline_publisher_sends_completion_identity_only_for_done():
    syncer = MagicMock()
    ready = AgentStatusEntry(
        key="ready", phase="DONE", last_activity_at=_now(), last_worked_at=_now(),
        ready_completed_at=_now(),
        tmux_name="acc-ready",
    )
    running = AgentStatusEntry(
        key="running", phase="RUNNING", last_activity_at=_now(), last_worked_at=_now(),
        tmux_name="acc-running",
    )
    apply_outlines_from_entries([ready, running], outline_sync=syncer)
    assert syncer.sync.call_args.kwargs["completion_ids"] == {"acc-ready": _now().isoformat()}


def test_completed_footer_freezes_work_history_despite_stale_active_hook(tmp_path):
    now = _now()
    state = {"agents": {"tok": {
        "token": "tok", "kind": "codex", "feature_key": "fk",
        "active_turn": True, "active_started_at": (now - timedelta(minutes=5)).isoformat(),
    }}}
    registry = [{"id": "session", "kind": "codex", "tmux_name": "acc-finished",
                 "launch_env": {"CODEX_AGENT_FEATURE_KEY": "fk"}}]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    history.observe("acc-finished", working=True, now=now - timedelta(seconds=1))
    activity = {}
    stamps = []
    for at in (now, now + timedelta(seconds=1), now + timedelta(seconds=12)):
        entry = build_agent_status_entries(
            state, registry, now=at,
            capture_pane=lambda _: "Worked for 6m 17s · Sep 27 at 10:39 AM\n› Ask Codex to do anything\n",
            tmux_has_session=lambda _: True, work_history=history,
            activity_state=activity, tmux_session_starts=lambda: {},
        )[0]
        assert entry.phase == "DONE"
        assert history.get("acc-finished").working_since is None
        stamps.append(entry.last_worked_at)
    assert stamps == [now, now, now]


def test_ready_glow_ignores_startup_and_quiet_redraw_until_final_footer(tmp_path):
    """Verify lifecycle and completion through the public publisher.

    Parameters: tmp_path - isolated tracker directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    now = _now()
    registry = [{"id": "session", "kind": "codex", "tmux_name": "acc-glow"}]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    state = {"agents": {"run": {"token": "run", "kind": "codex", "feature_key": "clock",
        "active_turn": False, "active_started_at": ""}}}
    registry[0]["launch_env"] = {"CODEX_AGENT_FEATURE_KEY": "clock"}
    activity = {}
    syncer = MagicMock()

    def sample(seconds, pane):
        """Verify lifecycle and completion through the public publisher.

        Parameters: seconds - elapsed fixture seconds; pane - captured terminal output.
        Returns: public status result.
        """
        print(f"seconds={seconds} pane={pane}")
        if seconds in (1, 16):
            state["agents"]["run"]["active_turn"] = True
        if seconds in (14, 20):
            state["agents"]["run"]["active_turn"] = False
        entries = build_agent_status_entries(
            state, registry, now=now + timedelta(seconds=seconds),
            capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
            work_history=history, activity_state=activity, tmux_session_starts=lambda: {},
        )
        apply_outlines_from_entries(entries, outline_sync=syncer)
        output = syncer.sync.call_args.kwargs["completion_ids"]
        print(output)
        return output

    # Restored idle transcript is not a newly finished task.
    assert sample(0, "Worked for 2m · 1:33 AM\n› Ask Codex to do anything\n") == {}
    assert sample(1, "• Working (1s • esc to interrupt)\n› \n") == {}
    assert sample(3, "• Working (3s • esc to interrupt)\n› \n") == {}
    # The start/redraw gap that reproduced the user's false glow.
    assert sample(14, "Worked for 2m · 1:33 AM\n› Ask Codex to do anything\n") == {}
    assert sample(15, "› Ask Codex to do anything\n") == {}
    assert sample(16, "• Working (16s • esc to interrupt)\n› \n") == {}
    assert sample(18, "• Working (18s • esc to interrupt)\n› \n") == {}
    final = "Worked for 18s · 1:34 AM\n› Ask Codex to do anything\n"
    completion = (now + timedelta(seconds=20)).isoformat()
    assert sample(20, final) == {"acc-glow": completion}
    assert sample(24, final) == {"acc-glow": completion}
    assert sample(30, final) == {"acc-glow": completion}
    assert sample(31, final.replace("Ask Codex to do anything", "please run the next task")) == {}
    print(None)


def test_native_completion_hook_triggers_glow_without_a_final_footer(tmp_path):
    now = _now()
    state = {"agents": {"tok": {
        "token": "tok", "kind": "codex", "feature_key": "fk", "active_turn": False,
        "active_started_at": (now - timedelta(seconds=2)).isoformat(),
        "active_completed_at": now.isoformat(),
    }}}
    registry = [{"id": "session", "kind": "codex", "tmux_name": "acc-hook",
                 "launch_env": {"CODEX_AGENT_FEATURE_KEY": "fk"}}]
    entry = build_agent_status_entries(
        state, registry, now=now, capture_pane=lambda _: "› Ask Codex to do anything\n",
        tmux_has_session=lambda _: True, work_history=WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME),
        activity_state={}, tmux_session_starts=lambda: {},
    )[0]
    assert entry.phase == "DONE"
    assert entry.ready_completed_at == now


def test_confirmed_completion_survives_publisher_restart_and_footer_scroll(tmp_path):
    """Verify lifecycle and completion through the public publisher.

    Parameters: tmp_path - isolated tracker directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    now = _now()
    registry = [{"id": "session", "kind": "codex", "tmux_name": "acc-durable"}]
    state = {"agents": {"run": {"token": "run", "kind": "codex", "feature_key": "clock",
        "active_turn": False, "active_started_at": ""}}}
    registry[0]["launch_env"] = {"CODEX_AGENT_FEATURE_KEY": "clock"}
    activity = {}
    syncer = MagicMock()

    def sample(seconds, pane):
        """Verify lifecycle and completion through the public publisher.

        Parameters: seconds - elapsed fixture seconds; pane - captured terminal output.
        Returns: public status result.
        """
        print(f"seconds={seconds} pane={pane}")
        if seconds in (0, 44):
            state["agents"]["run"]["active_turn"] = True
        if seconds == 4:
            state["agents"]["run"]["active_turn"] = False
        result = publisher.publish_agent_status_tick(
            state, registry, now=now + timedelta(seconds=seconds),
            capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
            state_dir=tmp_path, activity_state=activity, outline_sync=syncer,
            rate_limit_status={},
        )
        output = result["entries"][0]
        print(output)
        return output

    assert sample(0, "• Working (1s • esc to interrupt)\n› \n")["ready_completed_at"] == ""
    sample(2, "• Working (3s • esc to interrupt)\n› \n")
    final = "Worked for 3s · 1:34 AM\n› Ask Codex to do anything\n"
    stamp = sample(4, final)["ready_completed_at"]
    assert stamp == (now + timedelta(seconds=4)).isoformat()
    activity.clear()  # The restarted publisher has no pane cache.
    assert sample(40, final)["ready_completed_at"] == stamp
    # View changes can hide the final marker without starting another turn.
    row = sample(42, "› Ask Codex to do anything\n")
    assert row["phase"] == "DONE"
    assert row["ready_completed_at"] == stamp
    assert syncer.sync.call_args.kwargs["completion_ids"] == {"acc-durable": stamp}
    # A real new run still suppresses the previous completion.
    assert sample(44, "• Working (1s • esc to interrupt)\n› \n")["phase"] == "RUNNING"
    assert sample(45, "› Ask Codex to do anything\n")["ready_completed_at"] == ""
    assert sample(46, "• Working (3s • esc to interrupt)\n› \n")["ready_completed_at"] == ""
    print(None)


def test_confirmed_completion_outlives_stale_active_hook_when_footer_hidden(tmp_path):
    now = _now()
    state = {"agents": {"tok": {
        "token": "tok", "kind": "codex", "feature_key": "fk", "active_turn": True,
        "active_started_at": (now - timedelta(minutes=5)).isoformat(),
    }}}
    registry = [{"id": "session", "kind": "codex", "tmux_name": "acc-ready",
                 "launch_env": {"CODEX_AGENT_FEATURE_KEY": "fk"}}]
    activity = {"acc-ready": {"ready_completed_at": now.isoformat()}}
    row = build_agent_status_entries(
        state, registry, now=now + timedelta(seconds=40),
        capture_pane=lambda _: "› Ask Codex to do anything\n",
        tmux_has_session=lambda _: True, activity_state=activity,
        work_history=WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME),
        tmux_session_starts=lambda: {},
    )[0]
    assert row.phase == "DONE"
    assert row.ready_completed_at == now


def test_worktree_annotation_uses_background_behind_cache(monkeypatch):
    import agent_status_publisher as publisher
    from worktree_behind import WorktreeBehindCache
    workers = []
    cache = WorktreeBehindCache(thread_factory=workers.append)
    cache.put("/tmp/cached-worktree", 3)
    monkeypatch.setattr(publisher, "_worktree_behind_cache", cache)
    monkeypatch.setattr(publisher, "newest_change_epochs", lambda paths: {})
    rows = [
        {"project_path": "/tmp/main-checkout", "worktree_path": "/tmp/cached-worktree"},
        {"project_path": "/tmp/other-checkout", "worktree_path": "/tmp/cold-worktree"},
    ]
    publisher.annotate_worktree_changes(rows)
    assert rows[0]["worktree_behind"] == 3
    assert rows[1]["worktree_behind"] is None
    assert len(workers) == 1


def test_resolved_worktree_behind_count_reaches_the_cli_time_banner(monkeypatch):
    """The actual linked worktree's count appears before the CLI time token."""
    from agent_activity_age import activity_ages_for_entries
    from worktree_behind import WorktreeBehindCache

    worktree = "/repo/.worktrees/task"
    cache = WorktreeBehindCache(thread_factory=lambda _target: None)
    cache.put(worktree, 3)
    monkeypatch.setattr(publisher, "_worktree_behind_cache", cache)
    monkeypatch.setattr(publisher, "newest_change_epochs", lambda _paths: {})
    entries = [AgentStatusEntry(
        key="session-5", phase=PHASE_RUNNING, last_activity_at=_now(),
        tmux_name="acc-codex-five", project_path="/repo",
        worktree_path=worktree, run_started_at=_now() - timedelta(seconds=7),
    )]

    rows = publisher.worktree_annotated_rows(entries, now=_now())
    banner = activity_ages_for_entries(rows)["acc-codex-five"]

    assert banner.text(_now().timestamp()) == "↓3 · 0:07"


def test_native_codex_turn_keeps_status_and_clock_through_redraws(tmp_path):
    """A proven JSONL turn outlives quiet panes and old completion footers."""
    now = _now()
    started = now - timedelta(minutes=30)
    agent = {"token": "run", "kind": "codex", "feature_key": "fk",
             "active_turn": True, "active_turn_id": "native-turn",
             "active_started_at": started.isoformat()}
    registry = [{"id": "session", "kind": "codex", "tmux_name": "acc-codex-run",
                 "launch_env": {"CODEX_AGENT_FEATURE_KEY": "fk"}}]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    activity = {}
    for seconds, pane in enumerate([
        "• Working (30m • esc to interrupt)\n› \n",
        "─ Worked for 5s ─\nCurrent commentary\n› \n",
        "Current commentary\n› \n",
        "Current tool output\n› \n",
        "› queued follow-up\n",
    ]):
        entry = build_agent_status_entries(
            {"agents": {"run": agent}}, registry,
            now=now + timedelta(seconds=seconds * 30), capture_pane=lambda _: pane,
            tmux_has_session=lambda _: True, work_history=history,
            activity_state=activity, tmux_session_starts=lambda: {},
        )[0]
        assert entry.phase == PHASE_RUNNING
        assert entry.run_started_at == started
        assert entry.ready_completed_at is None
        assert history.get("acc-codex-run").working_since == started


@pytest.mark.parametrize("kind", ["codex", "grok", "claude", "cline", "opencode", "qwen", "openrouter", "nvidia", "api"])
@pytest.mark.parametrize("attention", [False, True])
def test_active_task_draft_never_replaces_running(kind, attention, tmp_path):
    """Typing through a spinner redraw keeps every harness on the same clock."""
    now = _now()
    start = now - timedelta(minutes=12)
    agent = {"token": "run", "kind": kind, "feature_key": "fk", "active_turn": True,
             "active_started_at": start.isoformat()}
    pane = "Tool still running\n❯ keep working on the logo\n"
    decision = resolve_lifecycle_decision(
        alive=True, active_turn=True, agent=agent, pane_text=pane,
        attention=attention, last_activity_at=now - timedelta(minutes=2), now=now,
    )
    assert decision.phase == PHASE_RUNNING
    registry = [{"id": "session", "kind": kind, "tmux_name": f"acc-{kind}-run",
                 "launch_env": {"CODEX_AGENT_FEATURE_KEY": "fk"}}]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    row = build_agent_status_entries(
        {"agents": {"run": agent}}, registry, now=now, capture_pane=lambda _: pane,
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        activity_state={}, work_history=history,
    )[0]
    assert row.phase == PHASE_RUNNING
    assert row.run_started_at == start
    assert row.as_dict(now=now)["run_active"] is True


@pytest.mark.parametrize("kind", ["codex", "grok", "claude", "cline", "opencode", "qwen", "openrouter", "nvidia", "api"])
def test_completion_exposes_queued_draft_and_stops_clock(kind, tmp_path):
    """The same typed input is RUNNING before end, DRAFT after end."""
    now = _now()
    started = now - timedelta(minutes=12)
    agent = {"token": "run", "kind": kind, "feature_key": "fk", "active_turn": True,
             "active_started_at": started.isoformat()}
    registry = [{"id": "session", "kind": kind, "tmux_name": f"acc-{kind}-run",
                 "launch_env": {"CODEX_AGENT_FEATURE_KEY": "fk"}}]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    activity = {}
    pane = "• Working (12s • esc to interrupt)\n❯ queued follow-up\n"
    def sample(at):
        return build_agent_status_entries(
            {"agents": {"run": agent}}, registry, now=at, capture_pane=lambda _: pane,
            tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
            activity_state=activity, work_history=history,
        )[0]
    working = sample(now)
    assert working.phase == PHASE_RUNNING
    assert working.run_started_at == started
    ended = now + timedelta(seconds=5)
    agent.update(active_turn=False, active_completed_at=ended.isoformat())
    for at in (ended, ended + timedelta(seconds=30)):
        finished = sample(at)
        assert finished.phase == PHASE_DRAFT
        assert finished.run_started_at is None
        assert finished.as_dict(now=at)["run_active"] is False
        assert history.get(f"acc-{kind}-run").working_since is None


def test_advancing_footer_without_task_start_preserves_draft(tmp_path):
    """An advancing stale footer cannot activate a queued draft without a start.

    Parameters: tmp_path - isolated tracker directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    now = _now()
    agent = {"token": "run", "kind": "codex", "feature_key": "fk", "active_turn": False,
             "active_started_at": (now - timedelta(minutes=12)).isoformat(),
             "active_completed_at": (now - timedelta(minutes=1)).isoformat()}
    registry = [{"id": "session", "kind": "codex", "tmux_name": "acc-codex-run",
                 "launch_env": {"CODEX_AGENT_FEATURE_KEY": "fk"}}]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    activity = {}
    for at, seconds in ((now, 12), (now + timedelta(seconds=2), 14), (now + timedelta(seconds=2.5), 14)):
        row = build_agent_status_entries(
            {"agents": {"run": agent}}, registry, now=at,
            capture_pane=lambda _: f"• Working ({seconds}s • esc to interrupt)\n› queued follow-up\n",
            tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
            activity_state=activity, work_history=history,
        )[0]
        if at > now:
            assert row.phase == PHASE_DRAFT
            assert row.run_started_at is None
    print(None)


@pytest.mark.parametrize("unread", [True, False])
@pytest.mark.parametrize("legacy_snapshot", [True, False])
def test_completion_survives_boot_before_terminal_is_reopened(
    tmp_path, monkeypatch, unread, legacy_snapshot,
):
    """Verify the exact finish reaches the restored outline and bottom bar.

    Parameters: tmp_path - isolated tracker directory; monkeypatch - dependency
        overrides; unread - whether the user left the completion unopened;
        legacy_snapshot - whether hook proof exists only in the old live row.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} unread={unread} legacy_snapshot={legacy_snapshot}")
    import acc_unviewed_tasks
    from acc_window_index import IndexedWindow
    from kitty_outline_helper import ReadyGlowJournal

    monkeypatch.setattr(publisher, "remember_finished_cli_windows", MagicMock())
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", lambda: {})
    monkeypatch.setattr(acc_unviewed_tasks, "window_index_path",
                        lambda: tmp_path / "outline_window_index.json")
    now = _now()
    stamp = now.isoformat()
    name = "acc-codex-boot"
    registry = [{"id": "boot-session", "kind": "codex", "tmux_name": name,
                 "launch_env": {"CODEX_AGENT_FEATURE_KEY": "boot-test"}}]
    state = {"agents": {"tok": {
        "token": "tok", "kind": "codex", "feature_key": "boot-test",
        "active_started_at": (now - timedelta(seconds=5)).isoformat(),
        "active_completed_at": stamp, "active_turn": False,
    }}}
    syncer = MagicMock()
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)

    def tick(when, live, tracked_state, pane="› Ask Codex to do anything\n"):
        """Run one isolated tracker tick with an empty in-memory pane cache.

        Parameters: when - observation time; live - tmux existence; tracked_state -
            current hook state; pane - captured terminal text.
        Returns: the public lifecycle snapshot.
        """
        print(f"when={when} live={live} tracked_state={tracked_state} pane={pane}")
        result = publish_agent_status_tick(
            tracked_state, registry, now=when, state_dir=tmp_path, activity_state={},
            tmux_has_session=lambda _: live, capture_pane=lambda _: pane,
            outline_sync=syncer, work_history=history, rate_limit_status={}, harness_rates=[],
        )
        print(result)
        return result

    saved = tick(now, True, state)
    assert saved["by_tmux"][name]["ready_completed_at"] == stamp
    if legacy_snapshot:
        saved["readiness"][name].pop("session_id", None)
        saved["readiness"][name]["ready_completed_at"] = ""
        write_status_snapshot(saved, path=snapshot_path(tmp_path))
    outline_path = tmp_path / "ready-outline-state.json"
    journal = ReadyGlowJournal(outline_path)
    glow = journal.restore(name)
    glow.sample(stamp, focused=not unread, now=0, wall_time=now.timestamp())
    journal.remember(name, glow)
    (tmp_path / "model-status-unread.json").write_text(json.dumps([
        ["boot-session", {"confirmed": True, "phase": "DONE",
                          "completedAt": stamp, "unread": unread}],
    ]), encoding="utf-8")

    restarted = now + timedelta(hours=3)
    for offset in (0, 30):
        assert tick(restarted + timedelta(seconds=offset), False, {"agents": {}})["entries"] == []
    assert syncer.sync.call_args.kwargs["completion_ids"] == {}

    restored = tick(restarted + timedelta(minutes=1), True, {"agents": {}}, pane="")
    assert restored["by_tmux"][name]["phase"] == "DONE"
    assert restored["by_tmux"][name]["ready_completed_at"] == stamp
    completion = syncer.sync.call_args.kwargs["completion_ids"][name]
    assert completion == stamp
    glow = ReadyGlowJournal(outline_path).restore(name)
    assert (glow.sample(completion, focused=False, now=100,
                        wall_time=restarted.timestamp()) is not None) == unread

    payload = json.loads((tmp_path / "model_status_bar.json").read_text(encoding="utf-8"))
    panel_row = payload["providers"][0]["agents"][0]
    assert (panel_row["session_id"], panel_row["phase"],
            panel_row["ready_completed_at"]) == ("boot-session", "DONE", stamp)
    monkeypatch.setattr(acc_unviewed_tasks.time, "time", lambda: restarted.timestamp())
    windows = [IndexedWindow(name, 1, 98765, 0, 0, 0, 800, 600)]
    tasks = acc_unviewed_tasks.unviewed_tasks(windows, None)
    assert [task.completed_at for task in tasks] == ([stamp] if unread else [])

    registry[0]["id"] = "replacement-session"
    replacement = tick(restarted + timedelta(minutes=2), True, {"agents": {}})
    assert replacement["by_tmux"][name]["ready_completed_at"] == ""
    assert syncer.sync.call_args.kwargs["completion_ids"] == {}
    print(None)


@pytest.mark.parametrize("case", ["completed-reply", "restored-flag"])
def test_vibe_completed_reply_does_not_create_an_answer_wait(tmp_path, monkeypatch, case):
    """Keep ordinary chat idle after Vibe finishes a reply containing a question.

    Parameters: tmp_path - isolated tracker and Vibe home; monkeypatch - dependency overrides;
        case - completed native reply or a persisted pre-fix wait.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} case={case}")
    import os

    from agent_workflow_status import record_workflow_completion, record_workflow_request
    from test_kitty_outline import _host_with_mock_display

    state_dir = tmp_path / "state"
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(state_dir))
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", lambda: {})
    monkeypatch.setattr(publisher, "announce_terminal_question", MagicMock())
    monkeypatch.setattr(publisher, "announce_finished_transition", MagicMock())
    vibe_home = tmp_path / "vibe"
    native = vibe_home / "logs/session/unified/native"
    generation = "0000000000000122"
    checkpoint = native / "generations" / generation / "checkpoint.json"
    checkpoint.parent.mkdir(parents=True)
    (native / "CURRENT").write_text(json.dumps({"generation": generation, "session_id": "native"}))
    reply = (
        'One thing is genuinely blocking the implementation: your goal sentence ends mid-thought — "Rather ..." '
        "— so I don't know what should happen instead of the infinite switching. Should a loop be detected and "
        "the switch refused with a warning (keeping the current instance), capped after N rapid switches, or "
        "something else? Once you complete that sentence, I'll run the 3.1 baseline checks."
    )
    checkpoint.write_text(json.dumps({
        "turn": {
            "type": "terminal",
            "turn_id": "turn-1",
            "outcome": {"type": "completed", "output": [{"type": "text", "text": reply}]},
        },
    }))
    name = "acc-vibe-clarification"
    plan = state_dir / "workflow" / "session.md"
    rows = [{"id": "session", "kind": "vibe", "tmux_name": name, "runtime_session_id": "native",
             "project_path": str(tmp_path / "repo"), "launch_env": {
                 "VIBE_HOME": str(vibe_home), "ACC_WORKFLOW_FILE": str(plan), "CODEX_AGENT_FEATURE_KEY": name,
             }}]
    now = _now()
    assert record_workflow_request(plan, (now - timedelta(seconds=20)).timestamp(), turn_id="turn-1")
    original = (
        "## Tasks\n| 1 | Establish worktree | complete | |\n| 2 | Plan | complete | |\n"
        "| 3 | Write code | pending | |\n| 4 | Write documentation | pending | |\n"
    )
    plan.write_text(original)
    updated = (now - timedelta(seconds=15)).timestamp()
    os.utime(plan, (updated, updated))
    completed_at = now - timedelta(seconds=10)
    assert record_workflow_completion(plan, completed_at.timestamp(), "Complete")
    if case == "restored-flag":
        completion = plan.with_suffix(".completion.json")
        completion.write_text(json.dumps({**json.loads(completion.read_text()), "awaiting_input": True}))
        checkpoint.unlink()
    agent = {"token": name, "kind": "vibe", "feature_key": name, "active_turn": False,
             "active_completed_at": completed_at.isoformat()}
    state = {"agents": {name: agent}}
    pane = [f"{reply}\n────────── Mistral Large 4[high] · auto approve ──\n>\n"]

    def tick(at):
        """Publish the current session to its public lifecycle and model payloads.

        Parameters: at - current observation time.
        Returns: the session's lifecycle row and model-status row.
        """
        print(f"at={at}")
        snapshot = publish_agent_status_tick(
            state, rows, now=at, capture_pane=lambda _: pane[0],
            tmux_has_session=lambda _: True, state_dir=state_dir,
            apply_outlines=False, activity_state={}, rate_limit_status={}, harness_rates=[],
        )
        document = json.loads((state_dir / "model_status_bar.json").read_text())
        display = next(provider for provider in document["providers"] if provider["kind"] == "vibe")
        result = snapshot["by_tmux"][name], display["agents"][0]
        print(result)
        return result

    row, display = tick(now)
    host, _ = _host_with_mock_display()
    host.set_workflow_project(str(plan))
    for seconds in range(2):
        assert row["phase"] == display["phase"] == PHASE_DONE
        assert row["phase_reason"] != "awaiting-user-answer"
        assert display["phase_reason"] != "awaiting-user-answer"
        assert row["active_turn"] is False
        assert (display["workflow"]["label"], display["workflow"]["fraction"]) == ("Task pending · Write code", 0.5)
        assert display["workflow"]["task_complete"] is False
        assert host.workflow.spec.text().splitlines()[0] == "Task pending · Write code"
        if seconds == 0:
            pane[0] = None
            row, display = tick(now + timedelta(seconds=1))
            host._refresh_workflow()
    assert plan.read_text() == original
    publisher.announce_terminal_question.assert_not_called()
    print(None)


def test_vibe_composer_drafts_reach_console_status(tmp_path, monkeypatch):
    """Track native Vibe input edits through the timeline, taskbar, and Kitty.

    Parameters: tmp_path - isolated status directory; monkeypatch - external service overrides.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    project_file = tmp_path / "acc-projects.json"
    project_file.write_text("[]")
    monkeypatch.setenv("ACC_PROJECTS_FILE", str(project_file))
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", lambda: {})
    monkeypatch.setattr(publisher, "announce_finished_transition", MagicMock())
    name = "acc-vibe-composer"
    sibling = "acc-vibe-sibling"
    registry = [{"id": item, "kind": "vibe", "tmux_name": item,
                 "project_name": "Example", "project_path": str(tmp_path)}
                for item in (name, sibling)]
    agent = {"token": name, "kind": "vibe", "active_turn": False}
    state = {"agents": {name: agent}}
    activity = {}
    outline = MagicMock()
    now = _now()
    transcript = "A submitted message and its earlier reply.\n\n"
    header = "──────────────────── Mistral Large 4[high] · auto approve ─\n"
    rule = "──────────────────────────────────────────────────────────\n"
    idle_footer = (
        "──────────────────────────────────────── Ctrl+X navigate ─\n"
        "← sessions · ~/projects/example    usage ▋ 9% · ctx ███ 201k/400k\n"
    )
    typing_footer = rule + "~/projects/example    usage ▋ 9% · ctx ███ 201k/400k\n"
    menu = "┌─────────────────────┐\n│ /help     Show help │\n└─────────────────────┘\n"
    spinner = "⠸  Generating… (26m39s Esc/Ctrl+C to interrupt)\n"
    cases = [
        ("initial empty", header + ">\n\n\n" + idle_footer, "", False, PHASE_DONE),
        ("one key", header + "> x\n\n\n" + typing_footer, "x", False, PHASE_DRAFT),
        ("multiline", header + "> first\n\n  - list item\n" + typing_footer,
         "first\n\n- list item", False, PHASE_DRAFT),
        ("placeholder typed literally", header + "> Ask anything\n\n\n" + typing_footer,
         "Ask anything", False, PHASE_DRAFT),
        ("slash suggestions", menu + header + "/\n\n\n" + idle_footer,
         "/", False, PHASE_DRAFT),
        ("mention suggestions", menu.replace("/help", "@file") + header + "> @\n\n" + typing_footer,
         "@", False, PHASE_DRAFT),
        ("shell editor", header + "!\n\n\n" + idle_footer, "!", False, PHASE_DRAFT),
        ("clear", header + ">   \n\n\n" + typing_footer, "", False, PHASE_DONE),
        ("short width", " accept edits\n> x\n\n\n──────────────\n…ject ⧉ ctx\n",
         "x", False, PHASE_DRAFT),
        ("clipped header", " auto approv\n> x\n\n\n────────────\n…ect ⧉ ctx\n",
         "x", False, PHASE_DRAFT),
        ("spinner text in draft", header + "> line\n  " + spinner + "\n" + typing_footer,
         "line\n" + spinner.rstrip(), False, PHASE_DRAFT),
        ("submitted", spinner + header + ">\n\n\n" + idle_footer, "", True, PHASE_RUNNING),
        ("typing while running", spinner + header + "> next\n\n\n" + typing_footer,
         "next", True, PHASE_RUNNING),
        ("completed with draft", header + "> next\n\n\n" + typing_footer,
         "next", False, PHASE_DRAFT),
    ]
    idle_pane = transcript + cases[0][1]
    for step, (label, screen, draft, active, phase) in enumerate(cases):
        agent["active_turn"] = active
        at = now + timedelta(milliseconds=200 * step)
        pane = transcript + screen
        snapshot = publish_agent_status_tick(
            state, registry, now=at, capture_pane=lambda item: pane if item == name else idle_pane,
            tmux_has_session=lambda _: True, state_dir=tmp_path, activity_state=activity,
            outline_sync=outline, rate_limit_status={}, harness_rates=[],
        )
        row = snapshot["by_tmux"][name]
        assert row["phase"] == phase, (label, row["phase_reason"])
        assert snapshot["by_tmux"][sibling]["phase"] == PHASE_DONE, label
        saved = read_status_snapshot(tmp_path / "agent_status_snapshot.json")
        assert saved["by_tmux"][name]["phase"] == phase, label
        bar = json.loads((tmp_path / "model_status_bar.json").read_text())
        display = next(provider for provider in bar["providers"] if provider["kind"] == "vibe")
        assert {item["tmux_name"]: item["phase"] for item in display["agents"]} == {
            name: phase, sibling: PHASE_DONE,
        }, label
        assert outline.sync.call_args.kwargs["phases"] == {name: phase, sibling: PHASE_DONE}, label
        assert live_text_box_draft_text(pane) == draft, label
        if not active:
            assert pane_write_fingerprint(pane) == pane_write_fingerprint(idle_pane), label
    assert pane_write_fingerprint("A new reply.\n\n" + idle_pane) != pane_write_fingerprint(idle_pane)
    print(None)


def test_vibe_native_spinner_keeps_quiet_turn_on_afk_display(tmp_path, monkeypatch):
    """Keep the live Vibe turn visible until its spinner leaves the live footer.

    Parameters: tmp_path - isolated tracker state; monkeypatch - external service and tmux overrides.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from acc_afk_indicator import dashboard_entries, read_snapshot

    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", lambda: {})
    monkeypatch.setattr(publisher, "announce_finished_transition", MagicMock())
    name = "acc-vibe-native-spinner"
    registry = [{"id": name, "kind": "vibe", "tmux_name": name,
                 "launch_env": {"CODEX_AGENT_FEATURE_KEY": name}}]
    now = _now()
    agent = {"token": name, "kind": "vibe", "feature_key": name, "active_turn": True,
             "active_started_at": (now - timedelta(minutes=27)).isoformat()}
    state = {"agents": {name: agent}}
    spinner = "⠸  Generating… (26m39s Esc/Ctrl+C to interrupt)"
    composer = "\n────────── Mistral Large 4[high] · auto approve ──\n>\n"
    cases = [
        ("visible after publisher startup", f"{spinner}\n{composer}", True, PHASE_RUNNING),
        ("quiet tool output", f"⠋⠁ Running tool… (27m 00s Esc/Ctrl+C to interrupt)\n{composer}", True, PHASE_RUNNING),
        ("completed", f"Completed the task.{composer}", False, PHASE_DONE),
        ("historical spinner", spinner + "\n" + "Previous output\n" * 16 + composer, False, PHASE_DONE),
    ]
    for step, (label, pane, active, phase) in enumerate(cases):
        agent["active_turn"] = active
        at = now + timedelta(seconds=20 * step)
        publish_agent_status_tick(
            state, registry, now=at, capture_pane=lambda _: pane,
            tmux_has_session=lambda _: True, state_dir=tmp_path, activity_state={},
            apply_outlines=False, rate_limit_status={}, harness_rates=[],
        )
        snapshot = read_snapshot(tmp_path / "agent_status_snapshot.json")
        row = snapshot["by_tmux"][name]
        assert [card["tmux_name"] for card, _ in dashboard_entries(snapshot, at)] == (
            [name] if phase == PHASE_RUNNING else []
        ), (label, row["phase"], row["phase_reason"])
        assert row["phase"] == phase, (label, row["phase_reason"])
        if active:
            assert row["phase_reason"] == "in-flight-footer", label
    print(None)


VIBE_PICKER = (
    "■ Asking 2 questions\n\n"
    "⠋⠁ User input required… (39m25s Esc/Ctrl+C to interrupt)\n"
    "┌──────────────────────────────────────────────┐\n"
    "│ Which interface would you prefer?            │\n"
    "│ Enter select  Esc cancel                     │\n"
    "└──────────────────────────────────────────────┘\n"
)
ANTIGRAVITY_PICKER = (
    "Question\n──────────\nQuestion 1/1: Which name should be used when the key is\n"
    "not configured?\n\n> 1. (Recommended) Task\n  2. Project\n  3. Prompt\n  4. Agent\n  5. Write-in...\n\n"
    "  ↑/↓ Navigate · enter Select · esc Skip\nesc to cancel           accept-edits · Gemini Neon · medium\n"
)


@pytest.mark.parametrize("kind", ["vibe", "antigravity"])
def test_question_picker_publishes_attention_and_speaks_once(tmp_path, monkeypatch, kind):
    """Publish and speak for the terminal blocked at a native question picker.

    Parameters: tmp_path - isolated tracker state; monkeypatch - command and environment fixture; kind - harness under test.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} kind={kind}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CLARIFY_VOICE", "test-voice")
    monkeypatch.setenv("TMUX", "/tmp/example/default,100,1")
    monkeypatch.setenv("TMUX_PANE", "%8")
    monkeypatch.setenv("WINDOWID", "123456")
    spawn = MagicMock()
    pane_lookup = MagicMock(side_effect=[
        publisher.subprocess.CompletedProcess([], 0, stdout="%37\n"),
        publisher.subprocess.CompletedProcess([], 1, stdout=""),
    ])
    monkeypatch.setattr(publisher, "subprocess", MagicMock(wraps=publisher.subprocess, Popen=spawn, run=pane_lookup))
    names = [f"acc-{kind}-question", f"acc-{kind}-sibling"]
    question = VIBE_PICKER if kind == "vibe" else ANTIGRAVITY_PICKER
    if kind == "antigravity":
        monkeypatch.setattr(publisher, "read_launch_status", lambda *args, **kwargs: {"state": "working"})
    now = _now()
    project = str(tmp_path)
    registry = [
        {"id": name, "kind": kind, "tmux_name": name, "project_name": "Sample",
         "project_path": project, "launch_env": {"CODEX_AGENT_FEATURE_KEY": name}}
        for name in names
    ]
    state = {"agents": {
        name: {"token": name, "kind": kind, "feature_key": name, "active_turn": True,
               "active_started_at": now.isoformat()}
        for name in names
    }}
    work = "• Working (42s • esc to interrupt)\n"
    activity = {}
    cases = [
        (work, PHASE_RUNNING, 0, False),
        (question, PHASE_ATTN, 1, False),
        (question.replace("Enter select", "Enter submit"), PHASE_ATTN, 1, False),
        (None, PHASE_ATTN, 1, False),
        (question, PHASE_ATTN, 1, True),
        (work, PHASE_RUNNING, 1, False),
        (question.replace("esc Skip", "esc Skip · ctrl+r Review"), PHASE_ATTN, 2, False),
        (work + "Question 1/1: Continue?", PHASE_RUNNING, 2, False),
    ]
    for seconds, (pane, phase, speech_count, restart) in enumerate(cases):
        if restart:
            activity = {}
        snapshot = publish_agent_status_tick(
            state, registry, now=now + timedelta(seconds=seconds * 20),
            capture_pane=lambda name: pane if name == names[0] else work,
            tmux_has_session=lambda name: name in names, state_dir=tmp_path,
            apply_outlines=False, activity_state=activity, rate_limit_status={},
        )
        waiting = snapshot["by_tmux"][names[0]]
        assert waiting["phase"] == phase, (seconds, waiting)
        assert waiting["active_turn"] is True
        assert snapshot["by_tmux"][names[1]]["phase"] == PHASE_RUNNING
        assert spawn.call_count == speech_count
        bar = json.loads((tmp_path / "model_status_bar.json").read_text())
        provider = next(group for group in bar["providers"] if group["kind"] == kind)
        tiles = {tile["tmux_name"]: tile for tile in provider["agents"]}
        assert tiles[names[0]]["phase"] == phase
        assert tiles[names[1]]["phase"] == PHASE_RUNNING
        if phase == PHASE_ATTN:
            assert tiles[names[0]]["phase_reason"] == "awaiting-user-answer"
            assert waiting["phase_reason"] == "awaiting-user-answer"
            assert waiting["run_active"] is False
    assert_question_speech(spawn, pane_lookup, names[0], project)
    print(None)


def assert_question_speech(spawn, pane_lookup, name, project):
    """Check both clarification calls and their exact workspace context.

    Parameters: spawn - speech mock; pane_lookup - tmux mock; name - asking session; project - expected path.
    Returns: None.
    """
    print(f"spawn={spawn} pane_lookup={pane_lookup} name={name} project={project}")
    assert [call.args[0] for call in pane_lookup.call_args_list] == [
        ["tmux", "display-message", "-p", "-t", f"={name}:", "#{pane_id}"],
    ] * 2
    for call, pane in zip(spawn.call_args_list, ("%37", "")):
        assert call.kwargs["env"].get("TMUX_PANE", "") == pane
        assert call.kwargs["env"].get("TMUX")
        assert "WINDOWID" not in call.kwargs["env"]
        command = call.args[0]
        assert Path(command[0]).name == "agent-tts"
        assert command[1] == "clarify"
        assert command[command.index("--voice") + 1] == "test-voice"
        assert command[command.index("--project-name") + 1] == "Sample"
        assert command[command.index("--project-path") + 1] == project
    print(None)


def test_vibe_questions_respect_quiet_launch_and_prevent_false_finish(tmp_path, monkeypatch):
    """Hold completion while a quiet Vibe session still awaits an answer.

    Parameters: tmp_path - isolated tracker state; monkeypatch - command and environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    spawn = MagicMock()
    monkeypatch.setattr(publisher, "subprocess", MagicMock(wraps=publisher.subprocess, Popen=spawn))
    name = "acc-vibe-quiet"
    now = _now()
    registry = [{"id": "quiet", "kind": "vibe", "tmux_name": name,
                 "launch_env": {"ATTS_SUPPRESS_ANNOUNCEMENTS": "1"}}]
    activity = {}
    for seconds, (pane, phase) in enumerate([
        ("• Working (17s • esc to interrupt)\n", PHASE_RUNNING),
        ("■ Asking 1 question\n⠋ User input required… (20s Esc/Ctrl+C to interrupt)\n", PHASE_ATTN),
        ("■ Asking 1 question\n⠋ User input required… (20s Esc/Ctrl+C to interrupt)\n", PHASE_ATTN),
        ("■ Asking 1 question\n⠋ Working… (55s Esc/Ctrl+C to interrupt)\n", PHASE_RUNNING),
    ]):
        snapshot = publish_agent_status_tick(
            {"agents": {}}, registry, now=now + timedelta(seconds=seconds * 20),
            capture_pane=lambda _: pane, tmux_has_session=lambda _: True, state_dir=tmp_path,
            apply_outlines=False, activity_state=activity, rate_limit_status={},
        )
        assert snapshot["by_tmux"][name]["phase"] == phase, (seconds, snapshot["by_tmux"][name])
        spawn.assert_not_called()
    print(None)


@pytest.mark.parametrize(
    ("kind", "question"),
    [
        ("vibe", "■ Asking 1 question\n⠋ User input required… (20s Esc/Ctrl+C to interrupt)\n│ Enter select  Esc cancel │"),
        ("codex", "Question 1/1\n  1. Keep the current design\n  2. Use a new design\nenter to submit answer | tab to add notes"),
    ],
)
def test_terminal_clock_freezes_through_question_and_resumes_without_wait(tmp_path, monkeypatch, kind, question):
    """Freeze the published terminal clock through capture loss and publisher restart.

    Parameters: tmp_path - isolated tracker state; monkeypatch - notification stub;
        kind - harness name; question - native question-picker chrome.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} kind={kind} question={question}")
    from kitty_outline import build_frame_age_line
    from kitty_outline_helper import OutlineHelperApp

    monkeypatch.setattr(publisher, "announce_terminal_question", MagicMock())
    now = _now()
    name = f"acc-{kind}-question-clock"
    rows = [{"id": name, "kind": kind, "tmux_name": name,
             "launch_env": {"CODEX_AGENT_FEATURE_KEY": name}}]
    state = {"agents": {name: {
        "token": name, "kind": kind, "feature_key": name, "active_turn": True,
        "active_started_at": now.isoformat(),
    }}}
    work = "• Working (8s • esc to interrupt)"
    activity = {}
    app = object.__new__(OutlineHelperApp)
    app._ages = {}
    app.frames = {}
    cases = (
        (10, work, "0:10", True, False),
        (20, question, "0:20", False, False),
        (90, None, "0:20", False, False),
        (120, question, "0:20", False, True),
        (180, work, "0:20", True, False),
        (200, work, "0:40", True, False),
    )
    for elapsed, pane, expect, running, restarted in cases:
        if restarted:
            activity = {}
        at = now + timedelta(seconds=elapsed)
        snapshot = publish_agent_status_tick(
            state, rows, now=at, capture_pane=lambda _: pane,
            tmux_has_session=lambda _: True, state_dir=tmp_path,
            apply_outlines=False, activity_state=activity, rate_limit_status={},
        )
        row = snapshot["by_tmux"][name]
        assert row["run_active"] is running, (kind, elapsed, row)
        ages = activity_ages_for_entries([row])
        app._handle_age(build_frame_age_line(name, ages[name]).split())
        assert app._ages[name].text(at.timestamp()) == expect, (kind, elapsed, row)
        if not running:
            assert app._ages[name].text(at.timestamp() + 3600) == expect
    print(None)


def test_provider_retry_pauses_runtime_accumulation_and_preserves_quota_countdown(tmp_path):
    """Exclude quota waits from a resumed run's console clock and daily aggregate.

    Parameters: tmp_path - isolated tracker state and provider snapshots.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from acc_daily_runtime import RuntimeLedger
    from acc_activity_stats import publish_activity_snapshot
    from agent_activity_age import run_timer_text

    now = datetime.now(timezone.utc).replace(microsecond=0)
    name = "acc-codex-quota-clock"
    rows = [{"id": name, "kind": "codex", "tmux_name": name,
             "launch_env": {"CODEX_AGENT_FEATURE_KEY": name}}]
    state = {"agents": {name: {
        "token": name, "kind": "codex", "feature_key": name, "active_turn": True,
        "active_started_at": now.isoformat(),
    }}}
    work = "• Working (8s • esc to interrupt)"
    rate = work + "\nError: API Error: 429 rate limit exceeded; retrying after a delay"
    queue = "Personal usage limit reached (Auto-continue is enabled)\n◦ Resuming in 10s • esc to interrupt"
    activity, ledger = {}, RuntimeLedger(tmp_path)
    cases = (
        (0, work, PHASE_RUNNING, "0:00"),
        (10, work, PHASE_RUNNING, "0:10"),
        (20, rate, "RATE", "0:20"),
        (30, None, "RATE", "0:20"),
        (40, queue, "RATE", "0:20"),
        (50, work, PHASE_RUNNING, "0:20"),
        (60, work, PHASE_RUNNING, "0:30"),
        (70, rate, "RATE", "0:40"),
    )
    for seconds, pane, phase, expect in cases:
        at = now + timedelta(seconds=seconds)
        if pane is None:
            activity = {}
        snapshot = publish_agent_status_tick(
            state, rows, now=at, capture_pane=lambda _: pane,
            tmux_has_session=lambda _: True, state_dir=tmp_path,
            apply_outlines=False, activity_state=activity, rate_limit_status={},
        )
        row = snapshot["by_tmux"][name]
        assert row["phase"] == phase, (seconds, row)
        ledger.observe(at.timestamp(), {"codex": 1} if row["run_active"] else {})
        if phase == "RATE":
            assert row["paused_elapsed_seconds"] == int(expect.rsplit(":", 1)[-1])
            if pane != queue:
                age = activity_ages_for_entries([row])[name]
                assert age.text(at.timestamp() + 400) == expect
            else:
                assert row["queued_reset_at"] == (at + timedelta(seconds=10)).isoformat()
                assert activity_ages_for_entries([row])[name].text(at.timestamp()) == "-0:10"
        else:
            origin = datetime.fromisoformat(row["run_started_at"]).timestamp()
            assert run_timer_text(int(origin), at.timestamp()) == expect
    payload = publish_activity_snapshot(
        tmp_path / "projects.json", tmp_path / "notes.conf",
        tmp_path / "tokens.json", tmp_path / "daily_activity.json",
    )
    assert sum(item["seconds"] for item in payload["daily"]["runtime"].values()) == 40
    print(None)


def test_terminal_ahead_count_unions_session_worktree_commits(monkeypatch):
    """Count outgoing commits across the focused terminal's worktrees once.

    Parameters: monkeypatch - pytest isolation for background Git probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from worktree_behind import WorktreeBehindCache

    first, second = "/tmp/review-first", "/tmp/review-second"
    cache = WorktreeBehindCache(thread_factory=lambda _work: None)
    cache.put(first, frozenset({"duplicate", "first"}))
    cache.put(second, frozenset({"duplicate", "second"}))
    monkeypatch.setattr(publisher, "_review_commits_cache", cache, raising=False)
    monkeypatch.setattr(publisher, "newest_change_epochs", lambda _paths: {})
    rows = publisher.annotate_worktree_changes([
        {"project_path": "/tmp/review-launch", "worktree_path": first,
         "review_worktrees": [first, second]},
    ])
    assert rows[0]["worktree_unpushed"] == 3
    print(None)


def test_unedited_session_has_no_review_badge_count(monkeypatch):
    """Keep launch checkout counts out of a session with no recorded edits.

    Parameters: monkeypatch - isolation for Git lookups.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from unittest.mock import Mock

    checkout = "/tmp/review-launch"
    cache = Mock()
    cache.peek.return_value = 97
    monkeypatch.setattr(publisher, "_worktree_unpushed_cache", cache, raising=False)
    monkeypatch.setattr(publisher, "newest_change_epochs", lambda _: {})
    row = publisher.AgentStatusEntry(
        key="untouched", phase="DONE", last_activity_at=datetime.now(timezone.utc),
        project_path=checkout, worktree_path=checkout, kind="antigravity",
    ).as_dict()
    reviewed, = publisher.annotate_worktree_changes([row])
    assert reviewed["worktree_unpushed"] == 0
    assert reviewed["review_worktrees"] == []
    print(None)


def test_review_targets_follow_only_this_sessions_edited_worktrees(tmp_path, monkeypatch):
    """Select the latest editing turn and retain its multiple declared repositories.

    Parameters: tmp_path - isolated checkout and workflow state; monkeypatch - environment isolation.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import subprocess
    import tracker_sessions

    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path / "state"))
    roots = []
    for name in ("first", "second", "other"):
        repo, linked = tmp_path / name, tmp_path / f"{name} task"
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(
            ["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.com",
             "commit", "-qm", "base", "--allow-empty"], check=True,
        )
        subprocess.run(["git", "-C", str(repo), "worktree", "add", "-qb", "task", str(linked)], check=True)
        roots.append(linked)
    plan = tmp_path / "state" / "workflow" / "tracked.md"
    plan.parent.mkdir(parents=True)
    plan.write_text(
        f"# Workflow\n\n## Edited worktrees\n- `{roots[0]}`\n- {roots[1]}\n"
        f"- {tmp_path / 'other'}\n- {roots[2]}/subdir\n- {roots[2]}`\n"
        f"\n## Notes\n- {roots[2]}\n"
    )
    plan.with_name("tracked.123.previous.md").write_text(f"## Edited worktrees\n- `{roots[2]}`\n")
    plan.with_name("other.md").write_text(f"## Edited worktrees\n- `{roots[2]}`\n")
    launch = {
        "id": "tracked", "kind": "antigravity", "tmux_name": "acc-antigravity-tracked",
        "project_path": str(tmp_path / "first"), "launch_env": {"ACC_WORKFLOW_FILE": str(plan)},
    }
    entry, = publisher.build_agent_status_entries(
        {"agents": {}}, [launch], tmux_has_session=lambda _: True,
        capture_pane=lambda _: "", tmux_session_starts=lambda: {},
    )
    assert entry.as_dict()["review_worktrees"] == [str(roots[0]), str(roots[1])]
    assert entry.as_dict()["worktree_path"] == str(roots[0])
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _: False)
    title = tracker_sessions.session_window_title(dict(launch, summary="Color bug"))
    assert title == "Color bug - first task ·2"
    plan.rename(plan.with_name("tracked.124.previous.md"))
    plan.write_text("# Workflow\n\nRead-only follow-up.\n")
    entry, = publisher.build_agent_status_entries(
        {"agents": {}}, [launch], tmux_has_session=lambda _: True,
        capture_pane=lambda _: "", tmux_session_starts=lambda: {},
    )
    assert entry.as_dict()["review_worktrees"] == [str(roots[0]), str(roots[1])]
    print(None)


def test_antigravity_edited_transcript_populates_review_worktrees_and_unpushed(tmp_path, monkeypatch):
    """Current Antigravity sessions without ## Edited worktrees still get review_worktrees and unpushed commit counts.

    Parameters: tmp_path - isolated Git worktree, workflow plan, and Antigravity home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import json
    import subprocess
    from worktree_behind import WorktreeBehindCache, compute_unpushed_commits

    repo = tmp_path / "repo"
    linked = tmp_path / "repo_fix-task"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.com",
         "commit", "-qm", "base", "--allow-empty"], check=True,
    )
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-qb", "fix/task", str(linked)], check=True)
    (linked / "feature.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(linked), "add", "feature.py"], check=True)
    subprocess.run(
        ["git", "-C", str(linked), "-c", "user.name=Test", "-c", "user.email=test@example.com",
         "commit", "-qm", "feat: add feature"], check=True,
    )

    ag_home = tmp_path / "antigravity-cli"
    monkeypatch.setenv("ANTIGRAVITY_HOME", str(ag_home))
    plan = tmp_path / "state" / "workflow" / "ag-live.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# Workflow\n\nNo edited worktrees section.\n", encoding="utf-8")

    # Edited Antigravity session: edit_file in linked worktree.
    ed_id = "11111111-1111-1111-1111-111111111111"
    ed_logs = ag_home / "brain" / ed_id / ".system_generated" / "logs"
    ed_logs.mkdir(parents=True)
    (ed_logs / "transcript_full.jsonl").write_text(
        json.dumps({
            "type": "PLANNER_RESPONSE",
            "tool_calls": [
                {"name": "edit_file", "args": {"Path": str(linked / "feature.py"), "Target": "1", "Replacement": "2"}},
            ],
        }) + "\n",
        encoding="utf-8",
    )

    # Read-only Antigravity session: only read_file in linked worktree.
    ro_id = "22222222-2222-2222-2222-222222222222"
    ro_logs = ag_home / "brain" / ro_id / ".system_generated" / "logs"
    ro_logs.mkdir(parents=True)
    (ro_logs / "transcript_full.jsonl").write_text(
        json.dumps({
            "type": "PLANNER_RESPONSE",
            "tool_calls": [
                {"name": "read_file", "args": {"Path": str(linked / "feature.py")}},
            ],
        }) + "\n",
        encoding="utf-8",
    )

    registry = [
        {
            "id": "ag-edited", "kind": "antigravity", "tmux_name": "acc-antigravity-edited",
            "project_path": str(repo), "runtime_session_id": ed_id,
            "launch_env": {"ACC_WORKFLOW_FILE": str(plan)},
        },
        {
            "id": "ag-readonly", "kind": "antigravity", "tmux_name": "acc-antigravity-readonly",
            "project_path": str(repo), "runtime_session_id": ro_id,
            "launch_env": {"ACC_WORKFLOW_FILE": str(plan)},
        },
    ]
    entries = publisher.build_agent_status_entries(
        {"agents": {}}, registry, tmux_has_session=lambda _: True,
        capture_pane=lambda _: "", tmux_session_starts=lambda: {},
    )
    by_tmux = {entry.tmux_name: entry for entry in entries}
    assert by_tmux["acc-antigravity-edited"].review_worktrees == (str(linked.resolve()),)
    assert by_tmux["acc-antigravity-readonly"].review_worktrees == ()

    cache = WorktreeBehindCache(thread_factory=lambda _work: None, compute_count=compute_unpushed_commits)
    cache.put(str(linked.resolve()), compute_unpushed_commits(str(linked.resolve())))
    monkeypatch.setattr(publisher, "_review_commits_cache", cache, raising=False)
    monkeypatch.setattr(publisher, "newest_change_epochs", lambda _paths: {})
    rows = publisher.annotate_worktree_changes([entry.as_dict() for entry in entries])
    rows_by_tmux = {row["tmux_name"]: row for row in rows}
    assert rows_by_tmux["acc-antigravity-edited"]["worktree_unpushed"] == 1
    assert rows_by_tmux["acc-antigravity-readonly"]["worktree_unpushed"] == 0
    print(None)


def _antigravity_pools_quota(base_epoch: float) -> dict:
    """Build poller quota with budget in the generic 5h window but not Claude/GPT.

    Parameters: base_epoch - epoch seconds the reset deadlines are counted from.
    Returns: quota document whose "Claude/GPT 5h" pool is exhausted while the
        generic "5h" window still has budget.
    """
    print(f"base_epoch={base_epoch}")
    result = {"clis": {"antigravity": {"enabled": True, "windows": [
        {"label": "5h", "used_percent": 73.0, "resets_at": base_epoch + 10_000},
        {"label": "week", "used_percent": 20.0, "resets_at": base_epoch + 500_000},
        {"label": "Claude/GPT 5h", "used_percent": 100.0, "resets_at": int(base_epoch) + 12_000},
        {"label": "Claude/GPT week", "used_percent": 50.0, "resets_at": base_epoch + 600_000},
    ]}}}
    print(result)
    return result


def test_antigravity_exhausted_model_pool_shows_rate_limited():
    """An Antigravity session on an exhausted Claude/GPT pool classifies as RATE.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from acc_model_status_bar import build_model_status_payload

    now = _now()
    registry = [{
        "id": "ag1", "kind": "antigravity", "tmux_name": "acc-antig0",
        "observed_model": "claude-opus-5-5-medium",
        "launch_env": {"CODEX_AGENT_MODEL_NAME": "Claude Opus 5.5"},
    }]
    status = _antigravity_pools_quota(now.timestamp())
    entries = build_agent_status_entries(
        {"agents": {}}, registry, now=now,
        capture_pane=lambda _: "",
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status=status, activity_state={},
    )
    row = entries[0]
    assert row.phase == "RATE"
    assert row.phase_reason == "rate-limit-poller"
    agent = build_model_status_payload([row.as_dict(now=now)], registry, now=now)["providers"][0]["agents"][0]
    assert agent["phase"] == "RATE"
    assert agent["kind"] == "antigravity"
    print(None)


def test_antigravity_gemini_model_keeps_generic_window_budget():
    """A Gemini Antigravity session is not blocked by the Claude/GPT pool.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = _now()
    registry = [{
        "id": "ag2", "kind": "antigravity", "tmux_name": "acc-antig1",
        "observed_model": "gemini-3-pro",
        "launch_env": {"CODEX_AGENT_MODEL_NAME": "Gemini 3 Pro"},
    }]
    row = build_agent_status_entries(
        {"agents": {}}, registry, now=now,
        capture_pane=lambda _: "",
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status=_antigravity_pools_quota(now.timestamp()), activity_state={},
    )[0]
    assert row.phase != "RATE"
    print(None)


def test_antigravity_rate_limit_uses_launch_env_model_without_observed():
    """The launch-time model label scopes the pool when no model was observed.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = _now()
    registry = [{
        "id": "ag3", "kind": "antigravity", "tmux_name": "acc-antig2",
        "launch_env": {"CODEX_AGENT_MODEL_NAME": "Claude Opus 5.5"},
    }]
    row = build_agent_status_entries(
        {"agents": {}}, registry, now=now,
        capture_pane=lambda _: "",
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status=_antigravity_pools_quota(now.timestamp()), activity_state={},
    )[0]
    assert (row.phase, row.phase_reason) == ("RATE", "rate-limit-poller")
    print(None)


def test_antigravity_rate_limited_reaches_banner_and_tile_payload(tmp_path, monkeypatch):
    """One tick publishes RATE to the tile payload and a limited AG banner.

    Parameters: tmp_path - isolated tracker directory; monkeypatch - dependency overrides.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setattr(publisher, "remember_finished_cli_windows", MagicMock())
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", lambda: {})
    import time as time_module

    now = _now()
    name = "acc-antig0"
    # The banner path reads the wall clock, so count its deadlines from now too.
    wall = time_module.time()
    pool_reset = int(wall) + 12_000
    registry = [{
        "id": "ag1", "kind": "antigravity", "tmux_name": name,
        "observed_model": "claude-opus-5-5-medium",
        "launch_env": {"CODEX_AGENT_MODEL_NAME": "Claude Opus 5.5"},
    }]
    syncer = MagicMock()
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    quota = _antigravity_pools_quota(wall)
    quota["clis"]["antigravity"]["windows"][2]["resets_at"] = pool_reset
    snapshot = publish_agent_status_tick(
        {"agents": {}}, registry, now=now, state_dir=tmp_path, activity_state={},
        tmux_has_session=lambda _: True, capture_pane=lambda _: "",
        outline_sync=syncer, work_history=history,
        rate_limit_status=quota, harness_rates=[],
    )
    assert snapshot["by_tmux"][name]["phase"] == "RATE"
    assert snapshot["by_tmux"][name]["phase_reason"] == "rate-limit-poller"
    banners = syncer.sync.call_args.kwargs["rate_limit_timers"]
    assert banners[name].limited is True
    assert banners[name].deadline == pool_reset
    payload = json.loads((tmp_path / "model_status_bar.json").read_text(encoding="utf-8"))
    agent = payload["providers"][0]["agents"][0]
    assert (agent["phase"], agent["kind"], agent["tmux_name"]) == ("RATE", "antigravity", name)
    assert agent["model"] == "Claude Opus 5.5"
    print(None)


def test_antigravity_live_pool_follows_footer_through_redraw_and_switch(tmp_path, monkeypatch):
    """Use the selected Antigravity pool for every consumer of a status tick.

    Parameters: tmp_path - isolated tracker root; monkeypatch - replace external effects.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import tracker_sessions

    monkeypatch.setattr(publisher, "remember_finished_cli_windows", MagicMock())
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", lambda: {})
    monkeypatch.setattr(publisher, "announce_finished_transition", MagicMock())
    transfer = MagicMock(return_value=MagicMock(returncode=0))
    monkeypatch.setattr(publisher.codex_failover, "run_transfer_command", transfer)
    name = "acc-antigravity-switch"
    opus, neon, sonnet = "Claude Opus 5.5", "Gemini 4 Neon", "Claude Sonnet 5.5"
    session = tracker_sessions.record_session(
        kind="antigravity", tmux_name=name, root=tmp_path, project_path=str(tmp_path),
        project_name="test", summary="quota", launch_env={"CODEX_AGENT_MODEL_NAME": opus, "CODEX_AGENT_FEATURE_KEY": "ag"},
    )
    now = datetime.now(timezone.utc)
    quota = _antigravity_pools_quota(now.timestamp())
    ag = quota["clis"]["antigravity"]
    ag.update(available=True, failover_target="CX1")
    deadline = int(now.timestamp()) + 486_000
    ag["windows"][2].update(used_percent=43, resets_at=None)
    ag["windows"][3].update(used_percent=100, resets_at=deadline)
    quota["clis"]["codex"] = {"enabled": True, "instances": [
        {"id": 1, "authenticated": True, "available": True, "windows": [
            {"label": "5h", "used_percent": 10, "resets_at": deadline},
        ]},
    ]}
    syncer = MagicMock()
    activity = {}
    tracker = {"agents": {"ag": {"kind": "antigravity", "token": "ag", "feature_key": "ag"}}}
    native = MagicMock(return_value={"state": "working"})
    monkeypatch.setattr(publisher, "read_launch_status", native)
    for pane, expected, blocked in [
        ("? for shortcuts               accept-edits · Gemini 4 Neon · medium\n", neon, False),
        (None, neon, False),
        ("? for shortcuts    accept-edits · Claude Opus 5.5 · high\n> draft", neon, False),
        ("? for shortcuts    accept-edits · Claude Sonnet 5.5 · low", sonnet, True),
        ("? for shortcuts    accept-edits · Gemini 4 Neon · medium", neon, False),
    ]:
        transfer.reset_mock()
        snapshot = publish_agent_status_tick(
            tracker, [session], now=now, state_dir=tmp_path, activity_state=activity,
            tmux_has_session=lambda _: True, capture_pane=lambda _: pane,
            outline_sync=syncer, rate_limit_status=quota, harness_rates=[],
        )
        row = snapshot["by_tmux"][name]
        banner = syncer.sync.call_args.kwargs["rate_limit_timers"][name]
        tile = json.loads((tmp_path / "model_status_bar.json").read_text())["providers"][0]["agents"][0]
        assert (row["phase"] == "RATE") is blocked, pane
        assert row.get("rate_speech_deadline") == (deadline if blocked else None), pane
        assert row["queued_reset_at"] == (
            datetime.fromtimestamp(deadline, timezone.utc).isoformat() if blocked else ""
        ), pane
        assert (banner.limited, banner.deadline) == (blocked, deadline if blocked else 0), pane
        assert (tile["model"], tile["phase"]) == (expected, row["phase"]), pane
        assert transfer.call_count == int(blocked), pane
        assert "observed_model" not in session and session["launch_env"]["CODEX_AGENT_MODEL_NAME"] == opus
    native.return_value = {"state": "idle"}
    transfer.reset_mock()
    publish_agent_status_tick(
        tracker, [session], now=now, state_dir=tmp_path, activity_state=activity,
        tmux_has_session=lambda _: True, capture_pane=lambda _: "? for shortcuts    accept-edits · Claude Sonnet 5.5 · low",
        outline_sync=syncer, rate_limit_status=quota, harness_rates=[],
    )
    transfer.assert_not_called()
    print(None)


def test_antigravity_live_pool_is_per_session_and_ignores_model_mentions():
    """Scope observations to one terminal and honor genuine Gemini exhaustion.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = datetime.now(timezone.utc)
    quota = _antigravity_pools_quota(now.timestamp())
    windows = quota["clis"]["antigravity"]["windows"]
    windows[0]["used_percent"] = 100
    windows[2]["used_percent"] = 15
    sessions = [
        {"id": "one", "tmux_name": "acc-antigravity-one", "kind": "antigravity",
         "observed_model": "gemini-4-neon-medium"},
        {"id": "two", "tmux_name": "acc-antigravity-two", "kind": "antigravity",
         "observed_model": "claude-opus-5-5-medium"},
    ]
    panes = {
        "acc-antigravity-one": "accept-edits · Claude Opus 5.5 · medium",
        "acc-antigravity-two": "? for shortcuts    accept-edits · Gemini 4 Hydrogen · low",
    }
    activity = {}
    for step, expected in [("selected", {"two"}), ("replacement", {"one", "two"})]:
        if step == "replacement":
            sessions[0]["id"] = "fresh"
            panes["acc-antigravity-one"] = "Example · Claude Opus 5.5 · medium"
            panes["acc-antigravity-two"] = "? for shortcuts    accept-edits · unknown · medium"
        entries = build_agent_status_entries(
            {"agents": {}}, sessions, now=now, activity_state=activity,
            capture_pane=panes.get, tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
            rate_limit_status=quota,
        )
        assert len(entries) == 2, step
        assert {row.tmux_name.removeprefix("acc-antigravity-") for row in entries
                if row.phase == "RATE"} == expected, step
    print(None)
