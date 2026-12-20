"""scripts/acc_model_status_bar.py — workflow_payload slice.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Iterable
from agent_run_start import parse_iso_instant
from agent_workflow_status import (AWAITING_WORKFLOW_LABEL, INVESTIGATE_PHASE, WorkflowProgress,
                                   read_workflow_progress, read_workflow_request_time, workflow_interaction)
from agent_task_estimation import workflow_source




def agent_workflow_payload(registry_entry: dict[str, Any]) -> dict[str, Any]:
    """Publish measured plan progress or an explicit awaiting-plan track.

    Parameters: registry_entry - session metadata owning the launch plan path.
    Returns: task progress payload independent of task worktree availability.
    """
    print(f"registry_entry={registry_entry}")
    source = workflow_source(registry_entry)
    progress = read_workflow_progress(source) if source is not None else WorkflowProgress()
    completed, total = progress.counts
    if not total and not progress.tasks:
        result = {"label": progress.label if progress.awaiting_update or progress.interaction_mode else "Awaiting plan", "available": False,
                  "completed": 0, "total": 0, "fraction": 0,
                  "phase_completed": 0, "phase_total": 0,
                  "segments": [{"phase": INVESTIGATE_PHASE,
                                "status": "in_progress" if progress.awaiting_update else "pending"}]}
        if progress.interaction_mode:
            result['interaction'] = workflow_interaction(progress)
            result['task_complete'] = False
        print(result)
        return result
    segments = []
    for phase, status in progress.tasks:
        steps = [s for s in progress.microsteps if s.phase == phase and s.status != "skipped"]
        if steps and (status != "skipped" or phase in progress.unreported):
            for step in steps:
                segment = {"phase": phase, "status": step.status}
                if step.stage in {"3.1", "3.2", "3.3"}:
                    segment.update(feature=step.feature, stage=step.stage)
                segments.append(segment)
        else:
            segments.append({"phase": phase, "status": status})
    phase_completed, phase_total = progress.phase_counts(progress.stage)
    if not phase_total:
        phase_completed, phase_total = completed, total
    result = {"label": progress.label, "available": True, "completed": completed, "total": total,
            "fraction": completed / total if total else 0, "segments": segments,
            "phase_completed": phase_completed, "phase_total": phase_total}
    if progress.interaction_mode:
        result['interaction'] = workflow_interaction(progress)
        result['task_complete'] = all(status in {'complete', 'skipped'} for _, status in progress.tasks)
    if progress.skipped_text:
        result['skipped_text'] = progress.skipped_text
    print(result)
    return result


def _workflow_presentation(
    row: dict[str, Any], registry_entry: dict[str, Any], observed_at: datetime | None,
) -> dict[str, Any]:
    """Project fresh workflow data without changing tracker lifecycle records.

    Parameters: row - current display or lifecycle fields; registry_entry - owning
        session with its private workflow path; observed_at - lifecycle snapshot time.
    Returns: workflow and completion fields for this display observation.
    """
    print(f"row={row} registry_entry={registry_entry} observed_at={observed_at}")
    workflow = agent_workflow_payload(registry_entry)
    awaiting_prompt = (not workflow["available"]
                       and workflow["label"] == AWAITING_WORKFLOW_LABEL)
    phase = str(row.get("phase") or "").upper()
    completed_at = parse_iso_instant(row.get("ready_completed_at"))
    source = workflow_source(registry_entry)
    requested_at_ns = read_workflow_request_time(source) if source is not None else 0
    # An idle observation can lack confirmed completion, for example after
    # restoring a terminal. Its timestamp still supersedes older requests.
    done_at = completed_at or observed_at
    stale_completion = (phase == "DONE" and done_at is not None
                        and requested_at_ns > int(done_at.timestamp() * 1_000_000_000))
    result = {
        "phase": "RUNNING" if stale_completion else phase,
        "ready_completed_at": "" if stale_completion else _published_timestamp(row.get("ready_completed_at")),
        "run_started_at": "" if stale_completion else _published_timestamp(row.get("run_started_at")),
        "workflow": None if (phase == "DONE" and not stale_completion and row.get("ready_completed_at")
                             and not (workflow.get('interaction', {}).get('mode') == 'question'
                                      or (workflow.get('available') and workflow.get('task_complete') is False))
                             and not (workflow.get('skipped_text')
                                      and workflow['label'] in {'Complete', 'Interrupted'})) else workflow,
        "task_time_estimate": None if awaiting_prompt else row.get("task_time_estimate"),
    }
    print(result)
    return result


def _refresh_payload_workflows(
    payload: dict[str, Any], registry_rows: Iterable[dict[str, Any]], *, refresh_prompt: bool = False,
) -> bool:
    """Refresh scoped workflow and context fields before atomic publication.

    Parameters: payload - taskbar document; registry_rows - sessions owning the
        plans to refresh; refresh_prompt - reread the transcript at a workflow notification.
    Returns: True when a matched session's display fields changed.
    """
    print(f"payload={object.__repr__(payload)} registry_rows={object.__repr__(registry_rows)} refresh_prompt={refresh_prompt}")
    registry = {str(row.get("id") or ""): row for row in registry_rows if row.get("id")}
    observed_at = parse_iso_instant(payload.get("lifecycle_observed_at") or payload.get("updated_at"))
    changed = False
    for provider in payload.get("providers") or []:
        for agent in provider.get("agents") or []:
            owner = registry.get(str(agent.get("session_id") or ""))
            if owner is None:
                continue
            fields = _workflow_presentation(agent, owner, observed_at)
            if fields["phase"] in RUNNING_PHASES:
                fields.update(_session_context_presentation(
                    owner, bool(agent.get("goal_active")), refresh_prompt=refresh_prompt,
                ))
            elif agent.get("session_context") is not None:
                fields["session_context"] = None
            if any(agent.get(key) != value for key, value in fields.items()):
                agent.update(fields)
                changed = True
        provider["running"] = sum(agent.get("phase") in RUNNING_PHASES for agent in provider.get("agents") or [])
    payload["total_running"] = sum(provider.get("running", 0) for provider in payload.get("providers") or [])
    print(changed)
    return changed
