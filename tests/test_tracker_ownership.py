"""Public tracker selection and account isolation."""
from test_agent_tracker_runtime_common import load_tracker_module


def test_rollout_ownership(monkeypatch, tmp_path):
    """Match account and thread together even with stale bindings.
    Parameters: monkeypatch - registry and log isolation, tmp_path - account root.
    Returns: None.
    """
    print("monkeypatch=<fixture> tmp_path=<account>")
    tracker = load_tracker_module()
    thread = "12345678-0000-0000-0000-000000000001"
    path = tmp_path / "sessions" / f"rollout-{thread}.jsonl"
    foreign = tmp_path / "another" / "sessions" / path.name
    env = {"CODEX_HOME": str(tmp_path), "ACC_FEATURE_KEY": "one"}
    monkeypatch.setattr(tracker, "list_sessions", lambda: [{"runtime_session_id": thread, "launch_env": env}])
    monkeypatch.setattr(tracker, "append_log", lambda *args: None)
    agents = {k: dict(token=k, kind="codex", started_at=k, feature_key="one", cwd="/repo")
              for k in ("b", "a", "c")}
    state = {"agents": agents, "session_agent_tokens": {str(foreign): "b"}}
    assert tracker.best_agent_for_session(state, foreign, "/repo") == {}
    assert not state["session_agent_tokens"]
    agents["a"]["discovered"] = True
    assert tracker.best_agent_for_session(state, path, None) is agents["b"]
    for agent in agents.values():
        agent["discovered"] = True
    assert tracker.best_agent_for_session(state, path, None) is agents["c"]
    legacy = tmp_path / "legacy.jsonl"
    agents["a"].update(active_turn=True, active_turn_id="turn", active_started_at="z")
    agents["b"].update(active_turn=True)
    state["session_context"] = {str(legacy): {"turn_id": "turn"}}
    assert tracker.best_agent_for_session(state, legacy, "/repo") is agents["a"]
    assert tracker.active_agents(state) == [agents["b"], agents["a"]]
    assert tracker.tracked_agents(state) == [agents[k] for k in "abc"]
    print(None)
