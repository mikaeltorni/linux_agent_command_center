"""test_acc_cli_windows checks: wait scenarios (split from tests/test_acc_cli_windows.py)."""

from __future__ import annotations
from acc_cli_windows import assign_in_progress_ids, identify_cli_windows

from test_acc_cli_windows_common import _publish_display_ids


def test_id_selector_parses_two_and_four():
    """Check that 2,4 is the display ids two and four.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from acc_cli_windows import parse_cli_window_selector

    assert parse_cli_window_selector("2,4") == ("ids", (2, 4))
    assert parse_cli_window_selector("all") == ("all", ())
    assert parse_cli_window_selector("WS1-8") == ("workspaces", (1, 8))
    assert parse_cli_window_selector("ws1-2") == ("workspaces", (1, 2))
    assert parse_cli_window_selector("WS8-1") is None
    assert parse_cli_window_selector("") is None
    assert parse_cli_window_selector("2,x") is None
    print(None)


def test_acc_w_exits_zero_only_when_selected_instances_are_done(tmp_path, monkeypatch):
    """Exit 0 for ids 2 and 4 only after both instances are recorded done.

    Parameters: tmp_path - pytest temporary directory; monkeypatch - pytest
        environment patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import time

    from acc_cli_windows import DONE_ENV_NAME, finish_selected_cli_windows

    monkeypatch.setenv(DONE_ENV_NAME, "")
    env_file = tmp_path / "env"
    env_file.write_text(f"export {DONE_ENV_NAME}='id-2'\n", encoding="utf-8")
    _publish_display_ids(tmp_path, (
        {"instance_id": "id-0", "display_id": 0, "note_id": "id-0"},
        {"instance_id": "id-2", "display_id": 2, "note_id": "id-2"},
        {"instance_id": "id-4", "display_id": 4, "note_id": "id-4"},
    ))
    started = time.monotonic()
    waiting = finish_selected_cli_windows(
        (2, 4),
        state_dir=tmp_path,
        env_file=env_file,
    )
    assert waiting == 1
    assert time.monotonic() - started < 1
    env_file.write_text(f"export {DONE_ENV_NAME}='id-2,id-4'\n", encoding="utf-8")
    finished = finish_selected_cli_windows(
        (2, 4),
        state_dir=tmp_path,
        env_file=env_file,
    )
    assert finished == 0
    missing = finish_selected_cli_windows(
        (2, 9),
        state_dir=tmp_path,
        env_file=env_file,
    )
    assert missing == 1
    print(None)


