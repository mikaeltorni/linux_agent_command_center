"""Verify final-agent wording through public lifecycle commands without audio."""
from contextlib import contextmanager
from importlib.machinery import SourceFileLoader
import importlib.util
from pathlib import Path

import pytest


@pytest.mark.parametrize("other_active", [False, True])
@pytest.mark.parametrize("completion_message", ["Project widget done with testing", ""])
@pytest.mark.parametrize("project_path", ["", "/repo/widget"])
def test_last_turn_appends_all_agents_finished(monkeypatch, tmp_path, other_active, completion_message, project_path):
    """Append the final-agent sentence only after the last active turn ends.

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
        assert message.endswith(". All agents finished.")
        fallback = "codex finished on widget" if project_path else "Finished working on Project widget"
        assert message == f"{completion_message or fallback}. All agents finished."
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
        assert final_message == "Other done. All agents finished."
    print(None)
