"""codex-agent-tracker — sessions/* command handlers.
"""
#!/usr/bin/python3
import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib import error, parse, request
from datetime import datetime, timezone

from programming_prompts import (
    HARNESS_BY_NAME,
    HARNESS_NAMES,
    HARNESS_SPECS,
    ProgrammingPromptError,
    apply_action as apply_programming_prompt_action,
    annotate_prompt_with_selected_skills,
    codex_skill_config_override,
    skill_in_use,
)




def submit_pending_opencode_goal(pane, prompt):
    """Confirm a stalled original draft in the launch pane before sending one Enter.
    Parameters: pane - exact tmux pane ID; prompt - original startup goal.
    Returns: None.
    """
    print(f"pane={pane} prompt=<redacted>", file=sys.stderr)
    deadline = time.monotonic() + 30
    editor_started = False
    matched = False
    try:
        while time.monotonic() < deadline:
            time.sleep(0.15)
            snapshot = subprocess.run(
                ["tmux", "display-message", "-p", "-t", pane, "#{alternate_on} #{pane_in_mode}",
                 ";", "capture-pane", "-p", "-t", pane],
                capture_output=True, text=True, errors="replace", timeout=1,
            )
            state, _, screen = snapshot.stdout.partition("\n")
            if snapshot.returncode or state.endswith(" 1"):
                break
            if state == "1 0" and not editor_started:
                editor_started = True
                deadline = time.monotonic() + 3
            lines = screen.rstrip().splitlines()
            if (state != "1 0" or len(lines) < 5 or "ctrl+p commands" not in lines[-1]
                    or not lines[-2].strip().startswith("╹▀") or "Build auto ·" not in lines[-3]):
                if matched:
                    break
                continue
            draft = []
            for line in reversed(lines[:-3]):
                if not line.lstrip().startswith("┃"):
                    break
                draft.append(line.lstrip()[1:].strip())
            visible = " ".join(reversed(draft)).strip()
            if visible != " ".join(prompt.splitlines()).strip():
                break
            if matched:
                subprocess.run(["tmux", "send-keys", "-t", pane, "Enter"], timeout=1)
                break
            matched = True
    except (OSError, subprocess.TimeoutExpired):
        pass  # Native --prompt remains responsible when tmux is unavailable.
    # The TUI now owns the terminal. Never paint diagnostics over the editor.
    with open(os.devnull, "w") as quiet:
        print(None, file=quiet if sys.stderr.isatty() else sys.stderr)


def cmd_session_exec(args) -> int:
    """Execute an agent launch inside an already-created tmux session.

    Parameters: args - runtime kind, project path, child environment and argv.
    Returns: error status for invalid input or if native execution returns.
    """
    print(f"args={object.__repr__(args)}", file=sys.stderr)
    os.environ["ACC_SESSION_RUN"] = "1"
    try:
        env = json.loads(args.env_json or "{}")
    except ValueError:
        print("Invalid --env-json payload.", file=sys.stderr)
        print(2, file=sys.stderr)
        return 2
    if not isinstance(env, dict):
        print("Invalid --env-json payload.", file=sys.stderr)
        print(2, file=sys.stderr)
        return 2
    pane = os.environ.get("TMUX_PANE", "")
    launch = acc_native.call(
        None, "session_lifecycle", action="command", command_action="launch",
        argv=list(args.command or []), kind=args.kind, pane=pane,
        launcher=args.kind in LAUNCHER_MODEL_KINDS, continuation=BOOT_CONTINUATION_PROMPT,
    )
    if launch is None:
        print("session-exec requires an agent command.", file=sys.stderr)
        print(2, file=sys.stderr)
        return 2
    # These provider rollouts can report a start before recording the user text.
    # Other launchers with a startup prompt report it through their native hook.
    command, recover, watch_goal = launch
    if recover:
        entry = get_session_by_tmux_name(current_tmux_session_name())
        plan = workflow_request_source(entry) if entry else None
        if plan is not None and str(plan) == env.get("ACC_WORKFLOW_FILE"):
            update_workflow_recovery(plan, boot_continuation_ns=time.time_ns())
    if pane and os.isatty(0):
        install_interrupt_guard()
    if watch_goal:
        threading.Thread(target=submit_pending_opencode_goal, args=(pane, command[-1]), daemon=True).start()
    _exec_agent_command_impl(args.kind, args.project, env, command)
    print(127, file=sys.stderr)
    return 127


