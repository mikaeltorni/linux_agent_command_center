"""Public checks for automatic idle Codex quota-window starts."""

import json
from pathlib import Path

import pytest

from test_acc_rate_limit_refresh import prepare_tracker


def test_automatic_s_only_probes_idle_windows_on_unused_codex_accounts(monkeypatch, tmp_path):
    """Probe idle windows only when the matching account has no running instance.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - temporary project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, polls, probes = prepare_tracker(monkeypatch, tmp_path)
    now = tracker.time.time()
    status = {"clis": {"codex": {"instances": [
        {"id": 1, "observed_at": now, "windows": [
            {"label": "5h", "used_percent": 0, "resets_at": now - 1},
            {"label": "week", "used_percent": 10, "resets_at": now + 86400}]},
        {"id": 2, "observed_at": now, "windows": [
            {"label": "5h", "used_percent": 10, "resets_at": now + 3600},
            {"label": "week", "used_percent": 0, "resets_at": now - 1}]},
        {"id": 3, "observed_at": now, "windows": [
            {"label": "5h", "used_percent": 10, "resets_at": now + 3600},
            {"label": "week", "used_percent": 10, "resets_at": now + 86400}]},
    ]}}}
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: status)
    monkeypatch.setattr(tracker, "_codex_account_has_live_instance", lambda account: account["id"] == 2, raising=False)
    assert tracker.main(["s", "--automatic"]) == 0
    assert polls == []
    assert probes == [(1, str(tmp_path))]
    print(None)


def test_automatic_s_starts_weekly_window_and_ignores_stale_status(monkeypatch, tmp_path):
    """Start a stopped weekly window and ignore stale or unknown observations.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - temporary project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, polls, probes = prepare_tracker(monkeypatch, tmp_path)
    now = tracker.time.time()
    windows = [
        {"label": "5h", "used_percent": 5, "resets_at": now + 3600},
        {"label": "week", "used_percent": 0, "resets_at": now - 1},
    ]
    status = {"clis": {"codex": {"instances": [
        {"id": 1, "observed_at": now, "windows": windows},
        {"id": 2, "observed_at": now - 1000, "windows": windows},
        {"id": 3, "observed_at": now, "windows": []},
    ]}}}
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: status)
    monkeypatch.setattr(tracker, "_codex_account_has_live_instance", lambda account: False, raising=False)
    assert tracker.main(["s", "--automatic"]) == 0
    assert polls == []
    assert probes == [(1, str(tmp_path))]
    print(None)


def test_probe_launch_suppresses_skill_catalog_and_project_instructions(monkeypatch):
    """Constrain only the synthetic probe's Codex context.

    Parameters: monkeypatch - pytest isolation fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from test_acc_rate_limit_refresh import load_tracker_module
    tracker = load_tracker_module()
    monkeypatch.setenv("ACC_RATE_LIMIT_PROBE", "1")
    args = tracker.programming_prompt_launch_args("codex")
    assert "project_doc_max_bytes=0" in args
    assert "skills.include_instructions=false" in args
    assert "skills.bundled.enabled=false" in args
    monkeypatch.delenv("ACC_RATE_LIMIT_PROBE")
    assert "project_doc_max_bytes=0" not in tracker.programming_prompt_launch_args("codex")
    print(None)


def test_automatic_s_detects_open_native_codex_process(monkeypatch, tmp_path):
    """Skip a live native process on its account while starting another account.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - temporary project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, polls, probes = prepare_tracker(monkeypatch, tmp_path)
    now = tracker.time.time()
    homes = [str(tmp_path / f"account-{n}") for n in (1, 2)]
    rows = [{"id": index + 1, "home": home} for index, home in enumerate(homes)]
    windows = [{"label": "5h", "used_percent": 0, "resets_at": now - 1}]
    monkeypatch.setattr(tracker, "list_instances", lambda: rows)
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: {"clis": {"codex": {"instances": [
        {"id": row["id"], "home": row["home"], "observed_at": now, "windows": windows} for row in rows
    ]}}})
    monkeypatch.setattr(tracker, "list_sessions", lambda: [])
    monkeypatch.setattr(tracker, "_status_poller_panes", lambda: set())
    monkeypatch.setattr(tracker, "all_processes", lambda: {123: {"pid": 123, "cmdline": ["/usr/bin/codex-native"]}})
    monkeypatch.setattr(tracker, "read_environ", lambda _pid: {"CODEX_HOME": homes[0]})
    assert tracker.main(["s", "--automatic"]) == 0
    assert polls == []
    assert probes == [(2, str(tmp_path))]
    print(None)


