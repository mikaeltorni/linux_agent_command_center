"""tracker_sessions.py — session listing/pruning, row formatting, transfer session close and current-session helpers.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call




@log_call(logger)
def current_tmux_session_name() -> str:
    """Return the active tmux session name when running inside tmux."""
    if not os.environ.get("TMUX") or not shutil.which("tmux"):
        return ""
    try:
        result = subprocess.run(
            ["tmux", "display-message", "-p", "#{session_name}"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        logger.warning("tmux display-message failed: %s", exc)
        return ""
    if result.returncode != 0:
        return ""
    return (result.stdout or "").strip()


@log_call(logger)
def resolve_current_session_entry(root: Path | None = None) -> dict[str, Any] | None:
    """Return the registry row for the caller's current tmux session, if any."""
    tmux_name = current_tmux_session_name()
    if not tmux_name:
        return None
    return get_session_by_tmux_name(tmux_name, root=root)


@log_call(logger)
def kill_tmux_session(name: str) -> None:
    """Kill one tmux session by name."""
    if not name or not shutil.which("tmux"):
        return
    try:
        subprocess.run(
            ["tmux", "kill-session", "-t", name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except OSError as exc:
        logger.warning("tmux kill-session failed name=%s: %s", name, exc)


@log_call(logger)
def delete_session(session_id: str, root: Path | None = None) -> bool:
    """Remove one registry row without touching its tmux pane."""
    with locked_registry(root) as data:
        if session_id not in data.get("sessions", {}):
            return False
        remove_session_row(data["sessions"], session_id)
        return True


@log_call(logger)
def close_transfer_source(
    root: Path | None = None,
    *,
    before_close: Callable[[dict[str, Any], bool], bool] | None = None,
) -> tuple[bool, str]:
    """Close the source authorized by the caller's transfer metadata.

    The command intentionally accepts no target argument. It resolves the
    current ACC tmux session, reads the source tmux name stored on that
    receiver at launch, refuses self-closure, then kills and unregisters only
    the matching source row.

    Args:
        root: Optional registry root used by tests and isolated installations.
        before_close: Optional tracker callback to mark the source's process
            exit as a transfer handoff. Called with ``True`` before killing
            the source and ``False`` to undo the mark if the kill fails.

    Returns:
        ``(True, "closed")`` on success, otherwise ``(False, reason)``.
    """
    current = resolve_current_session_entry(root=root)
    if current is None:
        return False, "current_session_not_registered"
    current_tmux = str(current.get("tmux_name") or "").strip()
    launch_env = current.get("launch_env") or {}
    if not isinstance(launch_env, dict):
        return False, "not_a_transfer_receiver"
    source_tmux = str(launch_env.get(ACC_TRANSFER_SOURCE_TMUX_ENV) or "").strip()
    if not source_tmux:
        return False, "not_a_transfer_receiver"
    if source_tmux == current_tmux:
        return False, "refusing_to_close_current_session"
    source = get_session_by_tmux_name(source_tmux, root=root)
    if source is None:
        return False, "source_session_not_registered"
    if tmux_has_session(source_tmux):
        if before_close is not None and not before_close(source, True):
            logger.warning("transfer source close refused; finish suppression failed tmux=%s", source_tmux)
            return False, "source_finish_suppression_failed"
        kill_tmux_session(source_tmux)
        if tmux_has_session(source_tmux):
            if before_close is not None:
                before_close(source, False)
            logger.warning("transfer source remained live tmux=%s", source_tmux)
            return False, "source_session_close_failed"
    delete_session(str(source.get("id") or ""), root=root)
    logger.info(
        "transfer source closed receiver=%s source=%s",
        str(current.get("id") or current_tmux),
        str(source.get("id") or source_tmux),
    )
    return True, "closed"


@log_call(logger)
def prune_sessions(
    *,
    keep_tmux_name: str | None = None,
    keep_acc_id: str | None = None,
    root: Path | None = None,
) -> list[str]:
    """Kill and unregister every wrapped session except the kept one."""
    keep_id = (keep_acc_id or "").strip()
    keep_tmux = (keep_tmux_name or "").strip()
    if not keep_id and not keep_tmux:
        current = resolve_current_session_entry(root=root)
        if current:
            keep_id = str(current.get("id") or "")
            keep_tmux = str(current.get("tmux_name") or "")
    if not keep_id and not keep_tmux:
        logger.warning("prune aborted: no current wrapped acc tmux session identified")
        raise PruneNoCurrentSession("no current wrapped acc tmux session to keep")
    with locked_registry(root) as data:
        keep_found = any(
            acc_id == keep_id or str(entry.get("tmux_name") or "") == keep_tmux
            for acc_id, entry in data.get("sessions", {}).items()
        )
    if not keep_found:
        logger.warning("prune aborted: keep target missing from registry keep=%s", keep_id or keep_tmux)
        raise PruneNoCurrentSession("keep target not found in session registry")
    pruned: list[str] = []
    with locked_registry(root) as data:
        for acc_id, entry in list(data.get("sessions", {}).items()):
            tmux_name = str(entry.get("tmux_name") or "")
            if acc_id == keep_id or (keep_tmux and tmux_name == keep_tmux):
                continue
            if tmux_name:
                kill_tmux_session(tmux_name)
            remove_session_row(data["sessions"], acc_id)
            pruned.append(acc_id)
    logger.info(
        "sessions pruned count=%s kept=%s",
        len(pruned),
        keep_id or keep_tmux,
    )
    return pruned


@log_call(logger)
def prune_greeting_harness_sessions(
    *,
    project_path: str = "/home/mk/projects/installation_scripts",
    summary: str = "Greeting user",
    root: Path | None = None,
) -> list[str]:
    """Kill and unregister greeting-harness rows for one project path."""
    wanted = _normalize_project_path(project_path)
    label = str(summary or "").strip()
    pruned: list[str] = []
    with locked_registry(root) as data:
        for acc_id, entry in list(data.get("sessions", {}).items()):
            if str(entry.get("summary") or "").strip() != label:
                continue
            if _normalize_project_path(str(entry.get("project_path") or "")) != wanted:
                continue
            tmux_name = str(entry.get("tmux_name") or "")
            if tmux_name:
                kill_tmux_session(tmux_name)
            remove_session_row(data["sessions"], acc_id)
            pruned.append(acc_id)
    logger.info(
        "pruned greeting harness sessions count=%s project=%s summary=%s",
        len(pruned),
        wanted,
        label,
    )
    return pruned


def format_last_opened(value: str) -> str:
    """Render an ISO timestamp for terminal display."""
    text = (value or "").strip()
    if not text:
        return "unknown"
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return text[:16]


def format_plain_row(entry: dict[str, Any]) -> str:
    """Format one session row for ``sessions list --plain`` output."""
    summary = str(entry.get("summary") or "")
    project = str(entry.get("project_path") or "")
    opened = str(entry.get("last_opened_at") or "")
    kind = str(entry.get("kind") or "")
    tmux_name = str(entry.get("tmux_name") or "")
    return "\t".join([summary, project, opened, kind, tmux_name, str(entry.get("id") or "")])


def format_display_row(entry: dict[str, Any]) -> str:
    """Format one session row for interactive browsing."""
    summary = str(entry.get("summary") or "(no summary)")
    project = str(entry.get("project_name") or entry.get("project_path") or "")
    opened = format_last_opened(str(entry.get("last_opened_at") or ""))
    kind = str(entry.get("kind") or "")
    status = session_status(entry)
    raw_tags = entry.get("session_tags")
    tags = (
        [str(tag).strip() for tag in raw_tags if str(tag).strip()]
        if isinstance(raw_tags, list)
        else []
    )
    tag_badges = "".join(f" [#{tag}]" for tag in tags)
    return f"{opened}  [{kind}/{status}]{tag_badges}  {project}  —  {summary}"
