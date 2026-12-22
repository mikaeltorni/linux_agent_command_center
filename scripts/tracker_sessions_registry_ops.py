"""tracker_sessions.py — session registry CRUD, transfer source/receiver resolution and runtime session binding.
"""
from __future__ import annotations

import json
import os
import pickle
import re
import sqlite3
import subprocess
import sys
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call
from tracker_project_context import (
    build_window_title,
    clean_title_prompt,
    default_project_root,
    prompt_title_with_git_context,
    window_title_description,
)




@log_call(logger)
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
    """Create or replace a registry entry for a wrapped launch.

    Thin wrapper delegating to _record_session_impl.
    Parameters: kind, project_path, project_name, summary, tmux_name, session_id, launch_env, launch_command, copy_prompt, tracker_executable, runtime_session_id, pre_launch_runtime_session_id, root.
    Returns: the _record_session_impl result.
    """
    print(f"kind={kind}, project_path={project_path}, project_name={project_name}, summary={summary}, tmux_name={tmux_name}, session_id={session_id}, launch_env={launch_env}, launch_command={launch_command}, copy_prompt={copy_prompt}, tracker_executable={tracker_executable}, runtime_session_id={runtime_session_id}, pre_launch_runtime_session_id={pre_launch_runtime_session_id}, root={root}", file=sys.stderr)
    _result = _record_session_impl(kind=kind, project_path=project_path, project_name=project_name, summary=summary, tmux_name=tmux_name, session_id=session_id, launch_env=launch_env, launch_command=launch_command, copy_prompt=copy_prompt, tracker_executable=tracker_executable, runtime_session_id=runtime_session_id, pre_launch_runtime_session_id=pre_launch_runtime_session_id, root=root)
    print(_result, file=sys.stderr)
    return _result

