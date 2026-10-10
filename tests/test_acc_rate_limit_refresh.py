"""Public regressions for refreshing harness usage and Codex instances."""

from __future__ import annotations

import importlib.util
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path
from subprocess import CompletedProcess

import pytest

ROOT = Path(__file__).resolve().parents[1]
TRACKER = ROOT / "scripts" / "codex-agent-tracker"


def load_tracker_module():
    """Load the public ACC dispatcher for isolated command checks.

    Parameters: none.
    Returns: the loaded tracker module.
    """
    print("parameters=none")
    sys.path.insert(0, str(ROOT / "scripts"))
    loader = SourceFileLoader("codex_agent_tracker_refresh_test", str(TRACKER))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    print(module)
    return module


def prepare_tracker(
    monkeypatch,
    tmp_path,
    *,
    poller_available=True,
    poller_exit=0,
    failed_instance=None,
):
    """Build a fresh dispatcher with fake poller and probe launch owners.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - fresh project path; poller_available - whether the all-harness poller is installed; poller_exit - simulated poller exit status; failed_instance - optional Codex account id whose probe fails.
    Returns: tracker module, poller calls, and per-instance probe calls.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} poller_available={poller_available} poller_exit={poller_exit} failed_instance={failed_instance}")
    tracker = load_tracker_module()
    poller_calls = []
    probe_calls = []
    rows = [{"id": 1}, {"id": 2}, {"id": 3}]
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda: str(tmp_path))
    monkeypatch.setattr(tracker, "require_git_project_root", lambda _path: None)
    monkeypatch.setattr(tracker, "list_instances", lambda: rows)
    monkeypatch.setattr(
        tracker.shutil,
        "which",
        lambda name: (
            "/home/test/.local/bin/agentic-cli-status"
            if name == "agentic-cli-status" and poller_available
            else "/usr/bin/tmux"
            if name == "tmux"
            else None
        ),
    )
    monkeypatch.setattr(
        tracker.subprocess,
        "run",
        lambda argv, **_kwargs: poller_calls.append(list(argv))
        or CompletedProcess(argv, poller_exit),
    )
    monkeypatch.setattr(
        tracker,
        "_spawn_rate_limit_probe",
        lambda instance_id, project_path: probe_calls.append(
            (instance_id, project_path)
        )
        or instance_id != failed_instance,
    )
    result = (tracker, poller_calls, probe_calls)
    print(result)
    return result


def test_acc_s_refreshes_every_harness_and_registered_codex_instance_twice(
    monkeypatch, tmp_path
):
    """Run both repeated acc s calls and the accepted no-note form.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - fresh project path.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, poller_calls, probe_calls = prepare_tracker(monkeypatch, tmp_path)
    for argv in (["s"], ["s"], ["s", "-nn"]):
        assert tracker.main(argv) == 0
    poller = "/home/test/.local/bin/agentic-cli-status"
    assert poller_calls == [[poller, "--once"]] * 3
    expected = [(instance_id, str(tmp_path)) for _ in range(3) for instance_id in (1, 2, 3)]
    assert probe_calls == expected
    print(None)


def test_acc_s_reports_missing_all_harness_poller_but_attempts_codex_instances(
    monkeypatch, tmp_path
):
    """Expose an incomplete refresh when the status poller is absent.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - fresh project path.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, poller_calls, probe_calls = prepare_tracker(
        monkeypatch, tmp_path, poller_available=False
    )
    assert tracker.main(["s"]) == 1
    assert poller_calls == []
    assert probe_calls == [(1, str(tmp_path)), (2, str(tmp_path)), (3, str(tmp_path))]
    print(None)


def test_acc_s_reports_all_harness_poller_failure(
    monkeypatch, tmp_path
):
    """Return an error while preserving attempts for every account.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - fresh project path.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, poller_calls, probe_calls = prepare_tracker(
        monkeypatch, tmp_path, poller_exit=7
    )
    assert tracker.main(["s"]) == 1
    assert poller_calls == [["/home/test/.local/bin/agentic-cli-status", "--once"]]
    assert probe_calls == [(1, str(tmp_path)), (2, str(tmp_path)), (3, str(tmp_path))]
    print(None)