def test_monitor_schedules_automatic_codex_checks(monkeypatch):
    """Start and stop the isolated automatic worker with the public monitor.

    Parameters: monkeypatch - pytest isolation fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from contextlib import nullcontext
    from test_acc_rate_limit_refresh import load_tracker_module
    tracker = load_tracker_module()
    events = []

    class Worker:
        """Record the private worker lifecycle without spawning a process."""

        def terminate(self):
            """Record the stop request.

            Parameters: self - fake worker.
            Returns: None.
            """
            print(f"self={self}")
            events.append("terminate")
            print(None)

        def wait(self, timeout=None):
            """Record a completed wait.

            Parameters: self - fake worker; timeout - maximum wait.
            Returns: zero exit status.
            """
            print(f"self={self} timeout={timeout}")
            events.append("wait")
            print(0)
            return 0

    monkeypatch.setattr(tracker.subprocess, "Popen", lambda argv, **kwargs: events.append(argv) or Worker())
    monkeypatch.setattr(tracker, "background_status_publisher", lambda *_args: nullcontext())
    monkeypatch.setattr(tracker, "background_activity_publisher", lambda: nullcontext())
    monkeypatch.setattr(tracker, "RuntimeSourceGuard", lambda _paths: None)
    monkeypatch.setattr(tracker, "loaded_runtime_source_paths", lambda: [])
    monkeypatch.setattr(tracker, "_monitor_loop", lambda _guard, output=None: 0)
    assert tracker.cmd_monitor(None) == 0
    assert events[0][-1] == "_auto-rate-limit-worker"
    assert events[1:] == ["terminate", "wait"]
    print(None)


def test_rounded_full_window_requires_sustained_advancing_reset(monkeypatch, tmp_path):
    """Use multiple monitor samples to distinguish sliding and fixed full windows.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - temporary project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, polls, probes = prepare_tracker(monkeypatch, tmp_path)
    now = [1000000.0]
    monkeypatch.setattr(tracker.time, "time", lambda: now[0])
    monkeypatch.setattr(tracker, "list_instances", lambda: [{"id": 1}, {"id": 2}])
    monkeypatch.setattr(tracker, "_codex_account_has_live_instance", lambda _row: False)
    start = now[0]
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: {"clis": {"codex": {"instances": [
        {"id": ident, "source": "codex_pane", "observed_at": now[0], "windows": [
            {"label": "5h", "used_percent": 0, "resets_at": start + 18000 + (now[0] - start if ident == 1 else 0)}
        ]} for ident in (1, 2)
    ]}}})
    cache = {}
    for delta in (0, 60, 120, 180):
        now[0] = start + delta
        assert tracker._automatic_codex_probes(str(tmp_path), cache) is True
    assert probes == [(1, str(tmp_path))]
    assert polls == []
    print(None)


def test_automatic_s_excludes_status_poller_console_only(monkeypatch, tmp_path):
    """Ignore the status poller's own pane but preserve real account activity.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - temporary project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, polls, probes = prepare_tracker(monkeypatch, tmp_path)
    now = tracker.time.time()
    home = str(tmp_path / "account-1")
    monkeypatch.setattr(tracker, "list_instances", lambda: [{"id": 1, "home": home}])
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: {"clis": {"codex": {"instances": [
        {"id": 1, "home": home, "observed_at": now, "windows": [
            {"label": "week", "used_percent": 0, "resets_at": now - 1}]}]}}})
    monkeypatch.setattr(tracker, "list_sessions", lambda: [])
    monkeypatch.setattr(tracker, "all_processes", lambda: {123: {"pid": 123, "cmdline": ["/usr/bin/codex-native"]}})
    monkeypatch.setattr(tracker, "read_environ", lambda _pid: {"CODEX_HOME": home, "TMUX_PANE": "%7", "CODEX_AGENT_SKIP_TRACKER": "1"})
    monkeypatch.setattr(tracker, "_status_poller_panes", lambda: {"%7"}, raising=False)
    assert tracker.main(["s", "--automatic"]) == 0
    assert probes == [(1, str(tmp_path))]
    assert polls == []
    print(None)


def test_probe_home_uses_account_credentials_without_global_instructions(monkeypatch, tmp_path):
    """Give a probe its selected login without the account's instructions or skills.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - temporary directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from test_acc_rate_limit_refresh import load_tracker_module
    tracker = load_tracker_module()
    account = tmp_path / "account"
    account.mkdir()
    (account / "auth.json").write_text('{"fixture":true}')
    (account / "AGENTS.md").write_text("DO NOT LOAD")
    (account / "skills").mkdir()
    monkeypatch.setattr(tracker, "resolve_instance", lambda _id: {"id": 2, "home": str(account)})
    monkeypatch.setattr(tracker.tempfile, "tempdir", str(tmp_path))
    private = tracker._prepare_rate_limit_probe_home(2)
    assert private is not None
    assert (private / "auth.json").resolve() == (account / "auth.json").resolve()
    assert not (private / "AGENTS.md").exists()
    assert not (private / "skills").exists()
    assert (private / "probe-instructions.txt").read_text() == "No tools."
    assert (account / "AGENTS.md").read_text() == "DO NOT LOAD"
    print(None)


