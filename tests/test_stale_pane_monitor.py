"""Tests for stale-pane STOPPED detection and Kokoro TTS delegation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from stale_pane_monitor import (
    INTERRUPTED_RUN_PHASE,
    STOPPED_RUN_PHASE,
    interrupted_pane_message,
    parse_tmux_session_starts,
    stale_pane_message,
    update_stopped_agents_from_panes,
)

NOW = datetime(2026, 7, 10, 12, 0, 0, tzinfo=timezone.utc)


def test_interrupted_pane_message_matches_conversation_interrupted_banner():
    text = (
        "Conversation interrupted - tell the model what to do differently. "
        "Something went wrong? Hit `/feedback` to report the issue."
    )
    assert interrupted_pane_message(text) == text
    assert stale_pane_message(text) is None


def test_interrupted_pane_message_matches_banner_immediately_before_text_box():
    banner = (
        "■ Conversation interrupted - tell the model what to do differently. "
        "Something went wrong? Hit `/feedback` to report the issue."
    )
    pane = f"{banner}\n\n\n› \n\n  gpt-6-astra high · Context 43% left"
    assert interrupted_pane_message(pane) == banner
    assert stale_pane_message(pane) is None


def test_interrupted_pane_message_ignores_historical_banner_above_newer_content():
    pane = (
        "■ Conversation interrupted - tell the model what to do differently. "
        "Something went wrong? Hit `/feedback` to report the issue.\n"
        "\n"
        "› continue\n"
        "\n"
        "• Continuing the Git verification now.\n"
        "\n"
        "• You have 2 usage limit resets available. Run /usage to use one.\n"
        "\n"
        "› Implement {feature}\n"
        "\n"
        "  gpt-6-astra high · Context 43% left\n"
    )
    assert interrupted_pane_message(pane) is None


def test_interrupted_pane_message_ignores_banner_once_assistant_resumes_after_continue():
    pane = (
        "■ Conversation interrupted - tell the model what to do differently.\n"
        "\n"
        "› continue\n"
        "\n"
        "• Continuing the Git verification now. No commit had started.\n"
    )
    assert interrupted_pane_message(pane) is None


def test_interrupted_pane_message_skips_usage_notice_between_banner_and_prompt():
    banner = (
        "■ Conversation interrupted - tell the model what to do differently. "
        "Something went wrong? Hit `/feedback` to report the issue."
    )
    pane = (
        f"{banner}\n"
        "\n"
        "• You have 2 usage limit resets available. Run /usage to use one.\n"
        "\n"
        "› \n"
    )
    assert interrupted_pane_message(pane) == banner


def test_update_stopped_agents_clears_interrupted_when_banner_leaves_pre_prompt():
    state = {
        "agents": {
            "tok-hist": {
                "token": "tok-hist",
                "feature_key": "feat-hist",
                "run_phase": INTERRUPTED_RUN_PHASE,
                "stopped_reason": "Conversation interrupted",
                "stopped_at": NOW.isoformat(),
            }
        }
    }
    registry = [
        {
            "tmux_name": "acc-codex-hist01",
            "launch_env": {"CODEX_AGENT_FEATURE_KEY": "feat-hist"},
        }
    ]
    recovered_pane = (
        "■ Conversation interrupted - tell the model what to do differently.\n"
        "\n"
        "› continue\n"
        "\n"
        "• Continuing the work now.\n"
        "\n"
        "› \n"
    )
    update_stopped_agents_from_panes(
        state,
        registry,
        now=NOW,
        capture_pane=lambda _name: recovered_pane,
        tmux_has_session=lambda name: name == "acc-codex-hist01",
        run_agent_tts=lambda _args: 0,
        agent_tts_available=lambda: True,
    )
    agent = state["agents"]["tok-hist"]
    assert "run_phase" not in agent
    assert "stopped_reason" not in agent


def test_stale_pane_message_matches_capacity_and_limit_reset():
    assert stale_pane_message("Selected model is at capacity") == "Selected model is at capacity"
    assert stale_pane_message("Please stop and wait for limit to reset now") == (
        "Please stop and wait for limit to reset now"
    )
    assert stale_pane_message("Working on your task") is None


def test_stale_pane_message_ignores_chat_bullet_reason_lines():
    assert stale_pane_message("• Reason: ❯ 1. Stop and wait for limit to reset") is None
    assert stale_pane_message("• Dedupe is written only after run_agent_tts returns 0") is None


def test_stale_pane_message_accepts_cli_menu_line_without_bullet_prefix():
    assert stale_pane_message("❯ 1. Stop and wait for limit to reset") == (
        "❯ 1. Stop and wait for limit to reset"
    )


def test_stale_pane_message_ignores_numbered_test_excerpt_lines():
    assert stale_pane_message('19          "Please stop and wait for limit to reset now"') is None
    assert stale_pane_message(
        '27          "\\"stop and wait for limit to reset\\". we should make it STOPPED "'
    ) is None


def test_stale_pane_message_ignores_long_prompt_lines_that_quote_phrases():
    long_prompt = (
        "Fix stale like \"Selected model is at capacity\", or "
        "\"stop and wait for limit to reset\". we should make it STOPPED "
        + ("x" * 200)
    )
    assert stale_pane_message(long_prompt) is None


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
        now=NOW + timedelta(hours=2),
        capture_pane=capture,
        tmux_has_session=fake_has_session,
        run_agent_tts=lambda args: tts_calls.append(list(args)) or 0,
        agent_tts_available=lambda: True,
    )
    assert announced_again == 0
    assert len(tts_calls) == 1


def test_update_stopped_agents_rearms_tts_after_pane_recovers():
    """The same stop reason is new only after the pane genuinely recovers."""
    state = {
        "agents": {
            "tok-rearm": {
                "token": "tok-rearm",
                "feature_key": "feat-rearm",
                "voice": "af_kore",
                "project_name": "Demo",
            }
        }
    }
    registry = [
        {
            "tmux_name": "acc-grok-rearm1",
            "launch_env": {"CODEX_AGENT_FEATURE_KEY": "feat-rearm"},
        }
    ]
    pane_text = "Selected model is at capacity"
    tts_calls: list[list[str]] = []
    tracker_logs: list[str] = []

    def update(at: datetime) -> int:
        return update_stopped_agents_from_panes(
            state,
            registry,
            now=at,
            capture_pane=lambda _name: pane_text,
            tmux_has_session=lambda name: name == "acc-grok-rearm1",
            run_agent_tts=lambda args: tts_calls.append(list(args)) or 0,
            agent_tts_available=lambda: True,
            append_log=tracker_logs.append,
        )

    assert update(NOW) == 1
    assert update(NOW + timedelta(hours=2)) == 0

    pane_text = "Working normally"
    assert update(NOW + timedelta(hours=3)) == 0
    assert "run_phase" not in state["agents"]["tok-rearm"]
    assert any("stopped tts rearmed" in line for line in tracker_logs)

    pane_text = "Selected model is at capacity"
    assert update(NOW + timedelta(hours=4)) == 1
    assert len(tts_calls) == 2


def test_update_stopped_agents_reannounces_when_stop_reason_changes():
    """A materially different blocker is a new state worth announcing."""
    state = {
        "agents": {
            "tok-change": {
                "token": "tok-change",
                "feature_key": "feat-change",
                "voice": "af_kore",
                "project_name": "Demo",
            }
        }
    }
    registry = [
        {
            "tmux_name": "acc-grok-change1",
            "launch_env": {"CODEX_AGENT_FEATURE_KEY": "feat-change"},
        }
    ]
    pane_text = "Selected model is at capacity"
    tts_calls: list[list[str]] = []

    def update(at: datetime) -> int:
        return update_stopped_agents_from_panes(
            state,
            registry,
            now=at,
            capture_pane=lambda _name: pane_text,
            tmux_has_session=lambda name: name == "acc-grok-change1",
            run_agent_tts=lambda args: tts_calls.append(list(args)) or 0,
            agent_tts_available=lambda: True,
        )

    assert update(NOW) == 1
    pane_text = "❯ 1. Stop and wait for limit to reset"
    assert update(NOW + timedelta(minutes=1)) == 1
    assert len(tts_calls) == 2


def test_update_stopped_agents_capture_failure_does_not_rearm_tts():
    """A failed pane observation is not evidence that the blocker recovered."""
    state = {
        "agents": {
            "tok-capture": {
                "token": "tok-capture",
                "feature_key": "feat-capture",
                "voice": "af_kore",
                "project_name": "Demo",
            }
        }
    }
    registry = [
        {
            "tmux_name": "acc-grok-capture1",
            "launch_env": {"CODEX_AGENT_FEATURE_KEY": "feat-capture"},
        }
    ]
    pane_text: str | None = "Selected model is at capacity"
    tts_calls: list[list[str]] = []

    def update(at: datetime) -> int:
        return update_stopped_agents_from_panes(
            state,
            registry,
            now=at,
            capture_pane=lambda _name: pane_text,
            tmux_has_session=lambda name: name == "acc-grok-capture1",
            run_agent_tts=lambda args: tts_calls.append(list(args)) or 0,
            agent_tts_available=lambda: True,
        )

    assert update(NOW) == 1
    pane_text = None
    assert update(NOW + timedelta(minutes=1)) == 0
    assert state["agents"]["tok-capture"]["run_phase"] == STOPPED_RUN_PHASE

    pane_text = "Selected model is at capacity"
    assert update(NOW + timedelta(hours=2)) == 0
    assert len(tts_calls) == 1


def test_update_stopped_agents_speaks_model_and_project_like_start_finish():
    """STOPPED speech must match the canonical ``<model>. Project <name> ...`` shape.

    Regression: the stopped path hand-built ``f"{project_name} stopped."`` and
    dropped the model prefix every other announcement carries, so a blocked run
    was announced as a bare folder name ("mk stopped") with no way to tell which
    model had stalled.
    """
    state = {
        "agents": {
            "tok-1": {
                "token": "tok-1",
                "feature_key": "feat-abc",
                "voice": "af_bella",
                "project_name": "mk",
                "model_name": "GPT 6 Astra",
                "active_turn": True,
            }
        },
        "stopped_announcements": {},
    }
    registry = [
        {
            "tmux_name": "acc-codex-mk01",
            "launch_env": {"CODEX_AGENT_FEATURE_KEY": "feat-abc"},
        }
    ]
    tts_calls: list[list[str]] = []

    announced = update_stopped_agents_from_panes(
        state,
        registry,
        now=NOW,
        capture_pane=lambda _n: "Selected model is at capacity",
        tmux_has_session=lambda name: name == "acc-codex-mk01",
        run_agent_tts=lambda args: tts_calls.append(list(args)) or 0,
        agent_tts_available=lambda: True,
    )

    assert announced == 1
    spoken = tts_calls[0][tts_calls[0].index("--text") + 1]
    # Model prefix first, exactly like "GPT 5 point 5. Project X started".
    assert spoken.startswith("GPT 6 Astra. ")
    assert "Project mk stopped" in spoken
    assert "capacity" in spoken.lower()


def test_update_stopped_agents_speech_omits_model_prefix_when_unknown():
    """Agents with no recorded model still get the canonical project wording."""
    state = {
        "agents": {
            "tok-1": {
                "token": "tok-1",
                "feature_key": "feat-abc",
                "voice": "af_bella",
                "project_name": "Demo",
                "active_turn": True,
            }
        },
        "stopped_announcements": {},
    }
    registry = [
        {
            "tmux_name": "acc-codex-demo01",
            "launch_env": {"CODEX_AGENT_FEATURE_KEY": "feat-abc"},
        }
    ]
    tts_calls: list[list[str]] = []

    update_stopped_agents_from_panes(
        state,
        registry,
        now=NOW,
        capture_pane=lambda _n: "Selected model is at capacity",
        tmux_has_session=lambda name: name == "acc-codex-demo01",
        run_agent_tts=lambda args: tts_calls.append(list(args)) or 0,
        agent_tts_available=lambda: True,
    )

    spoken = tts_calls[0][tts_calls[0].index("--text") + 1]
    assert spoken.startswith("Project Demo stopped")


def test_update_stopped_agents_passes_resolved_workspace_to_tts():
    """The agent's workspace is resolved headlessly and handed to agent-tts.

    The tmux monitor runs without DISPLAY, so agent-tts cannot probe the desktop
    for a workspace. The monitor therefore resolves the project's workspace from
    the notes catalog and passes it explicitly.
    """
    state = {
        "agents": {
            "tok-1": {
                "token": "tok-1",
                "feature_key": "feat-abc",
                "voice": "af_bella",
                "project_name": "Agent command center",
                "project_path": "/home/mk/projects/agent_command_center",
                "model_name": "GPT 6 Astra",
                "active_turn": True,
            }
        },
        "stopped_announcements": {},
    }
    registry = [
        {
            "tmux_name": "acc-codex-acc01",
            "launch_env": {"CODEX_AGENT_FEATURE_KEY": "feat-abc"},
        }
    ]
    tts_calls: list[list[str]] = []

    update_stopped_agents_from_panes(
        state,
        registry,
        now=NOW,
        capture_pane=lambda _n: "Selected model is at capacity",
        tmux_has_session=lambda name: name == "acc-codex-acc01",
        run_agent_tts=lambda args: tts_calls.append(list(args)) or 0,
        agent_tts_available=lambda: True,
        resolve_agent_workspace=lambda _agent, _rows: "4",
    )

    args = tts_calls[0]
    assert "--workspace" in args
    assert args[args.index("--workspace") + 1] == "4"


def test_update_stopped_agents_sends_empty_workspace_when_unresolved():
    """An unresolvable workspace still passes the flag so TTS says 'unknown'.

    Passing an explicit empty value stops agent-tts from falling back to probing
    the *focused* desktop workspace, which would name wherever the human happens
    to be looking rather than where the agent is.
    """
    state = {
        "agents": {
            "tok-1": {
                "token": "tok-1",
                "feature_key": "feat-abc",
                "voice": "af_bella",
                "project_name": "mk",
                "project_path": "/home/mk",
                "active_turn": True,
            }
        },
        "stopped_announcements": {},
    }
    registry = [
        {
            "tmux_name": "acc-codex-mk01",
            "launch_env": {"CODEX_AGENT_FEATURE_KEY": "feat-abc"},
        }
    ]
    tts_calls: list[list[str]] = []

    update_stopped_agents_from_panes(
        state,
        registry,
        now=NOW,
        capture_pane=lambda _n: "Selected model is at capacity",
        tmux_has_session=lambda name: name == "acc-codex-mk01",
        run_agent_tts=lambda args: tts_calls.append(list(args)) or 0,
        agent_tts_available=lambda: True,
        resolve_agent_workspace=lambda _agent, _rows: "",
    )

    args = tts_calls[0]
    assert "--workspace" in args
    assert args[args.index("--workspace") + 1] == ""


def test_update_stopped_agents_publishes_interrupted_and_announces_it():
    """Publish the interruption and delegate its first announcement.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    state = {
        "agents": {
            "tok-int": {
                "token": "tok-int",
                "feature_key": "feat-int",
                "voice": "af_kore",
                "project_name": "Demo",
            }
        },
        "stopped_announcements": {},
    }
    registry = [
        {
            "tmux_name": "acc-grok-int01",
            "launch_env": {"CODEX_AGENT_FEATURE_KEY": "feat-int"},
        }
    ]
    tts_calls: list[list[str]] = []

    announced = update_stopped_agents_from_panes(
        state,
        registry,
        now=NOW,
        capture_pane=lambda _n: (
            "Conversation interrupted - tell the model what to do differently."
        ),
        tmux_has_session=lambda name: name == "acc-grok-int01",
        run_agent_tts=lambda args: tts_calls.append(list(args)) or 0,
        agent_tts_available=lambda: True,
    )
    agent = state["agents"]["tok-int"]
    assert agent["run_phase"] == INTERRUPTED_RUN_PHASE
    assert announced == 1
    assert len(tts_calls) == 1
    assert "interrupted" in tts_calls[0][tts_calls[0].index("--text") + 1].lower()

    print(None)

