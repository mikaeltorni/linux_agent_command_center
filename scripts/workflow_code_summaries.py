"""Read feature descriptions asynchronously through the shared goal summarizer."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from agent_workflow_status import STAGE_LABELS, read_workflow_progress


def summarize_code_action(action: str, project: str) -> str:
    """Ask the goal-summary owner for one short code-action description.

    Parameters: action - code row's description; project - launch project directory.
    Returns: a short label, or an empty string if generation is unavailable.
    """
    print(f'action={action} project={project}')
    disabled = os.environ.get('AGENT_COMMAND_CENTER_USE_EXTERNAL_KITTY_DESCRIPTION', '1').strip().lower()
    command = shutil.which('kitty-terminal-description')
    label = ''
    if command and disabled not in {'0', 'false', 'no', 'off'}:
        try:
            response = subprocess.run(
                [command, 'describe', '--prompt', action, '--project-path', project, '--json'],
                capture_output=True, text=True, check=False, timeout=15,
            )
            payload = json.loads(response.stdout) if response.returncode == 0 else {}
            if isinstance(payload, dict) and payload.get('status') == 'ok' and isinstance(payload.get('label'), str):
                label = ' '.join(''.join(c for c in payload['label'] if c.isprintable()).split())[:64]
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    print(label)
    return label


class WorkflowCodeSummaries:
    """Keep LLM work off the X11 event loop and share results across frames."""

    def __init__(self, *, executor=None):
        """Create an asynchronous summary reader.

        Parameters: self - reader; executor - injected task runner or None for background work.
        Returns: None.
        """
        print(f'self={object.__repr__(self)} executor={executor}')
        self.executor = executor or ThreadPoolExecutor(max_workers=2, thread_name_prefix='workflow-summary')
        self.pending = {}
        print(None)

    def read(self, source: str | Path) -> tuple[dict, ...]:
        """Read current code rows and schedule their short feature descriptions.

        Parameters: self - reader; source - absolute launch directory or Markdown plan.
        Returns: ordered code rows with current status, display number and available summary.
        """
        print(f'self={object.__repr__(self)} source={source}')
        path = Path(source)
        progress = read_workflow_progress(path)
        cycles = [s for s in progress.microsteps if s.phase == 'Write code' and s.stage in STAGE_LABELS]
        features = list(dict.fromkeys(s.feature for s in cycles))
        project = str(path.parent.parent.parent if path.suffix == '.md' and path.parent.name == 'workflow'
                      else path.parent.parent if path.suffix == '.md' else path)
        rows = []
        for step in cycles:
            if step.stage != '3.2' or step.status == 'skipped':
                continue
            key = (str(path.resolve()), step.feature, step.action)
            if key not in self.pending:
                self.pending[key] = self.executor.submit(summarize_code_action, step.action, project)
            future = self.pending[key]
            label = ''
            if future.done():
                try:
                    label = future.result()
                except Exception:
                    pass
            rows.append({'number': f'{3 + features.index(step.feature)}.2', 'feature': step.feature,
                         'status': step.status, 'summary': label})
        result = tuple(rows)
        print(result)
        return result


_READER = WorkflowCodeSummaries()


def read_workflow_code_summaries(source: str | Path) -> tuple[dict, ...]:
    """Share nonblocking descriptions between all terminal workflow panels.

    Parameters: source - absolute project or private session-plan path.
    Returns: current code-feature descriptions and measured statuses.
    """
    print(f'source={source}')
    result = _READER.read(source)
    print(result)
    return result
