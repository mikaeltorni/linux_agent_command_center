"""Public session capture checks for provider-specific ownership."""
import json
import os
from urllib.parse import quote

from test_agent_tracker_runtime_common import load_tracker_module


def test_grok_implementer_before_worker(tmp_path):
    """Use a nested worker only when no eligible parent remains.
    Parameters: tmp_path - isolated runtime home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    tracker = load_tracker_module()
    root = tmp_path / "sessions" / quote(str(tmp_path.resolve()), safe="")
    (root / "main/subagents/child").mkdir(parents=True)
    (root / "child").mkdir()
    os.utime(root / "main", (100, 100))
    os.utime(root / "child", (200, 200))
    for since, blocked, expected in [
        (102, set(), "main"), (102.5, set(), "child"),
        (0, {" main "}, "child"), (203, set(), ""),
    ]:
        result = tracker.latest_grok_session_id(
            str(tmp_path), str(tmp_path), since_epoch=since, exclude_ids=blocked,
        )
        assert result == expected, (since, blocked)
    print(None)


def test_codex_launch_evidence(tmp_path):
    """Only accept matching evidence preceding the first assistant response.
    Parameters: tmp_path - isolated runtime home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    tracker = load_tracker_module()
    root = tmp_path / "sessions"
    root.mkdir()
    path = root / "example.jsonl"
    entry = {"kind": "codex", "launch_env": {"CODEX_HOME": str(tmp_path)},
             "copy_prompt": "/goal demo", "launch_command": ["codex", "--image", "/img", "/goal demo"]}
    assistant = {"type": "response_item", "payload": {"type": "message", "role": "assistant"}}
    user = {"type": "response_item", "payload": {"type": "message", "role": "user",
            "content": [{"type": "input_text", "text": "/goal demo"}]}}
    image = {"type": "response_item", "payload": {"type": "message", "role": "user",
             "content": [{"type": "input_image"}, {"type": "input_text", "text": 'path="/img"'}]}}
    goal = {"type": "event_msg", "payload": {"type": "thread_goal_updated",
            "goal": {"objective": "demo\n\nReferenced image files:\n- /img"}}}
    for rows, expected in [([assistant, user], False), ([user], True), ([goal], True),
                           ([image], True), ([], False), ([assistant, goal], False)]:
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        assert tracker.runtime_session_id_exists(entry, "example") is expected, rows
    print(None)


def test_claude_project_history(tmp_path, monkeypatch):
    """Preserve first usable labels, newest-first limits and project matching.
    Parameters: tmp_path - disposable home; monkeypatch - home override.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("HOME", str(tmp_path))
    tracker = load_tracker_module()
    root = tmp_path / ".claude/projects/demo"
    root.mkdir(parents=True)
    old = root / "old.jsonl"
    old.write_text('{"cwd":"/old","type":"summary","summary":"Older"}\n')
    new = root / "new.jsonl"
    new.write_text('bad json\n{"cwd":"/new","type":"user","message":{"content":"<wrapper>"}}\n'
                   '{"type":"user","message":{"content":[{"type":"text","text":"  One  two "}]}}\n')
    os.utime(old, (10, 10))
    os.utime(new, (20, 20))
    assert tracker.claude_all_sessions(1) == [
        {"session_id": "new", "cwd": "/new", "label": "One two", "mtime": 20}]
    assert tracker.latest_claude_session_id("/old") == "old"
    assert tracker.latest_claude_session_id("/none") == ""
    assert tracker.claude_all_sessions(0) == []
    print(None)


def test_rollout_discovery_and_exclusion(tmp_path, monkeypatch):
    """Keep symlink names, ignore directory cycles and reject stale or claimed launches.
    Parameters: tmp_path - account home; monkeypatch - discovery and claim overrides.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    root = tmp_path / "sessions"
    sub = root / "sub"
    sub.mkdir(parents=True)
    (sub / "cycle").symlink_to(root)
    path = sub / "match.jsonl"
    path.write_text('{"type":"session_meta","payload":{"id":"match","cwd":"/repo",'
                    '"timestamp":"2026-09-23T09:59:58Z"}}\n')
    link = root / "link.jsonl"
    link.symlink_to(path)
    monkeypatch.setattr(tracker, "session_roots", lambda: [root, tmp_path / "missing"])
    assert set(tracker.list_session_files()) == {link, path}
    claimed = set()
    monkeypatch.setattr(tracker, "claimed_runtime_session_ids", lambda *args, **kwargs: claimed)
    env = {"CODEX_HOME": str(tmp_path)}
    for created, blocked, expected in [("00", False, "match"), ("01", False, ""), ("00", True, "")]:
        claimed.clear()
        if blocked:
            claimed.add("match")
        entry = {"id": "test", "created_at": f"2026-09-23T10:00:{created}Z"}
        assert tracker.lookup_runtime_session_id("codex", "/repo", env, entry=entry) == expected
    print(None)
