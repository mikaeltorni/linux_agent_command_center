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
    linked_worktrees_for_kind,
    linked_worktree_root,
    workflow_review_worktrees,
    vibe_projection_checkpoint,
    with_worktree_count_mark,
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

    Thin wrapper delegating to _restore_session_impl.
    Parameters: session_id, root, runtime_session_id, runtime_id_resolver, runtime_id_validator, replace_live, boot_restore, retry_queued_turn.
    Returns: the _restore_session_impl result.
    """
    print(f"session_id={session_id}, root={root}, runtime_session_id={runtime_session_id}, runtime_id_resolver={runtime_id_resolver}, runtime_id_validator={runtime_id_validator}, replace_live={replace_live}, boot_restore={boot_restore}, retry_queued_turn={retry_queued_turn}", file=sys.stderr)
    _result = _restore_session_impl(session_id, root, runtime_session_id=runtime_session_id, runtime_id_resolver=runtime_id_resolver, runtime_id_validator=runtime_id_validator, replace_live=replace_live, boot_restore=boot_restore, retry_queued_turn=retry_queued_turn)
    print(_result, file=sys.stderr)
    return _result

def _restore_session_impl(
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
    print(f"session_id={session_id} root={root} runtime_session_id={runtime_session_id} "
          f"runtime_id_resolver={runtime_id_resolver} runtime_id_validator={runtime_id_validator} "
          f"replace_live={replace_live} boot_restore={boot_restore} retry_queued_turn={retry_queued_turn}", file=sys.stderr)
    entry = get_session(session_id, root=root)
    if not entry:
        print(False)
        return False
    tmux_name = str(entry.get("tmux_name") or "")
    live = tmux_has_session(tmux_name)
    if live and not replace_live and not retry_queued_turn:
        print(True)
        return True
    if not session_has_launch_metadata(entry):
        logger.warning("session restore missing launch metadata id=%s", session_id)
        print(False)
        return False
    kind = str(entry.get("kind") or "")
    automatic_restore = not replace_live and (boot_restore or _notes_startup_restore_requested())
    login_recovery = automatic_restore and kind != "codex"
    stored_id = str(entry.get("runtime_session_id") or "").strip()
    override_id = str(runtime_session_id or "").strip()
    if retry_queued_turn and not _can_retry_queued_turn(live, replace_live, kind, override_id, stored_id):
        print(False, file=sys.stderr)
        return False
    runtime_id = override_id
    validated_stored_id = False
    if not override_id and (kind in {"cline", "claude"} or kind in {"antigravity", "opencode"} and not stored_id):
        explicit_id = _explicit_resume_id(kind, list(entry.get("launch_command") or []))
        if explicit_id:
            validated_stored_id = runtime_id_validator is not None and runtime_id_validator(entry, explicit_id)
            if not validated_stored_id and (login_recovery or runtime_id_validator is not None):
                logger.warning("session restore could not validate explicit session id=%s kind=%s", session_id, kind)
                print(False, file=sys.stderr)
                return False
            runtime_id = explicit_id
            if runtime_id != stored_id:
                entry = update_runtime_session_id(
                    session_id, runtime_id, root=root, require_unclaimed=kind in {"antigravity", "opencode"},
                    preserve_existing=kind == "opencode",
                )
                if entry is None:
                    print(False, file=sys.stderr)
                    return False
    if not runtime_id and stored_id:
        assigned_id = assigned_runtime_session_id(entry)
        validated_stored_id = runtime_id_validator is not None and runtime_id_validator(entry, stored_id)
        if assigned_id == stored_id:
            runtime_id = stored_id
            if runtime_id_validator is not None and not validated_stored_id:
                logger.info(
                    "session restore retaining assigned runtime id=%s acc=%s",
                    stored_id,
                    session_id,
                )
        elif validated_stored_id or (runtime_id_validator is None and not login_recovery):
            runtime_id = stored_id
        else:
            logger.info(
                "session restore ignoring stale runtime id=%s acc=%s",
                stored_id,
                session_id,
            )
    if not runtime_id and kind == "opencode" and (stored_id or entry.get("opencode_hook_session_id")):
        logger.warning("session restore could not validate the native OpenCode session id=%s", session_id)
        print(False)
        return False
    # Login can recover an uncaptured provider rollout when the dispatcher can
    # match its original prompt. Project-wide "latest" is only for manual use.
    original_prompt = str(entry.get("copy_prompt") or "")
    launch_command = entry.get("launch_command") or []
    matchable_provider_launch = (
        kind in LAUNCHER_MODEL_KINDS and bool(original_prompt) and bool(launch_command)
        and str(launch_command[-1]).startswith(original_prompt)
    )
    if not runtime_id and runtime_id_resolver and (not login_recovery or matchable_provider_launch):
        candidate = str(runtime_id_resolver(entry) or "").strip()
        if candidate:
            if (runtime_id_validator is None and not login_recovery
                    or runtime_id_validator is not None and runtime_id_validator(entry, candidate)):
                updated_entry = update_runtime_session_id(
                    session_id, candidate, root=root, require_unclaimed=automatic_restore,
                )
                if updated_entry is not None or not automatic_restore:
                    runtime_id = candidate
                if automatic_restore and updated_entry is not None:
                    entry = updated_entry
            else:
                logger.info(
                    "session restore ignoring resolver runtime id=%s acc=%s",
                    candidate,
                    session_id,
                )
    if automatic_restore and kind == "codex":
        entry = _prepare_codex_startup_account(entry, runtime_id, root)
        if entry is None:
            print(False, file=sys.stderr)
            return False
    restore_path, restore_env = session_restore_context(entry, runtime_id)
    if kind == "antigravity":
        restore_env["ACC_TRACKER_STATE_DIR"] = str(root or state_dir())
        restore_env["ACC_ANTIGRAVITY_SESSION_ID"] = session_id if runtime_id else ""
    if kind == "vibe":
        vibe_home = vibe_home_at_project(
            restore_env.get("VIBE_HOME") or restore_env.get("CODEX_HOME") or "", restore_path,
        )
        restore_env["VIBE_HOME"] = restore_env["CODEX_HOME"] = vibe_home
    continuation = ""
    vibe_turn_to_watch = ""
    boot_at = 0
    if login_recovery:
        unique = False
        if runtime_id:
            if kind in {"cline", "claude"}:
                unique = _explicit_resume_owns_login_restore(entry, runtime_id, root)
            else:
                unique = runtime_id not in claimed_runtime_session_ids(
                    str(entry.get("project_path") or ""), kind, exclude_session_id=session_id, root=root,
                )
        if not unique:
            logger.warning("session login restore has no unique validated conversation id=%s kind=%s", session_id, kind)
            print(False, file=sys.stderr)
            return False
        if kind == "vibe":
            saved = vibe_projection_checkpoint(
                runtime_id, restore_env.get("VIBE_HOME") or restore_env.get("CODEX_HOME") or "",
                transcript_path=entry.get("vibe_transcript_path") or "",
                storage_root=restore_env.get("VIBE_SESSION_LOGGING__SAVE_DIR") or "",
            )
            if saved is not None:
                native_root, _ = saved
                if native_root.parent.name == "unified":
                    restore_env["VIBE_SESSION_LOGGING__SAVE_DIR"] = str(native_root.parent.parent)
        if validated_stored_id or runtime_id != stored_id:
            boot_at = time.time_ns() - time.clock_gettime_ns(time.CLOCK_BOOTTIME)
            continuation, vibe_turn_to_watch = _boot_continuation(entry, runtime_id, boot_at, root or state_dir())
    retry_command = []
    if kind == "vibe" and not runtime_id and not login_recovery and not replace_live:
        retry_command = _saved_vibe_transfer_command(entry)
        if retry_command:
            if not _confirm_vibe_transfer_retry():
                print(False, file=sys.stderr)
                return False
            if tmux_has_session(tmux_name):
                print(True, file=sys.stderr)
                return True
            if get_session(session_id, root=root) != entry:
                print(f"Vibe transfer changed during retry confirmation id={session_id}", file=sys.stderr)
                print(False, file=sys.stderr)
                return False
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
            "Continue the interrupted turn from where it stopped." if retry_queued_turn else continuation
        ),
    )
    if not restore_command:
        logger.warning("session restore could not build resume command id=%s", session_id)
        print(False)
        return False
    tracker_executable = str(entry.get("tracker_executable") or "").strip() or "agent-command-center"
    inner = session_exec_argv(
        tracker_executable,
        str(entry.get("kind") or ""),
        restore_path,
        restore_env,
        restore_command,
    )
    reopened_at_ns = time.time_ns() if vibe_turn_to_watch else 0
    if live:
        try:
            result = subprocess.run(
                ["tmux", "respawn-pane", "-k", "-t", f"={tmux_name}:0.0",
                 "-c", restore_path, "bash", "-lc", build_persistent_shell_command(inner)],
                check=False, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                text=True,
            )
            rc = result.returncode
            if rc:
                logger.warning("session respawn failed id=%s: %s", session_id, result.stderr)
        except OSError as exc:
            logger.warning("session respawn failed id=%s: %s", session_id, exc)
            print(False)
            return False
    else:
        rc = create_tmux_agent_session(tmux_name, restore_path, inner)
        if rc and automatic_restore and kind == "codex" and tmux_has_session(tmux_name):
            # The other login entrypoint may have created the pane first.
            print(True, file=sys.stderr)
            return True
    if rc == 0:
        logger.info(
            "session restored id=%s tmux=%s runtime=%s",
            session_id,
            tmux_name,
            runtime_id or "(latest)",
        )
        if kind == "cline" and continuation:
            from agent_workflow_status import update_workflow_recovery, workflow_request_source

            # Cline 3 discards positional prompts on --id resume. Deliver the
            # prompt after its chat composer opens and retain the same workflow.
            submitted_at = time.time_ns()
            if _submit_boot_prompt(tmux_name, continuation):
                plan = workflow_request_source(entry)
                if plan is not None:
                    update_workflow_recovery(plan, boot_continuation_ns=submitted_at)
                logger.info("session boot continuation requested id=%s", session_id)
            else:
                logger.warning("Cline boot continuation did not reach a detached chat pane id=%s", session_id)
        elif vibe_turn_to_watch:
            from session_worktree import vibe_turn_recovery_state

            submitted = _submit_boot_prompt(
                tmux_name, BOOT_CONTINUATION_PROMPT,
                vibe_interrupted=lambda: vibe_turn_recovery_state(
                    runtime_id, vibe_turn_to_watch, restore_env.get("VIBE_HOME") or restore_env.get("CODEX_HOME") or "",
                    boot_ns=boot_at, transcript_path=entry.get("vibe_transcript_path") or "",
                    reopened_at_ns=reopened_at_ns,
                    storage_root=restore_env.get("VIBE_SESSION_LOGGING__SAVE_DIR") or "",
                )[0] == "prompt",
            )
            if submitted:
                print(f"session boot continuation requested id={session_id} after Vibe ended its recovered turn",
                      file=sys.stderr)
        elif continuation:
            logger.info("session boot continuation requested id=%s", session_id)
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

    This is an explicit user-requested interruption of the existing pane. It
    preserves the registry row and resumes Codex-style conversations with an
    explicit ``--cd`` option so saved task-worktree cwd data cannot reopen the
    chooser or repin the pane.
    """
    return restore_session(
        session_id,
        root=root,
        runtime_session_id=runtime_session_id,
        runtime_id_resolver=runtime_id_resolver,
        runtime_id_validator=runtime_id_validator,
        replace_live=True,
    )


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
    for entry in list_sessions(root=root):
        if kinds is not None and entry.get("kind") not in kinds:
            continue
        session_id = str(entry.get("id") or "")
        if not session_id or session_status(entry) == "live":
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
    """Return a resolved project path string for registry comparisons."""
    try:
        return str(Path(project_path).resolve())
    except OSError:
        return str(project_path or "").strip()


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
    wanted = _normalize_project_path(project_path)
    claimed: set[str] = set()
    for row in list_sessions(root=root):
        if str(row.get("kind") or "") != kind:
            continue
        if str(row.get("id") or "") == str(exclude_session_id or "").strip():
            continue
        if _normalize_project_path(str(row.get("project_path") or "")) != wanted:
            continue
        if kind == "opencode":
            from opencode_status import session_id

            runtime_id = session_id(row)
        else:
            runtime_id = str(row.get("runtime_session_id") or "").strip()
        if runtime_id:
            claimed.add(runtime_id)
    print(claimed, file=sys.stderr)
    return claimed


