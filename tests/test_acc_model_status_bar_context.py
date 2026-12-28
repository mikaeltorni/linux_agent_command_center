"""test_acc_model_status_bar checks: context scenarios (split from tests/test_acc_model_status_bar.py)."""

from __future__ import annotations
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from acc_model_status_bar import PAYLOAD_FILENAME, build_model_status_payload, empty_payload, format_agent_phase_label, git_branch, payload_path, provider_meta, publish_model_status, read_model_status_payload, registered_codex_instance_count, render_plain, write_model_status_payload
from agent_activity_age import format_run_timer

from test_acc_model_status_bar_common import (
    NOW,
    _codex_multi_worktree_rows,
    _notes_document,
    _registry_rows,
    _status_rows,
    _workspace_registry_rows,
    isolate_project_metadata,
)


def test_live_row_publishes_run_started_at_and_plain_clock():
    """A live run publishes ACC's start instant and renders the compact clock."""
    started = NOW - timedelta(minutes=12, seconds=34)
    rows = [
        {
            "key": "1",
            "kind": "claude",
            "phase": "RUNNING",
            "tmux_name": "acc-claude-1",
            "run_started_at": started.isoformat(),
            "run_active": True,
        }
    ]
    registry = [
        {
            "id": "s1",
            "tmux_name": "acc-claude-1",
            "summary": "Add model status bar",
            "project_name": "agent_command_center",
        }
    ]

    payload = build_model_status_payload(rows, registry, now=NOW)
    agent = payload["providers"][0]["agents"][0]

    assert agent["run_started_at"] == started.isoformat()
    assert agent["run_active"] is True
    expected = format_run_timer(12 * 60 + 34)
    assert expected == "12:34"
    assert format_agent_phase_label(agent, now=NOW) == expected
    assert "RUNNING" not in format_agent_phase_label(agent, now=NOW)
    plain = render_plain(payload, now=NOW)
    assert expected in plain
    assert "RUNNING" not in plain.split("\n", 1)[-1]


def test_model_row_carries_goal_state_for_panel_timer():
    """The panel receives ACC's goal flag without re-reading a goal store."""
    row = {"key": "goal", "kind": "codex", "phase": "RUNNING",
           "tmux_name": "acc-codex-goal", "run_active": True,
           "run_started_at": NOW.isoformat(), "goal_active": True}
    registry = [{"id": "goal", "kind": "codex", "tmux_name": "acc-codex-goal"}]
    agent = build_model_status_payload([row], registry, now=NOW)["providers"][0]["agents"][0]
    assert agent["goal_active"] is True


