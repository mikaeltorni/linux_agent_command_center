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


@pytest.mark.parametrize("failure", [None, "dirty", "visibility", "push", "cancel", "skip", "armed", "long-skip", "discord-close", "discord-keep", "discord-armed", "discord-fail", "discord-absent", "changed", "visibility-changed", "status-error", "local-only", "non-origin", "stale", "stale-fetch", "diverged", "fetch-mismatch", "archived"])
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
    if failure == "status-error":
        (projects / "notes (Copy)" / ".git").mkdir(parents=True)
    if failure in {"local-only", "non-origin"}:
        (projects / "scratch" / ".git").mkdir(parents=True)
    linked = projects / ".worktrees" / "private-linked"
    linked.mkdir(parents=True)
    metadata = projects / "private" / ".git" / "worktrees" / "private-linked"
    metadata.mkdir(parents=True)
    (linked / ".git").write_text(f"gitdir: {metadata}\n")
    if failure == "archived":
        archived = projects / "archive" / "copied-worktree"
        archived.mkdir(parents=True)
        (archived / ".git").write_text("gitdir: /missing/deleted-worktree/gitdir\n")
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
        if failure == "archived" and command[:2] == ["git", "-C"] and Path(command[2]).name == "copied-worktree":
            raise subprocess.CalledProcessError(128, command, stderr="fatal: not a git repository: /missing/deleted-worktree/gitdir")
        output = ""
        if command[:2] == ["git", "-C"] and command[3:] == ["remote"]:
            output = ("upstream\n" if failure == "non-origin" else "") if Path(command[2]).name == "scratch" else "origin\n"
        if failure in {"local-only", "non-origin"} and command[:2] == ["git", "-C"] and Path(command[2]).name == "scratch" and command[3:5] == ["remote", "get-url"]:
            raise subprocess.CalledProcessError(2, command, stderr="No such remote 'origin'")
        if command[:2] == ["git", "-C"] and command[3:7] == ["remote", "get-url", "--push", "--all"]:
            repo_name = "broken-notes" if Path(command[2]).name == "notes (Copy)" else Path(command[2]).name
            output = f"https://github.com/example/{repo_name}.git\n"
            if failure == "changed" and Path(command[2]).name == "private" and sum(call == command for call in calls) > 1:
                output = "https://github.com/example/public.git\n"
        elif command[:2] == ["git", "-C"] and command[3:] == ["remote", "get-url", "--all", "origin"]:
            output = ("https://github.com/example/other.git\n" if failure == "fetch-mismatch" else f"https://github.com/example/{Path(command[2]).name}.git\n")
        elif command[:2] == ["git", "-C"] and command[3:5] == ["ls-remote", "--heads"]:
            output = "b" * 40 + "\trefs/heads/main\n"
        elif command[:2] == ["git", "-C"] and command[3] == "for-each-ref":
            output = "a" * 40 + "\trefs/heads/main\n"
        elif command[:3] == ["gh", "repo", "view"]:
            output = "PUBLIC\n" if "public.git" in command[3] else "PRIVATE\n"
            if failure == "visibility-changed" and "private.git" in command[3] and sum(call == command for call in calls) > 1:
                output = "PUBLIC\n"
        if failure == "visibility" and command[:3] == ["gh", "repo", "view"] and "private.git" in command[3]:
            raise subprocess.CalledProcessError(1, command)
        if failure == "status-error" and "status" in command and Path(command[2]).name == "notes (Copy)":
            raise subprocess.CalledProcessError(128, command, stderr="fatal: bad object HEAD")
        if failure == "dirty" and "status" in command:
            output = "?? uncommitted.txt\n"
        if failure == "cancel" and "push" in command:
            state["shutdown_requested"] = False
        if failure == "push" and command[:2] == ["git", "-C"] and command[3:5] == ["ls-remote", "--heads"]:
            raise subprocess.CalledProcessError(1, command, stderr="remote unavailable")
        if failure in {"stale", "stale-fetch", "diverged", "fetch-mismatch"} and "push" in command and Path(command[2]).name == "private":
            raise subprocess.CalledProcessError(1, command, stderr="rejected non-fast-forward")
        if failure == "push" and "push" in command:
            raise subprocess.CalledProcessError(1, command)
        status = (2 if failure == "discord-fail" else 1) if command[0] == "pkill" and failure in {"discord-fail", "discord-absent"} else 0
        if command[:2] == ["git", "-C"] and command[3:5] == ["merge-base", "--is-ancestor"]:
            if failure == "diverged":
                status = 1
            elif failure == "stale-fetch" and sum(call == command for call in calls) == 1:
                status = 128
        result = subprocess.CompletedProcess(command, status, stdout=output, stderr="")
        print(result)
        return result

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(tracker, "locked_state", state_context)
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda state: None)
    monkeypatch.setattr(tracker, "scan_live_agents", lambda state: None)
    monkeypatch.setattr(tracker, "process_pending_qwen_interrupts", lambda state: None)
    monkeypatch.setattr(tracker, "active_agents", lambda state: [{"label": "agent"}] if failure in {"armed", "discord-armed"} and not state.get("_finished_test") else [])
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
    assert tracker.main(arguments) == (0 if failure in {None, "skip", "armed", "long-skip", "discord-close", "discord-keep", "discord-armed", "discord-absent", "local-only", "stale", "stale-fetch", "dirty", "archived"} else 1)
    pushes = [call for call in calls if "push" in call]
    guards = [call for call in calls if str(helper) == call[0]]
    if failure == "dirty":
        assert not any(call[:2] == ["git", "-C"] and ("add" in call or "commit" in call) for call in calls)
    if failure == "stale-fetch":
        assert any(call[:2] == ["git", "-C"] and "fetch" in call and "--no-write-fetch-head" in call for call in calls)
    if failure == "fetch-mismatch":
        assert not any(call[:2] == ["git", "-C"] and "ls-remote" in call for call in calls)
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
        state["_finished_test"] = True
        assert tracker.main(["finish", "--token", "agent"]) == 0
        assert calls[-1] == [str(helper), "poweroff"]
        assert sum(call[0] == "pkill" for call in calls) == 1
    elif failure in {"skip", "long-skip", "discord-close", "discord-keep", "discord-absent"}:
        assert not pushes
        assert len(guards) == 1
    elif failure in {None, "local-only", "stale", "stale-fetch", "dirty", "archived"}:
        assert len(pushes) == 2
        assert all("private" in push[2] for push in pushes)
        assert all(push[-1] == "origin" for push in pushes)
        assert all(calls.index(push) < calls.index(guards[0]) for push in pushes)
    else:
        assert not guards
        assert not any("public" in call[2] for call in pushes)
        if failure in {"status-error", "dirty"}:
            assert len(pushes) == 2
            assert all("private" in push[2] for push in pushes)
        if failure not in {"push", "cancel", "changed", "visibility", "visibility-changed", "status-error", "non-origin", "diverged", "fetch-mismatch", "dirty"}:
            assert not pushes
    print(None)