def test_probe_metadata_preserves_account_and_uses_private_home(monkeypatch, tmp_path):
    """Route only a synthetic Codex probe to its isolated account home.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - temporary directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from test_acc_rate_limit_refresh import load_tracker_module
    tracker = load_tracker_module()
    monkeypatch.setenv("ACC_RATE_LIMIT_PROBE", "1")
    monkeypatch.setenv("ACC_RATE_LIMIT_CODEX_HOME", str(tmp_path / "private"))
    monkeypatch.setattr(tracker, "resolve_selected_instance", lambda: {"id": 2, "home": str(tmp_path / "account")})
    monkeypatch.setattr(tracker, "launch_feature_key", lambda: "probe")
    env = tracker.agent_metadata_env("codex", str(tmp_path), "test", 1)
    assert env["CODEX_HOME"] == str(tmp_path / "private")
    assert env["ACC_CODEX_INSTANCE"] == "2"
    monkeypatch.delenv("ACC_RATE_LIMIT_PROBE")
    normal = tracker.agent_metadata_env("codex", str(tmp_path), "test", 1)
    assert normal["CODEX_HOME"] == str(tmp_path / "account")
    print(None)


def test_automatic_s_does_not_repeat_probe_after_process_restart(monkeypatch, tmp_path):
    """Keep a cooldown across separate automatic command invocations.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - temporary project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, polls, probes = prepare_tracker(monkeypatch, tmp_path)
    now = tracker.time.time()
    monkeypatch.setattr(tracker, "list_instances", lambda: [{"id": 1}])
    monkeypatch.setattr(tracker, "_codex_account_has_live_instance", lambda _row: False)
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: {"clis": {"codex": {"instances": [
        {"id": 1, "observed_at": now, "windows": [
            {"label": "5h", "used_percent": 0, "resets_at": now - 1}]}]}}})
    assert tracker.main(["s", "--automatic"]) == 0
    assert tracker.main(["s", "--automatic"]) == 0
    assert probes == [(1, str(tmp_path))]
    assert polls == []
    print(None)


def test_sliding_reset_observation_restarts_after_an_instance_closes(monkeypatch, tmp_path):
    """Do not reuse full-window samples taken while the account was busy.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - temporary project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, polls, probes = prepare_tracker(monkeypatch, tmp_path)
    now = [1000000.0]
    busy = [False]
    monkeypatch.setattr(tracker.time, "time", lambda: now[0])
    monkeypatch.setattr(tracker, "list_instances", lambda: [{"id": 1}])
    monkeypatch.setattr(tracker, "_codex_account_has_live_instance", lambda _row: busy[0])
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: {"clis": {"codex": {"instances": [
        {"id": 1, "source": "codex_pane", "observed_at": now[0], "windows": [
            {"label": "5h", "used_percent": 0, "resets_at": now[0] + 18000}]}]}}})
    cache = {}
    assert tracker._automatic_codex_probes(str(tmp_path), cache)
    busy[0] = True
    now[0] += 180
    assert tracker._automatic_codex_probes(str(tmp_path), cache)
    busy[0] = False
    now[0] += 60
    assert tracker._automatic_codex_probes(str(tmp_path), cache)
    assert probes == []
    now[0] += 180
    assert tracker._automatic_codex_probes(str(tmp_path), cache)
    assert probes == [(1, str(tmp_path))]
    assert polls == []
    print(None)


def test_native_prompt_inspection_omits_global_project_and_skill_text(monkeypatch, tmp_path):
    """Inspect actual Codex prompt assembly without making a model request.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - isolated homes and project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import os
    import shutil
    import subprocess
    import pytest
    from test_acc_rate_limit_refresh import load_tracker_module
    binary = shutil.which("codex-native") or str(Path.home() / ".local/share/linux_codex_claude_code_setup/npm/bin/codex-native")
    if not Path(binary).is_file():
        pytest.skip("native Codex prompt inspector unavailable")
    tracker = load_tracker_module()
    regular, private, project = (tmp_path / name for name in ("regular", "private", "project"))
    for path in (regular / "skills" / "demo", private, project):
        path.mkdir(parents=True)
    (regular / "AGENTS.md").write_text("GLOBAL_SENTINEL")
    (project / "AGENTS.md").write_text("PROJECT_SENTINEL")
    (regular / "skills" / "demo" / "SKILL.md").write_text(
        "---\nname: test-sentinel\ndescription: SKILL_SENTINEL\n---\nSKILL_BODY_SENTINEL\n")
    env = dict(os.environ, CODEX_HOME=str(regular))
    baseline = subprocess.run([binary, "debug", "prompt-input", "OK"], cwd=project, env=env,
                              text=True, capture_output=True, timeout=30, check=True)
    for marker in ("GLOBAL_SENTINEL", "PROJECT_SENTINEL", "test-sentinel"):
        assert marker in baseline.stdout, marker
    monkeypatch.setenv("ACC_RATE_LIMIT_PROBE", "1")
    monkeypatch.setenv("ACC_RATE_LIMIT_CODEX_HOME", str(private))
    (private / "probe-instructions.txt").write_text("No tools.")
    options = tracker.programming_prompt_launch_args("codex")
    env["CODEX_HOME"] = str(private)
    isolated = subprocess.run([binary, *options, "debug", "prompt-input", "OK"], cwd=project,
                              env=env, text=True, capture_output=True, timeout=30, check=True)
    for marker in ("GLOBAL_SENTINEL", "PROJECT_SENTINEL", "test-sentinel", "SKILL_SENTINEL"):
        assert marker not in isolated.stdout, marker
    assert "No tools." in isolated.stdout
    assert len(isolated.stdout) < len(baseline.stdout)
    print(None)


