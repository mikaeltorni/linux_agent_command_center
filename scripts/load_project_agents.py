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

Reliability rules for this hook:

* The core job (printing ``AGENTS.md`` to stdout) must never be blocked by an
  optional concern such as logging. Logging is best-effort only.
* Failures must be loud on stderr, never silent. The installer deploys
  ``acc_logging_utils.py`` beside this hook so diagnostics still route through the
  repository's centralized logging module when installed into ``~/.claude/``.
"""

import os
import sys
from pathlib import Path

try:
    from acc_logging_utils import get_logger
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger

logger = get_logger(__name__)


def _project_root() -> Path:
    """Return the project directory Claude Code launched in.

    Parameters: none.
    Returns: expanded Path from CLAUDE_PROJECT_DIR or the current working directory.
    """
    print("parameters=none", file=sys.stderr)
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR")
    result = Path(project_dir).expanduser() if project_dir else Path.cwd()
    print(result, file=sys.stderr)
    return result


def main() -> int:
    """Print the project's AGENTS.md with a header, or nothing if absent.

    Parameters: none.
    Returns: process exit code 0.
    """
    print("parameters=none", file=sys.stderr)
    agents_file = _project_root() / "AGENTS.md"
    if not agents_file.is_file():
        logger.debug("No AGENTS.md found at %s; nothing to inject", agents_file)
        print(0, file=sys.stderr)
        return 0
    try:
        body = agents_file.read_text(encoding="utf-8")
    except OSError as exc:
        # A hook must never break a session over an unreadable file.
        logger.warning("Could not read %s: %s", agents_file, exc)
        print(0, file=sys.stderr)
        return 0
    sys.stdout.write(
        "# AGENTS.md (shared with Codex — single source of truth)\n\n" + body
    )
    print(0, file=sys.stderr)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # Never let the hook crash a session.
        print(f"load_project_agents: unexpected error: {exc}", file=sys.stderr)
        raise SystemExit(0)
