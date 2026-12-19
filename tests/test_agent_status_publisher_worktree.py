"""test_agent_status_publisher checks: worktree scenarios (split from tests/test_agent_status_publisher.py)."""

from __future__ import annotations
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock
import pytest
import agent_status_publisher as publisher
from agent_phase_resolve import PHASE_ATTN, PHASE_DONE, PHASE_DRAFT, PHASE_INTERRUPTED, PHASE_RUNNING, PHASE_STOPPED, codex_footer_elapsed_seconds, live_text_box_draft_text, live_text_box_has_draft, live_text_box_present, pane_has_active_goal, pane_turn_completed, pane_turn_in_progress, resolve_lifecycle_decision, resolve_lifecycle_phase
from agent_activity_age import GOAL_TIMER_RGB, RUN_TIMER_RGB, activity_ages_for_entries
from agent_work_history import WORK_HISTORY_FILENAME, WorkHistory
from agent_status_publisher import AgentStatusEntry, apply_outlines_from_entries, activity_content_lines, build_agent_status_entries, build_status_snapshot, is_agent_write_change, log_phase_transitions, pane_write_fingerprint, publish_agent_status_tick, publisher_runtime_metadata, read_status_snapshot, snapshot_path, update_pane_activity, write_status_snapshot
from stale_pane_monitor import INTERRUPTED_RUN_PHASE, STOPPED_RUN_PHASE

from test_agent_status_publisher_common import (
    ANTIGRAVITY_PICKER,
    VIBE_PICKER,
    _antigravity_pools_quota,
    _claude_pane,
    _claude_working_pane,
    _codex_registry_row,
    _codex_working_pane,
    _grok_pane,
    _grok_working_pane,
    _isolate_rate_limit_poller,
    _now,
    _realistic_sticky_prompt_scroll_pair,
    _restore_history,
    assert_question_speech,
)


def test_instance_rows_carry_the_grey_last_activity_age():
    """Published instance data ships the same ``N ago`` token the notes app shows."""
    activity = _now() - timedelta(minutes=5)
    entry = AgentStatusEntry(
        key="session-9",
        phase=PHASE_RUNNING,
        last_activity_at=activity,
        tmux_name="acc-codex-nine",
        note_id="note-9",
    )

    row = entry.as_dict(now=_now())

    assert row["last_activity_at"] == activity.isoformat()
    assert row["last_activity_ago"] == "5m ago"


def test_snapshot_ages_are_rendered_against_the_snapshot_clock():
    """Every row's age is measured from the tick's own reference time."""
    entry = AgentStatusEntry(
        key="session-9",
        phase=PHASE_DONE,
        last_activity_at=_now() - timedelta(hours=3),
        tmux_name="acc-codex-nine",
        note_id="note-9",
    )

    snapshot = build_status_snapshot([entry], now=_now())

    assert snapshot["entries"][0]["last_activity_ago"] == "3h ago"
    assert snapshot["by_note_id"]["note-9"]["last_activity_ago"] == "3h ago"


def test_instance_rows_carry_the_worktree_file_change_instant(monkeypatch):
    """Instance data records when the session's files last changed."""
    changed = _now() - timedelta(minutes=45)
    monkeypatch.setattr(
        publisher,
        "newest_change_epochs",
        lambda paths: {"/repo/wt": int(changed.timestamp())},
    )
    entry = AgentStatusEntry(
        key="session-3",
        phase=PHASE_RUNNING,
        last_activity_at=_now(),
        tmux_name="acc-codex-three",
        note_id="note-3",
        project_path="/repo/wt",
    )

    snapshot = build_status_snapshot([entry], now=_now())
    row = snapshot["entries"][0]

    assert row["project_path"] == "/repo/wt"
    assert row["last_change_at"] == changed.isoformat()
    assert row["last_change_ago"] == "45m ago"
    # The terminal-activity age stays published beside it, unchanged.
    assert row["last_activity_ago"] == "0s ago"


