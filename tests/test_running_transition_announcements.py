"""Check shared running-to-zero speech at the published lifecycle boundary."""
from datetime import datetime, timedelta, timezone

import pytest

import agent_status_publisher as publisher


@pytest.mark.parametrize("ending", ["DONE", "RATE", "STOPPED", "INTERRUPTED", "ATTN", "DRAFT", "INIT", "removed"])
def test_published_last_running_transition_announces_once(tmp_path, monkeypatch, ending):
    """Announce every reason for losing the last running row, once per episode.

    Parameters: tmp_path - isolated persistent state; monkeypatch - external-effect replacements; ending - stopped lifecycle or vanished window.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} ending={ending}")
    current = datetime.now(timezone.utc) - timedelta(seconds=10)
    entries = []
    calls = []
    monkeypatch.setattr(publisher, "build_agent_status_entries", lambda *args, **kwargs: entries)
    monkeypatch.setattr(publisher, "publish_model_status_bar", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher, "remember_finished_cli_windows", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher, "attach_task_estimates", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher.subprocess, "Popen", lambda argv, **kwargs: calls.append((argv, kwargs)))
    monkeypatch.setattr(publisher.shutil, "which", lambda name: "/mock/agent-tts")
    monkeypatch.setenv("ATTS_STATE_DIR", str(tmp_path / "speech"))
    monkeypatch.setenv("ATTS_PLAYBACK_ALREADY_DEDUPED", "1")

    def tick(phases):
        """Publish a real snapshot from controlled lifecycle results.

        Parameters: phases - terminal phases for this observation.
        Returns: published snapshot.
        """
        print(f"phases={phases}")
        nonlocal current
        current += timedelta(seconds=1)
        entries[:] = [publisher.AgentStatusEntry(key=str(i), tmux_name=f"acc-{i}", phase=phase,
                      last_activity_at=current, run_started_at=current if phase == "RUNNING" else None)
                      for i, phase in enumerate(phases)]
        result = publisher.publish_agent_status_tick({}, [], now=current, state_dir=tmp_path,
                   apply_outlines=False, activity_state={}, rate_limit_status={})
        print(result)
        return result

    assert tick([])["entries"] == []
    assert calls == []  # Initial idle startup is not a transition.
    assert len(tick(["RUNNING", "RUNNING"])["entries"]) == 2
    tick(["RUNNING", "DONE"])
    assert calls == []
    phases = [] if ending == "removed" else [ending, "DONE"]
    tick(phases)
    assert len(calls) == 1
    argv, options = calls[0]
    assert "All agents finished." in argv
    assert options["env"]["ATTS_STATE_DIR"] == str(tmp_path / "speech")
    assert "ATTS_PLAYBACK_ALREADY_DEDUPED" not in options["env"]
    tick(phases)
    assert len(calls) == 1
    tick(["RUNNING"])
    tick(phases)
    assert len(calls) == 2
    print(None)


@pytest.fixture
def speech_calls(tmp_path, monkeypatch):
    """Provide an isolated engine and record its commands without playing audio.
    Parameters: tmp_path - isolated home; monkeypatch - environment and launch overrides.
    Returns: command arguments captured during this test.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("HOME", str(tmp_path))
    engine = tmp_path / ".local/bin/agent-tts"
    engine.parent.mkdir(parents=True)
    engine.symlink_to("/bin/true")
    calls = []
    monkeypatch.setattr(publisher.subprocess, "Popen", lambda argv, **kwargs: calls.append(argv))
    print(calls)
    return calls


