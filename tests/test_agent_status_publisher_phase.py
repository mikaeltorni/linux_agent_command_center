"""test_agent_status_publisher checks: phase scenarios (split from tests/test_agent_status_publisher.py)."""

from __future__ import annotations
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock
import pytest
import agent_status_publisher as publisher
from agent_phase_resolve import PHASE_ATTN, PHASE_DONE, PHASE_DRAFT, PHASE_INTERRUPTED, PHASE_RUNNING, PHASE_STOPPED, codex_footer_elapsed_seconds, live_text_box_draft_text, live_text_box_has_draft, live_text_box_present, pane_has_active_goal, pane_turn_completed, pane_turn_in_progress
from lifecycle_common import resolve_lifecycle_decision, resolve_lifecycle_phase
from agent_activity_age import GOAL_TIMER_RGB, RUN_TIMER_RGB, activity_ages_for_entries
from agent_work_history import WORK_HISTORY_FILENAME, WorkHistory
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
            "launch_env": {"ACC_FEATURE_KEY": "fk"},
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
         "launch_env": {"ACC_FEATURE_KEY": "fk-finished", "ACC_CODEX_INSTANCE": "1"}},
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


def test_native_codex_turn_keeps_status_and_clock_through_redraws(tmp_path):
    """A proven JSONL turn outlives quiet panes and old completion footers."""
    now = _now()
    started = now - timedelta(minutes=30)
    agent = {"token": "run", "kind": "codex", "feature_key": "fk",
             "active_turn": True, "active_turn_id": "native-turn",
             "active_started_at": started.isoformat()}
    registry = [{"id": "session", "kind": "codex", "tmux_name": "acc-codex-run",
                 "launch_env": {"ACC_FEATURE_KEY": "fk"}}]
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
    import window_selector
    from acc_window_index import IndexedWindow, publish_window_index
    from kitty_outline_helper import ReadyGlowJournal

    monkeypatch.setattr(publisher, "remember_finished_cli_windows", MagicMock())
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", lambda: {})
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    now = _now()
    stamp = now.isoformat()
    name = "acc-codex-boot"
    registry = [{"id": "boot-session", "kind": "codex", "tmux_name": name,
                 "launch_env": {"ACC_FEATURE_KEY": "boot-test"}}]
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
    windows = [IndexedWindow(name, 1, 98765, 0, 0, 0, 800, 600)]
    publish_window_index(windows, tmp_path / "outline_window_index.json")
    desktop = MagicMock(return_value=MagicMock(returncode=0, stdout="0"))
    status = window_selector.main(["--next-unviewed"], which=lambda _name: "xdotool", run=desktop)
    viewed = tmp_path / "window-cycle-viewed.json"
    assert status == (0 if unread else 1)
    assert (json.loads(viewed.read_text()) if viewed.exists() else {}) == ({"boot-session": stamp} if unread else {})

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
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(state_dir))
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
                 "VIBE_HOME": str(vibe_home), "ACC_WORKFLOW_FILE": str(plan), "ACC_FEATURE_KEY": name,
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
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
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

    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", lambda: {})
    monkeypatch.setattr(publisher, "announce_finished_transition", MagicMock())
    name = "acc-vibe-native-spinner"
    registry = [{"id": name, "kind": "vibe", "tmux_name": name,
                 "launch_env": {"ACC_FEATURE_KEY": name}}]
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
