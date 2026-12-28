from contextlib import closing
import json
import os
import sqlite3
from datetime import timedelta
from pathlib import Path
import pytest
from agent_task_estimation import TaskTimeHistory, task_time_dimensions, attach_task_estimates
from test_task_time_estimation import NOW, progress, registry


def seed(history, model="model", effort="high", rate=120, count=3):
    for i in range(count):
        history.record_completed(f"{model}/{effort}/{i}", seconds=rate*4, units=4,
            project="/project", kind="codex", model=model, effort=effort)


def test_model_effort_and_remaining_steps_determine_raw_estimate(tmp_path):
    history = TaskTimeHistory(tmp_path)
    seed(history)
    seed(history, effort="low", rate=30)
    seed(history, model="other", rate=300)
    def predict(model="model", effort="high", done=1):
        return history.estimate(progress(done), project="/project", kind="codex", model=model, effort=effort)
    high = predict()
    assert high["remaining_seconds"] == 360
    assert high["basis"] == "project/model/effort"
    assert high["reasoning_effort"] == "high"
    assert high["remaining_steps"] == 3
    assert predict(effort="low")["remaining_seconds"] == 90
    assert predict(model="other")["remaining_seconds"] == 900
    assert predict(done=3)["remaining_seconds"] == 120
    assert predict(done=4)["remaining_seconds"] == 0
    assert history.estimate(progress(), project="/new", kind="codex", model="model", effort="high")["basis"] == "model/effort"


def test_sparse_effort_does_not_mix_foreign_or_unknown_effort(tmp_path):
    history = TaskTimeHistory(tmp_path)
    seed(history, count=1)
    seed(history, effort="low")
    seed(history, effort="")
    seed(history, model="other")
    result = history.estimate(progress(), kind="codex", model="model", effort="high")
    assert result["status"] == "learning"
    assert result["sample_count"] == 1
    assert result["remaining_seconds"] is None


def test_legacy_history_migration_preserves_measured_values(tmp_path):
    path = tmp_path / "task_time_history.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE samples (sample_key TEXT PRIMARY KEY, project TEXT, kind TEXT, model TEXT, seconds REAL, units INTEGER, recorded_at REAL, per_task INTEGER)")
        db.executemany("INSERT INTO samples VALUES (?, '/project', 'codex', 'model', 160, 4, 1, 0)", [(str(i),) for i in range(3)])
    history = TaskTimeHistory(tmp_path)
    old = history.estimate(progress(), kind="codex", model="model")
    assert old["remaining_seconds"] == 120
    seed(history)
    assert history.estimate(progress(), kind="codex", model="model", effort="high")["remaining_seconds"] == 360
    assert history.estimate(progress(), kind="codex", model="model")["remaining_seconds"] == 120
    assert not (tmp_path / "notes.json").exists()


@pytest.mark.parametrize("command,expected", [
    (["codex", "-m", "gpt-model", "-c", 'model_reasoning_effort="xhigh"', "prompt"], ("gpt-model", "xhigh")),
    (["claude", "--model", "opus", "--effort", "max"], ("opus", "max")),
    (["grok", "--model=slug", "--reasoning-effort=high"], ("slug", "high")),
    (["opencode", "-m", "provider/model", "--variant", "low"], ("provider/model", "low")),
    (["codex", "-m", "model", "-c", "model_reasoning_effort=high", "please use --effort low"], ("model", "high")),
    (["codex", "-m"], ("", "")),
    (None, ("", "")),
])
def test_launch_selectors_supply_dimensions(command, expected):
    assert task_time_dimensions({"launch_command": command}) == expected