def test_idle_row_plain_render_keeps_phase_word():
    """DONE/idle rows keep their phase word and never grow a ticking clock."""
    rows = [
        {
            "key": "3",
            "kind": "codex",
            "phase": "DONE",
            "tmux_name": "acc-codex-1",
            "run_started_at": (NOW - timedelta(minutes=12, seconds=34)).isoformat(),
            "run_active": False,
        }
    ]
    registry = [
        {
            "id": "s3",
            "tmux_name": "acc-codex-1",
            "summary": "Idle session",
            "project_name": "phrase_automation",
        }
    ]

    payload = build_model_status_payload(rows, registry, now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["run_active"] is False
    assert format_agent_phase_label(agent, now=NOW) == "DONE"
    plain = render_plain(payload, now=NOW)
    assert "DONE" in plain
    assert "12:34" not in plain
    assert "RUNNING" not in plain.split("\n", 1)[-1]


def test_publish_task_rename_pushes_title_and_category_immediately(tmp_path):
    """Update the owning payload row in place right after a rename.

    Parameters: tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from acc_model_status_bar import publish_task_rename
    from agent_activity_age import TASK_COLORS

    registry = {"id": "renamed", "kind": "codex", "tmux_name": "acc-renamed",
                "project_path": str(tmp_path), "summary": "Old summary", "launch_env": {}}
    other = {"id": "other", "kind": "codex", "tmux_name": "acc-other",
             "project_path": str(tmp_path), "summary": "Other task", "launch_env": {}}
    rows = [{"kind": "codex", "phase": "DONE", "tmux_name": "acc-renamed"},
            {"kind": "codex", "phase": "DONE", "tmux_name": "acc-other"}]
    publish_model_status(rows, [registry, other], now=NOW, state_dir=tmp_path, harness_rates=[])
    target = payload_path(tmp_path)
    before = read_model_status_payload(target)
    agents = {a["session_id"]: a for p in before["providers"] for a in p["agents"]}
    assert "category" not in agents["renamed"]

    updated = {**registry, "summary": "largest bugfix ever"}
    assert publish_task_rename(updated, category="bugfix", state_dir=tmp_path)
    after = read_model_status_payload(target)
    agents = {a["session_id"]: a for p in after["providers"] for a in p["agents"]}
    assert agents["renamed"]["category"] == "bugfix"
    assert agents["renamed"]["category_color"] == TASK_COLORS["bugfix"]
    assert "largest bugfix ever" in agents["renamed"]["title"]
    assert "category" not in agents["other"]
    assert after["updated_at"] != before["updated_at"]

    # Unknown sessions and missing payloads are no-ops.
    assert not publish_task_rename({"id": "ghost", "tmux_name": "acc-ghost", "kind": "codex"},
                                   category="docs", state_dir=tmp_path)
    assert not publish_task_rename(updated, category="bugfix", state_dir=tmp_path / "empty")
    print(None)


@pytest.mark.parametrize(("request_offset", "expected_phase", "expected_running"), [
    (-3600, "DONE", 0),
    (1, "RUNNING", 1),
])
def test_vibe_idle_status_outlasts_an_older_workflow_request(
    tmp_path, request_offset, expected_phase, expected_running,
):
    """Keep an observed idle terminal idle unless a newer prompt arrived.

    Parameters: tmp_path - isolated tracker state; request_offset - seconds after
        the idle observation; expected_phase - taskbar phase; expected_running - provider count.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} request_offset={request_offset} expected_phase={expected_phase} expected_running={expected_running}")
    from acc_model_status_bar import publish_workflow_request
    from agent_workflow_status import record_workflow_request
    from test_workflow_progress import PHASES

    plan = tmp_path / "tmp" / "workflow" / "idle-vibe.md"
    owner = {"id": "idle-vibe", "tmux_name": "acc-vibe-idle", "kind": "vibe",
             "project_path": str(tmp_path), "launch_env": {"ACC_WORKFLOW_FILE": str(plan)}}
    idle = {"kind": "vibe", "tmux_name": owner["tmux_name"], "phase": "DONE",
            "phase_reason": "inactive-shell-timeout", "ready_completed_at": "",
            "active_turn": False, "run_active": False}
    target = payload_path(tmp_path)
    prior = build_model_status_payload([idle], [owner], now=NOW)
    write_model_status_payload(prior, path=target)

    assert record_workflow_request(plan, NOW.timestamp() + request_offset, new_plan=True)
    if request_offset < 0:
        plan.write_text(PHASES.replace("in_progress", "complete").replace("pending", "complete"))
    rebuilt = build_model_status_payload([idle], [owner], now=NOW)
    publish_workflow_request(owner, state_dir=tmp_path)
    refreshed = read_model_status_payload(target)
    write_model_status_payload(prior, path=target, registry_rows=[owner])
    rewritten = read_model_status_payload(target)

    for publication, payload in (
        ("build", rebuilt), ("direct refresh", refreshed), ("locked rewrite", rewritten),
    ):
        provider = payload["providers"][0]
        assert provider["agents"][0]["phase"] == expected_phase, publication
        assert provider["agents"][0]["ready_completed_at"] == "", publication
        assert provider["running"] == payload["total_running"] == expected_running, publication
        assert provider["live"] == 1, publication

    next_observation = NOW + timedelta(seconds=2)
    payload = build_model_status_payload([idle], [owner], now=next_observation)
    assert payload["providers"][0]["agents"][0]["phase"] == "DONE"
    assert payload["total_running"] == 0
    running = dict(idle, phase="RUNNING", phase_reason="in-flight-footer", run_active=True)
    payload = build_model_status_payload([running], [owner], now=next_observation)
    assert payload["providers"][0]["agents"][0]["phase"] == "RUNNING"
    assert payload["total_running"] == 1
    print(None)


