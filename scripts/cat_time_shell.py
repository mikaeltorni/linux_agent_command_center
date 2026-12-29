"""codex-agent-tracker — time parsing, shell join, pxpipe proxy and agent command exec.
"""
#!/usr/bin/python3
import argparse
import os
import acc_native
import shutil
import subprocess
import sys
import socket
import time
from datetime import datetime, timezone
from pathlib import Path




def parse_time(value: str | None) -> datetime | None:
    """Parse an ISO timestamp into a datetime.
    Parameters: value - ISO time or empty input.
    Returns: parsed datetime or None.
    """
    print(f"value={value}", file=sys.stderr)
    if not value:
        print(None, file=sys.stderr)
        return None
    try:
        output = datetime.fromisoformat(value)
        print(output, file=sys.stderr)
        return output
    except Exception:
        print(None, file=sys.stderr)
        return None


def _shell_request(step: str, **fields):
    """Ask the native session planner for a shell decision.
    Parameters: step - launch operation; fields - private runtime inputs.
    Returns: decoded decision for this operation.
    """
    print(f"step={step} fields=<private>", file=sys.stderr)
    result = acc_native.call(None, "session_lifecycle", action="shell", step=step, **fields)
    print("result=<private>", file=sys.stderr)
    return result


def shell_join(command: list[str]) -> str:
    """Render command arguments for shell display.
    Parameters: command - literal arguments.
    Returns: shell-safe command text.
    """
    print("command=<private>", file=sys.stderr)
    output = _shell_request("join", command=command)
    print("result=<private>", file=sys.stderr)
    return output