def cmd_sessions_worktrees(args) -> int:
    """Print linked Git worktrees for the focused session.

    ``§tw`` shows this list in the Phrase overlay. Default output is the
    focused Kitty window's session. ``--runtime-id`` / ``--project`` select one
    session for tests; ``--all`` lists every recorded session.

    Parameters: args - parsed session, project and display options.
    Returns: zero after displaying the worktree list.
    """
    print("args=<private>", file=sys.stderr)
    from session_worktree import session_worktree_list_text
    from tracker_sessions import (
        focused_kitty_window_title,
        list_sessions,
        show_worktree_list_overlay,
        worktree_list_text_for_entry,
        worktree_list_text_for_title,
    )

    runtime_id = str(getattr(args, "runtime_id", "") or "").strip()
    project = str(getattr(args, "project", "") or "").strip()
    kind = str(getattr(args, "kind", "") or "codex").strip() or "codex"
    codex_home = str(getattr(args, "codex_home", "") or "").strip()
    if runtime_id and project:
        sections = [("", session_worktree_list_text(kind, runtime_id, project, codex_home))]
    elif getattr(args, "all", False):
        sections = []
        for entry in list_sessions():
            try:
                body = worktree_list_text_for_entry(entry)
            except OSError as exc:
                append_log(
                    f"session worktree list failed id={entry.get('runtime_session_id')}: {exc}"
                )
                continue
            heading = str(entry.get("summary") or entry.get("id") or "")
            sections.append((heading, body))
    else:
        title = str(getattr(args, "title", "") or "").strip()
        if not title:
            title = focused_kitty_window_title()
        sections = [("", worktree_list_text_for_title(title))]
    text = acc_native.call(
        None, "session_lifecycle", action="command", command_action="worktrees", sections=sections,
    )
    if getattr(args, "gui", False):
        show_worktree_list_overlay(text)
        print(0, file=sys.stderr)
        return 0
    print(text)
    print(0, file=sys.stderr)
    return 0


def cmd_sessions_rename(args) -> int:
    """Rename one registered summary using parsed command arguments.

    Parameters: args - parsed session_id and summary operands plus the optional
        --category pick; without it the AI classifies the new title with the
        session's prompt history.
    Returns: zero on success, one on a rejected rename; on success stdout
        carries ``category=`` and ``category_source=`` lines for the UIs.
    """
    print("args=<private>", file=sys.stderr)
    from summary_rename import rename_summary
    try:
        result = rename_summary(args.session_id, args.summary, category=args.category or None)
    except (ValueError, OSError) as error:
        print(str(error), file=sys.stderr)
        print(1, file=sys.stderr)
        return 1
    print(f"category={result.get('category', '')}")
    print(f"category_source={result.get('category_source', '')}")
    print(0, file=sys.stderr)
    return 0


def cmd_sessions_list(args) -> int:
    """Print recorded agent sessions.
    Parameters: args - display options.
    Returns: zero after printing.
    """
    print("args=<private>", file=sys.stderr)
    rows = list_sessions()
    if args.plain:
        for entry in rows:
            print(format_plain_row(entry))
        print(0, file=sys.stderr)
        return 0
    if not rows:
        print("No agent sessions recorded yet.")
        print(0, file=sys.stderr)
        return 0
    for entry in rows:
        print(format_plain_row(entry))
    print(0, file=sys.stderr)
    return 0


