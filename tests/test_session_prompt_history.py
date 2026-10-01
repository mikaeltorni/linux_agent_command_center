"""Session-scoped prompt history extraction and popup dispatch tests."""

from __future__ import annotations

import json
import sqlite3
import sys
from types import ModuleType, SimpleNamespace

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


def _fake_gtk(monkeypatch):
    state = {}

    class Adjustment:
        def __init__(self):
            self.value = 0
            self.page_size = 10
            self.callbacks = {}

        def get_value(self):
            return self.value

        def get_page_size(self):
            return self.page_size

        def connect(self, signal, callback):
            self.callbacks.setdefault(signal, []).append(callback)

        def set_value(self, value):
            self.value = value
            for callback in self.callbacks.get("value-changed", []):
                callback(self)

    class TextIter:
        def __init__(self, line):
            self.line = line

        def get_line(self):
            return self.line

    class Buffer:
        def __init__(self):
            self.text = ""

        def set_text(self, text):
            self.text = text

        def get_line_count(self):
            return max(1, len(self.text.splitlines()))

    class TextView:
        def __init__(self):
            self.buffer = Buffer()
            self.callbacks = []
            state["text_view"] = self

        def get_buffer(self):
            return self.buffer

        def get_line_at_y(self, y):
            line = min(max(y // 10, 0), self.buffer.get_line_count() - 1)
            return TextIter(line), line * 10

        def set_editable(self, _editable):
            pass

        def set_cursor_visible(self, _visible):
            pass

        def set_monospace(self, _monospace):
            pass

        def set_wrap_mode(self, _mode):
            pass

        def override_font(self, _font):
            pass

        def connect(self, signal, callback):
            self.callbacks.append((signal, callback))

    class Label:
        def __init__(self):
            self.text = ""
            state.setdefault("labels", []).append(self)

        def set_xalign(self, _align):
            pass

        def set_margin_start(self, _margin):
            pass

        def set_text(self, text):
            self.text = text

    class Box:
        def set_spacing(self, _spacing):
            pass

        def set_margin_start(self, _margin):
            pass

        def set_margin_end(self, _margin):
            pass

        def set_margin_top(self, _margin):
            pass

        def set_margin_bottom(self, _margin):
            pass

        def pack_start(self, *_args):
            pass

    class ScrolledWindow:
        def __init__(self):
            self.adjustment = Adjustment()
            state["adjustment"] = self.adjustment

        def set_policy(self, *_args):
            pass

        def set_shadow_type(self, _shadow):
            pass

        def set_hexpand(self, _expand):
            pass

        def set_vexpand(self, _expand):
            pass

        def add(self, child):
            state["scrolled_child"] = child

        def get_vadjustment(self):
            return self.adjustment

    class Dialog:
        def __init__(self, title):
            self.title = title
            self.content = Box()
            self.modal = False
            self.destroyed = False
            state["dialog"] = self

        def set_modal(self, modal):
            self.modal = modal

        def set_default_size(self, *_size):
            pass

        def add_button(self, *_args):
            pass

        def set_default_response(self, _response):
            pass

        def get_content_area(self):
            return self.content

        def show_all(self):
            pass

        def run(self):
            if "scroll_to" in state:
                state["adjustment"].set_value(state["scroll_to"])
            return state.get("response", 0)

        def destroy(self):
            self.destroyed = True

    gtk = SimpleNamespace(
        Dialog=Dialog,
        Label=Label,
        TextView=TextView,
        ScrolledWindow=ScrolledWindow,
        ResponseType=SimpleNamespace(CLOSE=0, CANCEL=-6),
        WrapMode=SimpleNamespace(WORD_CHAR=1),
        PolicyType=SimpleNamespace(AUTOMATIC=1),
        ShadowType=SimpleNamespace(IN=1),
        init_check=lambda _argv: (True, []),
    )
    fake_gi = ModuleType("gi")
    fake_gi.require_version = lambda *_args: None
    fake_repository = ModuleType("gi.repository")
    fake_repository.Gtk = gtk
    fake_repository.Pango = SimpleNamespace(FontDescription=lambda description: description)
    monkeypatch.setitem(sys.modules, "gi", fake_gi)
    monkeypatch.setitem(sys.modules, "gi.repository", fake_repository)
    monkeypatch.setattr(session_prompt_history, "ensure_gui_session_env", lambda: None)
    return state, gtk


def test_popup_displays_history_and_updates_line_counts_when_scrolled(monkeypatch):
    state, _gtk = _fake_gtk(monkeypatch)
    state["scroll_to"] = 20

    assert session_prompt_history.show_prompt_history_popup(
        "A <title>", ["one", "two\nlines"],
    ) == 0

    assert state["dialog"].title == "A <title>"
    assert state["dialog"].modal
    assert state["dialog"].destroyed
    assert state["text_view"].buffer.text == "one\n\ntwo\nlines"
    above, below = state["labels"]
    assert above.text == "… 2 lines available above"
    assert below.text == "… 1 line below"


def test_popup_displays_agent_and_user_turns_in_order(monkeypatch):
    state, _gtk = _fake_gtk(monkeypatch)
    assert session_prompt_history.show_prompt_history_popup("History", [
        {"role": "user", "text": "hello"}, {"role": "agent", "text": "hi"},
    ]) == 0
    assert state["text_view"].buffer.text == "\thello\n\nhi"
    assert state["text_view"].buffer.text.index("hello") < state["text_view"].buffer.text.index("hi")
    assert session_prompt_history._popup_turn({"role": "user", "text": "first\nsecond"}) == (
        "\tfirst\n\tsecond\n\n"
    )
    assert session_prompt_history._popup_turn(
        {"role": "work", "text": "Agent worked for 1h 26 minutes with 2 messages"}
    ) == "Agent worked for 1h 26 minutes with 2 messages\n\n"


def test_escape_cancellation_closes_the_focused_popup_cleanly(monkeypatch):
    """Escape cancellation must close the modal history dialog cleanly."""
    state, gtk = _fake_gtk(monkeypatch)
    state["response"] = gtk.ResponseType.CANCEL

    assert session_prompt_history.show_prompt_history_popup("History", ["prompt"]) == 0
    assert state["dialog"].modal
    assert state["dialog"].destroyed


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