def test_armed_request_survives_tracker_restart(tmp_path, monkeypatch, capsys):
    """Keep the latest shutdown request and its options across a tracker restart.

    Parameters: tmp_path - isolated storage; monkeypatch - patching fixture; capsys - output capture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} capsys={capsys}")
    scripts = Path(__file__).resolve().parents[1] / "scripts"

    def load_tracker(name):
        """Load a fresh tracker instance against the same state directory.

        Parameters: name - unique module name.
        Returns: loaded tracker module.
        """
        print(f"name={name}")
        loader = SourceFileLoader(name, str(scripts / "codex-agent-tracker"))
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
        loader.exec_module(module)
        for function in ("clean_stale_agents", "scan_live_agents", "process_pending_qwen_interrupts", "clean_stale_queue_items", "update_lmstudio_process_state"):
            monkeypatch.setattr(module, function, lambda state: [])
        monkeypatch.setattr(module, "active_agents", lambda state: [{"label": "agent"}])
        monkeypatch.setattr(module, "print_agents", lambda agents, state: None)
        monkeypatch.setattr(module, "append_log", lambda message: None)
        monkeypatch.setattr(module, "claim_all_agents_finished", lambda *args, **kwargs: False)
        print(module)
        return module

    before = load_tracker("shutdown_before_restart")
    assert before.main(["rs", "-np", "-dc"]) == 0
    initial = before.load_state()
    assert initial["shutdown_requested"] is True
    assert initial["shutdown_no_push"] is True
    after = load_tracker("shutdown_after_restart")
    assert after.main(["status"]) == 0
    restored = after.load_state()
    assert restored["shutdown_requested"] is True
    assert restored["shutdown_requested_at"] == initial["shutdown_requested_at"]
    assert restored["shutdown_no_push"] is True
    assert "Shutdown is armed" in capsys.readouterr().out
    print(None)


@pytest.mark.parametrize("start_during_backup", [False, True])
def test_finish_shutdown_ignores_idle_sessions_but_respects_new_work(tmp_path, monkeypatch, start_during_backup):
    """Use active turns when deciding whether finishing work permits shutdown.

    Parameters: tmp_path - isolated home; monkeypatch - patching fixture; start_during_backup - whether another turn starts during backup.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} start_during_backup={start_during_backup}")
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    loader = SourceFileLoader("shutdown_idle_regression", str(scripts / "codex-agent-tracker"))
    tracker = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(tracker)
    helper = tmp_path / ".local/bin/safe-system-action"
    helper.parent.mkdir(parents=True)
    helper.touch()
    state = {"shutdown_requested": True, "shutdown_requested_at": "request", "agents": {"finished": {}, "idle": {"active_turn": False}}}
    calls = []

    @contextmanager
    def state_context():
        """Yield isolated tracker state.

        Parameters: none.
        Returns: context yielding the test state.
        """
        print("parameters=none")
        yield state
        print(None)

    def backup(projects_root):
        """Simulate completed backup and optionally start another turn.

        Parameters: projects_root - project root requested by the tracker.
        Returns: True for a successful backup.
        """
        print(f"projects_root={projects_root}")
        calls.append("backup")
        if start_during_backup:
            state["agents"]["idle"]["active_turn"] = True
        print(True)
        return True

    def run(command, **kwargs):
        """Record the guarded command without executing it.

        Parameters: command - subprocess argument list; kwargs - subprocess options.
        Returns: successful fake subprocess result.
        """
        print(f"command={command} kwargs={kwargs}")
        calls.append(command)
        result = subprocess.CompletedProcess(command, 0)
        print(result)
        return result

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(tracker, "locked_state", state_context)
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda state: [])
    monkeypatch.setattr(tracker, "append_log", lambda message: None)
    monkeypatch.setattr(tracker, "backup_private_repositories", backup)
    monkeypatch.setattr(tracker.subprocess, "run", run)
    assert tracker.main(["finish", "--token", "finished"]) == 0
    assert calls[0] == "backup"
    assert ([str(helper), "poweroff"] in calls) is not start_during_backup
    print(None)
