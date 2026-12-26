"""History-based task estimates. Run with the cumulative runner in task_time_estimation_coverage.md."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from agent_task_estimation import TaskTimeHistory, workflow_source, read_plan_estimate
from agent_workflow_status import WorkflowProgress, WorkflowMicrostep
from kitty_outline_helper import WorkflowProgressSpec
from test_standalone_install_common import installed_tracker_modules

NOW = datetime(2026, 10, 7, 12, tzinfo=timezone.utc)


def progress(done=1, total=4):
    return WorkflowProgress(
        (("Write code", "complete" if done == total else "in_progress"),),
        tuple(WorkflowMicrostep(i, "Write code", f"Action {i}",
              "complete" if i <= done else "in_progress" if i == done + 1 else "pending", "")
              for i in range(1, total + 1)),
    )


def seed(history, *, project="/project", kind="codex", model="model"):
    for key, seconds, units in (("one", 240, 4), ("two", 960, 8), ("three", 360, 2)):
        history.record_completed(key, seconds=seconds, units=units, project=project, kind=kind, model=model)


def estimate(history, plan=None, **kwargs):
    return history.estimate(plan or progress(), project=kwargs.pop("project", "/project"),
                            kind=kwargs.pop("kind", "codex"), model=kwargs.pop("model", "model"), **kwargs)


def test_history_normalizes_complexity_and_persists(tmp_path):
    history = TaskTimeHistory(tmp_path)
    seed(history)
    result = estimate(TaskTimeHistory(tmp_path))
    assert result["remaining_seconds"] == 360
    assert result["estimated_active_seconds"] == 480
    assert result["sample_count"] == 3
    assert result["basis"] == "project/model"
    assert result["lower_seconds"] <= 360 <= result["upper_seconds"]
    assert (tmp_path / "task_time_history.sqlite3").exists()
    assert not (tmp_path / "notes.json").exists()


def test_sparse_and_duplicate_history(tmp_path):
    history = TaskTimeHistory(tmp_path)
    for _ in range(3):
        history.record_completed("one", seconds=240, units=4, project="/project", kind="codex", model="model")
    result = estimate(history)
    assert result["status"] == "learning"
    assert result["remaining_seconds"] is None
    assert result["sample_count"] == 1


@pytest.mark.parametrize("bad", [0, -1, float("nan"), float("inf")])
def test_invalid_samples_preserve_calibration(tmp_path, bad):
    """Reject nonpositive/nonfinite durations and immediately observe seeded public state.

    Parameters: tmp_path - isolated store; bad - excluded duration.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} bad={bad}")
    from task_estimation_cases import expect_rejection
    expect_rejection(tmp_path, lambda history: history.record_completed("bad", seconds=bad, units=4))
    print(None)