def test_wait_follows_the_snapshotted_instance_not_a_reused_display_id(tmp_path):
    """Keep waiting when a new window reuses the display id of the one we chose.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from acc_cli_windows import (
        DONE_ENV_NAME,
        parse_cli_window_selector,
        publish_cli_window_ids,
        cli_window_ids_path,
        wait_for_selected_cli_windows,
    )

    env_file = tmp_path / "env"
    env_file.write_text(f"export {DONE_ENV_NAME}=''\n", encoding="utf-8")
    rows = (
        {"instance_id": "old-2", "display_id": 2, "note_id": "old-2"},
        {"instance_id": "old-4", "display_id": 4, "note_id": "old-4"},
    )
    publish_cli_window_ids(rows, cli_window_ids_path(tmp_path))
    calls = {"count": 0}

    def release(seconds):
        """Record the original instances only after a reused id is already done.

        Parameters: seconds - poll delay requested by the wait.
        Returns: None.
        """
        print(f"seconds={seconds}")
        calls["count"] += 1
        if calls["count"] == 1:
            publish_cli_window_ids((
                {"instance_id": "new-2", "display_id": 2, "note_id": "new-2"},
                {"instance_id": "old-4", "display_id": 4, "note_id": "old-4"},
            ), cli_window_ids_path(tmp_path))
            env_file.write_text(
                f"export {DONE_ENV_NAME}='new-2,old-4'\n",
                encoding="utf-8",
            )
        else:
            env_file.write_text(
                f"export {DONE_ENV_NAME}='new-2,old-4,old-2'\n",
                encoding="utf-8",
            )
        print(None)

    code = wait_for_selected_cli_windows(
        parse_cli_window_selector("2,4"),
        state_dir=tmp_path,
        env_file=env_file,
        poll_seconds=0.2,
        sleep=release,
    )
    assert code == 0
    assert calls["count"] >= 2
    print(None)


def test_all_and_workspace_range_wait_for_matching_in_progress_windows(tmp_path, capsys):
    """Wait for every in-progress window, or only the windows on a workspace range.

    Parameters: tmp_path - pytest temporary directory; capsys - pytest stdout
        and stderr capture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} capsys={capsys}")
    from acc_cli_windows import (
        DONE_ENV_NAME,
        NO_IN_PROGRESS_MESSAGE,
        parse_cli_window_selector,
        publish_cli_window_ids,
        cli_window_ids_path,
        wait_for_selected_cli_windows,
    )

    env_file = tmp_path / "env"
    env_file.write_text(f"export {DONE_ENV_NAME}=''\n", encoding="utf-8")
    publish_cli_window_ids((
        {"instance_id": "desk-0", "display_id": 0, "note_id": "desk-0", "desktop": 0},
        {"instance_id": "desk-7", "display_id": 1, "note_id": "desk-7", "desktop": 7},
        {"instance_id": "desk-8", "display_id": 2, "note_id": "desk-8", "desktop": 8},
    ), cli_window_ids_path(tmp_path))
    slept = {"count": 0}

    def reject_sleep(seconds):
        """Record a poll that an empty selection must not request.

        Parameters: seconds - poll delay that must not be requested.
        Returns: None.
        """
        print(f"seconds={seconds}")
        slept["count"] += 1
        print(None)

    capsys.readouterr()
    empty = wait_for_selected_cli_windows(
        parse_cli_window_selector("all"),
        state_dir=tmp_path / "missing",
        env_file=env_file,
        sleep=reject_sleep,
    )
    empty_out = capsys.readouterr().out
    assert empty == 1
    assert slept["count"] == 0
    assert NO_IN_PROGRESS_MESSAGE in empty_out
    calls = {"count": 0}

    def release(seconds):
        """Mark the snapshotted instances done after the wait has started.

        Parameters: seconds - poll delay requested by the wait.
        Returns: None.
        """
        print(f"seconds={seconds}")
        calls["count"] += 1
        env_file.write_text(
            f"export {DONE_ENV_NAME}='desk-0,desk-7,desk-8'\n",
            encoding="utf-8",
        )
        print(None)

    code = wait_for_selected_cli_windows(
        parse_cli_window_selector("all"),
        state_dir=tmp_path,
        env_file=env_file,
        sleep=release,
    )
    assert code == 0
    assert calls["count"] == 1
    env_file.write_text(f"export {DONE_ENV_NAME}='desk-8'\n", encoding="utf-8")
    outside = {"count": 0}

    def release_range(seconds):
        """Mark only the workspace-range instances done.

        Parameters: seconds - poll delay requested by the wait.
        Returns: None.
        """
        print(f"seconds={seconds}")
        outside["count"] += 1
        env_file.write_text(
            f"export {DONE_ENV_NAME}='desk-0,desk-7'\n",
            encoding="utf-8",
        )
        print(None)

    ranged = wait_for_selected_cli_windows(
        parse_cli_window_selector("WS1-8"),
        state_dir=tmp_path,
        env_file=env_file,
        sleep=release_range,
    )
    assert ranged == 0
    assert outside["count"] == 1
    print(None)


