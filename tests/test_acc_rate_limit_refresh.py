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
    monkeypatch.setattr(tracker, "append_log", lambda *_args: None)
    poller_calls = []
    probe_calls = []
    rows = [{"id": 1}, {"id": 2}, {"id": 3}]
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda: str(tmp_path))
    monkeypatch.setattr(tracker, "require_git_project_root", lambda _path: None)
    monkeypatch.setattr(tracker, "list_instances", lambda: rows)
    now = tracker.time.time()
    status = {"clis": {"codex": {"instances": [
        {"id": row["id"], "observed_at": now, "windows": [
            {"label": "5h", "used_percent": 10, "resets_at": now - 1},
            {"label": "week", "used_percent": 10, "resets_at": now + 86400},
        ]} for row in rows
    ]}}}
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: status)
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
    assert poller_calls == [[poller, "--once", "--no-tmux-refresh"]] * 3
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
    assert poller_calls == [["/home/test/.local/bin/agentic-cli-status", "--once", "--no-tmux-refresh"]]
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
    assert poller_calls == [["/home/test/.local/bin/agentic-cli-status", "--once", "--no-tmux-refresh"]]
    assert probe_calls == [(1, str(tmp_path)), (2, str(tmp_path)), (3, str(tmp_path))]
    print(None)


def test_acc_s_pins_instance_two_probe_to_its_codex_home(monkeypatch, tmp_path):
    """Pass the registered second account through the shared Codex launcher.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - fresh project path.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "append_log", lambda message: None)
    launched_sessions = []
    subprocess_calls = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda: str(tmp_path))
    monkeypatch.setattr(tracker, "require_git_project_root", lambda _path: None)
    monkeypatch.setattr(tracker, "list_instances", lambda: [{"id": 2}])
    private = tmp_path / "probe-home"
    private.mkdir()
    monkeypatch.setattr(tracker, "_prepare_rate_limit_probe_home", lambda _id: private)
    now = tracker.time.time()
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: {"clis": {"codex": {"instances": [
        {"id": 2, "observed_at": now, "windows": [
            {"label": "5h", "used_percent": 1, "resets_at": now - 1},
            {"label": "week", "used_percent": 1, "resets_at": now + 86400},
        ]}
    ]}}})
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
    assert f"ACC_RATE_LIMIT_CODEX_HOME={private}" in launched_sessions[0][2]
    assert launched_sessions[0][2][-7:-1] == [
        "/home/test/.local/bin/acc",
        "ca",
        "-ng",
        "-nn",
        "-6",
        "-l",
    ]
    assert [call for call in subprocess_calls if "--once" in call] == [
        ["/home/test/.local/bin/agentic-cli-status", "--once", "--no-tmux-refresh"]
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
    assert "idle windows" in output
    assert "skip rolling" in output
    assert "unverified windows are deferred" in output
    assert "acc s -nn" in output
    assert "acc s --automatic" in output
    assert poller_calls == []
    assert probe_calls == []
    print(None)


def test_acc_s_skips_only_instances_with_both_live_windows_running(monkeypatch, tmp_path):
    """Skip an already running account while probing accounts with idle windows.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - isolated project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, poller_calls, probe_calls = prepare_tracker(monkeypatch, tmp_path)
    now = tracker.time.time()
    status = {"clis": {"codex": {"instances": [
        {"id": 1, "observed_at": now, "windows": [
            {"label": "5h", "used_percent": 10, "resets_at": now + 3600},
            {"label": "week", "used_percent": 30, "resets_at": now + 86400},
        ]},
        {"id": 2, "observed_at": now, "windows": [
            {"label": "5h", "used_percent": 10, "resets_at": now + 3600},
            {"label": "week", "used_percent": 0, "resets_at": now + 604800},
        ]},
        {"id": 3, "observed_at": now, "windows": [
            {"label": "5h", "used_percent": 0, "resets_at": now - 1},
            {"label": "week", "used_percent": 10, "resets_at": now + 86400},
        ]},
    ]}}}
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: status)
    later = {"clis": {"codex": {"instances": [
        {"id": 2, "observed_at": now + 190, "windows": [
            {"label": "5h", "used_percent": 10, "resets_at": now + 3600},
            {"label": "week", "used_percent": 0, "resets_at": now + 604990},
        ]},
    ]}}}
    waits = []
    monkeypatch.setattr(tracker, "_wait_for_rate_limit_observations", lambda *_args: waits.append(list(probe_calls)) or (later, now + 190), raising=False)
    for argv in (["s"], ["s", "-nn"]):
        assert tracker.main(argv) == 0
    assert probe_calls == [(3, str(tmp_path)), (2, str(tmp_path))] * 2
    assert waits == [[(3, str(tmp_path))], [(3, str(tmp_path)), (2, str(tmp_path)), (3, str(tmp_path))]]
    assert poller_calls == [["/home/test/.local/bin/agentic-cli-status", "--once", "--no-tmux-refresh"]] * 2
    print(None)