@pytest.mark.parametrize("key,units", [("", 4), ("bad", 0), ("bad", -1)])
def test_invalid_sample_identity_preserves_calibration(tmp_path, key, units):
    """Reject missing ids or nonpositive counts and immediately observe public state.

    Parameters: tmp_path - isolated store; key - sample id; units - action count.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} key={key} units={units}")
    from task_estimation_cases import expect_rejection
    expect_rejection(tmp_path, lambda history: history.record_completed(key, seconds=30, units=units))
    print(None)


def test_matching_and_robust_median(tmp_path):
    history = TaskTimeHistory(tmp_path)
    seed(history)
    for i in range(8):
        history.record_completed(f"foreign-{i}", seconds=4000, units=4, project="/other", kind="claude", model="other")
    assert estimate(history)["remaining_seconds"] == 360
    history.record_completed("outlier", seconds=40000, units=4, project="/project", kind="codex", model="model")
    assert estimate(history)["remaining_seconds"] == 450
    assert estimate(history, project="/new")["basis"] == "model"
    assert estimate(history, kind="unseen")["status"] == "learning"
    assert estimate(history, kind="unseen")["sample_count"] == 0


def test_finished_and_unavailable_plans(tmp_path):
    history = TaskTimeHistory(tmp_path)
    seed(history)
    assert estimate(history, progress(4))["remaining_seconds"] == 0
    assert estimate(history, WorkflowProgress())["status"] == "unavailable"
    legacy = WorkflowProgress((("Write code", "in_progress"),))
    assert estimate(history, legacy)["status"] == "unavailable"
    skipped = WorkflowProgress((("Write code", "skipped"),), progress().microsteps)
    assert estimate(history, skipped)["status"] == "unavailable"


def registry(tmp_path, key="session"):
    plan = tmp_path / "project" / "tmp" / "workflow" / f"{key}.md"
    plan.parent.mkdir(parents=True, exist_ok=True)
    plan.write_text("## Tasks\n| 1 | Write code | complete | done |\n## Microsteps\n| 1 | Write code | One | complete | ok |\n| 2 | Write code | Two | complete | ok |\n")
    import os
    finished = NOW + timedelta(hours=2)
    os.utime(plan, (finished.timestamp(), finished.timestamp()))
    return {"id": key, "project_path": str(tmp_path / "project"), "kind": "codex",
            "created_at": NOW.isoformat(), "tmux_name": f"acc-codex-{key}",
            "launch_env": {"ACC_WORKFLOW_FILE": str(plan), "ACC_MODEL_NAME": "model"}}


def test_backfill_reads_confirmed_intervals_once(tmp_path):
    history = TaskTimeHistory(tmp_path / "state")
    row = registry(tmp_path)
    intervals = [(NOW, NOW + timedelta(seconds=120)),
                 (NOW + timedelta(hours=1), NOW + timedelta(hours=1, seconds=240))]
    reader = MagicMock(return_value=intervals)
    assert history.backfill([row], interval_reader=reader) == 1
    assert history.backfill([row], interval_reader=reader) == 0
    assert reader.call_count == 1
    for i in range(2):
        history.record_completed(str(i), seconds=360, units=2, kind="codex", model="model")
    result = estimate(history)
    assert result["remaining_seconds"] == 540
    assert result["sample_count"] == 3


def test_backfill_rejects_unowned_or_unfinished_plans(tmp_path):
    """Reject unowned and unfinished plans without changing publicly seeded history.

    Parameters: tmp_path - isolated registry resources and seeded stores.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from task_estimation_cases import expect_rejection
    row = registry(tmp_path)
    row["launch_env"]["ACC_WORKFLOW_FILE"] = str(tmp_path / "wrong.md")
    reader = MagicMock()
    expect_rejection(tmp_path / "unowned-state", lambda history: history.backfill([row], interval_reader=reader),
                     expected_error=None, rejected_result=0)
    row = registry(tmp_path, "pending")
    Path(row["launch_env"]["ACC_WORKFLOW_FILE"]).write_text("## Tasks\n| 1 | Write code | pending | later |\n")
    expect_rejection(tmp_path / "pending-state", lambda history: history.backfill([row], interval_reader=reader),
                     expected_error=None, rejected_result=0)
    reader.assert_not_called()
    print(None)


def test_live_history_excludes_waits_and_survives_restart(tmp_path):
    history = TaskTimeHistory(tmp_path)
    plan = progress(0, 2)
    history.observe("session", plan, working=True, now=NOW, project="/project", kind="codex", model="model")
    history.observe("other", plan, working=False, now=NOW)
    history.observe("session", plan, working=False, now=NOW + timedelta(seconds=20), kind="codex", model="model")
    restored = TaskTimeHistory(tmp_path)
    restored.observe("session", plan, working=True, now=NOW + timedelta(hours=1), kind="codex", model="model")
    restored.observe("session", progress(2, 2), working=False, now=NOW + timedelta(hours=1, seconds=20), kind="codex", model="model")
    for i in range(2):
        restored.record_completed(f"seed-{i}", seconds=40, units=2, kind="codex", model="model")
    result = estimate(restored)
    assert result["remaining_seconds"] == 60
    assert result["sample_count"] == 3
    assert restored.observe("other", plan, working=False, now=NOW)["observed_active_seconds"] == 0


def test_partial_observations_do_not_train(tmp_path):
    history = TaskTimeHistory(tmp_path)
    history.observe("late", progress(2), working=True, now=NOW)
    history.observe("late", progress(4), working=False, now=NOW + timedelta(seconds=20))
    history.observe("gap", progress(0), working=True, now=NOW)
    history.observe("gap", progress(4), working=False, now=NOW + timedelta(hours=1))
    assert estimate(history)["sample_count"] == 0


