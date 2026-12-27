"""tracker_sessions.py — session registry CRUD, transfer source/receiver resolution and runtime session binding.
"""
from __future__ import annotations

import json
import os
import pickle
import re
import subprocess
import sys
import time
import uuid
import unicodedata
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import acc_native
from acc_native import call as _title_call
from acc_logging_utils import get_logger, log_call
from tracker_project_context import (
    build_window_title,
    clean_title_prompt,
    default_project_root,
    prompt_title_with_git_context,
    window_title_description,
)




def record_session(
    *,
    kind: str,
    project_path: str,
    project_name: str,
    summary: str,
    tmux_name: str,
    session_id: str | None = None,
    launch_env: dict[str, str] | None = None,
    launch_command: list[str] | None = None,
    copy_prompt: str = "",
    tracker_executable: str = "",
    runtime_session_id: str = "",
    pre_launch_runtime_session_id: str = "",
    root: Path | None = None,
) -> dict[str, Any]:
    """Create or replace the registry row of a wrapped launch.

    Parameters: kind - harness; project_path, project_name - launch project; summary - title;
        tmux_name - tmux session; session_id - ACC ID, or None for a new one; launch_env,
        launch_command - how to start it again; copy_prompt - original prompt; tracker_executable -
        tracker path; runtime_session_id, pre_launch_runtime_session_id - native conversation IDs;
        root - tracker state directory.
    Returns: the saved row. A linked note moves here from any older session.
    """
    print(f"kind={kind} project_path={project_path} project_name={project_name} summary=<redacted> "
          f"tmux_name={tmux_name} session_id={session_id} launch_env=<redacted> launch_command=<redacted> "
          f"copy_prompt=<redacted> tracker_executable={tracker_executable} runtime_session_id={runtime_session_id} "
          f"pre_launch_runtime_session_id={pre_launch_runtime_session_id} root={root}", file=sys.stderr)
    saved = acc_native.call(logger, "sessions", action="record", root=str(root or state_dir()), entry={
        "id": session_id or "", "kind": kind, "summary": summary, "project_path": project_path,
        "project_name": project_name, "tmux_name": tmux_name, "launch_env": dict(launch_env or {}),
        "launch_command": list(launch_command or []), "copy_prompt": str(copy_prompt or ""),
        "tracker_executable": tracker_executable,
        "runtime_session_id": str(runtime_session_id or ""),
        "pre_launch_runtime_session_id": str(pre_launch_runtime_session_id or ""),
    })
    entry = saved["entry"]
    if saved["displaced"]:
        logger.info("phrase automation note link moved new_session=%s old_sessions=%s",
                    entry["id"], ",".join(saved["displaced"]))
    logger.info("session recorded id=%s kind=%s tmux=%s project=%s", entry["id"], kind, tmux_name, project_path)
    print(f"result=<row id={entry['id']}>", file=sys.stderr)
    return entry

def mark_transfer_source_session(tmux_name: str, root: Path | None = None) -> bool:
    """Tag the source of a transfer after its receiver has started.

    Parameters: tmux_name - exact tmux name of the source; root - tracker state directory.
    Returns: whether the source row exists.
    """
    print(f"tmux_name={tmux_name} root={root}", file=sys.stderr)
    marked = acc_native.call(logger, "sessions", action="mark_source", root=str(root or state_dir()),
                             tmux=str(tmux_name or "").strip())
    logger.info("transfer source tag tmux=%s found=%s", tmux_name, marked)
    print(marked, file=sys.stderr)
    return marked


def restore_failed_transfer_source(receiver_id: str, root: Path | None = None) -> bool:
    """Give the note link and transfer eligibility of a failed receiver back to its source.

    Parameters: receiver_id - receiver session ID; root - tracker state directory.
    Returns: whether the source was found and restored.
    """
    print(f"receiver_id={receiver_id} root={root}", file=sys.stderr)
    restored = acc_native.call(logger, "sessions", action="restore_source",
                               root=str(root or state_dir()), receiver=receiver_id)
    logger.warning("failed transfer receiver=%s source_restored=%s", receiver_id, restored)
    print(restored, file=sys.stderr)
    return restored


