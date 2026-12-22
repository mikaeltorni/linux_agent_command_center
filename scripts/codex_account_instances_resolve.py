"""scripts/codex_account_instances.py — resolve slice.
"""
from __future__ import annotations

import os
import sys
from typing import Any, Callable, Iterator, Literal

try:
    from acc_logging_utils import get_logger, log_call
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger, log_call




@log_call(logger)
def resolve_selected_instance() -> dict[str, Any]:
    """Return the instance for this launch.

    ``ACC_CODEX_INSTANCE`` wins when set (``ca2`` exports it). Otherwise the
    persisted registry selection is used so a following ``ca`` keeps the last
    ``caN`` account.

    Parameters: none.
    Returns: the eligible selected account registry row.
    """
    print("parameters=none", file=sys.stderr)
    raw = (os.environ.get(INSTANCE_ENV) or "").strip()
    if raw:
        try:
            instance_id = int(raw)
        except ValueError as exc:
            raise CodexInstanceError(
                f"{INSTANCE_ENV}={raw!r} is not a Codex instance id"
            ) from exc
    else:
        instance_id = selected_instance_id()
    result = resolve_instance(instance_id)
    require_selectable_codex_instance(instance_id)
    print(result, file=sys.stderr)
    return result


def selected_codex_home() -> str:
    """Return the ``CODEX_HOME`` for the currently selected instance.

    Returns:
        Absolute Codex home path.
    """
    return str(resolve_selected_instance()["home"])
