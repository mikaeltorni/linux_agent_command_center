"""Select measured workflow timing evidence without mixing model or effort histories."""

from datetime import datetime
import math
from statistics import median
import sys

MIN_SAMPLES = 3


def _matching_cohort(rows: list, project: str, kind: str, model: str,
                     effort: str, independent_key: str | None = None) -> tuple[str, list]:
    """Choose a sufficient project cohort without borrowing known selectors.

    Parameters: rows - measured records; project - project identity; kind - harness;
        model - model identity; effort - normalized reasoning effort;
        independent_key - task key for counting independent records, or None.
    Returns: the matching basis and eligible records.
    """
    print(f"rows=<timing records> project={project} kind={kind} model={model} effort={effort} independent_key={independent_key}")
    eligible = [r for r in rows if r['effort'] == effort
                and (not model or r['model'] == model) and (not kind or r['kind'] == kind)]
    local = [r for r in eligible if r['project'] == project]
    suffix = '/effort' if effort else ''
    local_count = len({r[independent_key] for r in local}) if independent_key else len(local)
    result = (('project/model' + suffix, local) if local_count >= MIN_SAMPLES else
              ('model' + suffix if model else 'harness' if kind else 'all tasks', eligible))
    print(f"basis={result[0]} cohort=<timing records> count={len(result[1])}")
    return result


def task_rates(rows, total, project, kind, model, effort):
    """Prefer completed action rates, then independently calibrated whole-task totals.

    Parameters: rows - completed samples; total - plan size; project - project path;
        kind - harness; model - raw model; effort - reasoning level.
    Returns: rates, basis, history kind and independent sample count.
    """
    print(f"rows=<timing records> total={total} project={project} kind={kind} model={model} effort={effort}",
          file=sys.stderr)
    partial_count = 0
    for per_task in (False, True):
        basis, cohort = _matching_cohort([r for r in rows if bool(r['per_task']) == per_task],
                                         project, kind, model, effort)
        partial_count = max(partial_count, len(cohort))
        if len(cohort) >= MIN_SAMPLES:
            rates = [r['seconds'] / (total if per_task else r['units']) for r in cohort]
            result = rates, basis, 'task totals' if per_task else 'microsteps', len(cohort)
            break
    else:
        result = [], '', '', partial_count
    print(result, file=sys.stderr)
    return result


def stage_profiles(rows, owners, project, kind, model, effort):
    """Group verified actions by owner and independent task for stage and fallback rates.

    Parameters: rows - verified stage samples; owners - current plan owners; project - project path;
        kind - harness; model - raw model; effort - reasoning level.
    Returns: measured profiles, counts and one representative action rate per observed task.
    """
    print(f"rows=<timing records> owners={owners} project={project} kind={kind} model={model} effort={effort}",
          file=sys.stderr)
    profiles, counts, by_task = {}, {}, {}
    for owner in owners:
        _, cohort = _matching_cohort([row for row in rows if row['owner'] == owner],
                                     project, kind, model, effort, independent_key='task_key')
        tasks = {}
        for row in cohort:
            tasks.setdefault(row['task_key'], []).append(row['seconds'])
        if tasks:
            counts[owner] = len(tasks)
        if len(tasks) >= MIN_SAMPLES:
            profiles[owner] = [median(values) for values in tasks.values()]
        for key, values in tasks.items():
            by_task.setdefault(key, []).append(median(values))
    result = profiles, counts, [median(values) for values in by_task.values()]
    print(result, file=sys.stderr)
    return result


def live_rate(active, spent, completed):
    """Require a measured completed span before extrapolating live throughput.

    Parameters: active - observed active seconds or None; spent - current action seconds;
        completed - actions completed during this observation span.
    Returns: measured seconds per completed action or None without positive evidence.
    """
    print(f"active={active} spent={spent} completed={completed}", file=sys.stderr)
    result = None
    if completed > 0 and active is not None and math.isfinite(active) and active > spent:
        result = (active - spent) / completed
    print(result, file=sys.stderr)
    return result


def measured_seconds(intervals, started: datetime, cutoff: datetime) -> float:
    """Clip confirmed active intervals to this request and merge overlapping evidence.

    Parameters: intervals - native UTC start/end pairs; started - request boundary;
        cutoff - last plan edit.
    Returns: non-overlapping active seconds in the workflow window.
    """
    print(f"intervals={intervals} started={started} cutoff={cutoff}", file=sys.stderr)
    seconds = 0.0
    cursor = started
    for start, end in sorted(intervals):
        start, end = max(start, cursor), min(end, cutoff)
        if end > start:
            seconds += (end - start).total_seconds()
            cursor = end
    print(seconds, file=sys.stderr)
    return seconds
