"""Public detached tracker launches with isolated subprocesses."""

import subprocess
import sys
from unittest.mock import patch

import tracker_sessions as sessions


def test_detached_commands(tmp_path):
    """Preserve capture arguments and literal session IDs across delayed title attempts.
    Parameters: tmp_path - isolated executable directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}", file=sys.stderr)
    tracker = tmp_path / "tracker's test"
    tracker.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> "$0.log"\n')
    tracker.chmod(0o700)
    sid = "test ' $HOME"
    with patch.object(subprocess, "Popen") as spawn:
        sessions.spawn_detached_title_reassert(" ", tracker_executable=str(tracker))
        sessions.spawn_detached_runtime_session_id_capture(
            tracker_executable="", kind="codex", project_path="/project", tmux_name="pane",
        )
        spawn.assert_not_called()
        sessions.spawn_detached_runtime_session_id_capture(
            tracker_executable=str(tracker), kind="codex", project_path="/project", tmux_name="pane",
        )
        assert spawn.call_args.args[0] == [
            str(tracker), "capture-runtime-session-id", "--kind", "codex", "--project",
            "/project", "--tmux-name", "pane", "--attempts", "12", "--interval", "5.0",
        ]
        sessions.spawn_detached_title_reassert(sid, delays_seconds=(0, 0), tracker_executable=str(tracker))
        assert spawn.call_count == 2
        for call in spawn.call_args_list:
            assert call.kwargs == dict(
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True,
            )
    subprocess.run(spawn.call_args.args[0], check=True, timeout=5)
    assert tracker.with_suffix(".log").read_text().splitlines() == ["reassert-session-title", sid] * 2
    print(None, file=sys.stderr)