def test_worker_checks_repeatedly_in_an_empty_nonproject_directory(monkeypatch, tmp_path):
    """Run one internal worker tick without contacting any real account.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import pytest
    from test_acc_rate_limit_refresh import load_tracker_module
    tracker = load_tracker_module()
    calls = []
    monkeypatch.setattr(tracker, "_automatic_codex_probes", lambda path, previous: calls.append((path, previous)) or True)
    monkeypatch.setattr(tracker.time, "sleep", lambda _seconds: (_ for _ in ()).throw(SystemExit(0)))
    with pytest.raises(SystemExit) as stopped:
        tracker.main(["_auto-rate-limit-worker"])
    assert stopped.value.code == 0
    assert len(calls) == 1
    assert calls[0][0] != str(tmp_path)
    assert calls[0][1] == {}
    assert Path(calls[0][0]).is_dir()
    assert not (Path(calls[0][0]) / ".git").exists()
    print(None)


def test_probe_launch_uses_read_only_approval_free_runtime(monkeypatch, tmp_path):
    """Build a quiet Codex probe without granting it normal agent permissions.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - isolated project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from contextlib import nullcontext
    from test_acc_rate_limit_refresh import load_tracker_module
    tracker = load_tracker_module()
    commands = []
    monkeypatch.setenv("ACC_RATE_LIMIT_PROBE", "1")
    monkeypatch.setattr(tracker, "resolve_project_root", lambda _cwd=None: str(tmp_path))
    monkeypatch.setattr(tracker, "human_project_name", lambda _path: "test")
    monkeypatch.setattr(tracker, "locked_state", lambda: nullcontext({"agents": {}}))
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *_args: {})
    monkeypatch.setattr(tracker, "attach_phrase_automation_linkage", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(tracker, "exec_agent_command", lambda _kind, _path, _env, command: commands.append(command))
    assert tracker.launch_agent("codex", "OK", model="gpt-6-luna", reasoning_effort="low") == 127
    command = commands[0]
    assert "--yolo" not in command
    assert ["--sandbox", "read-only"] == command[1:3]
    assert ["--ask-for-approval", "never"] == command[3:5]
    print(None)


def test_monitor_survives_automatic_worker_launch_failure(monkeypatch):
    """Leave the tracker running when its auxiliary worker cannot start.

    Parameters: monkeypatch - pytest isolation fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from contextlib import nullcontext
    from test_acc_rate_limit_refresh import load_tracker_module
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker.subprocess, "Popen", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("worker unavailable")))
    monkeypatch.setattr(tracker, "background_status_publisher", lambda *_args: nullcontext())
    monkeypatch.setattr(tracker, "background_activity_publisher", lambda: nullcontext())
    monkeypatch.setattr(tracker, "RuntimeSourceGuard", lambda _paths: None)
    monkeypatch.setattr(tracker, "loaded_runtime_source_paths", lambda: [])
    monkeypatch.setattr(tracker, "_monitor_loop", lambda _guard, output=None: 0)
    monkeypatch.setattr(tracker, "append_log", lambda *_args: None)
    assert tracker.cmd_monitor(None) == 0
    print(None)


def test_automatic_s_never_probes_nonfull_expired_pane_observation(monkeypatch, tmp_path):
    """Require a full remaining allowance for expiry inferred from a pane reading.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - temporary project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, polls, probes = prepare_tracker(monkeypatch, tmp_path)
    now = tracker.time.time()
    monkeypatch.setattr(tracker, "list_instances", lambda: [{"id": 1}])
    monkeypatch.setattr(tracker, "_codex_account_has_live_instance", lambda _row: False)
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: {"clis": {"codex": {"instances": [
        {"id": 1, "observed_at": now, "windows": [
            {"label": "5h", "used_percent": 5, "resets_at": now - 1}]}]}}})
    assert tracker.main(["s", "--automatic"]) == 0
    assert probes == []
    assert polls == []
    print(None)


