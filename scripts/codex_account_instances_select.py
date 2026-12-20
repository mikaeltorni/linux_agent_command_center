"""scripts/codex_account_instances.py — select slice.
"""
from __future__ import annotations

import sys
from typing import Any, Callable, Iterator, Literal

try:
    from acc_logging_utils import get_logger, log_call
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger, log_call




@log_call(logger)
def selected_instance_id(registry: dict[str, Any] | None = None) -> int:
    """Return the persisted ChatGPT instance id later ``ca`` launches should use.

    Args:
        registry: Optional already-loaded registry. Loaded from disk when omitted.

    Returns:
        A registered instance id, defaulting to the primary when unset or stale.
    """
    data = registry if registry is not None else load_registry()
    raw = data.get("selected", PRIMARY_ID)
    try:
        instance_id = int(raw)
    except (TypeError, ValueError):
        instance_id = PRIMARY_ID
    known = {
        int(row["id"])
        for row in data.get("instances") or []
        if str(row.get("id", "")).isdigit()
    }
    if instance_id not in known:
        return PRIMARY_ID
    return instance_id


@log_call(logger)
def resolve_instance(instance_id: int) -> dict[str, Any]:
    """Return one registered account without changing the persistent default.

    Args:
        instance_id: Numeric id from :func:`list_instances`.

    Returns:
        The matching public registry row.

    Raises:
        CodexInstanceError: When the id is unknown.
    """
    rows = {int(row["id"]): row for row in list_instances()}
    selected = rows.get(instance_id)
    if selected is None:
        known = ", ".join(str(i) for i in sorted(rows))
        raise CodexInstanceError(
            f"unknown Codex instance {instance_id} (known: {known or 'none'})"
        )
    return selected


def require_selectable_codex_instance(instance_id: int) -> None:
    """Reject a Codex account under the configured weekly quota restriction.

    Parameters: instance_id - registered account selected for launch or switch.
    Returns: None.
    """
    print(f"instance_id={instance_id}", file=sys.stderr)
    from rate_limit_timer import codex_weekly_restrictions

    if instance_id in codex_weekly_restrictions(state_dir=_state_dir()):
        raise CodexInstanceError(
            f"CX{instance_id} is unavailable until its weekly quota resets."
        )
    print(None, file=sys.stderr)


@log_call(logger)
def select_instance(instance_id: int) -> dict[str, Any]:
    """Persist ``instance_id`` as the account later plain ``ca`` launches use.

    Only an explicit numbered fresh-launch command (``caN``) calls this
    mutator. Resume/commit launch overrides, environment overrides, and
    session retargeting use :func:`resolve_instance` instead.

    Parameters: instance_id - registered account ID to persist.
    Returns: the newly selected account registry row.
    """
    print(f"instance_id={instance_id}", file=sys.stderr)
    selected = resolve_instance(instance_id)
    require_selectable_codex_instance(instance_id)
    registry = load_registry()
    registry["selected"] = instance_id
    save_registry(registry)
    logger.info("selected Codex instance id=%s home=%s", instance_id, selected.get("home"))
    print(selected, file=sys.stderr)
    return selected
