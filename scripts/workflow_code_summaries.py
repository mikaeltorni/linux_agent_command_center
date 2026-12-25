"""Read feature descriptions asynchronously through the shared goal summarizer."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from agent_workflow_status import (
    WorkflowProgress, _plan_path, is_code_stage, read_workflow_progress, workflow_code_cycles,
    workflow_code_roles, workflow_cycle_steps, workflow_feature_numbers, workflow_phase_order,
)
from openrouter_key import openrouter_subprocess_env


def completed_preview_lines(completed: list[tuple[int, str]], features: set[str], limit: int) -> list[str]:
    """Preview recent completions, giving requested features slots before README actions.

    Parameters: completed - plan positions and labels; features - labels of requested features;
        limit - maximum distinct labels to show.
    Returns: labels in plan order with repeat counts and any omitted total.
    """
    print(f'completed={completed} features={features} limit={limit}')
    history = [line for _, line in reversed(sorted(completed, key=lambda entry: entry[0]))]
    counts = Counter(history)
    distinct = list(dict.fromkeys(history))
    kept = set(sorted(distinct, key=lambda line: line not in features)[:limit])
    result = [f'{line} ×{counts[line]}' if counts[line] > 1 else line
              for line in reversed(distinct) if line in kept]
    earlier = len(completed) - sum(counts[line] for line in kept)
    if earlier:
        result.append(f'… {earlier} earlier completions')
    print(f"count={len(result)}")
    return result


def documentation_preview_rows(progress: WorkflowProgress) -> list[tuple[int, str, str, bool]]:
    """List documentation work once per feature, then the closing README actions.

    Parameters: progress - measured phases and rows.
    Returns: plan position, label, status and whether the row is a requested feature;
        empty when documentation is skipped.
    """
    print(f'steps={len(progress.microsteps)}')
    result = []
    if dict(progress.tasks).get('Write documentation') != 'skipped':
        positions = {step.step: index for index, step in enumerate(progress.microsteps, start=1)}
        cycles = workflow_cycle_steps(progress.microsteps, 'Write documentation')
        for feature in dict.fromkeys(step.feature for step in cycles):
            steps = [step for step in cycles if step.feature == feature]
            writing = next((step for step in reversed(steps) if step.stage == '3.2'), steps[0])
            statuses = {step.status for step in steps} - {'skipped'}
            status = ('skipped' if not statuses else 'in_progress' if 'in_progress' in statuses
                      else 'complete' if statuses == {'complete'} else 'pending')
            result.append((positions[writing.step], writing.action, status, True))
        plain = [step for step in progress.microsteps
                 if step.phase == 'Write documentation' and not is_code_stage(step.stage)]
        if cycles or len(plain) > 1:
            result.extend((positions[step.step], step.action, step.status, False) for step in plain)
    print(f"count={len(result)}")
    return result


def summarize_code_action(action: str, project: str) -> str:
    """Ask the goal-summary owner for one short code-action description when OpenRouter is configured.

    Parameters: action - code row's description; project - launch project directory.
    Returns: a short label, or an empty string if generation is unavailable or OpenRouter is unconfigured.
    """
    print(f'action={action} project={project}')
    disabled = os.environ.get('ACC_USE_EXTERNAL_KITTY_DESCRIPTION', '1').strip().lower()
    command = shutil.which('kitty-terminal-description')
    label = ''
    if command and disabled not in {'0', 'false', 'no', 'off'}:
        configured, child_env = openrouter_subprocess_env()
        if configured:
            try:
                response = subprocess.run(
                    [command, 'describe', '--prompt', action, '--project-path', project, '--json'],
                    capture_output=True, text=True, check=False, timeout=15, env=child_env,
                )
                payload = json.loads(response.stdout) if response.returncode == 0 else {}
                if isinstance(payload, dict) and payload.get('status') == 'ok' and isinstance(payload.get('label'), str):
                    label = ' '.join(''.join(c for c in payload['label'] if c.isprintable()).split())[:64]
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
    print(label)
    return label


def _complete_cycle(cycle) -> bool:
    """Check that a cycle has every step up to its commit.

    Parameters: cycle - one feature's code rows from one pass, in plan order.
    Returns: whether the steps after an optional 3.0 worktree run 3.1 to 3.3, or to 3.4 plus three per repair.
    """
    print(f'cycle={cycle}')
    stages = [s.stage for s in cycle if s.stage != '3.0']
    total = len(stages)
    result = (stages == [f'3.{number}' for number in range(1, total + 1)]
              and (total == 3 or (total > 3 and total % 3 == 1)))
    print(result)
    return result


def _ready_code_rows(progress) -> tuple[dict, ...]:
    """Validate authored plan readiness and classify its distinct code features.

    Parameters: progress - parsed workflow phases and actions.
    Returns: numbered code rows, or no rows until the plan is fully authored.
    """
    print(f'steps={len(progress.microsteps)}')
    tasks = dict(progress.tasks)
    phases = workflow_phase_order(progress.tasks)
    if (progress.awaiting_update or tuple(tasks) != phases
            or tasks.get('Plan') != 'complete' or tasks.get('Write code') == 'skipped'):
        print(())
        return ()
    cycles = [s for s in progress.microsteps if s.phase == 'Write code' and is_code_stage(s.stage)]
    numbers = workflow_feature_numbers(cycles, phases)
    roles = workflow_code_roles(cycles)
    rows = []
    for feature, number in numbers.items():
        repeated = workflow_code_cycles([s for s in cycles if s.feature == feature])
        if not all(_complete_cycle(cycle) for cycle in repeated):
            print(())
            return ()
        # Focused followups keep their feature identity and replace its description.
        work = [s for s in repeated[-1] if roles[s.step] in {'code', 'test', 'debug'}]
        if work[0].status == 'skipped':
            continue
        # The feature stays open until its last test run or repair is finished.
        status = next((s.status for s in work if s.status not in {'complete', 'skipped'}), 'complete')
        rows.append({'number': f'{number}.2', 'feature': feature, 'status': status,
                     'action': ' '.join(work[0].action.split())})
    result = tuple(rows)
    print(f"count={len(result)}")
    return result


class WorkflowCodeSummaries:
    """Share durable LLM claims while keeping network work off the X11 loop."""

    def __init__(self, *, executor=None, cache_path: Path | None = None):
        """Create an asynchronous reader with an optional isolated cache.

        Parameters: self - reader; executor - task runner or None for background work;
            cache_path - SQLite cache override or None for tracker state storage.
        Returns: None.
        """
        print(f'self={object.__repr__(self)} executor={executor} cache_path={cache_path}')
        self.executor = executor or ThreadPoolExecutor(max_workers=2, thread_name_prefix='workflow-summary')
        self.cache_path = cache_path
        self.pending = {}
        print(None)

    def _generate_cached(self, cache: Path, key: tuple, action: str, project: str) -> str | None:
        """Claim one text revision before requesting its summary and store the result.

        Parameters: self - reader; cache - SQLite file; key - plan/feature/text identity;
            action - normalized code description; project - launch directory.
        Returns: stored label, empty failed result, or None while another worker owns the claim.
        """
        print(f'self={object.__repr__(self)} cache={cache} key={key} action={action} project={project}')
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(cache, timeout=1)) as db:
                db.execute('CREATE TABLE IF NOT EXISTS summaries ('
                           'plan TEXT, feature TEXT, revision TEXT, summary TEXT, '
                           'PRIMARY KEY(plan, feature, revision))')
                with db:
                    claimed = db.execute('INSERT OR IGNORE INTO summaries VALUES (?, ?, ?, NULL)', key).rowcount
                if not claimed:
                    result = db.execute('SELECT summary FROM summaries WHERE plan=? AND feature=? AND revision=?', key).fetchone()[0]
                    print(result)
                    return result
                # Persist the claim before network work. A failed or interrupted
                # request cannot spend again on the same text after a restart.
                try:
                    result = summarize_code_action(action, project)
                except Exception:
                    result = ''
                with db:
                    db.execute('UPDATE summaries SET summary=? WHERE plan=? AND feature=? AND revision=?', (result, *key))
        except (OSError, sqlite3.Error):
            # Without a durable claim, do not request the LLM. Later background
            # reads can retry storage without spending on a duplicate request.
            result = None
        print(result)
        return result

    def read(self, source: str | Path) -> tuple[dict, ...]:
        """Read a ready plan once and dispatch immutable summary revisions to workers.

        Parameters: self - reader; source - absolute launch directory or Markdown plan.
        Returns: ordered code rows with current status, number and authored or cached description.
        """
        print(f'self={object.__repr__(self)} source={source}')
        path = _plan_path(source)
        progress = read_workflow_progress(path)
        code_rows = _ready_code_rows(progress)
        project = str(path.parent.parent.parent if path.parent.name == 'workflow' else path.parent.parent)
        state = Path(os.environ.get('ACC_TRACKER_STATE_DIR') or
                     str(Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local' / 'state') / 'codex-agent-tracker'))
        cache = self.cache_path or state / 'workflow-summary-cache.sqlite3'
        rows = []
        active_keys = set()
        for row in code_rows:
            repository, _, feature = row['feature'].partition('/')
            if repository and feature:
                rows.append({'number': row['number'], 'feature': row['feature'], 'status': row['status'],
                             'summary': f"{repository} · {row['action']}"})
                continue
            revision = hashlib.sha256(row['action'].encode()).hexdigest()
            key = (str(path.resolve()), row['feature'], revision)
            active_keys.add(key)
            if key not in self.pending:
                self.pending[key] = self.executor.submit(self._generate_cached, cache, key, row['action'], project)
            future = self.pending[key]
            label = ''
            if future.done():
                try:
                    result = future.result()
                    label = result or ''
                    if result is None:
                        self.pending.pop(key, None)
                except Exception:
                    self.pending.pop(key, None)
            rows.append({name: row[name] for name in ('number', 'feature', 'status')} | {'summary': label})
        # Drop only this plan's superseded revisions. Other windows need their
        # finished futures available on their next poll, too.
        self.pending = {key: value for key, value in self.pending.items()
                        if key[0] != str(path.resolve()) or key in active_keys or not value.done()}
        result = tuple(rows)
        print(f"count={len(result)}")
        return result


_READER = WorkflowCodeSummaries()


def read_workflow_code_summaries(source: str | Path) -> tuple[dict, ...]:
    """Share nonblocking descriptions between all terminal workflow panels.

    Parameters: source - absolute project or private session-plan path.
    Returns: current code-feature descriptions and measured statuses.
    """
    print(f'source={source}')
    result = _READER.read(source)
    print(f"count={len(result)}")
    return result
