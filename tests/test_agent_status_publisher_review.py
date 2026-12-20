"""test_agent_status_publisher checks: review scenarios (split from tests/test_agent_status_publisher.py)."""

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


def test_terminal_ahead_count_unions_session_worktree_commits(monkeypatch):
    """Count outgoing commits across the focused terminal's worktrees once.

    Parameters: monkeypatch - pytest isolation for background Git probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from worktree_behind import WorktreeBehindCache

    first, second = "/tmp/review-first", "/tmp/review-second"
    cache = WorktreeBehindCache(thread_factory=lambda _work: None)
    cache.put(first, frozenset({"duplicate", "first"}))
    cache.put(second, frozenset({"duplicate", "second"}))
    monkeypatch.setattr(publisher, "_review_commits_cache", cache, raising=False)
    monkeypatch.setattr(publisher, "newest_change_epochs", lambda _paths: {})
    rows = publisher.annotate_worktree_changes([
        {"project_path": "/tmp/review-launch", "worktree_path": first,
         "review_worktrees": [first, second]},
    ])
    assert rows[0]["worktree_unpushed"] == 3
    print(None)


def test_unedited_session_has_no_review_badge_count(monkeypatch):
    """Keep launch checkout counts out of a session with no recorded edits.

    Parameters: monkeypatch - isolation for Git lookups.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from unittest.mock import Mock

    checkout = "/tmp/review-launch"
    cache = Mock()
    cache.peek.return_value = 97
    monkeypatch.setattr(publisher, "_worktree_unpushed_cache", cache, raising=False)
    monkeypatch.setattr(publisher, "newest_change_epochs", lambda _: {})
    row = publisher.AgentStatusEntry(
        key="untouched", phase="DONE", last_activity_at=datetime.now(timezone.utc),
        project_path=checkout, worktree_path=checkout, kind="antigravity",
    ).as_dict()
    reviewed, = publisher.annotate_worktree_changes([row])
    assert reviewed["worktree_unpushed"] == 0
    assert reviewed["review_worktrees"] == []
    print(None)


