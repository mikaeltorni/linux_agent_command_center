"""test_session_prompt_history checks: harnesses scenarios (split from tests/test_session_prompt_history.py)."""

from __future__ import annotations
import json
import sqlite3
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock
import session_prompt_history

from test_session_prompt_history_common import (
    _FakeGeometry,
    _write,
    _write_vibe_session,
)


def test_claude_history_excludes_tool_results(tmp_path):
    home = tmp_path / "claude"
    _write(home / "projects" / "-repo" / "claude-1.jsonl", [
        {"type": "user", "message": {"role": "user", "content": "start"}},
        {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "tool output"}]}},
        {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": "continue"}]}},
    ])
    entry = {
        "kind": "claude", "runtime_session_id": "claude-1",
        "launch_env": {"CLAUDE_CONFIG_DIR": str(home)}, "copy_prompt": "start",
    }

    assert session_prompt_history.prompts_for_session(entry) == ["start", "continue"]
    assert session_prompt_history.conversation_for_session(entry) == [
        {"role": "user", "text": "start"}, {"role": "user", "text": "continue"},
    ]


def test_claude_history_shows_only_prompts_the_user_sent(tmp_path):
    """Keep the user's latest prompt last when Claude Code adds its own user records.

    Parameters: tmp_path - isolated Claude home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "claude"
    notification = "<task-notification>\n<task-id>b1</task-id>\n</task-notification>"
    quoted = f"{notification}\nwhy is this shown?"

    def user(content, **fields):
        """Build one Claude user record.

        Parameters: content - message content; fields - extra record fields.
        Returns: the transcript record.
        """
        print(f"content={content!r} fields={fields!r}")
        result = {"type": "user", "message": {"role": "user", "content": content}, **fields}
        print(f"result={result!r}")
        return result

    _write(home / "projects" / "-repo" / "claude-injected.jsonl", [
        user("start"),
        user(quoted, origin={"kind": "human"}),
        user("<command-message>review</command-message>\n<command-name>/review</command-name>\n"
             "<command-args>the diff</command-args>"),
        user("<command-message>init</command-message>\n<command-name>/init</command-name>"),
        user("latest", origin={"kind": "human"}),
        user(notification, origin={"kind": "task-notification"}, promptSource="system"),
        user([{"type": "text", "text": notification}]),
        user("<command-name>/usage</command-name>\n<command-message>usage</command-message>\n"
             "<command-args></command-args>", rowSource="local"),
        user("<local-command-stdout>Login successful</local-command-stdout>", rowSource="local"),
        user([{"type": "text", "text": "[Request interrupted by user for tool use]"}]),
    ])
    entry = {
        "kind": "claude", "runtime_session_id": "claude-injected",
        "launch_env": {"CLAUDE_CONFIG_DIR": str(home)}, "copy_prompt": "start",
    }
    expected = ["start", quoted, "/review the diff", "/init", "latest"]

    assert session_prompt_history.prompts_for_session(entry) == expected
    assert [turn["text"] for turn in session_prompt_history.conversation_for_session(entry)] == expected
    assert [turn["text"] for turn in session_prompt_history.discussion_for_session(entry)] == expected
    print(None)


def test_claude_discussion_waits_for_end_turn_and_keeps_text_after_thinking(tmp_path):
    home = tmp_path / "claude"
    path = home / "projects" / "-repo" / "claude-summary.jsonl"
    records = [
        {"timestamp": "2026-09-23T08:00:00Z", "type": "user", "message": {"role": "user", "content": "start"}},
        {"timestamp": "2026-09-23T08:10:00Z", "type": "assistant", "message": {"id": "working", "role": "assistant", "stop_reason": "tool_use", "content": [{"type": "thinking", "thinking": "private"}]}},
        {"timestamp": "2026-09-23T08:10:01Z", "type": "assistant", "message": {"id": "working", "role": "assistant", "stop_reason": "tool_use", "content": [{"type": "text", "text": "checking"}]}},
    ]
    _write(path, records)
    entry = {"kind": "claude", "runtime_session_id": "claude-summary",
             "launch_env": {"CLAUDE_CONFIG_DIR": str(home)}}
    assert session_prompt_history.discussion_for_session(entry) == [
        {"role": "user", "text": "start", "at": "2026-09-23T08:00:00+00:00"},
    ]
    records.extend([
        {"timestamp": "2026-09-23T09:26:00Z", "type": "assistant", "message": {"id": "final", "role": "assistant", "stop_reason": "end_turn", "content": [{"type": "thinking", "thinking": "private"}]}},
        {"timestamp": "2026-09-23T09:26:01Z", "type": "assistant", "message": {"id": "final", "role": "assistant", "stop_reason": "end_turn", "content": [{"type": "text", "text": "done"}]}},
    ])
    _write(path, records)
    assert session_prompt_history.discussion_for_session(entry) == [
        {"role": "user", "text": "start", "at": "2026-09-23T08:00:00+00:00"},
        {"role": "work", "text": "Agent finished after 2 messages", "at": "2026-09-23T09:26:01+00:00"},
        {"role": "agent", "text": "done", "at": "2026-09-23T09:26:01+00:00"},
    ]


def test_grok_history_joins_user_chunks_but_not_agent_chunks(tmp_path):
    home = tmp_path / "grok"
    _write(home / "sessions" / "launch" / "grok-1" / "updates.jsonl", [
        {"params": {"update": {"sessionUpdate": "user_message_chunk", "content": {"type": "text", "text": "make "}, "_meta": {"promptIndex": 0}}}},
        {"params": {"update": {"sessionUpdate": "user_message_chunk", "content": {"type": "text", "text": "it work"}, "_meta": {"promptIndex": 0}}}},
        {"params": {"update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "assistant reply"}}}},
        {"params": {"update": {"sessionUpdate": "user_message_chunk", "content": {"type": "text", "text": "again"}, "_meta": {"promptIndex": 1}}}},
    ])
    entry = {"kind": "grok", "runtime_session_id": "grok-1", "launch_env": {"GROK_HOME": str(home)}}
    assert session_prompt_history.prompts_for_session(entry) == ["make it work", "again"]
    assert session_prompt_history.conversation_for_session(entry) == [
        {"role": "user", "text": "make it work"},
        {"role": "agent", "text": "assistant reply"},
        {"role": "user", "text": "again"},
    ]


def test_grok_discussion_waits_for_turn_completed(tmp_path):
    home = tmp_path / "grok"
    path = home / "sessions" / "launch" / "grok-summary" / "updates.jsonl"
    records = [
        {"timestamp": "2026-09-23T08:00:00Z", "params": {"update": {"sessionUpdate": "user_message_chunk", "content": {"type": "text", "text": "start"}}}},
        {"timestamp": "2026-09-23T08:10:00Z", "params": {"update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "done"}}}},
    ]
    _write(path, records)
    entry = {"kind": "grok", "runtime_session_id": "grok-summary", "launch_env": {"GROK_HOME": str(home)}}
    assert session_prompt_history.discussion_for_session(entry) == [
        {"role": "user", "text": "start", "at": "2026-09-23T08:00:00+00:00"},
    ]
    records.append({"timestamp": "2026-09-23T08:10:00Z", "params": {"update": {"sessionUpdate": "turn_completed"}}})
    _write(path, records)
    assert session_prompt_history.discussion_for_session(entry) == [
        {"role": "user", "text": "start", "at": "2026-09-23T08:00:00+00:00"},
        {"role": "work", "text": "Agent finished after 1 message", "at": "2026-09-23T08:10:00+00:00"},
        {"role": "agent", "text": "done", "at": "2026-09-23T08:10:00+00:00"},
    ]


def test_cline_history_uses_exact_session_messages_document(tmp_path):
    home = tmp_path / "cline"
    path = home / "data" / "sessions" / "cline-1" / "cline-1.messages.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"messages": [
        {"role": "user", "content": [{"type": "text", "text": "start"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "response"}]},
        {"role": "user", "content": "follow up"},
    ]}), encoding="utf-8")
    entry = {"kind": "cline", "runtime_session_id": "cline-1", "launch_env": {"CLINE_HOME": str(home)}}
    assert session_prompt_history.prompts_for_session(entry) == ["start", "follow up"]
    assert session_prompt_history.conversation_for_session(entry) == [
        {"role": "user", "text": "start"}, {"role": "agent", "text": "response"},
        {"role": "user", "text": "follow up"},
    ]


def test_opencode_history_uses_user_text_parts_in_one_session(tmp_path):
    path = tmp_path / "opencode" / "opencode.db"
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as database:
        database.execute("CREATE TABLE message (id TEXT, session_id TEXT, time_created INT, data TEXT)")
        database.execute("CREATE TABLE part (id TEXT, message_id TEXT, time_created INT, data TEXT)")
        for message_id, session_id, role, text in [
            ("m1", "session-1", "user", "first"),
            ("m2", "session-1", "assistant", "assistant"),
            ("m3", "session-1", "user", "second"),
            ("m4", "session-2", "user", "other session"),
        ]:
            database.execute("INSERT INTO message VALUES (?, ?, 1, ?)", (message_id, session_id, json.dumps({"role": role})))
            database.execute("INSERT INTO part VALUES (?, ?, 1, ?)", (message_id + "p", message_id, json.dumps({"type": "text", "text": text})))
    entry = {"kind": "opencode", "runtime_session_id": "session-1", "launch_env": {"XDG_DATA_HOME": str(tmp_path)}}
    assert session_prompt_history.prompts_for_session(entry) == ["first", "second"]
    assert session_prompt_history.conversation_for_session(entry) == [
        {"role": "user", "text": "first"},
        {"role": "agent", "text": "assistant"},
        {"role": "user", "text": "second"},
    ]
