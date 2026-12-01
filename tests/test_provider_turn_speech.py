"""Public tracker regressions for missing and cross-instance announcements."""

import json
from pathlib import Path

import pytest

from test_agent_tracker_runtime import load_tracker_module


@pytest.mark.parametrize("kind,home", [
    ("codex", ".codex"), ("codex", ".codex-account-2"), ("codex", ".codex-account-3"),
    ("codex", ".codex-account-9"), ("api", ".codex-api"), ("qwen", ".codex-qwen"),
    ("openrouter", ".codex-openrouter"), ("nvidia", ".codex-nvidia"),
])
@pytest.mark.parametrize("hook_first", [False, True])
def test_watch_and_hook_announce_one_start_for_same_turn(tmp_path, monkeypatch, kind, home, hook_first):
    """Run scanner and real hook commands in either delivery order.

    Parameters: tmp_path - isolated tracker state and native rollout; monkeypatch - fixture patcher;
        kind - runtime family; home - provider or account config home; hook_first - event delivery order.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}, monkeypatch={monkeypatch}, kind={kind}, home={home}, hook_first={hook_first}")
    tracker = load_tracker_module()
    tracker.STATE_DIR.mkdir(parents=True, exist_ok=True)
    project = tmp_path / "widget"
    project.mkdir()
    provider_home = tmp_path / home
    thread = "0b304948-bf48-4ae3-839f-fd6a2a631543"
    rollout = provider_home / "sessions" / f"rollout-{thread}.jsonl"
    rollout.parent.mkdir(parents=True)
    monkeypatch.setattr(tracker, "list_session_files", lambda: [rollout])
    monkeypatch.setattr(tracker, "list_sessions", lambda: [
        {"kind": kind, "runtime_session_id": thread, "launch_env": {
            "CODEX_HOME": str(provider_home), "CODEX_AGENT_FEATURE_KEY": "launch-one",
        }}
    ])
    monkeypatch.setattr(tracker, "initialize_session_watch", lambda *_: None)
    monkeypatch.setattr(tracker, "recover_registered_session_turns", lambda *_: None)
    for name in ("clean_stale_agents", "scan_live_agents", "stop_rate_limited_turns",
                 "process_pending_qwen_interrupts", "announce_rate_limits_once",
                 "update_stopped_agents_from_panes", "publish_agent_status_tick", "_maybe_rescan_live_titles"):
        monkeypatch.setattr(tracker, name, lambda *args, **kwargs: 0)
    monkeypatch.setenv("CODEX_AGENT_FEATURE_KEY", "launch-one")
    monkeypatch.setattr(tracker, "append_log", lambda *_: None)
    monkeypatch.setattr(tracker, "read_environ", lambda _: {})
    monkeypatch.setattr(tracker, "reset_prompt_workflow", lambda *_: False)
    monkeypatch.setattr(tracker, "restart_agent_workflow", lambda *args, **kwargs: None)
    monkeypatch.setattr(tracker, "agent_tts_available", lambda: True)
    calls = []
    monkeypatch.setattr(tracker.subprocess, "Popen", lambda argv, **kwargs: calls.append((argv, kwargs)))
    start = tracker.parse_args(["start", "--quiet", "--token", "run", "--kind", kind, "--pid", "123",
                                "--cwd", str(project), "--label", "Widget", "--voice", "af_bella",
                                "--codex-home", str(provider_home), "--project-name", "Widget"])
    assert start.func(start) == 0
    hook = tracker.parse_args(["turn-start", "--token", "run", "--turn-id", "turn-1"])
    if hook_first:
        assert hook.func(hook) == 0
    rollout.write_text("\n".join(map(json.dumps, [
        {"type": "session_meta", "payload": {"id": thread, "cwd": str(project)}},
        {"type": "event_msg", "timestamp": tracker.now(),
         "payload": {"type": "task_started", "turn_id": "turn-1"}},
    ])) + "\n")
    scan = tracker.parse_args(["watch-sessions-once"])
    assert scan.func(scan) == 0
    assert len(calls) == 1
    assert hook.func(hook) == 0
    assert scan.func(scan) == 0
    assert len(calls) == 1
    argv, options = calls[0]
    assert argv[argv.index("--event") + 1] == "start"
    assert argv[argv.index("--codex-home") + 1] == str(provider_home)
    assert options["env"]["ATTS_PLAYBACK_ALREADY_DEDUPED"] == "1"
    print(None)


def test_direct_hook_dedup_distinguishes_accounts_and_conversations(tmp_path, monkeypatch):
    """Suppress only repeated hook deliveries from the same conversation.

    Parameters: tmp_path - isolated account homes; monkeypatch - tracker side effect patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}, monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    calls = []
    monkeypatch.setattr(tracker, "run_agent_tts", lambda argv: calls.append(argv) or 0)
    monkeypatch.setattr(tracker, "append_log", lambda *_: None)
    monkeypatch.setenv("ACC_ANNOUNCE_DEDUP_SECONDS", "300")
    monkeypatch.delenv("CODEX_AGENT_RUN_ID", raising=False)
    for home, thread in (("primary", "session-a"), ("primary", "session-a"),
                         ("secondary", "session-a"), ("secondary", "session-b")):
        announcement = tracker.parse_args(["announce", "--event", "start", "--voice", "af_bella",
                                           "--label", "codex", "--project-name", "Same",
                                           "--codex-home", str(tmp_path / home), "--feature-key", thread])
        assert announcement.func(announcement) == 0
    assert [args[args.index("--codex-home") + 1] for args in calls] == [
        str(tmp_path / "primary"), str(tmp_path / "secondary"), str(tmp_path / "secondary"),
    ]
    print(None)


