"""scripts/acc_model_status_bar.py — publish slice.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable
from agent_activity_age import TASK_COLORS, format_run_timer, task_estimate_label




def publish_workflow_request(registry_entry: dict[str, Any], *, state_dir: Path | None = None) -> bool:
    """Push one prompt's UI fields without waiting for a full publisher tick.

    Parameters: registry_entry - session owning the submitted prompt; state_dir -
        optional tracker directory containing an existing taskbar payload.
    Returns: True when an existing owning display row was updated.
    """
    print(f"registry_entry={registry_entry} state_dir={state_dir}")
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
    print(f"agent={object.__repr__(agent)} session_id={session_id} tmux_name={tmux_name} note_id={note_id}")
    result = (
        (session_id and str(agent.get("session_id") or "") == session_id)
        or (tmux_name and str(agent.get("tmux_name") or "") == tmux_name)
        or (note_id and str(agent.get("note_id") or "") == note_id)
    )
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
    print(f"registry_entry={registry_entry} category={category} state_dir={state_dir}")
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
    normalized = str(category or "").strip().lower()
    color = TASK_COLORS.get(normalized)
    with _model_payload_lock(target):
        payload = read_model_status_payload(target)
        changed = False
        for provider in payload.get("providers") or []:
            if not isinstance(provider, dict):
                continue
            for agent in provider.get("agents") or []:
                if not isinstance(agent, dict) or not _rename_row_matches(
                    agent, session_id, tmux_name, note_id
                ):
                    continue
                agent["title"] = title
                if color:
                    agent["category"] = normalized
                    agent["category_color"] = color
                changed = True
        if changed:
            payload["updated_at"] = datetime.now(timezone.utc).isoformat()
            _write_model_document(payload, target)
    print(changed)
    return changed