def test_probe_public_launch_uses_noninteractive_codex_exec(monkeypatch, tmp_path):
    """Send the probe through noninteractive Codex so trust prompts cannot block it.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - isolated project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from test_acc_rate_limit_refresh import load_tracker_module
    tracker = load_tracker_module()
    commands = []
    monkeypatch.setenv("ACC_RATE_LIMIT_PROBE", "1")
    monkeypatch.delenv("ACC_CODEX_INSTANCE", raising=False)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda _cwd=None: str(tmp_path))
    monkeypatch.setattr(tracker, "human_project_name", lambda _path: "test")
    monkeypatch.setattr(tracker, "locked_state", lambda: pytest.fail("the untracked probe must skip the session lock"))
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *_args: {})
    monkeypatch.setattr(tracker, "attach_phrase_automation_linkage", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(tracker, "exec_agent_command", lambda _kind, _path, _env, command: commands.append(list(command)))
    assert tracker.main(["ca", "-ng", "-nn", "-6", "-l", "Do not think. Say nothing."]) == 127
    assert commands[0][-3:] == ["exec", "--skip-git-repo-check", "Do not think. Say nothing."]
    print(None)


@pytest.mark.parametrize(("expired_usage", "poller_reader"), [(7, False), (0, True)])
def test_worker_starts_next_window_after_expiry(monkeypatch, tmp_path, expired_usage, poller_reader):
    """Run the worker through two five-hour rollovers without manually running acc s.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - temporary project;
        expired_usage - last usage still reported for the ended window; poller_reader - whether the status reader is running.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} expired_usage={expired_usage} poller_reader={poller_reader}")
    tracker, polls, probes = prepare_tracker(monkeypatch, tmp_path)
    homes = [str(tmp_path / f"codex-{ident}") for ident in (1, 2)]
    rows = [{"id": ident, "home": home} for ident, home in enumerate(homes, 1)]
    first_end = 1_000_000
    second_end = first_end + 60 + 18_000
    samples = iter([
        (first_end - 60, first_end - 60, first_end, 7, 0),
        (first_end, first_end - 1, first_end, 7, 0),
        (first_end + 60, first_end + 60, first_end, expired_usage, 1),
        (first_end + 120, first_end + 120, second_end, 0, 1),
        (first_end + 180, first_end + 180, second_end, 0, 1),
        (second_end + 60, second_end + 60, second_end, expired_usage, 2),
    ])
    tick = [next(samples)]
    reader_cmd = ["/usr/bin/codex-native", "app-server", "--stdio"]
    processes = {
        10: {"pid": 10, "cmdline": ["/usr/bin/agentic-cli-status", "poll"]},
        12: {"pid": 12, "ppid": 99, "cmdline": reader_cmd},
    }
    if poller_reader:
        processes[11] = {"pid": 11, "ppid": 10, "cmdline": reader_cmd}

    def status():
        """Publish matching metadata for the current worker tick.

        Parameters: none.
        Returns: poller status for both Codex accounts.
        """
        print("parameters=none")
        _, observed, reset, used, _ = tick[0]
        result = {"clis": {"codex": {"instances": [
            {"id": row["id"], "timer_home": row["home"], "timer_observed_at": observed,
             "timer_windows": [{"label": "5h", "used_percent": used, "resets_at": reset}]}
            for row in rows
        ]}}}
        print(result)
        return result

    def advance(seconds):
        """Assert the current tick's launches and advance the fake worker clock.

        Parameters: seconds - delay requested by the worker.
        Returns: None.
        """
        print(f"seconds={seconds}")
        assert seconds == 2
        _, _, _, _, expected = tick[0]
        assert probes == [(1, str(tracker.STATE_DIR / "auto-rate-limit-work"))] * expected, tick[0]
        next_tick = next(samples, None)
        if next_tick is None:
            raise SystemExit(0)
        tick[0] = next_tick
        print(None)

    monkeypatch.setattr(tracker.time, "time", lambda: tick[0][0])
    monkeypatch.setattr(tracker.time, "sleep", advance)
    monkeypatch.setattr(tracker, "read_rate_limit_status", status)
    monkeypatch.setattr(tracker, "list_instances", lambda: rows)
    monkeypatch.setattr(tracker, "list_sessions", lambda: [])
    monkeypatch.setattr(tracker, "_status_poller_panes", lambda: set())
    monkeypatch.setattr(tracker, "all_processes", lambda: processes)
    monkeypatch.setattr(tracker, "read_environ", lambda pid: {
        "CODEX_HOME": homes[pid - 11], "CODEX_AGENT_SKIP_TRACKER": "1",
    })
    with pytest.raises(SystemExit) as stopped:
        tracker.main(["_auto-rate-limit-worker"])
    assert stopped.value.code == 0
    assert polls == []
    print(None)


