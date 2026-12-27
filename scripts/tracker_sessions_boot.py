"""tracker_sessions.py — boot continuation, session restore context and attach decisions.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call
from acc_workspace_placement import (
    current_window_id,
    current_window_wm_class,
    default_placement_monitor,
    place_terminal_process,
    resolve_project_placement,
    schedule_terminal_placement,
    schedule_window_placement,
)
from acc_window_icons import ensure_provider_window_icon, window_can_attach_in_place
from tracker_project_context import (
    build_window_title,
    clean_title_prompt,
    default_project_root,
    prompt_title_with_git_context,
    window_title_description,
)




def _native_turn_can_continue(
    state: str, ended_ns: int, requested_ns: int, boot_ns: int, *, ended: bool, confirmed: bool,
) -> bool:
    """Check whether a native turn is still open or ended during shutdown.

    Parameters: state - native recovery state; ended_ns - native abort time;
        requested_ns - saved request time; boot_ns - current boot time;
        ended - ACC recorded an interruption; confirmed - ACC confirmed shutdown.
    Returns: whether the native turn is eligible for continuation.
    """
    print(f"state={state} ended_ns={ended_ns} requested_ns={requested_ns} boot_ns={boot_ns} "
          f"ended={ended} confirmed={confirmed}", file=sys.stderr)
    from agent_workflow_status import previous_shutdown_interrupted

    result = state == "open" and (not ended or confirmed)
    if state == "interrupted" and 0 < requested_ns <= ended_ns < boot_ns:
        result = confirmed or previous_shutdown_interrupted(ended_ns, boot_ns)
    print(result, file=sys.stderr)
    return result


def vibe_home_at_project(home: str, project_path: str) -> str:
    """Resolve the Vibe home using the directory where the provider runs.

    Parameters: home - saved or configured Vibe home; project_path - provider launch directory.
    Returns: the absolute Vibe home for this project.
    """
    print(f"home={home} project_path={project_path}", file=sys.stderr)
    result = str(Path(project_path).absolute() / Path(home or Path.home() / ".vibe").expanduser())
    print(result, file=sys.stderr)
    return result


def _boot_continuation(
    entry: dict[str, Any], runtime_id: str, boot_at: int, state_root: Path,
) -> tuple[str, str]:
    """Choose an immediate login continuation or a Vibe turn to watch during reopen.

    Thin wrapper delegating to __boot_continuation_impl.
    Parameters: entry - saved session; runtime_id - conversation ID; boot_at - boot epoch in ns; state_root - tracker directory.
    Returns: continuation prompt and watched Vibe turn.
    """
    print(f"entry=<redacted session>, runtime_id=<redacted>, boot_at={boot_at}, state_root={state_root}", file=sys.stderr)
    _result = __boot_continuation_impl(entry, runtime_id, boot_at, state_root)
    print("result=<redacted continuation>", file=sys.stderr)
    return _result

def __boot_continuation_impl(
    entry: dict[str, Any], runtime_id: str, boot_at: int, state_root: Path,
) -> tuple[str, str]:
    """Choose an immediate login continuation or a Vibe turn to watch during reopen.

    Parameters: entry - saved ACC session metadata; runtime_id - resolved native id;
        boot_at - current boot epoch in nanoseconds; state_root - ACC state directory.
    Returns: immediate prompt and Vibe turn id to watch, each empty when unused.
    """
    print(f"entry=<redacted session> runtime_id=<redacted> boot_at={boot_at} state_root={state_root}", file=sys.stderr)
    from agent_workflow_status import (
        finish_registered_workflow,
        read_workflow_completion,
        read_workflow_request,
        workflow_ended_during_shutdown,
        workflow_request_source,
    )

    kind = entry.get("kind")
    if (kind not in SESSION_KINDS or kind == "codex" or not runtime_id
            or runtime_id != entry.get("runtime_session_id")
            or TRANSFERRED_SOURCE_SESSION_TAG in (entry.get("session_tags") or ())):
        print(("", ""), file=sys.stderr)
        return "", ""
    plan = workflow_request_source(entry)
    if plan is None:
        print(("", ""), file=sys.stderr)
        return "", ""
    request = read_workflow_request(plan)
    requested_at = request.get("requested_at_ns", 0)
    if (not 0 < requested_at < boot_at or request.get("boot_continuation_ns", 0) >= boot_at
            or request.get("mode") == "question" or request.get("awaiting_input")):
        print(("", ""), file=sys.stderr)
        return "", ""
    completion = read_workflow_completion(plan)
    ended = completion.get("requested_at_ns") == requested_at
    if ended and completion.get("outcome") != "Interrupted":
        print(("", ""), file=sys.stderr)
        return "", ""
    interrupted_by_shutdown = workflow_ended_during_shutdown(completion, requested_at, boot_at)
    may_resume_open_turn = not ended or interrupted_by_shutdown
    env = entry.get("launch_env") or {}
    result = ""
    vibe_turn_to_watch = ""
    if kind == "vibe":
        from session_worktree import vibe_turn_recovery_state

        turn_id = request.get("turn_id", "")
        vibe_home = vibe_home_at_project(
            env.get("VIBE_HOME") or env.get("CODEX_HOME") or "", str(entry.get("project_path") or ""),
        )
        state, completed_ns = vibe_turn_recovery_state(
            runtime_id, turn_id, vibe_home,
            boot_ns=boot_at, shutdown_interrupted=interrupted_by_shutdown,
            transcript_path=entry.get("vibe_transcript_path") or "",
            storage_root=env.get("VIBE_SESSION_LOGGING__SAVE_DIR") or "",
        )
        if state == "complete" and requested_at <= completed_ns <= time.time_ns():
            finish_registered_workflow(entry, completed_ns / 1_000_000_000, state_root)
        elif state == "prompt":
            result = BOOT_CONTINUATION_PROMPT
        elif state == "open" and may_resume_open_turn:
            vibe_turn_to_watch = turn_id
    elif kind == "grok":
        from session_worktree import grok_recovery_turn_state

        grok_home = Path(env.get("GROK_HOME") or env.get("CODEX_HOME") or Path.home() / ".grok").expanduser()
        home = Path(str(entry.get("project_path") or "")).absolute() / grok_home
        state, end_ns = grok_recovery_turn_state(runtime_id, str(home), requested_at, boot_at)
        if state == "shutdown" or _native_turn_can_continue(
            state, end_ns, requested_at, boot_at, ended=ended, confirmed=interrupted_by_shutdown,
        ):
            result = BOOT_CONTINUATION_PROMPT
    elif kind in LAUNCHER_MODEL_KINDS:
        from agent_status_publisher import codex_thread_has_active_goal
        from session_worktree import latest_provider_rollout_turn

        native = latest_provider_rollout_turn(runtime_id, str(env.get("CODEX_HOME") or ""))
        workflow_turn = request.get("turn_id")
        if native and (not workflow_turn or native[0] == workflow_turn):
            _, started_at, event, end_ns = native
            start_ns = int(started_at * 1_000_000_000)
            state = {"task_started": "open", "turn_aborted": "interrupted"}.get(event, "")
            if (0 < start_ns < boot_at and not codex_thread_has_active_goal(entry)
                    and _native_turn_can_continue(
                        state, end_ns, max(start_ns, requested_at), boot_at,
                        ended=ended, confirmed=interrupted_by_shutdown,
                    )):
                result = BOOT_CONTINUATION_PROMPT
    elif kind == "opencode":
        from acc_runtime_history import opencode_recovery_turn_state, opencode_session_database

        state, end_ns = opencode_recovery_turn_state(
            opencode_session_database(env.get("XDG_DATA_HOME") or ""),
            runtime_id, request.get("turn_id", ""), boot_at,
        )
        if _native_turn_can_continue(
            state, end_ns, requested_at, boot_at, ended=ended, confirmed=interrupted_by_shutdown,
        ):
            result = BOOT_CONTINUATION_PROMPT
    elif may_resume_open_turn:
        result = BOOT_CONTINUATION_PROMPT
        if kind == "claude":
            from acc_runtime_history import claude_turn_can_continue

            if not claude_turn_can_continue(runtime_id, env.get("CLAUDE_CONFIG_DIR") or "", requested_at, boot_at):
                result = ""
    print("result=<redacted continuation>", file=sys.stderr)
    return result, vibe_turn_to_watch


def session_restore_context(
    entry: dict[str, Any],
    runtime_session_id: str = "",
) -> tuple[str, dict[str, str]]:
    """Return the default-project restore directory and child metadata.

    Codex-style transcripts can record a task worktree as their latest cwd.
    Resuming from the primary checkout and passing it explicitly keeps an old
    task branch from becoming the next session's working root.

    Args:
        entry: Persisted ACC session metadata.
        runtime_session_id: Native session id retained for API compatibility
            and diagnostic logging; it does not select a worktree.
    """
    project_path = str(entry.get("project_path") or "").strip()
    launch_env = {
        str(key): str(value)
        for key, value in dict(entry.get("launch_env") or {}).items()
    }
    kind = str(entry.get("kind") or "").strip()
    runtime_id = str(runtime_session_id or entry.get("runtime_session_id") or "").strip()
    restore_path = (
        default_project_root(project_path)
        if kind in CODEX_STYLE_RESUME_KINDS and project_path
        else project_path
    )
    if restore_path and kind in CODEX_STYLE_RESUME_KINDS:
        launch_env["ACC_PROJECT_PATH"] = restore_path
        launch_env["ACC_AGENT_PROJECT_NAME"] = Path(restore_path).name
        logger.info(
            "session restore pinned to default project session=%s project=%s",
            runtime_id or "(latest)",
            restore_path,
        )
    return restore_path, launch_env


def session_has_launch_metadata(entry: dict[str, Any]) -> bool:
    """Return whether a registry row carries enough data to recreate its tmux pane."""
    return bool(build_restore_command(entry))


def session_status(entry: dict[str, Any]) -> str:
    """Return ``live``, ``reopen``, or ``gone`` for one registry row."""
    tmux_name = str(entry.get("tmux_name") or "")
    if tmux_has_session(tmux_name):
        return "live"
    if session_has_launch_metadata(entry):
        return "reopen"
    return "gone"


@log_call(logger)
def live_wrapped_sessions(
    root: Path | None = None,
    *,
    exclude_tmux_name: str | None = None,
) -> list[dict[str, Any]]:
    """Return registry entries whose tmux panes are currently live.

    Saved bookmarks can number in the thousands, so one tmux inventory answers
    for all of them instead of one probe each.
    Parameters: root - tracker state directory; exclude_tmux_name - name to skip.
    Returns: live registry entries.
    """
    print(f"root={root} exclude_tmux_name={exclude_tmux_name}", file=sys.stderr)
    names = live_tmux_session_names()
    if exclude_tmux_name:
        names = names - {exclude_tmux_name}
    live = [
        entry for entry in list_sessions(root=root)
        if str(entry.get("tmux_name") or "") in names
    ] if names else []
    print(f"live={len(live)}", file=sys.stderr)
    return live


def should_attach_in_new_terminal(
    *,
    launch_env: dict[str, str] | None = None,
    root: Path | None = None,
    exclude_tmux_name: str | None = None,
    kind: str = "",
    window_class: str | None = None,
) -> bool:
    """Return whether post-wrap attach should open a separate terminal.

    Notes-originated launches already arrive inside a provider-branded Kitty
    window owned by Phrase Automation, so they continue attaching in place.
    A transfer picker window is branded for the source rather than the selected
    receiver, so transfer receivers always open their own provider terminal.
    All raw command-line launches need a new OS window because an existing
    Kitty window's application class cannot be changed reliably after mapping.
    Nested tmux callers also keep spawning separately so their monitor remains.

    A command-line launch in a Phrase-tagged project still inherits notes env
    vars. That used to look like a notes-originated launch and attach inside
    generic Kitty, so Grok (and the other providers) showed as Kitty. Only a
    window that already carries a Phrase or ACC provider class may attach in
    place.
    """
    _ = (root, exclude_tmux_name)
    transfer_receiver = bool(
        str((launch_env or {}).get(ACC_TRANSFER_SOURCE_TMUX_ENV) or "").strip()
    )
    if transfer_receiver or bool(os.environ.get("TMUX")):
        return True
    linked_to_notes = bool(
        (launch_env or {}).get(KBW_NOTES_FILE_ENV)
        or (launch_env or {}).get(KBW_IN_PROGRESS_NOTE_ID_ENV)
    )
    if not linked_to_notes:
        return True
    cls = window_class if window_class is not None else current_window_wm_class()
    in_place = window_can_attach_in_place(kind, cls)
    logger.info(
        "notes-linked attach class=%s kind=%s in_place=%s",
        cls or "(none)",
        kind or "(none)",
        in_place,
    )
    return not in_place
