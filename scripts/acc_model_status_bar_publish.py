"""scripts/acc_model_status_bar.py — publish slice.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable
from agent_activity_age import TASK_COLORS, format_run_timer, task_estimate_label




def _publication(operation, **fields):
    """Send projected fields to the native taskbar publisher.
    Parameters: operation - publication decision; fields - private row projections.
    Returns: native result for the selected operation.
    """
    print(f"operation={operation} fields=<private>", file=sys.stderr)
    result = acc_native.call(logger, "status_rows", action="publication", operation=operation, **fields)
    print("result=<private publication>", file=sys.stderr)
    return result


def _rename_targets(agents, identity, category):
    """Project session keys for the native rename operation.
    Parameters: agents - published tiles; identity - target identifiers; category - requested category.
    Returns: matching indices and category fields.
    """
    print(f"agents=<private> identity=<private> category={category}", file=sys.stderr)
    rows = [[str(agent.get(key) or "") for key in ("session_id", "tmux_name", "note_id")] for agent in agents]
    result = _publication("rename", identity=identity, rows=rows, category=category, colors=TASK_COLORS)
    print(result, file=sys.stderr)
    return result


def publish_workflow_request(registry_entry: dict[str, Any], *, state_dir: Path | None = None) -> bool:
    """Push one prompt's UI fields without waiting for a full publisher tick.

    Parameters: registry_entry - session owning the submitted prompt; state_dir -
        optional tracker directory containing an existing taskbar payload.
    Returns: True when an existing owning display row was updated.
    """
    print(f"registry_entry=<private> state_dir={state_dir}")
    target = payload_path(state_dir)
    if not target.exists():
        print(False)
        return False
    with _model_payload_lock(target):
        payload = read_model_status_payload(target)
        changed = _refresh_payload_workflows(payload, [registry_entry], refresh_prompt=True)
        if changed:
            payload["updated_at"] = datetime.now(timezone.utc).isoformat()
            _write_model_document(payload, target)
    print(changed)
    return changed


def _rename_row_matches(agent: dict[str, Any], session_id: str, tmux_name: str, note_id: str) -> bool:
    """Check whether one payload row belongs to the renamed session.

    Parameters: agent - one published provider agent row; session_id - stable
        ACC id; tmux_name - wrapped tmux session name; note_id - outline id.
    Returns: True when any known identity matches the row.
    """
    print(f"agent={object.__repr__(agent)} session_id=<private> tmux_name=<private> note_id=<private>")
    result = bool(_rename_targets([agent], [session_id, tmux_name, note_id], "")[0])
    print(result)
    return result


def publish_task_rename(
    registry_entry: dict[str, Any],
    *,
    category: str = "",
    state_dir: Path | None = None,
) -> bool:
    """Push a renamed session's title and category into the taskbar payload at once.

    Mirrors :func:`publish_workflow_request`: instead of waiting for the next
    publisher tick, the existing owning row gets the new title and category
    color immediately, so the taskbar tile updates as soon as the rename
    command finishes.

    Parameters: registry_entry - updated session record; category - resolved
        category (empty when none); state_dir - optional tracker directory
        containing an existing taskbar payload.
    Returns: True when an existing owning display row was updated.
    """
    print(f"registry_entry=<private> category={category} state_dir={state_dir}")
    target = payload_path(state_dir)
    if not target.exists():
        print(False)
        return False
    session_id = str(registry_entry.get("id") or "").strip()
    tmux_name = str(registry_entry.get("tmux_name") or "").strip()
    note_id = str(registry_entry.get("note_id") or "").strip()
    if not (session_id or tmux_name or note_id):
        print(False)
        return False
    kind = str(registry_entry.get("kind") or "").strip()
    title = agent_title(registry_entry, kind)
    with _model_payload_lock(target):
        payload = read_model_status_payload(target)
        agents = [
            agent for provider in payload.get("providers") or [] if isinstance(provider, dict)
            for agent in provider.get("agents") or [] if isinstance(agent, dict)
        ]
        indices, fields = _rename_targets(agents, [session_id, tmux_name, note_id], str(category or ""))
        for index in indices:
            agents[index].update(title=title, **fields)
        changed = bool(indices)
        if changed:
            payload["updated_at"] = datetime.now(timezone.utc).isoformat()
            _write_model_document(payload, target)
    print(changed)
    return changed


def taskbar_question(agent: dict[str, Any]) -> bool:
    """Match the taskbar's separate question row.
    Parameters: agent - one published terminal.
    Returns: whether the terminal is in Awaiting answers.
    """
    print("agent=<taskbar row>")
    result = _publication("question", phase=str(agent.get("phase") or ""), reason=str(agent.get("phase_reason") or ""))
    print(result)
    return result


def _apply_question_updates(payload, updates):
    """Apply pane observations to matching tiles and adjust the running totals.
    Parameters: payload - taskbar document; updates - wait flags and times by session and terminal.
    Returns: whether a tile changed.
    """
    print(f"payload=<taskbar> updates=<private>")
    tiles = [(provider, agent) for provider in payload.get("providers", []) for agent in provider.get("agents", [])]
    rows = [
        ((agent.get("session_id"), agent.get("tmux_name")), str(agent.get("phase") or ""),
         str(agent.get("phase_reason") or ""))
        for _, agent in tiles
    ]
    patches = _publication(
        "updates", rows=rows, running=list(RUNNING_PHASES),
        updates=[(key, *value) for key, value in updates.items() if value is not None],
    )
    for index, fields, delta in patches:
        provider, agent = tiles[index]
        agent.update(fields)
        provider["running"] += delta
        payload["total_running"] += delta
    changed = bool(patches)
    print(changed)
    return changed


def publish_question_updates(target: Path, updates: dict) -> None:
    """Refresh only changed question tiles without waiting for a lifecycle pass.
    Parameters: target - published taskbar file; updates - observations by session and terminal.
    Returns: None.
    """
    print(f"target={target} updates=<private>")
    with _model_payload_lock(target):
        payload = read_model_status_payload(target)
        if _apply_question_updates(payload, updates):
            payload["updated_at"] = datetime.now(timezone.utc).isoformat()
            _write_model_document(payload, target)
    print(None)


def _keep_newer_questions(payload, target):
    """Prevent a slow scan from undoing picker changes observed after it started.
    Parameters: payload - incoming lifecycle document; target - current taskbar file.
    Returns: None.
    """
    print(f"payload=<taskbar> target={target}")
    started = parse_iso_instant(payload.get("lifecycle_observed_at"))
    if started and target.exists():
        previous = read_model_status_payload(target)
        updates = {
            (agent.get("session_id"), agent.get("tmux_name")): (taskbar_question(agent), agent["question_observed_at"])
            for provider in previous.get("providers", []) for agent in provider.get("agents", [])
            if (at := parse_iso_instant(agent.get("question_observed_at"))) and at > started
        }
        if updates:
            _apply_question_updates(payload, updates)
    print(None)