def test_overrun_recalibrates_with_visible_uncertainty(tmp_path):
    """Keep an adjusted numeric forecast and structured uncertainty without display chatter.

    Parameters: tmp_path - fresh local timing state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path)
    seed(history)
    result = estimate(history, current_step_seconds=600)
    assert result["status"] == "estimated"
    assert result["remaining_seconds"] == 840
    assert result["tail_exceeded"] is True
    assert result["confidence"] == "low"
    assert result["upper_seconds"] >= 600
    assert result["label"] == "~14m left"
    print(None)


def test_caption_uses_estimate():
    from test_workflow_stage_segments import expected_stage_section
    plan = progress()
    spec = WorkflowProgressSpec(plan.tasks, plan.microsteps, estimate_label="~6m left")
    assert spec.text().splitlines() == [
        "Write code 1 out of 4 · ~6m left", *expected_stage_section(plan)]
    assert WorkflowProgressSpec(plan.tasks, plan.microsteps).text().splitlines() == [
        "Write code 1 out of 4", *expected_stage_section(plan)]


def test_plan_lookup_is_read_only_and_validates_private_path(tmp_path, monkeypatch):
    row = registry(tmp_path)
    path = row["launch_env"]["ACC_WORKFLOW_FILE"]
    assert str(workflow_source(row)) == path
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(state))
    snapshot = state / "agent_status_snapshot.json"
    snapshot.write_text(json.dumps({"workflow_estimates": {path: {"label": "~6m left"}}}))
    before = snapshot.read_bytes()
    assert read_plan_estimate(path) == {"label": "~6m left"}
    assert snapshot.read_bytes() == before
    row["launch_env"]["ACC_WORKFLOW_FILE"] = str(tmp_path / "other.md")
    assert workflow_source(row) == Path(row["project_path"]) / "tmp/workflow.md"
    snapshot.write_text("{bad")
    assert read_plan_estimate(path) == {}


def test_install_manifests_ship_estimator() -> None:
    """The shared installer deploys the task estimator.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert {"agent_task_estimation.py"} <= installed_tracker_modules()
    print(None)


def test_publisher_attaches_local_estimates(tmp_path, monkeypatch):
    import agent_status_publisher as publisher
    history = TaskTimeHistory(tmp_path / "state")
    seed(history)
    row = registry(tmp_path)
    path = Path(row['launch_env']['ACC_WORKFLOW_FILE'])
    path.write_text('## Tasks\n| 1 | Write code | in_progress | work |\n## Microsteps\n'
                    + ''.join(f'| {i} | Write code | Action {i} | {"complete" if i == 1 else "pending"} | |\n' for i in range(1, 5)))
    # A foreign project falls back to model history and still has 3 actions left.
    entry = publisher.AgentStatusEntry(key="key", phase="RUNNING", last_activity_at=NOW, kind="codex",
                  tmux_name=row['tmux_name'], project_path=row['project_path'])
    monkeypatch.setattr(publisher, 'build_agent_status_entries', lambda *a, **kw: [entry])
    monkeypatch.setattr(publisher, 'publish_model_status_bar', lambda *a, **kw: None)
    result = publisher.publish_agent_status_tick({'agents': {}}, [row], state_dir=tmp_path / 'state',
                   now=NOW, apply_outlines=False, activity_state={}, rate_limit_status={})
    measured = result['by_tmux'][row['tmux_name']]['task_time_estimate']
    assert measured['remaining_seconds'] == 360
    assert result['workflow_estimates'][str(path)] == measured
    assert result['by_note_id'] == {}
    assert entry.as_dict(now=NOW)['task_time_estimate'] == measured
    from acc_model_status_bar import build_model_status_payload
    payload = build_model_status_payload([entry], [row], now=NOW, worktree_for=lambda _: row['project_path'])
    assert payload['providers'][0]['agents'][0]['task_time_estimate'] == measured
    stored = json.loads((tmp_path / 'state/agent_status_snapshot.json').read_text())
    assert stored['workflow_estimates'][str(path)]['remaining_seconds'] == 360
    assert not (tmp_path / 'state/notes.json').exists()