@pytest.mark.parametrize("ending", ["RATE", "INTERRUPTED", "closed"])
def test_native_stop_without_end_hook_announces(tmp_path, monkeypatch, ending, speech_calls):
    """Exercise actual terminal classification while a native turn remains active.

    Parameters: tmp_path - fresh publisher and speech state; monkeypatch - external-effect replacements; ending - actual rate error, interruption or missing terminal.
        speech_calls - commands captured at the engine boundary.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} ending={ending} speech_calls={speech_calls}")
    current = datetime.now(timezone.utc) - timedelta(seconds=10)
    agent = {"token": "run", "kind": "codex", "feature_key": "fk", "codex_instance": "2",
             "active_turn": True, "active_turn_id": "native-turn", "active_started_at": (current - timedelta(minutes=5)).isoformat()}
    state = {"agents": {"run": agent}}
    registry = [{"id": "session", "kind": "codex", "tmux_name": "acc-run",
                 "launch_env": {"ACC_FEATURE_KEY": "fk", "ACC_CODEX_INSTANCE": "2"}}]
    calls = speech_calls
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", lambda: {})
    monkeypatch.setattr(publisher, "publish_model_status_bar", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher, "remember_finished_cli_windows", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher, "attach_task_estimates", lambda *args, **kwargs: None)
    activity = {}
    pane = ["• Working (5m · esc to interrupt)\n› \n"]
    alive = [True]
    kwargs = {"capture_pane": lambda _: pane[0],
              "tmux_has_session": lambda _: alive[0], "state_dir": tmp_path,
              "apply_outlines": False, "activity_state": activity}
    before = publisher.publish_agent_status_tick(state, registry, now=current, rate_limit_status={}, **kwargs)
    assert before["entries"][0]["phase"] == "RUNNING"
    assert calls == []
    pane[0] = "Personal usage limit reached (Auto-continue is enabled)\nResuming in 2m\n" if ending == "RATE" else "Conversation interrupted\n› \n"
    alive[0] = ending != "closed"
    status = {"clis": {"codex": {"enabled": True, "instances": [
        {"id": 2, "selected": True, "windows": [{"label": "week", "used_percent": 100,
         "resets_at": current.timestamp() + 3600}]}]}}}
    after = publisher.publish_agent_status_tick(state, registry, now=current + timedelta(seconds=1), rate_limit_status=status, **kwargs)
    assert after["entries"][0]["phase"] == ("DONE" if ending == "closed" else ending)
    assert agent["active_turn"] is True
    assert len(calls) == 1
    spoken = calls[0][calls[0].index("--completion-message") + 1]
    if ending == "RATE":
        assert spoken.startswith("All agents finished. Codex instance 2 rate limited. Reset in 2 minutes at ")
        hook_view = publisher.hook_running_snapshot(state, state_dir=tmp_path)
        assert publisher.claim_all_agents_finished(
            hook_view, state_dir=tmp_path, completed_hook=("run", agent["active_started_at"]),
        ) is None
    else:
        assert spoken == "All agents finished."
    publisher.publish_agent_status_tick(state, registry, now=current + timedelta(seconds=2), rate_limit_status=status, **kwargs)
    assert len(calls) == 1
    # A later end hook must observe the already claimed zero transition.
    agent["active_turn"] = False
    hook_view = publisher.hook_running_snapshot(state, state_dir=tmp_path)
    assert publisher.claim_all_agents_finished(hook_view, state_dir=tmp_path) is False
    assert len(calls) == 1
    print(None)


def test_model_capacity_wait_keeps_completion_pending_and_publishes_elapsed_time(tmp_path, monkeypatch):
    """Keep the wait open and publish its fixed clock until work resumes.

    Parameters: tmp_path - isolated tracker directory; monkeypatch - mocked speech.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import json
    from unittest.mock import Mock

    from acc_model_status_bar import format_agent_phase_label

    announce = Mock()
    monkeypatch.setattr(publisher, "announce_zero_running_agents", announce)
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", dict)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    name = "acc-codex-capacity-wait"
    agent = {"token": name, "kind": "codex", "feature_key": name,
             "active_turn": True, "active_started_at": now.isoformat()}
    state = {"agents": {name: agent}}
    registry = [{"id": name, "kind": "codex", "tmux_name": name,
                 "launch_env": {"ACC_FEATURE_KEY": name}}]
    working = "• Working (10s • esc to interrupt)\n› \n"
    capacity = ("• Reconnecting... 2/5 (20s • esc to interrupt)\n"
                "  └ Selected model is at capacity. Please try a different model.\n"
                "› \n")
    activity = {}
    for seconds, pane in ((10, working), (20, capacity), (120, None), (180, working)):
        if pane is None:
            activity = {}  # Simulate a restart followed by a missing pane sample.
        snapshot = publisher.publish_agent_status_tick(
            state, registry, now=now + timedelta(seconds=seconds),
            capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
            state_dir=tmp_path, activity_state=activity, apply_outlines=False,
            rate_limit_status={}, harness_rates=[],
        )
        if pane != working:
            row = snapshot["by_tmux"][name]
            payload = json.loads((tmp_path / "model_status_bar.json").read_text())
            badge = next(agent for provider in payload["providers"] for agent in provider["agents"]
                         if agent["tmux_name"] == name)
            assert (announce.call_count, row.get("model_at_capacity"),
                    row.get("paused_elapsed_seconds"), badge.get("model_at_capacity"),
                    badge.get("paused_elapsed_seconds")) == (0, True, 20, True, 20)
            assert format_agent_phase_label(badge) == "WAITING · 0:20"
            hook_view = publisher.hook_running_snapshot(state, state_dir=tmp_path)
            assert hook_view["entries"][0]["model_at_capacity"] is True
        announce.assert_not_called()
    assert snapshot["by_tmux"][name]["run_started_at"] == (now + timedelta(seconds=160)).isoformat()
    publisher.publish_agent_status_tick(
        state, registry, now=now + timedelta(seconds=190), tmux_has_session=lambda _: False,
        state_dir=tmp_path, activity_state=activity, apply_outlines=False,
        rate_limit_status={}, harness_rates=[],
    )
    announce.assert_called_once_with(tmp_path)
    print(None)


