"""test_session_prompt_history checks: codex scenarios (split from tests/test_session_prompt_history.py)."""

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


def test_codex_history_reads_only_exact_runtime_session_and_skips_tool_records(tmp_path):
    home = tmp_path / "codex"
    wanted = "test-session-1"
    _write(home / "sessions" / f"rollout-{wanted}.jsonl", [
        {"type": "event_msg", "payload": {"type": "user_message", "message": "first prompt"}},
        {"type": "response_item", "payload": {"type": "function_call_output", "output": "private tool output"}},
        {"type": "event_msg", "payload": {"type": "user_message", "message": "follow up\nwith detail"}},
    ])
    _write(home / "sessions" / "rollout-test-session-2.jsonl", [
        {"type": "event_msg", "payload": {"type": "user_message", "message": "other session"}},
    ])
    entry = {
        "kind": "codex", "runtime_session_id": wanted,
        "launch_env": {"CODEX_HOME": str(home)}, "copy_prompt": "first prompt",
    }

    assert session_prompt_history.prompts_for_session(entry) == [
        "first prompt", "follow up\nwith detail",
    ]


def test_conversation_preserves_order_and_skips_codex_tool_and_context_records(tmp_path):
    home = tmp_path / "codex"
    _write(home / "sessions" / "rollout-thread-1.jsonl", [
        {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hidden context"}], "internal_chat_message_metadata_passthrough": {"content_item_kinds": ["agents_md.instructions"]}}},
        {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hello"}], "internal_chat_message_metadata_passthrough": {"content_item_kinds": ["user.text"]}}},
        {"type": "event_msg", "payload": {"type": "user_message", "message": "hello"}},
        {"type": "response_item", "payload": {"type": "function_call_output", "output": "secret"}},
        {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "hi there"}]}},
        {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "again"}], "internal_chat_message_metadata_passthrough": {"content_item_kinds": ["user.text"]}}},
    ])
    entry = {"kind": "codex", "runtime_session_id": "thread-1", "launch_env": {"CODEX_HOME": str(home)}}
    assert session_prompt_history.conversation_for_session(entry) == [
        {"role": "user", "text": "hello"},
        {"role": "agent", "text": "hi there"},
        {"role": "user", "text": "again"},
    ]


def test_codex_discussion_tracks_model_and_effort_for_each_prompt(tmp_path):
    home = tmp_path / "codex"
    _write(home / "sessions" / "rollout-model-history.jsonl", [
        {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "turn-one"}},
        {"type": "turn_context", "payload": {
            "turn_id": "turn-one", "model": "gpt-6-luna", "effort": "xhigh",
        }},
        {"type": "event_msg", "payload": {"type": "user_message", "message": "first prompt"}},
        {"type": "response_item", "payload": {
            "type": "message", "role": "assistant", "phase": "final_answer",
            "content": [{"type": "output_text", "text": "first answer"}],
        }},
        {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "turn-one"}},
        {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "turn-two"}},
        {"type": "turn_context", "payload": {
            "turn_id": "turn-two", "model": "gpt-6.1-sol", "effort": "low",
        }},
        {"type": "event_msg", "payload": {"type": "user_message", "message": "second prompt"}},
        {"type": "response_item", "payload": {
            "type": "message", "role": "assistant", "phase": "final_answer",
            "content": [{"type": "output_text", "text": "second answer"}],
        }},
        {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "turn-two"}},
    ])
    entry = {
        "kind": "codex", "runtime_session_id": "model-history",
        "launch_env": {"CODEX_HOME": str(home)},
    }

    conversation_users = [
        turn for turn in session_prompt_history.conversation_for_session(
            entry, include_metadata=True,
        ) if turn["role"] == "user"
    ]
    discussion_users = [
        turn for turn in session_prompt_history.discussion_for_session(entry)
        if turn["role"] == "user"
    ]
    expected = [
        {"model": "gpt-6-luna", "effort": "xhigh"},
        {"model": "gpt-6.1-sol", "effort": "low"},
    ]
    assert [
        {key: turn[key] for key in ("model", "effort")}
        for turn in conversation_users
    ] == expected
    assert [
        {key: turn[key] for key in ("model", "effort")}
        for turn in discussion_users
    ] == expected


def test_codex_style_history_falls_back_to_user_response_items_without_events(tmp_path):
    """Local/Qwen rollouts may record user turns only as response items."""
    home = tmp_path / "qwen"
    _write(home / "sessions" / "rollout-qwen-1.jsonl", [
        {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "first"}]}},
        {"type": "response_item", "payload": {"type": "function_call_output", "output": "tool output"}},
        {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "second"}, {"type": "tool_result", "content": "not a prompt"}]}},
    ])
    entry = {"kind": "qwen", "runtime_session_id": "qwen-1", "launch_env": {"CODEX_HOME": str(home)}}
    assert session_prompt_history.prompts_for_session(entry) == ["first", "second"]


