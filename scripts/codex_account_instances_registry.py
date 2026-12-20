"""scripts/codex_account_instances.py — registry slice.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Literal

try:
    from acc_logging_utils import get_logger, log_call
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger, log_call




class CodexInstanceError(ValueError):
    """Raised when an instance command or selector cannot be applied."""


def _state_dir() -> Path:
    """Return the tracker state directory that owns the instance registry."""
    override = (os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR") or "").strip()
    if override:
        return Path(override)
    preferred = (os.environ.get("AGENT_COMMAND_CENTER_STATE_DIR") or "").strip()
    if preferred:
        return Path(preferred)
    return Path.home() / ".local" / "state" / "codex-agent-tracker"


def registry_path() -> Path:
    """Return the JSON registry path consumed by ACC and the status bar."""
    return _state_dir() / REGISTRY_NAME


def _primary_home() -> Path:
    """Return the built-in ChatGPT Codex home (``~/.codex``)."""
    return Path.home() / ".codex"


def _account_home(instance_id: int) -> Path:
    """Return the isolated home for extra instance ``instance_id``."""
    return Path.home() / f"{ACCOUNT_HOME_PREFIX}{instance_id}"


def _now() -> str:
    """Return an ISO-8601 UTC timestamp for registry rows."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _empty_registry() -> dict[str, Any]:
    """Return a registry that only contains the built-in primary instance."""
    home = str(_primary_home())
    return {
        "version": REGISTRY_VERSION,
        "selected": PRIMARY_ID,
        "instances": [
            {
                "id": PRIMARY_ID,
                "home": home,
                "label": "",
                "builtin": True,
                "created_at": _now(),
            }
        ],
    }


@log_call(logger)
def load_registry() -> dict[str, Any]:
    """Load the registry, seeding instance 1 when the file is missing.

    Returns:
        The registry object. A missing or unreadable file is replaced with
        a primary-only registry and written so the status bar can find it.
    """
    path = registry_path()
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("codex instance registry unreadable path=%s error=%s", path, exc)
            raw = None
        if isinstance(raw, dict) and isinstance(raw.get("instances"), list):
            instances = [row for row in raw["instances"] if isinstance(row, dict) and row.get("id")]
            if instances:
                raw["instances"] = instances
                raw["version"] = REGISTRY_VERSION
                raw["selected"] = selected_instance_id(raw)
                return raw
            logger.warning("codex instance registry missing rows path=%s", path)
    seeded = _empty_registry()
    save_registry(seeded)
    logger.info("seeded primary Codex instance home=%s", seeded["instances"][0]["home"])
    return seeded


@log_call(logger)
def save_registry(registry: dict[str, Any]) -> None:
    """Atomically write ``registry`` to the tracker state directory.

    Args:
        registry: Object produced by :func:`load_registry` or a mutation.
    """
    path = registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(registry, indent=2, sort_keys=True) + "\n"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(path)
