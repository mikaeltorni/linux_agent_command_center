"""Read user and assistant turns from OpenCode's native SQLite session store."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import acc_native
from acc_logging_utils import get_logger

logger = get_logger(__name__)


def _opencode_database_path(env: dict[str, Any]) -> Path:
    """Return the native OpenCode SQLite store path for one launch environment.

    Parameters: env - launch environment mapping possibly locating XDG_DATA_HOME.
    Returns: candidate path to opencode/opencode.db.
    """
    print(f"env_keys={sorted(env) if isinstance(env, dict) else type(env).__name__}", file=sys.stderr)
    data_home = Path(
        str(env.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    ).expanduser()
    result = data_home / "opencode" / "opencode.db"
    print(result, file=sys.stderr)
    return result


def opencode_prompts(runtime_id: str, env: dict[str, Any]) -> list[tuple[str, list[str]]]:
    """Read user prompts from OpenCode's native SQLite session store.

    Parameters: runtime_id - exact OpenCode runtime session identifier;
        env - launch environment locating XDG_DATA_HOME/opencode/opencode.db.
    Returns: chronological user prompt text and image-source pairs.
    """
    print(f"runtime_id={runtime_id} env_keys={sorted(env) if isinstance(env, dict) else type(env).__name__}", file=sys.stderr)
    prompts = [
        (turn["text"], turn.get("_images") or [])
        for turn in opencode_conversation(runtime_id, env) if turn["role"] == "user"
    ]
    print(f"prompts=<redacted count={len(prompts)}>", file=sys.stderr)
    return prompts


def opencode_conversation(
    runtime_id: str, env: dict[str, Any], *, include_metadata: bool = False,
) -> list[dict[str, str]]:
    """Read both human and assistant text from one OpenCode SQLite session.

    Parameters: runtime_id - exact OpenCode runtime session identifier;
        env - launch environment locating XDG_DATA_HOME/opencode/opencode.db;
        include_metadata - retain per-message timestamps when recorded.
    Returns: chronological user and agent turns from v2 rows or legacy message/part rows.
    """
    print(f"runtime_id={runtime_id} env_keys={sorted(env) if isinstance(env, dict) else type(env).__name__} include_metadata={include_metadata}", file=sys.stderr)
    turns = acc_native.call(
        logger, "opencode_turns", path=str(_opencode_database_path(env)), session=str(runtime_id or ""),
    )
    if not include_metadata:
        for turn in turns:
            turn.pop("at", None)
    print(f"turns=<redacted count={len(turns)}>", file=sys.stderr)
    return turns