def transfer_receiver_health(receiver_id: str, root: Path | None = None, *, wait_seconds: float = 9.0) -> str:
    """Check that a new receiver attached and did not enter a usage-limit wait.
    Parameters: receiver_id - receiver registry ID, root - optional registry directory, wait_seconds - attachment timeout
    Returns: missing, usage_limited, ready or detached.
    """
    print(f"receiver_id={receiver_id} root={root} wait_seconds={wait_seconds}", file=sys.stderr)
    receiver = get_session(receiver_id, root=root)
    if not receiver:
        result = "missing"
        print(result, file=sys.stderr)
        return result
    tmux_name = str(receiver.get("tmux_name") or "")
    deadline = time.monotonic() + wait_seconds
    attached = False
    while True:
        if not tmux_has_session(tmux_name):
            result = "missing"
            print(result, file=sys.stderr)
            return result
        attached = attached or bool(_tmux_clients_for_session(tmux_name))
        try:
            pane = subprocess.run(
                ["tmux", "capture-pane", "-p", "-t", tmux_name, "-S", "-30"],
                capture_output=True, text=True, check=False, timeout=2,
            )
            if pane.returncode == 0 and "Usage limit reached" in pane.stdout:
                logger.warning("transfer receiver usage limited session=%s", receiver_id)
                result = "usage_limited"
                print(result, file=sys.stderr)
                return result
        except (OSError, subprocess.TimeoutExpired) as exc:
            logger.warning("transfer receiver pane unavailable session=%s error=%s", receiver_id, exc)
        if time.monotonic() >= deadline:
            break
        time.sleep(min(0.5, max(0, deadline - time.monotonic())))
    if not attached:
        logger.warning("transfer receiver not attached session=%s", receiver_id)
    result = "ready" if attached else "detached"
    print(result, file=sys.stderr)
    return result


def touch_last_opened(session_id: str, root: Path | None = None) -> dict[str, Any] | None:
    """Set the last-opened time of one session to now.

    Parameters: session_id - ACC session ID; root - tracker state directory.
    Returns: the changed row, or None when absent.
    """
    print(f"session_id={session_id} root={root}", file=sys.stderr)
    entry = acc_native.call(logger, "sessions", action="touch", root=str(root or state_dir()), id=session_id)
    print(f"found={entry is not None}", file=sys.stderr)
    return entry


# Registry path -> (file generation, pickled normalized rows), private to this process.
_SESSION_ROWS_CACHE: dict[str, tuple[tuple[int, ...], bytes]] = {}


@log_call(logger)
def list_sessions(root: Path | None = None) -> list[dict[str, Any]]:
    """Read registry entries sorted by ``last_opened_at`` descending.

    Writers replace the JSON atomically, so readers see a complete generation
    without taking the write lock. Status polling must not wait on a launcher
    holding that lock or rewrite thousands of unchanged bookmarks every tick.
    Missing registries are empty; other read failures propagate to the caller.
    An unchanged generation is served from memory, since normalizing thousands
    of rows several times per second starves the taskbar publisher.

    Parameters: root - optional state directory.
    Returns: independent registry rows in descending activity order.
    """
    print(f"root={root}", file=sys.stderr)
    root = root or state_dir()
    path = registry_path(root)
    try:
        with path.open(encoding="utf-8") as stream:
            info = os.fstat(stream.fileno())
            generation = (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size)
            cached = _SESSION_ROWS_CACHE.get(str(path))
            if cached is not None and cached[0] == generation:
                # Unpickling gives every caller rows it may freely mutate.
                result = pickle.loads(cached[1])
                print("result=<redacted sessions>", file=sys.stderr)
                return result
            rows = acc_native.call(None, "sessions", action="list", root=str(root))
            # The native reader opens the path itself. Cache only if it still
            # names the generation held open across the native call.
            if os.path.samestat(info, path.stat()):
                _SESSION_ROWS_CACHE[str(path)] = (generation, pickle.dumps(rows, pickle.HIGHEST_PROTOCOL))
    except FileNotFoundError:
        print([], file=sys.stderr)
        return []
    print("rows=<redacted sessions>", file=sys.stderr)
    return rows


