"""Verify the public ACC reference includes operands for all management commands."""
import subprocess
from pathlib import Path


def test_management_commands_show_full_parser_help():
    """Check representative nested and positional command parameters.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    root = Path(__file__).resolve().parent.parent
    result = subprocess.run([str(root / "scripts/agent-command-center"), "help"], capture_output=True, text=True, check=True)
    assert "acc rs" in result.stdout
    assert "sessions attach" in result.stdout
    assert "projects add" in result.stdout
    assert "usage: codex-agent-tracker queue cancel" in result.stdout
    print(None)