def test_task_progress_uses_each_sessions_launch_plan(tmp_path):
    from test_workflow_progress import PHASES, MICRO
    plans = tmp_path / 'tmp/workflow'
    plans.mkdir(parents=True)
    first, second = plans / 'first.md', plans / 'second.md'
    first.write_text(PHASES + MICRO)
    second.write_text(PHASES + MICRO.replace('| complete | saved |', '| pending | later |'))
    rows = [{'key': s, 'kind': 'codex', 'phase': 'RUNNING', 'tmux_name': 'acc-' + s} for s in ('first', 'second')]
    registry = [{'id': s, 'tmux_name': 'acc-' + s, 'project_path': str(tmp_path), 'launch_env': {'ACC_WORKFLOW_FILE': str(plans / (s + '.md'))}} for s in ('first', 'second')]
    for _ in range(2):
        payload = build_model_status_payload(rows, registry, now=NOW)
        agents = payload['providers'][0]['agents']
        workflows = {agent['session_id']: agent['workflow'] for agent in agents}
        assert {k: workflows['first'][k] for k in ('label', 'completed', 'total', 'fraction')} == {'label': 'Write code 2 out of 4', 'completed': 4, 'total': 7, 'fraction': 4 / 7}
        assert len(workflows['first']['segments']) == 4
        assert workflows['second']['fraction'] == 3 / 7
    second.write_text(PHASES + MICRO)
    assert build_model_status_payload(rows, registry, now=NOW)['providers'][0]['agents'][1]['workflow']['fraction'] == 4 / 7


def test_progress_survives_quiet_done_estimate_then_disappears_on_confirmed_finish(tmp_path):
    from test_workflow_progress import PHASES, MICRO
    plans = tmp_path / 'tmp/workflow'
    plans.mkdir(parents=True)
    p = plans / 'first.md'
    p.write_text(PHASES + MICRO)
    row = {'key': 'first', 'kind': 'codex', 'phase': 'DONE', 'tmux_name': 'acc-first'}
    registry = [{'id': 'first', 'tmux_name': 'acc-first', 'project_path': str(tmp_path), 'launch_env': {'ACC_WORKFLOW_FILE': str(p)}}]
    def agent():
        return build_model_status_payload([row], registry, now=NOW)['providers'][0]['agents'][0]
    assert agent()['workflow']['fraction'] == 4 / 7
    row['ready_completed_at'] = NOW.isoformat()
    assert agent()['workflow'] is None
    assert agent()['ready_completed_at'] == NOW.isoformat()
    row['phase'] = 'RUNNING'
    row['ready_completed_at'] = ''
    assert agent()['workflow']['fraction'] == 4 / 7


@pytest.mark.parametrize('path', ['', 'relative.md', '/unrelated/first.md', 'other'])
def test_invalid_session_plan_path_uses_legacy_launch_project(tmp_path, path):
    from test_workflow_progress import PHASES
    legacy = tmp_path / 'tmp/workflow.md'
    legacy.parent.mkdir()
    legacy.write_text(PHASES)
    env_path = str(tmp_path / 'tmp/workflow/other.md') if path == 'other' else path
    row = {'kind': 'codex', 'phase': 'RUNNING', 'tmux_name': 'acc-first'}
    registry = [{'id': 'first', 'tmux_name': 'acc-first', 'project_path': str(tmp_path), 'launch_env': {'ACC_WORKFLOW_FILE': env_path}}]
    progress = build_model_status_payload([row], registry, now=NOW)['providers'][0]['agents'][0]['workflow']
    assert {k: progress[k] for k in ('label', 'completed', 'total', 'fraction')} == {'label': 'Write code', 'completed': 2, 'total': 4, 'fraction': 0.5}
    assert len(progress['segments']) == 4