def get_session(session_id: str, root: Path | None = None) -> dict[str, Any] | None:
    """Read one registry row without locking or rewriting the registry.

    Parameters: session_id - ACC session ID; root - tracker state directory.
    Returns: the row with current variable names, or None when absent.
    """
    print(f"session_id={session_id} root={root}", file=sys.stderr)
    entry = acc_native.call(logger, "sessions", action="get", root=str(root or state_dir()),
                            id=str(session_id or ""))
    print(f"found={entry is not None}", file=sys.stderr)
    return entry


@log_call(logger)
def get_session_by_tmux_name(tmux_name: str, root: Path | None = None) -> dict[str, Any] | None:
    """Return the registry entry whose tmux session name matches.
    Parameters: tmux_name - exact tmux name, root - optional registry directory
    Returns: matching row or None.
    """
    print(f"tmux_name={tmux_name} root={root}", file=sys.stderr)
    wanted = (tmux_name or "").strip()
    if not wanted:
        result = None
        print(result, file=sys.stderr)
        return result
    for entry in list_sessions(root=root):
        if str(entry.get("tmux_name") or "") == wanted:
            result = entry
            print("result=<redacted>", file=sys.stderr)
            return result
    result = None
    print(result, file=sys.stderr)
    return result


@log_call(logger)
def resolve_transfer_session(
    reference: str, root: Path | None = None
) -> dict[str, Any] | None:
    """Resolve a transfer source by stable registry id or tmux session name.
    Parameters: reference - registry ID or tmux name, root - optional registry directory
    Returns: copied row with transfer_worktree or None.
    """
    print(f"reference={reference} root={root}", file=sys.stderr)
    wanted = str(reference or "").strip()
    if not wanted:
        result = None
        print(result, file=sys.stderr)
        return result
    entry = get_session(wanted, root=root) or get_session_by_tmux_name(
        wanted, root=root
    )
    if entry is None:
        result = None
        print(result, file=sys.stderr)
        return result
    resolved = dict(entry)
    resolved["transfer_worktree"] = _session_worktree_path(entry)
    logger.info(
        "resolved transfer source id=%s tmux=%s worktree=%s",
        resolved.get("id"),
        resolved.get("tmux_name"),
        resolved.get("transfer_worktree"),
    )
    result = resolved
    print("result=<redacted>", file=sys.stderr)
    return result


@log_call(logger)
def resolve_transfer_session_by_window_title(
    title: str, root: Path | None = None
) -> dict[str, Any] | None:
    """Resolve a focused Kitty title to its registered transfer source.

    Match the title published to the live tmux window first. The desktop can
    still show that title when newer transcript activity changes the inferred
    worktree. Compare the reconstructed title for sessions without a live
    match. The changing `` ·N`` worktree-count badge is decoration.

    Parameters: title - focused Kitty window title reported by Phrase Automation;
        root - optional registry root used by tests and alternate stores.
    Returns: resolved transfer metadata, or None for ambiguous live titles or
        titles that cannot be found.
    """
    print(f"title=<redacted> root={root}", file=sys.stderr)
    wanted = str(title or "").strip()
    if not wanted:
        print(None, file=sys.stderr)
        return None
    rows = list_sessions(root=root)
    indices = _title_call(
        None, "session_title", action="candidates", title=wanted,
        summaries=[str(entry.get("summary") or "(no summary)") for entry in rows],
        version=unicodedata.unidata_version,
    )
    candidates = [rows[index] for index in indices]
    names = []
    for entry in candidates:
        tmux_name = str(entry.get("tmux_name") or "").strip()
        # Exact targets also rule out tmux prefix matching.
        names.append(current_tmux_window_name(f"={tmux_name}:") if tmux_name else "")
    live = _title_call(None, "session_title", action="live", title=wanted, names=names)
    matches = [candidates[index] for index in live]
    if len(matches) > 1:
        logger.warning("focused transfer title matched multiple live sessions")
        print(None, file=sys.stderr)
        return None

    if not matches:
        for entry in candidates:
            composed = session_window_title(entry).strip()
            if _title_call(
                None, "session_title", action="published", title=wanted,
                composed=composed, version=unicodedata.unidata_version,
            ):
                matches.append(entry)
                break

    if not matches:
        logger.warning("focused transfer title did not match a registered session")
        print(None, file=sys.stderr)
        return None
    entry = matches[0]
    resolved = dict(entry)
    resolved["transfer_worktree"] = _session_worktree_path(entry)
    logger.info(
        "resolved focused transfer source id=%s tmux=%s",
        resolved.get("id"),
        resolved.get("tmux_name"),
    )
    print("resolved=<redacted session>", file=sys.stderr)
    return resolved


