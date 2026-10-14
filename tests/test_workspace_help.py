"""Public terminal help for shared workspace and project commands."""
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('topic, expected', [
    ('dws', ('workspace', '1 through 10', 'acc dws 6', 'ACC_DEFAULT_WORKSPACE', 'default')),
    ('ws', ('workspace', '--clear', 'acc ws 4', 'acc projects add', 'registered', 'current', 'project workspace', 'issuing desktop', 'Existing windows', 'primary monitor')),
    ('projects', ('list', 'add', 'path', '--name', '--label', '--color', 'acc projects add', 'current', 'JSON')),
])
def test_workspace_help_topics(tmp_path, topic, expected):
    """Expose complete usage and examples without changing metadata.

    Parameters: tmp_path - isolated settings directory; topic - help command name; expected - independently required guidance.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} topic={topic} expected={expected}')
    settings = tmp_path / 'projects.json'
    settings.write_text('{"default_workspace":4,"future":"preserve"}')
    env = dict(os.environ, ACC_PROJECTS_FILE=str(settings))
    result = subprocess.run([str(ROOT / 'scripts/agent-command-center'), 'help', topic],
                            env=env, capture_output=True, text=True)
    assert result.returncode == 0
    for value in expected:
        assert value in result.stdout, f'{topic} help omits {value}'
    assert settings.read_text() == '{"default_workspace":4,"future":"preserve"}'
    print(None)


def test_full_help_covers_workspace_commands(tmp_path):
    """Expose the new command examples in the complete ACC reference.

    Parameters: tmp_path - isolated settings directory.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    settings = tmp_path / 'projects.json'
    result = subprocess.run([str(ROOT / 'scripts/agent-command-center'), 'help'],
                            env=dict(os.environ, ACC_PROJECTS_FILE=str(settings)),
                            capture_output=True, text=True)
    assert result.returncode == 0
    for value in ('acc dws 6', 'acc ws 4', 'acc ws --clear', 'acc projects list',
                  'acc projects add', '--name', '--label', '--color',
                  'ACC_DEFAULT_WORKSPACE', 'ACC_PROJECTS_FILE', 'project workspace', 'issuing desktop', 'Existing windows', 'primary monitor'):
        assert value in result.stdout, f'complete help omits {value}'
    assert not settings.exists()
    print(None)
