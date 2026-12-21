"""Account switches preserve the attached pane and exact conversation."""

import subprocess
import json
import os
import pty
import shutil
import time
import uuid

import pytest

import tracker_sessions as sessions
from codex_account_instances import create_instance, run_instance_command


def test_reload_replaces_existing_pane_without_killing_session(tmp_path, monkeypatch):
    entry = sessions.record_session(
        kind="codex", project_path=str(tmp_path), project_name="test",
        summary="keep client", tmux_name="acc-codex-test",
        launch_command=["codex", "--yolo"], runtime_session_id="same-thread",
        tracker_executable="/bin/true", root=tmp_path,
    )
    monkeypatch.setattr(sessions, "tmux_has_session", lambda _name: True)
    commands = []

    def run(argv, **kwargs):
        commands.append(argv)
        assert "kill-session" not in argv
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(sessions.subprocess, "run", run)
    assert sessions.reload_session(entry["id"], root=tmp_path)
    respawn = next(command for command in commands if command[0] == "tmux")
    assert respawn[:4] == ["tmux", "respawn-pane", "-k", "-t"]
    assert respawn[4] == "=acc-codex-test:0.0"
    assert "same-thread" in respawn[-1]


def test_missing_transcript_leaves_registry_and_live_session_unchanged(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    create_instance(open_login=False)
    entry = sessions.record_session(
        kind="codex", project_path=str(tmp_path), project_name="test",
        summary="keep conversation", tmux_name="acc-codex-test",
        launch_env={"CODEX_HOME": str(tmp_path / ".codex")},
        runtime_session_id="missing-thread",
    )
    assert run_instance_command(
        ["retarget", "2", "--session", entry["id"]],
        reload_session_fn=lambda _sid: pytest.fail("must validate before reload"),
    ) == 2
    assert sessions.get_session(entry["id"]) == entry


def test_reload_invalid_metadata_does_not_interrupt_pane(tmp_path, monkeypatch):
    entry = sessions.record_session(
        kind="codex", project_path=str(tmp_path), project_name="test",
        summary="missing metadata", tmux_name="acc-codex-test", root=tmp_path,
    )
    monkeypatch.setattr(sessions, "tmux_has_session", lambda _name: True)
    monkeypatch.setattr(sessions.subprocess, "run", lambda *a, **k: pytest.fail("must not interrupt"))
    assert not sessions.reload_session(entry["id"], root=tmp_path)


def test_failed_retarget_restores_original_account_metadata(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    create_instance(open_login=False)
    transcript = tmp_path / ".codex/sessions/rollout-original.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text('{}\n')
    entry = sessions.record_session(
        kind="codex", project_path=str(tmp_path), project_name="test",
        summary="keep account", tmux_name="acc-codex-test",
        launch_env={"CODEX_HOME": str(tmp_path / ".codex")},
        runtime_session_id="original",
    )
    assert run_instance_command(
        ["retarget", "2", "--session", entry["id"]],
        reload_session_fn=lambda _sid: False,
    ) == 2
    assert sessions.get_session(entry["id"]) == entry


@pytest.mark.skipif(not shutil.which("tmux"), reason="tmux unavailable")
def test_real_tmux_reload_keeps_attached_client_and_pane(tmp_path, monkeypatch):
    """Use a private tmux server and a headless PTY; never touch user panes."""
    socket = "acc-retarget-test-" + uuid.uuid4().hex
    original_run = subprocess.run
    base = ["tmux", "-L", socket, "-f", "/dev/null"]
    master, slave = pty.openpty()
    client = None

    def run(argv, **kwargs):
        if argv[0] == "tmux":
            argv = base + argv[1:]
        return original_run(argv, **kwargs)

    monkeypatch.setattr(sessions.subprocess, "run", run)
    monkeypatch.setattr(sessions, "session_exec_argv", lambda *a: ["sleep", "30"])
    try:
        original_run(base + ["new-session", "-d", "-s", "acc-codex-test", "sleep 30"], check=True)
        client = subprocess.Popen(
            base + ["attach-session", "-t", "acc-codex-test"],
            stdin=slave, stdout=slave, stderr=slave, env={**os.environ, "TERM": "xterm"},
        )
        def query(format_string):
            return original_run(base + ["display-message", "-p", "-t", "acc-codex-test", format_string], capture_output=True, text=True, check=True).stdout.strip()
        for _ in range(50):
            if query("#{session_attached}") == "1":
                break
            time.sleep(0.02)
        assert query("#{session_attached}") == "1"
        identity = query("#{session_id}:#{pane_id}")
        entry = sessions.record_session(
            kind="codex", project_path=str(tmp_path), project_name="test",
            summary="attached", tmux_name="acc-codex-test",
            launch_command=["codex"], runtime_session_id="original", root=tmp_path,
        )
        assert sessions.reload_session(entry["id"], root=tmp_path)
        assert query("#{session_id}:#{pane_id}") == identity
        assert query("#{session_attached}") == "1"
        assert client.poll() is None
    finally:
        original_run(base + ["kill-server"], check=False, capture_output=True)
        if client is not None:
            client.wait(timeout=5)
        os.close(master)
        os.close(slave)


@pytest.mark.parametrize("event, goal_active, continues", [
    ("task_started", False, True),
    ("task_started", True, False),
    ("task_complete", False, False),
    ("turn_aborted", False, False),
])
def test_retarget_continues_only_an_open_turn(tmp_path, monkeypatch, event, goal_active, continues):
    """An account switch resumes work it cut off, and leaves settled threads idle.

    Parameters: tmp_path - isolated home; monkeypatch - fixture; event - last native turn event;
        goal_active - Codex resumes the goal itself; continues - whether a prompt is expected.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} event={event} "
          f"goal_active={goal_active} continues={continues}")
    monkeypatch.setenv("HOME", str(tmp_path))
    create_instance(open_login=False)
    thread = "01a29ad9-e1ec-7423-b190-150452228cbb"
    transcript = tmp_path / f".codex/sessions/2026/12/22/rollout-2026-12-22T01-05-00-{thread}.jsonl"
    transcript.parent.mkdir(parents=True)
    rows = [("session_meta", {"id": thread}), ("event_msg", {"type": "task_started", "turn_id": "turn-1"})]
    if event != "task_started":
        rows.append(("event_msg", {"type": event, "turn_id": "turn-1"}))
    transcript.write_text("".join(
        json.dumps({"timestamp": f"2026-12-21T23:13:0{index}.000Z", "type": kind, "payload": payload}) + "\n"
        for index, (kind, payload) in enumerate(rows)
    ))
    entry = sessions.record_session(
        kind="codex", project_path=str(tmp_path), project_name="test",
        summary="switch account", tmux_name="acc-codex-test",
        launch_command=["codex", "--yolo"], launch_env={"CODEX_HOME": str(tmp_path / ".codex")},
        runtime_session_id=thread,
    )
    monkeypatch.setattr("agent_status_publisher.codex_thread_has_active_goal", lambda _entry: goal_active)
    monkeypatch.setattr(sessions, "tmux_has_session", lambda _name: True)
    commands = []

    def run(argv, **_kwargs):
        """Record each command instead of touching a real pane.

        Parameters: argv - command; _kwargs - ignored subprocess options.
        Returns: a successful process result.
        """
        print(f"argv={argv} _kwargs={_kwargs}")
        commands.append(argv)
        result = subprocess.CompletedProcess(argv, 0, "", "")
        print(result)
        return result

    monkeypatch.setattr(sessions.subprocess, "run", run)

    assert run_instance_command(["retarget", "2", "--session", entry["id"]]) == 0
    respawn = next(command for command in commands if command[:2] == ["tmux", "respawn-pane"])
    assert thread in respawn[-1]
    assert ("Continue the interrupted turn" in respawn[-1]) is continues
    print(None)
