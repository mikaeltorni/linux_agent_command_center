"""scripts/session_worktree.py — vibe slice.
"""
from __future__ import annotations

import sys
from pathlib import Path

import acc_native


def _vibe_location(session_id: str, vibe_home: str, transcript_path: str, storage_root: str) -> dict[str, str]:
    """Describe where a Vibe conversation is saved.

    Parameters: session_id - conversation; vibe_home - its Vibe home; transcript_path - path
        that Vibe reported; storage_root - save folder. Empty paths use the next one.
    Returns: the native library's fields.
    """
    print(f"session_id={session_id} vibe_home={vibe_home} transcript_path={transcript_path} "
          f"storage_root={storage_root}", file=sys.stderr)
    result = {
        "session": str(session_id or ""), "home": str(vibe_home or ""),
        "transcript": str(transcript_path or ""), "storage": str(storage_root or ""),
    }
    print(result, file=sys.stderr)
    return result


def vibe_projection_checkpoint(
    session_id: str, vibe_home: str, *, transcript_path: str = "", storage_root: str = "",
) -> tuple[Path, Path] | None:
    """Find the saved state of a Vibe conversation.

    Parameters: session_id - conversation; vibe_home, transcript_path, storage_root - where it
        is saved, as in `_vibe_location`.
    Returns: its folder and state file, or None unless both name this conversation.
    """
    print(f"session_id={session_id}", file=sys.stderr)
    location = _vibe_location(session_id, vibe_home, transcript_path, storage_root)
    found = acc_native.call(logger, "recovery", agent="vibe_checkpoint", **location)
    result = (Path(found[0]), Path(found[1])) if found else None
    print(result, file=sys.stderr)
    return result


def vibe_turn_recovery_state(
    session_id: str, turn_id: str, vibe_home: str, *, boot_ns: int,
    shutdown_interrupted: bool = False, transcript_path: str = "", reopened_at_ns: int = 0,
    storage_root: str = "",
) -> tuple[str, int]:
    """Tell how the recorded Vibe turn ended.

    Parameters: session_id - conversation; turn_id - recorded turn; vibe_home, transcript_path,
        storage_root - where it is saved; boot_ns - when the computer started;
        shutdown_interrupted - a shutdown is already known to have cut it off;
        reopened_at_ns - when the conversation was opened again, or zero.
    Returns: "open", "complete" or "prompt" (continue it), or an empty state; and the end time
        in nanoseconds, or zero.
    """
    print(f"session_id={session_id} turn_id={turn_id} boot_ns={boot_ns} "
          f"shutdown_interrupted={shutdown_interrupted} reopened_at_ns={reopened_at_ns}", file=sys.stderr)
    from agent_workflow_status import previous_shutdown_interrupted

    state, ended_ns = acc_native.call(
        logger, "recovery", agent="vibe",
        location=_vibe_location(session_id, vibe_home, transcript_path, storage_root),
        turn=str(turn_id or ""), boot_ns=int(boot_ns), shutdown=bool(shutdown_interrupted),
        reopened_ns=int(reopened_at_ns or 0),
    )
    if state == "check_shutdown":
        # Only the system journal knows whether the last shutdown cut the turn off.
        state, ended_ns = ("prompt" if previous_shutdown_interrupted(ended_ns, boot_ns) else ""), 0
    print((state, ended_ns), file=sys.stderr)
    return state, ended_ns