def test_missing_plan_shows_awaiting_track_without_inventing_progress():
    """Keep a pending track while completion counts remain unknown.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    payload = build_model_status_payload(_status_rows(), _registry_rows(), now=NOW)
    for provider in payload['providers']:
        for agent in provider['agents']:
            assert agent['workflow']['label'] == 'Awaiting plan'
            assert agent['workflow']['available'] is False
            assert agent['workflow']['total'] == 0
    print(None)


def test_task_menu_segments_follow_measured_phase_actions(tmp_path):
    """Check measured and phase-only status metadata.
    Parameters: tmp_path - isolated project root.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from test_workflow_progress import PHASES, MICRO
    from acc_model_status_bar import agent_workflow_payload
    p = tmp_path / 'tmp/workflow.md'
    p.parent.mkdir()
    p.write_text(PHASES + MICRO)
    result = agent_workflow_payload({'project_path': str(tmp_path)})
    assert result['segments'] == [
        {'phase': 'Plan', 'status': 'complete', 'label': 'Plan',
         'description': 'Choose the change, scope and verification checks'},
        {'phase': 'Establish worktree', 'status': 'complete', 'label': 'Establish worktree',
         'description': 'Create an isolated task checkout'},
        {'phase': 'Write code', 'status': 'in_progress', 'owner': 'A1', 'label': 'Write code',
         'description': 'Write tests, code, test and commit each feature'},
        {'phase': 'Write documentation', 'status': 'pending', 'label': 'Write documentation',
         'description': 'Update, verify and commit the README'},
    ]
    p.write_text(PHASES.replace('| complete | isolated |', '| skipped | unused |'))
    assert agent_workflow_payload({'project_path': str(tmp_path)})['segments'] == [
        {'phase': 'Plan', 'status': 'complete', 'label': 'Plan',
         'description': 'Choose the change, scope and verification checks'},
        {'phase': 'Establish worktree', 'status': 'skipped', 'label': 'Establish worktree',
         'description': 'Create an isolated task checkout'},
        {'phase': 'Write code', 'status': 'in_progress', 'owner': 'A1', 'label': 'Write code',
         'description': 'Write tests, code, test and commit each feature'},
        {'phase': 'Write documentation', 'status': 'pending', 'label': 'Write documentation',
         'description': 'Update, verify and commit the README'},
    ]
    print(None)


def test_task_menu_count_matches_phase_caption_without_phase_name(tmp_path):
    from test_workflow_progress import PHASES, MICRO
    from acc_model_status_bar import agent_workflow_payload
    p = tmp_path / 'tmp/workflow.md'
    p.parent.mkdir()
    p.write_text(PHASES + MICRO)
    result = agent_workflow_payload({'project_path': str(tmp_path)})
    assert (result['phase_completed'], result['phase_total']) == (2, 4)
    # Legacy plans have no measured microsteps; count enabled phase rows.
    p.write_text(PHASES)
    result = agent_workflow_payload({'project_path': str(tmp_path)})
    assert (result['phase_completed'], result['phase_total']) == (2, 4)
    # A scoped worktree step retains the caption's actual 0/1 measurement.
    p.write_text(PHASES.replace('| complete | isolated |', '| in_progress | creating |')
        .replace('| in_progress | editing |', '| pending | later |') +
        '## Microsteps\n| 1 | Establish worktree | Create checkout | in_progress | starting |\n')
    result = agent_workflow_payload({'project_path': str(tmp_path)})
    assert (result['phase_completed'], result['phase_total']) == (0, 1)


