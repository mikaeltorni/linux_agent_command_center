"""Session-scoped prompt history extraction and popup dispatch tests."""

from __future__ import annotations

import json
import sqlite3
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import session_prompt_history


def _write(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")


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


def test_popup_shows_model_and_reasoning_effort_with_its_prompt():
    assert session_prompt_history._popup_turn({
        "role": "user", "text": "update this", "model": "gpt-6-luna", "effort": "xhigh",
    }) == "\tModel: gpt-6-luna | Reasoning effort: xhigh\n\tupdate this\n\n"


def test_discussion_keeps_last_agent_message_between_user_turns(tmp_path):
    home = tmp_path / "codex"
    _write(home / "sessions" / "rollout-summary-1.jsonl", [
        {"type": "event_msg", "payload": {"type": "user_message", "message": "first"}},
        {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "checking"}]}},
        {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "done"}]}},
        {"type": "event_msg", "payload": {"type": "user_message", "message": "second"}},
    ])
    entry = {"kind": "codex", "runtime_session_id": "summary-1", "launch_env": {"CODEX_HOME": str(home)}}
    assert session_prompt_history.discussion_for_session(entry) == [
        {"role": "user", "text": "first"},
        {"role": "work", "text": "Agent finished after 2 messages"},
        {"role": "agent", "text": "done"},
        {"role": "user", "text": "second"},
    ]


def test_discussion_waits_for_codex_final_answer_on_active_turn(tmp_path):
    home = tmp_path / "codex"
    path = home / "sessions" / "rollout-active-1.jsonl"
    records = [
        {"type": "event_msg", "payload": {"type": "user_message", "message": "build it"}},
        {"type": "response_item", "payload": {"type": "message", "role": "assistant", "phase": "commentary", "content": [{"type": "output_text", "text": "working"}]}},
    ]
    _write(path, records)
    entry = {"kind": "codex", "runtime_session_id": "active-1", "launch_env": {"CODEX_HOME": str(home)}}
    assert session_prompt_history.discussion_for_session(entry) == [
        {"role": "user", "text": "build it"},
    ]
    records.append({"type": "response_item", "payload": {"type": "message", "role": "assistant", "phase": "final_answer", "content": [{"type": "output_text", "text": "built"}]}})
    _write(path, records)
    assert session_prompt_history.discussion_for_session(entry) == [
        {"role": "user", "text": "build it"},
        {"role": "work", "text": "Agent finished after 2 messages"},
        {"role": "agent", "text": "built"},
    ]


def test_discussion_sums_completed_work_intervals_without_idle_gap(tmp_path):
    home = tmp_path / "codex"
    _write(home / "sessions" / "rollout-timed-1.jsonl", [
        {"timestamp": "2026-09-23T08:00:00Z", "type": "event_msg", "payload": {"type": "task_started"}},
        {"timestamp": "2026-09-23T08:00:00Z", "type": "event_msg", "payload": {"type": "user_message", "message": "start"}},
        {"timestamp": "2026-09-23T08:04:00Z", "type": "response_item", "payload": {"type": "message", "role": "assistant", "phase": "commentary", "content": [{"type": "output_text", "text": "working"}]}},
        {"timestamp": "2026-09-23T08:05:00Z", "type": "event_msg", "payload": {"type": "task_complete"}},
        {"timestamp": "2026-09-23T20:00:00Z", "type": "event_msg", "payload": {"type": "task_started"}},
        {"timestamp": "2026-09-23T20:10:00Z", "type": "response_item", "payload": {"type": "message", "role": "assistant", "phase": "final_answer", "content": [{"type": "output_text", "text": "done"}]}},
        {"timestamp": "2026-09-23T20:10:00Z", "type": "event_msg", "payload": {"type": "task_complete"}},
    ])
    entry = {"kind": "codex", "runtime_session_id": "timed-1", "launch_env": {"CODEX_HOME": str(home)}}
    assert session_prompt_history.discussion_for_session(entry) == [
        {"role": "user", "text": "start", "at": "2026-09-23T08:00:00+00:00"},
        {"role": "work", "text": "Agent finished in 15 minutes with 2 messages", "at": "2026-09-23T20:10:00+00:00"},
        {"role": "agent", "text": "done", "at": "2026-09-23T20:10:00+00:00"},
    ]


