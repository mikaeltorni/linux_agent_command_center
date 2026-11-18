"""Public checks for automatic idle Codex quota-window starts."""

from pathlib import Path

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
    for marker in ("GLOBAL_SENTINEL", "PROJECT_SENTINEL", "SKILL_SENTINEL"):
        assert marker in baseline.stdout, marker
    monkeypatch.setenv("ACC_RATE_LIMIT_PROBE", "1")
    monkeypatch.setenv("ACC_RATE_LIMIT_CODEX_HOME", str(private))
    (private / "probe-instructions.txt").write_text("No tools.")
    options = tracker.programming_prompt_launch_args("codex")
    env["CODEX_HOME"] = str(private)
    isolated = subprocess.run([binary, *options, "debug", "prompt-input", "OK"], cwd=project,
                              env=env, text=True, capture_output=True, timeout=30, check=True)
    for marker in ("GLOBAL_SENTINEL", "PROJECT_SENTINEL", "SKILL_SENTINEL"):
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


def test_automatic_s_never_probes_nonfull_expired_observation(monkeypatch, tmp_path):
    """Ignore an expired reading until the account actually reports full usage.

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
    from contextlib import nullcontext
    from test_acc_rate_limit_refresh import load_tracker_module
    tracker = load_tracker_module()
    commands = []
    monkeypatch.setenv("ACC_RATE_LIMIT_PROBE", "1")
    monkeypatch.delenv("ACC_CODEX_INSTANCE", raising=False)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda _cwd=None: str(tmp_path))
    monkeypatch.setattr(tracker, "human_project_name", lambda _path: "test")
    monkeypatch.setattr(tracker, "locked_state", lambda: nullcontext({"agents": {}}))
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *_args: {})
    monkeypatch.setattr(tracker, "attach_phrase_automation_linkage", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(tracker, "exec_agent_command", lambda _kind, _path, _env, command: commands.append(list(command)))
    assert tracker.main(["ca", "-ng", "-nn", "-6", "-l", "Do not think. Say nothing."]) == 127
    assert commands[0][-3:] == ["exec", "--skip-git-repo-check", "Do not think. Say nothing."]
    print(None)
