"""Recover taskbar completion evidence for a Vibe turn missing its end hook."""

from datetime import datetime, timezone

from session_worktree import vibe_turn_recovery_state


def vibe_completion(registry: dict, turn_id: str, started: datetime | None, now: datetime) -> datetime | None:
    """Confirm the exact tracked turn using Vibe's saved projection and journal.

    Parameters: registry - owning session row; turn_id - active native turn;
        started - tracker start time; now - current publisher observation.
    Returns: the native finish instant within this run, or None without proof.
    """
    print(f"registry=<redacted session> turn_id={turn_id} started={started} now={now}")
    result = None
    if turn_id and started is not None:
        env = registry.get("launch_env") or {}
        # A zero boot boundary excludes reboot recovery. Only a successful
        # native finish can replace a missing end notification.
        status, ended_ns = vibe_turn_recovery_state(
            registry.get("runtime_session_id") or "", turn_id,
            env.get("VIBE_HOME") or env.get("CODEX_HOME") or "", boot_ns=0,
            transcript_path=registry.get("vibe_transcript_path") or "",
            storage_root=env.get("VIBE_SESSION_LOGGING__SAVE_DIR") or "",
        )
        if status == "complete" and started.timestamp() * 1e9 <= ended_ns <= now.timestamp() * 1e9:
            result = datetime.fromtimestamp(ended_ns / 1e9, timezone.utc)
    print(result)
    return result
