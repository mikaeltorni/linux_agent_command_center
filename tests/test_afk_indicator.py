"""Public checks for the AFK status indicator."""
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "acc_afk_indicator.py"


def test_status_snapshot_is_visible(tmp_path):
    """Show published agent identity and phase.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex"},
        {"tmux_name": "acc-two", "phase": "DONE", "kind": "grok"},
    ]}))
    result = subprocess.run([sys.executable, str(SCRIPT)], env={**os.environ, "CODEX_AGENT_TRACKER_STATE_DIR": str(tmp_path)}, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "acc-one" in result.stdout and "RUNNING" in result.stdout
    assert "acc-two" in result.stdout and "DONE" in result.stdout
    print(None)


def test_missing_snapshot_is_explained(tmp_path):
    """Show an empty state when the tracker has not published a snapshot.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    result = subprocess.run([sys.executable, str(SCRIPT)], env={**os.environ, "CODEX_AGENT_TRACKER_STATE_DIR": str(tmp_path)}, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "No agents" in result.stdout
    print(None)