def test_backfill_clips_idle_overlap_and_followup_time(tmp_path):
    import os
    history = TaskTimeHistory(tmp_path / 'state')
    row = registry(tmp_path)
    path = Path(row['launch_env']['ACC_WORKFLOW_FILE'])
    cutoff = NOW + timedelta(seconds=300)
    os.utime(path, (cutoff.timestamp(), cutoff.timestamp()))
    intervals = [(NOW - timedelta(seconds=10), NOW + timedelta(seconds=120)),
                 (NOW + timedelta(seconds=100), NOW + timedelta(seconds=200)),
                 (NOW + timedelta(seconds=250), NOW + timedelta(seconds=350)),
                 (NOW + timedelta(hours=1), NOW + timedelta(hours=1, seconds=90))]
    assert history.backfill([row], interval_reader=lambda _: intervals) == 1
    for i in range(2):
        history.record_completed(str(i), seconds=250, units=2, kind="codex", model="model")
    assert estimate(history)['remaining_seconds'] == 375



def test_backfill_uses_real_temporary_transcript(tmp_path):
    history = TaskTimeHistory(tmp_path / 'state')
    row = registry(tmp_path)
    row['runtime_session_id'] = 'exact-task'
    home = tmp_path / 'codex'
    row['launch_env']['CODEX_HOME'] = str(home)
    path = home / 'sessions/rollout-exact-task.jsonl'
    path.parent.mkdir(parents=True)
    records = [{'type': 'event_msg', 'timestamp': at.isoformat(), 'payload': {'type': event}}
               for at, event in [(NOW, 'task_started'),
                   (NOW + timedelta(seconds=100), 'task_complete'),
                   (NOW + timedelta(seconds=200), 'task_started')]]
    path.write_text('\n'.join(json.dumps(record) for record in records))
    assert history.backfill([row]) == 1
    for i in range(2):
        history.record_completed(f'other-{i}', seconds=100, units=2, kind="codex", model="model")
    assert estimate(history)['remaining_seconds'] == 150


def test_scope_edits_reset_observation_without_losing_history(tmp_path):
    history = TaskTimeHistory(tmp_path)
    seed(history)
    history.observe('session', progress(0), working=True, now=NOW)
    changed = WorkflowProgress(progress().tasks, (WorkflowMicrostep(1, 'Write code', 'New scope', 'complete', ''),))
    history.observe('session', changed, working=False, now=NOW + timedelta(seconds=20))
    assert estimate(history)['sample_count'] == 3
    later = history.observe('session', changed, working=False, now=NOW + timedelta(seconds=21))
    assert later['observed_active_seconds'] == 0