def test_watch_announces_missing_stop_while_another_instance_is_running(tmp_path, monkeypatch):
    """Deliver one per-instance finish when native completion outlives a missing Stop.

    Parameters: tmp_path - isolated tracker state; monkeypatch - external-effect replacements.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}, monkeypatch={monkeypatch}")
    from datetime import datetime, timedelta, timezone

    tracker = load_tracker_module()
    tracker.STATE_DIR.mkdir(parents=True, exist_ok=True)
    reference = datetime.now(timezone.utc)
    finished_at = (reference - timedelta(seconds=20)).isoformat()
    agents = {
        "completed": {"token": "completed", "kind": "codex", "voice": "af_sky", "label": "Codex",
                      "codex_home": str(tmp_path / ".codex-account-2"), "active_turn": False,
                      "active_started_at": (reference - timedelta(minutes=1)).isoformat(),
                      "active_completed_at": finished_at, "session_completion_pending_hook": True,
                      "session_completion_turn_id": "finished-turn"},
        "sibling": {"token": "sibling", "kind": "codex", "active_turn": True,
                    "active_started_at": (reference - timedelta(minutes=2)).isoformat()},
    }
    tracker.STATE_FILE.write_text(json.dumps({"boot_id": tracker.boot_id(), "agents": agents}))
    for name in ("append_log", "clean_stale_agents", "scan_live_agents", "watch_session_logs_once",
                 "stop_rate_limited_turns", "process_pending_qwen_interrupts", "announce_rate_limits_once",
                 "update_stopped_agents_from_panes", "publish_agent_status_tick", "_maybe_rescan_live_titles"):
        monkeypatch.setattr(tracker, name, lambda *args, **kwargs: 0)
    monkeypatch.setattr(tracker, "list_sessions", lambda: [])
    monkeypatch.setattr(tracker, "stored_completion_message", lambda *_: "")
    calls = []
    monkeypatch.setattr(tracker, "spawn_agent_tts", lambda args, **kwargs: calls.append(args))
    scan = tracker.parse_args(["watch-sessions-once"])
    assert scan.func(scan) == 0
    assert len(calls) == 1
    assert calls[0][calls[0].index("--event") + 1] == "finish"
    assert calls[0][calls[0].index("--codex-home") + 1] == str(tmp_path / ".codex-account-2")
    late = tracker.parse_args(["turn-complete", "--token", "completed", "--turn-id", "finished-turn", "--status", "0"])
    assert late.func(late) == 0
    assert scan.func(scan) == 0
    assert len(calls) == 1
    assert tracker.load_state()["agents"]["sibling"]["active_turn"] is True
    print(None)