def test_update_stopped_agents_retries_tts_after_failure_without_recording_dedupe():
    state = {
        "agents": {
            "tok-fail": {
                "token": "tok-fail",
                "feature_key": "feat-fail",
                "voice": "af_kore",
                "project_name": "Demo",
            }
        },
        "stopped_announcements": {},
    }
    registry = [
        {
            "tmux_name": "acc-grok-fail01",
            "launch_env": {"CODEX_AGENT_FEATURE_KEY": "feat-fail"},
        }
    ]
    calls = 0

    def failing_tts(_args):
        nonlocal calls
        calls += 1
        return 1

    capture = lambda _n: "Selected model is at capacity"
    has_session = lambda name: name == "acc-grok-fail01"
    kwargs = dict(
        capture_pane=capture,
        tmux_has_session=has_session,
        run_agent_tts=failing_tts,
        agent_tts_available=lambda: True,
    )

    assert update_stopped_agents_from_panes(state, registry, now=NOW, **kwargs) == 0
    assert state["stopped_announcements"] == {}
    assert calls == 1

    assert update_stopped_agents_from_panes(state, registry, now=NOW, **kwargs) == 0
    assert calls == 2


def test_update_stopped_agents_reannounces_when_already_stopped_but_never_spoken():
    state = {
        "agents": {
            "tok-retry": {
                "token": "tok-retry",
                "feature_key": "feat-retry",
                "voice": "af_kore",
                "project_name": "Demo",
                "run_phase": STOPPED_RUN_PHASE,
                "stopped_reason": "Selected model is at capacity",
                "stopped_at": NOW.isoformat(),
            }
        },
        "stopped_announcements": {},
    }
    registry = [
        {
            "tmux_name": "acc-grok-retry1",
            "launch_env": {"CODEX_AGENT_FEATURE_KEY": "feat-retry"},
        }
    ]
    tts_calls: list[list[str]] = []

    announced = update_stopped_agents_from_panes(
        state,
        registry,
        now=NOW,
        capture_pane=lambda _n: "Selected model is at capacity",
        tmux_has_session=lambda name: name == "acc-grok-retry1",
        run_agent_tts=lambda args: tts_calls.append(list(args)) or 0,
        agent_tts_available=lambda: True,
    )
    assert announced == 1
    assert state["agents"]["tok-retry"]["stopped_tts_at"] == NOW.isoformat()
    assert len(state["stopped_announcements"]) == 1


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


