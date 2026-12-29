"""Public checks for subagent-aware workflow time estimation, observation and learning."""

from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

import pytest

from agent_task_estimation import TaskTimeHistory, attach_task_estimates
from agent_workflow_status import read_workflow_progress
from test_adaptive_task_estimation import seed
from test_stage_task_estimation import train_stages
from test_task_time_estimation import NOW, registry


def _cycle_rows(feature: str, stages: list[tuple[str, str, str]], offset: int = 0) -> str:
    """Format one feature's numbered workflow rows.

    Parameters: feature - repository/feature key; stages - (stage, action, status) triples;
        offset - preceding microstep count.
    Returns: Markdown table rows ending in a newline.
    """
    print(f"feature={feature} stages={len(stages)} offset={offset}")
    lines = [
        f"| {offset + idx} | Write code | {feature} | {stage} | {action} | {status} | - |"
        for idx, (stage, action, status) in enumerate(stages, 1)
    ]
    result = "\n".join(lines) + "\n"
    print(f"rows={len(lines)}")
    return result


def _standard_stages(active_index: int, *, resolver_status: str | None = None, prefix: str = "") -> list[tuple[str, str, str]]:
    """Build a 7-step feature cycle around one active stage index.

    Parameters: active_index - 0-based index of the in_progress stage (7 means all complete, -1 all pending);
        resolver_status - optional override for 3.6 Resolver status; prefix - optional action text prefix.
    Returns: ordered (stage, action, status) triples for 3.0 through 3.6.
    """
    print(f"active_index={active_index} resolver_status={resolver_status} prefix={prefix}")
    actions = [
        ("3.0", f"{prefix}Create worktree"),
        ("3.1", f"{prefix}Write tests"),
        ("3.2", f"{prefix}Implement feature"),
        ("3.3", f"{prefix}Run tests"),
        ("3.4", f"{prefix}Docs update"),
        ("3.5", f"{prefix}Commit feature"),
        ("3.6", f"Resolver for {prefix or 'feature'}"),
    ]
    result = []
    for index, (stage, action) in enumerate(actions):
        status = "complete" if index < active_index else "in_progress" if index == active_index else "pending"
        if index == 6 and resolver_status is not None:
            status = resolver_status
        result.append((stage, action, status))
    print(f"stages={len(result)}")
    return result


def _write_delegated_plan(
    tmp_path: Path,
    parent_features: list[tuple[str, list[tuple[str, str, str]]]],
    workers: dict[str, list[tuple[str, list[tuple[str, str, str]]]]],
    *,
    name: str = "session",
    closing_docs: str | None = None,
) -> Path:
    """Write a parent plan and sibling subagent plans on disk.

    Parameters: tmp_path - isolated root; parent_features - parent feature rows;
        workers - mapping of worker filename stem (e.g. 'S1-api') to feature rows;
        name - parent plan filename stem; closing_docs - optional standalone doc row status.
    Returns: absolute path to the parent workflow plan.
    """
    print(f"tmp_path={tmp_path} parent_features={len(parent_features)} workers={sorted(workers)} name={name} closing_docs={closing_docs}")
    plan = tmp_path / "project" / "tmp" / "workflow" / f"{name}.md"
    plan.parent.mkdir(parents=True, exist_ok=True)
    all_code_done = all(
        status in {"complete", "skipped"}
        for _, stages in parent_features
        for _, _, status in stages
    ) and all(
        status in {"complete", "skipped"}
        for feats in workers.values()
        for _, stages in feats
        for _, _, status in stages
    )
    tasks = [
        "| 1 | Investigate | complete | done |",
        "| 2 | Plan | complete | done |",
        f"| 3 | Write code | {'complete' if all_code_done else 'in_progress'} | work |",
    ]
    if closing_docs is not None:
        tasks.append(f"| 4 | Write documentation | {closing_docs} | docs |")
    rows = [
        "| 1 | Investigate | - | - | Inspect | complete | ok |",
        "| 2 | Plan | - | - | Scope | complete | ok |",
    ]
    offset = 2
    for feature, stages in parent_features:
        rows.append(_cycle_rows(feature, stages, offset).rstrip("\n"))
        offset += len(stages)
    if closing_docs is not None:
        rows.append(f"| {offset + 1} | Write documentation | - | - | Update README | {closing_docs} | - |")
    plan.write_text(
        "## Tasks\n| Order | Task | Status | Details |\n| --- | --- | --- | --- |\n"
        + "\n".join(tasks)
        + "\n\n## Microsteps\n| Step | Phase | Feature | Stage | Action | Status | Evidence |\n| --- | --- | --- | --- | --- | --- | --- |\n"
        + "\n".join(rows)
        + "\n",
        encoding="utf-8",
    )
    agents_dir = plan.with_suffix(".agents")
    if workers:
        agents_dir.mkdir(exist_ok=True)
        for worker_name, worker_features in workers.items():
            w_rows = []
            w_offset = 0
            for feature, stages in worker_features:
                w_rows.append(_cycle_rows(feature, stages, w_offset).rstrip("\n"))
                w_offset += len(stages)
            (agents_dir / f"{worker_name}.md").write_text(
                "## Microsteps\n| Step | Phase | Feature | Stage | Action | Status | Evidence |\n| --- | --- | --- | --- | --- | --- | --- |\n"
                + "\n".join(w_rows)
                + "\n",
                encoding="utf-8",
            )
    print(plan)
    return plan