@pytest.mark.parametrize(
    ("scenario", "expected_exit", "expected_probes"),
    [("fixed", 0, []), ("moving", 0, [1]), ("unrefreshed", 1, []),
     ("missing", 1, []), ("stale", 1, []), ("other_home", 1, []),
     ("partial", 1, []), ("duplicate", 1, []), ("invalid", 1, []), ("changed_source", 1, []),
     ("expired_old", 1, [])],
)
def test_acc_s_resolves_full_timers_and_defers_unverified_accounts(
    monkeypatch, tmp_path, scenario, expected_exit, expected_probes
):
    """Use fresh independent observations before launching an account probe.

    Parameters: monkeypatch - pytest fixture; tmp_path - project path; scenario - observation variant; expected_exit - expected command result; expected_probes - account IDs expected to launch.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} scenario={scenario} expected_exit={expected_exit} expected_probes={expected_probes}")
    tracker, poller_calls, probe_calls = prepare_tracker(monkeypatch, tmp_path)
    now = tracker.time.time()
    account = {"id": 1, "home": "/account-one"}
    monkeypatch.setattr(tracker, "list_instances", lambda: [account])
    observed = now - 400 if scenario == "stale" else now
    home = "/different" if scenario == "other_home" else account["home"]
    first = {"clis": {"codex": {"instances": [{
        "id": 1, "home": home, "observed_at": observed, "source": "tmux_pane",
        "windows": [
            {"label": "5h", "used_percent": 0, "resets_at": now + 18000},
            {"label": "week", "used_percent": 0, "resets_at": now + 604800},
        ],
    }]}}}
    if scenario == "missing":
        first = {"clis": {"codex": {"instances": []}}}
    if scenario == "partial":
        first["clis"]["codex"]["instances"][0]["windows"].pop()
    if scenario == "duplicate":
        first["clis"]["codex"]["instances"][0]["windows"].append(
            {"label": "5h", "used_percent": 0, "resets_at": now + 18000})
    if scenario == "invalid":
        first["clis"]["codex"]["instances"][0]["windows"][0]["used_percent"] = "bad"
    if scenario == "expired_old":
        first["clis"]["codex"]["instances"][0]["observed_at"] = now - 20
        first["clis"]["codex"]["instances"][0]["windows"][0]["resets_at"] = now - 10
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: first)
    shift = 190 if scenario == "moving" else 0
    later_at = now if scenario == "unrefreshed" else now + 190
    later = {"clis": {"codex": {"instances": [{
        "id": 1, "home": account["home"], "observed_at": later_at,
        "source": "codex_sessions" if scenario == "changed_source" else "tmux_pane",
        "windows": [
            {"label": "5h", "used_percent": 0, "resets_at": now + 18000 + shift},
            {"label": "week", "used_percent": 0, "resets_at": now + 604800 + shift},
        ],
    }]}}}
    waits = []
    monkeypatch.setattr(tracker, "_wait_for_rate_limit_observations", lambda *_args: waits.append(True) or (later, now + 190))
    assert tracker.main(["s"]) == expected_exit
    assert [ident for ident, _ in probe_calls] == expected_probes
    assert len(poller_calls) == 1
    assert bool(waits) == (scenario in ("fixed", "moving", "unrefreshed", "changed_source"))
    print(None)


def test_ambiguous_observations_refresh_after_the_wait(monkeypatch, tmp_path):
    """A second observation waits long enough and performs only a read-only poll.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - isolated project path.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, _, _ = prepare_tracker(monkeypatch, tmp_path)
    calls = []
    status = {"clis": {}}
    monkeypatch.setattr(tracker.time, "sleep", lambda seconds: calls.append(("sleep", seconds)))
    monkeypatch.setattr(tracker, "_refresh_configured_rate_limits", lambda: calls.append(("poll",)) or True)
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: status)
    observed, at = tracker._wait_for_rate_limit_observations()
    assert calls == [("sleep", 190), ("poll",)]
    assert observed is status and isinstance(at, float)
    calls.clear()
    observed, at = tracker._wait_for_rate_limit_observations(40)
    assert calls == [("sleep", 40), ("poll",)]
    assert observed is status and isinstance(at, float)
    print(None)


