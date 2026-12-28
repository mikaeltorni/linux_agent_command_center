"""scripts/agent_workflow_status.py — starts slice.
"""
from __future__ import annotations
import sys

import json
import re
from functools import lru_cache
from pathlib import Path




class NativeWorkflowStarts:
    """Observe native turn boundaries for UI purposes without touching lifecycle state."""

    def __init__(self, state_dir: Path):
        """Create independent append cursors for the active registered accounts.

        Parameters: self - observer being initialized; state_dir - display payload directory.
        Returns: None.
        """
        print(f'self={object.__repr__(self)} state_dir={state_dir}')
        self.state_dir = state_dir
        self.cursors: dict[Path, dict] = {}
        print(None)

    def refresh(self, state: dict, rows: list[dict]) -> None:
        """Discover exact runtime rollouts and their current native turn identities.

        Parameters: self - independent observer; state - read-only tracker snapshot;
            rows - current session registry.
        Returns: None.
        """
        print(f'self={object.__repr__(self)} state={object.__repr__(state)} rows={object.__repr__(rows)}')
        from session_worktree import _session_files
        features = {a.get('feature_key') for a in state.get('agents', {}).values()
                    if a.get('feature_key') and not a.get('finished_at')}
        retained = set()
        for row in rows:
            env = row.get('launch_env') or {}
            env = env if isinstance(env, dict) else {}
            native = str(row.get('runtime_session_id') or '')
            home = Path(str(env.get('CODEX_HOME') or ''))
            if (row.get('kind') not in {'codex', 'qwen', 'openrouter', 'nvidia', 'api', 'grok'}
                    or env.get('ACC_FEATURE_KEY') not in features or not home.is_absolute()
                    or not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', native)
                    or workflow_request_source(row) is None):
                continue
            root = home / 'sessions'
            paths = [p for p, c in self.cursors.items() if c['identity'] == (row['id'], str(home), native)]
            if not paths:
                paths = [Path(p) for p, context in state.get('session_context', {}).items()
                         if context.get('session_id') == native and Path(p).is_relative_to(root)
                         and Path(p).name.endswith(f'{native}.jsonl')]
                paths = paths or _session_files(native, str(home))[:1]
            for path in paths:
                retained.add(path)
                if path not in self.cursors:
                    context = state.get('session_context', {}).get(str(path), {})
                    active = bool(context.get('turn_id') and context['turn_id'] != context.get('last_completed_turn_id'))
                    start = None
                    if active:
                        start = parse_native_workflow_event({'type': 'event_msg',
                            'timestamp': context.get('task_started_at'), 'payload': {
                            'type': 'task_started', 'turn_id': context['turn_id'],
                            'turn_attribution': {'turn_trigger': 'goal' if context.get('workflow_continuation') else 'user'}}})
                    self.cursors[path] = {'identity': (row['id'], str(home), native),
                        'row': row, 'inode': None, 'offset': 0, 'pending': b'', 'mtime': 0,
                        'turn': context.get('turn_id', ''), 'active': active, 'start': start}
                self.cursors[path]['row'] = row
        self.cursors = {p: c for p, c in self.cursors.items() if p in retained}
        print(None)

    def poll(self) -> int:
        """Consume native starts and matching ends without waiting for status scans.

        Thin wrapper delegating to _poll_impl.
        Parameters: self.
        Returns: the _poll_impl result.
        """
        print(f"self={self}", file=sys.stderr)
        _result = self._poll_impl()
        print(_result, file=sys.stderr)
        return _result

    def _poll_impl(self) -> int:
        """Consume native starts and matching ends without waiting for status scans.

        Parameters: self - observer owning independent file cursors.
        Returns: number of newly advanced session checkpoints.
        """
        print(f'self={object.__repr__(self)}')
        changed = 0
        for path, cursor in self.cursors.items():
            try:
                stat = path.stat()
                bootstrap = (cursor['inode'] != stat.st_ino or stat.st_size < cursor['offset']
                             or (stat.st_size == cursor['offset'] and stat.st_mtime_ns != cursor['mtime']))
                if bootstrap:
                    cursor.update(inode=stat.st_ino, offset=max(0, stat.st_size - 262144), pending=b'')
                if stat.st_size == cursor['offset']:
                    continue
                with path.open('rb') as stream:
                    stream.seek(cursor['offset'])
                    if bootstrap and cursor['offset']:
                        stream.readline()  # ignore the first potentially partial historical line
                    data = cursor['pending'] + stream.read(262144)
                    cursor['offset'] = stream.tell()
                cursor['mtime'] = stat.st_mtime_ns
                lines = data.split(b'\n')
                cursor['pending'] = lines.pop()
                # A saved start can be outside the bounded rollout tail. Inspect
                # the tail for a matching end before opening any Markdown file.
                latest = cursor.pop('start', None) if bootstrap else None
                latest_prompt = None
                for line in lines:
                    if not any(word in line for word in (b'"task_started"', b'"task_complete"', b'"turn_aborted"',
                            b'"thread_goal_updated"', b'"user_message"', b'"role": "user"', b'"role":"user"')):
                        continue
                    try:
                        item = json.loads(line)
                    except (ValueError, TypeError):
                        continue
                    if not isinstance(item, dict):
                        continue
                    goal = parse_native_goal_creation(item)
                    if goal is not None:
                        goal_at, objective = goal
                        if cursor['active'] and (not latest or goal_at > latest[2]):
                            if bootstrap:
                                latest_prompt = ('task', goal_at, objective)
                            else:
                                changed += restart_registered_workflow(cursor['row'], goal_at, self.state_dir,
                                    turn_id=cursor['turn'], steering=True, prompt=objective)
                        else:
                            cursor['new_goal'] = True
                        continue
                    prompt = parse_native_workflow_prompt(item, cursor['turn'])
                    if prompt:
                        if bootstrap:
                            latest_prompt = prompt if latest else None
                        elif cursor['active']:
                            changed += restart_registered_workflow(cursor['row'], prompt[1], self.state_dir,
                                mode=prompt[0], turn_id=cursor['turn'], steering=True, prompt=prompt[2])
                        continue
                    event = parse_native_workflow_event(item)
                    if event is None:
                        continue
                    if event[0] == 'task_started':
                        if cursor.pop('new_goal', False):
                            event = (*event[:3], False)
                        cursor['turn'] = event[1]
                        cursor['active'] = True
                        if bootstrap:
                            latest = event
                            latest_prompt = None
                        else:
                            changed += restart_registered_workflow(cursor['row'], event[2], self.state_dir,
                                event[3], turn_id=event[1], new_plan=not event[3])
                    elif cursor['turn'] == event[1]:
                        cursor['active'] = False
                        finish_registered_workflow(cursor['row'], event[2], self.state_dir,
                            'Interrupted' if event[0] == 'turn_aborted' else 'Complete', live_end=not bootstrap)
                        if latest and latest[1] == event[1]:
                            latest = None
                if latest:
                    changed += restart_registered_workflow(cursor['row'], latest[2], self.state_dir,
                        latest[3], turn_id=latest[1], new_plan=not latest[3])
                    if latest_prompt:
                        changed += restart_registered_workflow(cursor['row'], latest_prompt[1], self.state_dir,
                            mode=latest_prompt[0], turn_id=latest[1], steering=True, prompt=latest_prompt[2])
            except OSError:
                continue
        print(changed)
        return changed