def _attach_session_with_restore(session_id: str) -> int:
    """Route a shell attach into a branded window while preserving Notes.

    Phrase Automation already created a provider-classed Kitty window for a
    Notes-linked command, so that path keeps its in-place attach. Raw CLI and
    terminal-browser attaches spawn an ACC-owned provider window instead.
    Parameters: session_id - registered session.
    Returns: attach status.
    """
    print("session_id=<private>", file=sys.stderr)
    linked_to_notes = bool(
        (os.environ.get(KBW_NOTES_FILE_ENV) or "").strip()
        or (
            os.environ.get(KBW_IN_PROGRESS_NOTE_ID_ENV) or ""
        ).strip()
    )
    if linked_to_notes:
        result = attach_session(
            session_id,
            runtime_id_resolver=resolve_runtime_session_id_for_restore,
            runtime_id_validator=runtime_session_id_exists,
            terminal_title_setter=set_terminal_prompt_title,
        )
        print(result, file=sys.stderr)
        return result
    rc = _attach_session_in_new_terminal_with_restore(session_id)
    if rc == 0 and not os.environ.get("TMUX"):
        from tracker_sessions import close_launching_kitty_window

        close_launching_kitty_window()
    print(rc, file=sys.stderr)
    return rc


def _attach_session_in_new_terminal_with_restore(session_id: str) -> int:
    """Spawn a terminal attach, restoring with validated runtime ids when needed.
    Parameters: session_id - registered session.
    Returns: terminal status.
    """
    print("session_id=<private>", file=sys.stderr)
    from tracker_sessions import attach_session_in_new_terminal

    result = attach_session_in_new_terminal(
        session_id,
        runtime_id_resolver=resolve_runtime_session_id_for_restore,
        runtime_id_validator=runtime_session_id_exists,
        route_monitor=True,
    )
    print(result, file=sys.stderr)
    return result


def cmd_sessions_browse(_args) -> int:
    """Interactively browse and attach to recorded agent sessions.
    Parameters: _args - browser command.
    Returns: browser status.
    """
    print("_args=<private>", file=sys.stderr)
    from tracker_sessions import ensure_gui_session_env

    ensure_gui_session_env()
    result = browse_sessions_interactive(
        list_sessions(),
        attach_fn=_attach_session_with_restore,
        overlay_attach_fn=_attach_session_in_new_terminal_with_restore,
        transfer_fn=_transfer_session_with_menu,
    )
    print(result, file=sys.stderr)
    return result


def _transfer_receivers():
    """Bind the live harness catalog to native receiver planning.
    Parameters: none.
    Returns: ordered title, harness and runtime triples.
    """
    print("parameters=none", file=sys.stderr)
    rows = acc_native.call(
        None, "session_lifecycle", action="command", command_action="receivers",
        catalog=[(spec.title, spec.name) for spec in HARNESS_SPECS], kinds=HARNESS_TO_KIND,
    )
    print(rows, file=sys.stderr)
    return rows


def _transfer_codex_instance_options(*, logged_in_only: bool = False) -> list[tuple[str, int, bool]]:
    """Return non-secret registered CX rows for a transfer picker.

    Parameters: logged_in_only - whether to limit choices to authenticated accounts.
    Returns: eligible account labels, instance IDs and selected flags.
    """
    print(f"logged_in_only={logged_in_only}", file=sys.stderr)
    restricted = codex_weekly_restrictions()
    choices = acc_native.call(
        None, "session_lifecycle", action="command", command_action="accounts",
        restricted=list(restricted), logged_in_only=logged_in_only,
        rows=[(int(row["id"]), str(row.get("label") or "primary"),
               bool(row.get("logged_in")), bool(row.get("selected"))) for row in list_instances()],
    )
    rows = list(map(tuple, choices))
    print("rows=<private accounts>", file=sys.stderr)
    return rows


def _transfer_model_options() -> dict[str, list[tuple[str, str, bool]]]:
    """Return provider-specific transfer rows from the shared model definitions.

    Parameters: none.
    Returns: model choices and selected state for each available harness catalog.
    """
    print("parameters=none", file=sys.stderr)
    options: dict[str, list[tuple[str, str, bool]]] = {}
    for _label, harness, runtime_kind in _transfer_receivers():
        catalog_kind = MODEL_FLAG_COMMAND_KINDS.get(harness, runtime_kind)
        specs = model_specs(catalog_kind)
        if not specs:
            continue
        configured = default_model_for_kind(runtime_kind)
        if runtime_kind == "antigravity" and not configured:
            configured, _ = antigravity_selection(None, None)
        choices = acc_native.call(
            None, "session_lifecycle", action="command", command_action="models",
            configured=configured, selected=resolve_model_flag(catalog_kind, configured) or configured,
            specs=[(spec.label, spec.note or "", spec.resolved_id) for spec in specs],
        )
        options[harness] = list(map(tuple, choices))
    print(options, file=sys.stderr)
    return options


