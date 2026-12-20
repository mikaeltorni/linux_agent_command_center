"""scripts/codex_account_instances.py — create slice.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable, Iterator, Literal

try:
    from acc_logging_utils import get_logger, log_call
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger, log_call




@log_call(logger)
def create_instance(
    *,
    label: str = "",
    open_login: bool = True,
    spawn_terminal: Callable[..., int] | None = None,
) -> dict[str, Any]:
    """Provision the next Codex account instance and optionally open login.

    Parameters: label - optional human name (for example ``trial``);
        open_login - when True, open the account's press-Enter login console;
        spawn_terminal - injected launcher used by tests so no window opens,
        defaulting to :func:`tracker_sessions.spawn_terminal_with_command`.
    Returns: the new public registry row.

    Raises:
        CodexInstanceError: When the isolated home cannot be created.
    """
    print(f"label={label} open_login={open_login} spawn_terminal={spawn_terminal}", file=sys.stderr)
    registry = load_registry()
    instance_id = _next_instance_id(registry["instances"])
    home = _account_home(instance_id)
    if home.exists() and any(home.iterdir()) and not (home / "auth.json").exists():
        logger.info("reusing empty Codex instance home path=%s", home)
    try:
        _seed_instance_home(home, _primary_home())
    except OSError as exc:
        raise CodexInstanceError(f"cannot create Codex home {home}: {exc}") from exc
    row = {
        "id": instance_id,
        "home": str(home),
        "label": str(label or "").strip(),
        "builtin": False,
        "created_at": _now(),
    }
    registry["instances"].append(row)
    save_registry(registry)
    reconcile_tts_hooks()
    logger.info("created Codex instance id=%s home=%s label=%s", instance_id, home, row["label"])
    if open_login:
        try:
            open_login_console(instance_id, spawn_terminal=spawn_terminal)
        except CodexInstanceError as exc:
            raise CodexInstanceError(
                f"created instance {instance_id} at {home} but could not open a login console"
            ) from exc
    public = _row_public(row)
    print(public, file=sys.stderr)
    return public


def preferred_codex_instance(root: Path | None = None) -> int:
    """Read the independent priority preference shared with the status bar.

    Parameters: root - optional tracker state root.
    Returns: the preferred account id, or zero when no priority is set.
    """
    print(f"root={root}", file=sys.stderr)
    try:
        result = max(0, int(((root or _state_dir()) / PRIORITY_NAME).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        result = 0
    print(result, file=sys.stderr)
    return result


def _write_codex_priority(path: Path, instance_id: int) -> None:
    """Atomically publish a priority change while the caller owns its lock.

    Parameters: path - preference file path; instance_id - registered id or zero to clear.
    Returns: None.
    """
    print(f"path={path} instance_id={instance_id}", file=sys.stderr)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(f"{instance_id}\n", encoding="utf-8")
    temporary.replace(path)
    print(None, file=sys.stderr)


def configure_codex_priority(instance_id: int | Literal["clear"] | None) -> int:
    """Query, set or clear the CX account priority.

    Parameters: instance_id - registered id to prefer, "clear" to reset, or None to query.
    Returns: the resulting preferred account id or zero.
    """
    print(f"instance_id={instance_id}", file=sys.stderr)
    path = _state_dir() / PRIORITY_NAME
    if instance_id is None:
        result = preferred_codex_instance(path.parent)
        print(result, file=sys.stderr)
        return result
    try:
        with _exclusive_lock(path.with_suffix(".lock"), blocking=True):
            if instance_id != "clear":
                require_selectable_codex_instance(instance_id)
            result = 0 if instance_id == "clear" else resolve_instance(instance_id)["id"]
            _write_codex_priority(path, result)
    except OSError as exc:
        raise CodexInstanceError(f"cannot save CX priority: {exc}") from exc
    print(result, file=sys.stderr)
    return result
