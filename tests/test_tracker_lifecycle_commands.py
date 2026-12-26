"""Public checks for native tracker lifecycle registration."""

import os

import pytest

from test_tracker_commands import load, run, save


@pytest.mark.parametrize("program", ["standalone", "python"])
def test_start_registers_agent(tmp_path, program):
    """Register complete metadata, environment fallbacks and quiet defaults.
    Parameters: tmp_path - isolated tracker root; program - public tracker entrypoint.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program}")
    save(tmp_path, agents={"stale": {"pid": 2147483647, "label": "Gone"}})
    overrides = {
        "ACC_MODEL_NAME": "Env Model",
        "ACC_FEATURE_KEY": "feature-env",
        "ACC_CODEX_INSTANCE": "4",
        "KBW_IN_PROGRESS_NOTE_ID": "note-env",
        "KBW_NOTES_FILE": "/tmp/notes-env.json",
    }
    words = [
        "start", "--token", "run", "--label", "Visible", "--kind", "vibe", "--pid", str(os.getpid()),
        "--cwd", "/tmp", "--command", "codex fix bug", "--voice", "af_sky", "--codex-home", "/custom",
        "--lmstudio-model", "local", "--project-path", "/repo", "--project-name", "Demo",
        "--completion-message", "Done", "--instance-number", "3", "--agent-display", "Custom",
        "--queue-id", "q", "--followup-chain", "yes", "--kitty-window-id", "7", "--terminal-device", "/dev/pts/1",
    ]
    result = run(tmp_path, *words, program=program, env_overrides=overrides)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "Tracking Visible.\n"
    state = load(tmp_path)
    assert "stale" not in state["agents"]
    row = state["agents"]["run"]
    expected = {
        "token": "run", "label": "Visible", "kind": "vibe", "pid": os.getpid(),
        "cwd": "/tmp", "command": "codex fix bug", "voice": "af_sky", "codex_home": "/custom",
        "lmstudio_model": "local", "model_name": "Env Model", "project_path": "/repo", "project_name": "Demo",
        "completion_message": "Done", "feature_key": "feature-env", "phrase_automation_note_id": "note-env",
        "phrase_automation_notes_file": "/tmp/notes-env.json", "codex_instance": "4", "task_description": "fix bug",
        "instance_number": "3", "agent_display": "Custom", "queue_id": "q", "followup_chain": True,
        "kitty_window_id": "7", "terminal_device": "/dev/pts/1", "active_turn": False,
        "active_started_at": "", "active_turn_id": "", "show_until": None,
    }
    for key, value in expected.items():
        assert row[key] == value, key
    assert row["started_at"]
    quiet = run(tmp_path, "start", "--token", "run", "--label", "Visible", "--kind", "vibe",
                "--pid", str(os.getpid()), "--quiet", program=program)
    assert quiet.returncode == 0 and quiet.stdout == ""
    row = load(tmp_path)["agents"]["run"]
    assert row["codex_home"] == str(tmp_path / ".codex")
    assert row["agent_display"] == "Mistral Vibe"
    assert row["model_name"] == "" and row["feature_key"] == "" and row["followup_chain"] is False
    before = (tmp_path / "state.json").read_text()
    for invalid in (
        ["start", "--token", "run", "--kind", "vibe", "--pid", str(os.getpid())],
        ["start", "--token", "run", "--label", "Visible", "--kind", "vibe", "--pid", "bad"],
    ):
        rejected = run(tmp_path, *invalid, program=program)
        assert rejected.returncode == 2
        assert (tmp_path / "state.json").read_text() == before
    print(None)


@pytest.mark.parametrize("program", ["standalone", "python"])
def test_start_keeps_damaged_state(tmp_path, program):
    """Refuse registration without replacing an unreadable agent table.
    Parameters: tmp_path - isolated tracker root; program - public tracker entrypoint.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program}")
    path = tmp_path / "state.json"
    path.write_text("{damaged")
    result = run(tmp_path, "start", "--token", "run", "--label", "Visible", "--kind", "vibe",
                 "--pid", str(os.getpid()), program=program)
    assert result.returncode == 1
    assert "is damaged and was kept" in result.stderr
    assert "Traceback" not in result.stderr
    assert path.read_text() == "{damaged"
    print(None)