def test_rows_without_a_worktree_report_no_change_instant(monkeypatch):
    """An unprobeable session leaves the change fields empty, not guessed."""
    monkeypatch.setattr(publisher, "newest_change_epochs", lambda paths: {})
    entry = AgentStatusEntry(
        key="session-3",
        phase=PHASE_DONE,
        last_activity_at=_now(),
        tmux_name="acc-codex-three",
    )

    row = build_status_snapshot([entry], now=_now())["entries"][0]

    assert row["last_change_at"] == ""
    assert row["last_change_ago"] == ""


def test_snapshot_survives_a_failing_worktree_probe(monkeypatch):
    """A broken probe must not stop lifecycle publishing."""

    def _boom(_paths):
        raise RuntimeError("git exploded")

    monkeypatch.setattr(publisher, "newest_change_epochs", _boom)
    entry = AgentStatusEntry(
        key="session-3",
        phase=PHASE_DONE,
        last_activity_at=_now(),
        tmux_name="acc-codex-three",
    )

    row = build_status_snapshot([entry], now=_now())["entries"][0]

    assert row["phase"] == PHASE_DONE
    assert "last_change_at" not in row


def test_live_entries_learn_their_worktree_from_the_registry():
    """The published path is the session's worktree, so the probe reads the right tree."""
    registry = [
        {
            "tmux_name": "acc-codex-four",
            "kind": "codex",
            "id": "session-4",
            "project_path": "/home/mk/projects/.worktrees/repo-wt-feat-x",
        }
    ]

    entries = build_agent_status_entries(
        {"agents": {}},
        registry,
        now=_now(),
        capture_pane=lambda _name: "",
        tmux_has_session=lambda _name: True,
    )

    assert [e.project_path for e in entries] == [
        "/home/mk/projects/.worktrees/repo-wt-feat-x"
    ]
    assert [e.worktree_path for e in entries] == [
        "/home/mk/projects/.worktrees/repo-wt-feat-x"
    ]


def test_live_entries_resolve_tool_worktree_separately_from_launch_checkout(
    monkeypatch,
):
    """A CLI status row uses transcript worktree evidence for lag probes."""
    calls = []

    def resolve(kind, session_id, project_path, codex_home):
        calls.append((kind, session_id, project_path, codex_home))
        return "/repo/.worktrees/task"

    monkeypatch.setattr(publisher, "latest_worktree_for_kind", resolve)
    registry = [{
        "id": "session-5",
        "kind": "codex",
        "tmux_name": "acc-codex-five",
        "project_path": "/repo",
        "runtime_session_id": "thread-5",
        "launch_env": {"CODEX_HOME": "/codex-account-2"},
    }]

    entries = build_agent_status_entries(
        {"agents": {}}, registry, now=_now(), capture_pane=lambda _name: "",
        tmux_has_session=lambda _name: True, tmux_session_starts=lambda: {},
    )

    assert calls == [("codex", "thread-5", "/repo", "/codex-account-2")]
    assert entries[0].project_path == "/repo"
    assert entries[0].worktree_path == "/repo/.worktrees/task"
    assert entries[0].as_dict(now=_now())["worktree_path"] == "/repo/.worktrees/task"