def test_shared_claim_serializes_pollers_and_ignores_stale_snapshots(tmp_path):
    """Keep hook and publisher claims durable, ordered, and once per transition.

    Parameters: tmp_path - shared isolated transition ledger.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from concurrent.futures import ThreadPoolExecutor
    import json
    current = datetime.now(timezone.utc)
    running = {"updated_at": current.isoformat(), "entries": [{"phase": "RUNNING"}]}
    zero = {"updated_at": (current + timedelta(seconds=1)).isoformat(), "entries": []}
    assert publisher.claim_all_agents_finished(running, state_dir=tmp_path) is False
    with ThreadPoolExecutor(max_workers=4) as workers:
        claims = list(workers.map(lambda _: publisher.claim_all_agents_finished(zero, state_dir=tmp_path), range(8)))
    assert claims.count(True) == 1
    assert publisher.claim_all_agents_finished(running, state_dir=tmp_path) is False
    zero["updated_at"] = (current + timedelta(seconds=2)).isoformat()
    assert publisher.claim_all_agents_finished(zero, state_dir=tmp_path) is False
    running["updated_at"] = (current + timedelta(seconds=3)).isoformat()
    assert publisher.claim_all_agents_finished(running, state_dir=tmp_path) is False
    zero["updated_at"] = (current + timedelta(seconds=4)).isoformat()
    assert publisher.claim_all_agents_finished(zero, state_dir=tmp_path) is True
    # Idle startup after a different OS boot is not a current transition.
    ledger = tmp_path / "all-finished-transition.json"
    previous = json.loads(ledger.read_text())
    previous.update(boot_id="older-boot", running=True)
    ledger.write_text(json.dumps(previous))
    zero["updated_at"] = (current + timedelta(seconds=5)).isoformat()
    assert publisher.claim_all_agents_finished(zero, state_dir=tmp_path) is False
    print(None)


@pytest.mark.parametrize("command", ["finish", "turn-complete"])
def test_public_wrapper_exit_announces_zero_without_waiting_for_poll(tmp_path, monkeypatch, command, speech_calls):
    """Cover a short-lived final window that closes between publisher ticks.

    Parameters: tmp_path - isolated tracker state; monkeypatch - external-effect replacements; command - wrapper exit or end hook without per-agent speech metadata.
        speech_calls - commands captured at the engine boundary.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} command={command} speech_calls={speech_calls}")
    import json
    from importlib.machinery import SourceFileLoader
    import importlib.util
    from pathlib import Path
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    path = Path(__file__).resolve().parents[1] / "scripts/codex-agent-tracker"
    loader = SourceFileLoader("tracker_exit_transition", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    agent = {"token": "run", "kind": "claude", "pid": 0, "voice": ""}
    tracker.STATE_FILE.write_text(json.dumps({"boot_id": tracker.boot_id(), "agents": {"run": agent}}))
    calls = speech_calls
    monkeypatch.setattr(tracker, "append_log", lambda *args: None)
    monkeypatch.setattr(tracker, "reset_prompt_workflow", lambda *args: False)
    monkeypatch.setattr(tracker, "announce_prompt_start_async", lambda *args: None)
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda *args: None)
    monkeypatch.setattr(tracker, "maybe_capture_wrapped_runtime_session_id", lambda *args: None)
    start = tracker.parse_args(["turn-start", "--token", "run", "--turn-id", "one"])
    assert start.func(start) == 0
    assert tracker.load_state()["agents"]["run"]["active_turn"] is True
    finish = tracker.parse_args([command, "--token", "run", "--status", "1"])
    assert finish.func(finish) == 0
    assert not any(row.get("active_turn") for row in tracker.load_state()["agents"].values())
    assert len(calls) == 1
    assert "All agents finished." in calls[0]
    assert finish.func(finish) == 0
    assert not any(row.get("active_turn") for row in tracker.load_state()["agents"].values())
    assert len(calls) == 1
    print(None)


def test_native_start_and_end_in_one_public_scan_waits_for_end_hook(tmp_path, monkeypatch):
    """Reserve the combined announcement when both native events arrive in one scan.

    Parameters: tmp_path - isolated tracker state; monkeypatch - external-effect replacements.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import json
    from importlib.machinery import SourceFileLoader
    import importlib.util
    from pathlib import Path
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    path = Path(__file__).resolve().parents[1] / "scripts/codex-agent-tracker"
    loader = SourceFileLoader("tracker_fast_native_transition", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    agent = {"token": "run", "kind": "codex", "voice": "af_sky", "cwd": "/repo/widget"}
    tracker.STATE_FILE.write_text(json.dumps({"boot_id": tracker.boot_id(), "agents": {"run": agent}}))
    calls = []
    monkeypatch.setattr(publisher.subprocess, "Popen", lambda argv, **kwargs: calls.append(argv))
    for name in ("clean_stale_agents", "scan_live_agents", "stop_rate_limited_turns",
                 "process_pending_qwen_interrupts", "_maybe_rescan_live_titles", "announce_prompt_start_async"):
        monkeypatch.setattr(tracker, name, lambda *args: 0)
    monkeypatch.setattr(tracker, "append_log", lambda *args: None)
    monkeypatch.setattr(tracker, "list_sessions", lambda: [])
    monkeypatch.setattr(tracker, "publish_agent_status_tick", lambda *args, **kwargs: None)
    monkeypatch.setattr(tracker, "spawn_agent_tts", lambda argv, **kwargs: calls.append(argv))
    monkeypatch.setattr(tracker, "stored_completion_message", lambda *args: "Project widget done with testing")
    monkeypatch.setattr(tracker, "announce_rate_limits_once", lambda *args: None)
    monkeypatch.setattr(tracker, "update_stopped_agents_from_panes", lambda *args, **kwargs: 0)
    monkeypatch.setattr(tracker, "best_agent_for_session", lambda state, *args: state["agents"]["run"])
    rollout = tmp_path / "rollout.jsonl"

    def scan(state):
        """Deliver native lifecycle records through the normal parser in one scan.

        Parameters: state - locked public watcher state.
        Returns: count of observed starts.
        """
        print(f"state={state}")
        events = [("turn_context", {"cwd": "/repo/widget", "turn_id": "one"}),
                  ("event_msg", {"type": "task_started", "turn_id": "one"}),
                  ("event_msg", {"type": "task_complete", "turn_id": "one"})]
        for kind, payload in events:
            tracker.process_session_line(state, rollout, json.dumps({"timestamp": datetime.now(timezone.utc).isoformat(), "type": kind, "payload": payload}))
        print(1)
        return 1

    monkeypatch.setattr(tracker, "watch_session_logs_once", scan)
    args = tracker.parse_args(["watch-sessions-once"])
    assert args.func(args) == 0
    assert tracker.load_state()["agents"]["run"]["active_turn"] is False
    assert calls == []
    finish = tracker.parse_args(["turn-complete", "--token", "run", "--turn-id", "one"])
    assert finish.func(finish) == 0
    assert len(calls) == 1
    assert "All agents finished with Project widget done with testing." in calls[0]
    print(None)


@pytest.mark.parametrize(
    "idle_row",
    [
        {"phase": "DONE", "kind": "vibe", "goal_active": True},
        {"phase": "DONE", "kind": "codex", "goal_active": True},
        {"phase": "ATTN", "kind": "vibe", "phase_reason": "awaiting-user-answer"},
        {"phase": "RUNNING", "kind": "vibe", "phase_reason": "recent-pane-activity"},
        {"phase": "RUNNING", "kind": "vibe", "phase_reason": "empty-prompt-grace"},
        {"phase": "RUNNING", "kind": "vibe", "phase_reason": "inactive-shell-grace"},
    ],
)
def test_idle_observations_cannot_rearm_completion(tmp_path, monkeypatch, idle_row):
    """Play once across idle polling gaps, then play again for a real new turn.

    Parameters: tmp_path - shared transition state; monkeypatch - external-effect replacements;
        idle_row - transient goal or pane evidence without a new turn.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} idle_row={idle_row}")
    start = datetime.now(timezone.utc)
    entries = []
    spoken = []
    monkeypatch.setattr(publisher, "build_agent_status_entries", lambda *args, **kwargs: entries)
    monkeypatch.setattr(publisher, "publish_model_status_bar", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher, "remember_finished_cli_windows", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher, "attach_task_estimates", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        publisher.subprocess, "Popen",
        lambda argv, **kwargs: spoken.append(argv[argv.index("--completion-message") + 1]),
    )
    monkeypatch.setattr(publisher.shutil, "which", lambda name: "/mock/agent-tts")

    idle_vibe_goal = {"phase": "DONE", "kind": "vibe", "goal_active": True}
    footer_run = {"phase": "RUNNING", "kind": "vibe", "phase_reason": "in-flight-footer"}
    native_run = {**footer_run, "phase_reason": "recent-pane-activity", "active_turn": True}
    waiting = {"phase": "ATTN", "kind": "vibe", "phase_reason": "awaiting-user-answer"}
    observations = [
        (0, [footer_run], 0),
        (1, [{"phase": "DONE"}], 1),
        (10, [idle_row], 1),
        (11, [], 1),
        (70, [idle_row], 1),
        (71, [], 1),
        (130, [native_run, idle_vibe_goal], 1),
        (131, [{**native_run, "active_turn": False}, idle_vibe_goal], 1),
        (132, [waiting, idle_vibe_goal], 1),
        (143, [waiting, idle_vibe_goal], 1),
        (144, [{"phase": "DONE"}, idle_vibe_goal], 2),
        (190, [idle_row], 2),
        (191, [], 2),
    ]
    for seconds, rows, count in observations:
        now = start + timedelta(seconds=seconds)
        entries[:] = [
            publisher.AgentStatusEntry(key=str(index), tmux_name=f"acc-{index}", last_activity_at=now, **row)
            for index, row in enumerate(rows)
        ]
        publisher.publish_agent_status_tick(
            {}, [], now=now, state_dir=tmp_path, apply_outlines=False, activity_state={}, rate_limit_status={},
        )
        assert spoken == ["All agents finished."] * count, (seconds, rows)
    print(None)


