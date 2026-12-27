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
