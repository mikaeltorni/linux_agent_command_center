"""Read confirmed Vibe turn timing for completed ACC workflows."""

from datetime import datetime, timezone
import json
import sys

from acc_runtime_history import (
    active_segments, timestamp, vibe_projection_is_subagent, vibe_waits,
)
from session_worktree import vibe_projection_checkpoint


def _confirmed_turn(data: dict, session: str, turn_id: str):
    """Validate ownership, resolved selectors and completion of the requested turn.

    Parameters: data - native projection; session - expected runtime id; turn_id - ACC request turn.
    Returns: model, effort and start/end epochs, or None without reliable evidence.
    """
    print(f"data=<private projection> session={session} turn_id={turn_id}", file=sys.stderr)
    result = None
    if isinstance(data, dict) and data.get("session_id") == session and not vibe_projection_is_subagent(data):
        latest = (data.get("snapshot") or {}).get("latestTurn") or {}
        api = data.get("session_api") or {}
        completion = (api.get("agent_config") or {}).get("completion") or {}
        model, effort = completion.get("model"), completion.get("reasoning_effort")
        turn = (api.get("turn_outcomes") or {}).get(turn_id) or {}
        if (latest.get("id") == turn_id
                and (turn.get("termination") or {}).get("outcome") == "completed"
                and isinstance(model, str) and model.strip() and isinstance(effort, str) and effort.strip()):
            start, end = timestamp(turn.get("startedAt")), timestamp(turn.get("completedAt"))
            if start is not None and end is not None and start < end:
                result = model.strip(), effort.strip().lower(), start, end
    print(result, file=sys.stderr)
    return result


def vibe_task_timing(row: dict, turn_id: str):
    """Read only the assigned turn and subtract native input waits outside the publisher loop.

    Parameters: row - registry metadata; turn_id - native turn named by the workflow checkpoint.
    Returns: resolved selectors and active UTC intervals, or None without confirmed timing.
    """
    print(f"row=<private session> turn_id={turn_id}", file=sys.stderr)
    result = None
    env = row.get("launch_env") or {}
    session = str(row.get("runtime_session_id") or "")
    saved = vibe_projection_checkpoint(
        session, env.get("VIBE_HOME") or env.get("CODEX_HOME") or "",
        transcript_path=row.get("vibe_transcript_path") or "",
        storage_root=env.get("VIBE_SESSION_LOGGING__SAVE_DIR") or "",
    ) if turn_id else None
    if saved:
        root, path = saved
        try:
            turn = _confirmed_turn(json.loads(path.read_bytes()), session, turn_id)
            if turn is not None:
                model, effort, start, end = turn
                waits = vibe_waits(sorted((root / "journal").glob("*.jsonl")))
                spans = active_segments(turn_id, start, end, waits.get(turn_id, []))
                result = (model, effort), [(datetime.fromtimestamp(a, timezone.utc),
                                            datetime.fromtimestamp(b, timezone.utc)) for _, a, b in spans]
        except (OSError, ValueError, TypeError, AttributeError, OverflowError):
            # A missing or partially written generation can be retried on the next scan.
            pass
    print(result, file=sys.stderr)
    return result