def test_live_entries_resolve_antigravity_tool_worktree(tmp_path, monkeypatch):
    """Antigravity status rows resolve linked worktrees via latest_worktree_for_kind.

    Parameters: tmp_path - isolated empty Antigravity home; monkeypatch - pytest monkeypatch fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("ANTIGRAVITY_HOME", str(tmp_path / "empty-ag-home"))
    calls = []

    def resolve(kind, session_id, project_path, codex_home):
        """Record resolver arguments and return a fake linked worktree path.

        Parameters: kind - agent kind; session_id - runtime session id;
            project_path - launch checkout; codex_home - provider home override.
        Returns: fake linked worktree path.
        """
        print(f"kind={kind} session_id={session_id} project_path={project_path} codex_home={codex_home}")
        calls.append((kind, session_id, project_path, codex_home))
        result = "/repo/.worktrees/ag-task"
        print(result)
        return result

    monkeypatch.setattr(publisher, "latest_worktree_for_kind", resolve)
    registry = [{
        "id": "session-ag-1",
        "kind": "antigravity",
        "tmux_name": "acc-antigravity-one",
        "project_path": "/repo",
        "runtime_session_id": "4370679c-7dfc-4aee-a9bf-991b90862e28",
        "launch_env": {},
    }]

    entries = build_agent_status_entries(
        {"agents": {}}, registry, now=_now(), capture_pane=lambda _name: "",
        tmux_has_session=lambda _name: True, tmux_session_starts=lambda: {},
    )

    assert calls == [("antigravity", "4370679c-7dfc-4aee-a9bf-991b90862e28", "/repo", "")]
    assert entries[0].project_path == "/repo"
    assert entries[0].worktree_path == "/repo/.worktrees/ag-task"
    assert entries[0].as_dict(now=_now())["worktree_path"] == "/repo/.worktrees/ag-task"
    print(None)


def test_session_worktree_resolution_failure_falls_back_and_logs(monkeypatch):
    """A transcript probe failure leaves status publishing on the launch path."""
    warnings = []

    def fail(*_args):
        raise OSError("transcript unavailable")

    monkeypatch.setattr(publisher, "latest_worktree_for_kind", fail)
    monkeypatch.setattr(
        publisher.logger, "warning", lambda *args: warnings.append(args)
    )

    assert publisher._worktree_path_for(
        {
            "kind": "codex",
            "project_path": "/repo",
            "runtime_session_id": "thread-5",
        },
        None,
    ) == "/repo"
    assert warnings and "session worktree resolution failed" in warnings[0][0]


def test_worktree_annotation_uses_background_behind_cache(monkeypatch):
    import agent_status_publisher as publisher
    from worktree_behind import WorktreeBehindCache
    workers = []
    cache = WorktreeBehindCache(thread_factory=workers.append)
    cache.put("/tmp/cached-worktree", 3)
    monkeypatch.setattr(publisher, "_worktree_behind_cache", cache)
    monkeypatch.setattr(publisher, "newest_change_epochs", lambda paths: {})
    rows = [
        {"project_path": "/tmp/main-checkout", "worktree_path": "/tmp/cached-worktree"},
        {"project_path": "/tmp/other-checkout", "worktree_path": "/tmp/cold-worktree"},
    ]
    publisher.annotate_worktree_changes(rows)
    assert rows[0]["worktree_behind"] == 3
    assert rows[1]["worktree_behind"] is None
    assert len(workers) == 1


def test_resolved_worktree_behind_count_reaches_the_cli_time_banner(monkeypatch):
    """The actual linked worktree's count appears before the CLI time token."""
    from agent_activity_age import activity_ages_for_entries
    from worktree_behind import WorktreeBehindCache

    worktree = "/repo/.worktrees/task"
    cache = WorktreeBehindCache(thread_factory=lambda _target: None)
    cache.put(worktree, 3)
    monkeypatch.setattr(publisher, "_worktree_behind_cache", cache)
    monkeypatch.setattr(publisher, "newest_change_epochs", lambda _paths: {})
    entries = [AgentStatusEntry(
        key="session-5", phase=PHASE_RUNNING, last_activity_at=_now(),
        tmux_name="acc-codex-five", project_path="/repo",
        worktree_path=worktree, run_started_at=_now() - timedelta(seconds=7),
    )]

    rows = publisher.worktree_annotated_rows(entries, now=_now())
    banner = activity_ages_for_entries(rows)["acc-codex-five"]

    assert banner.text(_now().timestamp()) == "↓3 · 0:07"
