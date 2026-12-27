"""scripts/agent_workflow_status.py — lifecycle slice.
"""
from __future__ import annotations

import re
import time
from pathlib import Path




def finish_registered_workflow(
    row: dict, completed_at: float, state_dir: Path, outcome: str = 'Complete', *, live_end: bool = False,
) -> bool:
    """End only the assigned session's UI workflow without altering its plan.

    Parameters: row - registered session; completed_at - native or hook end epoch;
        state_dir - display payload directory; outcome - Complete or Interrupted;
        live_end - whether the end came from a live hook or watcher.
    Returns: whether this session's end checkpoint advanced.
    """
    print(f'row={object.__repr__(row)} completed_at={completed_at} state_dir={state_dir} outcome={outcome} live_end={live_end}')
    source = workflow_request_source(row)
    shutdown_interrupted = (
        source is not None and live_end and outcome == 'Interrupted'
        and row.get('kind') not in {None, 'codex'}
        and 0 <= time.time() - completed_at <= 10
        and system_shutdown_in_progress()
    )
    result = source is not None and record_workflow_completion(
        source, completed_at, outcome, shutdown_interrupted=shutdown_interrupted,
    )
    if result:
        try:
            from acc_model_status_bar import publish_workflow_request
            publish_workflow_request(row, state_dir=state_dir)
        except (OSError, ValueError, TypeError):
            pass
    print(result)
    return result


def workflow_request_source(row: dict) -> Path | None:
    """Validate the exact assigned private plan before any UI reset.

    Parameters: row - registered session metadata.
    Returns: its assigned private plan, or None for legacy or inconsistent metadata.
    """
    print(f'row={object.__repr__(row)}')
    from agent_task_estimation import workflow_source
    source = workflow_source(row)
    env = row.get('launch_env') or {}
    result = source if (isinstance(env, dict) and source is not None
                        and str(source) == env.get('ACC_WORKFLOW_FILE')
                        and source.name == f"{row.get('id')}.md") else None
    print(result)
    return result


def restart_registered_workflow(row: dict, submitted_at: float, state_dir: Path,
                                continuation: bool = False, mode: str = '', turn_id: str = '',
                                recovered_plan_ns: int | None = None, *, new_plan: bool = False,
                                steering: bool = False, prompt: str = '', retain_plan: bool = False) -> bool:
    """Advance a UI checkpoint and directly refresh the owning taskbar row.

    Parameters: row - registered session; submitted_at - actual start epoch;
        state_dir - display payload directory; continuation - preserve the existing goal's plan;
        mode - parsed activity; turn_id - native turn identity;
        recovered_plan_ns - actual historical task boundary for legacy recovery;
        new_plan - whether the accepted user turn owns a fresh plan file;
        steering - whether a user prompt applies to a turn already in progress;
        prompt - accepted user text to record for active work;
        retain_plan - launcher flag for a promptless lifecycle turn that must keep the saved plan.
    Returns: whether the session's checkpoint advanced.
    """
    print(f'row={object.__repr__(row)} submitted_at={submitted_at} state_dir={state_dir} continuation={continuation} mode={mode} turn_id={turn_id} recovered_plan_ns={recovered_plan_ns} new_plan={new_plan} steering={steering} prompt={prompt} retain_plan={retain_plan}')
    source = workflow_request_source(row)
    result = source is not None and record_workflow_request(
        source, submitted_at, continuation, mode, turn_id, recovered_plan_ns,
        new_plan=new_plan, steering=steering, prompt=prompt, retain_plan=retain_plan)
    if result:
        try:
            from acc_model_status_bar import publish_workflow_request
            publish_workflow_request(row, state_dir=state_dir)
        except (OSError, ValueError, TypeError):
            # A display write cannot affect a native turn or its prompt hook.
            pass
    print(result)
    return result


def workflow_prompt_mode(prompt: str) -> str:
    """Classify explicit resume and conversational requests without model calls.

    Parameters: prompt - submitted user text.
    Returns: continue, question, or task for unclassified implementation requests.
    """
    print('prompt=<redacted text>')
    text = prompt.strip().lower()
    if re.match(r'^/?(?:cont(?:inue)?|resume)(?:[.!\s]|$)', text):
        result = 'continue'
    elif (not re.search(r'(?:^|[.!?,;]\s+|\band\s+)(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?(?:fix|implement|add|change|update|create|remove|build|make changes)\b', text)
          and (text.endswith('?') or re.match(r'^(?:what|why|how|where|when|which|explain|status\b)', text))):
        result = 'question'
    else:
        result = 'task'
    print(result)
    return result