def test_vibe_in_flight_turn_survives_done_phase_flap(tmp_path):
    """Keep the all-finished claim armed while a Vibe turn is still in flight.

    Parameters: tmp_path - isolated transition ledger.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    moment = datetime.now(timezone.utc)
    running = {"updated_at": moment.isoformat(), "entries": [
        {"run_token": "codex-1", "phase": "RUNNING", "phase_reason": "active-turn-hook", "active_turn": True, "kind": "codex"},
        {"run_token": "vibe-1", "phase": "RUNNING", "phase_reason": "active-turn-pane-write", "active_turn": True, "kind": "vibe", "goal_active": True},
    ]}
    assert publisher.claim_all_agents_finished(running, state_dir=tmp_path) is False
    flap = {"updated_at": (moment + timedelta(seconds=1)).isoformat(), "entries": [
        {"run_token": "codex-1", "phase": "DONE", "phase_reason": "completed-footer", "active_turn": False, "kind": "codex"},
        {"run_token": "vibe-1", "phase": "DONE", "phase_reason": "completed-footer", "active_turn": True, "kind": "vibe", "goal_active": True},
    ]}
    assert publisher.claim_all_agents_finished(flap, state_dir=tmp_path) is False
    finished = {"updated_at": (moment + timedelta(seconds=2)).isoformat(), "entries": [
        {"run_token": "codex-1", "phase": "DONE", "phase_reason": "completed-footer", "active_turn": False, "kind": "codex"},
        {"run_token": "vibe-1", "phase": "DONE", "phase_reason": "completed-hook", "active_turn": False, "kind": "vibe", "goal_active": True},
    ]}
    assert publisher.claim_all_agents_finished(finished, state_dir=tmp_path) is True
    print(None)


@pytest.mark.parametrize("ending", ["STOPPED", "INTERRUPTED"])
def test_vibe_in_flight_turn_terminal_endings_still_announce(tmp_path, ending):
    """Let a deliberate stop or interrupt of a Vibe turn still claim the finish.

    Parameters: tmp_path - isolated transition ledger; ending - terminal phase name.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} ending={ending}")
    moment = datetime.now(timezone.utc)
    running = {"updated_at": moment.isoformat(), "entries": [
        {"run_token": "vibe-1", "phase": "RUNNING", "phase_reason": "active-turn-pane-write", "active_turn": True, "kind": "vibe"},
    ]}
    assert publisher.claim_all_agents_finished(running, state_dir=tmp_path) is False
    ended = {"updated_at": (moment + timedelta(seconds=1)).isoformat(), "entries": [
        {"run_token": "vibe-1", "phase": ending, "phase_reason": "blocked-state", "active_turn": True, "kind": "vibe"},
    ]}
    assert publisher.claim_all_agents_finished(ended, state_dir=tmp_path) is True
    print(None)