def test_acc_s_uses_fresh_authoritative_idle_metadata_over_carried_reset(monkeypatch, tmp_path):
    """Start an idle account when metadata explicitly has no reset timer.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - project path.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, _, probe_calls = prepare_tracker(monkeypatch, tmp_path)
    now = tracker.time.time()
    monkeypatch.setattr(tracker, "list_instances", lambda: [{"id": 1, "home": "/account-one"}])
    status = {"clis": {"codex": {"instances": [{
        "id": 1, "home": "/account-one", "observed_at": now, "source": "tmux_pane", "error": "old rollout unavailable", "stale": True, "windows": [
            {"label": "5h", "used_percent": 0, "resets_at": now + 10000},
            {"label": "week", "used_percent": 20, "resets_at": now + 100000},
        ],
        "timer_observed_at": now, "timer_home": "/account-one",
        "timer_windows": [
            {"label": "5h", "used_percent": 0, "resets_at": None},
            {"label": "week", "used_percent": 20, "resets_at": now + 100000},
        ],
    }]}}}
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: status)
    monkeypatch.setattr(tracker, "_wait_for_rate_limit_observations", lambda *_args: pytest.fail("explicit idle metadata needs no wait"))
    assert tracker.main(["s"]) == 0
    assert probe_calls == [(1, str(tmp_path))]
    entry = status["clis"]["codex"]["instances"][0]
    entry["timer_home"] = "/another-account"
    assert tracker.main(["s"]) == 1
    entry["timer_home"] = "/account-one"
    entry["timer_observed_at"] = now - 400
    assert tracker.main(["s"]) == 1
    entry["timer_observed_at"] = now
    entry["timer_windows"][0].pop("resets_at")
    assert tracker.main(["s"]) == 1
    assert probe_calls == [(1, str(tmp_path))]
    print(None)


def test_boot_probe_uses_next_precise_metadata_without_waiting_three_minutes(monkeypatch, tmp_path):
    """Start CX1 from the boot timer sequence while keeping rolling CX2 untouched.

    Parameters: monkeypatch - pytest fixture; tmp_path - isolated project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, _, probes = prepare_tracker(monkeypatch, tmp_path)
    now = tracker.time.time()
    accounts = [{"id": 1, "home": "/one"}, {"id": 2, "home": "/two"}]
    monkeypatch.setattr(tracker, "list_instances", lambda: accounts)
    first = {"clis": {"codex": {"instances": [
        {"id": ident, "home": home, "timer_home": home, "timer_observed_at": now,
         "timer_windows": [{"label": "5h", "used_percent": 0, "resets_at": now + 18019},
                           {"label": "week", "used_percent": 56, "resets_at": now + 200000}]}
        for ident, home in ((1, "/one"), (2, "/two"))
    ]}}}
    later = {"clis": {"codex": {"instances": [
        {"id": ident, "home": home, "timer_home": home, "timer_observed_at": now + 50,
         "timer_windows": [{"label": "5h", "used_percent": 0, "resets_at": now + 18019 + drift},
                           {"label": "week", "used_percent": 56, "resets_at": now + 200000}]}
        for ident, home, drift in ((1, "/one", 33), (2, "/two", 2))
    ]}}}
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: first)
    waits = []
    monkeypatch.setattr(tracker, "_wait_for_rate_limit_observations", lambda seconds: waits.append(seconds) or (later, now + 50))
    assert tracker.main(["s"]) == 0
    assert probes == [(1, str(tmp_path))]
    assert waits == [50]
    print(None)


