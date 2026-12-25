"""scripts/agent_workflow_status.py — files slice.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from scan_pass import once_per_pass




@once_per_pass(lambda session_id, project, state_dir=None: (session_id, project, state_dir))
def session_workflow_path(session_id: str, project: Path, state_dir: Path | None = None) -> Path:
    """Build a private workflow path outside the launch project.

    Parameters: session_id - registry identity; project - launch directory;
        state_dir - optional tracker state override.
    Returns: absolute Markdown path for the registered session.
    """
    print(f'session_id={session_id} project={project} state_dir={state_dir}', file=sys.stderr)
    default = Path.home() / '.local/state/codex-agent-tracker'
    state = state_dir or Path(os.environ.get('ACC_TRACKER_STATE_DIR') or default)
    directory = (state / 'workflow').resolve()
    if directory.is_relative_to(project.resolve()):
        directory = (default / 'workflow').resolve()
    if directory.is_relative_to(project.resolve()):
        raise ValueError('workflow state must be outside the launch project')
    result = directory / f'{session_id}.md'
    print(result, file=sys.stderr)
    return result


def assigned_workflow_path(row: dict, state_dir: Path | None = None) -> Path | None:
    """Validate an assigned workflow path against its registry session.

    Parameters: row - registry metadata; state_dir - optional tracker state override.
    Returns: the assigned plan, including legacy sessions, or None.
    """
    print(f'row={object.__repr__(row)} state_dir={state_dir}', file=sys.stderr)
    project = Path(str(row.get('project_path') or ''))
    env = row.get('launch_env') or {}
    session_id = str(row.get('id') or '')
    candidate = Path(str(env.get('ACC_WORKFLOW_FILE') or '')) if isinstance(env, dict) else Path()
    result = None
    if project.is_absolute() and session_id and candidate.is_absolute() and candidate.name == f'{session_id}.md':
        legacy = project / 'tmp' / 'workflow' / candidate.name
        if candidate == legacy or candidate == session_workflow_path(session_id, project, state_dir):
            result = candidate
    print(result, file=sys.stderr)
    return result


def _plan_path(source: str | Path) -> Path:
    """Resolve a project directory or explicit session plan.

    Parameters: source - project directory or Markdown file.
    Returns: candidate plan path.
    """
    print(f'source={source}')
    path = Path(source)
    result = path if path.suffix == '.md' else path / 'tmp' / 'workflow.md'
    print(result)
    return result


def workflow_file_signature(source: str | Path) -> tuple:
    """Detect plan, subagent plan and prompt-checkpoint replacement without parsing Markdown.

    Parameters: source - absolute project or session plan path.
    Returns: file identities used to invalidate a display's cached progress.
    """
    print(f'source={source}')
    plan = _plan_path(source)
    identities = []
    for path in (plan, plan.with_suffix('.request.json'), plan.with_suffix('.completion.json'),
                 *workflow_agent_plans(plan)):
        try:
            metadata = path.stat()
            identities.append((metadata.st_ino, metadata.st_mtime_ns, metadata.st_size))
        except OSError:
            identities.append(None)
    result = tuple(identities)
    print(result)
    return result
