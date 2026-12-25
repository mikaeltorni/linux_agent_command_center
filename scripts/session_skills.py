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
from scan_pass import once_per_pass

logger = get_logger(__name__)

_NATIVE_READ_HOMES = {
    'claude': ('CLAUDE_CONFIG_DIR', '.claude'),
    'cline': ('CLINE_HOME', '.cline'),
    'grok': ('GROK_HOME', '.grok'),
    'opencode': ('XDG_DATA_HOME', '.local/share'),
}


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


def require_session_scope(entry: dict) -> tuple[str, str, str] | None:
    """Accept an exact native runtime and its account or data home.

    Parameters: entry - registry metadata for one session.
    Returns: kind, home and runtime identity, or None when not observable.
    """
    print(f'entry={entry}')
    kind = str(entry.get('kind') or '').strip()
    runtime = str(entry.get('runtime_session_id') or '').strip()
    env = entry.get('launch_env')
    home = str(env.get('CODEX_HOME') or Path.home() / '.codex') if isinstance(env, dict) else str(Path.home() / '.codex')
    if kind in _NATIVE_READ_HOMES:
        variable, default = _NATIVE_READ_HOMES[kind]
        native_env = env if isinstance(env, dict) else {}
        home = str(native_env.get(variable) or (native_env.get('CODEX_HOME') if kind == 'grok' else '')
                   or (os.environ.get(variable) if kind == 'claude' else '') or Path.home() / default)
    result = ((kind, str(Path(home).expanduser()), runtime)
              if (kind in _NATIVE_READ_HOMES or kind in {'codex', 'qwen', 'openrouter', 'nvidia', 'api'}) and runtime
              and all(char.isalnum() or char in '-_' for char in runtime) else None)
    print(result)
    return result


def _skill_read_key(entry: dict, *, state_dir: Path | None = None) -> tuple:
    """Identify the session whose skill reads are requested.

    Parameters: entry - exact registry row; state_dir - tracker root override.
    Returns: hashable session, account and state identity.
    """
    print(f'entry={entry.get("id")} state_dir={state_dir}')
    result = (require_session_scope(entry), entry.get('id'), entry.get('project_path'), state_dir)
    print(result)
    return result


@once_per_pass(_skill_read_key)
def session_skill_reads(entry: dict, *, state_dir: Path | None = None) -> list[str]:
    """Accumulate successful explicit reads across one native session's entire lifetime.

    Parameters: entry - exact session registry row; state_dir - tracker root override.
    Returns: unique skill directory names in first-observed order.
    """
    print(f'entry={object.__repr__(entry)} state_dir={state_dir}')
    scope = require_session_scope(entry)
    if scope is None:
        print([])
        return []
    from agent_workflow_status import assigned_workflow_path

    # Only a session-private assigned file may associate a panel with
    # skills. A project-wide fallback would borrow another session's list.
    source = assigned_workflow_path(entry, state_dir)
    provider, home, runtime = scope
    result = acc_native.call(
        logger, "skill_reads", root=str(_storage(state_dir)), key=_key(json.dumps(scope)),
        provider=provider, home=home, runtime=runtime,
        workflow=f"workflow-{_key(str(source))}" if source is not None else None,
    )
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
    for row in snapshot.get('entries', []):
        owner = owners.get(str(row.get('tmux_name') or ''))
        row['loaded_skills'] = session_skill_reads(owner, state_dir=state_dir) if owner else []
    print(None)