def test_review_targets_follow_only_this_sessions_edited_worktrees(tmp_path, monkeypatch):
    """Select the latest editing turn and retain its multiple declared repositories.

    Parameters: tmp_path - isolated checkout and workflow state; monkeypatch - environment isolation.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import subprocess
    import tracker_sessions

    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path / "state"))
    roots = []
    for name in ("first", "second", "other"):
        repo, linked = tmp_path / name, tmp_path / f"{name} task"
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(
            ["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.com",
             "commit", "-qm", "base", "--allow-empty"], check=True,
        )
        subprocess.run(["git", "-C", str(repo), "worktree", "add", "-qb", "task", str(linked)], check=True)
        roots.append(linked)
    plan = tmp_path / "state" / "workflow" / "tracked.md"
    plan.parent.mkdir(parents=True)
    plan.write_text(
        f"# Workflow\n\n## Edited worktrees\n- `{roots[0]}`\n- {roots[1]}\n"
        f"- {tmp_path / 'other'}\n- {roots[2]}/subdir\n- {roots[2]}`\n"
        f"\n## Notes\n- {roots[2]}\n"
    )
    plan.with_name("tracked.123.previous.md").write_text(f"## Edited worktrees\n- `{roots[2]}`\n")
    plan.with_name("other.md").write_text(f"## Edited worktrees\n- `{roots[2]}`\n")
    launch = {
        "id": "tracked", "kind": "antigravity", "tmux_name": "acc-antigravity-tracked",
        "project_path": str(tmp_path / "first"), "launch_env": {"ACC_WORKFLOW_FILE": str(plan)},
    }
    entry, = publisher.build_agent_status_entries(
        {"agents": {}}, [launch], tmux_has_session=lambda _: True,
        capture_pane=lambda _: "", tmux_session_starts=lambda: {},
    )
    assert entry.as_dict()["review_worktrees"] == [str(roots[0]), str(roots[1])]
    assert entry.as_dict()["worktree_path"] == str(roots[0])
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _: False)
    title = tracker_sessions.session_window_title(dict(launch, summary="Color bug"))
    assert title == "Color bug - first task ·2"
    plan.rename(plan.with_name("tracked.124.previous.md"))
    plan.write_text("# Workflow\n\nRead-only follow-up.\n")
    entry, = publisher.build_agent_status_entries(
        {"agents": {}}, [launch], tmux_has_session=lambda _: True,
        capture_pane=lambda _: "", tmux_session_starts=lambda: {},
    )
    assert entry.as_dict()["review_worktrees"] == [str(roots[0]), str(roots[1])]
    print(None)


def test_antigravity_edited_transcript_populates_review_worktrees_and_unpushed(tmp_path, monkeypatch):
    """Current Antigravity sessions without ## Edited worktrees still get review_worktrees and unpushed commit counts.

    Parameters: tmp_path - isolated Git worktree, workflow plan, and Antigravity home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import json
    import subprocess
    from worktree_behind import WorktreeBehindCache, compute_unpushed_commits

    repo = tmp_path / "repo"
    linked = tmp_path / "repo_fix-task"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.com",
         "commit", "-qm", "base", "--allow-empty"], check=True,
    )
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-qb", "fix/task", str(linked)], check=True)
    (linked / "feature.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(linked), "add", "feature.py"], check=True)
    subprocess.run(
        ["git", "-C", str(linked), "-c", "user.name=Test", "-c", "user.email=test@example.com",
         "commit", "-qm", "feat: add feature"], check=True,
    )

    ag_home = tmp_path / "antigravity-cli"
    monkeypatch.setenv("ANTIGRAVITY_HOME", str(ag_home))
    plan = tmp_path / "state" / "workflow" / "ag-live.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# Workflow\n\nNo edited worktrees section.\n", encoding="utf-8")

    # Edited Antigravity session: edit_file in linked worktree.
    ed_id = "11111111-1111-1111-1111-111111111111"
    ed_logs = ag_home / "brain" / ed_id / ".system_generated" / "logs"
    ed_logs.mkdir(parents=True)
    (ed_logs / "transcript_full.jsonl").write_text(
        json.dumps({
            "type": "PLANNER_RESPONSE",
            "tool_calls": [
                {"name": "edit_file", "args": {"Path": str(linked / "feature.py"), "Target": "1", "Replacement": "2"}},
            ],
        }) + "\n",
        encoding="utf-8",
    )

    # Read-only Antigravity session: only read_file in linked worktree.
    ro_id = "22222222-2222-2222-2222-222222222222"
    ro_logs = ag_home / "brain" / ro_id / ".system_generated" / "logs"
    ro_logs.mkdir(parents=True)
    (ro_logs / "transcript_full.jsonl").write_text(
        json.dumps({
            "type": "PLANNER_RESPONSE",
            "tool_calls": [
                {"name": "read_file", "args": {"Path": str(linked / "feature.py")}},
            ],
        }) + "\n",
        encoding="utf-8",
    )

    registry = [
        {
            "id": "ag-edited", "kind": "antigravity", "tmux_name": "acc-antigravity-edited",
            "project_path": str(repo), "runtime_session_id": ed_id,
            "launch_env": {"ACC_WORKFLOW_FILE": str(plan)},
        },
        {
            "id": "ag-readonly", "kind": "antigravity", "tmux_name": "acc-antigravity-readonly",
            "project_path": str(repo), "runtime_session_id": ro_id,
            "launch_env": {"ACC_WORKFLOW_FILE": str(plan)},
        },
    ]
    entries = publisher.build_agent_status_entries(
        {"agents": {}}, registry, tmux_has_session=lambda _: True,
        capture_pane=lambda _: "", tmux_session_starts=lambda: {},
    )
    by_tmux = {entry.tmux_name: entry for entry in entries}
    assert by_tmux["acc-antigravity-edited"].review_worktrees == (str(linked.resolve()),)
    assert by_tmux["acc-antigravity-readonly"].review_worktrees == ()

    cache = WorktreeBehindCache(thread_factory=lambda _work: None, compute_count=compute_unpushed_commits)
    cache.put(str(linked.resolve()), compute_unpushed_commits(str(linked.resolve())))
    monkeypatch.setattr(publisher, "_review_commits_cache", cache, raising=False)
    monkeypatch.setattr(publisher, "newest_change_epochs", lambda _paths: {})
    rows = publisher.annotate_worktree_changes([entry.as_dict() for entry in entries])
    rows_by_tmux = {row["tmux_name"]: row for row in rows}
    assert rows_by_tmux["acc-antigravity-edited"]["worktree_unpushed"] == 1
    assert rows_by_tmux["acc-antigravity-readonly"]["worktree_unpushed"] == 0
    print(None)


