"""Check the compact command reference used by the desktop popup."""
import subprocess
from pathlib import Path


def test_popup_reference_consolidates_harness_details():
    """Show command names and shared options once in the public overview.

    Parameters: none.
    Returns: None.
    """
    print('parameters=none')
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run([str(root / 'scripts/codex-agent-tracker'), 'help', 'overview'], capture_output=True, text=True, check=True)
    assert 'Unknown help topic' not in result.stdout
    assert 'COMMON LAUNCH FLAGS' in result.stdout
    assert 'HARNESS COMMANDS' in result.stdout
    assert '  ca ' in result.stdout and '  cca ' in result.stdout
    assert result.stdout.count('selectors: MODEL_ALIAS') == 0
    assert 'acc help ca' in result.stdout
    print(None)
