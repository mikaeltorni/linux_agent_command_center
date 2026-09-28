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
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from acc_logging_utils import get_logger, log_call
from acc_window_index import IndexedWindow, window_index_path

logger = get_logger(__name__)
VIEWED_FILENAME = 'window-cycle-viewed.json'


@dataclass(frozen=True)
class UnviewedTask:
    """A published terminal and the exact taskbar completion it represents."""

    window: IndexedWindow
    session_key: str
    completed_at: str


def _read_json(path: Path, missing: object = None) -> object:
    """Read one state document; malformed input fails closed and is logged."""
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return missing
    except (OSError, ValueError) as exc:
        logger.warning('unviewed task state unavailable file=%s error=%s', path.name, exc)
        return None


def unviewed_tasks(
    windows: Sequence[IndexedWindow], active_id: int | None
) -> list[UnviewedTask]:
    """Return finished, unopened tasks in the published window sequence.

    Args:
        windows: The outline helper's existing numbered terminals.
        active_id: The terminal already focused, which is considered viewed.

    Missing taskbar acknowledgements follow its first-seen DONE rule. Corrupt
    documents and rows without a matching lifecycle identity are skipped.
    This is a read-only join; real workspace placement comes from the index.
    """
    root = window_index_path().parent
    snapshot = _read_json(root / 'agent_status_snapshot.json')
    payload = _read_json(root / 'model_status_bar.json')
    acknowledgements = _read_json(root / 'model-status-unread.json', [])
    viewed = _read_json(root / VIEWED_FILENAME, {})
    if not (isinstance(snapshot, dict) and isinstance(payload, dict)
            and isinstance(acknowledgements, list) and isinstance(viewed, dict)):
        return []
    entries = snapshot.get('entries')
    providers = payload.get('providers')
    if not isinstance(entries, list) or not isinstance(providers, list):
        return []
    by_note = {str(row.get('note_id')): row for row in entries
               if isinstance(row, dict) and row.get('note_id')}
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
        completed = str(agent.get('last_worked_at') or '')
        previous = states.get(key, {})
        same_completion = previous.get('phase') == 'DONE' and (
            not completed or not previous.get('completedAt')
            or previous['completedAt'] == completed)
        if same_completion and previous.get('unread') is not True:
            continue
        if completed and viewed.get(key) == completed:
            continue
        tasks.append(UnviewedTask(window, key, completed))
    logger.info('unviewed completion join windows=%d pending=%d', len(windows), len(tasks))
    return tasks


def next_unviewed_task(
    tasks: Sequence[UnviewedTask], desktop: int
) -> UnviewedTask | None:
    """Choose the lowest unread badge here, then on the next workspace.

    Args:
        tasks: Eligible tasks joined to the outline helper's actual placement.
        desktop: Current zero-based X11 workspace.

    Returns:
        One task, or None when every workspace is clear. Workspaces greater
        than the current one come next in numeric order, followed by earlier
        workspaces after wrapping. Empty workspaces are skipped.
    """
    return min(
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


@log_call(logger)
def remember_viewed_task(task: UnviewedTask) -> bool:
    """Remember a successfully focused completion until taskbar refresh.

    Args:
        task: The exact completion successfully activated by the selector.

    Returns:
        Whether the completion was saved. Legacy payloads without completion
        timestamps rely on the taskbar's focus acknowledgement instead.
    """
    if not task.completed_at:
        return True
    path = window_index_path().parent / VIEWED_FILENAME
    viewed = _read_json(path, {})
    if not isinstance(viewed, dict):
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
        logger.warning('cycle acknowledgement failed error=%s', exc)
        return False
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError as exc:
                logger.warning('cycle temporary cleanup failed error=%s', exc)
    logger.info('cycle completion viewed session=%s completed_at=%s',
                task.session_key, task.completed_at)
    return True