def test_antigravity_model_slug_supplies_effort_dimension():
    """Antigravity folds the effort into the --model slug; split it back out.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    slug = {"kind": "antigravity", "launch_command": ["antigravity-acc", "--model", "gemini-4-neon-high", "-i", "prompt"]}
    assert task_time_dimensions(slug) == ("gemini-4-neon-high", "high")
    medium = {"kind": "antigravity", "launch_command": ["antigravity-acc", "--model", "gemini-4-carbon-medium"]}
    assert task_time_dimensions(medium) == ("gemini-4-carbon-medium", "medium")
    # An explicit effort flag still wins over the slug suffix.
    flagged = {"kind": "antigravity", "launch_command": ["antigravity-acc", "--model", "gemini-4-neon-high", "--effort", "low"]}
    assert task_time_dimensions(flagged) == ("gemini-4-neon-high", "low")
    # Other harnesses keep their flag-driven effort untouched.
    codex = {"kind": "codex", "launch_command": ["codex", "-m", "gpt-6.1-terra", "-c", "model_reasoning_effort=low"]}
    assert task_time_dimensions(codex) == ("gpt-6.1-terra", "low")
    print(None)


def test_effort_metadata_flows_through_live_observation_and_publisher(tmp_path):
    state = tmp_path / "state"
    history = TaskTimeHistory(state)
    seed(history)
    seed(history, effort="low", rate=30)
    row = registry(tmp_path)
    row["launch_command"] = ["codex", "-m", "model", "-c", 'model_reasoning_effort="high"']
    path = Path(row["launch_env"]["ACC_WORKFLOW_FILE"])
    path.write_text("## Tasks\n| 1 | Write code | in_progress | |\n## Microsteps\n" +
        "".join(f"| {i} | Write code | Action {i} | {'complete' if i == 1 else 'pending'} | |\n" for i in range(1, 5)))
    snapshot = {"entries": [{"tmux_name": row["tmux_name"], "phase": "RUNNING", "run_active": True}]}
    attach_task_estimates(snapshot, [row], state_dir=state, now=NOW)
    assert snapshot["entries"][0]["task_time_estimate"]["remaining_seconds"] == 360
    row["launch_command"][-1] = 'model_reasoning_effort="low"'
    attach_task_estimates(snapshot, [row], state_dir=state, now=NOW+timedelta(milliseconds=200))
    assert snapshot["entries"][0]["task_time_estimate"]["remaining_seconds"] == 90


def test_backfill_enriches_old_samples_from_exact_turn_context(tmp_path):
    history = TaskTimeHistory(tmp_path / "state")
    rows = []
    for i in range(3):
        row = registry(tmp_path, f"history-{i}")
        row["runtime_session_id"] = f"exact-{i}"
        home = tmp_path / "codex"
        row["launch_env"]["CODEX_HOME"] = str(home)
        path = home / f"sessions/rollout-exact-{i}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        records = [{"type": "turn_context", "timestamp": NOW.isoformat(), "payload": {"model": "raw-model", "effort": "xhigh"}},
            {"type": "event_msg", "timestamp": NOW.isoformat(), "payload": {"type": "task_started"}},
            {"type": "event_msg", "timestamp": (NOW+timedelta(seconds=120)).isoformat(), "payload": {"type": "task_complete"}}]
        records.append({"type": "turn_context", "timestamp": (NOW+timedelta(hours=3)).isoformat(),
            "payload": {"model": "followup-model", "effort": "low"}})
        path.write_text("\n".join(json.dumps(r) for r in records))
        assert history.backfill([row]) == 1
        # Simulate an old import missing raw selectors without changing measurements.
        # The library has its own SQLite, so an open connection here would lose its locks.
        with closing(sqlite3.connect(history.path)) as db, db:
            db.execute("UPDATE samples SET model='spoken-name', effort=''")
        rows.append(row)
    assert history.backfill(rows) == 0
    result = history.estimate(progress(), kind="codex", model="raw-model", effort="xhigh")
    assert result["sample_count"] == 3
    assert result["remaining_seconds"] == 180
    assert history.backfill(rows) == 0
    assert history.estimate(progress(), kind="codex", model="raw-model", effort="xhigh")["remaining_seconds"] == 180


def test_changed_effort_discards_partial_training(tmp_path):
    history = TaskTimeHistory(tmp_path)
    history.observe("session", progress(0), working=True, now=NOW, model="model", effort="high", kind="codex")
    history.observe("session", progress(2), working=True, now=NOW+timedelta(seconds=20), model="model", effort="low", kind="codex")
    history.observe("session", progress(4), working=False, now=NOW+timedelta(seconds=40), model="model", effort="low", kind="codex")
    assert history.estimate(progress(), model="model", effort="low", kind="codex")["sample_count"] == 0

@pytest.mark.parametrize("done", [0, 2])
def test_effort_switch_cannot_relabel_prior_elapsed_time(tmp_path, done):
    history = TaskTimeHistory(tmp_path)
    history.observe("task", progress(0), working=True, now=NOW, run_started_at=NOW,
        kind="codex", model="model", effort="high")
    history.observe("task", progress(done), working=True, now=NOW+timedelta(seconds=20), run_started_at=NOW,
        kind="codex", model="model", effort="low")
    history.observe("task", progress(4), working=False, now=NOW+timedelta(seconds=40),
        kind="codex", model="model", effort="low")
    result = history.estimate(progress(), kind="codex", model="model", effort="low")
    assert result["status"] == "learning"
    assert result["sample_count"] == 0


def test_estimator_uses_no_network_or_ai_client(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Estimation must use local raw data only")
    monkeypatch.setattr("socket.socket", forbidden)
    monkeypatch.setattr("socket.create_connection", forbidden)
    history = TaskTimeHistory(tmp_path)
    seed(history)
    assert history.estimate(progress(), kind="codex", model="model", effort="high")["remaining_seconds"] == 360
    assert history.backfill([registry(tmp_path / "private")], interval_reader=lambda row: [(NOW, NOW+timedelta(seconds=120))]) == 1


def test_mixed_transcript_efforts_cannot_train_a_single_effort(tmp_path):
    """Reject mixed current-task effort evidence while preserving all seeded public cohorts.

    Parameters: tmp_path - isolated transcripts and public state fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from task_estimation_cases import expect_rejection
    row = registry(tmp_path)
    row["runtime_session_id"] = "mixed"
    home = tmp_path / "codex"
    row["launch_env"]["CODEX_HOME"] = str(home)
    path = home / "sessions/rollout-mixed.jsonl"
    path.parent.mkdir(parents=True)
    records = [{"type": "turn_context", "timestamp": (NOW+timedelta(seconds=i)).isoformat(),
        "payload": {"model": "model", "effort": effort}} for i, effort in enumerate(("high", "low"))]
    path.write_text("\n".join(json.dumps(r) for r in records))
    expect_rejection(tmp_path / "state", lambda history: history.backfill([row],
                     interval_reader=lambda entry: [(NOW, NOW+timedelta(seconds=120))]),
                     expected_error=None, rejected_result=0)
    print(None)


def test_publication_matches_last_registry_row_without_shifting_statuses(tmp_path):
    """Match duplicate session names in registry order while ignoring unrelated statuses.
    Parameters: tmp_path - isolated plan and history directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    row = registry(tmp_path)
    source = Path(row["launch_env"]["ACC_WORKFLOW_FILE"])
    source.write_text("## Tasks\n| 1 | Write code | in_progress | work |\n## Microsteps\n| 1 | Write code | Work | in_progress | |\n")
    stale = dict(row, project_path="relative")
    entries = [{"tmux_name": "unregistered"}, {"tmux_name": row["tmux_name"]}]
    snapshot = {"entries": entries}
    attach_task_estimates(snapshot, [stale, row], state_dir=tmp_path / "state", now=NOW)
    assert entries[0] == {"tmux_name": "unregistered"}
    assert entries[1]["task_time_estimate"]["status"] == "learning"
    assert snapshot["workflow_estimates"][str(source)] == entries[1]["task_time_estimate"]
    print(None)
