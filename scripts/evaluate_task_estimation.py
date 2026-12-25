"""Read-only accuracy evaluation for ACC's recorded task-time forecasts.

Reads TaskTimeHistory's local SQLite store without writing to it. The report
compares each displayed forecast with the measured remaining active work and
replays the stage targets recorded in ``stage_samples`` under both the upper
quartile and the typical median statistic.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from statistics import median, quantiles
from typing import Any

from agent_task_estimation import HISTORY_FILENAME

MIN_SAMPLES = 3  # Independent tasks the estimator needs, as in src/task_time/mod.rs.

MINUTE_SECONDS = 60.0


def default_state_dir() -> Path:
    """Resolve ACC's local tracker state directory.

    Parameters: none.
    Returns: ACC_TRACKER_STATE_DIR or the default state path.
    """
    print("parameters=none", file=sys.stderr)
    configured = os.environ.get("ACC_TRACKER_STATE_DIR")
    result = Path(configured) if configured else Path.home() / ".local" / "state" / "codex-agent-tracker"
    print(result, file=sys.stderr)
    return result


def _rows(path: Path, query: str) -> list[dict[str, Any]]:
    """Run one read-only query without creating or modifying the history file.

    Parameters: path - SQLite history file; query - SELECT statement to execute.
    Returns: matching rows as dictionaries, or an empty list without a readable history.
    """
    print(f"path={path} query={query}", file=sys.stderr)
    result: list[dict[str, Any]] = []
    if path.is_file():
        try:
            with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as db:
                db.row_factory = sqlite3.Row
                result = [dict(row) for row in db.execute(query)]
        except sqlite3.Error:
            result = []
    print(f"rows={len(result)}", file=sys.stderr)
    return result


def load_forecast_outcomes(path: Path) -> list[dict[str, Any]]:
    """Load stored display forecasts that also carry a measured outcome.

    Parameters: path - SQLite history file.
    Returns: forecast outcome rows ordered by task and completed-action count.
    """
    print(f"path={path}", file=sys.stderr)
    query = (
        "SELECT task_key, done, bucket, history_kind, project, kind, model, effort, "
        "predicted_seconds, actual_seconds, raw_seconds, total_steps FROM forecasts "
        "WHERE predicted_seconds IS NOT NULL AND actual_seconds IS NOT NULL "
        "ORDER BY task_key, done, recorded_at"
    )
    result = _rows(path, query)
    print(f"rows={len(result)}", file=sys.stderr)
    return result


def load_stage_samples(path: Path) -> list[dict[str, Any]]:
    """Load verified per-action stage durations from completed workflows.

    Parameters: path - SQLite history file.
    Returns: verified stage rows ordered by task and action index.
    """
    print(f"path={path}", file=sys.stderr)
    result = _rows(
        path,
        "SELECT task_key, action_index, owner, seconds FROM stage_samples "
        "WHERE verified=1 ORDER BY task_key, action_index",
    )
    print(f"rows={len(result)}", file=sys.stderr)
    return result


def _point_metrics(points: list[dict[str, float]]) -> dict[str, Any]:
    """Summarize predicted versus measured remaining active seconds.

    Parameters: points - mappings with positive ``predicted`` and ``actual`` seconds.
    Returns: counts, median ratio, relative and absolute error, and tolerance shares.
    """
    print(f"points={len(points)}", file=sys.stderr)
    if not points:
        result: dict[str, Any] = {
            "points": 0,
            "median_predicted_actual_ratio": None,
            "median_relative_error": None,
            "median_absolute_error_seconds": None,
            "overestimated_share": None,
            "within_two_minutes_share": None,
            "within_five_minutes_share": None,
        }
        print(result, file=sys.stderr)
        return result
    errors = [abs(point["actual"] - point["predicted"]) for point in points]
    result = {
        "points": len(points),
        "median_predicted_actual_ratio": median(point["predicted"] / point["actual"] for point in points),
        "median_relative_error": median(error / point["actual"] for error, point in zip(errors, points)),
        "median_absolute_error_seconds": median(errors),
        "overestimated_share": sum(point["predicted"] > point["actual"] for point in points) / len(points),
        "within_two_minutes_share": sum(error <= 2 * MINUTE_SECONDS for error in errors) / len(points),
        "within_five_minutes_share": sum(error <= 5 * MINUTE_SECONDS for error in errors) / len(points),
    }
    print(result, file=sys.stderr)
    return result


def _group_metrics(points: list[dict[str, Any]], field: str) -> dict[str, dict[str, Any]]:
    """Summarize points per categorical field value.

    Parameters: points - usable forecast points; field - key to split cohorts by.
    Returns: mapping from sorted field value to point metrics.
    """
    print(f"points={len(points)} field={field}", file=sys.stderr)
    groups: dict[str, list[dict[str, float]]] = {}
    for point in points:
        groups.setdefault(str(point[field]), []).append(point)
    result = {key: _point_metrics(value) for key, value in sorted(groups.items())}
    print(result, file=sys.stderr)
    return result


def summarize_outcomes(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Group forecast outcomes into overall, per-model, per-bucket and first-forecast cohorts.

    Parameters: rows - output of load_forecast_outcomes.
    Returns: cohort counts and point metrics; the first forecast is the lowest
        completed-action row per task.
    """
    print(f"rows={len(rows)}", file=sys.stderr)
    zero_actual = zero_prediction = 0
    usable: list[dict[str, Any]] = []
    for row in rows:
        predicted = float(row["predicted_seconds"] or 0.0)
        actual = float(row["actual_seconds"] or 0.0)
        if actual <= 0:
            zero_actual += 1
            continue
        if predicted <= 0:
            zero_prediction += 1
            continue
        usable.append({
            "task_key": row["task_key"], "done": int(row["done"] or 0),
            "bucket": row["bucket"] or "unknown",
            "history_kind": row["history_kind"] or "unknown",
            "predicted": predicted, "actual": actual,
        })
    first: dict[str, dict[str, Any]] = {}
    for point in usable:
        current = first.get(point["task_key"])
        if current is None or point["done"] < current["done"]:
            first[point["task_key"]] = point
    result = {
        "rows": len(rows),
        "usable_rows": len(usable),
        "zero_actual_rows": zero_actual,
        "zero_prediction_rows": zero_prediction,
        "tasks": len(first),
        "overall": _point_metrics(usable),
        "first_forecast": _point_metrics(list(first.values())),
        "by_history_kind": _group_metrics(usable, "history_kind"),
        "by_bucket": _group_metrics(usable, "bucket"),
    }
    print(f"tasks={result['tasks']}", file=sys.stderr)
    return result


