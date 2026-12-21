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
import re
import sys
from pathlib import Path

try:
    from acc_logging_utils import get_logger
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger

logger = get_logger(__name__)

_GLOBAL_START = "<!-- programming-prompts:global-instructions:start -->"
_GLOBAL_END = "<!-- programming-prompts:global-instructions:end -->"
_TRUTHY = frozenset({"1", "true", "yes", "y", "on"})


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


def _claude_config_dir() -> Path:
    """Return the active Claude configuration directory.

    Parameters: none.
    Returns: expanded Path from CLAUDE_CONFIG_DIR or ~/.claude.
    """
    print("parameters=none", file=sys.stderr)
    configured = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    result = Path(configured).expanduser() if configured else Path.home() / ".claude"
    print(result, file=sys.stderr)
    return result


def _selected_global_policies(claude_md: Path) -> tuple[str, ...]:
    """Read managed selected policy keys from a global CLAUDE.md file.

    Parameters: claude_md - path to the global CLAUDE.md instruction file.
    Returns: ordered tuple of policy keys listed in the managed global-instructions block.
    """
    print(f"claude_md={claude_md}", file=sys.stderr)
    if not claude_md.is_file():
        print((), file=sys.stderr)
        return ()
    try:
        text = claude_md.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning("Could not read %s: %s", claude_md, exc)
        print((), file=sys.stderr)
        return ()
    if _GLOBAL_START not in text or _GLOBAL_END not in text:
        print((), file=sys.stderr)
        return ()
    block = text.split(_GLOBAL_START, 1)[1].split(_GLOBAL_END, 1)[0]
    policies = tuple(re.findall(r"(?m)^-\s+`([^`]+)`\s*$", block))
    print(policies, file=sys.stderr)
    return policies


def _global_policy_summary() -> str:
    """Build a concise plain-text startup summary for active global Claude policies.

    SessionStart hook stdout lands in Claude Code's system turn rather than the
    user-message system-reminder block, keeping these rules plain text even
    when a token-saving proxy compresses large user-message reminders.

    Parameters: none.
    Returns: formatted Markdown summary string, or empty string when disabled or absent.
    """
    print("parameters=none", file=sys.stderr)
    if os.environ.get("ACC_CLAUDE_NO_SKILLS", "").strip().lower() in _TRUTHY:
        print("", file=sys.stderr)
        return ""
    claude_dir = _claude_config_dir()
    claude_md = claude_dir / "CLAUDE.md"
    policies = _selected_global_policies(claude_md)
    if not policies:
        print("", file=sys.stderr)
        return ""
    lines = [
        "# Global Claude policies active for this session",
        f"Authoritative global instructions: `{claude_md}` (skills directory: `{claude_dir / 'skills'}`).",
        "Selected policies: " + ", ".join(f"`{policy}`" for policy in policies) + ".",
        "Follow every selected policy in full. Read the relevant section in "
        f"`{claude_md}` or `{claude_dir / 'skills'}/<skill>/SKILL.md` whenever exact syntax or rules matter.",
    ]
    workflow_enabled = any(policy in {"workflow", "v2:workflow"} for policy in policies)
    worktree_enabled = any(policy in {"worktree", "v2:worktree"} for policy in policies)
    if workflow_enabled:
        workflow_file = os.environ.get("ACC_WORKFLOW_FILE", "").strip()
        wf_ref = f"`{workflow_file}`" if workflow_file else "`$ACC_WORKFLOW_FILE`"
        lines.append(
            f"- Workflow (`v2:workflow`): selection is the invocation. On turn 1, read {wf_ref}; "
            "if empty, write and read back the exact 5-row `## Tasks` table "
            "(`Order | Task | Status | Details` with `Investigate`, `Plan`, `Establish worktree`, "
            "`Write code`, `Write documentation` and statuses `pending`/`in_progress`/`complete`/`skipped`) "
            "and 7-column `## Microsteps` table (`Step | Phase | Feature | Stage | Action | Status | Evidence`) "
            "with `Investigate` `in_progress` and `Plan` `pending` before project work. Update on each phase change."
        )
    if worktree_enabled:
        lines.append(
            "- Worktree (`v2:worktree`): after `Plan`, before any codebase edit, create a linked worktree "
            'with `WT="$PARENT/.worktrees/$PROJECT/${PROJECT}_${TYPE}-${FEATURE}"` and '
            '`BRANCH="$TYPE/${PROJECT}_${FEATURE}"` (`git -C "$LIVE" worktree add -b "$BRANCH" "$WT"`). '
            "Edit and commit in `WT`, record `WT` under `## Edited worktrees` in the workflow file, "
            'deliver to the live default branch via `git merge --no-ff "$BRANCH"`, and retain the worktree/branch.'
        )
    result = "\n".join(lines) + "\n"
    print(result, file=sys.stderr)
    return result


def main() -> int:
    """Print active global startup policies and project AGENTS.md to stdout.

    Parameters: none.
    Returns: process exit code 0.
    """
    print("parameters=none", file=sys.stderr)
    sections: list[str] = []
    global_summary = _global_policy_summary()
    if global_summary:
        sections.append(global_summary)
    agents_file = _project_root() / "AGENTS.md"
    if agents_file.is_file():
        try:
            body = agents_file.read_text(encoding="utf-8")
        except OSError as exc:
            # A hook must never break a session over an unreadable file.
            logger.warning("Could not read %s: %s", agents_file, exc)
        else:
            sections.append(
                "# AGENTS.md (shared with Codex — single source of truth)\n\n" + body
            )
    else:
        logger.debug("No AGENTS.md found at %s; nothing to inject", agents_file)
    if sections:
        sys.stdout.write("\n".join(sections))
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
