"""Join taskbar unread completions to ACC's published agent window numbers.

The taskbar owns ``model-status-unread.json`` and acknowledges a DONE turn
when its terminal gains focus. This reader uses that same session identity and
completion timestamp, joining lifecycle note ids to published taskbar rows.
Only this hotkey writes ``window-cycle-viewed.json``: it remembers successful
activations while the taskbar's focus refresh is pending, without racing the
Shell's acknowledgement writer. A later completion timestamp rearms the task.
No credentials, prompt text, or window titles are read or stored.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from acc_window_index import IndexedWindow, window_index_path

VIEWED_FILENAME = 'window-cycle-viewed.json'


@dataclass(frozen=True)
class UnviewedTask:
    """A published terminal and the exact taskbar completion it represents."""

    window: IndexedWindow
    session_key: str
    completed_at: str


def _read_json(path: Path, missing: object = None) -> object:
    """Read one state document and fail closed on malformed input.

    Parameters: path - JSON document to read; missing - value to return when
    the document does not exist.

    Returns: decoded JSON value, the missing sentinel, or None on read failure.
    """
    print(f"path={path!r} missing={missing!r}")
    try:
        result = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        print(missing)
        return missing
    except (OSError, ValueError) as exc:
        print(f'unviewed task state unavailable file={path.name} error={exc}')
        print(None)
        return None
    print(result)
    return result


def _completion_time(raw: str) -> float | None:
    """Parse a published completion timestamp for chronological comparison.

    Parameters: raw - ISO completion timestamp from the publisher or taskbar.
    Returns: seconds since the epoch, or None for an invalid timestamp.
    """
    print(f"raw={raw!r}")
    try:
        result = datetime.fromisoformat(raw).timestamp()
    except (ValueError, OverflowError, OSError):
        print(None)
        return None
    print(result)
    return result


def _unread_completion(agent: dict, previous: dict, now: float) -> str | None:
    """Resolve unread eligibility using the taskbar's completion contract.

    Parameters: agent - published agent row; previous - taskbar acknowledgement;
    now - current epoch seconds for the taskbar's first-observation age rule.
    Returns: the eligible completion identity, or None when already read or invalid.
    """
    print(f"agent={agent!r} previous={previous!r} now={now!r}")
    if 'ready_completed_at' not in agent:
        completed = str(agent.get('last_worked_at') or '')
        same_completion = previous.get('phase') == 'DONE' and (
            not completed or not previous.get('completedAt')
            or previous['completedAt'] == completed)
        result = None if same_completion and previous.get('unread') is not True else completed
        print(result)
        return result

    completed = str(agent.get('ready_completed_at') or '')
    completed_time = _completion_time(completed)
    previous_time = _completion_time(str(previous.get('completedAt') or ''))
    confirmed = previous.get('confirmed') is True
    if (completed_time is None or completed_time > now + 1
            or (confirmed and previous_time is not None and completed_time < previous_time)):
        print(None)
        return None

    if (previous.get('completedAt') == completed
            and (confirmed or previous.get('unread') is False)):
        unread = previous.get('unread') is True
    elif confirmed and previous.get('completedAt'):
        unread = previous_time is not None and completed_time > previous_time
    else:
        # Missing/migrated state baselines historical completions as read.
        unread = now - completed_time <= 30
    result = completed if unread else None
    print(result)
    return result


def unviewed_tasks(
    windows: Sequence[IndexedWindow], active_id: int | None
) -> list[UnviewedTask]:
    """Return finished, unopened tasks in the published window sequence.

    Parameters: windows - numbered terminals from the outline helper; active_id
    - focused terminal, which is treated as viewed during the normal picker.

    Confirmed completions follow the taskbar's stable identity and age rule;
    legacy payloads retain its first-seen DONE rule. Corrupt
    documents and rows without a matching lifecycle identity are skipped.
    Window identity follows the publisher: note id, tmux name, then tracker key.
    This is a read-only join; real workspace placement comes from the index.

    Returns: eligible completed tasks in published window order.
    """
    print(f"windows={windows!r} active_id={active_id!r}")
    root = window_index_path().parent
    snapshot = _read_json(root / 'agent_status_snapshot.json')
    payload = _read_json(root / 'model_status_bar.json')
    acknowledgements = _read_json(root / 'model-status-unread.json', [])
    viewed = _read_json(root / VIEWED_FILENAME, {})
    if not (isinstance(snapshot, dict) and isinstance(payload, dict)
            and isinstance(acknowledgements, list) and isinstance(viewed, dict)):
        print([])
        return []
    entries = snapshot.get('entries')
    providers = payload.get('providers')
    if not isinstance(entries, list) or not isinstance(providers, list):
        print([])
        return []
    by_note = {str(row.get('note_id') or row.get('tmux_name') or row.get('key')): row
               for row in entries if isinstance(row, dict)
               and (row.get('note_id') or row.get('tmux_name') or row.get('key'))}
    by_key = {}
    for provider in providers:
        if not isinstance(provider, dict) or not isinstance(provider.get('agents'), list):
            continue
        for agent in provider['agents']:
            if isinstance(agent, dict) and agent.get('key'):
                by_key[str(agent['key'])] = agent
    states = {row[0]: row[1] for row in acknowledgements
              if isinstance(row, list) and len(row) == 2
              and isinstance(row[0], str) and isinstance(row[1], dict)}
    tasks = []
    now = time.time()
    for window in windows:
        if not window.x11_id or window.desktop is None or window.desktop < 0:
            continue
        lifecycle = by_note.get(window.note_id, {})
        agent = by_key.get(str(lifecycle.get('key') or ''), {})
        if (str(lifecycle.get('phase') or '').upper() != 'DONE'
                or str(agent.get('phase') or '').upper() != 'DONE'
                or agent.get('tmux_name') != lifecycle.get('tmux_name')):
            continue
        key = str(agent.get('session_id') or agent.get('tmux_name') or agent.get('key') or '')
        if not key or window.x11_id == active_id:
            continue
        previous = states.get(key, {})
        completed = _unread_completion(agent, previous, now)
        if completed is None:
            continue
        if completed and viewed.get(key) == completed:
            continue
        tasks.append(UnviewedTask(window, key, completed))
    print(f'unviewed completion join windows={len(windows)} pending={len(tasks)}')
    print(tasks)
    return tasks


def next_unviewed_task(
    tasks: Sequence[UnviewedTask], desktop: int
) -> UnviewedTask | None:
    """Choose the lowest unread badge here, then on the next workspace.

    Parameters: tasks - eligible tasks joined to actual window placement;
    desktop - current zero-based X11 workspace.

    Returns: one task, or None when every workspace is clear. Workspaces after
    the current one come next, then earlier workspaces after wrapping.
    """
    print(f"tasks={tasks!r} desktop={desktop!r}")
    result = min(
        tasks,
        key=lambda task: (
            task.window.desktop != desktop,
            task.window.desktop < desktop,
            task.window.desktop,
            task.window.number,
            task.window.x11_id,
        ),
        default=None,
    )
    print(result)
    return result


def remember_viewed_task(task: UnviewedTask) -> bool:
    """Remember a successfully focused completion until taskbar refresh.

    Parameters: task - the exact completion successfully activated by the selector.

    Returns: whether the completion was saved; legacy payloads without
    timestamps rely on the taskbar's focus acknowledgement instead.
    """
    print(f"task={task!r}")
    if not task.completed_at:
        print(True)
        return True
    path = window_index_path().parent / VIEWED_FILENAME
    viewed = _read_json(path, {})
    if not isinstance(viewed, dict):
        print(False)
        return False
    viewed[task.session_key] = task.completed_at
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent,
                                         prefix=f'.{path.name}.', delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(viewed, handle)
        os.replace(temporary, path)
    except (OSError, ValueError) as exc:
        print(f'cycle acknowledgement failed error={exc}')
        print(False)
        return False
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError as exc:
                print(f'cycle temporary cleanup failed error={exc}')
    print(f'cycle completion viewed session={task.session_key} completed_at={task.completed_at}')
    print(True)
    return True
