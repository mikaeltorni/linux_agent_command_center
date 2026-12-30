"""scripts/acc_model_status_bar.py — workflow_payload slice.
"""
from __future__ import annotations

import sys
import time
from datetime import datetime, timezone
from typing import Any, Callable, Iterable
from stale_pane_monitor import parse_iso_timestamp as parse_iso_instant
from agent_task_estimation import workflow_source
import acc_native




def agent_workflow_payload(registry_entry: dict[str, Any]) -> dict[str, Any]:
    """Publish measured plan progress or an explicit awaiting-plan track.

    Parameters: registry_entry - session metadata owning the launch plan path.
    Returns: task progress payload independent of task worktree availability.
    """
    print(f"registry_entry={object.__repr__(registry_entry)}", file=sys.stderr)
    source = workflow_source(registry_entry)
    result = acc_native.call(logger, "workflow_payload", source=str(source) if source is not None else None,
                             now=time.time_ns())
    print("result=<private workflow>", file=sys.stderr)
    return result


def _workflow_presentations(
    pairs: list[tuple[dict[str, Any], dict[str, Any]]], observed_at: datetime | None,
) -> list[dict[str, Any]]:
    """Project fresh workflow data without changing tracker lifecycle records.

    Parameters: pairs - current display fields and the owning session of each row;
        observed_at - lifecycle snapshot time.
    Returns: for each row, workflow and completion fields for this display observation.
    """
    print(f"pairs={len(pairs)} observed_at={observed_at}")
    rows = []
    for row, registry_entry in pairs:
        source = workflow_source(registry_entry)
        rows.append({
            "source": str(source) if source is not None else None,
            "kind": str(row.get("kind") or ""),
            "model": str(row.get("model") or ""),
            "reasoning_effort": str(row.get("reasoning_effort") or ""),
            "phase": str(row.get("phase") or "").upper(),
            "phase_reason": str(row.get("phase_reason") or ""),
            "ready_completed_at": _published_timestamp(row.get("ready_completed_at")),
            "run_started_at": _published_timestamp(row.get("run_started_at")),
        })
    shown = acc_native.call(
        logger, "workflow_rows", rows=rows, now=time.time_ns(),
        observed=observed_at.isoformat() if observed_at else "",
    ) if rows else []
    result = [
        {**item["fields"], "task_time_estimate": None if item["awaiting_prompt"] else row.get("task_time_estimate")}
        for item, (row, _) in zip(shown, pairs)
    ]
    print("result=<redacted workflow presentations>")
    return result


def _present_rows(
    pairs: list[tuple[dict[str, Any], dict[str, Any]]], observed_at: datetime | None, *, refresh_prompt: bool = False,
) -> bool:
    """Bring the workflow and context fields of taskbar rows up to date.

    Parameters: pairs - mutable taskbar rows with their owning sessions; observed_at -
        lifecycle snapshot time; refresh_prompt - reread the transcript at a workflow notification.
    Returns: True when any row changed.
    """
    print(f"pairs={len(pairs)} observed_at={observed_at} refresh_prompt={refresh_prompt}")
    changed = False
    for (agent, owner), fields in zip(pairs, _workflow_presentations(pairs, observed_at)):
        if _session_context_visible({**agent, **fields}, observed_at):
            fields.update(_session_context_presentation(
                owner, bool(agent.get("goal_active")), refresh_prompt=refresh_prompt,
            ))
        elif agent.get("session_context") is not None:
            fields["session_context"] = None
        changed = changed or any(agent.get(key) != value for key, value in fields.items())
        agent.update(fields)
    print(changed)
    return changed


def _refresh_payload_workflows(
    payload: dict[str, Any], registry_rows: Iterable[dict[str, Any]], *, refresh_prompt: bool = False,
) -> bool:
    """Refresh scoped workflow and context fields before atomic publication.

    Parameters: payload - taskbar document; registry_rows - sessions owning the
        plans to refresh; refresh_prompt - reread the transcript at a workflow notification.
    Returns: True when a matched session's display fields changed.
    """
    print(f"payload={object.__repr__(payload)} registry_rows={object.__repr__(registry_rows)} refresh_prompt={refresh_prompt}")
    registry = list(registry_rows)
    observed_at = parse_iso_instant(payload.get("lifecycle_observed_at") or payload.get("updated_at"))
    providers = payload.get("providers") or []
    agents = [agent for provider in providers for agent in provider.get("agents") or []]
    matches = _publication(
        "owners", registry=[str(row.get("id") or "") for row in registry],
        sessions=[str(agent.get("session_id") or "") for agent in agents],
    )
    pairs = [(agents[index], registry[owner]) for index, owner in matches]
    changed = _present_rows(pairs, observed_at, refresh_prompt=refresh_prompt)
    counts, payload["total_running"] = _publication(
        "counts", running=list(RUNNING_PHASES),
        phases=[[str(agent.get("phase") or "") for agent in provider.get("agents") or []] for provider in providers],
    )
    for provider, count in zip(providers, counts):
        provider["running"] = count
    print(changed)
    return changed