def _transfer_effort_options(
    harness: str,
    model: str | None,
) -> list[tuple[str, str, bool]]:
    """Return valid reasoning rows for one transfer provider/model pair.

    Parameters: harness - receiver command; model - selected model ID or provider default.
    Returns: supported labels, effort IDs and default markers.
    """
    print(f"harness={harness} model={model}", file=sys.stderr)
    runtime_kind = HARNESS_TO_KIND.get(harness, "")
    catalog_kind = MODEL_FLAG_COMMAND_KINDS.get(harness, runtime_kind)
    catalog_efforts = supported_efforts(catalog_kind, model or "")
    choices = acc_native.call(
        None, "session_lifecycle", action="command", command_action="efforts",
        catalog=[(level.title(), level) for level in catalog_efforts],
        runtime=supported_efforts(runtime_kind, model or "") if catalog_kind != runtime_kind else None,
        harness=harness, defaults=DEFAULT_EFFORTS,
    )
    rows = list(map(tuple, choices))
    print(rows, file=sys.stderr)
    return rows


def _launch_transfer_selection(
    session_id: str,
    harness: str,
    prompt: str,
    codex_instance: int | None,
    model: str | None,
    effort: str | None,
    image_paths: list[str] | None = None,
) -> int:
    """Route receiver/account/model/effort selection through transfer.

    Parameters: session_id - source ID; harness - receiver; prompt - instructions;
        codex_instance - optional account; model - model ID; effort - reasoning tier;
        image_paths - saved images for the receiver.
    Returns: transfer status.
    """
    print(f"session_id=<private> harness={harness} prompt=<redacted> "
          f"codex_instance={codex_instance} model={model} effort={effort} image_paths=<private>", file=sys.stderr)
    if HARNESS_TO_KIND.get(harness) == "antigravity":
        model, effort = antigravity_selection(model, effort)
    fields = acc_native.call(
        None, "session_lifecycle", action="command", command_action="selection",
        selection=dict(source_session=session_id, harness=harness, prompt=prompt,
                       codex_instance=codex_instance, model=model, effort=effort, images=image_paths),
    )
    status = cmd_transfer(argparse.Namespace(**fields))
    print(status, file=sys.stderr)
    return status


def _transfer_session_with_menu(session_id: str) -> int:
    """Open the reusable receiver picker for a browser-selected source.
    Parameters: session_id - source identifier.
    Returns: transfer status.
    """
    print("session_id=<private>", file=sys.stderr)
    status = select_transfer_agent_interactive(
        session_id,
        [(label, name) for label, name, _kind in _transfer_receivers()],
        _launch_transfer_selection,
        codex_instances=_transfer_codex_instance_options(),
        models_by_harness=_transfer_model_options(),
        efforts_for_selection=_transfer_effort_options,
    )
    print(status, file=sys.stderr)
    return status


def cmd_transfer_menu(args) -> int:
    """Open the reusable receiver picker for an explicitly supplied source.
    Parameters: args - parsed transfer menu arguments.
    Returns: transfer status.
    """
    print("args=<private source>", file=sys.stderr)
    status = _transfer_session_with_menu(str(args.source_session or "").strip())
    print(status, file=sys.stderr)
    return status


def _focused_transfer_destinations(
    source_kind: str,
) -> list[tuple[str, str, int | None, list[tuple[str, int]]]]:
    """Offer verified receiver harnesses other than the focused runtime.

    Parameters: source_kind - runtime kind of the focused terminal.
    Returns: display label, harness command, optional CX pin and quota windows per destination.
    """
    print(f"source_kind={source_kind}", file=sys.stderr)
    snapshot = read_current_harness_status() or {}
    request = dict(action="command", command_action="destinations", source=source_kind,
                   receivers=_transfer_receivers(), available=list(available_cli_instances(snapshot).values()))
    now = time.time()
    rows = acc_native.call(None, "session_lifecycle", **request)
    if rows is None:
        accounts = _transfer_codex_instance_options(logged_in_only=True)
        rows = acc_native.call(None, "session_lifecycle", accounts=accounts, **request)
    destinations = [
        (label, harness, account, remaining_usage_windows(snapshot, kind, account, now))
        for label, harness, kind, account in rows
    ]
    print("destinations=<private accounts>", file=sys.stderr)
    return destinations


