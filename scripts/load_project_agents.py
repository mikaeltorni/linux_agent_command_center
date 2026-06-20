#!/usr/bin/env python3
"""Inject the project's AGENTS.md into Claude Code at session start.

Codex reads ``AGENTS.md`` natively, but Claude Code only auto-loads
``CLAUDE.md``. Wiring this script to the Claude ``SessionStart`` hook gives both
tools a single source of truth: whatever ``AGENTS.md`` the current project ships
is printed to stdout, and Claude Code adds a hook's stdout to the session
context. Projects without an ``AGENTS.md`` print nothing and cost nothing.

The project root is taken from ``$CLAUDE_PROJECT_DIR`` (set by Claude Code) and
falls back to the current working directory, so the correct per-project file is
loaded without any per-project configuration or symlink.
"""

import os
import sys
from pathlib import Path

try:
    from logging_utils import get_logger
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.logging_utils import get_logger

# Logs to the repository ``.log/`` tree (and stderr); stdout stays reserved for
# the AGENTS.md body that Claude Code folds into the session context.
logger = get_logger(__name__)


def _project_root() -> Path:
    """Return the project directory Claude Code launched in."""
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR")
    return Path(project_dir).expanduser() if project_dir else Path.cwd()


def main() -> int:
    """Print the project's AGENTS.md with a header, or nothing if absent."""
    agents_file = _project_root() / "AGENTS.md"
    if not agents_file.is_file():
        logger.debug("No AGENTS.md found at %s; nothing to inject", agents_file)
        return 0
    try:
        body = agents_file.read_text(encoding="utf-8")
    except OSError as exc:
        # A hook must never break a session over an unreadable file.
        logger.warning("Could not read %s: %s", agents_file, exc)
        return 0
    sys.stdout.write(
        "# AGENTS.md (shared with Codex — single source of truth)\n\n" + body
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