def test_discussion_uses_singular_minute_for_short_work(tmp_path):
    home = tmp_path / "codex"
    _write(home / "sessions" / "rollout-short-1.jsonl", [
        {"timestamp": "2026-09-23T08:00:00Z", "type": "event_msg", "payload": {"type": "task_started"}},
        {"timestamp": "2026-09-23T08:00:00Z", "type": "event_msg", "payload": {"type": "user_message", "message": "start"}},
        {"timestamp": "2026-09-23T08:01:00Z", "type": "response_item", "payload": {"type": "message", "role": "assistant", "phase": "final_answer", "content": [{"type": "output_text", "text": "done"}]}},
        {"timestamp": "2026-09-23T08:01:00Z", "type": "event_msg", "payload": {"type": "task_complete"}},
    ])
    entry = {"kind": "codex", "runtime_session_id": "short-1", "launch_env": {"CODEX_HOME": str(home)}}
    assert session_prompt_history.discussion_for_session(entry)[1] == {
        "role": "work", "text": "Agent finished in 1 minute with 1 message",
        "at": "2026-09-23T08:01:00+00:00",
    }


def test_discussion_does_not_infer_work_time_without_completed_interval(tmp_path):
    home = tmp_path / "codex"
    _write(home / "sessions" / "rollout-unfinished-1.jsonl", [
        {"timestamp": "2026-09-23T08:00:00Z", "type": "event_msg", "payload": {"type": "user_message", "message": "start"}},
        {"timestamp": "2026-09-23T08:01:00Z", "type": "event_msg", "payload": {"type": "task_started"}},
        {"timestamp": "2026-09-23T20:10:00Z", "type": "response_item", "payload": {"type": "message", "role": "assistant", "phase": "final_answer", "content": [{"type": "output_text", "text": "done"}]}},
    ])
    entry = {"kind": "codex", "runtime_session_id": "unfinished-1", "launch_env": {"CODEX_HOME": str(home)}}
    assert session_prompt_history.discussion_for_session(entry)[1] == {
        "role": "work", "text": "Agent finished after 1 message",
        "at": "2026-09-23T20:10:00+00:00",
    }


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


def test_missing_transcript_keeps_original_prompt_without_cross_session_guess(tmp_path):
    entry = {
        "kind": "codex", "runtime_session_id": "missing",
        "launch_env": {"CODEX_HOME": str(tmp_path)}, "copy_prompt": "original",
    }
    assert session_prompt_history.prompts_for_session(entry) == ["original"]