def _owner_task_medians(rows: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Compute each owner's median duration within every completed task.

    Parameters: rows - verified stage samples.
    Returns: mapping from owner to task identity to median stage seconds.
    """
    print(f"rows={len(rows)}", file=sys.stderr)
    grouped: dict[str, dict[str, list[float]]] = {}
    for row in rows:
        grouped.setdefault(row["owner"], {}).setdefault(row["task_key"], []).append(float(row["seconds"]))
    result = {owner: {task: median(values) for task, values in tasks.items()}
              for owner, tasks in grouped.items()}
    print(f"owners={len(result)}", file=sys.stderr)
    return result


def _stage_statistics(values: list[float]) -> tuple[float, float]:
    """Return the typical median and upper-quartile cost for one owner's task votes.

    Parameters: values - one median duration per independently completed task.
    Returns: typical median seconds and upper-quartile seconds; both use the single
        value when only one task exists.
    """
    print(f"values={values}", file=sys.stderr)
    result = (median(values), quantiles(values, n=4, method="inclusive")[2] if len(values) > 1 else values[0])
    print(result, file=sys.stderr)
    return result


def replay_stage_targets(path: Path) -> dict[str, Any]:
    """Replay stage-target statistics on verified tasks with leave-one-out owner profiles.

    Parameters: path - SQLite history file.
    Returns: cohort counts and point metrics for upper-quartile and typical median
        targets; owners with fewer than MIN_SAMPLES other tasks use the global
        median stage duration as fallback.
    """
    print(f"path={path}", file=sys.stderr)
    rows = load_stage_samples(path)
    owner_tasks = _owner_task_medians(rows)
    fallback = median([float(row["seconds"]) for row in rows]) if rows else 0.0
    by_task: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_task.setdefault(row["task_key"], []).append(row)
    points: dict[str, list[dict[str, float]]] = {"upper_quartile": [], "typical_median": []}
    for task, actions in sorted(by_task.items()):
        actions.sort(key=lambda row: row["action_index"])
        leave_out: dict[str, tuple[float, float]] = {}
        for owner, tasks in owner_tasks.items():
            values = [value for other, value in tasks.items() if other != task]
            if len(values) >= MIN_SAMPLES:
                leave_out[owner] = _stage_statistics(values)
        for index in range(len(actions)):
            actual = sum(float(action["seconds"]) for action in actions[index:])
            if actual <= 0:
                continue
            for name, position in (("upper_quartile", 1), ("typical_median", 0)):
                predicted = sum(
                    leave_out[action["owner"]][position] if action["owner"] in leave_out else fallback
                    for action in actions[index:]
                )
                if predicted > 0:
                    points[name].append({"predicted": predicted, "actual": actual})
    result = {
        "tasks": len(by_task),
        "progress_points": len(points["typical_median"]),
        "upper_quartile": _point_metrics(points["upper_quartile"]),
        "typical_median": _point_metrics(points["typical_median"]),
    }
    print(result, file=sys.stderr)
    return result


def _format_metrics(label: str, metrics: dict[str, Any]) -> list[str]:
    """Render one cohort's metrics as report lines.

    Parameters: label - cohort heading; metrics - output of _point_metrics.
    Returns: report lines for the cohort.
    """
    print(f"label={label} metrics={metrics}", file=sys.stderr)
    if not metrics["points"]:
        result = [f"{label}: no completed forecasts"]
        print(result, file=sys.stderr)
        return result
    result = [
        f"{label}: n={metrics['points']} median predicted/actual={metrics['median_predicted_actual_ratio']:.2f} "
        f"median relative error={metrics['median_relative_error'] * 100:.0f}% "
        f"median abs error={metrics['median_absolute_error_seconds'] / MINUTE_SECONDS:.1f}m "
        f"overestimated={metrics['overestimated_share'] * 100:.0f}% "
        f"within 2m={metrics['within_two_minutes_share'] * 100:.0f}% "
        f"within 5m={metrics['within_five_minutes_share'] * 100:.0f}%"
    ]
    print(result, file=sys.stderr)
    return result


def format_report(summary: dict[str, Any], replay: dict[str, Any], state_dir: Path) -> str:
    """Render the accuracy evaluation as human-readable text.

    Parameters: summary - output of summarize_outcomes; replay - output of replay_stage_targets;
        state_dir - evaluated state directory.
    Returns: complete report text ending with a newline.
    """
    print(f"summary={object.__repr__(summary)} replay={object.__repr__(replay)} state_dir={state_dir}", file=sys.stderr)
    lines = [
        f"Task estimate accuracy for {state_dir}",
        f"forecast rows={summary['rows']} usable={summary['usable_rows']} tasks={summary['tasks']} "
        f"zero actual={summary['zero_actual_rows']} zero prediction={summary['zero_prediction_rows']}",
    ]
    lines += _format_metrics("all forecasts", summary["overall"])
    lines += _format_metrics("first forecast per task", summary["first_forecast"])
    for name, cohort in summary["by_history_kind"].items():
        lines += _format_metrics(f"model {name}", cohort)
    for name, cohort in summary["by_bucket"].items():
        lines += _format_metrics(f"bucket {name}", cohort)
    lines.append(f"stage replay tasks={replay['tasks']} progress points={replay['progress_points']}")
    lines += _format_metrics("upper quartile targets", replay["upper_quartile"])
    lines += _format_metrics("typical median targets", replay["typical_median"])
    result = "\n".join(lines) + "\n"
    print(result, file=sys.stderr)
    return result


def main(argv: list[str] | None = None) -> int:
    """Evaluate recorded forecast accuracy read-only and print the report.

    Parameters: argv - command-line arguments, or None for sys.argv[1:].
    Returns: process exit status, zero after a completed read-only evaluation.
    """
    print(f"argv={argv}", file=sys.stderr)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", help="ACC state directory containing task_time_history.sqlite3")
    parser.add_argument("--json", action="store_true", help="print the evaluation as JSON")
    args = parser.parse_args(argv)
    state_dir = Path(args.state_dir).expanduser() if args.state_dir else default_state_dir()
    path = state_dir / HISTORY_FILENAME
    summary = summarize_outcomes(load_forecast_outcomes(path))
    replay = replay_stage_targets(path)
    if args.json:
        payload = {"state_dir": str(state_dir), "forecasts": summary, "stage_replay": replay}
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(format_report(summary, replay, state_dir))
    print(0, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