def pxpipe_proxy_available() -> bool:
    """Return whether an ACC-owned, global, or npx-cached pxpipe package exists.
    Parameters: none.
    Returns: whether detection succeeded.
    """
    print("parameters=none", file=sys.stderr)
    if not PXPIPE_PROXY_HELPER.is_file():
        print(False, file=sys.stderr)
        return False
    try:
        result = subprocess.run(
            [str(PXPIPE_PROXY_HELPER), "--detect"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        append_log(f"pxpipe detection failed: {exc}")
        print(False, file=sys.stderr)
        return False
    output = result.returncode == 0
    print(output, file=sys.stderr)
    return output


def ensure_pxpipe_proxy_running() -> bool:
    """Start the pxpipe user service and wait briefly for its loopback socket.
    Parameters: none.
    Returns: whether the local service is ready.
    """
    print("parameters=none", file=sys.stderr)
    def listening() -> bool:
        """Return whether a process accepts TCP connections on pxpipe's port.
        Parameters: none.
        Returns: whether the port accepts connections.
        """
        print("parameters=none", file=sys.stderr)
        try:
            with socket.create_connection(("127.0.0.1", 47821), timeout=0.1):
                print(True, file=sys.stderr)
                return True
        except OSError:
            print(False, file=sys.stderr)
            return False

    if listening():
        print(True, file=sys.stderr)
        return True
    try:
        result = subprocess.run(
            ["systemctl", "--user", "start", PXPIPE_PROXY_SERVICE],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        append_log(f"pxpipe service start failed: {exc}")
        print(False, file=sys.stderr)
        return False
    if result.returncode != 0:
        append_log(f"pxpipe service start failed rc={result.returncode}")
        print(False, file=sys.stderr)
        return False
    for _ in range(20):
        if listening():
            append_log("pxpipe proxy ready on 127.0.0.1:47821")
            print(True, file=sys.stderr)
            return True
        time.sleep(0.1)
    append_log("pxpipe service started but port 47821 did not become ready")
    print(False, file=sys.stderr)
    return False


def _prompt_from_agent_command(command: list[str]) -> str:
    """Best-effort extraction of the user prompt from a launch command argv.
    Parameters: command - agent arguments.
    Returns: probable prompt or empty text.
    """
    print("command=<private>", file=sys.stderr)
    output = _shell_request("prompt", command=command)
    print("result=<private>", file=sys.stderr)
    return output


def _tracker_executable_path() -> str:
    """Return the tracker executable path for in-tmux relaunch.
    Parameters: none.
    Returns: resolved launcher or fallback name.
    """
    print("parameters=none", file=sys.stderr)
    if sys.argv and sys.argv[0]:
        candidate = Path(sys.argv[0])
        if candidate.exists():
            output = str(candidate)
            print(output, file=sys.stderr)
            return output
    resolved = shutil.which("codex-agent-tracker") or shutil.which("agent-command-center")
    output = resolved or "codex-agent-tracker"
    print(output, file=sys.stderr)
    return output


def apply_opencode_theme(env: dict[str, str]) -> None:
    """Select a transparent background for one standalone OpenCode child.

    Parameters: env - mutable child environment after session restoration.
    Returns: None. Unusable settings leave the launch unchanged.
    """
    print("env=<redacted environment>", file=sys.stderr)
    from acc_native import call
    from kitty_background_logo import background_logo_enabled

    if background_logo_enabled(env):
        try:
            overrides = call(
                None,
                "opencode_theme",
                home=env.get("HOME", ""),
                config_home=env.get("XDG_CONFIG_HOME", ""),
                config_dir=env.get("OPENCODE_CONFIG_DIR", ""),
                overrides=env.get("OPENCODE_CLI_CONFIG_CONTENT", ""),
            )
            if overrides:
                env["OPENCODE_CLI_CONFIG_CONTENT"] = overrides
        except (OSError, RuntimeError) as exc:
            # A read-only home or damaged OpenCode settings must never block a launch.
            append_log(f"opencode theme skipped: {exc}")
    print(None, file=sys.stderr)


def terminal_history_command(
    kind: str, command: list[str], env: dict[str, str],
) -> list[str]:
    """Apply native terminal defaults at the final launch/resume boundary.

    Parameters: kind - runtime kind; command - runtime argv; env - mutable child environment mapping.
    Returns: argv after applying native terminal defaults.
    """
    print(f"kind={kind} command=<redacted argv, {len(command)} items> env=<private>", file=sys.stderr)
    replacement, defaults, theme = _shell_request("history", kind=kind, command=command)
    for name, value in defaults.items():
        env.setdefault(name, value)
    if theme:
        apply_opencode_theme(env)
    result = command if replacement is None else replacement
    print(f"<redacted argv, {len(result)} items>", file=sys.stderr)
    return result


def record_run(step, arguments) -> None:
    """Record a run without letting a damaged agent table stop the agent.

    Parameters: step - tracker command to call; arguments - its options.
    Returns: None.
    """
    print(f"step={step.__name__} arguments=<private run>", file=sys.stderr)
    try:
        step(arguments)
    except DamagedStateError as exc:
        append_log(f"{step.__name__} skipped: {exc}")
        print(f"acc: {exc}", file=sys.stderr)
    print(None, file=sys.stderr)


def _registration_args(kind, project_path, env, merged_env, plan, token):
    """Prepare tracker metadata separately from child process execution.
    Parameters: kind - runtime key; project_path - working directory; env - explicit launch settings;
        merged_env - child environment; plan - native launch decisions; token - run identifier.
    Returns: arguments for the start event.
    """
    print(f"kind={kind} project_path=<private> env=<private> merged_env=<private> plan=<private> token=<private>", file=sys.stderr)
    start_args = argparse.Namespace(
        token=token,
        label=env.get("ACC_LABEL", AGENT_TYPES[kind]["display"]),
        kind=kind,
        pid=plan["pid"],
        cwd=project_path,
        command=plan["command"],
        voice=env.get("CODEX__TTS_VOICE", ""),
        codex_home=env.get("CODEX_HOME", AGENT_TYPES[kind]["codex_home"]),
        lmstudio_model=env.get("ACC_LMSTUDIO_MODEL", ""),
        model_name=env.get("ACC_MODEL_NAME", ""),
        project_path=env.get("ACC_PROJECT_PATH", project_path),
        project_name=env.get("ACC_AGENT_PROJECT_NAME", ""),
        completion_message=env.get("ACC_COMPLETION_MESSAGE", ""),
        feature_key=merged_env.get("ACC_FEATURE_KEY", ""),
        instance_number=env.get("ACC_INSTANCE", ""),
        agent_display=env.get("ACC_DISPLAY", AGENT_TYPES[kind]["display"]),
        queue_id="",
        followup_chain="",
        kitty_window_id=merged_env.get("KITTY_WINDOW_ID", ""),
        terminal_device=merged_env.get("ACC_TERMINAL_DEVICE", ""),
        quiet=True,
    )
    print("start_args=<private>", file=sys.stderr)
    return start_args


def _exec_agent_command_impl(
    kind: str,
    project_path: str,
    env: dict[str, str],
    command: list[str],
) -> None:
    """Run the native process with ACC-owned lifecycle registration.

    Parameters: kind - runtime kind; project_path - launch working directory;
        env - launch metadata and environment overrides; command - runtime argv.
    Returns: None; replaces the process or exits with the native child's status.
    """
    print(f"kind={kind} project_path=<private> env=<private> command=<private>", file=sys.stderr)
    merged_env = os.environ.copy()
    merged_env.update(env)
    command = terminal_history_command(kind, command, merged_env)
    append_log(f"terminal history defaults applied kind={kind}")
    if kind == "opencode":
        effective_model = (
            _extract_model_from_command(command)
            or _extract_model_from_opencode_config(merged_env.get("OPENCODE_CONFIG_CONTENT", ""))
            or merged_env.get(AGENT_TYPES["opencode"]["model_env"], "")
            or default_model_for_kind("opencode")
        )
        policy_error = enforce_public_repo_model_policy(
            "opencode", effective_model, project_path
        )
        if policy_error:
            print(policy_error, file=sys.stderr)
            sys.exit(2)
    if kind == "claude":
        # Resolve this after tmux/session restoration so the token never enters
        # the persisted launch metadata or the session-exec command line.
        merged_env = load_claude_oauth_token(merged_env)
    if kind == "claude" and merged_env.get("ANTHROPIC_BASE_URL") == PXPIPE_PROXY_URL:
        if not ensure_pxpipe_proxy_running():
            merged_env.pop("ANTHROPIC_BASE_URL", None)
            append_log("Claude launch falling back to the direct Anthropic endpoint")
    plan = _shell_request(
        "child", kind=kind, command=command, pid=os.getpid(), timestamp=time.time_ns(),
        image_option=INITIAL_IMAGES_OPTION, has_session=bool(env.get("ACC_ANTIGRAVITY_SESSION_ID")),
        probe=merged_env.get(RATE_LIMIT_PROBE_ENV, ""), truthy=list(TRUTHY),
    )
    if plan["clean_hub"]:
        for var in CLINE_HUB_ENV_VARS:
            merged_env.pop(var, None)
    if plan["require_root"]:
        require_git_project_root(project_path)
    os.chdir(project_path)
    token = plan["env"].get("ACC_RUN_ID")
    if token:
        merged_env.update(plan["env"])
        if plan["clear_session"]:
            merged_env.pop("ACC_ANTIGRAVITY_SESSION_ID", None)
        start_args = _registration_args(kind, project_path, env, merged_env, plan, token)
        record_run(cmd_start, start_args)
        status = 127
        try:
            if plan["images"] or (kind == "antigravity" and needs_antigravity_initial_submit(command)):
                status = run_with_initial_images(command, merged_env)
            else:
                exec_agent_runner(kind, token, command, merged_env)
                result = subprocess.run(command, env=merged_env, check=False)
                status = _shell_request("status", code=result.returncode)
        except OSError as exc:
            append_log(f"tracked child launch failed kind={kind} error={type(exc).__name__}")
        finally:
            if plan["marker"]:
                from antigravity_status import launch_status_path

                launch_status_path(STATE_DIR, token).unlink(missing_ok=True)
            record_run(cmd_finish, argparse.Namespace(token=token, status=status, quiet=True))
        raise SystemExit(status)
    os.execvpe(command[0], command, merged_env)
    print(None, file=sys.stderr)


def exec_agent_runner(kind: str, token: str, command: list[str], env: dict[str, str]) -> None:
    """Hand a registered run to the small native process that waits for the agent.

    The process ID stays the same. The runner records the end of the run.
    Parameters: kind - runtime key; token - registered run; command - agent argv; env - its environment.
    Returns: None only when the runner is not installed beside the tracker, as in a source checkout.
    """
    print(f"kind={kind} token=<private> command=<private> env=<private>", file=sys.stderr)
    runner = Path(__file__).resolve().with_name("acc-agent-run")
    if os.access(runner, os.X_OK):
        marker = ""
        if kind == "antigravity":
            from antigravity_status import launch_status_path

            marker = str(launch_status_path(STATE_DIR, token))
        args = _shell_request(
            "runner", runner=str(runner), tracker=str(runner.with_name("codex-agent-tracker")),
            token=token, marker=marker, command=command,
        )
        os.execve(runner, args, env)
    print(None, file=sys.stderr)


def should_wrap_agent_launch(kind: str, transfer_receiver: bool) -> bool:
    """Apply the shared tmux wrapping rule for a launch.

    Parameters: kind - runtime key; transfer_receiver - whether this receives an ACC session transfer.
    Returns: whether to attempt a new tracked tmux session.
    """
    print(f"kind={kind} transfer_receiver={transfer_receiver}", file=sys.stderr)
    result = _shell_request(
        "wrap", kind=kind, kinds=list(TMUX_WRAP_KINDS), receiver=transfer_receiver,
        enabled=sessions_enabled(), active=session_run_active(),
    )
    print(result, file=sys.stderr)
    return result


def exec_agent_command(kind: str, project_path: str, env: dict[str, str], command: list[str]) -> None:
    """Run or replace the current process with an agent command.

    Thin wrapper delegating to _exec_agent_command_body.
    Parameters: kind - runtime; project_path - working directory; env - launch settings; command - literal arguments.
    Returns: the _exec_agent_command_body result.
    """
    print(f"kind={kind} project_path=<private> env=<private> command=<private>", file=sys.stderr)
    _result = _exec_agent_command_body(kind, project_path, env, command)
    print(_result, file=sys.stderr)
    return _result

def _exec_agent_command_body(kind: str, project_path: str, env: dict[str, str], command: list[str]) -> None:
    """Run or replace the current process with an agent command.

    Thin wrapper delegating to __exec_agent_command_body_impl.
    Parameters: kind - runtime; project_path - working directory; env - launch settings; command - literal arguments.
    Returns: the __exec_agent_command_body_impl result.
    """
    print(f"kind={kind} project_path=<private> env=<private> command=<private>", file=sys.stderr)
    _result = __exec_agent_command_body_impl(kind, project_path, env, command)
    print(_result, file=sys.stderr)
    return _result

def _wrap_command(kind, project_path, env, command):
    """Prepare a fresh tmux launch with one prompt lookup.
    Parameters: kind - runtime key; project_path - working directory; env - launch settings; command - arguments.
    Returns: the terminal wrapper exit status.
    """
    print(f"kind={kind} project_path=<private> env=<private> command=<private>", file=sys.stderr)
    prompt = _prompt_from_agent_command(command)
    summary = resolve_summary_label(
        project_path,
        kind,
        feature_key=env.get("ACC_FEATURE_KEY", ""),
        raw_prompt=prompt,
    )
    status = wrap_launch_in_tmux(
        kind=kind,
        project_path=project_path,
        project_name=env.get("ACC_AGENT_PROJECT_NAME", ""),
        env=env,
        command=command,
        summary=summary,
        tracker_executable=_tracker_executable_path(),
        copy_prompt=str(
            getattr(command, "copy_prompt", "")
            or prompt
        ),
        pre_launch_runtime_session_id=lookup_runtime_session_id(kind, project_path, env),
        log_fn=append_log,
    )
    print(status, file=sys.stderr)
    return status


def __exec_agent_command_body_impl(kind: str, project_path: str, env: dict[str, str], command: list[str]) -> None:
    """Run or replace the current process with an agent command.

    When agent sessions are enabled, fresh launches for covered kinds are
    spawned in a dedicated detached tmux session and the launcher attaches to
    it. Resume-only flows and in-session ``session-exec`` children skip the wrap.
    Transfer receivers always require the wrapped lifecycle independently of
    that optional shell flag, so their persisted source marker overrides both
    a missing ``SESSIONS`` flag and an inherited ``SESSION_RUN`` guard.
    Grok participates in the launch wrap (see :data:`TMUX_WRAP_KINDS`) so both
    ``ga`` and bare ``grok`` run in a tracked ``acc-grok-*`` session rooted at
    the selected project worktree.

    Claude, Cline, Grok, and OpenCode run through ACC-owned binary wrappers
    (``~/.local/bin/{claude,cline,grok,opencode}``), so the direct (non-tmux)
    path sets ``ACC_RAW_LAUNCH`` before launching the child.
    That makes the wrapper run its underlying binary instead of re-dispatching
    through ``raw-launch`` (which would recurse) while still bracketing the child
    process with tracker start/finish events. It makes ``cca``, ``cla``, and
    ``ga`` lifecycle speech reliable even when an upstream notify hook is absent
    or changes behavior. Codex/Qwen retain their dedicated wrappers because those
    also manage native follow-up handling.

    For Cline launches, :data:`CLINE_HUB_ENV_VARS` are stripped so a fresh
    session connects to the existing hub daemon instead of starting a
    conflicting one (EADDRINUSE).

    Grok's tmux decision is logged when session wrapping is enabled so a runtime
    log can distinguish the intended tracked session from a direct fallback.

    Parameters: kind - runtime kind; project_path - project directory; env - launch metadata; command - runtime arguments.
    Returns: None when the process is replaced or the child returns.
    """
    print(f"kind={kind} project_path=<private> env=<private> command=<private>", file=sys.stderr)
    transfer_receiver = bool(
        str(env.get(ACC_TRANSFER_SOURCE_TMUX_ENV) or "").strip()
    )
    wrap_session = should_wrap_agent_launch(kind, transfer_receiver)
    if wrap_session and kind == "grok":
        append_log("grok launch wrapped in tmux")
    if wrap_session:
        if transfer_receiver:
            append_log(
                "transfer receiver forcing fresh tmux session "
                f"sessions_enabled={sessions_enabled()} "
                f"inherited_session_run={session_run_active()}"
            )
        status = _wrap_command(kind, project_path, env, command)
        if status != 2:
            raise SystemExit(status)
        append_log("session tmux wrap unavailable; falling back to direct exec")
    # Mark the child as already inside an ACC launch so an ACC-owned wrapper
    # around the native binary (e.g. ~/.local/bin/grok) runs its underlying
    # executable instead of re-dispatching through raw-launch (which would
    # recurse). tmux-wrapped kinds reach session-exec with SESSION_RUN set and
    # never hit this direct branch.
    overrides = _shell_request("direct", kind=kind)
    if overrides:
        env = {**env, **overrides}
    _exec_agent_command_impl(kind, project_path, env, command)
    print(None, file=sys.stderr)


def _is_informational_agent_command(command: list[str]) -> bool:
    """Return whether ``command`` only asks the native CLI for information.

    Provider installers, health checks, and shell completion scripts routinely
    call ``--help`` or ``--version``. Those short-lived processes are not agent
    sessions and must never allocate ACC state, enter tmux, or emit lifecycle
    speech. Stop at ``--`` so a literal prompt containing one of these strings
    is not mistaken for a probe.

    Parameters: command - agent arguments.
    Returns: whether a probe precedes the option boundary.
    """
    print("command=<private>", file=sys.stderr)
    result = _shell_request("probe", command=command)
    print(result, file=sys.stderr)
    return result
