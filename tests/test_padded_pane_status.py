"""Regression checks for compact agent displays in tall tmux panes."""

from datetime import datetime, timedelta, timezone

import pytest

from acc_model_status_bar import build_model_status_payload
from agent_activity_age import activity_ages_for_entries
from agent_phase_resolve import (
    codex_footer_elapsed_seconds,
    pane_completed_footer,
    pane_turn_in_progress,
    resolve_lifecycle_decision,
)
from agent_status_publisher import build_agent_status_entries, build_status_snapshot
from agent_work_history import WorkHistory


NOW = datetime(2026, 10, 7, 13, 45, tzinfo=timezone.utc)
WAITING = (
    '◆ Subagent running: “goal plan writer” · Running (grok-4.7)\n'
    '⠋ Waiting for subagent… 1m31s                             1m31s ⇣1.79k\n'
    '❯\n'
    'Grok 4.7 (high) · always-approve · 1.8K / 256K (1%) · ctrl+o transcript\n'
)


@pytest.mark.parametrize("padding", [0, 15, 80])
@pytest.mark.parametrize("footer", [
    "⠋ Waiting for subagent… 1m31s                    1m31s ⇣1.79k",
    "⠸ Thinking… 15s                                5m5s ⇣79.7k [stop]",
    "⠋ Responding… 0.4s                             5m47s ⇣103k [stop]",
    "⠧ Running tool… 1m 4s                          6m12s ⇣103k [stop]",
    "⠦ Subagent (goal plan writer): Thinking… 2m41s   2m41s ⇣1.48k [stop]",
    "✻ Lollygagging… (52s · ↓ 1.0k tokens · thinking …)",
    "• Working (17s • esc to interrupt)",
])
def test_padded_live_footer_stays_running(padding, footer):
    """Keep positive footer evidence visible above trailing pane padding.

    Parameters: padding - number of blank trailing rows; footer - live marker.
    Returns: None.
    """
    print(f"padding={padding} footer={footer}")
    pane = f"Transcript\n{footer}\n❯\n" + " \t\n" * padding
    assert pane_turn_in_progress(pane) is True
    decision = resolve_lifecycle_decision(
        alive=True, active_turn=False, pane_text=pane,
        last_activity_at=NOW - timedelta(minutes=5), now=NOW,
    )
    assert (decision.phase, decision.reason) == ("RUNNING", "in-flight-footer")
    print(None)


@pytest.mark.parametrize("pane", [
    "", " \t\n" * 80,
    "◆ Done in 4m 12s\n❯\n" + "\n" * 80,
    "┃ ◆ Thinking…\n❯\n" + "\n" * 80,
    "⠋ Waiting for subagent… 1m31s\n" + "older transcript\n" * 16 + "❯\n" + "\n" * 80,
    "⠋ Waiting for subagent… 1m31s\n" + "\n" * 16 + "❯\n" + "\n" * 80,
    "• Working (2m 3s • esc to interrupt)\n" + "older transcript\n" * 16 + "❯\n" + "\n" * 80,
])
def test_old_or_finished_footer_does_not_fake_a_run(pane):
    """Exclude absent, finished, and historical live markers after trimming.

    Parameters: pane - empty, idle or historical pane text.
    Returns: None.
    """
    print(f"pane={pane}")
    assert pane_turn_in_progress(pane) is False
    assert pane_completed_footer(pane) == ""
    assert codex_footer_elapsed_seconds(pane) is None
    decision = resolve_lifecycle_decision(
        alive=True, pane_text=pane,
        last_activity_at=NOW - timedelta(minutes=5), now=NOW,
    )
    assert decision.phase == "DONE"
    print(None)


@pytest.mark.parametrize("padding", [0, 80])
@pytest.mark.parametrize("completed", [False, True])
def test_padded_footer_readers_agree_on_latest_marker(padding, completed):
    """Share the normalized tail while preserving latest-marker precedence.

    Parameters: padding - trailing blank rows; completed - final marker wins.
    Returns: None.
    """
    print(f"padding={padding} completed={completed}")
    working = "• Working (2m 3s • esc to interrupt)"
    done = "─ Worked for 2m 3s ─"
    markers = [working, done] if completed else [done, working]
    pane = "\n".join(markers) + "\n›\n" + " \t\n" * padding
    assert pane_turn_in_progress(pane) is (not completed)
    assert pane_completed_footer(pane) == (done if completed else "")
    assert codex_footer_elapsed_seconds(pane) == (None if completed else 123)
    print(None)


