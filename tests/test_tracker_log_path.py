"""Verify the tracker's event log destination through the public dispatcher."""

import os
import subprocess
from pathlib import Path

import pytest

ENTRYPOINT = Path(__file__).resolve().parents[1] / "scripts" / "agent-command-center"
DEFAULT_LOG_DIR = Path("projects/linux_agent_command_center/.log")


@pytest.mark.parametrize("override", [None, "custom-tracker-logs"])
def test_tracker_log_path(tmp_path, override):
    """Write a lifecycle diagnostic to the default or configured event log.

    Parameters: tmp_path - isolated user home; override - optional log directory name.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}, override={override}")
    env = {
        **os.environ,
        "HOME": str(tmp_path),
        "CODEX_AGENT_TRACKER_STATE_DIR": str(tmp_path / "tracker-state"),
        "XDG_CONFIG_HOME": str(tmp_path / ".config"),
        "XDG_STATE_HOME": str(tmp_path / ".local/state"),
    }
    env.pop("AGENT_COMMAND_CENTER_LOG_DIR", None)
    if override is not None:
        env["AGENT_COMMAND_CENTER_LOG_DIR"] = str(tmp_path / override)

    result = subprocess.run(
        [str(ENTRYPOINT), "turn-start", "--token", "unregistered-test-token"],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    log_dir = tmp_path / (override or DEFAULT_LOG_DIR)
    assert "turn start ignored unknown token=unregistered-test-token" in (
        log_dir / "events.log"
    ).read_text()
    assert not (tmp_path / "projects/agent_command_center").exists()
    if override is not None:
        assert not (tmp_path / DEFAULT_LOG_DIR).exists()
    print(None)