def test_codex_history_prefers_user_events_when_response_items_duplicate_them(tmp_path):
    home = tmp_path / "codex"
    _write(home / "sessions" / "rollout-codex-1.jsonl", [
        {"type": "event_msg", "payload": {"type": "user_message", "message": "one"}},
        {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "one"}]}},
        {"type": "event_msg", "payload": {"type": "user_message", "message": "two"}},
        {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "two"}]}},
    ])
    entry = {"kind": "codex", "runtime_session_id": "codex-1", "launch_env": {"CODEX_HOME": str(home)}}
    assert session_prompt_history.prompts_for_session(entry) == ["one", "two"]


def test_codex_history_uses_typed_user_content_and_excludes_injected_instructions(tmp_path):
    home = tmp_path / "codex"
    def user_record(text, kind):
        return {"type": "response_item", "payload": {
            "type": "message", "role": "user",
            "content": [{"type": "input_text", "text": text}],
            "internal_chat_message_metadata_passthrough": {"content_item_kinds": [kind]},
        }}
    _write(home / "sessions" / "rollout-codex-typed.jsonl", [
        user_record("# AGENTS.md instructions for project", "agents_md.instructions"),
        user_record("/goal build popup", "user.text"),
        user_record("<skill>instructions</skill>", "skills.selected_skill_instructions"),
        user_record("<environment_context>context</environment_context>", "environments.environment_context"),
        user_record("continue", "user.text"),
        user_record("<codex_internal_context>goal</codex_internal_context>", "goal.internal_context"),
    ])
    entry = {"kind": "codex", "runtime_session_id": "codex-typed",
             "launch_env": {"CODEX_HOME": str(home)}}
    assert session_prompt_history.prompts_for_session(entry) == ["/goal build popup", "continue"]


def test_codex_history_never_prints_untyped_internal_content(tmp_path):
    """Read untyped internal content records but keep them out of the printed history.

    Parameters: tmp_path - isolated transcript root fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "codex"
    _write(home / "sessions" / "rollout-internal-untyped.jsonl", [
        {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "<codex_internal_context source=\"user_goal\">goal</codex_internal_context>"}]}},
        {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "real prompt"}]}},
    ])
    entry = {"kind": "codex", "runtime_session_id": "internal-untyped", "launch_env": {"CODEX_HOME": str(home)}}
    assert session_prompt_history.prompts_for_session(entry) == ["real prompt"]
    assert session_prompt_history.conversation_for_session(entry) == [
        {"role": "user", "text": "real prompt"},
    ]
    assert session_prompt_history.discussion_for_session(entry) == [
        {"role": "user", "text": "real prompt"},
    ]
    print(None)


def test_codex_history_drops_internal_content_when_it_is_the_only_record(tmp_path):
    """A session whose only user record is internal content prints no prompt.

    Parameters: tmp_path - isolated transcript root fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "codex"
    _write(home / "sessions" / "rollout-internal-only.jsonl", [
        {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "<codex_internal_context source=\"user_goal\">goal</codex_internal_context>"}]}},
    ])
    entry = {"kind": "codex", "runtime_session_id": "internal-only", "launch_env": {"CODEX_HOME": str(home)}}
    assert session_prompt_history.prompts_for_session(entry) == []
    assert session_prompt_history.conversation_for_session(entry) == []
    with_prompt = dict(entry, copy_prompt="original launch")
    assert session_prompt_history.prompts_for_session(with_prompt) == ["original launch"]
    print(None)


def test_codex_history_skips_internal_content_event_messages(tmp_path):
    """Internal content delivered as a user_message event is also not printed.

    Parameters: tmp_path - isolated transcript root fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "codex"
    _write(home / "sessions" / "rollout-internal-event.jsonl", [
        {"type": "event_msg", "payload": {"type": "user_message", "message": "<codex_internal_context>context</codex_internal_context>"}},
        {"type": "event_msg", "payload": {"type": "user_message", "message": "hello"}},
    ])
    entry = {"kind": "codex", "runtime_session_id": "internal-event", "launch_env": {"CODEX_HOME": str(home)}}
    assert session_prompt_history.prompts_for_session(entry) == ["hello"]
    assert session_prompt_history.conversation_for_session(entry) == [
        {"role": "user", "text": "hello"},
    ]
    print(None)