def test_active_context_uses_exact_goal_or_latest_human_prompt(tmp_path):
    """Publish the selected thread's active goal or latest prompt only while running.

    Parameters: tmp_path - isolated account, transcript and goal database.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import sqlite3
    home = tmp_path / "account"
    (home / "sessions").mkdir(parents=True)
    with sqlite3.connect(home / "goals_1.sqlite") as db:
        db.execute("CREATE TABLE thread_goals (thread_id TEXT, status TEXT, objective TEXT)")
        db.execute("INSERT INTO thread_goals VALUES (?, ?, ?)", ("thread-one", "active", "Build the first feature"))
        db.execute("INSERT INTO thread_goals VALUES (?, ?, ?)", ("unrelated", "active", "Wrong session"))
    records = [{"type": "event_msg", "payload": {"type": "user_message", "message": message}} for message in ("Original task", "Latest human instruction")]
    (home / "sessions" / "rollout-thread-one.jsonl").write_text("\n".join(json.dumps(record) for record in records))
    registry = [{"id": "s1", "kind": "codex", "tmux_name": "agent-one", "runtime_session_id": "thread-one", "launch_env": {"CODEX_HOME": str(home)}}]
    active = [{"key": "s1", "kind": "codex", "phase": "RUNNING", "tmux_name": "agent-one"}]
    result = build_model_status_payload(active, registry, now=NOW)["providers"][0]["agents"][0]
    assert result["session_context"] == {"kind": "goal", "text": "Build the first feature"}
    with sqlite3.connect(home / "goals_1.sqlite") as db:
        db.execute("UPDATE thread_goals SET status = 'complete' WHERE thread_id = 'thread-one'")
    result = build_model_status_payload(active, registry, now=NOW)["providers"][0]["agents"][0]
    assert result["session_context"] == {"kind": "prompt", "text": "Latest human instruction"}
    active[0]["phase"] = "DONE"
    result = build_model_status_payload(active, registry, now=NOW)["providers"][0]["agents"][0]
    assert not result.get("session_context")
    print(None)


def test_published_context_compacts_image_tags_and_paths(tmp_path):
    """Publish session context without raw image attachment paths.

    Parameters: tmp_path - isolated account, transcript and goal database.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import sqlite3
    home = tmp_path / "account"
    (home / "sessions").mkdir(parents=True)
    records = [{"type": "event_msg", "payload": {"type": "user_message", "message": message}} for message in (
        "Original task",
        '1 should be included in our mt stack installation <image name="🖼 1" path="/tmp/codex-clipboard-Ex3n1.png"> </image>',
    )]
    (home / "sessions" / "rollout-thread-img.jsonl").write_text("\n".join(json.dumps(record) for record in records))
    registry = [{"id": "s1", "kind": "codex", "tmux_name": "agent-one", "runtime_session_id": "thread-img", "launch_env": {"CODEX_HOME": str(home)}}]
    active = [{"key": "s1", "kind": "codex", "phase": "RUNNING", "tmux_name": "agent-one"}]
    result = build_model_status_payload(active, registry, now=NOW)["providers"][0]["agents"][0]
    assert result["session_context"] == {"kind": "prompt", "text": "1 should be included in our mt stack installation 🖼 1"}
    assert "/tmp/" not in result["session_context"]["text"]
    with sqlite3.connect(home / "goals_1.sqlite") as db:
        db.execute("CREATE TABLE thread_goals (thread_id TEXT, status TEXT, objective TEXT)")
        db.execute("INSERT INTO thread_goals VALUES (?, ?, ?)", ("thread-img", "active", "investigate the image\n\nReferenced image files:\n- [Image #1]: /tmp/att/image.png"))
    result = build_model_status_payload(active, registry, now=NOW)["providers"][0]["agents"][0]
    assert result["session_context"]["kind"] == "goal"
    assert result["session_context"]["text"] == "investigate the image Referenced image files: - 🖼 1"
    assert "/tmp/" not in result["session_context"]["text"]
    print(None)


