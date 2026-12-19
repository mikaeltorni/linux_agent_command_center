"""test_acc_cli_windows checks: done_records scenarios (split from tests/test_acc_cli_windows.py)."""

from __future__ import annotations
from acc_cli_windows import assign_in_progress_ids, identify_cli_windows

from test_acc_cli_windows_common import _publish_display_ids


def test_installers_copy_the_cli_window_module():
    """Check that both installers deploy the module the outline helper imports.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    for relative in ("lib/codex_agent_tracker.sh", "scripts/install_standalone.sh"):
        source = (root / relative).read_text(encoding="utf-8")
        assert '"$bin_dir/acc_cli_windows.py"' in source, relative
    print(None)


def test_done_instance_is_recorded_once_and_keeps_other_env_lines(tmp_path, monkeypatch):
    """Record a finished instance once and leave unrelated exports in place.

    Parameters: tmp_path - pytest temporary directory; monkeypatch - pytest
        environment patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from acc_cli_windows import (
        DONE_ENV_NAME,
        parse_done_instance_ids,
        remember_finished_cli_windows,
    )

    monkeypatch.setenv(DONE_ENV_NAME, "")
    env_file = tmp_path / "env"
    env_file.write_text("export ACC_KEEP='stay'\n", encoding="utf-8")
    first = remember_finished_cli_windows(
        ({"note_id": "it's", "phase": "DONE"}, {"note_id": "still", "phase": "RUNNING"}),
        state_dir=tmp_path,
        env_file=env_file,
    )
    assert first == ("it's",)
    text = env_file.read_text(encoding="utf-8")
    assert "export ACC_KEEP='stay'" in text
    assert text.count(f"export {DONE_ENV_NAME}=") == 1
    assert parse_done_instance_ids(text) == ("it's",)
    second = remember_finished_cli_windows(
        ({"note_id": "it's", "phase": "DONE"}, {"note_id": "still", "phase": "RUNNING"}),
        state_dir=tmp_path,
        env_file=env_file,
    )
    assert second == ("it's",)
    assert env_file.read_text(encoding="utf-8").count(f"export {DONE_ENV_NAME}=") == 1
    print(None)


def test_running_window_is_not_recorded_done(tmp_path, monkeypatch):
    """Leave the env record empty while every window is still in progress.

    Parameters: tmp_path - pytest temporary directory; monkeypatch - pytest
        environment patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from acc_cli_windows import DONE_ENV_NAME, remember_finished_cli_windows

    monkeypatch.setenv(DONE_ENV_NAME, "")
    env_file = tmp_path / "env"
    recorded = remember_finished_cli_windows(
        ({"note_id": "busy", "phase": "RUNNING"},),
        state_dir=tmp_path,
        env_file=env_file,
    )
    assert recorded == ()
    assert not env_file.exists()
    print(None)


def test_vanished_in_progress_window_is_recorded_done(tmp_path, monkeypatch):
    """Record an instance that was in progress and then left the live set.

    Parameters: tmp_path - pytest temporary directory; monkeypatch - pytest
        environment patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from acc_cli_windows import DONE_ENV_NAME, remember_finished_cli_windows

    monkeypatch.setenv(DONE_ENV_NAME, "")
    env_file = tmp_path / "env"
    env_file.write_text("export OTHER=1\n", encoding="utf-8")
    staying = remember_finished_cli_windows(
        ({"note_id": "live-note", "phase": "RUNNING"},),
        state_dir=tmp_path,
        env_file=env_file,
    )
    assert staying == ()
    recorded = remember_finished_cli_windows(
        (),
        state_dir=tmp_path,
        env_file=env_file,
    )
    assert recorded == ("live-note",)
    again = remember_finished_cli_windows((), state_dir=tmp_path, env_file=env_file)
    assert again == ("live-note",)
    text = env_file.read_text(encoding="utf-8")
    assert "export OTHER=1" in text
    assert text.count(f"export {DONE_ENV_NAME}=") == 1
    print(None)


def test_pytest_guard_does_not_touch_the_user_env_file(tmp_path, monkeypatch):
    """Skip the user's tracker env file when pytest has no env override.

    Parameters: tmp_path - pytest temporary directory; monkeypatch - pytest
        environment patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import os
    from pathlib import Path

    from acc_cli_windows import cli_window_env_path, remember_finished_cli_windows

    monkeypatch.delenv("ACC_CLI_WINDOW_ENV_FILE", raising=False)
    assert os.environ.get("PYTEST_CURRENT_TEST")
    assert cli_window_env_path() is None
    user_env = Path.home() / ".config" / "codex-agent-tracker" / "env"
    before = user_env.read_bytes() if user_env.is_file() else None
    remember_finished_cli_windows(
        ({"note_id": "should-not-land", "phase": "DONE"},),
        state_dir=tmp_path,
    )
    after = user_env.read_bytes() if user_env.is_file() else None
    assert before == after
    print(None)
