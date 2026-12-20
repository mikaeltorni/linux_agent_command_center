"""Status-preview image markers and bounding behavior for harness prompts."""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from acc_model_status_bar import build_model_status_payload  # noqa: E402

NOW = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)


def test_opencode_v2_goal_context_shows_image_marker_after_bounding(tmp_path):
    """Read an OpenCode v2 /goal objective and keep its image marker in status previews.

    Parameters: tmp_path - isolated OpenCode database and tracker state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import sqlite3
    data_home = tmp_path / "opencode-data"
    database = data_home / "opencode/opencode.db"
    database.parent.mkdir(parents=True)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, seq INT, "
            "time_created INT, time_updated INT, data TEXT)"
        )
        connection.execute(
            "CREATE TABLE session_part (message_id TEXT, session_id TEXT, ordinal INT, type TEXT, "
            "call_id TEXT, time_created INT, time_updated INT, data TEXT)"
        )
        connection.execute("CREATE TABLE message (id, session_id, time_created, data)")
        connection.execute("CREATE TABLE part (message_id, time_created, data)")
        for index, (session_id, objective) in enumerate([
            (
                "ses_short_goal",
                "can you see the image, right?\n\n"
                "The user-provided image attachments below are part of this task. Before solving it, "
                "inspect every path below with your image or file-reading tool:\n"
                '- "/tmp/private-screenshot.png"',
            ),
            (
                "ses_long_goal",
                ("describe this very long screenshot carefully " * 10).strip() + "\n\n"
                "The user-provided image attachments below are part of this task. Before solving it, "
                "inspect every path below with your image or file-reading tool:\n"
                '- "/tmp/long-screenshot.png"',
            ),
        ]):
            goal_text = (
                "A goal is now active for this session. Work toward it across turns until it is met.\n\n"
                "<untrusted_objective>\n"
                f"{objective}\n"
                "</untrusted_objective>\n\n"
                "Start now."
            )
            connection.execute(
                "INSERT INTO session_message VALUES (?, ?, 'synthetic', 1, ?, ?, ?)",
                (f"m{index}", session_id, index + 1, index + 1,
                 json.dumps({"metadata": {"source": "goal"}, "text": goal_text})),
            )
    registry = [
        {
            "id": "short-goal", "kind": "opencode", "tmux_name": "acc-opencode-short",
            "runtime_session_id": "", "copy_prompt": "/goal can you see the image, right?",
            "launch_command": ["opencode", "--session", "ses_short_goal"],
            "launch_env": {"XDG_DATA_HOME": str(data_home)},
        },
        {
            "id": "long-goal", "kind": "opencode", "tmux_name": "acc-opencode-long",
            "runtime_session_id": "",
            "copy_prompt": "/goal " + ("describe this very long screenshot carefully " * 10).strip(),
            "launch_command": ["opencode", "--session", "ses_long_goal"],
            "launch_env": {"XDG_DATA_HOME": str(data_home)},
        },
    ]
    active = [
        {"key": "short-goal", "kind": "opencode", "phase": "RUNNING", "tmux_name": "acc-opencode-short"},
        {"key": "long-goal", "kind": "opencode", "phase": "RUNNING", "tmux_name": "acc-opencode-long"},
    ]
    agents = {
        agent["key"]: agent
        for provider in build_model_status_payload(active, registry, now=NOW)["providers"]
        for agent in provider["agents"]
    }
    assert agents["short-goal"]["session_context"] == {
        "kind": "prompt", "text": "/goal can you see the image, right? 🖼 1",
    }
    preview = agents["long-goal"]["session_context"]["text"]
    assert preview.startswith("/goal describe this very long screenshot carefully")
    assert preview.endswith("🖼 1")
    assert len(preview) <= 240
    assert "/tmp/" not in preview
    assert "/tmp/" not in agents["short-goal"]["session_context"]["text"]
    print(None)
