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




def vibe_home_at_project(home: str, project_path: str) -> str:
    """Resolve the Vibe home using the directory where the provider runs.

    Parameters: home - saved or configured Vibe home; project_path - provider launch directory.
    Returns: the absolute Vibe home for this project.
    """
    print(f"home={home} project_path={project_path}", file=sys.stderr)
    result = str(Path(project_path).absolute() / Path(home or Path.home() / ".vibe").expanduser())
    print(result, file=sys.stderr)
    return result


def _read_login_turn(entry: dict[str, Any], runtime_id: str, facts: dict[str, Any]) -> None:
    """Supply provider history for the eligible workflow selected by the native reader.
    Parameters: entry - saved launch; runtime_id - exact conversation; facts - recovery inputs to extend.
    Returns: None.
    """
    print("entry=<private session> runtime_id=<redacted> facts=<private workflow>", file=sys.stderr)
    env = entry.get("launch_env") or {}
    provider, boot, turn = facts["provider"], facts["boot"], facts["turn"]
    if provider == "vibe":
        from session_worktree import vibe_turn_recovery_state

        home = vibe_home_at_project(
            env.get("VIBE_HOME") or env.get("CODEX_HOME") or "", str(entry.get("project_path") or ""),
        )
        facts["state"], facts["ended_at"] = vibe_turn_recovery_state(
            runtime_id, turn, home, boot_ns=boot, shutdown_interrupted=facts["confirmed"],
            transcript_path=entry.get("vibe_transcript_path") or "",
            storage_root=env.get("VIBE_SESSION_LOGGING__SAVE_DIR") or "",
        )
    elif provider == "grok":
        from session_worktree import grok_recovery_turn_state

        grok_home = Path(env.get("GROK_HOME") or env.get("CODEX_HOME") or Path.home() / ".grok").expanduser()
        home = Path(str(entry.get("project_path") or "")).absolute() / grok_home
        facts["state"], facts["ended_at"] = grok_recovery_turn_state(runtime_id, str(home), facts["requested"], boot)
    elif provider == "rollout":
        from session_worktree import latest_provider_rollout_turn

        facts["rollout"] = latest_provider_rollout_turn(runtime_id, str(env.get("CODEX_HOME") or ""))
    elif provider == "opencode":
        from acc_runtime_history import opencode_recovery_turn_state, opencode_session_database

        facts["state"], facts["ended_at"] = opencode_recovery_turn_state(
            opencode_session_database(env.get("XDG_DATA_HOME") or ""), runtime_id, turn, boot,
        )
    print(None, file=sys.stderr)


def _boot_continuation(
    entry: dict[str, Any], runtime_id: str, boot_at: int, state_root: Path,
) -> tuple[str, str]:
    """Apply the login decision using the provider callbacks and workflow journal.
    Parameters: entry - saved launch; runtime_id - exact conversation; boot_at - boot epoch in ns;
        state_root - tracker directory.
    Returns: immediate continuation prompt and Vibe turn to watch, each empty when unused.
    """
    print(f"entry=<redacted> runtime_id=<redacted> boot_at={boot_at} state_root={state_root}", file=sys.stderr)
    from agent_workflow_status import finish_registered_workflow, previous_shutdown_interrupted, workflow_request_source

    plan = workflow_request_source(entry)
    facts = _lifecycle_call(
        None, "session_lifecycle", action="login", plan=str(plan) if plan else None,
        kind=entry.get("kind") or "", kinds=sorted(SESSION_KINDS), providers=sorted(LAUNCHER_MODEL_KINDS),
        runtime=runtime_id, saved=entry.get("runtime_session_id"), boot=boot_at,
        transferred=TRANSFERRED_SOURCE_SESSION_TAG in (entry.get("session_tags") or ()),
    )
    prompt, watch = "", ""
    if facts is not None:
        journal = facts.pop("journal")
        if journal is not None:
            facts["confirmed"] = previous_shutdown_interrupted(journal, boot_at)
        _read_login_turn(entry, runtime_id, facts)
        action, *args = _lifecycle_call(None, "session_lifecycle", action="continue", now=time.time_ns(), **facts)
        if action == "goal":
            from agent_status_publisher import codex_thread_has_active_goal

            action, *args = _lifecycle_call(
                None, "session_lifecycle", action="continue", now=time.time_ns(),
                goal=bool(codex_thread_has_active_goal(entry)), **facts,
            )
        if action == "finish":
            finish_registered_workflow(entry, args[0] / 1_000_000_000, state_root)
        elif action == "watch":
            watch = args[0]
        elif action == "claude":
            from acc_runtime_history import claude_turn_can_continue

            home = (entry.get("launch_env") or {}).get("CLAUDE_CONFIG_DIR") or ""
            if claude_turn_can_continue(runtime_id, home, facts["requested"], boot_at):
                prompt = BOOT_CONTINUATION_PROMPT
        elif action == "prompt" or (action == "journal" and previous_shutdown_interrupted(args[0], boot_at)):
            prompt = BOOT_CONTINUATION_PROMPT
    print("result=<redacted continuation>", file=sys.stderr)
    return prompt, watch


