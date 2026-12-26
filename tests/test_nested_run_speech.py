"""Public regressions for agent CLIs that run inside another tracked agent."""

import json
import os
from pathlib import Path
import subprocess
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
TRACKER = ROOT / "scripts/codex-agent-tracker"
TOKEN = "claude-outer-run"


def write_executable(path: Path, body: str) -> Path:
    """Create a Bash program with the process name a scenario needs.

    Parameters: path - program location; body - Bash commands.
    Returns: the executable path.
    """
    print(f"path={path} body={body}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\n" + body + "\n")
    path.chmod(0o755)
    print(path)
    return path


@pytest.fixture
def outer_run(tmp_path):
    """Track an outer Claude run owned by this test process with fake speech.

    Parameters: tmp_path - isolated home, state and programs.
    Returns: functions that send a hook command through CLIs, and read speech and state.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "home"
    speech = tmp_path / "speech.log"
    write_executable(home / ".local/bin/agent-tts", f'printf "%s\\n" "$*" >> "{speech}"')
    state_dir = tmp_path / "state"
    env = {key: value for key, value in os.environ.items() if not key.startswith(("ACC_", "ATTS_", "TMUX"))}
    env.update(HOME=str(home), ACC_TRACKER_STATE_DIR=str(state_dir), ACC_RUN_ID=TOKEN)

    def send(arguments, *clis, detached=False):
        """Send one hook command from the innermost of the given CLIs.

        Parameters: arguments - tracker arguments; clis - program names, outermost first;
            detached - whether to leave the outer run's process tree.
        Returns: None.
        """
        print(f"arguments={arguments} clis={clis}")
        command = [str(TRACKER), *arguments]
        for depth, name in reversed(list(enumerate(clis))):
            # Vibe's server and OpenCode's server are children of the same CLI.
            program, *options = name.split()
            path = write_executable(tmp_path / f"bin{depth}" / program, '[ "$1" = serve ] && shift\n"$@"\nexit $?')
            command = [str(path), *options, *command]
        if detached:
            command = ["setsid", "--fork", *command]
        result = subprocess.run(command, env=env, cwd=tmp_path, capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, result.stderr
        print(None)

    def spoken(expected=0):
        """Read queued speech after detached engines had time to run.

        Parameters: expected - number of lines to wait for.
        Returns: engine argument lines.
        """
        print(f"expected={expected}")
        deadline = time.monotonic() + (5 if expected else 0.7)
        lines = []
        while time.monotonic() < deadline and (not expected or len(lines) < expected):
            lines = speech.read_text().splitlines() if speech.exists() else []
            time.sleep(0.05)
        print(lines)
        return lines

    def agent():
        """Read the outer run's saved record.

        Parameters: none.
        Returns: the tracked agent record.
        """
        print("parameters=none")
        result = json.loads((state_dir / "state.json").read_text())["agents"][TOKEN]
        print(result)
        return result

    send(["start", "--quiet", "--token", TOKEN, "--label", "claude", "--kind", "claude",
          "--pid", str(os.getpid()), "--cwd", str(tmp_path), "--project-name", "Widget",
          "--voice", "af_sky"])
    result = send, spoken, agent
    print("result=<send, spoken, agent>")
    return result


START = ["turn-start", "--token", TOKEN]
FINISH = ["turn-complete", "--token", TOKEN, "--status", "0"]
SPEECH = ["--voice", "af_sky", "--codex-home", "codex-home", "--project-name", "Widget"]


@pytest.mark.parametrize("nested", [
    ("claude", "vibe"), ("claude", "vibe", "vibe-app-server"), ("claude", "claude"),
    ("codex-native", "claude"), ("codex", "vibe"), ("vibe", "vibe"), ("vibe", "vibe-app-server", "vibe"),
    ("opencode", "opencode serve", "claude"), ("antigravity", "grok"),
], ids=" > ".join)
def test_nested_cli_neither_speaks_nor_changes_the_outer_turn(outer_run, nested):
    """Keep nested starts, finishes, titles and questions away from the outer run.

    Parameters: outer_run - tracked run helpers; nested - process names, outermost first.
    Returns: None.
    """
    print(f"outer_run=<helpers> nested={nested}")
    send, spoken, agent = outer_run
    send(START, nested[0])
    assert len(spoken(1)) == 1
    before = agent()
    send([*START, "--turn-id", "turn-nested", "--prompt", "nested work"], *nested)
    send(["clarify", *SPEECH, "--question", "Nested?"], *nested)
    send(["announce", "--event", "finish", "--label", "claude", *SPEECH], *nested)
    send([*FINISH, "--turn-id", "turn-nested"], *nested)
    lines = spoken()
    assert len(lines) == 1, lines
    assert agent() == before
    send(FINISH, nested[0])
    assert agent()["active_turn"] is False
    assert len(spoken(2)) == 2
    print(None)


@pytest.mark.parametrize("own", [
    (), ("claude",), ("vibe", "vibe-app-server"), ("opencode", "opencode serve"), ("codex", "codex-native"),
    ("cline", "cline"),
], ids=lambda own: " > ".join(own) or "no CLI")
def test_own_cli_processes_keep_announcing(outer_run, own):
    """Announce turns sent through one CLI, including its helper processes.

    Parameters: outer_run - tracked run helpers; own - process names of a single CLI.
    Returns: None.
    """
    print(f"outer_run=<helpers> own={own}")
    send, spoken, agent = outer_run
    send(START, *own)
    assert agent()["active_turn"] is True
    assert len(spoken(1)) == 1
    send(FINISH, *own)
    assert agent()["active_turn"] is False
    assert len(spoken(2)) == 2
    print(None)


@pytest.mark.parametrize("nested", [
    ("claude",), ("codex", "codex-native"), ("opencode",), ("vibe", "vibe-app-server"),
], ids=" > ".join)
def test_detached_cli_neither_speaks_nor_changes_the_outer_turn(outer_run, nested):
    """Keep a CLI that left the outer process tree away from the outer run.

    Parameters: outer_run - tracked run helpers; nested - process names, outermost first.
    Returns: None.
    """
    print(f"outer_run=<helpers> nested={nested}")
    send, spoken, agent = outer_run
    send(START, "claude")
    assert len(spoken(1)) == 1
    before = agent()
    send([*START, "--turn-id", "turn-nested", "--prompt", "nested work"], *nested, detached=True)
    send(["clarify", *SPEECH, "--question", "Nested?"], *nested, detached=True)
    send(["announce", "--event", "finish", "--label", "claude", *SPEECH], *nested, detached=True)
    send([*FINISH, "--turn-id", "turn-nested"], *nested, detached=True)
    lines = spoken()
    assert len(lines) == 1, lines
    assert agent() == before
    send(FINISH, "claude")
    assert agent()["active_turn"] is False
    assert len(spoken(2)) == 2
    print(None)


def test_detached_hook_without_a_cli_keeps_announcing(outer_run):
    """Accept a run's own hook that was sent from a detached helper process.

    Parameters: outer_run - tracked run helpers.
    Returns: None.
    """
    print("outer_run=<helpers>")
    send, spoken, agent = outer_run
    send(START, detached=True)
    assert agent()["active_turn"] is True
    assert len(spoken(1)) == 1
    print(None)


def test_hook_reports_and_keeps_a_damaged_state_file(tmp_path):
    """A hook that cannot read the agent table must not replace it.

    Parameters: tmp_path - isolated home and state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    state = tmp_path / "state.json"
    state.write_text("{damaged", encoding="utf-8")
    env = {**os.environ, "HOME": str(tmp_path), "ACC_TRACKER_STATE_DIR": str(tmp_path), "ACC_RUN_ID": TOKEN}
    env["ACC_LOG_DIR"] = str(tmp_path / "log")
    command = [str(TRACKER), "turn-start", "--token", TOKEN, "--turn-id", "one", "--prompt", "work"]
    result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 1
    assert "acc: turn-start: native nested_hook failed" in result.stderr
    assert state.read_text(encoding="utf-8") == "{damaged"
    assert "turn-start failed" in (tmp_path / "log/events.log").read_text(encoding="utf-8")
    print(None)


@pytest.mark.parametrize("subcommand", ("session-exec", "raw-launch"))
def test_wrapped_launch_command_is_not_a_run_hook(subcommand, monkeypatch):
    """A launch whose command is an argument list must pass the nested-hook check.

    Parameters: subcommand - wrapped launch entry; monkeypatch - environment isolation.
    Returns: None.
    """
    print(f"subcommand={subcommand} monkeypatch={monkeypatch}")
    from importlib.machinery import SourceFileLoader
    from importlib.util import module_from_spec, spec_from_loader

    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    monkeypatch.setenv("ACC_RUN_ID", TOKEN)
    loader = SourceFileLoader("tracker_wrapped_launch_test", str(ROOT / "scripts/codex-agent-tracker"))
    tracker = module_from_spec(spec_from_loader(loader.name, loader))
    loader.exec_module(tracker)
    argv = [subcommand, "--kind", "vibe"]
    if subcommand == "session-exec":
        argv += ["--project", str(ROOT), "--env-json", "{}"]
    args = tracker.parse_args([*argv, "vibe", "fix tests"])
    launched = []
    args.func = lambda parsed: launched.append(parsed.command) or 0
    assert tracker.run_cli(args) == 0
    assert launched == [["vibe", "fix tests"]]
    print(None)
