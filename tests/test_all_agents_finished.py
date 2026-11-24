"""Verify final-agent wording through public lifecycle commands without audio."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from importlib.machinery import SourceFileLoader
import importlib.util
from pathlib import Path

import pytest

import agent_status_publisher as publisher


@pytest.mark.parametrize("other_active", [False, True])
@pytest.mark.parametrize("completion_message", ["Project widget done with testing", ""])
@pytest.mark.parametrize("project_path", ["", "/repo/widget"])
def test_last_turn_combines_all_agents_finished(monkeypatch, tmp_path, other_active, completion_message, project_path):
    """Speak one combined announcement after the last active turn ends.

    Parameters: monkeypatch - isolated replacements; tmp_path - scratch state; other_active - sibling turn state; completion_message - explicit or fallback message; project_path - optional project folder.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} other_active={other_active} completion_message={completion_message} project_path={project_path}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    path = Path(__file__).resolve().parents[1] / "scripts/codex-agent-tracker"
    loader = SourceFileLoader("tracker_all_finished", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    state = {"agents": {
        "last": {"token": "last", "kind": "codex", "label": "Codex", "voice": "af_sky", "project_name": "widget", "project_path": project_path, "completion_message": completion_message},
        "other": {"token": "other", "active_turn": other_active, "kind": "claude", "voice": "af_sky", "completion_message": "Other done"},
        "idle": {"token": "idle", "active_turn": False, "show_until": tracker.now()},
    }}

    @contextmanager
    def locked():
        """Provide isolated mutable lifecycle state.

        Parameters: none.
        Returns: context yielding tracker state.
        """
        print("parameters=none")
        yield state
        print(None)

    calls = []
    monkeypatch.setattr(tracker, "locked_state", locked)
    monkeypatch.setattr(tracker, "load_state", lambda: state)
    monkeypatch.setattr(tracker, "append_log", lambda *args: None)
    monkeypatch.setattr(tracker, "reset_prompt_workflow", lambda *args: False)
    monkeypatch.setattr(tracker, "finish_agent_workflow", lambda *args: None)
    monkeypatch.setattr(tracker, "announce_prompt_start_async", lambda *args: None)
    monkeypatch.setattr(tracker, "stored_completion_message", lambda *args: "")
    monkeypatch.setattr(tracker, "spawn_agent_tts", lambda argv, **kwargs: calls.append(argv))
    start = tracker.parse_args(["turn-start", "--token", "last", "--turn-id", "turn-1"])
    assert start.func(start) == 0
    assert state["agents"]["last"]["active_turn"] is True
    stale = tracker.parse_args(["turn-complete", "--token", "last", "--turn-id", "old-turn"])
    assert stale.func(stale) == 0
    assert state["agents"]["last"]["active_turn"] is True
    assert state["agents"]["other"]["active_turn"] is other_active
    assert calls == []
    finish = tracker.parse_args(["turn-complete", "--token", "last", "--turn-id", "turn-1"])
    assert finish.func(finish) == 0
    assert state["agents"]["last"]["active_turn"] is False
    assert state["agents"]["other"]["active_turn"] is other_active
    assert len(calls) == 1
    message = calls[0][calls[0].index("--completion-message") + 1]
    if other_active:
        assert message == completion_message
    else:
        fallback = "codex finished on widget" if project_path else "Finished working on Project widget"
        assert message == f"All agents finished with {completion_message or fallback}."
    # Duplicate and stale end hooks must not repeat the suffix or alter siblings.
    assert finish.func(finish) == 0
    assert len(calls) == 1
    assert state["agents"]["other"]["active_turn"] is other_active
    assert state["agents"]["last"]["active_turn"] is False
    if other_active:
        other_finish = tracker.parse_args(["turn-complete", "--token", "other"])
        assert other_finish.func(other_finish) == 0
        assert state["agents"]["other"]["active_turn"] is False
        assert len(calls) == 2
        final_message = calls[-1][calls[-1].index("--completion-message") + 1]
        assert final_message == "All agents finished with Other done."
    print(None)


@pytest.mark.parametrize("hook_timing", ["before-timeout", "after-timeout", "cached-after-timeout", "footer"])
def test_publisher_leaves_one_announcement_for_the_last_turn(monkeypatch, tmp_path, hook_timing):
    """Exercise a native completion observed by the publisher ahead of the public end hook.

    Parameters: monkeypatch - external-effect replacements; tmp_path - shared isolated ledger; hook_timing - completion evidence and delay before hook delivery.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} hook_timing={hook_timing}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    path = Path(__file__).resolve().parents[1] / "scripts/codex-agent-tracker"
    loader = SourceFileLoader("tracker_publisher_first", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    calls = []
    monkeypatch.setattr(tracker, "spawn_agent_tts", lambda argv, **kwargs: calls.append(argv))
    monkeypatch.setattr(tracker, "announce_prompt_start_async", lambda *args: None)
    monkeypatch.setattr(tracker, "append_log", lambda *args: None)
    monkeypatch.setattr(tracker, "reset_prompt_workflow", lambda *args: False)
    monkeypatch.setattr(tracker, "finish_agent_workflow", lambda *args: None)
    monkeypatch.setattr(publisher, "publish_model_status_bar", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher, "remember_finished_cli_windows", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher, "attach_task_estimates", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher.subprocess, "Popen", lambda argv, **kwargs: calls.append(argv))
    monkeypatch.setattr(publisher.shutil, "which", lambda name: "/mock/agent-tts")
    message = "Project widget done with testing!"
    cached = hook_timing == "cached-after-timeout"
    monkeypatch.setattr(tracker, "stored_completion_message", lambda *args: message if cached else "")
    agent = {"token": "last", "kind": "codex", "voice": "af_sky",
             "completion_message": "" if cached else message}
    tracker.STATE_FILE.write_text(json.dumps({"boot_id": tracker.boot_id(), "agents": {"last": agent}}))
    start = tracker.parse_args(["turn-start", "--token", "last", "--turn-id", "turn-1"])
    assert start.func(start) == 0
    observed_at = datetime.now(timezone.utc)
    state = tracker.load_state()
    agent = state["agents"]["last"]
    if hook_timing != "footer":
        agent.update(active_turn=False, session_completion_pending_hook=True,
                     session_completion_turn_id="turn-1", active_completed_at=observed_at.isoformat())
        tracker.STATE_FILE.write_text(json.dumps(state))
    entries = [publisher.AgentStatusEntry(key="last", run_token="last", tmux_name="acc-last",
               phase="DONE", last_activity_at=observed_at, ready_completed_at=observed_at,
               phase_reason="completed-footer")]
    monkeypatch.setattr(publisher, "build_agent_status_entries", lambda *args, **kwargs: entries)
    publisher.publish_agent_status_tick(state, [], now=observed_at, state_dir=tmp_path,
                                       apply_outlines=False, activity_state={}, rate_limit_status={})
    assert calls == []
    if hook_timing.endswith("after-timeout"):
        for seconds in (11, 12):
            publisher.publish_agent_status_tick(
                state, [], now=observed_at + timedelta(seconds=seconds), state_dir=tmp_path,
                apply_outlines=False, activity_state={}, rate_limit_status={},
                completion_text=tracker.agent_completion_text,
            )
            assert len(calls) == 1
    expected = "All agents finished with Project widget done with testing!"
    finish = tracker.parse_args(["turn-complete", "--token", "last", "--turn-id", "turn-1"])
    assert finish.func(finish) == 0
    assert finish.func(finish) == 0
    assert len(calls) == 1
    assert calls[0][calls[0].index("--completion-message") + 1] == expected
    print(None)


@pytest.mark.parametrize("ending", ["hook-first", "watch-first", "other-running", "wrong-feature", "explicit-text", "untracked"])
def test_direct_stop_announcement_uses_tracked_completion(monkeypatch, tmp_path, ending):
    """Replay the direct Codex Stop path used by the Phrase Automation session.

    Parameters: monkeypatch - isolated external effects; tmp_path - tracker state; ending - hook ordering or presence of other work.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} ending={ending}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("CODEX_AGENT_RUN_ID", "phrase-run" if ending != "untracked" else "unknown")
    monkeypatch.delenv("ATTS_LIFECYCLE_TRACKED", raising=False)
    path = Path(__file__).resolve().parents[1] / "scripts/codex-agent-tracker"
    loader = SourceFileLoader("tracker_direct_stop", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)

    calls = []
    monkeypatch.setattr(tracker, "run_agent_tts", lambda argv: calls.append(argv))
    monkeypatch.setattr(tracker, "spawn_agent_tts", lambda argv, **kwargs: calls.append(argv))
    monkeypatch.setattr(tracker, "announce_prompt_start_async", lambda *args: None)
    monkeypatch.setattr(tracker, "append_log", lambda *args: None)
    monkeypatch.setattr(tracker, "reset_prompt_workflow", lambda *args: False)
    monkeypatch.setattr(tracker, "finish_agent_workflow", lambda *args: None)
    monkeypatch.setattr(tracker, "list_sessions", lambda: [])
    monkeypatch.setattr(tracker, "native_interruption_times", lambda *args: {})
    message = "Project Phrase automation done with Git clone clipboard project"
    monkeypatch.setattr(tracker, "stored_completion_message", lambda *args: message)
    monkeypatch.setattr(tracker, "summarized_completion_message", lambda *args: message)
    monkeypatch.setattr(publisher, "publish_model_status_bar", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher, "remember_finished_cli_windows", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher, "attach_task_estimates", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher.subprocess, "Popen", lambda argv, **kwargs: calls.append(argv))

    agent = {"token": "phrase-run", "kind": "codex", "voice": "af_bella",
             "feature_key": "phrase-launch", "project_name": "Phrase automation",
             "project_path": "/repo/phrase_automation"}
    other = {"token": "other", "kind": "codex", "voice": "af_bella",
             "project_name": "Phrase automation", "active_turn": ending == "other-running",
             "completion_message": "Other session done"}
    tracker.STATE_FILE.write_text(json.dumps({
        "boot_id": tracker.boot_id(), "agents": {"phrase-run": agent, "other": other},
    }))
    start = tracker.parse_args(["turn-start", "--token", "phrase-run", "--turn-id", "phrase-turn"])
    assert start.func(start) == 0
    rollout = tmp_path / "rollout.jsonl"
    monkeypatch.setattr(tracker, "best_agent_for_session", lambda state, *args: state["agents"]["phrase-run"])
    native_completion = json.dumps({"type": "event_msg", "payload": {
        "type": "task_complete", "turn_id": "phrase-turn",
    }})
    if ending == "watch-first":
        with tracker.locked_state() as state:
            tracker.process_session_line(state, rollout, native_completion)
        assert calls == []
    feature_key = "another-launch" if ending == "wrong-feature" else "phrase-launch"
    explicit = "Clipboard project ready!" if ending == "explicit-text" else ""
    stop = tracker.parse_args([
        "announce", "--event", "finish", "--voice", "af_bella", "--label", "codex",
        "--feature-key", feature_key, "--project-name", "Phrase automation",
        "--project-path", "/repo/phrase_automation", "--codex-home", str(tmp_path),
        "--completion-message", explicit,
    ])
    assert stop.func(stop) == 0
    assert len(calls) == 1
    standalone = ending in {"wrong-feature", "untracked"}
    if standalone or ending == "other-running":
        expected = message
    elif explicit:
        expected = "All agents finished with Clipboard project ready!"
    else:
        expected = f"All agents finished with {message}."
    assert calls[0][calls[0].index("--completion-message") + 1] == expected
    assert stop.func(stop) == 0
    assert len(calls) == 1

    state = tracker.load_state()
    assert state["agents"]["phrase-run"]["active_turn"] is standalone
    assert state["agents"]["other"]["active_turn"] is (ending == "other-running")
    if standalone:
        print(None)
        return
    if ending != "watch-first":
        with tracker.locked_state() as state:
            tracker.process_session_line(state, rollout, native_completion)
    assert not tracker.load_state()["agents"]["phrase-run"].get("session_completion_pending_hook")
    native_stop = tracker.parse_args(["turn-complete", "--token", "phrase-run", "--turn-id", "phrase-turn"])
    assert native_stop.func(native_stop) == 0
    if ending == "other-running":
        last = tracker.parse_args(["turn-complete", "--token", "other"])
        assert last.func(last) == 0
        assert len(calls) == 2
        assert "All agents finished with Other session done." in calls[1]
    monkeypatch.setattr(publisher, "build_agent_status_entries", lambda *args, **kwargs: [])
    for seconds in (1, 20):
        publisher.publish_agent_status_tick(
            tracker.load_state(), [], now=datetime.now(timezone.utc) + timedelta(seconds=seconds),
            state_dir=tmp_path, apply_outlines=False, activity_state={}, rate_limit_status={},
            completion_text=tracker.agent_completion_text,
        )
    assert len(calls) == (2 if ending == "other-running" else 1)
    print(None)