def _parse_microstep(cells: list[str], seen: set[int]) -> WorkflowMicrostep | None:
    """Decode one valid legacy or feature-cycle row.

    Parameters: cells - decoded Markdown cells; seen - previously accepted step IDs.
    Returns: a measured microstep, or None for a malformed or duplicate row.
    """
    print(f"cells=<private row> seen={seen}")
    result = None
    if len(cells) in {5, 7}:
        try:
            step = int(cells[0])
        except ValueError:
            print(None)
            return None
        phase = cells[1]
        action, status, evidence = cells[-3:]
        feature, stage = cells[2:4] if len(cells) == 7 else ('', '')
        numbered = phase in CYCLE_PHASES and feature not in {'', '-'} and is_code_stage(stage)
        valid_cycle = len(cells) == 5 or numbered or (phase != 'Write code' and stage == '-')
        if len(cells) == 7 and not numbered:
            # Agents label setup rows with the follow-up they serve; only numbered cycles group by feature.
            feature = '-'
        if (step > 0 and step not in seen and phase in SETUP_PHASE_NAMES
                and action and status in STATUSES and valid_cycle):
            seen.add(step)
            result = WorkflowMicrostep(step, phase, action, status, evidence, feature, stage)
    print("result=<plan row>" if result else None)
    return result


@lru_cache(maxsize=256)  # each plan is read several times per status update
def _parse_workflow_content(content: str) -> WorkflowProgress:
    """Decode phase rows and microsteps without performing file operations.

    Parameters: content - agent-authored Markdown plan.
    Returns: accepted phase rows and measured actions.
    """
    print("content=<private plan>")
    section = ''
    tasks: list[WorkflowTask] = []
    microsteps: list[WorkflowMicrostep] = []
    seen: set[int] = set()
    compact = {'## Tasks': [], '## Microsteps': []}
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith('## '):
            section = stripped
            continue
        if not stripped.startswith('|'):
            continue
        cells = [c.strip().replace(r'\|', '|') for c in re.split(r'(?<!\\)\|', stripped.strip('|'))]
        if len(cells) == 3 and section in compact:
            compact[section].append(cells)
        elif section == '## Tasks' and len(cells) == 4 and cells[0].isdigit():
            task, status = cells[1][:60], cells[2]
            if task and status in STATUSES and len(tasks) < len(SETUP_PHASE_NAMES):
                tasks.append((task, status))
        elif section == '## Microsteps':
            step = _parse_microstep(cells, seen)
            if step is not None:
                microsteps.append(step)
    if not tasks and not microsteps and compact['## Tasks']:
        phases, actions = _workflow_call(None, "workflow_activity", action="compact_plan",
                                         phases=compact['## Tasks'], actions=compact['## Microsteps'])
        tasks = [(name, status) for name, status in phases]
        microsteps = [WorkflowMicrostep(*action) for action in actions]
    result = WorkflowProgress(tuple(tasks), tuple(microsteps))
    print("result=<private plan>")
    return result
