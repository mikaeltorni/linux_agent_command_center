"""Tests for stale-pane STOPPED detection and Kokoro TTS delegation."""

from __future__ import annotations

from datetime import datetime, timezone

from stale_pane_monitor import (
    STOPPED_RUN_PHASE,
    stale_pane_message,
    update_stopped_agents_from_panes,
)

NOW = datetime(2026, 7, 10, 12, 0, 0, tzinfo=timezone.utc)


def test_stale_pane_message_matches_capacity_and_limit_reset():
    assert stale_pane_message("Selected model is at capacity") == "Selected model is at capacity"
    assert stale_pane_message("Please stop and wait for limit to reset now") == (
        "Please stop and wait for limit to reset now"
    )
    assert stale_pane_message("Working on your task") is None


def test_update_stopped_agents_publishes_phase_and_delegates_tts_once():
    state = {
        "agents": {
            "tok-1": {
                "token": "tok-1",
                "feature_key": "feat-abc",
                "voice": "af_kore",
                "codex_home": "/tmp/.grok",
                "project_name": "Demo",
                "active_turn": True,
            }
        },
        "stopped_announcements": {},
    }
    registry = [
        {
            "tmux_name": "acc-grok-demo01",
            "launch_env": {"CODEX_AGENT_FEATURE_KEY": "feat-abc"},
        }
    ]
    tts_calls: list[list[str]] = []

    def capture(_tmux_name: str) -> str:
        return "Selected model is at capacity"

    def fake_has_session(name: str) -> bool:
        return name == "acc-grok-demo01"

    announced = update_stopped_agents_from_panes(
        state,
        registry,
        now=NOW,
        capture_pane=capture,
        tmux_has_session=fake_has_session,
        run_agent_tts=lambda args: tts_calls.append(list(args)) or 0,
        agent_tts_available=lambda: True,
    )
    agent = state["agents"]["tok-1"]
    assert agent["run_phase"] == STOPPED_RUN_PHASE
    assert "capacity" in agent["stopped_reason"].lower()
    assert announced == 1
    assert tts_calls[0][0] == "voice"
    assert "stopped" in tts_calls[0][tts_calls[0].index("--text") + 1].lower()

    announced_again = update_stopped_agents_from_panes(
        state,
        registry,
        now=NOW,
        capture_pane=capture,
        tmux_has_session=fake_has_session,
        run_agent_tts=lambda args: tts_calls.append(list(args)) or 0,
        agent_tts_available=lambda: True,
    )
    assert announced_again == 0
    assert len(tts_calls) == 1


def test_update_stopped_agents_clears_phase_when_pane_recovers():
    state = {
        "agents": {
            "tok-2": {
                "token": "tok-2",
                "feature_key": "feat-clear",
                "run_phase": STOPPED_RUN_PHASE,
                "stopped_reason": "Selected model is at capacity",
                "stopped_at": NOW.isoformat(),
            }
        }
    }
    registry = [
        {
            "tmux_name": "acc-grok-clear1",
            "launch_env": {"CODEX_AGENT_FEATURE_KEY": "feat-clear"},
        }
    ]

    update_stopped_agents_from_panes(
        state,
        registry,
        now=NOW,
        capture_pane=lambda _name: "Working normally",
        tmux_has_session=lambda name: name == "acc-grok-clear1",
        run_agent_tts=lambda _args: 0,
        agent_tts_available=lambda: True,
    )
    agent = state["agents"]["tok-2"]
    assert "run_phase" not in agent
    assert "stopped_reason" not in agent