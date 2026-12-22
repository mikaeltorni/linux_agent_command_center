"""OpenCode prompt-history extraction from v2 and legacy SQLite stores."""

from __future__ import annotations

import json
import sqlite3

import session_prompt_history


def test_opencode_v2_messages_parts_and_session_resolution(tmp_path):
    """Read OpenCode v2 user, goal and assistant records with image markers.

    Parameters: tmp_path - isolated OpenCode data and registry environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    path = tmp_path / "opencode" / "opencode.db"
    path.parent.mkdir(parents=True)
    objective = (
        "inspect this screenshot\n\n"
        "The user-provided image attachments below are part of this task. Before solving it, "
        "inspect every path below with your image or file-reading tool:\n"
        '- "/tmp/shot.png"'
    )
    goal_text = (
        "A goal is now active for this session. Work toward it across turns until it is met.\n\n"
        "<untrusted_objective>\n"
        f"{objective}\n"
        "</untrusted_objective>\n\n"
        "Start now."
    )
    session_id = "ses_v2_session"
    with sqlite3.connect(path) as database:
        database.execute(
            "CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, seq INT, "
            "time_created INT, time_updated INT, data TEXT)"
        )
        database.execute(
            "CREATE TABLE session_part (message_id TEXT, session_id TEXT, ordinal INT, type TEXT, "
            "call_id TEXT, time_created INT, time_updated INT, data TEXT)"
        )
        database.execute("CREATE TABLE message (id, session_id, time_created, data)")
        database.execute("CREATE TABLE part (message_id, time_created, data)")
        messages = [
            ("m-goal", "synthetic", 1, {"metadata": {"source": "goal"}, "text": goal_text}),
            ("m-shell", "synthetic", 2, {"metadata": {"source": "shell"}, "text": "shell hidden"}),
            ("m-a1", "assistant", 3, {"content": []}),
            ("m-u2", "user", 4, {"text": "[Image 1] second request", "files": [{"mime": "image/png"}]}),
            ("m-a2", "assistant", 5, {"content": []}),
        ]
        for index, (message_id, message_type, seq, data) in enumerate(messages):
            database.execute(
                "INSERT INTO session_message VALUES (?, ?, ?, ?, ?, ?, ?)",
                (message_id, session_id, message_type, seq, 2000 + index, 2000 + index,
                 json.dumps(data)),
            )
        for message_id, ordinal, part_type, text in [
            ("m-a1", 0, "reasoning", "hidden reasoning"),
            ("m-a1", 1, "text", "visible answer one"),
            ("m-a2", 0, "text", "visible answer two"),
        ]:
            database.execute(
                "INSERT INTO session_part VALUES (?, ?, ?, ?, NULL, ?, ?, ?)",
                (message_id, session_id, ordinal, part_type, 2000 + ordinal, 2000 + ordinal,
                 json.dumps({"type": part_type, "text": text})),
            )
    entry = {
        "kind": "opencode", "runtime_session_id": "",
        "copy_prompt": "/goal inspect this screenshot",
        "launch_command": ["opencode", "--session", session_id, "--prompt", "ignored"],
        "launch_env": {"XDG_DATA_HOME": str(tmp_path)},
    }
    assert session_prompt_history.prompts_for_session(entry) == [
        "/goal inspect this screenshot 🖼 1", "🖼 1 second request",
    ]
    assert session_prompt_history.conversation_for_session(entry) == [
        {"role": "user", "text": "/goal inspect this screenshot 🖼 1",
         "image_sources": ["/tmp/shot.png"]},
        {"role": "agent", "text": "visible answer one"},
        {"role": "user", "text": "🖼 1 second request"},
        {"role": "agent", "text": "visible answer two"},
    ]
    tracked = {"kind": "opencode", "runtime_session_id": session_id, "launch_env": {"XDG_DATA_HOME": str(tmp_path)}}
    assert session_prompt_history.prompts_for_session(tracked) == [
        "/goal inspect this screenshot 🖼 1", "🖼 1 second request",
    ]
    import tracker_sessions
    assert tracker_sessions.assigned_runtime_session_id(entry) == session_id
    assert tracker_sessions.assigned_runtime_session_id({
        "kind": "claude", "launch_command": ["claude", "--session-id", "claude-uuid"],
    }) == "claude-uuid"
    print(None)


def test_opencode_v2_ignores_legacy_mirror_rows(tmp_path):
    """Prefer v2 OpenCode messages over duplicated legacy message/part rows.

    Parameters: tmp_path - isolated OpenCode data directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    path = tmp_path / "opencode" / "opencode.db"
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as database:
        database.execute(
            "CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, seq INT, "
            "time_created INT, time_updated INT, data TEXT)"
        )
        database.execute(
            "CREATE TABLE session_part (message_id TEXT, session_id TEXT, ordinal INT, type TEXT, "
            "call_id TEXT, time_created INT, time_updated INT, data TEXT)"
        )
        database.execute("CREATE TABLE message (id TEXT, session_id TEXT, time_created INT, data TEXT)")
        database.execute("CREATE TABLE part (id TEXT, message_id TEXT, time_created INT, data TEXT)")
        database.execute(
            "INSERT INTO session_message VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("m1", "session-v2", "user", 1, 1, 1, json.dumps({"text": "v2 prompt", "files": []})),
        )
        database.execute(
            "INSERT INTO message VALUES (?, ?, ?, ?)",
            ("m1", "session-v2", 1, json.dumps({"role": "user"})),
        )
        database.execute(
            "INSERT INTO part VALUES (?, ?, ?, ?)",
            ("p1", "m1", 1, json.dumps({"type": "text", "text": "legacy duplicate"})),
        )
    entry = {"kind": "opencode", "runtime_session_id": "session-v2",
             "launch_env": {"XDG_DATA_HOME": str(tmp_path)}}
    assert session_prompt_history.prompts_for_session(entry) == ["v2 prompt"]
    print(None)