def test_slow_backfill_does_not_block_status_publisher(tmp_path, monkeypatch):
    """Keep status publication responsive during slow history calibration.

    Parameters: tmp_path - isolated history state; monkeypatch - worker dependencies.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import threading
    import agent_status_publisher as publisher
    blocked, release, observed = threading.Event(), threading.Event(), threading.Event()
    def backfill(*args, **kwargs):
        blocked.set()
        release.wait(2)
    monkeypatch.setattr(TaskTimeHistory, 'backfill', backfill)
    monkeypatch.setattr(publisher, 'publish_agent_status_tick', lambda *a, **kwargs: observed.set())
    monkeypatch.setattr(publisher, 'default_state_dir', lambda: tmp_path)
    try:
        with publisher.background_status_publisher(lambda: {}, lambda: []) as worker:
            assert blocked.wait(1)
            assert observed.wait(1)
            assert worker.is_alive()
    finally:
        release.set()
    print(None)


def test_isolated_installed_estimator_import(tmp_path):
    """Verify the installed estimator imports without the source checkout.

    Parameters: tmp_path - isolated installation and estimator state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import subprocess
    import sys
    from test_standalone_install import _extract_bash_function
    root = Path(__file__).resolve().parents[1]
    function = _extract_bash_function((root / 'scripts/install_standalone.sh').read_text(),
                                     'preinstall_agent_command_center_runtime')
    entrypoint = _extract_bash_function((root / 'lib/codex_agent_tracker.sh').read_text(),
                                        'install_acc_entrypoint')
    script = f'''set -euo pipefail
TARGET_HOME="{tmp_path}"
SCRIPT_DIR="{root}"
ACC_TRACKER_COMMAND="codex-agent-tracker"
ISC_COMPONENT_LIB_DIR="$SCRIPT_DIR/.installer-support"
PROGRAMMING_PROMPTS_DIR="$TARGET_HOME/unused-prompts"
# Run locally. Parameters: command and its arguments. Returns: command status.
run_as_target() {{ printf 'arguments=%s\\n' "$*" >&2; local status=0; "$@" || status=$?; printf '%s\\n' "$status" >&2; return "$status"; }}
# Skip the unrelated external collector. Parameters: none. Returns: success.
install_codex_token_counter_dependency() {{ printf 'parameters=none\\n0\\n' >&2; }}
# Leave out the other native tools. Parameters: $1 - directory. Returns: zero.
acc_install_tracker_tools() {{ printf 'directory=%s\\n0\\n' "$1" >&2; }}
# Copy the built library instead of building it. Parameters: $1 - directory. Returns: copy status.
acc_install_tracker_library() {{ printf 'directory=%s\\n' "$1" >&2; install -D -m 0755 "$SCRIPT_DIR/target/release/libacc_tools.so" "$1/libacc_tools.so"; }}
{entrypoint}
{function}
preinstall_agent_command_center_runtime
'''
    result = subprocess.run(['bash', '-c', script], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    result = subprocess.run([sys.executable, '-I', '-c',
        'import sys; sys.path.insert(0, sys.argv[1]); '
        'from agent_task_estimation import TaskTimeHistory; '
        'from agent_workflow_status import WorkflowProgress; '
        'assert TaskTimeHistory(__import__("pathlib").Path(sys.argv[2])).estimate(WorkflowProgress())["status"] == "unavailable"',
        str(tmp_path / '.local/bin'), str(tmp_path / 'state')], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    print(None)


def test_phase_only_history_estimates_whole_task_until_microsteps_are_calibrated(tmp_path):
    history = TaskTimeHistory(tmp_path / 'state')
    rows = []
    for i, seconds in enumerate((600, 1200, 1800)):
        row = registry(tmp_path, f'legacy-{i}')
        path = Path(row['launch_env']['ACC_WORKFLOW_FILE'])
        path.write_text('## Tasks\n| 1 | Plan | complete | done |\n'
                        '| 2 | Establish worktree | skipped | none |\n'
                        '| 3 | Write code | complete | done |\n'
                        '| 4 | Write documentation | complete | done |\n')
        import os
        ended = NOW + timedelta(seconds=seconds)
        os.utime(path, (ended.timestamp(), ended.timestamp()))
        row['runtime_session_id'] = f'legacy-{i}'
        rows.append(row)
    assert history.backfill(rows, interval_reader=lambda row: [(NOW, NOW + timedelta(seconds=600 * (int(row['id'][-1]) + 1)))]) == 3
    result = estimate(history)
    # 3 of 4 current actions remain: 75% of the 1200-second historical median.
    assert result['estimated_active_seconds'] == 1200
    assert result['remaining_seconds'] == 900
    assert result['history_kind'] == 'task totals'
    seed(history)
    assert estimate(history)['remaining_seconds'] == 360
    assert estimate(history)['history_kind'] == 'microsteps'


def test_history_import_can_commit_while_estimate_reader_holds_snapshot(tmp_path):
    """Reproduce the live database-is-locked calibration failure with a reader."""
    import sqlite3
    history = TaskTimeHistory(tmp_path)
    seed(history)
    reader = sqlite3.connect(history.path)
    try:
        reader.execute('BEGIN')
        assert reader.execute('SELECT count(*) FROM samples').fetchone()[0] == 3
        assert history.record_completed('four', seconds=480, units=4, project='/project', kind='codex', model='model')
        # The public estimate observes the successful import immediately.
        assert estimate(history)['sample_count'] == 4
        assert estimate(history)['remaining_seconds'] == 360
        # The concurrent reader retains a consistent earlier snapshot.
        assert reader.execute('SELECT count(*) FROM samples').fetchone()[0] == 3
    finally:
        reader.close()
