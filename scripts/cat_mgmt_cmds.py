"""codex-agent-tracker — start/finish/status/monitor management commands.
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone




def cmd_start(args) -> int:
    """Register a launched agent without claiming that a prompt has started.

    The matching prompt hook or session event owns the active-turn transition
    and start announcement. This prevents slow launcher setup and early
    response-level callbacks from producing a false start/finish pair.
    """
    with locked_state() as state:
        clean_stale_agents(state)
        state["agents"][args.token] = {
            "token": args.token,
            "label": args.label,
            "kind": args.kind,
            "pid": args.pid,
            "cwd": args.cwd,
            "command": args.command,
            "voice": args.voice,
            "codex_home": args.codex_home,
            "lmstudio_model": args.lmstudio_model,
            "model_name": getattr(args, "model_name", "") or os.environ.get("ACC_MODEL_NAME", ""),
            "project_path": args.project_path,
            "project_name": args.project_name,
            "completion_message": getattr(args, "completion_message", "") or "",
            # The launcher exports ACC_FEATURE_KEY; wrapper `start` CLI
            # calls inherit it via the environment, in-process starts pass it
            # explicitly. Finish announcements read the session-scoped feature
            # label with this key so concurrent same-project sessions never
            # speak each other's task.
            "feature_key": getattr(args, "feature_key", "")
            or os.environ.get("ACC_FEATURE_KEY", ""),
            "phrase_automation_note_id": getattr(args, "phrase_automation_note_id", "")
            or os.environ.get("KBW_IN_PROGRESS_NOTE_ID", ""),
            "phrase_automation_notes_file": getattr(args, "phrase_automation_notes_file", "")
            or os.environ.get("KBW_NOTES_FILE", ""),
            "codex_instance": getattr(args, "codex_instance", "")
            or os.environ.get(ACC_CODEX_INSTANCE_ENV, ""),
            "task_description": task_description_from_command(args.command),
            "instance_number": args.instance_number,
            "agent_display": args.agent_display or AGENT_TYPES.get(args.kind, AGENT_TYPES["codex"])["display"],
            "queue_id": args.queue_id,
            "followup_chain": str(args.followup_chain).lower() in TRUTHY,
            "kitty_window_id": args.kitty_window_id,
            "terminal_device": args.terminal_device,
            "started_at": now(),
            "active_turn": False,
            "active_started_at": "",
            "active_turn_id": "",
            "show_until": None,
        }
    append_log(f"registered {args.kind} {args.label} pid={args.pid} awaiting-prompt-hook")
    if not args.quiet:
        print(f"Tracking {args.label}.")
    return 0


def prune_retired_end_hook_agents(state: dict) -> None:
    """Discard exited turns whose background Stop hook never arrived within five minutes."""
    retired = state.get("retired_end_hook_agents", {})
    current = datetime.now(timezone.utc)
    for token, agent in list(retired.items()):
        retired_at = parse_time(agent.get("retired_at"))
        if not retired_at or (current - retired_at).total_seconds() > 300:
            retired.pop(token, None)
            append_log(f"expired retired end hook token={token}")


def cmd_finish(args) -> int:
    """Retire a wrapper and trigger an armed shutdown when active turns end.

    Parameters: args - parsed finish command containing token and exit status.
    Returns: zero after processing the wrapper exit.
    """
    print(f"args={args}", file=sys.stderr)
    should_poweroff = False
    with locked_state() as state:
        agent = state.get("agents", {}).pop(args.token, None)
        prune_retired_end_hook_agents(state)
        clean_stale_agents(state)
        should_poweroff = bool(state.get("shutdown_requested") and not active_agents(state))
        if agent:
            append_log(f"finish {agent.get('kind')} {agent.get('label')} status={args.status}")
            feature_key = str(agent.get("feature_key") or "").strip()
            transfer_marker = bool(feature_key) and bool(
                state.get("transfer_source_finish_suppressed", {}).pop(feature_key, None)
            )
            if transfer_marker:
                append_log(f"transfer source finish marker consumed feature_key={feature_key}")
            if not transfer_marker and (agent.get("active_turn") or agent.get("session_completion_pending_hook")):
                # Stop runs in a background hook worker and can arrive after
                # the wrapper exits. Retain only a turn that was in progress;
                # the exit itself never causes speech.
                agent["retired_at"] = now()
                state.setdefault("retired_end_hook_agents", {})[args.token] = agent
                append_log(f"retired turn awaiting end hook token={args.token}")
                if (agent.get("kind") != "codex" and agent.get("active_turn")
                        and not agent.get("session_completion_pending_hook")
                        and args.status not in {129, 137, 143}):
                    finish_agent_workflow(agent, now(), "Interrupted")
            maybe_capture_wrapped_runtime_session_id(
                str(agent.get("kind") or ""),
                str(agent.get("project_path") or agent.get("cwd") or ""),
                {"CODEX_HOME": str(agent.get("codex_home") or "")},
            )
            queue_id = agent.get("queue_id")
            if queue_id:
                for item in state.get("qwen_queue", []):
                    if item.get("id") == queue_id:
                        item["status"] = "done" if args.status == 0 else "failed"
                        item["finished_at"] = now()
                        break
            update_all_finished_announcement(state)
            append_log(f"wrapper exit ignored for finish speech token={args.token}")
    if should_poweroff:
        poweroff()
    print(0, file=sys.stderr)
    return 0


def cmd_status(_args) -> int:
    """Handle the status command."""
    with locked_state() as state:
        removed = clean_stale_agents(state)
        discovered = scan_live_agents(state)
        process_pending_qwen_interrupts(state)
        stale_queue = clean_stale_queue_items(state)
        update_lmstudio_process_state(state)
        agents = active_agents(state)
        shutdown_requested = bool(state.get("shutdown_requested"))
    if removed:
        print("Removed stale sessions: " + ", ".join(removed))
    if discovered:
        print("Discovered live session(s): " + ", ".join(discovered))
    if stale_queue:
        print("Removed stale queue item(s): " + ", ".join(stale_queue))
    if agents:
        print(f"{len(agents)} tracked session(s) running:")
        print_agents(agents, state)
    else:
        print("No tracked sessions running.")
    if shutdown_requested:
        print("Shutdown is armed and will run when tracked sessions finish.")
    return 0


def cmd_model_status(args) -> int:
    """Print the provider-grouped model status bar payload.

    Reads the document published by the monitor tick (the same file the
    optional dock indicator extension renders), so the CLI and the desktop
    indicator can never disagree.

    Args:
        args: Parsed CLI namespace; ``--json`` selects raw JSON output.

    Returns:
        Process exit code (always 0).
    """
    from acc_model_status_bar import read_model_status_payload, render_plain

    payload = read_model_status_payload()
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(render_plain(payload))
    return 0


def close_discord() -> bool:
    """Ask the current user's Discord processes to terminate.

    Parameters: none.
    Returns: True when Discord was signalled or was not running.
    """
    print("parameters=none", file=sys.stderr)
    try:
        result = subprocess.run(["pkill", "-u", str(os.getuid()), "-i", "-x", "discord"],
                                capture_output=True, text=True, timeout=10)
        success = result.returncode in (0, 1)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Unable to close Discord: {exc}", file=sys.stderr)
        print(False, file=sys.stderr)
        return False
    if not success:
        print("Unable to close Discord; shutdown request was not armed.", file=sys.stderr)
    print(success, file=sys.stderr)
    return success


def cmd_request_shutdown(_args) -> int:
    """Arm shutdown or run the guarded shutdown after confirmation.

    Parameters: _args - parsed shutdown command options.
    Returns: zero on success or cancellation, or one when preparation fails.
    """
    print(f"_args={_args}", file=sys.stderr)
    if not _args.keep_discord and not close_discord():
        print(1, file=sys.stderr)
        return 1
    with locked_state() as state:
        clean_stale_agents(state)
        scan_live_agents(state)
        process_pending_qwen_interrupts(state)
        agents = active_agents(state)
        if agents:
            state["shutdown_requested"] = True
            state["shutdown_requested_at"] = now()
            state["shutdown_no_push"] = _args.no_push
            print(f"{len(agents)} tracked session(s) still running. Shutdown will run when they finish:")
            print_agents(agents, state)
            print("Cancel with: codex-agents-cancel-shutdown")
            append_log("shutdown armed")
            print(0, file=sys.stderr)
            return 0

    if sys.stdin.isatty():
        answer = input("No tracked sessions running. Shut down anyway? [y/N] ").strip().lower()
        if answer in {"y", "yes"}:
            result = 0 if poweroff(_args.no_push) else 1
        else:
            print("Shutdown cancelled.")
            result = 0
        print(result, file=sys.stderr)
        return result

    print("No tracked sessions running. Not shutting down without interactive confirmation.")
    print(1, file=sys.stderr)
    return 1


def _maybe_rescan_live_titles(state: dict) -> int:
    """Throttle full-title rescan so the monitor loop stays light.

    Args:
        state: Locked tracker state; stores ``last_title_rescan_at``.

    Returns:
        Number of session titles rewritten this call (0 when throttled).
    """
    now_mono = time.monotonic()
    last = float(state.get("last_title_rescan_at") or 0.0)
    if last and (now_mono - last) < TITLE_RESCAN_INTERVAL_SECONDS:
        return 0
    state["last_title_rescan_at"] = now_mono
    try:
        updated = rescan_live_session_titles()
    except Exception as exc:  # pragma: no cover - defensive monitor boundary
        append_log(f"title rescan failed error={exc}")
        return 0
    if updated:
        append_log(f"title rescan updated={updated}")
    return updated


def deliver_overdue_native_completions() -> None:
    """Deliver native finishes once the Stop hook grace period expires.

    Parameters: none.
    Returns: None after submitting overdue completions to the shared turn handler.
    """
    print("parameters=none", file=sys.stderr)
    state = load_state()
    reference = datetime.now(timezone.utc)
    for agent in {**state.get("retired_end_hook_agents", {}), **state.get("agents", {})}.values():
        if not agent.get("session_completion_pending_hook"):
            continue
        token = agent.get("token")
        turn = agent.get("session_completion_turn_id")
        finished_at = parse_time(agent.get("active_completed_at"))
        if token and turn and finished_at and (reference - finished_at).total_seconds() >= 10:
            complete_tracked_turn("", token, turn, agent.get("session_completion_status", 0), native_fallback=True)
    print(None, file=sys.stderr)


def cmd_watch_sessions_once(_args) -> int:
    """Scan lifecycle state and announce newly blocked sessions once.

    Parameters: _args - parsed public command arguments.
    Returns: successful command exit code.
    """
    print(f"_args={_args}", file=sys.stderr)
    with locked_state() as state:
        clean_stale_agents(state)
        scan_live_agents(state)
        count = watch_session_logs_once(state)
        stop_rate_limited_turns(state)
        process_pending_qwen_interrupts(state)
        stopped = update_stopped_agents_from_panes(
            state,
            list_sessions(),
            run_agent_tts=run_agent_tts,
            agent_tts_available=agent_tts_available,
            append_log=append_log,
        )
        # Full lifecycle status snapshot + Kitty outlines (ACC-owned; survives
        # phrase_automation reloads). Best-effort so a display/X11 issue never
        # aborts the one-shot watch path.
        try:
            publish_agent_status_tick(state, list_sessions(), completion_text=agent_completion_text)
            announce_rate_limits_once(state, list_sessions())
        except Exception as exc:  # pragma: no cover - defensive monitor boundary
            append_log(f"agent status publish failed error={exc}")
        # Always rescan on the one-shot path so timers/cron recover bare titles
        # without waiting for a Codex turn_context event.
        state["last_title_rescan_at"] = 0.0
        titles_fixed = _maybe_rescan_live_titles(state)
    deliver_overdue_native_completions()
    print(f"Detected {count} prompt start(s).")
    if stopped:
        print(f"Announced {stopped} stopped agent(s).")
    if titles_fixed:
        print(f"Updated {titles_fixed} session title(s).")
    print(0, file=sys.stderr)
    return 0


def native_command(*words: str, values: tuple = (), options: tuple = (), flags: tuple = ()):
    """Make the handler of a command that acc-tracker runs.

    Parameters: words - command name; values - positional fields; options - fields with a value; flags - switches.
    Returns: a function that takes the parsed arguments and returns the exit status.
    """
    print(f"words={words} values={values} options={options} flags={flags}", file=sys.stderr)

    def run(args) -> int:
        """Run the native program with complete option names.

        Parameters: args - parsed arguments.
        Returns: its exit status, or 1 when it is missing.
        """
        print(f"args={sorted(vars(args))}", file=sys.stderr)
        from acc_native import native_path

        command = [str(native_path("acc-tracker")), *words]
        command += [str(getattr(args, name)) for name in values if getattr(args, name) is not None]
        command += [f"--{name.replace('_', '-')}={getattr(args, name)}" for name in options]
        command += [f"--{name.replace('_', '-')}" for name in flags if getattr(args, name)]
        try:
            env = {**os.environ, "ACC_TRACKER_STATE_DIR": str(STATE_DIR), "ACC_TRACKER_NATIVE_ONLY": "1"}
            result = subprocess.run(command, check=False, env=env).returncode
        except OSError as error:
            print(f"Cannot run acc-tracker: {error}. Run the Agent Command Center installer.", file=sys.stderr)
            result = 1
        print(result, file=sys.stderr)
        return result

    print(run.__name__, file=sys.stderr)
    return run