def _show_focused_transfer(source: dict) -> int:
    """Keep one focused transfer active through selection and receiver launch.

    Parameters: source - resolved registry record for the focused terminal.
    Returns: transfer status, or zero when cancelled or a picker or receiver is already open.
    """
    print(f"source={object.__repr__(source)}", file=sys.stderr)
    session_id = str(source.get("id") or "").strip()
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with (STATE_DIR / "focused-transfer.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(0, file=sys.stderr)
            return 0
        if transfer_receiver_console_open(str(source.get("tmux_name") or "")):
            append_log(f"focused transfer skipped attached receiver source={session_id}")
            print(0, file=sys.stderr)
            return 0
        summary = str(source.get("summary") or session_id or "session").strip()
        append_log(f"focused transfer menu source={session_id}")
        destinations = _focused_transfer_destinations(str(source.get("kind") or ""))
        choice = pick_focused_transfer_destination(
            f"Transfer {summary}", destinations, _transfer_model_options(), _transfer_effort_options,
            capture_image=capture_clipboard_image,
        )
        if choice is None:
            print(0, file=sys.stderr)
            return 0
        harness, instance, prompt, model, effort, image_paths = choice
        # A caller's Kitty window is the source, not a disposable menu terminal.
        original_window = os.environ.pop("KITTY_WINDOW_ID", None)
        try:
            status = _launch_transfer_selection(session_id, harness, prompt, instance, model, effort, image_paths)
        finally:
            if original_window is not None:
                os.environ["KITTY_WINDOW_ID"] = original_window
    print(status, file=sys.stderr)
    return status


def _desktop_command_source(args):
    """Select the registered source for a desktop command.

    Parameters: args - parsed exact session id or focused Kitty title.
    Returns: the matching registry row, or None.
    """
    print("args=<private>", file=sys.stderr)
    session_id = str(getattr(args, "session_id", "") or "").strip()
    title = str(getattr(args, "title", "") or "").strip()
    source = get_session(session_id) if session_id else resolve_transfer_session_by_window_title(title)
    print(f"matched={source is not None}", file=sys.stderr)
    return source


def cmd_transfer_window(args) -> int:
    """Open the desktop transfer picker for a registered source.

    Parameters: args - parsed exact session id or focused window title.
    Returns: picker status, or 2 if the source cannot be resolved.
    """
    print("args=<private>", file=sys.stderr)
    source = _desktop_command_source(args)
    if source is None:
        selector = "that id" if getattr(args, "session_id", None) else "focused window title"
        print(f"transfer refused: no ACC session matches {selector}", file=sys.stderr)
        append_log("focused transfer refused unmatched source")
        print(2, file=sys.stderr)
        return 2
    status = _show_focused_transfer(source)
    print(status, file=sys.stderr)
    return status


def _stopped_secondary_codex_sources(
    snapshot: dict, registry_rows: list[dict]
) -> list[dict]:
    """Match provider-blocked and stopped secondary-account sessions.

    Parameters: snapshot - published phase index; registry_rows - session metadata.
    Returns: eligible live session records.
    """
    print("snapshot=<redacted> registry_rows=<redacted>", file=sys.stderr)
    rows = []
    for entry in registry_rows:
        rows.append((
            str(entry.get("tmux_name") or ""), str(entry.get("kind") or ""),
            _batch_account(entry),
            TRANSFERRED_SOURCE_SESSION_TAG in (entry.get("session_tags") or []),
        ))
    candidates = acc_native.call(
        None, "session_lifecycle", action="command", command_action="stopped",
        phases=snapshot.get("by_tmux"), rows=rows,
    )
    sources = [registry_rows[index] for index, pane in candidates if tmux_has_session(pane)]
    print("sources=<redacted sessions>", file=sys.stderr)
    return sources


def _current_stopped_secondary_codex_sources() -> list[dict]:
    """Read a fresh publisher snapshot before offering or launching transfers.
    Parameters: none.
    Returns: eligible session records.
    """
    print("parameters=none", file=sys.stderr)
    snapshot = read_status_snapshot()
    try:
        updated = datetime.fromisoformat(str(snapshot.get("updated_at") or ""))
        age = (datetime.now(timezone.utc) - updated.astimezone(timezone.utc)).total_seconds()
    except (TypeError, ValueError):
        age = float("inf")
    if not 0 <= age <= 30:
        append_log(f"batch transfer skipped stale status age={age}")
        print([], file=sys.stderr)
        return []
    result = _stopped_secondary_codex_sources(snapshot, list_sessions())
    print("result=<private>", file=sys.stderr)
    return result


def _codex_destination_usage_limited(instance: int) -> bool:
    """Refuse a batch before opening windows on an already blocked account.
    Parameters: instance - selected account.
    Returns: whether the account is blocked.
    """
    print(f"instance={instance}", file=sys.stderr)
    registry = list_sessions()
    candidates = acc_native.call(
        None, "session_lifecycle", action="command", command_action="probe",
        destination=str(instance), rows=[
            (str(row.get("kind") or ""), _batch_account(row)) for row in registry
        ],
    )
    for index in candidates:
        row = registry[index]
        if (
            tmux_has_session(str(row.get("tmux_name") or ""))
            and transfer_receiver_health(str(row.get("id") or ""), wait_seconds=0) == "usage_limited"
        ):
            print(True, file=sys.stderr)
            return True
    print(False, file=sys.stderr)
    return False


def _batch_account(row: dict) -> str:
    """Read the recorded account without transmitting the launch environment.
    Parameters: row - registry bookmark.
    Returns: the stored account or empty text.
    """
    print("row=<private>", file=sys.stderr)
    env = row.get("launch_env")
    account = str(env.get(ACC_CODEX_INSTANCE_ENV) or "") if isinstance(env, dict) else ""
    print("account=<private>", file=sys.stderr)
    return account


def cmd_transfer_stopped(args) -> int:
    """Choose one CX destination and recheck stopped sources before launching.
    Parameters: args - parsed batch transfer command.
    Returns: zero on success or cancellation, one for failed transfers and two for invalid destinations.
    """
    print("args=<redacted batch transfer>", file=sys.stderr)
    sources = _current_stopped_secondary_codex_sources()
    if not sources:
        message = "No live STOPPED Codex windows on secondary accounts."
        print(message)
        append_log("batch transfer skipped: no eligible STOPPED Codex windows")
        if not sys.stdin.isatty():
            notify_message(message)
        print(0, file=sys.stderr)
        return 0
    if not sys.stdin.isatty():
        append_log(f"batch transfer menu opening sources={len(sources)}")
        status = spawn_terminal_with_command(
            "agent-command-center transfer-stopped",
            title="Transfer STOPPED Codex windows",
            kind="codex",
            close_on_child_exit=True,
        )
        print(status, file=sys.stderr)
        return status
    options = _transfer_codex_instance_options(logged_in_only=True)
    if not options:
        print("No logged-in Codex destination account is available.", file=sys.stderr)
        append_log("batch transfer refused: no logged-in destination")
        print(2, file=sys.stderr)
        return 2
    destination = select_codex_transfer_destination(options, len(sources))
    if destination is None:
        append_log("batch transfer cancelled")
        print(0, file=sys.stderr)
        return 0
    try:
        resolve_instance(destination)
        require_selectable_codex_instance(destination)
    except CodexInstanceError as exc:
        print(f"Batch transfer refused: {exc}", file=sys.stderr)
        append_log(f"batch transfer invalid destination: {exc}")
        print(2, file=sys.stderr)
        return 2
    if _codex_destination_usage_limited(destination):
        message = f"CX{destination} is waiting on a usage limit; no source windows were changed."
        print(message, file=sys.stderr)
        append_log(f"batch transfer refused usage-limited destination={destination}")
        print(1, file=sys.stderr)
        return 1
    status = _run_stopped_transfers(sources, destination)
    print(status, file=sys.stderr)
    return status


_MAX_BATCH_TRANSFERS = 6


def _launch_stopped_transfers(commands):
    """Run planned transfers without passing the picker's Kitty connection.
    Parameters: commands - ordered child argument lists.
    Returns: process outcomes or launch errors in the same order.
    """
    print("commands=<private>", file=sys.stderr)
    child_env = dict(os.environ)
    child_env.pop("KITTY_WINDOW_ID", None)
    child_env.pop("KITTY_LISTEN_ON", None)

    def launch(argv):
        """Start one independent transfer.
        Parameters: argv - native transfer arguments.
        Returns: the child process result or launch error.
        """
        print("argv=<private>", file=sys.stderr)
        try:
            result = subprocess.run(
                argv, env=child_env, capture_output=True, text=True, check=False, timeout=300,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            print("result=<redacted launch error>", file=sys.stderr)
            return exc
        print("result=<redacted process>", file=sys.stderr)
        return result

    results = []
    if commands:
        with ThreadPoolExecutor(max_workers=min(_MAX_BATCH_TRANSFERS, len(commands))) as pool:
            results = list(pool.map(launch, commands))
    print("results=<private>", file=sys.stderr)
    return results


def _run_stopped_transfers(sources, destination):
    """Apply the fresh batch plan and focus the last verified receiver.
    Parameters: sources - originally offered records; destination - selected Codex account.
    Returns: one if any transfer or final focus failed, zero otherwise.
    """
    print("sources=<private> destination=<private>", file=sys.stderr)
    known_session_ids = {str(row.get("id") or "") for row in list_sessions()}
    plan = acc_native.call(
        None, "session_lifecycle", action="handoff", step="batch",
        sources=[str(row.get("id") or "") for row in sources], destination=str(destination),
        current=[(str(row.get("id") or ""), _batch_account(row))
                 for row in _current_stopped_secondary_codex_sources()],
    )
    eligible = []
    commands = []
    for entry, argv in zip(sources, plan, strict=True):
        if argv is None:
            append_log("batch transfer source skipped changed session")
            continue
        eligible.append(entry)
        commands.append(argv)
    results = _launch_stopped_transfers(commands)
    receiver_ids = []
    for entry, result in zip(eligible, results, strict=True):
        session_id = str(entry.get("id") or "")
        tmux_name = str(entry.get("tmux_name") or "")
        if isinstance(result, subprocess.TimeoutExpired):
            reason = "transfer timed out"
        elif isinstance(result, OSError):
            reason = str(result)
        elif result.returncode:
            reason = result.stderr.strip()[:300]
        else:
            receiver = _transfer_receiver(known_session_ids, tmux_name, str(destination))
            if receiver is not None:
                receiver_id = str(receiver["id"])
                known_session_ids.add(receiver_id)
                receiver_ids.append(receiver_id)
                append_log("batch transfer receiver ready")
                continue
            reason = "receiver window did not start."
        append_log("batch transfer failed")
        print(f"Could not transfer {entry.get('summary') or session_id}: {reason}", file=sys.stderr)
    transferred = len(receiver_ids)
    failed = len(results) - transferred
    print(f"Started {transferred} Codex transfer(s) on CX{destination}; {failed} failed.")
    if receiver_ids and not focus_attached_session_window(receiver_ids[-1]):
        print("Receiver is available in Super+S, but its terminal could not be focused.", file=sys.stderr)
        append_log(f"batch transfer receiver focus failed receiver={receiver_ids[-1]}")
        notify_message(f"Transferred to CX{destination}. Open the receiver in Super+S.", error=True)
        print(1, file=sys.stderr)
        return 1
    if failed:
        notify_message(f"Transferred {transferred} window(s) to CX{destination}; {failed} failed.", error=True)
    append_log(f"batch transfer finished launched={transferred} failed={failed} destination={destination}")
    status = 1 if failed else 0
    print(status, file=sys.stderr)
    return status
