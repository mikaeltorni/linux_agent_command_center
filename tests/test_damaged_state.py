"""A damaged agent table is reported and kept, and agents keep running."""

import json
import os
from pathlib import Path
import subprocess
import time

import pytest

TRACKER = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
DAMAGED = '{"agents": {"a": '


@pytest.fixture
def environment(tmp_path):
    """Prepare an isolated home whose agent table is damaged.

    Parameters: tmp_path - isolated home.
    Returns: the environment for tracker commands.
    """
    print(f"tmp_path={tmp_path}")
    (tmp_path / "state.json").write_text(DAMAGED, encoding="utf-8")
    result = {key: value for key, value in os.environ.items() if not key.startswith("ACC_")}
    result |= {"HOME": str(tmp_path), "ACC_TRACKER_STATE_DIR": str(tmp_path), "ACC_LOG_DIR": str(tmp_path / "log")}
    print("result=<environment>")
    return result


@pytest.mark.parametrize("arguments", (
    ["start", "--token", "t", "--label", "x", "--kind", "codex", "--pid", str(os.getpid())],
    ["finish", "--token", "t", "--status", "0"],
    ["turn-start", "--token", "t", "--turn-id", "1", "--prompt", "work"],
    ["turn-complete", "--token", "t", "--turn-id", "1"],
    ["status"],
), ids=lambda words: words[0])
def test_commands_report_and_keep_it(tmp_path, environment, arguments):
    """Refuse to replace the table; status 1 never blocks an agent's hook.

    Parameters: tmp_path - home; environment - tracker environment; arguments - command.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} environment=<environment> arguments={arguments}")
    done = subprocess.run([TRACKER, *arguments], env=environment, capture_output=True, text=True, timeout=30)
    assert done.returncode == 1, done.stderr
    assert "is damaged and was kept" in done.stderr
    assert "Traceback" not in done.stderr
    assert (tmp_path / "state.json").read_text(encoding="utf-8") == DAMAGED
    print(None)


@pytest.mark.parametrize("content", (None, "[]"))
def test_missing_or_foreign_table_starts_empty(tmp_path, environment, content):
    """Start with an empty table when there is nothing to lose.

    Parameters: tmp_path - home; environment - tracker environment; content - file text, or None for no file.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} environment=<environment> content={content}")
    state = tmp_path / "state.json"
    state.unlink()
    if content is not None:
        state.write_text(content, encoding="utf-8")
    done = subprocess.run([TRACKER, "status"], env=environment, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    assert json.loads(state.read_text(encoding="utf-8"))["agents"] == {}
    print(None)


def test_agent_runs_and_keeps_its_exit_status(tmp_path, environment):
    """Run the agent although neither its start nor its end can be recorded.

    Parameters: tmp_path - home; environment - tracker environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} environment=<environment>")
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    program = "import runpy, sys; n = runpy.run_path(sys.argv[1]); n['_exec_agent_command_impl']('codex', sys.argv[2], {}, ['sh', '-c', 'echo ran; exit 7'])"
    done = subprocess.run(
        ["python3", "-c", program, TRACKER, tmp_path], env=environment | {"PYTHONPATH": str(TRACKER.parent)},
        cwd=tmp_path, capture_output=True, text=True, timeout=30,
    )
    assert (done.returncode, "ran" in done.stdout) == (7, True), done.stderr
    assert (tmp_path / "state.json").read_text(encoding="utf-8") == DAMAGED
    print(None)


def test_monitor_waits_for_a_reset(tmp_path, environment):
    """Show the damage in the dashboard and recover when the table is replaced.

    Parameters: tmp_path - home; environment - tracker environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} environment=<environment>")
    screen = tmp_path / "screen"

    def shows(text):
        """Wait for text on the dashboard.

        Parameters: text - expected text.
        Returns: whether it appeared.
        """
        print(f"text={text}")
        deadline = time.monotonic() + 20
        while text not in screen.read_text(encoding="utf-8") and time.monotonic() < deadline:
            time.sleep(0.1)
        result = text in screen.read_text(encoding="utf-8")
        print(result)
        return result

    with screen.open("w") as output, subprocess.Popen(
        [TRACKER, "monitor"], env=environment, stdout=output, stderr=subprocess.DEVNULL,
    ) as monitor:
        try:
            assert shows("is damaged and was kept")
            assert (tmp_path / "state.json").read_text(encoding="utf-8") == DAMAGED
            (tmp_path / "state.json").unlink()
            assert shows("Agent Command Center - ")
        finally:
            monitor.terminate()
    print(None)


def test_explicit_reset_replaces_truncated_table(tmp_path, environment):
    """Allow only an explicit reset to replace truncated JSON.

    Parameters: tmp_path - isolated home; environment - tracker environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} environment=<environment>")
    from rust_tools import tool_path

    tool_path("acc-tracker")
    done = subprocess.run([TRACKER, "reset"], env=environment, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert state["agents"] == {}
    assert state["shutdown_requested"] is False
    print(None)