def session_restore_context(
    entry: dict[str, Any],
    runtime_session_id: str = "",
) -> tuple[str, dict[str, str]]:
    """Return the default-project restore directory and child metadata.

    Codex-style transcripts can record a task worktree as their latest cwd.
    Resuming from the primary checkout and passing it explicitly keeps an old
    task branch from becoming the next session's working root.

    Parameters: entry - saved session, runtime_session_id - optional conversation for diagnostics.
    Returns: launch directory and child environment.
    """
    print("entry=<private> runtime_session_id=<private>", file=sys.stderr)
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
    result = (restore_path, launch_env)
    print("result=<private>", file=sys.stderr)
    return result


def session_has_launch_metadata(entry: dict[str, Any]) -> bool:
    """Return whether a registry row carries enough data to recreate its tmux pane.
    Parameters: entry - saved session.
    Returns: whether a launch can be rebuilt.
    """
    print("entry=<private>", file=sys.stderr)
    result = bool(build_restore_command(entry))
    print(result, file=sys.stderr)
    return result


def session_status(entry: dict[str, Any]) -> str:
    """Return ``live``, ``reopen``, or ``gone`` for one registry row.
    Parameters: entry - saved session.
    Returns: live, reopen or gone.
    """
    print("entry=<private>", file=sys.stderr)
    tmux_name = str(entry.get("tmux_name") or "")
    if tmux_has_session(tmux_name):
        result = 'live'
        print(result, file=sys.stderr)
        return result
    if session_has_launch_metadata(entry):
        result = 'reopen'
        print(result, file=sys.stderr)
        return result
    result = 'gone'
    print(result, file=sys.stderr)
    return result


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

    Parameters: launch_env - launch settings, root - optional state directory, exclude_tmux_name - ignored session, kind - provider, window_class - caller class.
    Returns: whether a separate terminal is needed.
    """
    print(f"launch_env=<private> root={root} exclude_tmux_name={exclude_tmux_name} kind={kind} window_class={window_class}", file=sys.stderr)
    _ = (root, exclude_tmux_name)
    transfer_receiver = bool(
        str((launch_env or {}).get(ACC_TRANSFER_SOURCE_TMUX_ENV) or "").strip()
    )
    if transfer_receiver or bool(os.environ.get("TMUX")):
        result = True
        print(result, file=sys.stderr)
        return result
    linked_to_notes = bool(
        (launch_env or {}).get(KBW_NOTES_FILE_ENV)
        or (launch_env or {}).get(KBW_IN_PROGRESS_NOTE_ID_ENV)
    )
    if not linked_to_notes:
        result = True
        print(result, file=sys.stderr)
        return result
    cls = window_class if window_class is not None else current_window_wm_class()
    in_place = window_can_attach_in_place(kind, cls)
    logger.info(
        "notes-linked attach class=%s kind=%s in_place=%s",
        cls or "(none)",
        kind or "(none)",
        in_place,
    )
    result = not in_place
    print(result, file=sys.stderr)
    return result