def test_parallel_subagent_adaptive_makespan_and_feature_estimates(tmp_path):
    """Forecast parallel subagent makespan instead of summing workers sequentially in microsteps mode.

    Parameters: tmp_path - isolated timing store and workflow plans.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path / "state")
    seed(history, rate=60)
    # Two parallel subagents (S1, S2) each at 3.1 (5 worker steps left: 3.1..3.5) plus parent A1 Resolvers (3.6).
    plan = _write_delegated_plan(
        tmp_path,
        parent_features=[
            ("api/export", _standard_stages(-1)),
            ("web/export", _standard_stages(-1)),
        ],
        workers={
            "S1-api": [("api/export", _standard_stages(1, resolver_status="skipped"))],
            "S2-web": [("web/export", _standard_stages(1, resolver_status="skipped"))],
        },
    )
    progress = read_workflow_progress(plan)
    result = history.estimate(progress, project="/project", kind="codex", model="model", effort="high")
    # Parallel makespan: S1 and S2 run 5*60=300s in parallel, then A1 runs 2 Resolvers sequentially (2*60=120s) -> 420s.
    # Sequential sum would have been 12*60 = 720s.
    assert result["remaining_seconds"] == 420
    assert result["lower_seconds"] <= 420 <= result["upper_seconds"]
    # Each feature's own sequential remaining time is 5 worker steps + 1 resolver = 360s.
    assert result["feature_estimates"]["api/export"]["remaining_seconds"] == 360
    assert result["feature_estimates"]["web/export"]["remaining_seconds"] == 360
    print(None)


def test_parallel_subagent_staged_makespan_and_parent_overlap(tmp_path):
    """Schedule measured stage costs across parallel subagents, staggered Resolvers, and parent work.

    Parameters: tmp_path - isolated timing store and workflow plans.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path / "state")
    seed(history, rate=60)
    # Measured stage costs: 3.1=30s, 3.2=300s, 3.3(commit)=60s, Write documentation=30s.
    # Combined fallback cohort [60, 60, 60, 105, 105, 105] has median 82.5s for unmeasured stages (test/docs/resolver).
    train_stages(history)
    # Staggered subagents: S1 at 3.2 (300 + 82.5 + 82.5 + 60 = 525s worker, + 82.5s resolver),
    # S2 at 3.5 Commit (60s worker, + 82.5s resolver).
    # S2 finishes at t=60 -> A1 runs S2's Resolver during [60, 142.5] while S1 runs [0, 525].
    # S1 finishes at t=525 -> A1 runs S1's Resolver during [525, 607.5] -> ceil 608s (vs sequential 750s).
    staggered = _write_delegated_plan(
        tmp_path,
        name="staggered",
        parent_features=[
            ("api/one", _standard_stages(-1)),
            ("web/two", _standard_stages(-1)),
        ],
        workers={
            "S1-api": [("api/one", _standard_stages(2, resolver_status="skipped"))],
            "S2-web": [("web/two", _standard_stages(5, resolver_status="skipped"))],
        },
    )
    res_staggered = history.estimate(
        read_workflow_progress(staggered), project="/project", kind="codex", model="model", effort="high"
    )
    assert res_staggered["history_kind"] == "workflow stages"
    assert res_staggered["remaining_seconds"] == 608
    assert res_staggered["feature_estimates"]["api/one"]["remaining_seconds"] == 608
    assert res_staggered["feature_estimates"]["web/two"]["remaining_seconds"] == 143

    # Parent A1 doing its own feature concurrently while S1 and S2 run in parallel:
    # S1 (60s worker + 82.5s resolver), S2 (60s worker + 82.5s resolver),
    # A1 doing parent/own from 3.2 (300 + 82.5 + 82.5 + 60 + 82.5 = 607.5s).
    # S1 and S2 finish at t=60 while A1 works on parent/own (607.5s), then A1 runs 2 Resolvers (165s) -> 773s (vs 893s).
    with_parent = _write_delegated_plan(
        tmp_path,
        name="with-parent",
        parent_features=[
            ("api/one", _standard_stages(-1)),
            ("web/two", _standard_stages(-1)),
            ("parent/own", _standard_stages(2)),
        ],
        workers={
            "S1-api": [("api/one", _standard_stages(5, resolver_status="skipped"))],
            "S2-web": [("web/two", _standard_stages(5, resolver_status="skipped"))],
        },
    )
    res_parent = history.estimate(
        read_workflow_progress(with_parent), project="/project", kind="codex", model="model", effort="high"
    )
    assert res_parent["remaining_seconds"] == 773
    print(None)


