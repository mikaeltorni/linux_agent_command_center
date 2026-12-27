"""Usage snapshots from live rollout events."""
import json

import pytest

from test_agent_tracker_runtime_common import load_tracker_module


@pytest.mark.parametrize("kind", ["codex", "openrouter", "nvidia"])
def test_live_usage_snapshot(tmp_path, monkeypatch, kind):
    """Update usage only for providers whose events own the snapshot.
    Parameters: tmp_path - isolated rollout; monkeypatch - clock and provider overrides; kind - provider.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} kind={kind}")
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "session_kind", lambda path: kind)
    monkeypatch.setattr(tracker, "now", lambda: "today")
    state = {"usage": {kind: {"updated_at": "yesterday"}}}
    path = tmp_path / "session.jsonl"
    record = {"type": "event_msg", "payload": {
        "type": "token_count", "info": {"total_token_usage": {"input_tokens": 23}},
        "rate_limits": {"primary": {"used_percent": 1.25}},
    }}
    assert tracker.process_session_line(state, path, json.dumps(record)) is False
    expected = {"updated_at": "today", "total_token_usage": {"input_tokens": 23},
                "last_token_usage": {}, "model_context_window": None,
                "rate_limits": {"primary": {"used_percent": 1.25}}}
    if kind != "codex":
        expected = {"updated_at": "yesterday"}
    assert state["usage"] == {kind: expected}
    assert tracker.process_session_line(state, path, "{") is False
    assert state["usage"] == {kind: expected}
    print(None)