@pytest.mark.parametrize("pane, expected", [
    ("❯ Write a follow-up\n" + "\n" * 80, "DRAFT"),
    ("Selected model is at capacity\n❯\n" + "\n" * 80, "STOPPED"),
])
def test_padded_idle_draft_and_blocked_statuses(pane, expected):
    """Preserve terminal-local draft and capacity status with padded output.

    Parameters: pane - idle draft or blocked text; expected - required phase.
    Returns: None.
    """
    print(f"pane={pane} expected={expected}")
    decision = resolve_lifecycle_decision(
        alive=True, pane_text=pane,
        last_activity_at=NOW - timedelta(minutes=5), now=NOW,
    )
    assert decision.phase == expected
    print(None)


def test_waiting_grok_publishes_running_count_and_clock(tmp_path, monkeypatch):
    """Publish an active quiet Grok wait, keep its clock, and settle after work.

    Parameters: tmp_path - fresh history directory; monkeypatch - metadata isolation.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import acc_model_status_bar

    monkeypatch.setattr(acc_model_status_bar, "_PROJECT_CACHE", {})
    monkeypatch.delenv("PHRASE_AUTOMATION_NOTES_FILE", raising=False)
    registry = [{
        "id": "padded-grok", "kind": "grok", "tmux_name": "acc-grok-padded",
        "created_at": (NOW - timedelta(minutes=5)).isoformat(),
        "launch_env": {
            "CODEX_AGENT_FEATURE_KEY": "padded-feature",
            "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "padded-note",
        },
    }]
    state = {"agents": {"padded-grok": {
        "token": "padded-grok", "kind": "grok", "feature_key": "padded-feature",
        "active_turn": False, "started_at": (NOW - timedelta(minutes=5)).isoformat(),
    }}}
    history = WorkHistory.load(state_dir=tmp_path)
    activity = {}
    for seconds, pane, expected_phase, expected_count in [
        (0, WAITING + "\n" * 80, "RUNNING", 1),
        (180, WAITING + "\n" * 80, "RUNNING", 1),
        (181, "◆ Done in 4m 12s\n❯\n" + "\n" * 80, "DONE", 0),
        (200, "◆ Done in 4m 12s\n❯\n" + "\n" * 80, "DONE", 0),
    ]:
        current = NOW + timedelta(seconds=seconds)
        entries = build_agent_status_entries(
            state, registry, now=current, capture_pane=lambda _name: pane,
            tmux_has_session=lambda _name: True, tmux_session_starts=lambda: {},
            activity_state=activity, work_history=history,
        )
        assert entries[0].phase == expected_phase
        snapshot = build_status_snapshot(entries, now=current)
        row = snapshot["by_note_id"]["padded-note"]
        assert row["run_active"] is bool(expected_count)
        payload = build_model_status_payload(entries, registry, now=current)
        assert payload["total_running"] == expected_count
        assert payload["providers"][0]["running"] == expected_count
        banner = activity_ages_for_entries(snapshot["entries"])["padded-note"]
        assert banner.running is bool(expected_count)
        if expected_count:
            assert entries[0].phase_reason == "in-flight-footer"
            assert entries[0].run_started_at == NOW
            assert "ago" not in banner.text(now=current.timestamp())
        else:
            assert entries[0].run_started_at is None
    print(None)


def test_codex_footer_effort_reads_rule_separated_status_row():
    """Read the live reasoning effort from a rule-separated Codex footer.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from agent_phase_resolve import codex_footer_reasoning_effort

    rule_pane = (
        "› Ask Codex to do anything\n"
        + "─" * 80 + "\n"
        + "  GPT-6.3-Astra low · Context 69% left · 168K used\n"
        + "  ← for agents · ? for shortcuts"
    )
    assert codex_footer_reasoning_effort(rule_pane) == "low"
    blank_pane = (
        "› Ask Codex to do anything\n\n"
        "  GPT-6.2 Sol xhigh · Context 40% left\n"
    )
    assert codex_footer_reasoning_effort(blank_pane) == "xhigh"
    output_gap = (
        "› Ask Codex to do anything\n"
        "agent printed some plain output\n"
        "  GPT-6.3-Astra low · Context 69% left\n"
    )
    assert codex_footer_reasoning_effort(output_gap) == ""
    print(None)
