"""Exercise the history JSON consumed by the desktop overlay."""

import json
import os
import subprocess
import sys
from pathlib import Path


def test_history_json_is_clean_for_session_and_window_title(tmp_path):
    """Return independently readable history for both public selectors.

    Parameters: tmp_path - isolated state and transcript directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    state = tmp_path / "state"
    registry = state / "sessions" / "registry.json"
    registry.parent.mkdir(parents=True)
    home = tmp_path / "codex"
    transcript = home / "sessions" / "rollout-thread-1.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text(json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "hello"}}) + "\n")
    entry = {"id": "one", "kind": "codex", "summary": "Example", "project_path": "/tmp/history-project", "runtime_session_id": "thread-1", "launch_env": {"CODEX_HOME": str(home)}}
    registry.write_text(json.dumps({"sessions": {"one": entry}}))
    env = {**os.environ, "CODEX_AGENT_TRACKER_STATE_DIR": str(state)}
    executable = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    for selector in (["--session-id", "one"], ["--title", "Example - no worktree"]):
        result = subprocess.run([sys.executable, str(executable), "prompt-history", *selector, "--json"], env=env, text=True, capture_output=True)
        assert result.returncode == 0, (selector, result.stderr)
        data = json.loads(result.stdout)
        assert data["prompts"] == ["hello"], selector
        assert data["turns"][0]["text"] == "hello", selector
    print(None)
