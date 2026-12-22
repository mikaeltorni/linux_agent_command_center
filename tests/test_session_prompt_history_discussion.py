"""test_session_prompt_history checks: discussion scenarios (split from tests/test_session_prompt_history.py)."""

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
