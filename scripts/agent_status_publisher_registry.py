"""agent_status_publisher.py — registry entry helpers: feature keys, instances, notes, quota models.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Mapping
from codex_account_instances import preferred_codex_instance, selected_instance_id




def snapshot_path(state_dir: Path | None = None) -> Path:
    """Return the on-disk agent status snapshot path."""
    return (state_dir or default_state_dir()) / SNAPSHOT_FILENAME


def _feature_key_for_registry_entry(entry: dict[str, Any]) -> str:
    """Return the launch-time feature key recorded for a registry entry, or ''.

    Parameters: entry - session registry row dictionary.
    Returns: feature key string, falling back to legacy CODEX_AGENT_FEATURE_KEY.
    """
    print(f"entry_id={entry.get('id') if isinstance(entry, dict) else None}")
    launch_env = entry.get("launch_env") or {}
    if not isinstance(launch_env, dict):
        print("")
        return ""
    result = str(
        launch_env.get("ACC_FEATURE_KEY")
        or launch_env.get("CODEX_AGENT_FEATURE_KEY")
        or ""
    ).strip()
    print(result)
    return result


def _codex_instance_from_registry(entry: dict[str, Any]) -> str:
    """Return the ChatGPT account instance a registry entry was launched on.

    ACC registers extra ChatGPT logins as isolated ``CODEX_HOME`` directories
    and pins each launch with ``ACC_CODEX_INSTANCE``. Consumers need that id to
    read the right account's rate limits: the poller publishes one entry per
    login. Older or unwrapped rows without that pin follow the persisted
    account selected by ``caN``, matching a plain ``ca`` launch.

    Args:
        entry: One ACC session registry row.

    Returns:
        The explicit or persisted instance id as a string, or "" when the row
        is not a Codex row or account selection cannot be resolved.
    """
    if str(entry.get("kind") or "").strip().lower() != "codex":
        return ""
    launch_env = entry.get("launch_env") or {}
    if isinstance(launch_env, dict):
        explicit = str(launch_env.get("ACC_CODEX_INSTANCE") or "").strip()
        if explicit:
            return explicit
    try:
        return str(selected_instance_id())
    except (OSError, TypeError, ValueError):
        return ""


def _codex_instance_from_agent(agent: dict[str, Any] | None) -> str:
    """Return the direct record's CX account or the persisted Codex selection."""
    if not isinstance(agent, dict):
        return ""
    if str(agent.get("kind") or "").strip().lower() != "codex":
        return ""
    explicit = str(agent.get("codex_instance") or "").strip()
    if explicit:
        return explicit
    try:
        return str(selected_instance_id())
    except (OSError, TypeError, ValueError):
        return ""


def _note_id_from_registry(entry: dict[str, Any]) -> str:
    """Return the in-progress note id recorded in a registry entry's launch env."""
    launch_env = entry.get("launch_env") or {}
    if not isinstance(launch_env, dict):
        return ""
    return str(
        launch_env.get("PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID") or ""
    ).strip()


def _session_model_for_quota(
    agent: dict[str, Any] | None, registry_entry: dict[str, Any] | None,
) -> str:
    """Return the model one session runs on, to scope its provider quota pool.

    Antigravity publishes separate quota windows per model pool (e.g. a
    ``Claude/GPT 5h`` label), so a session is blocked only when its own pool
    is exhausted. The observed model wins over the launch-time label, matching
    the model the status bar displays.

    Parameters: agent - live tracker agent record, or None; registry_entry - ACC session registry row, or None.
    Returns: observed or launch-time model id/label, or "" when unknown.
    """
    print(f"agent={object.__repr__(agent)} registry_entry={object.__repr__(registry_entry)}")
    launch_env = (registry_entry or {}).get("launch_env")
    launch_env = launch_env if isinstance(launch_env, dict) else {}
    result = str(
        (registry_entry or {}).get("observed_model")
        or (agent or {}).get("model_name")
        or launch_env.get("ACC_MODEL_NAME")
        or launch_env.get("CODEX_AGENT_MODEL_NAME")
        or ""
    ).strip()
    print(result)
    return result




# A monitor tick may arrive before the footer's next whole-second redraw. Keep
# a proven run through that gap, but stop it if the counter stays frozen.
CODEX_FOOTER_PROGRESS_HOLD_SECONDS = 15
