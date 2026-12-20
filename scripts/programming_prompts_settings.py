"""Focused sibling module of programming_prompts.py (programming_prompts_settings).
"""
from __future__ import annotations


import json
import os
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path




def noop_log(_message: str) -> None:
    """Ignore a diagnostic when a caller does not provide a logger."""


def default_settings_path(home: Path | None = None) -> Path:
    """Return the persistent ACC settings path for ``home``."""
    return (home or Path.home()) / ".local/state/codex-agent-tracker/settings.json"


def _read_settings(path: Path) -> dict:
    """Read the persistent settings object, tolerating absent or invalid files."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def prompts_root(
    home: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> Path:
    """Resolve the programming-prompts checkout used for skill discovery.

    Args:
        home: Target home used for the default checkout location.
        environ: Optional environment mapping containing the checkout override.

    Returns:
        An absolute checkout path.
    """
    target_home = (home or Path.home()).expanduser()
    env = environ if environ is not None else os.environ
    configured = env.get("PROGRAMMING_PROMPTS_DIR", "").strip()
    return Path(configured).expanduser().resolve() if configured else (
        target_home / "projects" / DEFAULT_PROMPTS_DIR_NAME
    ).resolve()