@pytest.mark.parametrize(("agent_changes", "editor_conversation", "expected"), [
    ({}, False, True),
    ({"active_turn": True}, False, False),
    ({"active_completed_at": ""}, False, False),
    ({"session_completion_pending_hook": True}, False, False),
    ({"pid": 99}, False, False),
    ({}, True, False),
])
def test_automatic_s_checks_work_in_open_codex_sessions(
    monkeypatch, tmp_path, agent_changes, editor_conversation, expected,
):
    """Allow a completed CX1 pane to stay open without probing during uncertain or active work.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - isolated project; agent_changes - edits to the tracked run;
        editor_conversation - whether the editor bridge has an open conversation; expected - whether the account should probe.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} agent_changes={agent_changes} editor_conversation={editor_conversation} expected={expected}")
    tracker, polls, probes = prepare_tracker(monkeypatch, tmp_path)
    home = str(tmp_path / ".codex")
    now = tracker.time.time()
    monkeypatch.setattr(tracker, "list_instances", lambda: [{"id": 1, "home": home}])
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: {"clis": {"codex": {"instances": [
        {"id": 1, "timer_home": home, "timer_observed_at": now,
         "timer_windows": [{"label": "5h", "used_percent": 0, "resets_at": None}]},
    ]}}})
    env = {"CODEX_HOME": home, "ACC_CODEX_INSTANCE": "1", "CODEX_AGENT_FEATURE_KEY": "fixture", "TMUX_PANE": "%1"}
    monkeypatch.setattr(tracker, "list_sessions", lambda: [
        {"kind": "codex", "tmux_name": "acc-codex-fixture", "launch_env": env},
    ])
    monkeypatch.setattr(tracker, "tmux_has_session", lambda name: name == "acc-codex-fixture")
    monkeypatch.setattr(tracker, "_status_poller_panes", lambda: set())
    monkeypatch.setattr(tracker, "all_processes", lambda: {
        10: {"pid": 10, "ppid": 9, "cmdline": ["bash", "/home/test/.local/bin/codex"]},
        11: {"pid": 11, "ppid": 10, "cmdline": ["/opt/codex-native"]},
        20: {"pid": 20, "ppid": 9, "cmdline": ["Cursor --type=utility --extension-host"]},
        21: {"pid": 21, "ppid": 20, "cmdline": [
            "/home/test/.cursor/extensions/openai.chatgpt-26.1111.21308-linux-x64/bin/linux-x86_64/codex",
            "-c", "features.code_mode_host=true", "app-server", "--analytics-default-enabled",
        ]},
    })
    monkeypatch.setattr(tracker, "read_environ", lambda pid: {
        10: env, 11: {**env, "CODEX_AGENT_RUN_ID": "codex-fixture"}, 21: {"CODEX_HOME": home},
    }[pid])
    agent = {"pid": 10, "kind": "codex", "codex_home": home, "feature_key": "fixture",
             "active_turn": False, "active_completed_at": "2026-11-19T09:00:00+00:00", **agent_changes}
    monkeypatch.setattr(tracker, "load_state", lambda: {"agents": {"codex-fixture": agent}})
    descriptors = tmp_path / "editor-fds"
    descriptors.mkdir()
    if editor_conversation:
        (descriptors / "9").symlink_to(tmp_path / "rollout-fixture.jsonl")
    original_iterdir = Path.iterdir
    original_readlink = Path.readlink
    monkeypatch.setattr(Path, "iterdir", lambda path: original_iterdir(
        descriptors if path == Path("/proc/21/fd") else path
    ))
    monkeypatch.setattr(Path, "readlink", lambda path: (
        Path("/opt/Cursor/cursor") if path == Path("/proc/20/exe") else original_readlink(path)
    ))

    assert tracker.main(["s", "--automatic"]) == 0
    assert probes == ([(1, str(tmp_path))] if expected else [])
    assert polls == []
    print(None)


@pytest.mark.parametrize(("label", "duration", "sliding"), [
    ("5h", 18_000, True), ("week", 604_800, True), ("5h", 18_000, False),
])
def test_worker_launches_on_first_verified_fast_rollover(
    monkeypatch, tmp_path, label, duration, sliding,
):
    """Verify prompt launch on a fresh sliding pair and never on duplicate or fixed readings.

    Parameters: monkeypatch - test isolation; tmp_path - test state; label - quota window; duration - quota seconds;
        sliding - whether the second metadata reset moves with its observation.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} label={label} duration={duration} sliding={sliding}")
    tracker, polls, probes = prepare_tracker(monkeypatch, tmp_path)
    start = 1_000_000
    home = str(tmp_path / "account")
    row = {"id": 1, "timer_home": home, "timer_observed_at": start,
           "timer_windows": [{"label": label, "used_percent": 0, "resets_at": start + duration}]}
    current = [start]

    def advance(seconds):
        """Advance two-second ticks and publish a distinct observation after five seconds.

        Parameters: seconds - requested sleep interval.
        Returns: None.
        """
        print(f"seconds={seconds}")
        if current[0] >= start + 6:
            assert probes == ([(1, str(tracker.STATE_DIR / "auto-rate-limit-work"))] if sliding else [])
            raise SystemExit(0)
        assert probes == []
        current[0] += seconds
        if current[0] >= start + 6:
            row["timer_observed_at"] = start + 5
            row["timer_windows"][0]["resets_at"] = start + duration + (5 if sliding else 0)
        print(None)

    monkeypatch.setattr(tracker.time, "time", lambda: current[0])
    monkeypatch.setattr(tracker.time, "sleep", advance)
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: {"clis": {"codex": {"instances": [row]}}})
    monkeypatch.setattr(tracker, "list_instances", lambda: [{"id": 1, "home": home}])
    monkeypatch.setattr(tracker, "_codex_account_has_live_instance", lambda _row: False)
    with pytest.raises(SystemExit) as stopped:
        tracker.main(["_auto-rate-limit-worker"])
    assert stopped.value.code == 0
    assert polls == []
    print(None)


