"""Check the compact command reference used by the desktop popup."""
import json
import os
import subprocess
import time
from pathlib import Path


def test_popup_reference_consolidates_harness_details(tmp_path):
    """Show command names and shared options once in the public overview.

    Parameters: tmp_path - isolated poller state.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    root = Path(__file__).resolve().parents[1]
    state = tmp_path / 'agentic-cli-status' / 'status.json'
    state.parent.mkdir()
    state.write_text(json.dumps({'generated_at': time.time(), 'clis': {'codex': {'available': True}, 'claude_code': {'available': True}}}))
    env = dict(os.environ, XDG_STATE_HOME=str(tmp_path))
    result = subprocess.run([str(root / 'scripts/codex-agent-tracker'), 'help', 'overview'], env=env, capture_output=True, text=True, check=True)
    assert 'Unknown help topic' not in result.stdout
    assert 'COMMON LAUNCH FLAGS' in result.stdout
    assert 'HARNESS COMMANDS' in result.stdout
    assert '  ca ' in result.stdout and '  cca ' in result.stdout
    assert result.stdout.count('selectors: MODEL_ALIAS') == 0
    assert 'acc help <command>' in result.stdout
    print(None)