def test_followup_keeps_merged_session_commits_in_titlebar(tmp_path, monkeypatch):
    """Keep earlier unpublished work visible as the session records further edits.

    Parameters: tmp_path - isolated Git and workflow state; monkeypatch - deterministic tracker caches.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from test_worktree_behind import _add_worktree, _commit, _git, _init_repo, _inline_cache

    repo = _init_repo(tmp_path)
    earlier = _add_worktree(repo, "earlier")
    _commit(earlier, "original")
    _git(repo, "merge", "--no-ff", "--no-edit", "feat/earlier")
    published = _git(repo, "rev-parse", "HEAD")
    newer = _add_worktree(repo, "newer")
    _commit(newer, "deployment")
    _git(repo, "merge", "--no-ff", "--no-edit", "feat/newer")
    peer = _add_worktree(repo, "peer")
    _commit(peer, "unrelated")
    state = tmp_path / "state"
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(state))
    monkeypatch.setattr(publisher, "_worktree_behind_cache", _inline_cache())
    monkeypatch.setattr(publisher._review_commits_cache, "_thread_factory", lambda work: work())
    monkeypatch.setattr(publisher._review_commits_cache, "_ttl", 0)
    plan = state / "workflow" / "tracked.md"
    plan.parent.mkdir(parents=True)
    header = "# Workflow\n\n## Edited worktrees\n"
    plan.with_name("tracked.111.previous.md").write_text(header + f"- {earlier}\n")
    plan.with_name("tracked.222.previous.md").write_text("# Read-only follow-up\n")
    plan.with_name("peer.333.previous.md").write_text(header + f"- {peer}\n")
    launch = {
        "id": "tracked", "kind": "vibe", "tmux_name": "acc-vibe-tracked",
        "project_path": str(repo), "launch_env": {"ACC_WORKFLOW_FILE": str(plan)},
    }
    for step, declarations, expected, behind in (
        ("primary only", [repo], [earlier], 3),
        ("missing checkout", [tmp_path / "gone"], [earlier], 3),
        ("new edit", [repo, newer], [newer, earlier], 1),
        ("repeated edit", [newer, newer], [newer, earlier], 1),
        ("same checkout across turns", [newer, earlier], [earlier, newer], 3),
        ("published earlier", [newer], [newer], 1),
    ):
        if step == "published earlier":
            _git(repo, "update-ref", "refs/remotes/origin/main", published)
        plan.write_text(header + "".join(f"- {root}\n" for root in declarations))
        entry, = publisher.build_agent_status_entries(
            {"agents": {}}, [launch], tmux_has_session=lambda _: True,
            capture_pane=lambda _: "", tmux_session_starts=lambda: {},
        )
        row, = publisher.worktree_annotated_rows([entry])
        assert row["review_worktrees"] == list(map(str, expected)), step
        assert row["worktree_path"] == str(expected[0]), step
        assert row["worktree_unpushed"] == len(expected), step
        banner = activity_ages_for_entries([row])["acc-vibe-tracked"]
        assert banner.text().startswith(f"↑{len(expected)} ↓{behind} · "), step
    print(None)