def test_active_goal_uses_default_codex_home_when_not_overridden(tmp_path, monkeypatch):
    """Find an active goal in the default Codex account without an environment override.

    Parameters: tmp_path - isolated user home; monkeypatch - temporary HOME override.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import sqlite3
    monkeypatch.setenv("HOME", str(tmp_path))
    home = tmp_path / ".codex"
    home.mkdir()
    with sqlite3.connect(home / "goals_1.sqlite") as db:
        db.execute("CREATE TABLE thread_goals (thread_id TEXT, status TEXT, objective TEXT)")
        db.execute("INSERT INTO thread_goals VALUES (?, ?, ?)", ("default-thread", "active", "Goal in default account"))
    rows = [{"key": "one", "kind": "codex", "phase": "RUNNING", "tmux_name": "agent-one"}]
    registry = [{"id": "one", "kind": "codex", "tmux_name": "agent-one", "runtime_session_id": "default-thread"}]
    result = build_model_status_payload(rows, registry, now=NOW)["providers"][0]["agents"][0]
    assert result["session_context"] == {"kind": "goal", "text": "Goal in default account"}
    print(None)


def test_plain_prompt_replaces_completed_goal_in_published_context(tmp_path, monkeypatch):
    """Publish a plain native follow-up even with a warm cache and old goal flag.

    Parameters: tmp_path - isolated account and taskbar output; monkeypatch - fixed cache clock.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import sqlite3

    import acc_model_status_bar
    from acc_model_status_bar import publish_workflow_request
    from agent_workflow_status import restart_registered_workflow

    monkeypatch.setattr("acc_model_status_bar.time.monotonic", lambda: 100)
    home = tmp_path / "account"
    (home / "sessions").mkdir(parents=True)
    plan = tmp_path / "tmp/workflow/goal-followup.md"
    transcript = home / "sessions/rollout-goal-followup.jsonl"
    database = home / "goals_1.sqlite"
    registry = {"id": "goal-followup", "kind": "codex", "tmux_name": "acc-goal-followup",
                "project_path": str(tmp_path), "runtime_session_id": "goal-followup",
                "copy_prompt": "/goal Ship the feature",
                "launch_env": {"CODEX_HOME": str(home), "ACC_WORKFLOW_FILE": str(plan)}}
    row = {"kind": "codex", "phase": "RUNNING", "tmux_name": "acc-goal-followup", "goal_active": True}
    target = tmp_path / PAYLOAD_FILENAME
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE thread_goals (thread_id TEXT, status TEXT, objective TEXT)")
        db.execute("INSERT INTO thread_goals VALUES ('goal-followup', 'active', 'Ship the feature')")
    payload = publish_model_status([row], [registry], now=NOW, state_dir=tmp_path, harness_rates=[])
    assert payload["providers"][0]["agents"][0]["session_context"] == {
        "kind": "goal", "text": "Ship the feature",
    }

    with sqlite3.connect(database) as db:
        db.execute("UPDATE thread_goals SET status = 'complete'")
    payload = publish_model_status([row], [registry], now=NOW, state_dir=tmp_path, harness_rates=[])
    previous_context = payload["providers"][0]["agents"][0]["session_context"]
    stale_cache = acc_model_status_bar._CONTEXT_PROMPT_CACHE.copy()

    records = [
        {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "old-goal"}},
        {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "plain"}},
        {"type": "response_item", "payload": {
            "type": "message", "role": "user", "content": [{"type": "input_text", "text": "<codex_internal_context>goal</codex_internal_context>"}],
            "internal_chat_message_metadata_passthrough": {"content_item_kinds": ["goal.internal_context"]},
        }},
        {"type": "response_item", "payload": {
            "type": "message", "role": "user", "content": [{"type": "input_text", "text": "Check the shipped changes"}],
            "internal_chat_message_metadata_passthrough": {"content_item_kinds": ["user.text"]},
        }},
    ]
    transcript.write_text("".join(json.dumps(record) + "\n" for record in records))
    assert restart_registered_workflow(registry, NOW.timestamp(), tmp_path, turn_id="plain")
    expected = {"kind": "prompt", "text": "Check the shipped changes"}
    agent = read_model_status_payload(target)["providers"][0]["agents"][0]
    assert agent["session_context"] == expected
    assert agent["goal_active"] is False
    assert previous_context is None
    assert not publish_workflow_request(registry, state_dir=tmp_path)

    # The periodic publisher may have its own cache when a prompt hook writes the update.
    monkeypatch.setattr(acc_model_status_bar, "_CONTEXT_PROMPT_CACHE", stale_cache)
    payload = publish_model_status([row], [registry], now=NOW, state_dir=tmp_path, harness_rates=[])
    assert payload["providers"][0]["agents"][0]["session_context"] == expected
    print(None)