def test_acc_s_reports_instance_two_probe_failure_and_continues_all_instances(
    monkeypatch, tmp_path
):
    """Do not report success when the registered instance two probe cannot start.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - fresh project path.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, poller_calls, probe_calls = prepare_tracker(
        monkeypatch, tmp_path, failed_instance=2
    )
    assert tracker.main(["s"]) == 1
    assert poller_calls == [["/home/test/.local/bin/agentic-cli-status", "--once"]]
    assert probe_calls == [(1, str(tmp_path)), (2, str(tmp_path)), (3, str(tmp_path))]
    print(None)


def test_acc_s_pins_instance_two_probe_to_its_codex_home(monkeypatch, tmp_path):
    """Pass the registered second account through the shared Codex launcher.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - fresh project path.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker = load_tracker_module()
    launched_sessions = []
    subprocess_calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda: str(tmp_path))
    monkeypatch.setattr(tracker, "require_git_project_root", lambda _path: None)
    monkeypatch.setattr(tracker, "list_instances", lambda: [{"id": 2}])
    monkeypatch.setattr(tracker, "_tracker_executable_path", lambda: "/home/test/.local/bin/acc")
    monkeypatch.setattr(
        tracker.shutil,
        "which",
        lambda name: "/usr/bin/tmux"
        if name == "tmux"
        else "/home/test/.local/bin/agentic-cli-status"
        if name == "agentic-cli-status"
        else None,
    )
    monkeypatch.setattr(
        tracker,
        "create_tmux_agent_session",
        lambda session, project, argv, quiet: launched_sessions.append(
            (session, project, list(argv), quiet)
        )
        or 0,
    )
    monkeypatch.setattr(
        tracker.subprocess,
        "run",
        lambda argv, **_kwargs: subprocess_calls.append(list(argv))
        or CompletedProcess(argv, 0),
    )
    assert tracker.main(["s"]) == 0
    assert len(launched_sessions) == 1
    assert launched_sessions[0][1] == str(tmp_path)
    assert launched_sessions[0][3] is True
    assert "ACC_CODEX_INSTANCE=2" in launched_sessions[0][2]
    assert launched_sessions[0][2][-7:-1] == [
        "/home/test/.local/bin/acc",
        "ca",
        "-ng",
        "-nn",
        "-6",
        "-l",
    ]
    assert [call for call in subprocess_calls if call[-1:] == ["--once"]] == [
        ["/home/test/.local/bin/agentic-cli-status", "--once"]
    ]
    print(None)


def test_acc_s_requires_a_git_project(monkeypatch, tmp_path):
    """Reject a valid command when its working resource is not a Git project.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - non-repository path.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, poller_calls, probe_calls = prepare_tracker(monkeypatch, tmp_path)
    monkeypatch.setattr(tracker, "require_git_project_root", lambda _path: (_ for _ in ()).throw(SystemExit(2)))
    assert tracker.main(["s"]) == 2
    assert poller_calls == []
    assert probe_calls == []
    print(None)


@pytest.mark.parametrize("argv", [["s", "extra"], ["s", "-nn", "extra"]])
def test_acc_s_rejects_extra_operands(monkeypatch, tmp_path, argv):
    """Reject trailing operands for both accepted command spellings.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - fresh project path; argv - public command tokens being checked.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} argv={argv}")
    tracker, poller_calls, probe_calls = prepare_tracker(monkeypatch, tmp_path)
    with pytest.raises(SystemExit) as error:
        tracker.main(argv)
    assert error.value.code == 2
    assert poller_calls == []
    assert probe_calls == []
    print(None)


def test_acc_rejects_an_unknown_command(monkeypatch, tmp_path):
    """Reject a selector outside the shared dispatcher grammar.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - fresh project path.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, poller_calls, probe_calls = prepare_tracker(monkeypatch, tmp_path)
    with pytest.raises(SystemExit) as error:
        tracker.main(["not-a-command"])
    assert error.value.code == 2
    assert poller_calls == []
    assert probe_calls == []
    print(None)


def test_empty_acc_command_displays_shared_help(monkeypatch, tmp_path, capsys):
    """Keep the existing no-subcommand behavior as public help.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - fresh project path; capsys - pytest output capture fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} capsys={capsys}")
    tracker, poller_calls, probe_calls = prepare_tracker(monkeypatch, tmp_path)
    assert tracker.main([]) == 0
    assert "usage:" in capsys.readouterr().out.lower()
    assert poller_calls == []
    assert probe_calls == []
    print(None)


def test_acc_s_help_explains_all_harness_and_account_refresh(
    monkeypatch, tmp_path, capsys
):
    """Document the full refresh behavior through the public help command.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - fresh project path; capsys - pytest output capture fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} capsys={capsys}")
    tracker, poller_calls, probe_calls = prepare_tracker(monkeypatch, tmp_path)
    assert tracker.main(["help", "s"]) == 0
    output = capsys.readouterr().out.lower()
    assert "every configured rate-limit harness" in output
    assert "every registered codex account" in output
    assert "acc s -nn" in output
    assert poller_calls == []
    assert probe_calls == []
    print(None)