def _explicit_resume_id(kind: str, command: list[str]) -> str:
    """Read the exact conversation selected by a Cline, Claude, Antigravity or OpenCode launch.

    Parameters: kind - provider; command - saved native argv.
    Returns: explicit conversation ID or an empty string.
    """
    print(f"kind={kind} command={object.__repr__(command)}", file=sys.stderr)
    if kind == "cline":
        _, options = cline_storage_options(command)
        result = options.get("--id", "")
    elif kind == "antigravity":
        _, result = antigravity_restore_options(command)
    elif kind == "opencode":
        from opencode_status import restore_options

        _, result = restore_options(command)
    else:
        _, result = claude_resume_options(command)
    print(result, file=sys.stderr)
    return result


def _explicit_resume_owns_login_restore(entry: dict[str, Any], runtime_id: str, root: Path | None) -> bool:
    """Choose one Cline or Claude bookmark for an exact conversation at login.

    Parameters: entry - bookmark being restored; runtime_id - validated session ID;
        root - optional ACC state directory.
    Returns: whether this bookmark owns the missing pane.
    """
    print(f"entry={object.__repr__(entry)} runtime_id={runtime_id} root={root}", file=sys.stderr)
    project = _normalize_project_path(str(entry.get("project_path") or ""))
    explicit = []
    competing = False
    for row in list_sessions(root=root):
        if row.get("kind") != entry.get("kind") or _normalize_project_path(str(row.get("project_path") or "")) != project:
            continue
        selected = _explicit_resume_id(str(row["kind"]), list(row.get("launch_command") or []))
        if runtime_id != (selected or row.get("runtime_session_id")):
            continue
        if row.get("id") != entry.get("id"):
            if tmux_has_session(str(row.get("tmux_name") or "")):
                print(False, file=sys.stderr)
                return False
            competing = True
        if selected:
            explicit.append(row)
    owner = max(explicit, key=lambda row: (row.get("created_at") or "", row.get("id") or ""), default=None)
    result = owner.get("id") == entry.get("id") if owner else not competing
    print(result, file=sys.stderr)
    return result