@pytest.mark.parametrize("event", ["turn-complete", "watch-sessions-once"])
def test_two_vibe_turns_resumed_after_boot_keep_completion_armed(tmp_path, monkeypatch, event):
    """Keep both exact native turns active across a missing or delayed startup hook.

    Parameters: tmp_path - isolated tracker state and native transcripts;
        monkeypatch - external-effect replacements; event - first public tracker event.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} event={event}")
    import importlib.util
    import json
    import time
    from importlib.machinery import SourceFileLoader
    from pathlib import Path
    from types import SimpleNamespace

    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    path = Path(__file__).resolve().parents[1] / "scripts/codex-agent-tracker"
    loader = SourceFileLoader("tracker_vibe_reboot_transition", str(path))
    tracker = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(tracker)
    calls = []
    for name in ("append_log", "clean_stale_agents", "scan_live_agents", "stop_rate_limited_turns",
                 "process_pending_qwen_interrupts", "_maybe_rescan_live_titles", "announce_rate_limits_once",
                 "update_stopped_agents_from_panes", "maybe_capture_wrapped_runtime_session_id"):
        monkeypatch.setattr(tracker, name, lambda *args, **kwargs: 0)
    monkeypatch.setattr(tracker, "list_session_files", lambda: [])
    monkeypatch.setattr(tracker, "completion_has_active_goal", lambda *args: False)
    monkeypatch.setattr(tracker, "native_interruption_times", lambda *args: {})
    monkeypatch.setattr(publisher, "subprocess", SimpleNamespace(
        Popen=lambda argv, **kwargs: calls.append(argv), DEVNULL=publisher.subprocess.DEVNULL,
    ))
    monkeypatch.setattr(publisher.shutil, "which", lambda name: "/mock/agent-tts")
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", lambda: {})
    monkeypatch.setattr(publisher, "publish_model_status_bar", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher, "remember_finished_cli_windows", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher, "attach_task_estimates", lambda *args, **kwargs: None)

    boot_ns = time.time_ns() - time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    before_boot = boot_ns - 30_000_000_000
    agents = {"other": {"token": "other", "kind": "claude",
                        "active_turn": True, "active_started_at": datetime.now(timezone.utc).isoformat()}}
    project = tmp_path / "project"
    project.mkdir()
    registry = []
    panes = {}
    plans = []
    original_plan = "# Workflow\n\nWork in progress before reboot.\n"
    for index in (1, 2):
        token = f"vibe-{index}"
        name = f"acc-{token}"
        native_id = f"00000000-0000-0000-0000-{index:012d}"
        transcript = tmp_path / native_id
        projection = transcript / "generations/1/projection-state.json"
        projection.parent.mkdir(parents=True)
        (transcript / "CURRENT").write_text(json.dumps({"session_id": native_id, "generation": "1"}))
        projection.write_text(json.dumps({"snapshot_sequence": 1, "snapshot": {"latestTurn": {
            "id": f"turn-{index}", "sessionId": native_id, "status": "in_progress",
            "startedAt": before_boot // 1_000_000}}}))
        receipt = transcript / "recovery-attempts.json"
        receipt.write_text(json.dumps({"turnId": "unrelated" if index == 2 else "turn-1"}))
        plan = tmp_path / "workflow" / f"{token}.md"
        plan.parent.mkdir(exist_ok=True)
        plan.write_text(original_plan)
        plan.with_suffix(".request.json").write_text(json.dumps({
            "requested_at_ns": before_boot, "turn_id": f"turn-{index}", "mode": "task"}))
        plans.append(plan)
        env = {"ACC_FEATURE_KEY": token, "CODEX_HOME": str(tmp_path), "ACC_WORKFLOW_FILE": str(plan)}
        registry.append({"id": token, "kind": "vibe", "tmux_name": name, "runtime_session_id": native_id,
                         "vibe_transcript_path": str(transcript), "project_path": str(project), "launch_env": env})
        agents[token] = {"token": token, "kind": "vibe", "feature_key": token,
                         "active_turn": False, "active_started_at": "", "active_turn_id": ""}
        panes[name] = "⠸  Generating… (26m39s Esc/Ctrl+C to interrupt)\n────────── Mistral Large 4[high] · auto approve ──\n>\n"
    tracker.STATE_FILE.write_text(json.dumps({"boot_id": tracker.boot_id(), "agents": agents}))
    monkeypatch.setattr(tracker, "list_sessions", lambda: registry)

    def publish(state, rows, **options):
        """Publish the real terminal status against isolated pane captures.

        Parameters: state - tracker lifecycle state; rows - session registry;
            options - production publisher options from the watcher.
        Returns: the persisted lifecycle snapshot.
        """
        print(f"state={state} rows={rows} options={options}")
        result = publisher.publish_agent_status_tick(
            state, rows, capture_pane=panes.get, tmux_has_session=lambda name: name in panes,
            state_dir=tmp_path, activity_state={}, apply_outlines=False, rate_limit_status={}, **options,
        )
        print(result)
        return result

    monkeypatch.setattr(tracker, "publish_agent_status_tick", publish)
    # The first tracker command of the new boot can run before the publisher.
    preboot_at = datetime.fromtimestamp(before_boot / 1_000_000_000, timezone.utc)
    persisted = publisher.build_status_snapshot([
        publisher.AgentStatusEntry(key="old-vibe", kind="vibe", run_token="old-vibe",
                                   phase="RUNNING", phase_reason="in-flight-footer", last_activity_at=preboot_at),
    ], now=preboot_at)
    publisher.write_status_snapshot(persisted, path=publisher.snapshot_path(tmp_path))
    tracker.STATE_FILE.write_text(json.dumps({"boot_id": tracker.boot_id(), "agents": {}}))
    assert tracker.main(["turn-complete", "--token", "old-vibe", "--status", "0"]) == 0
    assert publish(tracker.load_state(), [])["entries"] == []
    assert calls == []
    tracker.STATE_FILE.write_text(json.dumps({"boot_id": tracker.boot_id(), "agents": agents}))

    first = publish(tracker.load_state(), registry)
    assert [first["by_tmux"][name]["phase"] for name in panes] == ["RUNNING", "RUNNING"]
    if event == "turn-complete":
        assert tracker.main(["turn-complete", "--token", "other", "--status", "0"]) == 0
        assert calls == []
        publish(tracker.load_state(), registry)
    else:
        assert tracker.main(["watch-sessions-once"]) == 0
        after = tracker.load_state()["agents"]
        assert after["vibe-1"]["active_turn_id"] == "turn-1"
        assert after["vibe-2"]["active_turn"] is False
        assert calls == []

    receipt.write_text(json.dumps({"turnId": "turn-2"}))
    assert tracker.main(["watch-sessions-once"]) == 0
    after = tracker.load_state()["agents"]
    assert [after[token]["active_turn_id"] for token in ("vibe-1", "vibe-2")] == ["turn-1", "turn-2"]
    assert all(plan.read_text() == original_plan for plan in plans)
    assert calls == []

    if event == "watch-sessions-once":
        assert tracker.main(["turn-complete", "--token", "other", "--status", "0"]) == 0
    assert tracker.main(["turn-complete", "--token", "vibe-1", "--turn-id", "turn-2", "--status", "0"]) == 0
    assert tracker.load_state()["agents"]["vibe-1"]["active_turn"] is True
    assert calls == []
    for index in (1, 2):
        assert tracker.main(["turn-complete", "--token", f"vibe-{index}", "--turn-id", f"turn-{index}", "--status", "0"]) == 0
        assert len(calls) == index - 1
        assert tracker.load_state()["agents"][f"vibe-{index}"]["active_turn"] is False
        # The end hook can be delivered before the final spinner disappears.
        snapshot = publish(tracker.load_state(), registry)
        assert snapshot["by_tmux"][f"acc-vibe-{index}"]["phase"] == "DONE"
        assert len(calls) == index - 1
        panes[f"acc-vibe-{index}"] = "────────── Mistral Large 4[high] · auto approve ──\n>\n"
    assert "All agents finished." in calls[0]
    assert tracker.main(["turn-complete", "--token", "vibe-2", "--turn-id", "turn-2", "--status", "0"]) == 0
    assert len(calls) == 1
    print(None)


def test_first_turn_keeps_speech_armed_while_scanner_saves_state(tmp_path, monkeypatch):
    """Keep the first native turn from completing against the previous idle state.

    Parameters: tmp_path - isolated tracker state and TTS ledger; monkeypatch - controlled pane and speech effects.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from functools import partial
    from importlib.machinery import SourceFileLoader
    import importlib.util
    import json
    from pathlib import Path
    from threading import Event
    from types import SimpleNamespace

    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    path = Path(__file__).resolve().parents[1] / "scripts/codex-agent-tracker"
    loader = SourceFileLoader("tracker_first_turn_transition", str(path))
    tracker = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(tracker)

    token = "first-run"
    name = "acc-codex-first"
    agent = {"token": token, "kind": "codex", "feature_key": "first", "pid": 0}
    registry = [{"id": "session", "kind": "codex", "tmux_name": name,
                 "launch_env": {"ACC_FEATURE_KEY": "first"}}]
    tracker.STATE_FILE.write_text(json.dumps({"boot_id": tracker.boot_id(), "agents": {token: agent}}))
    ledger = tmp_path / "all-finished-transition.json"
    ledger.write_text(json.dumps({"boot_id": "previous-boot", "running": True, "running_tokens": ["old-run"]}))
    published = Event()
    calls = []
    monkeypatch.setattr(publisher, "publish_model_status_bar", lambda *args, **kwargs: published.set())
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", lambda: {})
    monkeypatch.setattr(publisher, "_refresh_harness_rates", lambda *args: None)
    monkeypatch.setattr(publisher.TaskTimeHistory, "backfill", lambda *args, **kwargs: 0)
    monkeypatch.setattr(publisher, "_poll_live_reasoning_efforts", lambda *args: None)
    monkeypatch.setattr(publisher.shutil, "which", lambda _: "/mock/agent-tts")
    monkeypatch.setattr(publisher, "subprocess", SimpleNamespace(
        Popen=lambda argv, **kwargs: calls.append(argv), DEVNULL=publisher.subprocess.DEVNULL,
    ))
    monkeypatch.setattr(publisher, "publish_agent_status_tick", partial(
        publisher.publish_agent_status_tick, state_dir=tmp_path, activity_state={},
        tmux_has_session=lambda session: session == name, capture_pane=lambda _: "› \n",
        apply_outlines=False, rate_limit_status={},
    ))

    def process_native_start(state):
        """Pause the native scan after it arms speech and before the state is saved.

        Parameters: state - mutable state from the real watch command.
        Returns: number of starts seen by the scan.
        """
        print(f"state={state}")
        tracker.mark_agent_turn_started(state, state["agents"][token], tmp_path / "rollout.jsonl",
                                        {"turn_id": "turn-one"})
        assert json.loads(ledger.read_text())["running_tokens"] == [token]
        assert not tracker.load_state()["agents"][token].get("active_turn")
        with publisher.background_status_publisher(tracker.load_state, lambda: registry):
            assert published.wait(5), "the status display waited for the scanner"
            snapshot = publisher.read_status_snapshot(publisher.snapshot_path(tmp_path))
            assert snapshot["by_tmux"][name]["phase"] == "INIT"
            assert calls == []
            assert snapshot["completion_claim_deferred"] is True
        print(1)
        return 1

    for callback in ("append_log", "clean_stale_agents", "scan_live_agents", "stop_rate_limited_turns",
                     "process_pending_qwen_interrupts", "update_stopped_agents_from_panes",
                     "announce_rate_limits_once", "_maybe_rescan_live_titles",
                     "maybe_capture_wrapped_runtime_session_id"):
        monkeypatch.setattr(tracker, callback, lambda *args, **kwargs: 0)
    monkeypatch.setattr(tracker, "list_sessions", lambda: registry)
    monkeypatch.setattr(tracker, "watch_session_logs_once", process_native_start)
    monkeypatch.setattr(tracker, "publish_agent_status_tick", publisher.publish_agent_status_tick)
    assert tracker.main(["watch-sessions-once"]) == 0
    assert tracker.load_state()["agents"][token]["active_turn"] is True
    assert calls == []
    for _ in range(2):
        assert tracker.main(["turn-complete", "--token", token, "--turn-id", "turn-one", "--status", "1"]) == 0
        assert [command[command.index("--completion-message") + 1] for command in calls] == ["All agents finished."]
    print(None)