def _observe_delegated(
    history: TaskTimeHistory, tmp_path: Path, session: str, seconds: int,
    parent_steps: tuple[int, int], worker_steps: tuple[int, int] | None, *, working: bool = True,
) -> dict:
    """Write a two-feature delegated plan state and record one live observation tick.

    Parameters: history - timing store; tmp_path - isolated workspace; session - session key;
        seconds - offset from NOW; parent_steps - (api/a, web/b) parent indices;
        worker_steps - optional (S1, S2) active indices; working - active run flag.
    Returns: the observed estimate payload.
    """
    print(f"session={session} seconds={seconds} parent_steps={parent_steps} worker_steps={worker_steps} working={working}")
    workers = {} if worker_steps is None else {
        "S1-api": [("api/a", _standard_stages(worker_steps[0], resolver_status="skipped", prefix="Worker1 "))],
        "S2-web": [("web/b", _standard_stages(worker_steps[1], resolver_status="skipped", prefix="Worker2 "))],
    }
    plan = _write_delegated_plan(
        tmp_path,
        parent_features=[
            ("api/a", _standard_stages(parent_steps[0], prefix="Parent ")),
            ("web/b", _standard_stages(parent_steps[1], prefix="Parent ")),
        ],
        workers=workers,
    )
    result = history.observe(
        session, read_workflow_progress(plan), working=working, now=NOW + timedelta(seconds=seconds),
        project="/project", kind="codex", model="model", effort="high", run_started_at=NOW,
    )
    print(f"remaining={result.get('remaining_seconds')}")
    return result