@pytest.mark.parametrize("evidence", ["complete", "new-turn", "read-only", "missing", "historical", "tracked-active"])
def test_worker_recovers_native_completion_without_tracker_receipt(monkeypatch, tmp_path, evidence):
    """Start CX1's sliding windows only with proof that its open pane has finished.

    Parameters: monkeypatch - pytest isolation; tmp_path - isolated account and state;
        evidence - kind of native and tracker evidence supplied to the worker.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} evidence={evidence}")
    tracker, polls, probes = prepare_tracker(monkeypatch, tmp_path)
    home = tmp_path / "account"
    rollout_id = "00000000-0000-0000-0000-000000000001"
    rollout = home / "sessions" / f"rollout-{rollout_id}.jsonl"
    rollout.parent.mkdir(parents=True)
    records = [
        {"type": "session_meta", "payload": {"id": rollout_id}},
        {"type": "event_msg", "timestamp": "2026-12-08T10:18:34Z",
         "payload": {"type": "task_started", "turn_id": "first"}},
        {"type": "event_msg", "timestamp": "2026-12-08T10:22:24Z",
         "payload": {"type": "task_complete", "turn_id": "first"}},
    ]
    if evidence == "new-turn":
        records.append({"type": "event_msg", "timestamp": "2026-12-08T10:49:00Z",
                        "payload": {"type": "task_started", "turn_id": "next"}})
    rollout.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    descriptors = tmp_path / "descriptors"
    descriptors.mkdir()
    if evidence != "missing":
        (descriptors / "40").symlink_to(rollout)
    fdinfo = tmp_path / "fdinfo"
    fdinfo.write_text("flags:\t02102000\n" if evidence == "read-only" else "flags:\t02102002\n", encoding="utf-8")
    original_iterdir, original_read_text = Path.iterdir, Path.read_text
    monkeypatch.setattr(Path, "iterdir", lambda path: original_iterdir(
        descriptors if path == Path("/proc/11/fd") else path
    ))
    monkeypatch.setattr(Path, "read_text", lambda path, *args, **kwargs: original_read_text(
        fdinfo if path == Path("/proc/11/fdinfo/40") else path, *args, **kwargs
    ))
    env = {"CODEX_HOME": str(home), "ACC_CODEX_INSTANCE": "1", "CODEX_AGENT_FEATURE_KEY": "fixture"}
    monkeypatch.setattr(tracker, "list_instances", lambda: [{"id": 1, "home": str(home)}])
    monkeypatch.setattr(tracker, "list_sessions", lambda: [
        {"kind": "codex", "tmux_name": "acc-codex-fixture", "launch_env": env},
    ])
    monkeypatch.setattr(tracker, "tmux_has_session", lambda name: name == "acc-codex-fixture")
    monkeypatch.setattr(tracker, "_status_poller_panes", lambda: set())
    monkeypatch.setattr(tracker, "all_processes", lambda: {
        10: {"pid": 10, "ppid": 9, "cmdline": ["bash", "/home/test/.local/bin/codex"]},
        11: {"pid": 11, "ppid": 10, "cmdline": ["/opt/codex-native"]},
    })
    monkeypatch.setattr(tracker, "read_environ", lambda pid: (
        {**env, "CODEX_AGENT_RUN_ID": "codex-fixture"} if pid == 11 else env
    ))
    agent = {"kind": "codex", "pid": 10, "codex_home": str(home), "feature_key": "fixture",
             "active_turn": evidence == "tracked-active", "active_turn_id": "",
             "started_at": "2026-12-08T10:30:00Z" if evidence == "historical" else "2026-12-08T10:16:06Z"}
    monkeypatch.setattr(tracker, "load_state", lambda: {"agents": {"codex-fixture": agent}})
    start = 1_796_726_200
    tick = [start]
    row = {"id": 1, "timer_home": str(home), "timer_observed_at": start, "timer_windows": [
        {"label": "5h", "used_percent": 0, "resets_at": start + 18_004},
        {"label": "week", "used_percent": 0, "resets_at": start + 604_804},
    ]}
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: {"clis": {"codex": {"instances": [row]}}})
    monkeypatch.setattr(tracker.time, "time", lambda: tick[0])

    def advance(seconds):
        """Publish the next independent sample when the worker sleeps.

        Parameters: seconds - clock step requested by the worker.
        Returns: None.
        """
        print(f"seconds={seconds}")
        if tick[0] > start:
            raise SystemExit(0)
        assert not probes
        tick[0] += 60
        row["timer_observed_at"] = tick[0]
        for window in row["timer_windows"]:
            window["resets_at"] += 60
        print(None)

    monkeypatch.setattr(tracker.time, "sleep", advance)
    with pytest.raises(SystemExit) as stopped:
        tracker.main(["_auto-rate-limit-worker"])
    assert stopped.value.code == 0
    assert probes == ([(1, str(tracker.STATE_DIR / "auto-rate-limit-work"))] if evidence == "complete" else [])
    assert not polls
    print(None)


def test_automatic_s_starts_idle_antigravity_pools_once(monkeypatch, tmp_path):
    """Start both idle pools once through the public automatic command.

    Parameters: monkeypatch - isolated runtime fixture; tmp_path - temporary project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, _, _ = prepare_tracker(monkeypatch, tmp_path)
    now = tracker.time.time()
    windows = [
        {"label": "5h", "used_percent": 0, "resets_at": now - 1},
        {"label": "Claude/GPT 5h", "used_percent": 0, "resets_at": None},
    ]
    status = {"clis": {"antigravity": {
        "available": True, "enabled": True, "source": "antigravity_usage",
        "observed_at": now, "windows": windows,
    }}}
    calls = []
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: status)
    monkeypatch.setattr(tracker, "live_wrapped_sessions", lambda **kwargs: [], raising=False)
    monkeypatch.setattr(tracker, "_spawn_antigravity_probe",
                        lambda model: calls.append(model), raising=False)
    for _ in range(2):
        assert tracker.main(["s", "--automatic"]) == 0
    assert calls == ["gemini-4-hydrogen-low", "claude-sonnet-5-5-low"]
    print(None)


