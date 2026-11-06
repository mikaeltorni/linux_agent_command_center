"""Exercise shutdown backup through the public ACC command without power or network access."""
from contextlib import contextmanager
from importlib.machinery import SourceFileLoader
from pathlib import Path
import importlib.util
import subprocess
import sys
import pytest


class Terminal:
    """Supply an interactive stdin for the public shutdown command."""

    def isatty(self):
        """Report an interactive terminal.

        Parameters: self - terminal stub.
        Returns: True.
        """
        print(f"self={self}")
        print(True)
        return True


@pytest.mark.parametrize("failure", [None, "dirty", "visibility", "push", "cancel", "skip", "armed", "long-skip", "discord-close", "discord-keep", "discord-armed", "discord-fail", "discord-absent"])
def test_shutdown_pushes_private_repositories_only(tmp_path, monkeypatch, failure):
    """Push all private branches before invoking the guarded poweroff.

    Parameters: tmp_path - isolated home; monkeypatch - patching fixture; failure - simulated backup failure.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} failure={failure}")
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    loader = SourceFileLoader("shutdown_test_tracker", str(scripts / "codex-agent-tracker"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    projects = tmp_path / "projects"
    for name in ("private", "public"):
        (projects / name / ".git").mkdir(parents=True)
    linked = projects / ".worktrees" / "private-linked"
    linked.mkdir(parents=True)
    (linked / ".git").touch()
    helper = tmp_path / ".local/bin/safe-system-action"
    helper.parent.mkdir(parents=True)
    helper.touch()
    calls = []
    state = {"agents": {}, "shutdown_requested": failure == "cancel", "shutdown_requested_at": "request" if failure == "cancel" else None}

    @contextmanager
    def state_context():
        """Supply isolated empty agent state.

        Parameters: none.
        Returns: context yielding state.
        """
        print("parameters=none")
        yield state
        print(None)

    def run(command, **kwargs):
        """Stub GitHub, Git and guarded poweroff commands.

        Parameters: command - subprocess argv; kwargs - subprocess options.
        Returns: simulated completed process.
        """
        print(f"command={command} kwargs={kwargs}")
        calls.append(command)
        output = ""
        if command[:2] == ["git", "-C"] and command[3:7] == ["remote", "get-url", "--push", "--all"]:
            output = f"https://github.com/example/{Path(command[2]).name}.git\n"
        elif command[:3] == ["gh", "repo", "view"]:
            output = "PUBLIC\n" if "public.git" in command[3] else "PRIVATE\n"
        if failure == "visibility" and command[:3] == ["gh", "repo", "view"] and "private.git" in command[3]:
            raise subprocess.CalledProcessError(1, command)
        if failure == "dirty" and "status" in command:
            output = "?? uncommitted.txt\n"
        if failure == "cancel" and "push" in command:
            state["shutdown_requested"] = False
        if failure == "push" and "push" in command:
            raise subprocess.CalledProcessError(1, command)
        status = (2 if failure == "discord-fail" else 1) if command[0] == "pkill" and failure in {"discord-fail", "discord-absent"} else 0
        result = subprocess.CompletedProcess(command, status, stdout=output, stderr="")
        print(result)
        return result

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(tracker, "locked_state", state_context)
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda state: None)
    monkeypatch.setattr(tracker, "scan_live_agents", lambda state: None)
    monkeypatch.setattr(tracker, "process_pending_qwen_interrupts", lambda state: None)
    monkeypatch.setattr(tracker, "active_agents", lambda state: [{"label": "agent"}] if failure in {"armed", "discord-armed"} else [])
    monkeypatch.setattr(tracker, "print_agents", lambda agents, state: None)
    monkeypatch.setattr(tracker, "append_log", lambda text: None)
    monkeypatch.setattr(tracker.subprocess, "run", run)
    monkeypatch.setattr(sys, "stdin", Terminal())
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    arguments = ["rs"]
    if failure in {"skip", "armed", "long-skip", "discord-close", "discord-keep", "discord-armed", "discord-fail", "discord-absent"}:
        arguments.append("-np")
    if failure == "long-skip":
        arguments[0] = "request-shutdown"
    if failure == "discord-keep":
        arguments.append("-dc")
    assert tracker.main(arguments) == (0 if failure in {None, "skip", "armed", "long-skip", "discord-close", "discord-keep", "discord-armed", "discord-absent"} else 1)
    pushes = [call for call in calls if "push" in call]
    guards = [call for call in calls if str(helper) == call[0]]
    if failure in {"discord-close", "discord-armed", "discord-fail", "discord-absent"}:
        assert sum(call[0] == "pkill" for call in calls) == 1
    if failure == "discord-keep":
        assert not any(call[0] == "pkill" for call in calls)
    if failure == "discord-fail":
        assert calls == [["pkill", "-u", str(tracker.os.getuid()), "-i", "-x", "discord"]]
    elif failure in {"armed", "discord-armed"}:
        assert state["shutdown_no_push"] is True
        assert [call[0] for call in calls] == ["pkill"]
        state["agents"] = {"agent": {}}
        assert tracker.main(["finish", "--token", "agent"]) == 0
        assert calls[-1] == [str(helper), "poweroff"]
        assert sum(call[0] == "pkill" for call in calls) == 1
    elif failure in {"skip", "long-skip", "discord-close", "discord-keep", "discord-absent"}:
        assert not pushes
        assert len(guards) == 1
    elif failure is None:
        assert len(pushes) == 2
        assert all("private" in push[2] for push in pushes)
        assert all(calls.index(push) < calls.index(guards[0]) for push in pushes)
    else:
        assert not guards
        assert not any("public" in call[2] for call in pushes)
        if failure not in {"push", "cancel"}:
            assert not pushes
    print(None)