def test_parallel_live_observation_tracks_per_agent_steps_pace_and_learning(tmp_path):
    """Preserve per-agent elapsed timers, unbiased pace, and stage/sample learning across parallel subagents.

    Parameters: tmp_path - isolated timing database and plans.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    history = TaskTimeHistory(tmp_path / "state")
    seed(history, rate=60)
    session = "parallel-session"

    # Tick 0 (t=0): Parent plans two features (all pending).
    _observe_delegated(history, tmp_path, session, 0, (-1, -1), None)
    # Tick 1 (t=10): S1 and S2 start 3.0 with worker-specific wording; active clock must not wipe.
    t1 = _observe_delegated(history, tmp_path, session, 10, (-1, -1), (0, 0))
    assert t1["observed_active_seconds"] == 10
    # Tick 2 (t=40): S2 completes 3.0 -> 3.1 while S1 stays in 3.0 (30s elapsed, NOT reset).
    t2 = _observe_delegated(history, tmp_path, session, 40, (-1, -1), (0, 1))
    assert t2["feature_estimates"]["api/a"]["remaining_seconds"] < 420
    assert t2["feature_estimates"]["api/a"]["remaining_seconds"] <= 395
    # Tick 3 (t=100): Both complete one step at normal 60s/step speed; pace must not collapse to ~0.5.
    t3 = _observe_delegated(history, tmp_path, session, 100, (-1, -1), (1, 2))
    assert t3["pace_multiplier"] >= 0.85

    # Finish both subagents' remaining steps in parallel (60s/step), then parent Resolvers sequentially.
    t_now = 100
    for step_idx in range(2, 7):
        t_now += 60
        _observe_delegated(history, tmp_path, session, t_now, (-1, -1), (step_idx, min(step_idx + 1, 6)))
    for step_a, step_b, working in [(-1, 6, True), (6, 7, True), (7, 7, False)]:
        t_now += 60
        _observe_delegated(history, tmp_path, session, t_now, (step_a, step_b), (6, 6), working=working)

    # Stage samples learned from parallel run, and single-agent rates remain unpoisoned.
    single_plan = _write_delegated_plan(tmp_path, name="single-after", parent_features=[("solo/x", _standard_stages(0))], workers={})
    after = history.estimate(read_workflow_progress(single_plan), project="/project", kind="codex", model="model", effort="high")
    assert after["stage_sample_counts"].get("Write code/worktree", 0) >= 1
    assert after["stage_sample_counts"].get("Write code/resolver", 0) >= 1
    assert after["remaining_seconds"] >= 390
    print(None)


def test_publisher_active_subagents_estimates_parallel_features_without_double_counting(tmp_path):
    """Use runtime-reported active_subagents before worker plans appear, without double-counting explicit lanes.

    Parameters: tmp_path - isolated state and plan files.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    row = registry(tmp_path, key="antigravity-sub")
    row["kind"] = "antigravity"
    row["launch_env"]["ACC_MODEL_NAME"] = "gemini-4-neon-high"
    row["launch_command"] = ["antigravity", "--model", "gemini-4-neon-high"]
    state = tmp_path / "state"
    # Antigravity keeps the native slug as model and splits out the effort tier.
    hist = TaskTimeHistory(state)
    for idx in range(3):
        hist.record_completed(
            f"ag-{idx}", seconds=240, units=4, project=row["project_path"],
            kind="antigravity", model="gemini-4-neon-high", effort="high",
        )

    plan_path = Path(row["launch_env"]["ACC_WORKFLOW_FILE"])
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    # 3 pending features in parent plan (21 open steps = 1260s sequential).
    features_md = (
        _cycle_rows("repo/a", _standard_stages(0), 2)
        + _cycle_rows("repo/b", _standard_stages(-1), 9)
        + _cycle_rows("repo/c", _standard_stages(-1), 16)
    )
    plan_path.write_text(
        "## Tasks\n| Order | Task | Status | Details |\n| --- | --- | --- | --- |\n"
        "| 1 | Investigate | complete | ok |\n| 2 | Plan | complete | ok |\n| 3 | Write code | in_progress | work |\n\n"
        "## Microsteps\n| Step | Phase | Feature | Stage | Action | Status | Evidence |\n| --- | --- | --- | --- | --- | --- | --- |\n"
        "| 1 | Investigate | - | - | Inspect | complete | ok |\n"
        "| 2 | Plan | - | - | Scope | complete | ok |\n"
        + features_md,
        encoding="utf-8",
    )

    snap_seq = {"entries": [{"tmux_name": row["tmux_name"], "run_active": True, "task_started_at": NOW.isoformat(), "active_subagents": 0}]}
    attach_task_estimates(snap_seq, [row], state_dir=state, now=NOW)
    seq_remaining = snap_seq["entries"][0]["task_time_estimate"]["remaining_seconds"]
    assert seq_remaining == 21 * 60

    snap_par = {"entries": [{"tmux_name": row["tmux_name"], "run_active": True, "task_started_at": NOW.isoformat(), "active_subagents": 2}]}
    attach_task_estimates(snap_par, [row], state_dir=state, now=NOW + timedelta(seconds=2))
    par_remaining = snap_par["entries"][0]["task_time_estimate"]["remaining_seconds"]
    # With 2 runtime subagents taking repo/b and repo/c while A1 does repo/a + 2 Resolvers:
    # A1: (7*60 - 2s elapsed) + 2*60 = 538s; V1/V2: 6*60 = 360s -> makespan 538s (< 1260s)!
    assert par_remaining < seq_remaining
    assert par_remaining == 538

    # Once explicit S1 and S2 plans exist for repo/b and repo/c, active_subagents=2 must NOT double-count.
    agents_dir = plan_path.with_suffix(".agents")
    agents_dir.mkdir(exist_ok=True)
    (agents_dir / "S1-b.md").write_text(
        "## Microsteps\n| Step | Phase | Feature | Stage | Action | Status | Evidence |\n| --- | --- | --- | --- | --- | --- | --- |\n"
        + _cycle_rows("repo/b", _standard_stages(0, resolver_status="skipped")),
        encoding="utf-8",
    )
    (agents_dir / "S2-c.md").write_text(
        "## Microsteps\n| Step | Phase | Feature | Stage | Action | Status | Evidence |\n| --- | --- | --- | --- | --- | --- | --- |\n"
        + _cycle_rows("repo/c", _standard_stages(0, resolver_status="skipped")),
        encoding="utf-8",
    )
    snap_explicit_0 = {"entries": [{"tmux_name": row["tmux_name"], "run_active": True, "task_started_at": NOW.isoformat(), "active_subagents": 0}]}
    snap_explicit_2 = {"entries": [{"tmux_name": row["tmux_name"], "run_active": True, "task_started_at": NOW.isoformat(), "active_subagents": 2}]}
    attach_task_estimates(snap_explicit_0, [row], state_dir=state, now=NOW + timedelta(seconds=4))
    attach_task_estimates(snap_explicit_2, [row], state_dir=state, now=NOW + timedelta(seconds=6))
    rem_0 = snap_explicit_0["entries"][0]["task_time_estimate"]["remaining_seconds"]
    rem_2 = snap_explicit_2["entries"][0]["task_time_estimate"]["remaining_seconds"]
    assert abs(rem_0 - rem_2) <= 4

    # Single-feature plan with runtime subagents (e.g. read-only helpers) must NOT fabricate parallel speedup.
    solo_row = registry(tmp_path, key="antigravity-solo")
    solo_row["kind"] = "antigravity"
    solo_row["launch_env"]["ACC_MODEL_NAME"] = "gemini-4-neon-high"
    solo_path = Path(solo_row["launch_env"]["ACC_WORKFLOW_FILE"])
    solo_path.write_text(
        "## Tasks\n| Order | Task | Status | Details |\n| --- | --- | --- | --- |\n"
        "| 1 | Investigate | complete | ok |\n| 2 | Plan | complete | ok |\n| 3 | Write code | in_progress | work |\n\n"
        "## Microsteps\n| Step | Phase | Feature | Stage | Action | Status | Evidence |\n| --- | --- | --- | --- | --- | --- | --- |\n"
        "| 1 | Investigate | - | - | Inspect | complete | ok |\n"
        "| 2 | Plan | - | - | Scope | complete | ok |\n"
        + _cycle_rows("solo/one", _standard_stages(0), 2),
        encoding="utf-8",
    )
    snap_solo = {"entries": [{"tmux_name": solo_row["tmux_name"], "run_active": True, "task_started_at": NOW.isoformat(), "active_subagents": 2}]}
    attach_task_estimates(snap_solo, [solo_row], state_dir=state, now=NOW + timedelta(seconds=8))
    assert snap_solo["entries"][0]["task_time_estimate"]["remaining_seconds"] == 7 * 60
    print(None)


def test_backfill_skips_parallel_subagent_plans_to_protect_single_agent_rates(tmp_path):
    """Do not import parent wall-clock intervals divided by combined subagent microsteps into single-agent samples.

    Parameters: tmp_path - isolated state and finished delegated plan.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    row = registry(tmp_path, key="delegated-done")
    plan_path = Path(row["launch_env"]["ACC_WORKFLOW_FILE"])
    written = _write_delegated_plan(
        tmp_path,
        name="delegated-done",
        parent_features=[
            ("api/a", _standard_stages(7)),
            ("web/b", _standard_stages(7)),
        ],
        workers={
            "S1-api": [("api/a", _standard_stages(6, resolver_status="skipped"))],
            "S2-web": [("web/b", _standard_stages(6, resolver_status="skipped"))],
        },
    )
    # Point registry at the completed delegated plan with valid mtime.
    finished = NOW + timedelta(minutes=10)
    os.utime(written, (finished.timestamp(), finished.timestamp()))
    row["launch_env"]["ACC_WORKFLOW_FILE"] = str(written)
    history = TaskTimeHistory(tmp_path / "state")
    imported = history.backfill([row], interval_reader=lambda _: [(NOW, finished)])
    assert imported == 0
    print(None)