def _seed_retarget_codex_session(tmp_path, monkeypatch, session_id, tmux_name, runtime_id, run_result):
    """Create an isolated Codex registry entry and stub tmux calls for live retarget tests.

    Parameters: tmp_path - isolated state directory; monkeypatch - subprocess and tmux overrides;
        session_id - ACC registry id; tmux_name - live tmux session name;
        runtime_id - native Codex conversation id; run_result - callable returning subprocess result.
    Returns: tuple of (tracker_sessions module, codex_home Path, registry entry dict).
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} session_id={session_id} tmux_name={tmux_name} runtime_id={runtime_id} run_result={run_result}")
    import json
    import tracker_sessions

    project = tmp_path / "project"
    project.mkdir(exist_ok=True)
    codex_home = tmp_path / "codex-3"
    codex_home.mkdir(exist_ok=True)
    entry = {
        "id": session_id,
        "kind": "codex",
        "tmux_name": tmux_name,
        "project_path": str(project),
        "runtime_session_id": runtime_id,
        "launch_command": ["/usr/bin/codex", "--yolo", "continue task"],
        "launch_env": {"CODEX_HOME": str(codex_home), "ACC_CODEX_INSTANCE": "3"},
        "tracker_executable": "/usr/bin/codex-agent-tracker",
    }
    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    (sessions_dir / "registry.json").write_text(json.dumps({"sessions": {session_id: entry}}))
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda name: name == tmux_name)
    monkeypatch.setattr(tracker_sessions.subprocess, "run", run_result)
    result = (tracker_sessions, codex_home, entry)
    print(f"result=({tracker_sessions.__name__}, {codex_home}, <entry>)")
    return result


def test_retarget_live_pane_holds_all_finished_until_resumed_or_expired(tmp_path, monkeypatch):
    """Hold running-to-zero speech across a live retarget respawn until the resumed turn starts or expires.

    Parameters: tmp_path - isolated tracker state; monkeypatch - tmux and subprocess replacements.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from types import SimpleNamespace

    respawns = []
    tracker_sessions, _, entry = _seed_retarget_codex_session(
        tmp_path, monkeypatch, "sess-retarget", "acc-codex-retarget",
        "01a2c6b5-9005-7af1-af44-6938f0f9f974",
        lambda argv, **kwargs: (respawns.append(argv), SimpleNamespace(returncode=0, stdout="", stderr=""))[1],
    )
    valid_runtime = lambda _entry, _rid: True
    base = datetime.now(timezone.utc)
    old_row = {"run_token": "codex-old", "tmux_name": "acc-codex-retarget", "kind": "codex",
               "phase": "RUNNING", "phase_reason": "in-flight-footer", "active_turn": True, "goal_active": False}
    restart_row = {**old_row, "run_token": "codex-new", "phase": "DONE", "phase_reason": "awaiting-task-start", "active_turn": False}
    resumed_row = {**old_row, "run_token": "codex-new"}
    done_row = {**restart_row, "phase_reason": "completed-footer"}

    def snap(seconds, row):
        """Build a timestamped single-row lifecycle snapshot for this retarget sequence.

        Parameters: seconds - offset from base; row - lifecycle row payload.
        Returns: snapshot dictionary with ISO updated_at and entries list.
        """
        print(f"seconds={seconds} row=<status>")
        result = {"updated_at": (base + timedelta(seconds=seconds)).isoformat(), "entries": [row]}
        print("result=<snapshot>")
        return result

    running_old = snap(0, old_row)
    publisher.write_status_snapshot(running_old, path=publisher.snapshot_path(tmp_path))
    assert publisher.claim_all_agents_finished(running_old, state_dir=tmp_path) is False
    assert tracker_sessions.restore_session(
        "sess-retarget", root=tmp_path, runtime_session_id=entry["runtime_session_id"],
        runtime_id_validator=valid_runtime, replace_live=True, retry_queued_turn=True,
    ) is True
    assert respawns
    # A tick still showing the pre-respawn token must not clear the hold prematurely.
    assert publisher.claim_all_agents_finished(snap(0.5, old_row), state_dir=tmp_path) is False
    # During startup of the new Codex process (no active goal, active_turn=False), speech stays held.
    assert publisher.claim_all_agents_finished(snap(2, restart_row), state_dir=tmp_path) is False
    # Once the new process starts running, the hold clears and a later real finish announces once.
    assert publisher.claim_all_agents_finished(snap(3, resumed_row), state_dir=tmp_path) is False
    assert publisher.claim_all_agents_finished(snap(4, done_row), state_dir=tmp_path) is True
    # If a retargeted pane fails to resume within the bounded grace window, completion eventually fires.
    assert publisher.claim_all_agents_finished(snap(5, resumed_row), state_dir=tmp_path) is False
    assert tracker_sessions.restore_session(
        "sess-retarget", root=tmp_path, runtime_session_id=entry["runtime_session_id"],
        runtime_id_validator=valid_runtime, replace_live=True, retry_queued_turn=True,
    ) is True
    assert publisher.claim_all_agents_finished(snap(7, restart_row), state_dir=tmp_path) is False
    assert publisher.claim_all_agents_finished(snap(30, restart_row), state_dir=tmp_path) is True
    print(None)