def test_acc_w_command_continues_only_for_finished_ids(tmp_path):
    """Run the dispatcher w command for a finished id list and an unfinished one.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import json
    import os
    import subprocess
    import sys
    import time
    from pathlib import Path

    from acc_cli_windows import cli_window_ids_path, publish_cli_window_ids

    root = Path(__file__).resolve().parent.parent
    env_file = tmp_path / "env"
    env_file.write_text("export ACC_CLI_WINDOW_DONE='id-2,id-4'\n", encoding="utf-8")
    publish_cli_window_ids((
        {"instance_id": "id-2", "display_id": 2, "note_id": "id-2", "desktop": 0, "x": 1, "y": 2},
        {"instance_id": "id-4", "display_id": 4, "note_id": "id-4", "desktop": 1, "x": 3, "y": 4},
    ), cli_window_ids_path(tmp_path))
    snapshot = {
        "by_note_id": {
            "id-2": {
                "phase": "RUNNING",
                "phase_reason": "in-flight-footer",
                "tmux_name": "acc-codex-2",
                "project_path": "/tmp/demo",
                "task_time_estimate": {
                    "status": "learning",
                    "label": "learning time estimates",
                    "remaining_seconds": None,
                },
            },
            "id-4": {
                "phase": "RUNNING",
                "task_time_estimate": {
                    "status": "unavailable",
                    "label": "",
                    "remaining_seconds": None,
                },
            },
        }
    }
    (tmp_path / "agent_status_snapshot.json").write_text(
        json.dumps(snapshot),
        encoding="utf-8",
    )
    child_env = os.environ.copy()
    child_env["CODEX_AGENT_TRACKER_STATE_DIR"] = str(tmp_path)
    child_env["AGENT_COMMAND_CENTER_STATE_DIR"] = str(tmp_path)
    child_env["ACC_CLI_WINDOW_ENV_FILE"] = str(env_file)
    child_env.pop("ACC_CLI_WINDOW_DONE", None)
    script = root / "scripts" / "codex-agent-tracker"
    started = time.monotonic()
    done = subprocess.run(
        [sys.executable, str(script), "w", "2,4"],
        cwd=tmp_path,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    finished_elapsed = time.monotonic() - started
    assert done.returncode == 0
    assert finished_elapsed < 3
    assert "id=2" in done.stdout
    assert "estimate=learning" in done.stdout
    assert "label=learning time estimates" in done.stdout
    assert "id=4" in done.stdout
    assert "estimate=unavailable" in done.stdout
    assert "no instances detected" not in done.stdout
    assert "no instances detected" not in done.stderr
    env_file.write_text("export ACC_CLI_WINDOW_DONE='id-2'\n", encoding="utf-8")
    started = time.monotonic()
    pending = subprocess.Popen(
        [sys.executable, str(script), "w", "2,4"],
        cwd=tmp_path,
        env=child_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    time.sleep(0.4)
    assert pending.poll() is None
    marked = time.monotonic()
    env_file.write_text("export ACC_CLI_WINDOW_DONE='id-2,id-4'\n", encoding="utf-8")
    stdout, stderr = pending.communicate(timeout=12)
    assert pending.returncode == 0
    assert time.monotonic() - marked < 3
    assert "no instances detected" not in stdout
    assert "no instances detected" not in stderr
    missing = subprocess.run(
        [sys.executable, str(script), "w"],
        cwd=tmp_path,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    extra = subprocess.run(
        [sys.executable, str(script), "w", "2,4", "extra"],
        cwd=tmp_path,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert missing.returncode != 0
    assert extra.returncode != 0
    refusal = "no instances detected that are in progress with these ids, or at all"
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    empty_env = child_env.copy()
    empty_env["CODEX_AGENT_TRACKER_STATE_DIR"] = str(empty_dir)
    empty_env["AGENT_COMMAND_CENTER_STATE_DIR"] = str(empty_dir)
    started = time.monotonic()
    none_at_all = subprocess.run(
        [sys.executable, str(script), "w", "all"],
        cwd=empty_dir,
        env=empty_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert none_at_all.returncode != 0
    assert refusal in none_at_all.stdout
    assert time.monotonic() - started < 2
    started = time.monotonic()
    missing_id = subprocess.run(
        [sys.executable, str(script), "w", "9"],
        cwd=tmp_path,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert missing_id.returncode != 0
    assert refusal in missing_id.stdout
    assert time.monotonic() - started < 2
    started = time.monotonic()
    outside = subprocess.run(
        [sys.executable, str(script), "w", "WS8-8"],
        cwd=tmp_path,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert outside.returncode != 0
    assert refusal in outside.stdout
    assert time.monotonic() - started < 2
    print(None)


def test_acc_w_blocks_following_shell_command_until_all_selected_finish(tmp_path):
    """Keep the next shell command blocked until both selected instances finish.

    Parameters: tmp_path - isolated tracker state and marker directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import os
    import subprocess
    import sys
    import time
    from pathlib import Path

    from acc_cli_windows import cli_window_ids_path, publish_cli_window_ids

    env_file = tmp_path / "env"
    env_file.write_text("export ACC_CLI_WINDOW_DONE=''\n", encoding="utf-8")
    publish_cli_window_ids((
        {"instance_id": "first", "display_id": 2, "in_progress": True},
        {"instance_id": "second", "display_id": 4, "in_progress": True},
    ), cli_window_ids_path(tmp_path))
    env = os.environ.copy()
    env.update(CODEX_AGENT_TRACKER_STATE_DIR=str(tmp_path),
               AGENT_COMMAND_CENTER_STATE_DIR=str(tmp_path),
               ACC_CLI_WINDOW_ENV_FILE=str(env_file))
    env.pop("ACC_CLI_WINDOW_DONE", None)
    script = Path(__file__).resolve().parent.parent / "scripts" / "codex-agent-tracker"
    marker = tmp_path / "next-command"
    process = subprocess.Popen(
        ["bash", "-c", '"$1" "$2" w 2,4 && touch "$3"', "test", sys.executable, str(script), str(marker)],
        cwd=tmp_path, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(0.7)
        assert process.poll() is None and not marker.exists()
        env_file.write_text("export ACC_CLI_WINDOW_DONE='first'\n", encoding="utf-8")
        time.sleep(0.7)
        assert process.poll() is None and not marker.exists()
        env_file.write_text("export ACC_CLI_WINDOW_DONE='first,second'\n", encoding="utf-8")
        assert process.wait(timeout=3) == 0
        assert marker.exists()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
    print(None)
