"""scripts/agent_workflow_status.py — subagent plan slice.
"""
from __future__ import annotations

import stat
from dataclasses import replace
from pathlib import Path




def workflow_agent_plans(plan: Path, since_ns: int = 0) -> tuple[Path, ...]:
    """List the plans subagents maintain beside one parent plan or its archive.

    Parameters: plan - parent Markdown plan; since_ns - earliest worker update, zero for all reports.
    Returns: regular Markdown files in name order, empty when nothing was delegated.
    """
    print(f'plan={plan} since_ns={since_ns}')
    paths = []
    for path in sorted(plan.with_suffix('.agents').glob('*.md')):
        try:
            info = path.lstat()
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode) and info.st_mtime_ns >= since_ns:
            paths.append(path)
    result = tuple(paths)
    print(result)
    return result


def _agent_cycle_steps(path: Path) -> tuple[WorkflowMicrostep, ...]:
    """Read the feature cycles from one subagent plan.

    Parameters: path - subagent Markdown plan.
    Returns: its numbered code and documentation rows, empty when the file is unreadable or oversized.
    """
    print(f'path={path}')
    result = ()
    try:
        if path.stat().st_size <= PLAN_SIZE_LIMIT:
            progress = _parse_workflow_content(path.read_text(encoding='utf-8'))
            result = tuple(s for s in progress.microsteps if s.phase in CYCLE_PHASES and is_code_stage(s.stage))
    except (OSError, UnicodeError):
        pass
    print(result)
    return result


def _worker_names(paths: tuple[Path, ...]) -> list[str]:
    """Keep assigned S-numbers and fill gaps for legacy subagent files in filename order.

    Parameters: paths - sorted subagent plan paths.
    Returns: one stable worker display ID per file.
    """
    print(f'paths={len(paths)}')
    used: set[int] = set()
    assigned: list[int | None] = []
    for path in paths:
        stem = path.stem.split('-', 1)[0]
        number: int | None = None
        if stem.startswith('S') and stem[1:].isdigit():
            parsed = int(stem[1:])
            if parsed > 0 and parsed not in used:
                used.add(parsed)
                number = parsed
        assigned.append(number)
    next_free = 1
    result: list[str] = []
    for number in assigned:
        if number is None:
            while next_free in used:
                next_free += 1
            number = next_free
            used.add(number)
        result.append(f'S{number}')
    print(result)
    return result


def merge_agent_plans(plan: Path, progress: WorkflowProgress, since_ns: int = 0) -> WorkflowProgress:
    """Show each subagent's current steps as part of the parent's plan.

    A subagent's rows replace parent rows for the same Feature because the
    subagent reports them first, even when the parent filed them under another
    phase. When the parent starts integration, its rows own subsequent retries.

    Parameters: plan - parent Markdown plan; progress - its parsed rows; since_ns - start of the retained plan.
    Returns: parent progress with the subagent cycles and agent owners added.
    """
    print(f'plan=<path> progress=<private workflow> since_ns={since_ns}')
    paths = workflow_agent_plans(plan, since_ns)
    delegated = [replace(step, owner=worker)
                 for path, worker in zip(paths, _worker_names(paths))
                 for step in _agent_cycle_steps(path)]
    result = progress
    if delegated:
        positions = {s.feature: i for i, s in enumerate(progress.microsteps) if is_resolver_step(s)}
        integrating = {s.feature for s in progress.microsteps if s.status != 'pending' and is_resolver_step(s)}
        delegated = [replace(s, status='pending', owner='A1')
                     if s.feature in positions and s.status in {'skipped', 'pending'} and is_resolver_step(s) else s
                     for s in delegated if s.feature not in integrating]
        features = {step.feature for step in delegated}
        own = [s for s in progress.microsteps if s.feature not in features]
        first = max((s.step for s in own), default=0) + 1
        running = {s.phase for s in delegated if s.status == 'in_progress'}
        measured = {s.phase for s in delegated if s.status == 'complete'}
        # Reconcile a skipped parent phase against the enabled work after merging.
        tasks = tuple(
            (name, 'in_progress' if name in running else
             'pending' if status == 'skipped' and name in measured else status)
            for name, status in progress.tasks
        )
        own.extend(replace(step, step=number) for number, step in enumerate(delegated, first))
        if positions:
            order = {s.step: i for i, s in enumerate(progress.microsteps)}
            own.sort(key=lambda s: positions.get(s.feature, order.get(s.step, len(order))))
        result = replace(progress, tasks=tasks, microsteps=tuple(own))
    print("result=<private workflow>")
    return result


def archive_agent_plans(plan: Path, archive: Path) -> None:
    """Move finished subagent plans beside the archived parent plan.

    Unfinished plans stay in place because their subagents may still be
    running and writing to them after the user sends a new prompt.

    Parameters: plan - active parent plan path; archive - its new archive path.
    Returns: None.
    """
    print(f'plan={plan} archive={archive}')
    target = archive.with_suffix('.agents')
    for path in workflow_agent_plans(plan):
        if any(step.status in {'pending', 'in_progress'} for step in _agent_cycle_steps(path)):
            continue
        target.mkdir(mode=0o700, exist_ok=True)
        path.rename(target / path.name)
    print(None)
