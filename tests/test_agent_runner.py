"""End-to-end tests for the native process that waits for a tracked agent."""

import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

import pytest

from rust_tools import tool_path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
AGENT = """#!/bin/bash
trap 'echo interrupted > "$OUT/interrupted"' INT
printf '%s\\n' "$@" > "$OUT/arguments"
env > "$OUT/environment"
touch "$OUT/ready"
while [ ! -e "$OUT/exit" ]; do sleep 0.05; done
[ "$(cat "$OUT/exit")" = signal ] && kill -TERM $$
exit "$(cat "$OUT/exit")"
"""


@pytest.fixture
def installed(tmp_path):
    """Lay out an installed tracker with an isolated home and a fake agent.

    Parameters: tmp_path - test directory.
    Returns: yields a function that starts a tracked run and gives its process and output directory.
    """
    print(f"tmp_path={tmp_path}")
    binaries, out = tmp_path / "bin", tmp_path / "out"
    shutil.copytree(SCRIPTS, binaries, ignore=shutil.ignore_patterns("__pycache__"))
    program = tool_path("acc-agent-run")
    for tool in (program, program.with_name("libacc_tools.so")):
        shutil.copy2(tool, binaries / tool.name)
    out.mkdir()
    errors, started = out / "errors", []
    agent = tmp_path / "agent"
    agent.write_text(AGENT, encoding="utf-8")
    agent.chmod(0o755)
    subprocess.run(["git", "init", "-q", tmp_path / "project"], check=True)
    environment = {key: value for key, value in os.environ.items() if not key.startswith(("ACC_", "ATTS_", "TMUX"))}
    environment.update(HOME=str(tmp_path / "home"), OUT=str(out), ACC_TRACKER_STATE_DIR=str(tmp_path / "state"),
                       PATH="/usr/bin:/bin", OPENCODE_MODEL="anthropic/claude-opus")
    (tmp_path / "home").mkdir()

    def start(kind: str, command: list[str] | None = None) -> tuple[subprocess.Popen, Path]:
        """Start one tracked run.

        Parameters: kind - agent kind; command - agent argv, or None for the fake agent.
        Returns: the wrapper process and the fake agent's output directory.
        """
        print(f"kind={kind}")
        process = subprocess.Popen(
            [sys.executable, binaries / "codex-agent-tracker", "session-exec", "--kind", kind,
             "--project", tmp_path / "project", "--env-json", "{}", "--", *(command or [str(agent), "two words", "--flag"])],
            env=environment, start_new_session=True, stdout=subprocess.DEVNULL, stderr=errors.open("w"))
        started.append(process)
        print(f"pid={process.pid}")
        return process, out

    print("installed=<function>")
    yield start
    for process in started:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    print(None)


def wait_for(path: Path) -> None:
    """Wait until a file exists.

    Parameters: path - expected file.
    Returns: None.
    """
    print(f"path={path}")
    deadline = time.monotonic() + 20
    while not path.exists():
        assert time.monotonic() < deadline, path
        time.sleep(0.02)
    print(None)


def agents(out: Path) -> dict:
    """Read the runs registered in the tracker state.

    Parameters: out - output directory beside the state directory.
    Returns: registered runs by token.
    """
    print(f"out={out}")
    result = json.loads((out.parent / "state/state.json").read_text())["agents"]
    print(f"agents={sorted(result)}")
    return result


@pytest.mark.parametrize("kind", ["claude", "cline", "grok", "opencode", "vibe", "antigravity"])
def test_run_is_tracked_and_finished(installed, kind):
    """The runner keeps the registered process ID, passes the argv and records the end.

    Parameters: installed - run starter; kind - agent kind.
    Returns: None.
    """
    print(f"kind={kind}")
    process, out = installed(kind)
    wait_for(out / "ready")
    (token, agent), = agents(out).items()
    assert agent["pid"] == process.pid
    assert Path(f"/proc/{process.pid}/exe").readlink().name == "acc-agent-run"
    assert {"two words", "--flag"} <= set((out / "arguments").read_text().splitlines())
    environment = (out / "environment").read_text().splitlines()
    assert f"ACC_RUN_ID={token}" in environment and "ATTS_LIFECYCLE_TRACKED=1" in environment
    (out / "exit").write_text("7")
    assert process.wait(timeout=20) == 7
    assert agents(out) == {}
    print(None)


def test_interrupt_reaches_only_the_agent(installed):
    """Ctrl+C is the agent's decision; the run stays tracked until the agent ends.

    Parameters: installed - run starter.
    Returns: None.
    """
    print("installed=<function>")
    process, out = installed("claude")
    wait_for(out / "ready")
    time.sleep(0.1)
    os.killpg(process.pid, signal.SIGINT)
    wait_for(out / "interrupted")
    time.sleep(0.6)
    assert process.poll() is None and len(agents(out)) == 1
    (out / "exit").write_text("signal")
    assert process.wait(timeout=20) == 128 + signal.SIGTERM
    assert agents(out) == {}
    print(None)


def test_missing_agent_is_reported_and_finished(installed):
    """An agent that cannot start gives status 127, a message and no leftover run.

    Parameters: installed - run starter.
    Returns: None.
    """
    print("installed=<function>")
    process, out = installed("claude", ["/nonexistent/agent"])
    assert process.wait(timeout=20) == 127
    assert "cannot start /nonexistent/agent" in (out / "errors").read_text()
    assert agents(out) == {}
    print(None)


def test_wrong_usage_exits_with_two():
    """Missing arguments print the usage and start nothing.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    done = subprocess.run([tool_path("acc-agent-run"), "tracker", "token"], capture_output=True, text=True)
    assert done.returncode == 2 and "usage:" in done.stderr
    print(None)
