#!/usr/bin/env python3
"""Live Kitty-title refresh: worktree segment must track the session cwd.

Codex-style agents create their linked worktree *after* launch, so the
launch-time title cannot include it. These tests assert the session-log
watcher re-asserts the window title from ``turn_context`` cwd changes and
passes the live cwd as ``worktree_path`` on ``user_message`` events.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"

SESSION_PATH = Path.home() / ".codex" / "sessions" / "rollout-test.jsonl"
PROJECT = "/home/mk/projects/example_project"
WORKTREE = "/home/mk/projects/example_project-wt-fix-thing"


def load_tracker(name: str):
    """Load the tracker script as a Python module."""
    sys.path.insert(0, str(SCRIPTS))
    loader = SourceFileLoader(name, str(SCRIPTS / "codex-agent-tracker"))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def make_state() -> dict:
    """Build a tracker state with one tracked codex agent."""
    return {
        "agents": {
            "tok-1": {
                "token": "tok-1",
                "kind": "codex",
                "label": "Codex",
                "cwd": PROJECT,
                "project_path": PROJECT,
                "project_name": "example_project",
                "task_description": "Fix the thing",
                "kitty_window_id": "42",
                "started_at": "2026-01-01T00:00:00+00:00",
            }
        }
    }


def instrument(tracker):
    """Capture title calls instead of touching Kitty or Git."""
    calls: list[dict] = []

    def fake_build(prompt, project_path="", worktree_path=None):
        calls.append(
            {
                "prompt": prompt,
                "project_path": project_path,
                "worktree_path": worktree_path,
            }
        )
        return f"{prompt} - example_project - {Path(worktree_path or project_path).name}"

    titles: list[str] = []
    tracker.build_window_title = fake_build
    tracker.set_terminal_prompt_title = (
        lambda title, **kwargs: titles.append(title)
    )
    tracker.append_log = lambda *a, **k: None
    tracker.maybe_mark_phrase_automation_note_done = lambda *a, **k: None
    return calls, titles


def event(kind: str, payload: dict, item_type: str = "event_msg", **extra) -> str:
    """Serialize one session-log JSONL event."""
    payload = dict(payload, type=kind) if item_type == "event_msg" else payload
    return json.dumps({"type": item_type, "payload": payload, **extra})


def test_turn_context_cwd_change_refreshes_title_with_worktree():
    """Moving into a linked worktree must rewrite the Kitty title."""
    tracker = load_tracker("tracker_title_refresh_turn_context")
    calls, titles = instrument(tracker)
    state = make_state()

    # Launch cwd: title refresh fires once for the initial cwd...
    tracker.process_session_line(
        state,
        SESSION_PATH,
        event("", {"cwd": PROJECT, "turn_id": "t1"}, item_type="turn_context"),
    )
    # ...then the agent moves into its worktree mid-task.
    tracker.process_session_line(
        state,
        SESSION_PATH,
        event("", {"cwd": WORKTREE, "turn_id": "t2"}, item_type="turn_context"),
    )

    assert calls, "cwd change did not rebuild the window title"
    assert calls[-1]["worktree_path"] == WORKTREE
    assert calls[-1]["prompt"] == "Fix the thing"
    assert titles and titles[-1].endswith("example_project-wt-fix-thing")

    # Same cwd again: no duplicate refresh.
    before = len(calls)
    tracker.process_session_line(
        state,
        SESSION_PATH,
        event("", {"cwd": WORKTREE, "turn_id": "t3"}, item_type="turn_context"),
    )
    assert len(calls) == before


def test_user_message_title_uses_session_cwd_as_worktree():
    """user_message titles must pass the live session cwd as worktree_path."""
    tracker = load_tracker("tracker_title_refresh_user_message")
    calls, titles = instrument(tracker)
    state = make_state()

    tracker.process_session_line(
        state,
        SESSION_PATH,
        event("", {"cwd": WORKTREE, "turn_id": "t1"}, item_type="turn_context"),
    )
    calls.clear()
    titles.clear()
    tracker.process_session_line(
        state,
        SESSION_PATH,
        json.dumps(
            {
                "type": "event_msg",
                "timestamp": "2026-01-01T00:01:00Z",
                "payload": {"type": "user_message", "message": "Polish the thing"},
            }
        ),
    )

    assert calls, "user_message did not rebuild the window title"
    assert calls[-1]["worktree_path"] == WORKTREE
    assert calls[-1]["project_path"] == PROJECT
    assert titles and titles[-1].endswith("example_project-wt-fix-thing")