def should_accept_runtime_session_id(
    entry: dict[str, Any],
    candidate_id: str,
    *,
    root: Path | None = None,
) -> bool:
    """Return whether ``candidate_id`` is a new upstream session, not a pre-launch snapshot."""
    runtime_id = str(candidate_id or "").strip()
    if not runtime_id:
        return False
    pre_launch = str(entry.get("pre_launch_runtime_session_id") or "").strip()
    if runtime_id == pre_launch:
        return False
    existing = str(entry.get("runtime_session_id") or "").strip()
    if existing and existing != runtime_id:
        return False
    kind = str(entry.get("kind") or "")
    project_path = str(entry.get("project_path") or "")
    if runtime_id in claimed_runtime_session_ids(
        project_path,
        kind,
        exclude_session_id=str(entry.get("id") or ""),
        root=root,
    ):
        return False
    return True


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
    print(f"entry={object.__repr__(entry)} candidate_id={candidate_id} validator={validator} root={root}", file=sys.stderr)
    runtime_id = str(candidate_id or "").strip()
    if not should_accept_runtime_session_id(entry, runtime_id, root=root):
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
    """Spawn a detached tracker poll loop that survives short ``start`` subprocesses."""
    if not tracker_executable or not tmux_name:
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


def boot_restore_selection() -> frozenset[str]:
    """Parse the login preference into harnesses eligible for detached pane recovery.

    Parameters: none.
    Returns: all registered kinds for a true toggle, the requested kinds for a
        valid list, or an empty set for disabled and unsupported settings.
    """
    print("parameters=none", file=sys.stderr)
    raw = os.environ.get("ACC_SESSIONS_RESTORE_ON_BOOT", "0").strip().lower()
    if raw in TRUTHY:
        result = SESSION_KINDS
    else:
        kinds = frozenset(part.strip() for part in raw.split(","))
        # Reject the entire list, including legacy window pins, before reading history.
        result = kinds if kinds <= SESSION_KINDS else frozenset()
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
    """Return the registry row, recreating its tmux pane first when possible."""
    entry = get_session(session_id, root=root)
    if not entry:
        return None
    if session_status(entry) != "live":
        if not restore_session(
            session_id,
            root=root,
            runtime_id_resolver=runtime_id_resolver,
            runtime_id_validator=runtime_id_validator,
        ):
            return None
        entry = get_session(session_id, root=root)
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

    Fresh launches initialize the title with OSC, then the agent TUI can
    overwrite it within the first second. Reopen/reboot work
    because Super+S / monitor rescan reassert later; brand-new windows need an
    early reassert once the tmux client (and KITTY_WINDOW_ID) exist.
    """
    sid = str(session_id or "").strip()
    if not sid:
        return
    exe = (
        (tracker_executable or "").strip()
        or shutil.which("agent-command-center")
        or shutil.which("codex-agent-tracker")
        or ""
    )
    if not exe:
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


@log_call(logger)
def reassert_session_title(session_id: str, root: Path | None = None) -> int:
    """Re-apply tmux + outer Kitty title for one registry session.

    Args:
        session_id: ACC registry session id.
        root: Optional registry root.

    Returns:
        0 when the session was found and titled; 1 when missing.
    """
    entry = get_session(session_id, root=root)
    if not entry:
        return 1
    tmux_name = str(entry.get("tmux_name") or "").strip()
    if not tmux_name or not tmux_has_session(tmux_name):
        return 1
    title = session_window_title(entry)
    apply_session_window_title(tmux_name, title)
    logger.info(
        "reasserted session title id=%s tmux=%s title=%r",
        session_id,
        tmux_name,
        title,
    )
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
    print("spawning terminal attach session=%s tmux=%s title=%s" % (session_id, tmux_name, title,), file=sys.stderr)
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

    The batch picker launches receivers on their project workspaces. Read the
    attached tmux client's own WINDOWID so focus cannot land on the picker or
    on another agent's terminal. A short wait covers asynchronous Kitty attach.

    Args:
        session_id: Registry id of the receiving ACC session.
        root: Optional registry root for isolated tests.

    Returns:
        Whether a receiving terminal was found and activated.
    """
    entry = get_session(session_id, root=root)
    tmux_name = str((entry or {}).get("tmux_name") or "").strip()
    xdotool = shutil.which("xdotool")
    if not tmux_name or not xdotool:
        logger.warning("receiver focus unavailable session=%s tmux=%s", session_id, tmux_name)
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
                return False
            if result.returncode == 0:
                logger.info("receiver focused session=%s tmux=%s window=%s", session_id, tmux_name, window_id)
                return True
        if attempt < 19:
            time.sleep(0.1)
    logger.warning("receiver focus timed out session=%s tmux=%s", session_id, tmux_name)
    return False