def _record_session_impl(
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
    """Create or replace a registry entry for a wrapped launch.

    A Phrase Automation note is a single direct session identity. When a new
    wrapped launch claims that note id, older registry rows remain available as
    normal ACC history but lose the two Phrase Automation link variables. This
    prevents reboot recovery and title synchronization from targeting multiple
    tmux instances for one note.
    """
    session_id = session_id or uuid.uuid4().hex
    stamp = _iso_now()
    persisted_launch_env = dict(launch_env or {})
    session_tags = (
        [TRANSFER_SESSION_TAG]
        if str(persisted_launch_env.get(ACC_TRANSFER_SOURCE_TMUX_ENV) or "").strip()
        else []
    )
    entry = {
        "id": session_id,
        "kind": kind,
        "summary": summary,
        "project_path": project_path,
        "project_name": project_name,
        "tmux_name": tmux_name,
        "created_at": stamp,
        "last_opened_at": stamp,
        "launch_env": persisted_launch_env,
        "session_tags": session_tags,
        "launch_command": list(launch_command or []),
        "copy_prompt": str(copy_prompt or ""),
        "tracker_executable": tracker_executable,
        "runtime_session_id": str(runtime_session_id or "").strip(),
        "pre_launch_runtime_session_id": str(pre_launch_runtime_session_id or "").strip(),
    }
    displaced_session_ids: list[str] = []
    note_id = str(
        entry["launch_env"].get(KBW_IN_PROGRESS_NOTE_ID_ENV) or ""
    ).strip()
    with locked_registry(root) as data:
        if note_id:
            for existing_id, existing in data["sessions"].items():
                if existing_id == session_id or not isinstance(existing, dict):
                    continue
                existing_env = existing.get("launch_env") or {}
                if not isinstance(existing_env, dict):
                    continue
                if (
                    str(
                        existing_env.get(
                            KBW_IN_PROGRESS_NOTE_ID_ENV
                        )
                        or ""
                    ).strip()
                    != note_id
                ):
                    continue
                updated_env = dict(existing_env)
                updated_env.pop(KBW_IN_PROGRESS_NOTE_ID_ENV, None)
                updated_env.pop(KBW_NOTES_FILE_ENV, None)
                existing["launch_env"] = updated_env
                data["sessions"][existing_id] = existing
                displaced_session_ids.append(existing_id)
        attach_transfer_source(data["sessions"], entry)
        data["sessions"][session_id] = entry
    if displaced_session_ids:
        logger.info(
            "phrase automation note link reassigned note_id=%s new_session=%s old_sessions=%s",
            note_id,
            session_id,
            ",".join(sorted(displaced_session_ids)),
        )
    logger.info(
        "session recorded id=%s kind=%s tmux=%s project=%s",
        session_id,
        kind,
        tmux_name,
        project_path,
    )
    return entry


@log_call(logger)
def mark_transfer_source_session(
    tmux_name: str,
    root: Path | None = None,
) -> bool:
    """Add the reserved transfer marker to an existing source session.

    Existing and unknown tags are preserved, and repeated takeover attempts do
    not duplicate the marker. The caller invokes this only after its receiver
    tmux has been created successfully.

    Args:
        tmux_name: Exact tmux name persisted on the receiver as its source.
        root: Optional registry root for tests and isolated installations.

    Returns:
        ``True`` when the source registry row exists, otherwise ``False``.
    """
    wanted_tmux = str(tmux_name or "").strip()
    if not wanted_tmux:
        return False
    with locked_registry(root) as data:
        for session_id, entry in data["sessions"].items():
            if not isinstance(entry, dict):
                continue
            if str(entry.get("tmux_name") or "").strip() != wanted_tmux:
                continue
            raw_tags = entry.get("session_tags")
            tags = list(raw_tags) if isinstance(raw_tags, list) else []
            if TRANSFERRED_SOURCE_SESSION_TAG not in tags:
                tags.append(TRANSFERRED_SOURCE_SESSION_TAG)
                entry["session_tags"] = tags
                data["sessions"][session_id] = entry
                logger.info(
                    "transfer source tagged session=%s tmux=%s tag=%s",
                    session_id,
                    wanted_tmux,
                    TRANSFERRED_SOURCE_SESSION_TAG,
                )
            return True
    logger.warning("transfer source tag skipped; session missing tmux=%s", wanted_tmux)
    return False


@log_call(logger)
def restore_failed_transfer_source(receiver_id: str, root: Path | None = None) -> bool:
    """Return a failed receiver's note link and transfer eligibility to its source.

    The receiver remains in the registry for diagnosis, but loses its direct
    note link and authority to close the source. The source pane is untouched.
    """
    with locked_registry(root) as data:
        receiver = data["sessions"].get(receiver_id)
        if not isinstance(receiver, dict):
            return False
        receiver_env = dict(receiver.get("launch_env") or {})
        source_tmux = str(receiver_env.get(ACC_TRANSFER_SOURCE_TMUX_ENV) or "").strip()
        source = next(
            (row for row in data["sessions"].values()
             if isinstance(row, dict) and row.get("tmux_name") == source_tmux),
            None,
        )
        if not source:
            logger.warning("failed transfer source missing receiver=%s source=%s", receiver_id, source_tmux)
            return False
        source_env = dict(source.get("launch_env") or {})
        for key in (KBW_IN_PROGRESS_NOTE_ID_ENV, KBW_NOTES_FILE_ENV):
            value = receiver_env.pop(key, None)
            if value:
                source_env[key] = value
        receiver_env.pop(ACC_TRANSFER_SOURCE_TMUX_ENV, None)
        receiver["launch_env"] = receiver_env
        source["launch_env"] = source_env
        source["session_tags"] = [
            tag for tag in (source.get("session_tags") or [])
            if tag != TRANSFERRED_SOURCE_SESSION_TAG
        ]
    logger.warning("failed transfer restored source receiver=%s source=%s", receiver_id, source_tmux)
    return True


def transfer_receiver_health(receiver_id: str, root: Path | None = None, *, wait_seconds: float = 9.0) -> str:
    """Check that a new receiver attached and did not enter a usage-limit wait."""
    receiver = get_session(receiver_id, root=root)
    if not receiver:
        return "missing"
    tmux_name = str(receiver.get("tmux_name") or "")
    deadline = time.monotonic() + wait_seconds
    attached = False
    while True:
        if not tmux_has_session(tmux_name):
            return "missing"
        attached = attached or bool(_tmux_clients_for_session(tmux_name))
        try:
            pane = subprocess.run(
                ["tmux", "capture-pane", "-p", "-t", tmux_name, "-S", "-30"],
                capture_output=True, text=True, check=False, timeout=2,
            )
            if pane.returncode == 0 and "Usage limit reached" in pane.stdout:
                logger.warning("transfer receiver usage limited session=%s", receiver_id)
                return "usage_limited"
        except (OSError, subprocess.TimeoutExpired) as exc:
            logger.warning("transfer receiver pane unavailable session=%s error=%s", receiver_id, exc)
        if time.monotonic() >= deadline:
            break
        time.sleep(min(0.5, max(0, deadline - time.monotonic())))
    if not attached:
        logger.warning("transfer receiver not attached session=%s", receiver_id)
    return "ready" if attached else "detached"


@log_call(logger)
def touch_last_opened(session_id: str, root: Path | None = None) -> dict[str, Any] | None:
    """Update ``last_opened_at`` for one registry entry."""
    with locked_registry(root) as data:
        entry = data["sessions"].get(session_id)
        if not entry:
            return None
        entry["last_opened_at"] = _iso_now()
        data["sessions"][session_id] = entry
        return dict(entry)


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
    """
    path = registry_path(root)
    try:
        with path.open(encoding="utf-8") as stream:
            info = os.fstat(stream.fileno())
            generation = (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size)
            cached = _SESSION_ROWS_CACHE.get(str(path))
            if cached is not None and cached[0] == generation:
                # Unpickling gives every caller rows it may freely mutate.
                return pickle.loads(cached[1])
            data = json.load(stream)
    except FileNotFoundError:
        return []
    if not isinstance(data, dict):
        data = _empty_registry()
    rows = [normalize_session_entry(item) for item in data.get("sessions", {}).values()]
    rows.sort(key=lambda item: str(item.get("last_opened_at") or ""), reverse=True)
    _SESSION_ROWS_CACHE[str(path)] = (generation, pickle.dumps(rows, pickle.HIGHEST_PROTOCOL))
    return rows


@log_call(logger)
def get_session(session_id: str, root: Path | None = None) -> dict[str, Any] | None:
    """Return one registry entry by id."""
    with locked_registry(root) as data:
        entry = data.get("sessions", {}).get(session_id)
        return normalize_session_entry(entry) if entry else None


@log_call(logger)
def get_session_by_tmux_name(tmux_name: str, root: Path | None = None) -> dict[str, Any] | None:
    """Return the registry entry whose tmux session name matches."""
    wanted = (tmux_name or "").strip()
    if not wanted:
        return None
    for entry in list_sessions(root=root):
        if str(entry.get("tmux_name") or "") == wanted:
            return entry
    return None


@log_call(logger)
def resolve_transfer_session(
    reference: str, root: Path | None = None
) -> dict[str, Any] | None:
    """Resolve a transfer source by stable registry id or tmux session name.

    The returned copy carries ``transfer_worktree``: the live pane's linked
    worktree when detectable, otherwise the recorded project directory. The
    source session is only inspected; it remains registered and running while
    the receiving agent starts.

    Args:
        reference: ACC registry id or ``acc-*`` tmux session name.
        root: Optional registry root used by tests and alternate stores.

    Returns:
        A copied registry row with ``transfer_worktree``, or ``None`` when the
        reference is empty or unknown.
    """
    wanted = str(reference or "").strip()
    if not wanted:
        return None
    entry = get_session(wanted, root=root) or get_session_by_tmux_name(
        wanted, root=root
    )
    if entry is None:
        return None
    resolved = dict(entry)
    resolved["transfer_worktree"] = _session_worktree_path(entry)
    logger.info(
        "resolved transfer source id=%s tmux=%s worktree=%s",
        resolved.get("id"),
        resolved.get("tmux_name"),
        resolved.get("transfer_worktree"),
    )
    return resolved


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
    print(f"title={title} root={root}", file=sys.stderr)
    wanted = str(title or "").strip()
    if not wanted:
        print(None, file=sys.stderr)
        return None
    wanted_identity = re.sub(r" ·[0-9]+$", "", wanted)
    candidates = []
    for entry in list_sessions(root=root):
        summary = " ".join(str(entry.get("summary") or "(no summary)").split())
        description = _sanitize_window_title(window_title_description(summary), max_length=255)
        # Keep matching windows from the legacy 120-character publisher until
        # rescan reasserts their full title. Full title validation still follows.
        prefixes = {description, _sanitize_window_title(description, max_length=120)}
        if any(
            wanted_identity == prefix or wanted_identity.startswith(prefix + " - ")
            for prefix in prefixes
        ):
            candidates.append(entry)

    matches = []
    for entry in candidates:
        tmux_name = str(entry.get("tmux_name") or "").strip()
        # The exact session target also rules out tmux's prefix matching.
        live_title = current_tmux_window_name(f"={tmux_name}:") if tmux_name else ""
        if re.sub(r" ·[0-9]+$", "", live_title) == wanted_identity:
            matches.append(entry)
    if len(matches) > 1:
        logger.warning("focused transfer title matched multiple live sessions")
        print(None, file=sys.stderr)
        return None

    if not matches:
        for entry in candidates:
            composed = session_window_title(entry).strip()
            published_titles = {
                composed,
                _sanitize_window_title(composed),
                _sanitize_window_title(composed, max_length=200),
                _sanitize_window_title(composed, max_length=120),
            }
            if wanted_identity in {re.sub(r" ·[0-9]+$", "", value) for value in published_titles}:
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
    print(resolved, file=sys.stderr)
    return resolved


def worktree_list_text_for_entry(entry: dict[str, Any]) -> str:
    """Return the linked-worktree list for one ACC registry row.

    Args:
        entry: Session registry row with runtime id and project path.

    Returns:
        Repo/worktree rows, or ``""`` when the session has no linked worktrees.
    """
    from session_worktree import session_worktree_list_text

    session_id = str(entry.get("runtime_session_id") or "").strip()
    session_project = str(entry.get("project_path") or "").strip()
    if not session_id or not session_project:
        return ""
    env = dict(entry.get("launch_env") or {})
    return session_worktree_list_text(
        str(entry.get("kind") or "codex").strip() or "codex",
        session_id,
        session_project,
        str(env.get("CODEX_HOME") or ""),
    )


def resolve_session_by_window_title(
    title: str, root: Path | None = None
) -> dict[str, Any] | None:
    """Return the ACC session owning a focused Kitty title.

    Matches the stored summary as a title prefix. This must not call
    :func:`session_window_title`, which scans every session transcript and
    froze the §tw overlay on ``Linked worktrees…``.

    Args:
        title: Focused Kitty window title.
        root: Optional registry root used by tests.

    Returns:
        The matching registry row, or ``None``.
    """
    wanted = str(title or "").strip()
    if not wanted:
        return None
    matches: list[dict[str, Any]] = []
    for entry in list_sessions(root=root):
        summary = " ".join(str(entry.get("summary") or "").split())
        if summary and (wanted == summary or wanted.startswith(summary)):
            matches.append(entry)
    if not matches:
        return None
    if len(matches) == 1:
        return matches[0]

    def _score(entry: dict[str, Any]) -> int:
        """Rank a session by project and tmux-title matches."""
        score = 0
        project = Path(str(entry.get("project_path") or "")).name
        if project and project in wanted:
            score += 2
        tmux_name = str(entry.get("tmux_name") or "").strip()
        if tmux_name and tmux_name in wanted:
            score += 1
        return score

    return max(matches, key=_score)


def focused_kitty_window_title() -> str:
    """Return the focused Kitty OS window title, or ``""``.

    Uses ``xprop`` on the active window. Phrase's §tw path passes ``--title``
    explicitly; this is the CLI fallback when that flag is omitted.
    """
    try:
        root = subprocess.run(
            ["xprop", "-root", "_NET_ACTIVE_WINDOW"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except OSError:
        return ""
    match = re.search(r"window id # (0x[0-9a-fA-F]+)", root.stdout or "")
    if match is None or int(match.group(1), 16) == 0:
        return ""
    try:
        window = subprocess.run(
            ["xprop", "-id", match.group(1), "WM_CLASS", "_NET_WM_NAME"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except OSError:
        return ""
    class_match = re.search(r"WM_CLASS\(STRING\) = (.*)", window.stdout or "")
    classes = [
        value.lower()
        for value in re.findall(r'"([^"]*)"', class_match.group(1) if class_match else "")
    ]
    if not any("kitty" in name for name in classes):
        return ""
    title_match = re.search(
        r'_NET_WM_NAME\((?:UTF8_STRING|STRING)\) = "(.*)"',
        window.stdout or "",
    )
    if title_match is None:
        return ""
    title = title_match.group(1).encode().decode("unicode_escape", errors="ignore").strip()
    return title


def worktree_list_text_for_title(title: str, root: Path | None = None) -> str:
    """Return linked worktrees for the ACC session behind ``title``.

    Args:
        title: Focused Kitty window title.
        root: Optional registry root used by tests.

    Returns:
        Repo/worktree rows for that session only, or a short notice when none
        match or the session has no linked worktrees.
    """
    entry = resolve_session_by_window_title(title, root=root)
    if entry is None:
        return "No ACC session matches the focused window."
    try:
        body = worktree_list_text_for_entry(entry)
    except OSError as exc:
        logger.warning("focused worktree list failed title=%s: %s", title, exc)
        return "Could not list worktrees."
    return body.strip() or "No linked worktrees."


def bind_opencode_runtime_session(acc_id: str, feature_key: str, runtime_id: str) -> None:
    """Bind the OpenCode root conversation reported by its wrapped process.

    Parameters: acc_id - ACC registry row id; feature_key - tracked process launch key;
        runtime_id - OpenCode session id witnessed by the native plugin.
    Returns: None.
    """
    print(f'acc_id={acc_id} feature_key={feature_key} runtime_id={runtime_id}', file=sys.stderr)
    if acc_id and feature_key and re.fullmatch(r"ses_[a-zA-Z0-9]+", runtime_id):
        with locked_registry() as data:
            row = data["sessions"].get(acc_id)
            if (row and row.get("kind") == "opencode"
                    and (row.get("launch_env") or {}).get("ACC_FEATURE_KEY") == feature_key):
                row["runtime_session_id"] = runtime_id
                row["opencode_hook_session_id"] = runtime_id
    print(None, file=sys.stderr)


def bind_vibe_runtime_session(entry: dict[str, Any], runtime_id: str, transcript_path: Path) -> None:
    """Record the Vibe conversation and the native directory that contains its journal.

    Parameters: entry - Vibe registry row observed by the launch hook; runtime_id - native
        conversation ID; transcript_path - absolute transcript directory reported by Vibe.
    Returns: None after recording or ignoring the identity.
    """
    print(f"entry={object.__repr__(entry)} runtime_id={runtime_id} transcript_path={transcript_path}", file=sys.stderr)
    if should_accept_runtime_session_id(entry, runtime_id):
        with locked_registry() as data:
            row = data["sessions"].get(entry["id"])
            if (row and row.get("kind") == "vibe"
                    and row.get("runtime_session_id") in (None, "", runtime_id)):
                row["runtime_session_id"] = runtime_id
                row["vibe_transcript_path"] = str(transcript_path)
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
    runtime_id = str(runtime_session_id or "").strip()
    if not runtime_id:
        print(None, file=sys.stderr)
        return None
    with locked_registry(root) as data:
        entry = data.get("sessions", {}).get(acc_session_id)
        if not entry:
            print(None, file=sys.stderr)
            return None
        if entry.get("kind") == "opencode" and entry.get("opencode_hook_session_id") not in (None, runtime_id):
            print(None, file=sys.stderr)
            return None
        if (preserve_existing or entry.get("kind") == "antigravity") and entry.get("runtime_session_id") not in (None, "", runtime_id):
            print(None, file=sys.stderr)
            return None
        # Read the current claims while the same lock holds off other writers.
        if require_unclaimed and runtime_id in claimed_runtime_session_ids(
            str(entry.get("project_path") or ""), str(entry.get("kind") or ""),
            exclude_session_id=acc_session_id, root=root,
        ):
            logger.info("session restore could not claim runtime id=%s acc=%s", runtime_id, acc_session_id)
            print(None, file=sys.stderr)
            return None
        if str(entry.get("runtime_session_id") or "").strip() == runtime_id:
            result = dict(entry)
            print(object.__repr__(result), file=sys.stderr)
            return result
        entry["runtime_session_id"] = runtime_id
        data["sessions"][acc_session_id] = entry
        logger.info(
            "runtime session id recorded acc=%s runtime=%s",
            acc_session_id,
            runtime_id,
        )
        result = dict(entry)
        print(object.__repr__(result), file=sys.stderr)
        return result


@log_call(logger)
def update_runtime_session_id_by_tmux(
    tmux_name: str,
    runtime_session_id: str,
    root: Path | None = None,
) -> dict[str, Any] | None:
    """Persist the upstream runtime session id keyed by tmux session name."""
    entry = get_session_by_tmux_name(tmux_name, root=root)
    if not entry:
        return None
    return update_runtime_session_id(str(entry.get("id") or ""), runtime_session_id, root=root)


def _require_retarget_rollout(entry: dict, destination_home: Path) -> tuple[str, Path, Path]:
    """Validate the exact conversation and its destination before account changes.
    Parameters: entry - current registry row; destination_home - selected account home.
    Returns: runtime id, existing rollout and accepted destination rollout path.
    """
    print(f"entry={entry} destination_home={destination_home}", file=sys.stderr)
    if entry.get("kind") != "codex":
        raise ValueError("account retargeting requires a native Codex session")
    env = entry.get("launch_env") or {}
    runtime_id = str(entry.get("runtime_session_id") or assigned_runtime_session_id(entry) or "")
    if not runtime_id or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-" for c in runtime_id):
        raise ValueError("no recorded Codex conversation to preserve; wait until its session id is available")
    source_root = Path(env.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
    from session_worktree import _session_files

    rollouts = _session_files(runtime_id, str(source_root.parent))
    if not rollouts:
        raise ValueError(f"conversation {runtime_id} is missing from the current Codex home")
    source = rollouts[0]
    destination = destination_home / "sessions" / source.relative_to(source_root)
    if (destination.exists() or destination.is_symlink()) and not (
        destination.exists() and destination.samefile(source)
    ):
        raise ValueError(f"destination already has a separate copy of conversation {runtime_id}")
    result = runtime_id, source, destination
    print(result, file=sys.stderr)
    return result


def _require_goal_schema(source: sqlite3.Connection, target: sqlite3.Connection) -> None:
    """Require matching native goal tables before changing destination records.
    Parameters: source - read-only source snapshot; target - destination transaction.
    Returns: None.
    """
    print(f"source={source} target={target}", file=sys.stderr)
    for table in ("_sqlx_migrations", "thread_goals", "thread_goal_continuation_deferrals"):
        source_columns = source.execute(f'PRAGMA table_info("{table}")').fetchall()
        target_columns = target.execute(f'PRAGMA table_info("{table}")').fetchall()
        if source_columns != target_columns or (table == "thread_goals" and not source_columns):
            raise ValueError("incompatible native Codex goal databases; update both accounts before switching")
    print(None, file=sys.stderr)


def _copy_codex_thread_goal(source_home: Path, destination_home: Path, runtime_id: str) -> None:
    """Copy one conversation's native goal and deferral using SQLite transactions.

    Read committed WAL state and retain native migration metadata for a new store.
    The current source owns absence as well as status, so return switches cannot
    resurrect stale or deleted goals. Other conversations and credentials stay local.
    Parameters: source_home - current Codex home; destination_home - selected home;
        runtime_id - exact native conversation id.
    Returns: None.
    """
    print(f"source_home={source_home} destination_home={destination_home} runtime_id={runtime_id}", file=sys.stderr)
    source_path = source_home / "goals_1.sqlite"
    target_path = destination_home / "goals_1.sqlite"
    if source_home.resolve() == destination_home.resolve():
        print(None, file=sys.stderr)
        return
    try:
        # No source store means no native goal. Avoid creating an empty store;
        # remove an older destination goal if this thread once had one there.
        if not source_path.exists():
            if target_path.exists():
                with closing(sqlite3.connect(target_path)) as target, target:
                    target.execute("DELETE FROM thread_goal_continuation_deferrals WHERE thread_id=?", (runtime_id,))
                    target.execute("DELETE FROM thread_goals WHERE thread_id=?", (runtime_id,))
            print(None, file=sys.stderr)
            return
        with closing(sqlite3.connect(source_path.resolve().as_uri() + "?mode=ro", uri=True)) as source:
            source.execute("BEGIN")
            goal = source.execute("SELECT * FROM thread_goals WHERE thread_id=?", (runtime_id,)).fetchone()
            if goal is None and not target_path.exists():
                print(None, file=sys.stderr)
                return
            fresh = not target_path.exists()
            with closing(sqlite3.connect(target_path)) as target, target:
                target.execute("PRAGMA foreign_keys=ON")
                target.execute("BEGIN IMMEDIATE")
                if fresh:
                    for (ddl,) in source.execute(
                        "SELECT sql FROM sqlite_master WHERE type='table' AND name IN "
                        "('_sqlx_migrations', 'thread_goals', 'thread_goal_continuation_deferrals')"
                    ):
                        target.execute(ddl)
                    if source.execute("SELECT 1 FROM sqlite_master WHERE name='_sqlx_migrations'").fetchone():
                        for migration in source.execute("SELECT * FROM _sqlx_migrations"):
                            target.execute("INSERT INTO _sqlx_migrations VALUES (?, ?, ?, ?, ?, ?)", migration)
                _require_goal_schema(source, target)
                deferrals = bool(source.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='thread_goal_continuation_deferrals'"
                ).fetchone())
                if deferrals:
                    target.execute("DELETE FROM thread_goal_continuation_deferrals WHERE thread_id=?", (runtime_id,))
                target.execute("DELETE FROM thread_goals WHERE thread_id=?", (runtime_id,))
                if goal is not None:
                    placeholders = ", ".join("?" for _ in goal)
                    target.execute(f"INSERT INTO thread_goals VALUES ({placeholders})", goal)
                    if deferrals:
                        for row in source.execute("SELECT * FROM thread_goal_continuation_deferrals WHERE thread_id=?", (runtime_id,)):
                            target.execute("INSERT INTO thread_goal_continuation_deferrals VALUES (?)", row)
    except sqlite3.Error as exc:
        raise ValueError(f"could not preserve native Codex goal: {exc}") from exc
    print(None, file=sys.stderr)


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
    wanted = str(session_id or "").strip()
    dest = str(home or "").strip()
    if not wanted or not dest:
        print(None, file=sys.stderr)
        return None
    with locked_registry(root) as data:
        entry = data.get("sessions", {}).get(wanted)
        if not entry or not isinstance(entry, dict):
            print(None, file=sys.stderr)
            return None
        env = dict(entry.get("launch_env") or {})
        source_home = Path(env.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
        destination_home = Path(dest)
        startup = expected_runtime_id is not None
        if startup and entry.get("kind") != "codex":
            print(None, file=sys.stderr)
            return None
        changing_account = source_home.resolve() != destination_home.resolve()
        if not startup or changing_account:
            if startup and (not expected_runtime_id or entry.get("runtime_session_id") != expected_runtime_id):
                raise ValueError("no exact recorded Codex conversation to preserve")
            runtime_id, source, destination = _require_retarget_rollout(entry, destination_home)
            if not (destination.exists() and destination.samefile(source)):
                destination.parent.mkdir(parents=True, exist_ok=True)
                # A hard link stays discoverable and shares appended history across logins.
                os.link(source.resolve(), destination)
            _copy_codex_thread_goal(source_home, destination_home, runtime_id)
            entry["runtime_session_id"] = runtime_id
        # Taskbar schedules belong to the source account. Carrying these
        # fields into a new account would change its published arrow.
        if changing_account:
            from codex_failover import ACCOUNT_ROUTE_FIELDS

            for field in ACCOUNT_ROUTE_FIELDS:
                entry.pop(field, None)
        env["CODEX_HOME"] = dest
        env["ACC_CODEX_INSTANCE"] = str(instance_id)
        entry["launch_env"] = env
        data["sessions"][wanted] = entry
        result = dict(entry)
        print(object.__repr__(result), file=sys.stderr)
        return result
