"""Public checks for the tracker commands that run without Python."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from rust_tools import tool_path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = '#!/bin/bash\nprintf "%s|" "$@" > "$HOME/engine"\necho answer\nexit 3\n'


def run(home: Path, *words: str, program: str = "native") -> subprocess.CompletedProcess:
    """Run one tracker command in an isolated home.

    Parameters: home - isolated home; words - command line; program - native, or python for the Python entry point.
    Returns: the completed process.
    """
    print(f"home={home} words={words} program={program}")
    native = str(tool_path("acc-tracker"))
    command = [native] if program == "native" else [sys.executable, str(ROOT / "scripts/codex-agent-tracker")]
    env = {"HOME": str(home), "PATH": os.environ["PATH"], "ACC_TRACKER_STATE_DIR": str(home), "ACC_LOG_DIR": str(home / "log"), "LANG": "C.UTF-8"}
    result = subprocess.run([*command, *words], env=env, capture_output=True, text=True, timeout=60)
    print(result)
    return result


def save(home: Path, **fields: object) -> None:
    """Write an agent table of the current boot.

    Parameters: home - isolated home; fields - content of the table.
    Returns: None.
    """
    print(f"home={home} fields={fields}")
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    (home / "state.json").write_text(json.dumps({"boot_id": boot, **fields}))
    print(None)


def load(home: Path) -> dict:
    """Read the agent table.

    Parameters: home - isolated home.
    Returns: its content.
    """
    print(f"home={home}")
    result = json.loads((home / "state.json").read_text())
    print(result)
    return result


@pytest.mark.parametrize("program", ["native", "python"])
def test_queue_commands(tmp_path, program):
    """List, cancel, retry and clear queue items, and report unknown ones.

    Parameters: tmp_path - isolated home; program - entry point.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program}")
    item = {"prompt": "x" * 91, "project_name": "Demo", "created_at": "today"}
    save(tmp_path, qwen_queue=[{**item, "id": "a", "status": "queued"}, {**item, "id": "b", "status": "failed", "token": "t"}])
    listed = run(tmp_path, "queue", "list", program=program)
    assert listed.stdout.splitlines()[:2] == ["- a [queued] Demo today", "  " + "x" * 87 + "..."]
    assert run(tmp_path, "queue", "cancel", "a", program=program).stdout == "Cancelled a.\n"
    assert run(tmp_path, "queue", "retry", "b", program=program).stdout == "Requeued b.\n"
    first, second = load(tmp_path)["qwen_queue"]
    assert first["status"] == "cancelled" and first["finished_at"]
    assert second["status"] == "queued" and second["token"] is None
    for action, message in (("cancel", "No queued item found for zz."), ("retry", "No retryable item found for zz.")):
        missing = run(tmp_path, "queue", action, "zz", program=program)
        assert missing.returncode == 1 and message in missing.stderr
    assert run(tmp_path, "queue", "clear-done", program=program).stdout == "Removed 1 completed queue item(s).\n"
    assert [item["id"] for item in load(tmp_path)["qwen_queue"]] == ["b"]
    run(tmp_path, "reset", program=program)
    assert run(tmp_path, "queue", "list", program=program).stdout == "Local queue is empty.\n"
    print(None)


def test_child_pid_shutdown_and_reset(tmp_path):
    """Change the agent table, and let only reset replace a damaged one.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    save(tmp_path, agents={"t": {"kind": "codex", "pid": 1}}, shutdown_requested=True)
    assert run(tmp_path, "set-child-pid", "--token", "t", "--pid", "42").returncode == 0
    assert run(tmp_path, "set-child-pid", "--token", "other", "--pid", "42").returncode == 1
    assert run(tmp_path, "cancel-shutdown").stdout == "Shutdown request cancelled.\n"
    state = load(tmp_path)
    assert state["agents"]["t"]["child_pid"] == 42 and state["shutdown_requested"] is False
    assert "Cleared 1 tracked session(s) and 0 queue item(s)" in run(tmp_path, "reset").stdout
    assert load(tmp_path)["agents"] == {}
    (tmp_path / "state.json").write_text("{damaged")
    assert run(tmp_path, "cancel-shutdown").returncode == 1
    assert (tmp_path / "state.json").read_text() == "{damaged"
    assert run(tmp_path, "reset").returncode == 0
    assert load(tmp_path)["pending_qwen_interrupts"] == {}
    print(None)


@pytest.mark.parametrize("program", ["native", "python"])
@pytest.mark.parametrize("words, sent, answer", [
    (["speed"], "speed|", 3),
    (["speed", "1.25"], "speed|1.25|", 3),
    (["volume", "80%"], "volume|80%|", 3),
    (["silent", "on", "--voice", "v", "--codex-home", "/c"], "silent|on|--voice|v|--codex-home|/c|", 3),
    (["silent", "--codex-home", "/c"], "silent|toggle|--voice|af_sky|--codex-home|/c|", 3),
    (["voice", "--text", "GPT 6.2 ok.", "--voice", "v", "--codex-home", "/c", "--no-play"],
     "voice|--text|GPT 6 point 2 ok.|--voice|v|--codex-home|/c|--no-play|", 0),
    (["clarify", "--voice", "v", "--codex-home", "/c", "--question", "Why?"],
     "clarify|--voice|v|--codex-home|/c|--project-name||--project-path||", 0),
])
def test_speech_commands(tmp_path, program, words, sent, answer):
    """Pass settings with their answer, and speech without output, to the engine.

    Parameters: tmp_path - isolated home; program - entry point; words - command; sent - engine arguments; answer - exit status.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program} words={words} sent={sent} answer={answer}")
    assert run(tmp_path, *words, program=program).returncode == 0
    engine = tmp_path / ".local/bin/agent-tts"
    engine.parent.mkdir(parents=True)
    engine.write_text(ENGINE)
    engine.chmod(0o755)
    done = run(tmp_path, *words, program=program)
    assert (done.returncode, done.stdout) == (answer, "answer\n" if answer else "")
    assert (tmp_path / "engine").read_text() == sent
    print(None)


def test_other_lines_reach_python(tmp_path):
    """Leave help and wrong arguments to the Python program.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    shown = run(tmp_path, "queue", "cancel", "-h")
    assert shown.returncode == 0 and "usage:" in shown.stdout
    wrong = run(tmp_path, "speed", "1", "2")
    assert wrong.returncode == 2 and "unrecognized arguments" in wrong.stderr
    print(None)