def test_short_metadata_observation_does_not_guess_ambiguous_drift(monkeypatch, tmp_path):
    """Defer a near-zero ambiguous shift instead of probing a possibly running account.

    Parameters: monkeypatch - pytest fixture; tmp_path - isolated project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, _, probes = prepare_tracker(monkeypatch, tmp_path)
    now = tracker.time.time()
    monkeypatch.setattr(tracker, "list_instances", lambda: [{"id": 1, "home": "/one"}])
    first = {"clis": {"codex": {"instances": [{"id": 1, "home": "/one", "timer_home": "/one", "timer_observed_at": now,
        "timer_windows": [{"label": "5h", "used_percent": 0, "resets_at": now + 18000},
                          {"label": "week", "used_percent": 20, "resets_at": now + 100000}]}]}}}
    later = {"clis": {"codex": {"instances": [{"id": 1, "home": "/one", "timer_home": "/one", "timer_observed_at": now + 50,
        "timer_windows": [{"label": "5h", "used_percent": 0, "resets_at": now + 18010},
                          {"label": "week", "used_percent": 20, "resets_at": now + 100000}]}]}}}
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: first)
    monkeypatch.setattr(tracker, "_wait_for_rate_limit_observations", lambda _seconds: (later, now + 50))
    assert tracker.main(["s"]) == 1
    assert probes == []
    print(None)


def test_precise_account_starts_before_rounded_account_finishes_waiting(monkeypatch, tmp_path):
    """Confirm precise timers first while retaining the safer delay for rounded clocks.

    Parameters: monkeypatch - pytest fixture; tmp_path - isolated project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, _, probes = prepare_tracker(monkeypatch, tmp_path)
    now = tracker.time.time()
    monkeypatch.setattr(tracker, "list_instances", lambda: [{"id":1, "home":"/one"}, {"id":2, "home":"/two"}])
    first = {"clis": {"codex": {"instances": [
        {"id":1, "home":"/one", "timer_home":"/one", "timer_observed_at":now, "timer_windows":[
            {"label":"5h", "used_percent":0, "resets_at":now + 18000}, {"label":"week", "used_percent":20, "resets_at":now + 100000}]},
        {"id":2, "home":"/two", "source":"tmux_pane", "observed_at":now, "windows":[
            {"label":"5h", "used_percent":0, "resets_at":now + 18000}, {"label":"week", "used_percent":20, "resets_at":now + 100000}]},
    ]}}}
    fast = {"clis": {"codex": {"instances": [
        {"id":1, "home":"/one", "timer_home":"/one", "timer_observed_at":now + 50, "timer_windows":[
            {"label":"5h", "used_percent":0, "resets_at":now + 18050}, {"label":"week", "used_percent":20, "resets_at":now + 100000}]},
    ]}}}
    slow = {"clis": {"codex": {"instances": [
        {"id":2, "home":"/two", "source":"tmux_pane", "observed_at":now + 200, "windows":[
            {"label":"5h", "used_percent":0, "resets_at":now + 18000}, {"label":"week", "used_percent":20, "resets_at":now + 100000}]},
    ]}}}
    waits = []
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: first)
    monkeypatch.setattr(tracker, "_wait_for_rate_limit_observations", lambda seconds: waits.append((seconds, list(probes))) or ((fast, now + 50) if seconds == 50 else (slow, now + 200)))
    assert tracker.main(["s"]) == 0
    assert waits == [(50, []), (140, [(1, str(tmp_path))])]
    assert probes == [(1, str(tmp_path))]
    print(None)


def test_boot_refresh_avoids_slow_console_scraping(monkeypatch, tmp_path):
    """Refresh boot metadata without waiting for TUI slash-command capture.

    Parameters: monkeypatch - pytest isolation; tmp_path - isolated project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, polls, probes = prepare_tracker(monkeypatch, tmp_path)
    assert tracker.main(["s"]) == 0
    assert polls == [["/home/test/.local/bin/agentic-cli-status", "--once", "--no-tmux-refresh"]]
    assert len(probes) == 3
    print(None)


@pytest.mark.parametrize("argv", [["s"], ["s", "--automatic"]])
def test_newer_rolling_usage_vetoes_idle_timer(monkeypatch, tmp_path, argv):
    """Skip stale idle timers and count a restricted peer as a successful skip.
    Parameters: monkeypatch - pytest isolation; tmp_path - isolated state; argv - refresh command.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} argv={argv}")
    tracker, polls, probes = prepare_tracker(monkeypatch, tmp_path)
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    monkeypatch.setattr(tracker, "_automatic_antigravity_probes", lambda: True)
    monkeypatch.setattr(tracker, "_codex_account_has_live_instance", lambda account: False)
    monkeypatch.setattr(tracker, "codex_weekly_restrictions", lambda *args, **kwargs: {2: 5})
    now = tracker.time.time()
    rows = [{"id": i, "home": f"/account-{i}"} for i in (1, 2, 3)]
    monkeypatch.setattr(tracker, "list_instances", lambda: rows)
    rolling = [{"label": "5h", "used_percent": 99, "resets_at": now + 9000},
               {"label": "week", "used_percent": 89, "resets_at": now + 90000}]
    accounts = [dict(row, windows=rolling, observed_at=now) for row in rows]
    receiver = accounts[2]
    receiver.update(timer_home=receiver["home"], timer_observed_at=now - 60,
                    timer_windows=[dict(rolling[0], used_percent=0, resets_at=None), rolling[1]])
    status = {"clis": {"codex": {"instances": accounts}}}
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: status)
    result = tracker.main(argv)
    assert probes == []
    assert result == 0
    assert len(polls) == (0 if "--automatic" in argv else 1)
    assert not (tmp_path / "auto-rate-limit-attempts.json").exists()
    receiver["observed_at"] = now - 120
    assert tracker.main(argv) == 0
    assert probes == [(3, str(tmp_path))]
    print(None)
