"""Public lifecycle regressions for quota polling hiding live ACC instances."""

import importlib.util
import json
from datetime import datetime, timezone
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

from agent_status_publisher import build_agent_status_entries, build_status_snapshot


@pytest.fixture
def native_session(monkeypatch, tmp_path):
    """Create an isolated exact-conversation watcher and quota document.

    Parameters: monkeypatch - dependency overrides; tmp_path - fresh test directory.
    Returns: tracker module, state, registry, rollout, account quota, reference clock.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    loader = SourceFileLoader("running_instance_tracker", str(
        Path(__file__).resolve().parents[1] / "scripts/codex-agent-tracker"
    ))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    moment = datetime(2026, 10, 7, 19, 12, tzinfo=timezone.utc)
    home = tmp_path / ".codex-account-2"
    path = home / "sessions/rollout-01a11752-9a8d-7c40-aae4-64125d3ede53.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({
        "timestamp": "2026-10-07T18:57:20.234Z", "type": "event_msg",
        "payload": {"type": "task_started", "turn_id": "native-turn"},
    }) + "\n")
    agent = {
        "token": "terminal-closures", "kind": "codex", "feature_key": "feature",
        "codex_home": str(home), "codex_instance": "2", "cwd": "/repo",
        "started_at": "2026-10-07T18:57:16.904267+00:00",
        "active_started_at": "2026-10-07T18:57:20.234000+00:00",
        "active_turn": True, "active_turn_id": "native-turn",
    }
    registry = [{
        "id": "session", "kind": "codex", "tmux_name": "acc-codex-closures",
        "runtime_session_id": "01a11752-9a8d-7c40-aae4-64125d3ede53",
        "launch_env": {"CODEX_HOME": str(home), "CODEX_AGENT_FEATURE_KEY": "feature",
                       "ACC_CODEX_INSTANCE": "2"},
    }]
    state = {
        "agents": {"terminal-closures": agent}, "session_watch_initialized": True,
        "session_offsets": {str(path): path.stat().st_size},
        "session_context": {str(path): {
            "session_id": registry[0]["runtime_session_id"], "cwd": "/repo",
            "turn_id": "native-turn", "task_started_at": "2026-10-07T18:57:20.234Z",
            "lifecycle_agent_token": "terminal-closures", "lifecycle_binding_version": 2,
        }},
        "session_agent_tokens": {str(path): "terminal-closures"},
    }
    quota = {"clis": {"codex": {"enabled": True, "instances": [{
        "id": 2, "windows": [{"label": "week", "used_percent": 100.0,
                                "resets_at": moment.timestamp() + 3600}],
    }]}}}
    monkeypatch.setattr(tracker, "list_sessions", lambda: registry)
    monkeypatch.setattr(tracker, "list_session_files", lambda: [path])
    monkeypatch.setattr(tracker, "append_log", lambda _: None)
    monkeypatch.setattr(tracker, "update_all_finished_announcement", lambda _: None)
    monkeypatch.setattr(tracker, "announce_prompt_start_async", lambda _: pytest.fail("replayed speech"))
    result = tracker, state, registry, path, quota, moment
    print(result)
    return result


def published_row(state, registry, moment, pane, quota, activity):
    """Observe lifecycle only through the public status snapshot builder.

    Parameters: state - tracker data; registry - session rows; moment - clock;
        pane - terminal capture; quota - account status; activity - tick memory.
    Returns: serialized lifecycle row for the terminal-closures conversation.
    """
    print(f"state={state} registry={registry} moment={moment} pane={pane} quota={quota} activity={activity}")
    entries = build_agent_status_entries(
        state, registry, now=moment, capture_pane=lambda _: pane,
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status=quota, activity_state=activity,
    )
    result = build_status_snapshot(entries, now=moment)["entries"][0]
    print(result)
    return result


@pytest.mark.parametrize("end_type", [None, "task_complete", "turn_aborted"])
def test_recovers_quota_cleared_native_turn(native_session, end_type):
    """Recover the lost live turn while respecting authoritative native ends.

    Parameters: native_session - fresh conversation fixture; end_type - optional native end.
    Returns: None.
    """
    print(f"native_session={native_session} end_type={end_type}")
    tracker, state, registry, path, quota, moment = native_session
    agent = state["agents"]["terminal-closures"]
    agent.update(active_turn=False, active_turn_id="",
                 active_completed_at="2026-10-07T19:04:20.980371+00:00")
    sibling = {"token": "sibling", "kind": "codex", "feature_key": "other",
               "cwd": "/repo", "active_turn": True, "active_turn_id": "sibling-turn"}
    state["agents"]["sibling"] = sibling
    if end_type:
        with path.open("a") as stream:
            stream.write(json.dumps({"timestamp": "2026-10-07T19:10:00Z",
                                     "type": "event_msg", "payload": {
                                         "type": end_type, "turn_id": "native-turn",
                                     }}) + "\n")
        state["session_offsets"][str(path)] = path.stat().st_size
    tracker.watch_session_logs_once(state)
    pane = "• Working (4m 43s • esc to interrupt)\n› Ask Codex to do anything\n" if end_type is None else "› Ask Codex to do anything\n"
    row = published_row(state, registry, moment, pane, {}, {})
    assert row["phase"] == ("RUNNING" if end_type is None else "DONE")
    assert row["run_active"] is (end_type is None)
    if end_type is None:
        assert row["task_started_at"] == "2026-10-07T18:57:20.234000+00:00"
    assert sibling == {"token": "sibling", "kind": "codex", "feature_key": "other",
                       "cwd": "/repo", "active_turn": True, "active_turn_id": "sibling-turn"}
    tracker.watch_session_logs_once(state)
    assert published_row(state, registry, moment, pane, {}, {})["phase"] == row["phase"]
    print(None)


@pytest.mark.parametrize("waiting", [False, True])
def test_native_turn_survives_account_quota(native_session, waiting):
    """Quota waits preserve a native turn so continued work remains observable.

    Parameters: native_session - fresh conversation fixture; waiting - visible auto-continue wait.
    Returns: None.
    """
    print(f"native_session={native_session} waiting={waiting}")
    tracker, state, registry, path, quota, moment = native_session
    assert tracker.stop_rate_limited_turns(state, status=quota, at=moment.timestamp()) == 0
    activity = {}
    pane = ("Personal usage limit reached (Auto-continue is enabled)\nResuming in 20m\n› \n"
            if waiting else "• Working (4m 43s • esc to interrupt)\n› \n")
    row = published_row(state, registry, moment, pane, quota, activity)
    assert row["phase"] == ("RATE" if waiting else "RUNNING")
    assert row["run_active"] is (not waiting)
    assert state["agents"]["terminal-closures"]["active_turn_id"] == "native-turn"
    row = published_row(state, registry, moment,
                        "• Working (5m 1s • esc to interrupt)\n› \n", quota, activity)
    assert row["phase"] == "RUNNING"
    assert row["run_active"] is True
    assert row["task_started_at"] == "2026-10-07T18:57:20.234000+00:00"
    print(None)


@pytest.mark.parametrize("scenario", ["matching", "foreign-account", "wrong-prompt", "ambiguous-owner"])
def test_first_native_turn_publishes_clock_before_detached_capture(
    native_session, monkeypatch, tmp_path, scenario,
):
    """Start the shared clock on the first scan with an unambiguously owned rollout.

    Parameters: native_session - isolated tracker; monkeypatch - dependency overrides;
        tmp_path - isolated registry and timer state; scenario - rollout ownership case.
    Returns: None.
    """
    print(f"native_session={native_session} monkeypatch={monkeypatch} tmp_path={tmp_path} scenario={scenario}")
    from contextlib import nullcontext
    from datetime import timedelta
    from functools import partial

    from agent_workflow_status import read_workflow_request
    from tracker_sessions import list_sessions, persist_runtime_session_id_for_entry, record_session

    tracker, state, registry, path, _, _ = native_session
    agent = state["agents"]["terminal-closures"]
    home = Path(agent["codex_home"])
    if scenario == "foreign-account":
        home = tmp_path / "different-account"
    agent.update(active_turn=False, active_started_at="", active_turn_id="")
    state["session_context"].clear()
    state["session_agent_tokens"].clear()
    state["session_offsets"].clear()
    prompt = "/goal Check the ACC timer"
    launch_prompt = "/goal Check another timer" if scenario == "wrong-prompt" else prompt
    runtime_id = registry[0]["runtime_session_id"]
    started = datetime.now(timezone.utc).replace(microsecond=0)
    workflow = tmp_path / "workflow" / "new-0.md"
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    for index in range(2 if scenario == "ambiguous-owner" else 1):
        feature = "other-feature" if index else agent["feature_key"]
        if index:
            state["agents"]["other"] = {**agent, "feature_key": feature, "token": "other"}
        record_session(
            kind="codex", project_path="/repo", project_name="repo", summary="Check timer",
            tmux_name=f"acc-codex-first-{index}", session_id=f"new-{index}",
            launch_command=["codex", launch_prompt], copy_prompt=launch_prompt,
            launch_env={"CODEX_HOME": str(home), "CODEX_AGENT_FEATURE_KEY": feature,
                        "ACC_WORKFLOW_FILE": str(workflow.with_name(f"new-{index}.md"))},
            root=tmp_path,
        )
    path.write_text("\n".join(json.dumps(item) for item in (
        {"type": "session_meta", "payload": {
            "id": runtime_id, "cwd": "/repo", "timestamp": started.isoformat(),
        }},
        {"type": "event_msg", "timestamp": started.isoformat(), "payload": {
            "type": "thread_goal_updated", "goal": {
                "objective": prompt[6:], "status": "active", "tokensUsed": 0, "timeUsedSeconds": 0,
            },
        }},
        {"type": "event_msg", "timestamp": started.isoformat(),
         "payload": {"type": "task_started", "turn_id": "first-native-turn"}},
    )) + "\n")

    starts = []
    monkeypatch.setattr(tracker, "locked_state", lambda: nullcontext(state))
    monkeypatch.setattr(tracker, "list_sessions", partial(list_sessions, root=tmp_path))
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda _: [])
    monkeypatch.setattr(tracker, "scan_live_agents", lambda _: 0)
    monkeypatch.setattr(tracker, "stop_rate_limited_turns", lambda _: 0)
    monkeypatch.setattr(tracker, "process_pending_qwen_interrupts", lambda _: None)
    monkeypatch.setattr(tracker, "update_stopped_agents_from_panes", lambda *a, **k: 0)
    monkeypatch.setattr(tracker, "announce_rate_limits_once", lambda *_: None)
    monkeypatch.setattr(tracker, "_maybe_rescan_live_titles", lambda _: 0)
    monkeypatch.setattr(tracker, "deliver_overdue_native_completions", lambda: None)
    monkeypatch.setattr(tracker, "claim_all_agents_finished", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "hook_running_snapshot", lambda *a, **k: {})
    monkeypatch.setattr(tracker, "announce_prompt_start_async", starts.append)
    monkeypatch.setattr(tracker, "publish_agent_status_tick", partial(
        tracker.publish_agent_status_tick, now=started + timedelta(seconds=2),
        state_dir=tmp_path, tmux_has_session=lambda _: True,
        capture_pane=lambda _: "• Working (2s • esc to interrupt)\n› ",
        apply_outlines=False, rate_limit_status={},
    ))

    args = tracker.parse_args(["watch-sessions-once"])
    before_capture = list_sessions(root=tmp_path)
    assert args.func(args) == 0
    published = json.loads((tmp_path / "agent_status_snapshot.json").read_text())
    row = published["by_tmux"]["acc-codex-first-0"]
    if scenario == "matching":
        assert row["phase"] == "RUNNING"
        assert row["run_started_at"] == started.isoformat()
        assert row["task_started_at"] == started.isoformat()
        assert list_sessions(root=tmp_path)[0]["runtime_session_id"] == runtime_id
        checkpoint = read_workflow_request(workflow)
        assert checkpoint["turn_id"] == "first-native-turn"
        assert checkpoint["requested_at_ns"] == int(started.timestamp()) * 1_000_000_000
        assert persist_runtime_session_id_for_entry(before_capture[0], "late-capture", root=tmp_path) is None
        assert len(starts) == 1
        assert args.func(args) == 0
        assert len(starts) == 1
        assert read_workflow_request(workflow) == checkpoint
        with path.open("a") as stream:
            stream.write(json.dumps({
                "type": "event_msg", "timestamp": (started + timedelta(seconds=1)).isoformat(),
                "payload": {"type": "task_complete", "turn_id": "first-native-turn"},
            }) + "\n")
        assert args.func(args) == 0
        finished = json.loads((tmp_path / "agent_status_snapshot.json").read_text())
        assert finished["by_tmux"]["acc-codex-first-0"]["phase"] == "DONE"
        assert finished["by_tmux"]["acc-codex-first-0"]["run_started_at"] == ""
    else:
        assert row["run_started_at"] == ""
        assert all(not entry.get("runtime_session_id") for entry in list_sessions(root=tmp_path))
        assert not starts
    print(None)