def worktree_list_text_for_entry(entry: dict[str, Any]) -> str:
    """Return the linked-worktree list for one ACC registry row.
    Parameters: entry - registry row
    Returns: worktree rows or empty text.
    """
    print(f"entry=<redacted>", file=sys.stderr)
    from session_worktree import session_worktree_list_text

    session_id = str(entry.get("runtime_session_id") or "").strip()
    session_project = str(entry.get("project_path") or "").strip()
    if not session_id or not session_project:
        result = ""
        print(result, file=sys.stderr)
        return result
    env = dict(entry.get("launch_env") or {})
    result = session_worktree_list_text(
        str(entry.get("kind") or "codex").strip() or "codex",
        session_id,
        session_project,
        str(env.get("CODEX_HOME") or ""),
    )
    print("result=<redacted>", file=sys.stderr)
    return result


def resolve_session_by_window_title(
    title: str, root: Path | None = None
) -> dict[str, Any] | None:
    """Return the ACC session owning a focused Kitty title.

    Matches the stored summary as a title prefix. This must not call
    :func:`session_window_title`, which scans every session transcript and
    froze the §tw overlay on ``Linked worktrees…``.

    Parameters: title - focused Kitty window title; root - optional registry root.
    Returns: the matching registry row or None.
    """
    print(f"title=<redacted> root={root}", file=sys.stderr)
    wanted = str(title or "").strip()
    if not wanted:
        print(None, file=sys.stderr)
        return None
    rows = list_sessions(root=root)
    index = _title_call(
        None, "session_title", action="ranked", title=wanted,
        rows=[(str(entry.get("summary") or ""), str(entry.get("project_path") or ""),
               str(entry.get("tmux_name") or "")) for entry in rows],
    )
    result = rows[index] if index is not None else None
    print("result=<redacted session>" if result is not None else None, file=sys.stderr)
    return result