def test_discussion_uses_registry_creation_time_only_for_undated_initial_prompt(tmp_path):
    entry = {
        "kind": "codex", "runtime_session_id": "missing",
        "launch_env": {"CODEX_HOME": str(tmp_path)}, "copy_prompt": "original",
        "created_at": "2026-09-23T08:00:00Z",
    }
    assert session_prompt_history.discussion_for_session(entry) == [
        {"role": "user", "text": "original", "at": "2026-09-23T08:00:00+00:00"},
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


def test_popup_passes_formatted_history_and_message_offsets_to_dialog(monkeypatch):
    calls = []
    monkeypatch.setattr(session_prompt_history, "ensure_gui_session_env", lambda: None)
    monkeypatch.setattr(
        session_prompt_history, "_run_history_popup",
        lambda title, body, starts: calls.append((title, body, starts)) or 0,
    )

    session_prompt_history.show_prompt_history_popup("A <title>", ["one", "two\nlines"])

    assert calls == [("A <title>", "one\n\ntwo\nlines\n", [0, 5])]


def test_popup_displays_agent_and_user_turns_in_order(monkeypatch):
    calls = []
    monkeypatch.setattr(session_prompt_history, "ensure_gui_session_env", lambda: None)
    monkeypatch.setattr(
        session_prompt_history, "_run_history_popup",
        lambda title, body, starts: calls.append((body, starts)) or 0,
    )
    session_prompt_history.show_prompt_history_popup("History", [
        {"role": "user", "text": "hello"}, {"role": "agent", "text": "hi"},
    ])
    assert calls == [("\thello\n\nhi\n", [0, 8])]
    assert session_prompt_history._popup_turn({"role": "user", "text": "first\nsecond"}) == (
        "\tfirst\n\tsecond\n\n"
    )
    assert session_prompt_history._popup_turn(
        {"role": "work", "text": "Agent worked for 1h 26 minutes with 2 messages"}
    ) == "Agent worked for 1h 26 minutes with 2 messages\n\n"


def test_escape_and_close_responses_dismiss_the_history_popup_successfully():
    assert session_prompt_history._popup_response_status(-4, (-4, -6, -7)) == 0
    assert session_prompt_history._popup_response_status(0, (-4, -6, -7)) == 0


class _FakeGeometry:
    """Capture the max size hints a window receives.

    Parameters: none (constructor).
    Returns: instance with max_width and max_height attributes.
    """

    def __init__(self):
        """Initialize the hint fields to unset sentinels.

        Parameters: self - the geometry double.
        Returns: None.
        """
        print(f"self={self}")
        self.max_width = -1
        self.max_height = -1
        print(self)


def test_popup_size_tracks_focused_window_geometry(monkeypatch):
    """Size the public popup from focused frame extents with a primary fallback.

    Parameters: monkeypatch - pytest fixture for restoring module and GUI patches.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    active_window = Mock()
    active_window.get_frame_extents.return_value = SimpleNamespace(x=200, y=100, width=1000, height=600)
    active_monitor = Mock()
    active_monitor.get_workarea.return_value = SimpleNamespace(width=2400, height=1600)
    primary_monitor = Mock()
    primary_monitor.get_workarea.return_value = SimpleNamespace(x=0, y=0, width=1200, height=800)
    display = Mock()
    display.get_monitor_at_window.return_value = active_monitor
    display.get_primary_monitor.return_value = primary_monitor
    screen = Mock()
    screen.get_active_window.side_effect = [active_window, None]

    active_dialog = Mock()
    fallback_dialog = Mock()
    active_dialog.run.return_value = -4
    fallback_dialog.run.return_value = -4
    scrolled = Mock()
    text_view = Mock()
    text_buffer = Mock()
    text_buffer.get_line_count.return_value = 0
    text_view.get_buffer.return_value = text_buffer
    adjustment = Mock()
    adjustment.get_value.return_value = 0
    adjustment.get_page_size.return_value = 1
    scrolled.get_vadjustment.return_value = adjustment
    gtk = SimpleNamespace(
        Dialog=Mock(side_effect=[active_dialog, fallback_dialog]),
        DialogFlags=SimpleNamespace(MODAL=1),
        ResponseType=SimpleNamespace(CLOSE=-4, DELETE_EVENT=-5, CANCEL=-6, NONE=0),
        WindowPosition=SimpleNamespace(CENTER=1),
        PolicyType=SimpleNamespace(AUTOMATIC=1, ALWAYS=2),
        ShadowType=SimpleNamespace(IN=1),
        ScrolledWindow=Mock(return_value=scrolled),
        TextView=Mock(return_value=text_view),
        WrapMode=SimpleNamespace(WORD_CHAR=1),
        Label=Mock(side_effect=[Mock(), Mock(), Mock(), Mock()]),
    )
    gdk = SimpleNamespace(
        Display=SimpleNamespace(get_default=Mock(return_value=display)),
        Screen=SimpleNamespace(get_default=Mock(return_value=screen)),
        ModifierType=SimpleNamespace(CONTROL_MASK=1),
        Geometry=_FakeGeometry,
        keyval_name=Mock(),
    )
    repository = ModuleType("gi.repository")
    repository.Gdk = gdk
    repository.Gtk = gtk
    repository.Pango = SimpleNamespace(FontDescription=Mock())
    gi = ModuleType("gi")
    gi.require_version = Mock()
    gi.repository = repository
    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", repository)
    monkeypatch.setattr(session_prompt_history, "ensure_gui_session_env", Mock())

    assert session_prompt_history.show_prompt_history_popup("History", ["first"]) == 0
    active_dialog.set_default_size.assert_called_once_with(750, 450)
    active_dialog.move.assert_called_with(325, 175)
    scrolled.set_policy.assert_called_once_with(2, 1)
    active_window.get_frame_extents.assert_called_once_with()
    display.get_monitor_at_window.assert_called_once_with(active_window)
    hints = active_dialog.set_geometry_hints.call_args[0][1]
    assert (hints.max_width, hints.max_height) == (1800, 1200)

    assert session_prompt_history.show_prompt_history_popup("History", ["first"]) == 0
    fallback_dialog.set_default_size.assert_called_once_with(900, 600)
    fallback_dialog.move.assert_called_with(150, 100)
    display.get_primary_monitor.assert_called_once_with()
    fallback_hints = fallback_dialog.set_geometry_hints.call_args[0][1]
    assert (fallback_hints.max_width, fallback_hints.max_height) == (900, 600)
    print(None)


def test_popup_geometry_never_exceeds_three_quarters_of_the_screen():
    """Cap the popup at 75% of the reference rect, centered within it.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    screen = SimpleNamespace(x=0, y=0, width=2400, height=1600)
    full_screen = SimpleNamespace(x=0, y=0, width=2400, height=1600)
    assert session_prompt_history._popup_geometry(full_screen, screen) == (1800, 1200, 300, 200)
    tiled_window = SimpleNamespace(x=200, y=100, width=1000, height=600)
    assert session_prompt_history._popup_geometry(tiled_window, screen) == (750, 450, 325, 175)
    assert session_prompt_history.POPUP_SCREEN_SHARE == 0.75
    print(None)


def test_popup_geometry_caps_at_three_quarters_of_the_screen_workarea():
    """Hard-cap the popup at 75% of the monitor work area, not the window frame.

    A focused window's frame extents can exceed the screen (decorations,
    overscan); the popup must still never take more than 75% of the screen
    vertically or horizontally.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    screen = SimpleNamespace(x=0, y=0, width=2400, height=1600)
    oversized_frame = SimpleNamespace(x=-16, y=-8, width=2432, height=1648)
    width, height, popup_x, popup_y = session_prompt_history._popup_geometry(oversized_frame, screen)
    assert (width, height) == (1800, 1200)
    assert height <= int(screen.height * 0.75)
    assert width <= int(screen.width * 0.75)
    assert (popup_x, popup_y) == (300, 216)
    assert session_prompt_history._screen_cap(screen) == (1800, 1200)
    print(None)


def test_popup_message_layout_keeps_multiline_turns_as_one_navigation_unit():
    body, message_starts = session_prompt_history._popup_message_layout([
        {"role": "user", "text": "first line\ncontinued"},
        {"role": "agent", "text": "answer"},
        "last prompt",
    ])

    first = "\tfirst line\n\tcontinued\n\n"
    second = "answer\n\n"
    third = "last prompt\n"
    assert body == first + second + third
    assert message_starts == [0, len(first), len(first + second)]


def test_ctrl_arrows_jump_to_adjacent_messages_and_stop_at_boundaries():
    body, message_starts = session_prompt_history._popup_message_layout([
        {"role": "user", "text": "first line\ncontinued"},
        {"role": "agent", "text": "answer"},
    ])
    moved = []

    assert session_prompt_history._handle_history_navigation(
        "Down", True, body.index("continued") + 2, message_starts, moved.append,
    ) is True
    assert moved == [message_starts[1]]

    moved.clear()
    assert session_prompt_history._handle_history_navigation(
        "Up", True, message_starts[1] + 2, message_starts, moved.append,
    ) is True
    assert moved == [message_starts[0]]

    moved.clear()
    assert session_prompt_history._handle_history_navigation(
        "Up", True, message_starts[0], message_starts, moved.append,
    ) is True
    assert moved == []
    assert session_prompt_history._handle_history_navigation(
        "Down", False, message_starts[0], message_starts, moved.append,
    ) is False
    assert moved == []


def test_prompt_history_scroll_indicators_count_lines_outside_visible_region():
    assert session_prompt_history._history_navigation_labels(
        total_lines=12, first_visible_line=3, last_visible_line=8,
    ) == (
        "… 3 lines available above",
        "… 3 lines below",
    )


def test_prompt_history_scroll_indicators_report_zero_at_both_edges():
    assert session_prompt_history._history_navigation_labels(
        total_lines=5, first_visible_line=0, last_visible_line=4,
    ) == (
        "… 0 lines available above",
        "… 0 lines below",
    )


def test_prompt_history_scroll_indicators_pluralize_single_remaining_line():
    assert session_prompt_history._history_navigation_labels(
        total_lines=6, first_visible_line=1, last_visible_line=4,
    ) == (
        "… 1 line available above",
        "… 1 line below",
    )


def test_prompt_history_popup_refreshes_indicators_from_scroll_position():
    class Iter:
        def __init__(self, line):
            self._line = line

        def get_line(self):
            return self._line

    class Buffer:
        def get_line_count(self):
            return 12

    class TextView:
        def get_buffer(self):
            return Buffer()

        def get_line_at_y(self, y):
            return Iter(min(y // 10, 11)), (y // 10) * 10

    class Adjustment:
        def get_value(self):
            return 30

        def get_page_size(self):
            return 60

    class Label:
        def __init__(self):
            self.text = ""

        def set_text(self, text):
            self.text = text

    above = Label()
    below = Label()
    session_prompt_history._update_prompt_history_navigation(
        TextView(), Adjustment(), above, below,
    )
    assert above.text == "… 3 lines available above"
    assert below.text == "… 3 lines below"


def test_vibe_goal_for_session_reads_the_goal_prefix_of_the_latest_prompt():
    """A goal-mode vibe launch yields its objective after the ``Goal:`` prefix.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    entry = {"kind": "vibe", "copy_prompt": "Goal: fix tests"}
    assert session_prompt_history.vibe_goal_for_session(entry) == "fix tests"
    print(None)


def test_vibe_goal_for_session_ignores_non_goal_and_non_vibe_sessions():
    """Plain vibe prompts and other kinds never count as an active vibe goal.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert session_prompt_history.vibe_goal_for_session({"kind": "vibe", "copy_prompt": "fix tests"}) == ""
    assert session_prompt_history.vibe_goal_for_session({"kind": "vibe"}) == ""
    assert session_prompt_history.vibe_goal_for_session({"kind": "codex", "copy_prompt": "Goal: fix tests"}) == ""
    print(None)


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


def _write_vibe_session(vibe_home, session_id, chunk_entries, journal_records=()):
    """Write one fake Vibe session transcript with chunk and journal files.

    Parameters: vibe_home - fake VIBE_HOME root; session_id - runtime session id;
        chunk_entries - list of chunk entry dicts; journal_records - journal JSONL records.
    Returns: None.
    """
    print(f"vibe_home={vibe_home} session_id={session_id} chunk_entries={chunk_entries} journal_records={journal_records}")
    root = vibe_home / "logs" / "session" / "unified" / session_id
    (root / "chunks").mkdir(parents=True)
    (root / "chunks" / "aaaa.json").write_text(json.dumps(chunk_entries) + "\n", encoding="utf-8")
    if journal_records:
        (root / "journal").mkdir(parents=True)
        _write(root / "journal" / "0000000000000001.jsonl", journal_records)
    print(None)


def test_vibe_history_reads_user_prompts_and_agent_replies_from_chunks(tmp_path):
    """Vibe chunk entries yield user prompts and assistant text in order.

    Parameters: tmp_path - isolated Vibe home fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "vibe"
    _write_vibe_session(home, "vibe-1", [
        {"message": {"role": "user", "content": [{"type": "text", "text": "Goal: build it"}]}, "source": "history", "turn_index": 0},
        {"message": {"role": "assistant", "content": [
            {"type": "reasoning", "content": [{"type": "text", "text": "private thinking"}]},
            {"type": "text", "text": "working on it"},
            {"type": "tool_call", "id": "call-1", "name": "bash", "arguments": {"command": "ls"}},
        ]}, "source": "assistant", "turn_index": 0},
        {"message": {"role": "tool", "content": [{"type": "text", "text": "tool output"}]}, "source": "tool", "turn_index": 0},
        {"message": {"role": "user", "content": [{"type": "text", "text": "Runtime notification: background process stopped"}]}, "source": "injection", "turn_index": 0},
        {"message": {"role": "user", "content": [{"type": "text", "text": "continue"}]}, "source": "history", "turn_index": 1},
        {"message": {"role": "assistant", "content": [{"type": "text", "text": "done"}]}, "source": "assistant", "turn_index": 1},
    ], journal_records=[
        {"type": "action_request", "payload": {"kind": "tool", "request": {"call": {"name": "bash", "arguments": {"command": "ls"}}}}},
    ])
    entry = {"kind": "vibe", "runtime_session_id": "vibe-1", "launch_env": {"VIBE_HOME": str(home)}}
    assert session_prompt_history.prompts_for_session(entry) == ["Goal: build it", "continue"]
    assert session_prompt_history.conversation_for_session(entry) == [
        {"role": "user", "text": "Goal: build it"},
        {"role": "agent", "text": "working on it"},
        {"role": "user", "text": "continue"},
        {"role": "agent", "text": "done"},
    ]
    assert session_prompt_history.discussion_for_session(entry) == [
        {"role": "user", "text": "Goal: build it"},
        {"role": "work", "text": "Agent finished after 1 message"},
        {"role": "agent", "text": "working on it"},
        {"role": "user", "text": "continue"},
        {"role": "work", "text": "Agent finished after 1 message"},
        {"role": "agent", "text": "done"},
    ]
    print(None)


def test_vibe_history_falls_back_to_copy_prompt_without_transcript(tmp_path):
    """A vibe session with no transcript still shows its launch prompt.

    Parameters: tmp_path - isolated Vibe home fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    entry = {"kind": "vibe", "runtime_session_id": "vibe-missing",
             "launch_env": {"VIBE_HOME": str(tmp_path)}, "copy_prompt": "Goal: original"}
    assert session_prompt_history.prompts_for_session(entry) == ["Goal: original"]
    assert session_prompt_history.conversation_for_session(entry) == [
        {"role": "user", "text": "Goal: original"},
    ]
    assert session_prompt_history.vibe_goal_for_session(entry) == "original"
    print(None)


def test_vibe_goal_for_session_uses_latest_transcript_prompt(tmp_path):
    """The goal objective comes from the latest real vibe prompt, not injections.

    Parameters: tmp_path - isolated Vibe home fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "vibe"
    _write_vibe_session(home, "vibe-goal", [
        {"message": {"role": "user", "content": [{"type": "text", "text": "Goal: fix tests"}]}, "source": "history", "turn_index": 0},
        {"message": {"role": "assistant", "content": [{"type": "text", "text": "on it"}]}, "source": "assistant", "turn_index": 0},
        {"message": {"role": "user", "content": [{"type": "text", "text": "Goal: ship the fix"}]}, "source": "history", "turn_index": 1},
        {"message": {"role": "user", "content": [{"type": "text", "text": "Runtime notification: noise"}]}, "source": "injection", "turn_index": 1},
    ])
    entry = {"kind": "vibe", "runtime_session_id": "vibe-goal", "launch_env": {"VIBE_HOME": str(home)}}
    assert session_prompt_history.vibe_goal_for_session(entry) == "ship the fix"
    print(None)


def test_vibe_session_model_prefers_explicit_launch_env(tmp_path):
    """An explicit Vibe model selection wins over transcript and config sources.

    Parameters: tmp_path - isolated Vibe home fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    entry = {
        "kind": "vibe",
        "runtime_session_id": "vibe-env",
        "launch_env": {"VIBE_HOME": str(tmp_path), "VIBE_ACTIVE_MODEL": "zai-glm-5-3-flash"},
    }
    assert session_prompt_history.vibe_session_model(entry) == "zai-glm-5-3-flash"
    print(None)


def test_vibe_session_model_falls_back_to_meta_and_journal_and_config(tmp_path):
    """Transcript meta.json, journal agent config, then config.toml resolve the model.

    Parameters: tmp_path - isolated Vibe home fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "vibe"
    root = home / "logs" / "session" / "unified" / "vibe-meta"
    root.mkdir(parents=True)
    (root / "meta.json").write_text(json.dumps({"session_id": "vibe-meta", "config": {"active_model": "mistral-large-4-0"}}), encoding="utf-8")
    entry = {"kind": "vibe", "runtime_session_id": "vibe-meta", "launch_env": {"VIBE_HOME": str(home)}}
    assert session_prompt_history.vibe_session_model(entry) == "mistral-large-4-0"

    root_j = home / "logs" / "session" / "unified" / "vibe-journal"
    (root_j / "journal").mkdir(parents=True)
    _write(root_j / "journal" / "0000000000000001.jsonl", [
        {"type": "projection_delta", "payload": {"session_api": {"agent_config": {"completion": {"model": "zai-glm-5-3"}}}}},
    ])
    entry_j = {"kind": "vibe", "runtime_session_id": "vibe-journal", "launch_env": {"VIBE_HOME": str(home)}}
    assert session_prompt_history.vibe_session_model(entry_j) == "zai-glm-5-3"

    (home / "config.toml").write_text('active_model = "mistral-large-4-0"\n', encoding="utf-8")
    entry_c = {"kind": "vibe", "runtime_session_id": "vibe-none", "launch_env": {"VIBE_HOME": str(home)}}
    assert session_prompt_history.vibe_session_model(entry_c) == "mistral-large-4-0"

    empty_home = tmp_path / "empty"
    empty_home.mkdir()
    entry_e = {"kind": "vibe", "runtime_session_id": "vibe-none", "launch_env": {"VIBE_HOME": str(empty_home)}}
    assert session_prompt_history.vibe_session_model(entry_e) == ""
    print(None)


def test_vibe_session_model_uses_observed_model_and_saved_transcript(tmp_path):
    """A recorded observed model and a saved transcript path also resolve the model.

    Parameters: tmp_path - isolated Vibe home fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    entry = {"kind": "vibe", "runtime_session_id": "vibe-obs", "observed_model": "glm-5-3",
             "launch_env": {"VIBE_HOME": str(tmp_path)}}
    assert session_prompt_history.vibe_session_model(entry) == "glm-5-3"

    saved = tmp_path / "elsewhere" / "vibe-saved"
    saved.mkdir(parents=True)
    (saved / "meta.json").write_text(json.dumps({"config": {"model_name": "zai-glm-5-3-flash"}}), encoding="utf-8")
    entry_s = {"kind": "vibe", "runtime_session_id": "vibe-saved", "vibe_transcript_path": str(saved),
               "launch_env": {"VIBE_HOME": str(tmp_path / "missing")}}
    assert session_prompt_history.vibe_session_model(entry_s) == "zai-glm-5-3-flash"
    print(None)


def test_vibe_session_effort_prefers_explicit_launch_env(tmp_path):
    """An explicit Vibe thinking override in the launch env wins over every other source.

    Parameters: tmp_path - isolated Vibe home fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    entry = {
        "kind": "vibe",
        "runtime_session_id": "vibe-env",
        "launch_env": {"VIBE_HOME": str(tmp_path), "VIBE_MODELS__mistral-large-4-0__THINKING": "High"},
    }
    assert session_prompt_history.vibe_session_effort(entry) == "high"
    entry_flag = {
        "kind": "vibe",
        "runtime_session_id": "vibe-env2",
        "launch_env": {"VIBE_HOME": str(tmp_path), "CODEX_AGENT_REASONING_EFFORT": "max"},
    }
    assert session_prompt_history.vibe_session_effort(entry_flag) == "max"
    print(None)


def test_vibe_session_effort_falls_back_to_observed_meta_journal_and_config(tmp_path):
    """Observed value, transcript meta.json, journal agent config, then config.toml resolve the effort.

    Parameters: tmp_path - isolated Vibe home fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "vibe"
    entry_obs = {"kind": "vibe", "runtime_session_id": "vibe-obs", "observed_reasoning_effort": "xhigh",
                 "launch_env": {"VIBE_HOME": str(home)}}
    assert session_prompt_history.vibe_session_effort(entry_obs) == "xhigh"

    root = home / "logs" / "session" / "unified" / "vibe-meta"
    root.mkdir(parents=True)
    (root / "meta.json").write_text(json.dumps({"session_id": "vibe-meta", "config": {"thinking": "medium"}}), encoding="utf-8")
    entry_meta = {"kind": "vibe", "runtime_session_id": "vibe-meta", "launch_env": {"VIBE_HOME": str(home)}}
    assert session_prompt_history.vibe_session_effort(entry_meta) == "medium"

    root_j = home / "logs" / "session" / "unified" / "vibe-journal"
    (root_j / "journal").mkdir(parents=True)
    _write(root_j / "journal" / "0000000000000001.jsonl", [
        {"type": "projection_delta", "payload": {"session_api": {"agent_config": {"completion": {"model": "mistral-large-4-0", "reasoning_effort": "high"}}}}},
    ])
    entry_j = {"kind": "vibe", "runtime_session_id": "vibe-journal", "launch_env": {"VIBE_HOME": str(home)}}
    assert session_prompt_history.vibe_session_effort(entry_j) == "high"

    (home / "config.toml").write_text(
        'active_model = "mistral-large-4-0"\n\n[[models]]\nalias = "mistral-large-4-0"\nthinking = "low"\n',
        encoding="utf-8",
    )
    entry_c = {"kind": "vibe", "runtime_session_id": "vibe-none",
               "launch_env": {"VIBE_HOME": str(home), "VIBE_ACTIVE_MODEL": "mistral-large-4-0"}}
    assert session_prompt_history.vibe_session_effort(entry_c) == "low"

    empty_home = tmp_path / "empty"
    empty_home.mkdir()
    entry_e = {"kind": "vibe", "runtime_session_id": "vibe-none", "launch_env": {"VIBE_HOME": str(empty_home)}}
    assert session_prompt_history.vibe_session_effort(entry_e) == ""
    print(None)


def test_history_model_metadata_strips_free_marker(tmp_path):
    """Per-turn model ids must not display the free word in history or popup output.

    Parameters: tmp_path - pytest fixture for an isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}", file=sys.stderr)
    home = tmp_path / "codex"
    _write(home / "sessions" / "rollout-free-model.jsonl", [
        {"type": "turn_context", "payload": {
            "turn_id": "turn-free", "model": "opencode/deepseek-v4.1-flash-free", "effort": "high",
        }},
        {"type": "event_msg", "payload": {"type": "user_message", "message": "hello"}},
        {"type": "response_item", "payload": {
            "type": "message", "role": "assistant", "phase": "final_answer",
            "content": [{"type": "output_text", "text": "hi"}],
        }},
    ])
    entry = {
        "kind": "codex", "runtime_session_id": "free-model",
        "launch_env": {"CODEX_HOME": str(home)},
    }
    turns = [
        turn for turn in session_prompt_history.conversation_for_session(
            entry, include_metadata=True,
        ) if turn["role"] == "user"
    ]
    assert turns[0]["model"] == "opencode/deepseek-v4.1-flash"
    discussion = [
        turn for turn in session_prompt_history.discussion_for_session(entry)
        if turn["role"] == "user"
    ]
    assert discussion[0]["model"] == "opencode/deepseek-v4.1-flash"
    assert "free" not in session_prompt_history._popup_turn(discussion[0]).casefold()
    print(None, file=sys.stderr)