@pytest.mark.parametrize(("active", "expected"), [(True, []), (False, ["gemini-4-hydrogen-low"])])
def test_antigravity_quota_checks_open_idle_session(monkeypatch, tmp_path, active, expected):
    """Distinguish a working Antigravity terminal from a registered idle terminal.

    Parameters: monkeypatch - runtime stub fixture; tmp_path - isolated project;
        active - active-turn flag; expected - eligible native model launches.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} active={active} expected={expected}")
    tracker, _, _ = prepare_tracker(monkeypatch, tmp_path)
    now = tracker.time.time()
    status = {"clis": {"antigravity": {
        "available": True, "enabled": True, "source": "antigravity_usage", "observed_at": now,
        "windows": [{"label": "5h", "used_percent": 0, "resets_at": now + 18_000}],
    }}}
    calls = []
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: status)
    monkeypatch.setattr(tracker, "live_wrapped_sessions", lambda: [
        {"kind": "antigravity", "launch_env": {"CODEX_AGENT_FEATURE_KEY": "test"}},
    ])
    monkeypatch.setattr(tracker, "load_state", lambda: {"agents": {"test": {
        "kind": "antigravity", "feature_key": "test", "active_turn": active,
        "started_at": "2020-01-01T00:00:00+00:00",
    }}})
    monkeypatch.setattr(tracker, "_spawn_antigravity_probe", lambda model: calls.append(model))
    assert tracker.main(["s", "--automatic"]) == 0
    assert calls == expected
    print(None)


def test_automatic_antigravity_probe_uses_empty_private_agent(monkeypatch, tmp_path):
    """Run the automatic entrypoint with local instructions and process overrides present.

    Parameters: monkeypatch - isolated environment; tmp_path - simulated user home and executable.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker, _, _ = prepare_tracker(monkeypatch, tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "custom-settings"))
    monkeypatch.setenv("ACC_WORKFLOW_FILE", str(tmp_path / "workflow.md"))
    monkeypatch.setenv("GEMINI_API_KEY", "fake-alternate-login")
    (tmp_path / "AGENTS.md").write_text("Private interactive instructions.")
    binary = tmp_path / ".local/share/linux_codex_claude_code_setup/antigravity/agy"
    binary.parent.mkdir(parents=True)
    binary.write_text('#!/bin/sh\n[ "$PWD" = "$HOME" ] && [ -z "$GEMINI_API_KEY" ]\n')
    binary.chmod(0o700)
    now = tracker.time.time()
    status = {"clis": {"antigravity": {
        "available": True, "enabled": True, "source": "antigravity_usage", "observed_at": now,
        "windows": [{"label": "5h", "used_percent": 0, "resets_at": now - 1}],
    }}}
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: status)
    monkeypatch.setattr(tracker, "live_wrapped_sessions", lambda: [])
    commands = []
    popen = tracker.subprocess.Popen

    def observe(argv, **kwargs):
        """Check the probe profile and let its real cleanup wrapper run.

        Parameters: argv - child arguments; kwargs - child environment and process options.
        Returns: the process used by the probe.
        """
        print(f"argv={argv} kwargs={kwargs}")
        env = kwargs["env"]
        home = Path(env["HOME"])
        assert home != tmp_path and kwargs["cwd"] == home
        assert not (home / "AGENTS.md").exists()
        for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
            assert Path(env[name]).is_relative_to(home)
        assert not {"ACC_WORKFLOW_FILE", "GEMINI_API_KEY", "CODEX_AGENT_RUN_ID"} & env.keys()
        definition = home / ".gemini/config/agents/quota-probe/agent.md"
        frontmatter, body = definition.read_text().split("---", 2)[1:]
        assert "tools: []" in frontmatter and "skills: []" in frontmatter and not body.strip()
        assert argv[argv.index(str(binary)) + 1:] == [
            "--agent", "quota-probe", "--model", "gemini-4-hydrogen-low", "--sandbox",
            "--disable-slash-commands", "--print-timeout", "45s", "--output-format", "json", "-p", "Say OK.",
        ]
        result = popen(argv, **kwargs)
        commands.append((home, result))
        print(result)
        return result

    monkeypatch.setattr(tracker.subprocess, "Popen", observe)
    assert tracker.main(["s", "--automatic"]) == 0
    assert len(commands) == 1
    home, child = commands[0]
    assert child.wait(timeout=10) == 0
    assert not home.exists()
    print(None)
