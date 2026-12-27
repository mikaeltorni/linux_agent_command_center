"""scripts/agent_workflow_status.py — native slice.
"""
from __future__ import annotations

from datetime import datetime, timezone




def workflow_interaction(progress: WorkflowProgress) -> dict:
    """Describe conversational activity independently of measured task work.

    Parameters: progress - parsed plan and observed turn state.
    Returns: activity mode, state and display label, or an empty mapping.
    """
    print('progress=<redacted workflow>')
    result = {}
    if progress.interaction_mode:
        mode, state = progress.interaction_mode, progress.interaction_state
        label = {
            'question': 'Question answered' if state == 'complete' else 'Question',
            'continue': 'Continuing', 'steering': 'Updating plan', 'task': 'Task',
        }.get(mode, 'Task')
        result = {'mode': mode, 'state': state, 'label': label}
    print(result)
    return result


def parse_native_workflow_prompt(item: dict, started_turn: str = '') -> tuple[str, float, str] | None:
    """Read user messages that can change the workflow activity.

    Parameters: item - decoded native rollout record; started_turn - observed native turn id.
    Returns: activity, UTC epoch and text for genuine user input, or None for other records.
    """
    print(f'item=<redacted event> started_turn={started_turn}')
    result = None
    payload = item.get('payload') or {}
    if not isinstance(payload, dict):
        print(None)
        return None
    text = ''
    has_image = False
    turn_id = payload.get('turn_id')
    if item.get('type') == 'event_msg' and payload.get('type') == 'user_message':
        text = payload.get('message', '')
        has_image = bool(payload.get('images') or payload.get('local_images'))
    elif item.get('type') == 'response_item' and payload.get('type') == 'message' and payload.get('role') == 'user':
        content = payload.get('content')
        content = [c for c in content if isinstance(c, dict)] if isinstance(content, list) else []
        text = ' '.join(c['text'] for c in content if isinstance(c.get('text'), str))
        has_image = any(c.get('type') == 'input_image' for c in content)
        metadata = payload.get('internal_chat_message_metadata_passthrough')
        if isinstance(metadata, dict):
            turn_id = metadata.get('turn_id')
            items = metadata.get('content_item_metadata')
            if isinstance(items, list) and items and not any(
                isinstance(c, dict) and isinstance(c.get('provenance'), dict)
                and c['provenance'].get('type') == 'user' for c in items
            ):
                print(None)
                return None
    if (isinstance(text, str) and (text.strip() or has_image)
            and (not started_turn or not turn_id or turn_id == started_turn)
            and not text.lstrip().startswith(('# AGENTS.md', '<environment_context>', '<codex_internal_context'))):
        try:
            stamp = datetime.fromisoformat(item['timestamp'].replace('Z', '+00:00'))
            mode = workflow_prompt_mode(text)
            if stamp.tzinfo:
                result = mode, stamp.timestamp(), text.strip() or '[Image attachment]'
        except (KeyError, ValueError, TypeError, AttributeError):
            pass
    print('result=<redacted text>' if result else None)
    return result


def native_workflow_continuation(payload: dict) -> bool:
    """Classify explicit native goal attribution without guessing from prompt text.

    Parameters: payload - decoded native lifecycle payload.
    Returns: True only for a goal-triggered task start.
    """
    print('payload=<redacted event>')
    attribution = payload.get('turn_attribution')
    result = (payload.get('type') == 'task_started' and isinstance(attribution, dict)
              and attribution.get('turn_trigger') == 'goal')
    print(result)
    return result


def parse_native_goal_creation(item: dict) -> tuple[float, str] | None:
    """Read a newly created active goal before its first native turn starts.

    Parameters: item - decoded native rollout record.
    Returns: creation event time and goal text, or None for other records.
    """
    print('item=<redacted event>')
    result = None
    payload = item.get('payload')
    if (item.get('type') == 'event_msg' and isinstance(payload, dict)
            and payload.get('type') == 'thread_goal_updated'):
        goal = payload.get('goal')
        if (isinstance(goal, dict) and goal.get('status') == 'active'
                and isinstance(goal.get('objective'), str) and goal['objective'].strip()
                and goal.get('tokensUsed') == 0 and goal.get('timeUsedSeconds') == 0
                and type(goal.get('createdAt')) is int and goal['createdAt'] == goal.get('updatedAt')):
            try:
                stamp = datetime.fromisoformat(item['timestamp'].replace('Z', '+00:00'))
                if stamp.tzinfo and int(stamp.timestamp()) == goal['createdAt']:
                    result = stamp.timestamp(), goal['objective']
            except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
                pass
    print('result=<redacted text>' if result else None)
    return result


def parse_native_workflow_event(item: dict) -> tuple[str, str, float, bool] | None:
    """Convert a native lifecycle record into a validated UI event.

    Parameters: item - decoded native rollout record.
    Returns: event selector, turn id, epoch and continuation flag, or None for unrelated/bad records.
    """
    print('item=<redacted event>')
    result = None
    try:
        payload = item.get('payload')
        if (item.get('type') == 'event_msg' and isinstance(payload, dict)
                and payload.get('type') in {'task_started', 'task_complete', 'turn_aborted'}
                and isinstance(payload.get('turn_id'), str) and payload['turn_id']):
            instant = datetime.fromisoformat(item['timestamp'].replace('Z', '+00:00'))
            if instant.tzinfo is not None:
                result = (payload['type'], payload['turn_id'], instant.astimezone(timezone.utc).timestamp(),
                          native_workflow_continuation(payload))
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        pass
    print(result)
    return result
