"""scripts/agent_workflow_status.py — native slice.
"""
from __future__ import annotations

from datetime import datetime, timezone
from acc_native import call as _workflow_call




def workflow_interaction(progress: WorkflowProgress) -> dict:
    """Describe conversational activity independently of measured task work.

    Parameters: progress - parsed plan and observed turn state.
    Returns: activity mode, state and display label, or an empty mapping.
    """
    print('progress=<redacted workflow>')
    result = _workflow_call(None, "workflow_activity", action="interaction",
                            mode=progress.interaction_mode, state=progress.interaction_state)
    print(result)
    return result


def _native_event_time(item: dict) -> float | None:
    """Parse timezone-aware ISO timestamps using the host runtime's accepted syntax.
    Parameters: item - decoded rollout record.
    Returns: UTC epoch seconds or None for absent, naive or invalid timestamps.
    """
    print("item=<redacted event>")
    try:
        stamp = datetime.fromisoformat(item["timestamp"].replace("Z", "+00:00"))
        result = stamp.timestamp() if stamp.tzinfo else None
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        result = None
    print(result)
    return result


def parse_native_workflow_prompt(item: dict, started_turn: str = '') -> tuple[str, float, str] | None:
    """Read user messages that can change the workflow activity.

    Parameters: item - decoded native rollout record; started_turn - observed native turn id.
    Returns: activity, UTC epoch and text for genuine user input, or None for other records.
    """
    print(f'item=<redacted event> started_turn={started_turn}')
    stamp = _native_event_time(item)
    activity = _workflow_call(
        None, "workflow_activity", action="prompt", item=item, started_turn=started_turn or "",
    ) if stamp is not None else None
    result = (activity[0], stamp, activity[1]) if activity else None
    print('result=<redacted text>' if result else None)
    return result


def native_workflow_continuation(payload: dict) -> bool:
    """Classify explicit native goal attribution without guessing from prompt text.

    Parameters: payload - decoded native lifecycle payload.
    Returns: True only for a goal-triggered task start.
    """
    print('payload=<redacted event>')
    result = _workflow_call(None, "workflow_activity", action="continuation", payload=payload)
    print(result)
    return result


def parse_native_goal_creation(item: dict) -> tuple[float, str] | None:
    """Read a newly created active goal before its first native turn starts.

    Parameters: item - decoded native rollout record.
    Returns: creation event time and goal text, or None for other records.
    """
    print('item=<redacted event>')
    stamp = _native_event_time(item)
    objective = _workflow_call(
        None, "workflow_activity", action="goal", item=item, epoch=int(stamp),
    ) if stamp is not None else None
    result = (stamp, objective) if objective else None
    print('result=<redacted text>' if result else None)
    return result


def parse_native_workflow_event(item: dict) -> tuple[str, str, float, bool] | None:
    """Convert a native lifecycle record into a validated UI event.

    Parameters: item - decoded native rollout record.
    Returns: event selector, turn id, epoch and continuation flag, or None for unrelated/bad records.
    """
    print('item=<redacted event>')
    stamp = _native_event_time(item)
    event = _workflow_call(
        None, "workflow_activity", action="event", item=item,
    ) if stamp is not None else None
    result = (event[0], event[1], stamp, event[2]) if event else None
    print(result)
    return result
