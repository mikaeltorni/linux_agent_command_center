"""Retain observed native skill-file reads, without inspecting instruction text.

Only recognized file reads with native success evidence count. A file path identifies its skill directory; availability, conversation
mentions and injected instruction bodies are deliberately not evidence of use.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import acc_native
from acc_logging_utils import get_logger

logger = get_logger(__name__)

# Launch variables that move an agent's data directory.
_HOME_VARIABLES = ('CODEX_HOME', 'CLAUDE_CONFIG_DIR', 'CLINE_HOME', 'GROK_HOME', 'XDG_DATA_HOME')


def _storage(state_dir: Path | None) -> Path:
    """Locate durable per-session observations in the tracker state.

    Parameters: state_dir - explicit state root, or None for the configured root.
    Returns: skill observation directory.
    """
    print(f'state_dir={state_dir}')
    result = (state_dir or Path(os.environ.get('ACC_TRACKER_STATE_DIR',
              str(Path.home() / '.local/state/codex-agent-tracker')))) / 'session-skills'
    print(result)
    return result


def _key(value: str) -> str:
    """Encode an identity into a safe stable storage basename.

    Parameters: value - complete session or workflow identity.
    Returns: hexadecimal digest.
    """
    print(f'value={value}')
    result = hashlib.sha256(value.encode()).hexdigest()
    print(result)
    return result


def _load(path: Path) -> dict:
    """Read optional observation metadata while tolerating missing or damaged state.

    Parameters: path - saved observation file.
    Returns: decoded metadata dictionary, or an empty dictionary.
    """
    print(f'path={path}')
    try:
        data = json.loads(path.read_text())
        result = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        result = {}
    print(result)
    return result


def _skill_request(entry: dict, state_dir: Path | None) -> dict:
    """Select the registry facts that identify one session's saved skills.

    Parameters: entry - exact session registry row; state_dir - tracker root override.
    Returns: one session of the native request.
    """
    print(f'entry={object.__repr__(entry)} state_dir={state_dir}')
    from agent_workflow_status import assigned_workflow_path

    env = entry.get('launch_env')
    env = env if isinstance(env, dict) else {}
    # Only a session-private assigned file may associate a panel with
    # skills. A project-wide fallback would borrow another session's list.
    source = assigned_workflow_path(entry, state_dir)
    result = {
        'kind': str(entry.get('kind') or '').strip(),
        'runtime': str(entry.get('runtime_session_id') or '').strip(),
        'env': {name: str(env[name]) for name in _HOME_VARIABLES if env.get(name)},
        'workflow': str(source) if source is not None else None,
    }
    print('result=<redacted session>')
    return result


def session_skill_reads(entries: list[dict], *, state_dir: Path | None = None) -> list[list[str]]:
    """Accumulate successful explicit reads across the entire lifetime of each session.

    Parameters: entries - exact session registry rows; state_dir - tracker root override.
    Returns: for each row, unique skill directory names in first-observed order.
    """
    print(f'entries={len(entries)} state_dir={state_dir}')
    result = acc_native.call(
        logger, "skill_reads", root=str(_storage(state_dir)),
        sessions=[_skill_request(entry, state_dir) for entry in entries],
    ) if entries else []
    print(result)
    return result


def workflow_skill_reads(source: str, *, state_dir: Path | None = None) -> list[str]:
    """Read skill names associated with this exact session-private workflow panel.

    Parameters: source - assigned plan filename; state_dir - tracker root override.
    Returns: observed names, or an empty list for an unknown source.
    """
    print(f'source={source} state_dir={state_dir}')
    result = _load(_storage(state_dir) / f'workflow-{_key(source)}.json').get('names', []) if source else []
    print(result)
    return result


def attach_session_skills(snapshot: dict, registry_rows: list[dict], *, state_dir: Path | None = None) -> None:
    """Publish saved skills on status rows used by the details view.

    Parameters: snapshot - mutable status document; registry_rows - exact runtime owners;
        state_dir - tracker root override.
    Returns: None.
    """
    print(f'snapshot={object.__repr__(snapshot)} registry_rows={object.__repr__(registry_rows)} state_dir={state_dir}')
    owners = {str(row.get('tmux_name') or ''): row for row in registry_rows if row.get('tmux_name')}
    rows = snapshot.get('entries', [])
    names = [str(row.get('tmux_name') or '') for row in rows]
    known = list(dict.fromkeys(name for name in names if name in owners))
    skills = dict(zip(known, session_skill_reads([owners[name] for name in known], state_dir=state_dir)))
    for name, row in zip(names, rows):
        row['loaded_skills'] = list(skills.get(name, []))
    print(None)
