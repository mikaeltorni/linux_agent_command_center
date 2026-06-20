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
* Failures must be loud on stderr, never silent. The installer deploys this file
  standalone into ``~/.claude/`` without the repository's ``logging_utils``
  module, so importing it at module load time crashed the hook before ``main()``
  ran and AGENTS.md was silently never injected. Logging setup is now guarded and
  falls back to stderr so the installed copy keeps working.
"""

import logging
import os
import sys
from pathlib import Path


def _get_logger() -> logging.Logger:
    """Return a logger, preferring the project helper but never failing.

    In-repo, ``logging_utils.get_logger`` writes into the repository ``.log/``
    tree. Once the installer copies this file standalone into ``~/.claude/`` that
    module is not available, so fall back to a plain stderr logger. stdout stays
    reserved for the AGENTS.md body that Claude Code folds into the session
    context.
    """
    try:
        from logging_utils import get_logger  # type: ignore
    except Exception:
        try:
            from scripts.logging_utils import get_logger  # type: ignore
        except Exception:
            get_logger = None  # type: ignore

    if get_logger is not None:
        try:
            return get_logger(__name__)
        except Exception:
            pass

    logger = logging.getLogger(__name__)
    if not logger.handlers:
        handler = logging.StreamHandler(stream=sys.stderr)
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


def _project_root() -> Path:
    """Return the project directory Claude Code launched in."""
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR")
    return Path(project_dir).expanduser() if project_dir else Path.cwd()


def main() -> int:
    """Print the project's AGENTS.md with a header, or nothing if absent."""
    logger = _get_logger()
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
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # Never let the hook crash a session.
        print(f"load_project_agents: unexpected error: {exc}", file=sys.stderr)
        raise SystemExit(0)