def test_vibe_goal_mode_prompt_is_presented_as_an_active_goal():
    """A vibe launch in goal mode reports an active goal, not a plain prompt.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import acc_model_status_bar
    registry_entry = {
        "id": "vibe-goal", "kind": "vibe", "tmux_name": "acc-vibe-goal",
        "runtime_session_id": "vibe-goal", "copy_prompt": "Goal: fix tests",
        "launch_env": {},
    }
    result = acc_model_status_bar._session_context_presentation(registry_entry, False)
    assert result == {"goal_active": True,
                      "session_context": {"kind": "goal", "text": "fix tests"}}
    plain = dict(registry_entry, copy_prompt="fix tests")
    result = acc_model_status_bar._session_context_presentation(plain, False)
    assert result == {"goal_active": False,
                      "session_context": {"kind": "prompt", "text": "fix tests"}}
    print(None)


def test_active_non_running_cards_publish_session_context(tmp_path):
    """Publish latest prompt context for queued, capacity-blocked, and question cards.

    Parameters: tmp_path - isolated state directory for payload and workflow refresh checks.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import acc_model_status_bar
    from datetime import timedelta

    plan = tmp_path / "workflow" / "queued-opencode.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# Workflow\n\n## Tasks\n| Order | Task | Status | Details |\n| --- | --- | --- | --- |\n| 1 | Investigate | complete | Done |\n| 2 | Plan | complete | Done |\n| 3 | Establish worktree | complete | Done |\n| 4 | Write code | in_progress | Working |\n| 5 | Write documentation | pending | Pending |\n", encoding="utf-8")
    prompt_text = "/goal images are not marked to here across the harnesses."
    registry = [
        {
            "id": "queued-opencode", "kind": "opencode", "tmux_name": "acc-opencode-queued",
            "project_path": str(tmp_path), "copy_prompt": prompt_text,
            "launch_env": {"ACC_WORKFLOW_FILE": str(plan)},
        },
        {
            "id": "cap-codex", "kind": "codex", "tmux_name": "acc-codex-cap",
            "project_path": str(tmp_path), "copy_prompt": "Fix capacity handling",
            "launch_env": {},
        },
        {
            "id": "attn-codex", "kind": "codex", "tmux_name": "acc-codex-attn",
            "project_path": str(tmp_path), "copy_prompt": "Clarify migration target",
            "launch_env": {},
        },
        {
            "id": "expired-rate", "kind": "opencode", "tmux_name": "acc-opencode-expired",
            "project_path": str(tmp_path), "copy_prompt": "Expired rate limit prompt",
            "launch_env": {},
        },
    ]
    future_reset = (NOW + timedelta(minutes=10)).isoformat()
    past_reset = (NOW - timedelta(minutes=1)).isoformat()
    rows = [
        {"key": "k1", "kind": "opencode", "phase": "RATE", "phase_reason": "opencode-free-limit",
         "queued_reset_at": future_reset, "tmux_name": "acc-opencode-queued"},
        {"key": "k2", "kind": "codex", "phase": "RATE", "model_at_capacity": True,
         "tmux_name": "acc-codex-cap"},
        {"key": "k3", "kind": "codex", "phase": "ATTN", "phase_reason": "awaiting-user-answer",
         "tmux_name": "acc-codex-attn"},
        {"key": "k4", "kind": "opencode", "phase": "RATE", "phase_reason": "opencode-free-limit",
         "queued_reset_at": past_reset, "tmux_name": "acc-opencode-expired"},
    ]
    payload = publish_model_status(rows, registry, now=NOW, state_dir=tmp_path, harness_rates=[])
    by_tmux = {
        agent["tmux_name"]: agent
        for provider in payload["providers"]
        for agent in provider["agents"]
    }
    assert by_tmux["acc-opencode-queued"]["session_context"] == {"kind": "prompt", "text": prompt_text}
    assert by_tmux["acc-codex-cap"]["session_context"] == {"kind": "prompt", "text": "Fix capacity handling"}
    assert by_tmux["acc-codex-attn"]["session_context"] == {"kind": "prompt", "text": "Clarify migration target"}
    assert not by_tmux["acc-opencode-expired"].get("session_context")

    changed = acc_model_status_bar._refresh_payload_workflows(payload, registry, refresh_prompt=False)
    refreshed = {
        agent["tmux_name"]: agent
        for provider in payload["providers"]
        for agent in provider["agents"]
    }
    assert isinstance(changed, bool)
    assert refreshed["acc-opencode-queued"]["session_context"] == {"kind": "prompt", "text": prompt_text}
    assert refreshed["acc-codex-cap"]["session_context"] == {"kind": "prompt", "text": "Fix capacity handling"}
    assert refreshed["acc-codex-attn"]["session_context"] == {"kind": "prompt", "text": "Clarify migration target"}
    assert not refreshed["acc-opencode-expired"].get("session_context")
    print(None)