@pytest.mark.parametrize("ending", ["INTERRUPTED", "STOPPED", "RATE"])
def test_retarget_hold_releases_immediately_on_terminal_new_process(tmp_path, ending):
    """Release a retarget hold immediately when the new process hits a stop, interrupt, or rate limit.

    Parameters: tmp_path - isolated tracker state; ending - terminal phase on the new process.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} ending={ending}")
    base = datetime.now(timezone.utc)
    running = {
        "updated_at": base.isoformat(),
        "entries": [
            {"run_token": "codex-old", "tmux_name": "acc-codex-term", "kind": "codex",
             "phase": "RUNNING", "phase_reason": "in-flight-footer", "active_turn": True},
        ],
    }
    publisher.write_status_snapshot(running, path=publisher.snapshot_path(tmp_path))
    assert publisher.claim_all_agents_finished(running, state_dir=tmp_path) is False
    publisher.hold_completion_for_retarget("acc-codex-term", state_dir=tmp_path, now=base + timedelta(milliseconds=200))
    row = {"run_token": "codex-new", "tmux_name": "acc-codex-term", "kind": "codex",
           "phase": ending, "phase_reason": "blocked-state", "active_turn": False}
    if ending == "RATE":
        row.update(codex_instance="3", rate_speech_deadline=0.0, turn_started_at=base.isoformat())
    terminal = {"updated_at": (base + timedelta(seconds=1)).isoformat(), "entries": [row]}
    claim = publisher.claim_all_agents_finished(terminal, state_dir=tmp_path)
    assert bool(claim) is True
    print(None)


def test_retarget_hold_only_applies_to_resuming_or_goal_sessions_and_clears_on_respawn_error(tmp_path, monkeypatch):
    """Skip holds for idle retargets, arm them for active-goal retargets, and clear them when respawn fails.

    Parameters: tmp_path - isolated tracker state; monkeypatch - tmux and subprocess replacements.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import sqlite3
    from types import SimpleNamespace

    rc = [0]
    tracker_sessions, codex_home, entry = _seed_retarget_codex_session(
        tmp_path, monkeypatch, "sess-idle-or-goal", "acc-codex-goal-check",
        "01a2c6a4-7f87-7aa0-9242-94bf4f06f5c7",
        lambda argv, **kwargs: SimpleNamespace(returncode=rc[0], stdout="", stderr=""),
    )
    valid_runtime = lambda _entry, _rid: True

    base = datetime.now(timezone.utc)
    # 1) Retargeting an idle session while another agent runs must not delay that agent's finish.
    assert publisher.claim_all_agents_finished(
        {"updated_at": base.isoformat(), "entries": [{"run_token": "other", "phase": "RUNNING", "active_turn": True}]},
        state_dir=tmp_path,
    ) is False
    assert tracker_sessions.restore_session(
        "sess-idle-or-goal", root=tmp_path, runtime_session_id=entry["runtime_session_id"],
        runtime_id_validator=valid_runtime, replace_live=True, retry_queued_turn=False,
    ) is True
    assert publisher.claim_all_agents_finished(
        {"updated_at": (base + timedelta(seconds=1)).isoformat(), "entries": []},
        state_dir=tmp_path,
    ) is True

    # 2) Retargeting an active-goal session without retry_queued_turn holds across respawn,
    #    unless the respawn itself fails (rc != 0), which clears the hold immediately.
    with sqlite3.connect(codex_home / "goals_1.sqlite") as conn:
        conn.execute("CREATE TABLE thread_goals (thread_id TEXT PRIMARY KEY, status TEXT)")
        conn.execute("INSERT INTO thread_goals VALUES (?, 'active')", (entry["runtime_session_id"],))
    assert publisher.claim_all_agents_finished(
        {"updated_at": (base + timedelta(seconds=2)).isoformat(),
         "entries": [{"run_token": "codex-goal-old", "tmux_name": "acc-codex-goal-check",
                      "kind": "codex", "phase": "RUNNING", "active_turn": True}]},
        state_dir=tmp_path,
    ) is False
    assert tracker_sessions.restore_session(
        "sess-idle-or-goal", root=tmp_path, runtime_session_id=entry["runtime_session_id"],
        runtime_id_validator=valid_runtime, replace_live=True, retry_queued_turn=False,
    ) is True
    assert publisher.claim_all_agents_finished(
        {"updated_at": (base + timedelta(seconds=3)).isoformat(),
         "entries": [{"run_token": "codex-goal-new", "tmux_name": "acc-codex-goal-check",
                      "kind": "codex", "phase": "DONE", "phase_reason": "awaiting-task-start",
                      "active_turn": False, "goal_active": False}]},
        state_dir=tmp_path,
    ) is False
    rc[0] = 1
    assert tracker_sessions.restore_session(
        "sess-idle-or-goal", root=tmp_path, runtime_session_id=entry["runtime_session_id"],
        runtime_id_validator=valid_runtime, replace_live=True, retry_queued_turn=False,
    ) is False
    assert publisher.claim_all_agents_finished(
        {"updated_at": (base + timedelta(seconds=4)).isoformat(),
         "entries": [{"run_token": "codex-goal-new", "tmux_name": "acc-codex-goal-check",
                      "kind": "codex", "phase": "DONE", "phase_reason": "awaiting-task-start",
                      "active_turn": False, "goal_active": False}]},
        state_dir=tmp_path,
    ) is True
    print(None)