def focused_kitty_window_title() -> str:
    """Return the focused Kitty OS window title, or ``""``.
    Parameters: none
    Returns: Kitty title or empty text.
    """
    print(f"parameters=none", file=sys.stderr)
    try:
        root = subprocess.run(
            ["xprop", "-root", "_NET_ACTIVE_WINDOW"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except OSError:
        result = ""
        print(result, file=sys.stderr)
        return result
    match = re.search(r"window id # (0x[0-9a-fA-F]+)", root.stdout or "")
    if match is None or int(match.group(1), 16) == 0:
        result = ""
        print(result, file=sys.stderr)
        return result
    try:
        window = subprocess.run(
            ["xprop", "-id", match.group(1), "WM_CLASS", "_NET_WM_NAME"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except OSError:
        result = ""
        print(result, file=sys.stderr)
        return result
    class_match = re.search(r"WM_CLASS\(STRING\) = (.*)", window.stdout or "")
    classes = [
        value.lower()
        for value in re.findall(r'"([^"]*)"', class_match.group(1) if class_match else "")
    ]
    if not any("kitty" in name for name in classes):
        result = ""
        print(result, file=sys.stderr)
        return result
    title_match = re.search(
        r'_NET_WM_NAME\((?:UTF8_STRING|STRING)\) = "(.*)"',
        window.stdout or "",
    )
    if title_match is None:
        result = ""
        print(result, file=sys.stderr)
        return result
    title = title_match.group(1).encode().decode("unicode_escape", errors="ignore").strip()
    result = title
    print("result=<redacted>", file=sys.stderr)
    return result


def worktree_list_text_for_title(title: str, root: Path | None = None) -> str:
    """Return linked worktrees for the ACC session behind ``title``.
    Parameters: title - focused window title, root - optional registry directory
    Returns: worktree rows or status notice.
    """
    print(f"title=<redacted> root={root}", file=sys.stderr)
    entry = resolve_session_by_window_title(title, root=root)
    if entry is None:
        result = "No ACC session matches the focused window."
        print(result, file=sys.stderr)
        return result
    try:
        body = worktree_list_text_for_entry(entry)
    except OSError as exc:
        logger.warning("focused worktree list failed title=<redacted>: %s", type(exc).__name__)
        result = "Could not list worktrees."
        print(result, file=sys.stderr)
        return result
    result = body.strip() or "No linked worktrees."
    print("result=<redacted>", file=sys.stderr)
    return result


def bind_opencode_runtime_session(acc_id: str, feature_key: str, runtime_id: str) -> None:
    """Bind the OpenCode root conversation reported by its wrapped process.

    Parameters: acc_id - ACC registry row id; feature_key - tracked process launch key;
        runtime_id - OpenCode session id witnessed by the native plugin.
    Returns: None.
    """
    print(f"acc_id={acc_id} feature_key=<redacted> runtime_id=<redacted>", file=sys.stderr)
    acc_native.call(
        logger, "sessions", action="hook", root=str(state_dir()),
        id=acc_id or "", feature=feature_key or "", runtime=runtime_id,
    )
    print(None, file=sys.stderr)


def recover_vibe_resumed_turn(entry: dict, runtime_id: str, transcript: Path, root: Path) -> str:
    """Reconcile the workflow with the exact turn Vibe carried across reboot.

    Parameters: entry - saved ACC session; runtime_id - conversation reported by Vibe;
        transcript - native conversation directory; root - tracker state directory.
    Returns: the open resumed turn ID, or an empty string after a finish or no match.
    """
    print(f"entry={object.__repr__(entry)} runtime_id={runtime_id} transcript={transcript} root={root}", file=sys.stderr)
    from agent_workflow_status import (
        finish_registered_workflow,
        read_workflow_completion,
        read_workflow_request,
        reopen_vibe_workflow,
        workflow_ended_during_shutdown,
        workflow_request_source,
    )
    from session_worktree import vibe_turn_recovery_state

    plan = workflow_request_source(entry)
    if (plan is None or entry.get("runtime_session_id") != runtime_id
            or not transcript.is_absolute() or transcript.name != runtime_id):
        print("", file=sys.stderr)
        return ""
    request = read_workflow_request(plan)
    turn_id = request.get("turn_id")
    requested_at = request.get("requested_at_ns", 0)
    boot_at = time.time_ns() - time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    if not turn_id or not 0 < requested_at < boot_at:
        print("", file=sys.stderr)
        return ""
    try:
        receipt = transcript / "recovery-attempts.json"
        attempt = json.loads(receipt.read_bytes()) if receipt.stat().st_mtime_ns >= boot_at else None
        attempted = isinstance(attempt, dict) and attempt.get("turnId") == turn_id
    except (OSError, ValueError):
        attempted = False
    completion = read_workflow_completion(plan)
    has_saved_end = completion.get("requested_at_ns") == requested_at
    if not attempted or (has_saved_end and not workflow_ended_during_shutdown(completion, requested_at, boot_at)):
        print("", file=sys.stderr)
        return ""
    state, completed_ns = vibe_turn_recovery_state(
        runtime_id, turn_id, "", boot_ns=boot_at, transcript_path=str(transcript),
    )
    if state == "complete" and boot_at <= completed_ns <= time.time_ns():
        finish_registered_workflow(entry, completed_ns / 1_000_000_000, root)
    elif state == "open":
        if not has_saved_end or reopen_vibe_workflow(entry, requested_at, turn_id, completion, root):
            print(turn_id, file=sys.stderr)
            return turn_id
    print("", file=sys.stderr)
    return ""


@log_call(logger)
def update_runtime_session_id(
    acc_session_id: str,
    runtime_session_id: str,
    root: Path | None = None,
    *,
    require_unclaimed: bool = False,
    preserve_existing: bool = False,
) -> dict[str, Any] | None:
    """Persist the upstream agent runtime session ID for one registry row.

    Parameters: acc_session_id - registry row ID; runtime_session_id - native
        conversation ID; root - optional ACC state root; require_unclaimed -
        reject IDs already owned by another same-kind bookmark in this project;
        preserve_existing - reject a different ID if already bound.
    Returns: the updated registry row, or None when the update is rejected. An Antigravity
        bookmark keeps its first bound conversation.
    """
    print(f"acc_session_id={acc_session_id} runtime_session_id={runtime_session_id} root={root} "
          f"require_unclaimed={require_unclaimed} preserve_existing={preserve_existing}", file=sys.stderr)
    result = acc_native.call(logger, "sessions", action="bind", root=str(root or state_dir()), binding={
        "id": acc_session_id, "runtime_id": str(runtime_session_id or ""),
        "require_unclaimed": require_unclaimed, "preserve_existing": preserve_existing,
    })
    logger.info("runtime session id acc=%s runtime=%s saved=%s", acc_session_id, runtime_session_id, result is not None)
    print(object.__repr__(result), file=sys.stderr)
    return result


def patch_sessions(patches: list[dict[str, Any]], root: Path | None = None) -> list[dict[str, Any]]:
    """Set fields of rows that still match what the caller read.

    Parameters: patches - row id, fields to set, optional expected values and launch variables, and an optional
        newest field that must not already be later; root - tracker state directory.
    Returns: the matching rows after the change.
    """
    print(f"patches={len(patches)} root={root}", file=sys.stderr)
    result = acc_native.call(logger, "sessions", action="patch", root=str(root or state_dir()), patches=patches)
    print(f"result={len(result)}", file=sys.stderr)
    return result


def update_session_codex_home(
    session_id: str,
    *,
    home: str,
    instance_id: int,
    root: Path | None = None,
    expected_runtime_id: str | None = None,
) -> dict[str, Any] | None:
    """Point one wrapped session at another ChatGPT login.

    Link the current rollout and copy its native goal before changing metadata.
    Sharing the rollout preserves appended history on return switches. Missing
    or conflicting transcripts and incompatible goal stores reject the switch
    before interrupting the pane. Boot recovery can also pin an account whose
    home already matches without moving the rollout. Credentials remain isolated.
    Parameters: session_id - ACC registry id; home - destination CODEX_HOME;
        instance_id - chosen account number; root - optional tracker state root;
        expected_runtime_id - exact ID required for a startup switch, or empty when unresolved.
    Returns: the updated registry row, or None for missing or changed session metadata.
    """
    print(f"session_id={session_id} home={home} instance_id={instance_id} root={root} "
          f"expected_runtime_id={expected_runtime_id}", file=sys.stderr)
    from codex_failover import ACCOUNT_ROUTE_FIELDS

    try:
        result = acc_native.call(
            logger, "sessions", action="retarget", root=str(root or state_dir()),
            id=str(session_id or ""), home=str(home or ""), instance=str(instance_id),
            expected=expected_runtime_id, route_fields=ACCOUNT_ROUTE_FIELDS,
        )
    except RuntimeError as exc:
        raise ValueError(str(exc).removeprefix("native sessions failed: ")) from exc
    print("result=<redacted session>" if result is not None else None, file=sys.stderr)
    return result
