"""tracker_sessions.py — session restore/attach flows and runtime session id persistence.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call
from acc_session_monitors import has_saved_position, read_monitor_layout, remember_session_monitors, saved_monitor_target
from session_worktree import (
    latest_codex_effort_checkpoint,
    latest_worktree_for_kind,
    linked_worktree_root,
    linked_worktrees_for_kind,
    with_worktree_count_mark,
    workflow_review_worktrees,
)




@log_call(logger)
def restore_session(
    session_id: str,
    root: Path | None = None,
    *,
    runtime_session_id: str = "",
    runtime_id_resolver: Callable[[dict[str, Any]], str] | None = None,
    runtime_id_validator: Callable[[dict[str, Any], str], bool] | None = None,
    replace_live: bool = False,
    boot_restore: bool = False,
    retry_queued_turn: bool = False,
) -> bool:
    """Resume a conversation or confirm a manual retry of an unbound Vibe transfer.

    Parameters: session_id - ACC registry id; root - optional state directory;
        runtime_session_id - explicit native id; runtime_id_resolver - fallback
        lookup; runtime_id_validator - exact native session check;
        replace_live - whether to respawn a live pane;
        boot_restore - whether this request is a bulk login recovery. Login recovery
            applies the saved CX priority when creating a native Codex pane;
        retry_queued_turn - re-arm the interrupted Codex wait after account retargeting.
    Returns: whether the requested session is available or was restored.
    """
    print(f"session_id={session_id} root={root} runtime_session_id=<redacted> "
          f"runtime_id_resolver={runtime_id_resolver} runtime_id_validator={runtime_id_validator} "
          f"replace_live={replace_live} boot_restore={boot_restore} retry_queued_turn={retry_queued_turn}", file=sys.stderr)
    entry = get_session(session_id, root=root)
    if not entry:
        print(False, file=sys.stderr)
        return False
    tmux_name = str(entry.get("tmux_name") or "")
    live = tmux_has_session(tmux_name)
    kind = str(entry.get("kind") or "")
    prepared = _lifecycle_call(
        None, "session_lifecycle", action="prepare", live=live, replace=replace_live,
        retry=retry_queued_turn, startup=boot_restore or _notes_startup_restore_requested(),
        kind=kind, chosen=str(runtime_session_id or ""), stored=str(entry.get("runtime_session_id") or ""),
    )
    if isinstance(prepared, bool):
        print(prepared, file=sys.stderr)
        return prepared
    if not session_has_launch_metadata(entry):
        logger.warning("session restore missing launch metadata id=%s", session_id)
        print(False, file=sys.stderr)
        return False
    automatic_restore, login_recovery, stored_id, override_id = prepared
    request = _RestoreRequest(
        session_id=session_id, root=root, kind=kind, tmux_name=tmux_name, live=live,
        replace_live=replace_live, automatic=automatic_restore, login_recovery=login_recovery,
        stored_id=stored_id, resolver=runtime_id_resolver, validator=runtime_id_validator,
    )
    identity = _restore_identity(request, entry, override_id)
    if identity is None:
        print(False, file=sys.stderr)
        return False
    result = _restore_pane(request, identity, retry_queued_turn)
    print(result, file=sys.stderr)
    return result


def _restore_pane(request: _RestoreRequest, identity: _RestoreIdentity, retry_queued_turn: bool) -> bool:
    """Open the confirmed conversation and deliver any login continuation.
    Parameters: request - pane settings; identity - selected launch; retry_queued_turn - resend the waiting turn.
    Returns: whether a pane was available or opened successfully.
    """
    print(f"request=<redacted> identity=<redacted> retry_queued_turn={retry_queued_turn}", file=sys.stderr)
    kind, session_id = request.kind, request.session_id
    entry, runtime_id = identity.entry, identity.runtime_id
    if request.automatic and kind == "codex":
        entry = _prepare_codex_startup_account(entry, runtime_id, request.root)
        if entry is None:
            print(False, file=sys.stderr)
            return False
    restore_path, restore_env = session_restore_context(entry, runtime_id)
    _apply_native_restore_env(request, runtime_id, restore_path, restore_env)
    continuation: _BootContinuation | None = _BootContinuation()
    if request.login_recovery:
        continuation = _login_continuation(request, identity, restore_env)
        if continuation is None:
            print(False, file=sys.stderr)
            return False
    retry_command: list[str] = []
    if kind == "vibe" and not runtime_id and not request.login_recovery and not request.replace_live:
        retry_command, finished = _confirmed_vibe_retry(request, entry)
        if finished is not None:
            print(finished, file=sys.stderr)
            return finished
    if kind == "vibe":
        if runtime_id or retry_command:
            restore_env["ACC_VIBE_SESSION_ID"] = session_id
        else:
            # A native picker may open any Vibe conversation. Its selection
            # cannot establish the identity of this ACC bookmark.
            restore_env["ACC_VIBE_SESSION_ID"] = ""
    restore_command = retry_command or build_restore_command(
        entry,
        runtime_session_id=runtime_id,
        resume_path=(
            restore_path
            if str(entry.get("kind") or "") in CODEX_STYLE_RESUME_KINDS
            else ""
        ),
        continuation_prompt=(
            "Continue the interrupted turn from where it stopped." if retry_queued_turn else continuation.prompt
        ),
    )
    if not restore_command:
        logger.warning("session restore could not build resume command id=%s", session_id)
        print(False, file=sys.stderr)
        return False
    tracker_executable = str(entry.get("tracker_executable") or "").strip() or "agent-command-center"
    inner = session_exec_argv(
        tracker_executable,
        str(entry.get("kind") or ""),
        restore_path,
        restore_env,
        restore_command,
    )
    reopened_at_ns = time.time_ns() if continuation.vibe_turn else 0
    rc, finished = _open_restored_pane(request, restore_path, inner)
    if finished is not None:
        print(finished, file=sys.stderr)
        return finished
    if rc == 0:
        logger.info(
            "session restored id=%s tmux=%s runtime=%s",
            session_id,
            request.tmux_name,
            runtime_id or "(latest)",
        )
        _deliver_continuation(request, identity, continuation, restore_env, reopened_at_ns)
    print(rc == 0, file=sys.stderr)
    return rc == 0


@log_call(logger)
def reload_session(
    session_id: str,
    root: Path | None = None,
    *,
    runtime_session_id: str = "",
    runtime_id_resolver: Callable[[dict[str, Any]], str] | None = None,
    runtime_id_validator: Callable[[dict[str, Any], str], bool] | None = None,
) -> bool:
    """Recreate a session pane in its default project checkout.
    Parameters: session_id - ACC session ID, root - registry directory, runtime_session_id - native conversation ID, runtime_id_resolver - conversation lookup, runtime_id_validator - conversation check
    Returns: whether the pane was restored.
    """
    print(f"session_id={session_id} root={root} runtime_session_id=<redacted> runtime_id_resolver={runtime_id_resolver} runtime_id_validator={runtime_id_validator}", file=sys.stderr)
    result = restore_session(
        session_id,
        root=root,
        runtime_session_id=runtime_session_id,
        runtime_id_resolver=runtime_id_resolver,
        runtime_id_validator=runtime_id_validator,
        replace_live=True,
    )
    print(result, file=sys.stderr)
    return result


@log_call(logger)
def restore_all_sessions(
    root: Path | None = None,
    *,
    runtime_id_resolver: Callable[[dict[str, Any]], str] | None = None,
    runtime_id_validator: Callable[[dict[str, Any], str], bool] | None = None,
    kinds: frozenset[str] | None = None,
) -> int:
    """Recreate missing tmux panes and continue eligible pre-boot turns.

    Parameters: root - optional state directory; runtime_id_resolver - native
        conversation lookup; runtime_id_validator - exact native session check;
        kinds - selected harnesses, or None for every kind.
    Returns: count of available sessions restored from the registry.
    """
    print(f"root={root} runtime_id_resolver={runtime_id_resolver} "
          f"runtime_id_validator={runtime_id_validator} kinds={kinds}", file=sys.stderr)
    restored = 0
    rows = list_sessions(root=root)
    bookmarks = [(entry.get("kind"), str(entry.get("id") or "")) for entry in rows]
    indices = _lifecycle_call(
        None, "session_lifecycle", action="restore", rows=bookmarks,
        kinds=sorted(kinds) if kinds is not None else None,
    )
    for index in indices:
        session_id = bookmarks[index][1]
        if session_status(rows[index]) == "live":
            continue
        if restore_session(
            session_id,
            root=root,
            runtime_id_resolver=runtime_id_resolver,
            runtime_id_validator=runtime_id_validator,
            boot_restore=True,
        ):
            restored += 1
    logger.info("session restore complete count=%s", restored)
    print(restored, file=sys.stderr)
    return restored


def _normalize_project_path(project_path: str) -> str:
    """Resolve a project directory for registry comparisons.
    Parameters: project_path - saved project location.
    Returns: the resolved directory or trimmed location on filesystem errors.
    """
    print(f"project_path={project_path}", file=sys.stderr)
    try:
        result = str(Path(project_path).resolve())
    except OSError:
        result = str(project_path or "").strip()
    print(result, file=sys.stderr)
    return result


@log_call(logger)
def claimed_runtime_session_ids(
    project_path: str,
    kind: str,
    *,
    exclude_session_id: str = "",
    root: Path | None = None,
) -> set[str]:
    """Collect native conversations bound to other bookmarks in the project.

    Parameters: project_path - original directory; kind - harness; exclude_session_id -
        current ACC bookmark; root - optional registry directory.
    Returns: native IDs claimed by other bookmarks.
    """
    print(f"project_path={project_path} kind={kind} exclude_session_id={exclude_session_id} root={root}",
          file=sys.stderr)
    claimed = set(acc_native.call(
        logger, "sessions", action="claims", root=str(root or state_dir()),
        project=project_path, kind=kind, id=exclude_session_id or "",
    ))
    print("claimed=<redacted conversations>", file=sys.stderr)
    return claimed


def _explicit_resume_id(kind: str, command: list[str]) -> str:
    """Read the exact conversation selected by a Cline, Claude, Antigravity or OpenCode launch.

    Parameters: kind - provider; command - saved native argv.
    Returns: explicit conversation ID or an empty string.
    """
    print(f"kind={kind} command={object.__repr__(command)}", file=sys.stderr)
    from antigravity_images import INITIAL_IMAGES_OPTION
    result = _lifecycle_call(
        None, "session_lifecycle", action="selector", kind=kind, command=command,
        images=INITIAL_IMAGES_OPTION.removesuffix("="),
    )
    print("result=<redacted conversation>", file=sys.stderr)
    return result


def _explicit_resume_owns_login_restore(entry: dict[str, Any], runtime_id: str, root: Path | None) -> bool:
    """Choose one Cline or Claude bookmark for an exact conversation at login.

    Parameters: entry - bookmark being restored; runtime_id - validated session ID;
        root - optional ACC state directory.
    Returns: whether this bookmark owns the missing pane.
    """
    print(f"entry={object.__repr__(entry)} runtime_id=<redacted> root={root}", file=sys.stderr)
    eligible, competitors = acc_native.call(
        logger, "sessions", action="ownership", runtime=runtime_id,
        scope=dict(root=str(root or state_dir()), project=str(entry.get("project_path") or ""),
                   kind=str(entry.get("kind") or ""), id=str(entry.get("id") or "")),
    )
    result = eligible and not any(tmux_has_session(name) for name in competitors)
    print(result, file=sys.stderr)
    return result


def _available_runtime_id(entry: dict[str, Any], candidate_id: str, root: Path | None) -> str | None:
    """Check registry ownership before invoking a provider validator.
    Parameters: entry - saved launch; candidate_id - proposed conversation; root - optional state directory.
    Returns: the normalized native ID or None when unavailable.
    """
    print(f"entry=<redacted> candidate_id=<redacted> root={root}", file=sys.stderr)
    result = acc_native.call(
        logger, "sessions", action="candidate", candidate=str(candidate_id or ""),
        row={key: str(entry.get(key) or "") for key in ("pre_launch_runtime_session_id", "runtime_session_id")},
        scope=dict(root=str(root or state_dir()), project=str(entry.get("project_path") or ""),
                   kind=str(entry.get("kind") or ""), id=str(entry.get("id") or "")),
    )
    print("result=<redacted conversation>" if result is not None else None, file=sys.stderr)
    return result


def should_accept_runtime_session_id(
    entry: dict[str, Any],
    candidate_id: str,
    *,
    root: Path | None = None,
) -> bool:
    """Check that the proposed conversation is available to this bookmark.
    Parameters: entry - saved launch; candidate_id - proposed conversation; root - optional state directory.
    Returns: whether the conversation is eligible and unclaimed.
    """
    print(f"entry=<redacted> candidate_id=<redacted> root={root}", file=sys.stderr)
    result = _available_runtime_id(entry, candidate_id, root) is not None
    print(result, file=sys.stderr)
    return result


@log_call(logger)
def persist_runtime_session_id_for_entry(
    entry: dict[str, Any],
    candidate_id: str,
    *,
    validator: Callable[[dict[str, Any], str], bool] | None = None,
    root: Path | None = None,
) -> dict[str, Any] | None:
    """Claim a native conversation ID without replacing a concurrent binding.

    Parameters: entry - saved launch; candidate_id - proposed conversation ID;
        validator - optional on-disk check; root - optional ACC state directory.
    Returns: the updated session or None if the capture was rejected.
    """
    print(f"entry={object.__repr__(entry)} candidate_id=<redacted> validator={validator} root={root}", file=sys.stderr)
    runtime_id = _available_runtime_id(entry, candidate_id, root)
    if runtime_id is None:
        print(None, file=sys.stderr)
        return None
    if validator and not validator(entry, runtime_id):
        print(None, file=sys.stderr)
        return None
    result = update_runtime_session_id(
        str(entry.get("id") or ""), runtime_id, root=root, require_unclaimed=True, preserve_existing=True,
    )
    print(object.__repr__(result) if result is not None else None, file=sys.stderr)
    return result


def spawn_detached_runtime_session_id_capture(
    *,
    tracker_executable: str,
    kind: str,
    project_path: str,
    tmux_name: str,
    attempts: int = 12,
    interval_seconds: float = 5.0,
) -> None:
    """Spawn a detached tracker poll loop that survives short ``start`` subprocesses.
    Parameters: tracker_executable - tracker path, kind - harness, project_path - launch directory, tmux_name - pane session, attempts - poll count, interval_seconds - poll delay
    Returns: None.
    """
    print(f"tracker_executable={tracker_executable} kind={kind} project_path={project_path} tmux_name={tmux_name} attempts={attempts} interval_seconds={interval_seconds}", file=sys.stderr)
    if not tracker_executable or not tmux_name:
        print(None, file=sys.stderr)
        return
    argv = [
        tracker_executable,
        "capture-runtime-session-id",
        "--kind",
        kind,
        "--project",
        project_path,
        "--tmux-name",
        tmux_name,
        "--attempts",
        str(attempts),
        "--interval",
        str(interval_seconds),
    ]
    try:
        subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        logger.warning("detached runtime id capture spawn failed: %s", exc)
    print(None, file=sys.stderr)


def boot_restore_selection() -> frozenset[str]:
    """Parse the login preference into harnesses eligible for detached pane recovery.

    Parameters: none.
    Returns: all registered kinds for a true toggle, the requested kinds for a
        valid list, or an empty set for disabled and unsupported settings.
    """
    print("parameters=none", file=sys.stderr)
    result = frozenset(_lifecycle_call(
        None, "session_lifecycle", action="boot",
        selection=os.environ.get("ACC_SESSIONS_RESTORE_ON_BOOT", "0"),
        kinds=sorted(SESSION_KINDS), truthy=sorted(TRUTHY),
    ))
    print(result, file=sys.stderr)
    return result


def restore_on_boot_enabled() -> bool:
    """Report whether login recovery selects any harness.

    Parameters: none.
    Returns: True when at least one harness is selected.
    """
    print("parameters=none", file=sys.stderr)
    result = bool(boot_restore_selection())
    print(result, file=sys.stderr)
    return result


@log_call(logger)
def ensure_session_live(
    session_id: str,
    root: Path | None = None,
    *,
    runtime_id_resolver: Callable[[dict[str, Any]], str] | None = None,
    runtime_id_validator: Callable[[dict[str, Any], str], bool] | None = None,
) -> dict[str, Any] | None:
    """Return the registry row, recreating its tmux pane first when possible.
    Parameters: session_id - ACC session ID, root - registry directory, runtime_id_resolver - conversation lookup, runtime_id_validator - conversation check
    Returns: live row or None.
    """
    print(f"session_id={session_id} root={root} runtime_id_resolver={runtime_id_resolver} runtime_id_validator={runtime_id_validator}", file=sys.stderr)
    entry = get_session(session_id, root=root)
    if not entry:
        print(None, file=sys.stderr)
        return None
    if session_status(entry) != "live":
        if not restore_session(
            session_id,
            root=root,
            runtime_id_resolver=runtime_id_resolver,
            runtime_id_validator=runtime_id_validator,
        ):
            print(None, file=sys.stderr)
            return None
        entry = get_session(session_id, root=root)
    print("result=<redacted session>", file=sys.stderr)
    return entry


def attach_session(
    session_id: str,
    root: Path | None = None,
    *,
    runtime_id_resolver: Callable[[dict[str, Any]], str] | None = None,
    runtime_id_validator: Callable[[dict[str, Any], str], bool] | None = None,
    terminal_title_setter: Callable[[str], None] | None = None,
) -> int:
    """Attach in the current terminal and restore a saved connected monitor.

    Parameters: session_id - recorded session identity; root - optional state root;
        runtime_id_resolver - validated runtime lookup; runtime_id_validator - runtime validator;
        terminal_title_setter - optional outer terminal title callback.
    Returns: terminal attach exit status.
    """
    print(f"session_id={session_id} root={root} runtime_id_resolver={runtime_id_resolver} runtime_id_validator={runtime_id_validator} terminal_title_setter={terminal_title_setter}", file=sys.stderr)
    entry = ensure_session_live(
        session_id,
        root=root,
        runtime_id_resolver=runtime_id_resolver,
        runtime_id_validator=runtime_id_validator,
    )
    if not entry:
        print(f"Could not restore session: {session_id}", file=sys.stderr)
        print(1, file=sys.stderr)
        return 1
    touch_last_opened(session_id, root=root)
    tmux_name = str(entry.get("tmux_name") or "")
    window_title = session_window_title(entry)
    if entry.get('terminal_monitor'):
        ensure_gui_session_env()
        place_current_window_for_project(str(entry.get('project_path') or ''),
            launch_env=dict(entry.get('launch_env') or {}),
            saved_monitor=saved_monitor_target(entry.get('terminal_monitor')))
    if terminal_title_setter is None:
        result = attach_tmux_session(tmux_name, window_title=window_title)
        print(result, file=sys.stderr)
        return result
    result = attach_tmux_session(
        tmux_name,
        window_title=window_title,
        terminal_title_setter=terminal_title_setter,
    )

    print(result, file=sys.stderr)
    return result


def spawn_detached_title_reassert(
    session_id: str,
    *,
    delays_seconds: tuple[float, ...] = (0.4, 1.5, 4.0),
    tracker_executable: str | None = None,
) -> None:
    """Re-apply the full title after a new Kitty window attaches.
    Parameters: session_id - ACC session ID, delays_seconds - title retry delays, tracker_executable - tracker path
    Returns: None.
    """
    print(f"session_id={session_id} delays_seconds={delays_seconds} tracker_executable={tracker_executable}", file=sys.stderr)
    sid = str(session_id or "").strip()
    if not sid:
        print(None, file=sys.stderr)
        return
    exe = (
        (tracker_executable or "").strip()
        or shutil.which("agent-command-center")
        or shutil.which("codex-agent-tracker")
        or ""
    )
    if not exe:
        print(None, file=sys.stderr)
        return
    # One detached process sleeps then reasserts so the launching process can
    # exit immediately after spawning Kitty.
    delay_args = " ".join(str(d) for d in delays_seconds)
    script = (
        "import time, subprocess, sys\n"
        f"exe={exe!r}; sid={sid!r}; delays=[{', '.join(repr(float(d)) for d in delays_seconds)}]\n"
        "for delay in delays:\n"
        "    time.sleep(delay)\n"
        "    subprocess.run([exe, 'reassert-session-title', sid], check=False,\n"
        "                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
    )
    try:
        subprocess.Popen(
            [sys.executable, "-c", script],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        logger.info(
            "spawned detached title reassert session=%s delays=%s",
            sid,
            delay_args,
        )
    except OSError as exc:
        logger.warning("detached title reassert spawn failed session=%s: %s", sid, exc)
    print(None, file=sys.stderr)


@log_call(logger)
def reassert_session_title(session_id: str, root: Path | None = None) -> int:
    """Re-apply tmux + outer Kitty title for one registry session.
    Parameters: session_id - ACC session ID, root - registry directory
    Returns: zero on success, one when unavailable.
    """
    print(f"session_id={session_id} root={root}", file=sys.stderr)
    entry = get_session(session_id, root=root)
    if not entry:
        print(1, file=sys.stderr)
        return 1
    tmux_name = str(entry.get("tmux_name") or "").strip()
    if not tmux_name or not tmux_has_session(tmux_name):
        print(1, file=sys.stderr)
        return 1
    title = session_window_title(entry)
    apply_session_window_title(tmux_name, title)
    logger.info(
        "reasserted session title id=%s tmux=%s title=<redacted>",
        session_id,
        tmux_name,
    )
    print(0, file=sys.stderr)
    return 0


def attach_session_in_new_terminal(
    session_id: str,
    root: Path | None = None,
    *,
    runtime_id_resolver: Callable[[dict[str, Any]], str] | None = None,
    runtime_id_validator: Callable[[dict[str, Any], str], bool] | None = None,
    route_monitor: bool = False,
) -> int:
    """Reopen a recorded session on its remembered display, with saved login visibility.

    Parameters: session_id - recorded session identity; root - optional state root;
        runtime_id_resolver - validated runtime lookup; runtime_id_validator - runtime validator;
        route_monitor - apply project placement even without a saved display.
    Returns: terminal launch exit status.
    """
    print(f"session_id={session_id} root={root} runtime_id_resolver={runtime_id_resolver} runtime_id_validator={runtime_id_validator} route_monitor={route_monitor}", file=sys.stderr)
    entry = ensure_session_live(
        session_id,
        root=root,
        runtime_id_resolver=runtime_id_resolver,
        runtime_id_validator=runtime_id_validator,
    )
    if not entry:
        if _notes_startup_restore_requested():
            print(f"Could not restore session at login: {session_id}", file=sys.stderr)
        else:
            zenity_error(f"Could not restore session '{session_id}'.")
        print(1, file=sys.stderr)
        return 1
    touch_last_opened(session_id, root=root)
    tmux_name = str(entry.get("tmux_name") or "")
    title = session_window_title(entry)
    print("spawning terminal attach session=%s tmux=%s title=<redacted>" % (session_id, tmux_name,), file=sys.stderr)
    # OSC-2 in the new Kitty *before* attach so the OS title matches even if
    # tmux set-titles is off; rename keeps the tmux window name in sync.
    attach_cmd = (
        f"tmux set-option -t {shlex.quote(tmux_name)} automatic-rename off 2>/dev/null || true; "
        f"tmux rename-window -t {shlex.quote(tmux_name)} {shlex.quote(title)} 2>/dev/null || true; "
        f"printf '\\033]2;%s\\007' {shlex.quote(title)}; "
        f"exec tmux attach -t {shlex.quote(tmux_name)}"
    )
    spawn_kwargs: dict[str, Any] = {
        "title": title,
        "kind": str(entry.get("kind") or ""),
    }
    if _notes_startup_restore_requested() and _startup_session_is_hidden(session_id, root):
        spawn_kwargs["hidden_startup_session_id"] = session_id
    if _notes_startup_restore_requested() and has_saved_position(tmux_name, root):
        spawn_kwargs["saved_position"] = True
    if entry.get('terminal_monitor'):
        ensure_gui_session_env()
        saved_monitor = saved_monitor_target(entry.get('terminal_monitor'))
        if saved_monitor is not None:
            spawn_kwargs['saved_monitor'] = saved_monitor
    if route_monitor or entry.get('terminal_monitor'):
        spawn_kwargs.update(
            {
                "project_path": str(entry.get("project_path") or ""),
                "launch_env": dict(entry.get("launch_env") or {}),
            }
        )
    rc = spawn_terminal_with_command(attach_cmd, **spawn_kwargs)
    if rc == 0:
        spawn_detached_title_reassert(str(entry.get("id") or session_id))
    print(rc, file=sys.stderr)
    return rc


@log_call(logger)
def focus_attached_session_window(session_id: str, root: Path | None = None) -> bool:
    """Raise the terminal attached to a newly transferred ACC session.
    Parameters: session_id - ACC session ID, root - registry directory
    Returns: whether the terminal was activated.
    """
    print(f"session_id={session_id} root={root}", file=sys.stderr)
    entry = get_session(session_id, root=root)
    tmux_name = str((entry or {}).get("tmux_name") or "").strip()
    xdotool = shutil.which("xdotool")
    if not tmux_name or not xdotool:
        logger.warning("receiver focus unavailable session=%s tmux=%s", session_id, tmux_name)
        print(False, file=sys.stderr)
        return False
    for attempt in range(20):
        for pid, _tty in _tmux_clients_for_session(tmux_name):
            window_id = _environ_from_pid(pid).get("WINDOWID", "").strip()
            if not window_id.isdigit():
                continue
            try:
                result = subprocess.run(
                    [xdotool, "windowactivate", "--sync", window_id],
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=5,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                logger.warning("receiver focus failed session=%s window=%s error=%s", session_id, window_id, exc)
                print(False, file=sys.stderr)
                return False
            if result.returncode == 0:
                logger.info("receiver focused session=%s tmux=%s window=%s", session_id, tmux_name, window_id)
                print(True, file=sys.stderr)
                return True
        if attempt < 19:
            time.sleep(0.1)
    logger.warning("receiver focus timed out session=%s tmux=%s", session_id, tmux_name)
    print(False, file=sys.stderr)
    return False