def test_tmux_session_starts_are_read_as_utc_instants():
    """The window's own start instant times how old the window itself is."""
    output = "acc-codex-s1\t1700000000\nacc-claude-s2\t1700000600\n"

    starts = parse_tmux_session_starts(output)

    assert starts["acc-codex-s1"] == datetime.fromtimestamp(
        1700000000, tz=timezone.utc
    )
    assert starts["acc-claude-s2"] == datetime.fromtimestamp(
        1700000600, tz=timezone.utc
    )


def test_non_acc_and_unparsable_session_rows_are_skipped():
    """Foreign sessions and junk epochs must not invent a terminal start."""
    output = (
        "work\t1700000000\n"
        "acc-codex-bad\tnot-an-epoch\n"
        "acc-codex-empty\t\n"
        "acc-codex-zero\t0\n"
        "acc-codex-ok\t1700000000\n"
        "acc-codex-noseparator 1700000000\n"
    )

    starts = parse_tmux_session_starts(output)

    assert list(starts) == ["acc-codex-ok"]


def test_no_tmux_output_yields_no_starts():
    """An unavailable probe leaves every start unknown, not fresh."""
    assert parse_tmux_session_starts("") == {}



def test_live_session_discovery_uses_one_probe_for_large_saved_registry(monkeypatch):
    """Closed bookmarks must not each spawn a tmux process on every tick."""
    from types import SimpleNamespace
    import stale_pane_monitor as monitor

    calls = []
    def run(argv, **kwargs):
        calls.append(argv)
        return SimpleNamespace(returncode=0, stdout="acc-live\t1700000000\nother\t1700000000\n")

    monkeypatch.setattr(monitor.shutil, "which", lambda _: "/usr/bin/tmux")
    monkeypatch.setattr(monitor.subprocess, "run", run)
    rows = [{"tmux_name": f"acc-closed-{i}"} for i in range(1200)]
    rows += [{"tmux_name": "acc-live"}, {"tmux_name": "acc-live"}]
    assert monitor.list_live_acc_tmux_names(rows) == ["acc-live"]
    assert len(calls) == 1
    assert calls[0][1] == "list-sessions"


def test_live_session_discovery_preserves_injected_probe_and_deduplicates():
    from stale_pane_monitor import list_live_acc_tmux_names

    calls = []
    def probe(name):
        calls.append(name)
        return name == "acc-live"

    rows = [{"tmux_name": name} for name in ["acc-live", "acc-live", "acc-dead", "other"]]
    assert list_live_acc_tmux_names(rows, tmux_has_session=probe) == ["acc-live"]
    assert sorted(calls) == ["acc-dead", "acc-live"]
