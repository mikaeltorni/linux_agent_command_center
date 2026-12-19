"""test_session_prompt_history checks: vibe scenarios (split from tests/test_session_prompt_history.py)."""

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
