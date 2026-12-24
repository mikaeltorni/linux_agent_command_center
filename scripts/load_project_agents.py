#!/usr/bin/env python3
"""Deliver active global Claude policy startup guidance and project AGENTS.md at session start.

Claude Code natively loads global ``~/.claude/CLAUDE.md`` and, in its default
``claude-md-or-agents-md`` mode, natively loads a project's ``AGENTS.md`` when
the project has no ``CLAUDE.md``. Wiring this script to the Claude
``SessionStart`` hook provides two guarantees in Claude's plain-text system
turn:

* Emits a concise plain-text summary of active managed global policies from
  ``~/.claude/CLAUDE.md`` (including workflow and worktree startup contracts
  when selected, suppressed when ``ACC_CLAUDE_NO_SKILLS=1``).
* Ensures project ``AGENTS.md`` is always reachable without duplicating or
  overflowing large natively loaded files: when a project also ships
  ``CLAUDE.md`` (without ``@AGENTS.md``), this hook injects ``AGENTS.md``; when
  Claude Code loads ``AGENTS.md`` natively, it emits a concise path pointer
  (set ``ACC_CLAUDE_FORCE_AGENTS_HOOK=1`` to force full stdout injection).

The project root is taken from ``$CLAUDE_PROJECT_DIR`` (set by Claude Code) and
falls back to the current working directory.

Reliability rules for this hook:

* Core stdout output must never be blocked by an optional concern such as
  logging. Logging is best-effort only.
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
            f"- Workflow (`v2:workflow`): selection is the invocation — {wf_ref} is a required deliverable "
            "on every turn, including read-only questions and brief answers. On turn 1, read "
            f"{wf_ref}; if empty, write and read back the exact 4-row `## Tasks` table "
            "(`Order | Task | Status | Details` with `Investigate`, `Plan`, "
            "`Write code`, `Write documentation` and statuses `pending`/`in_progress`/`complete`/`skipped`) "
            "and 7-column `## Microsteps` table (`Step | Phase | Feature | Stage | Action | Status | Evidence`) "
            "with `Investigate` `in_progress` and `Plan` `pending` before project work or answering. "
            "In `Plan`, decide which features are independent and give those to subagents, one per repository or feature. "
            "Start each edited feature with a `3.0` worktree row. "
            "Update and read back on each phase change and before the final reply (marking inapplicable phases `skipped`)."
        )
    if worktree_enabled:
        lines.append(
            "- Worktree (`v2:worktree`): after `Plan`, before any codebase edit, create one linked worktree per feature "
            'with `WT="$PARENT/.worktrees/$PROJECT/${PROJECT}_${TYPE}-${FEATURE}"` and '
            '`BRANCH="$TYPE/${PROJECT}_${FEATURE}"` (`git -C "$LIVE" worktree add -b "$BRANCH" "$WT"`). '
            "Edit and commit in `WT`, record ``- `WT` | repository/feature`` under `## Edited worktrees` in the workflow file, "
            'deliver to the live default branch via `git merge --no-ff "$BRANCH"`, and retain the worktree/branch.'
        )
    result = "\n".join(lines) + "\n"
    print(result, file=sys.stderr)
    return result


def _project_claude_files(project_root: Path) -> tuple[Path, ...]:
    """Return existing project-level CLAUDE.md files in a project root.

    Parameters: project_root - project directory to inspect.
    Returns: tuple of existing CLAUDE.md and .claude/CLAUDE.md paths.
    """
    print(f"project_root={project_root}", file=sys.stderr)
    candidates = (project_root / "CLAUDE.md", project_root / ".claude" / "CLAUDE.md")
    result = tuple(path for path in candidates if path.is_file())
    print(result, file=sys.stderr)
    return result


def _claude_md_imports_agents(claude_files: tuple[Path, ...]) -> bool:
    """Check whether any project CLAUDE.md already imports AGENTS.md via @AGENTS.md.

    Parameters: claude_files - existing project CLAUDE.md paths to inspect.
    Returns: True if an @AGENTS.md or @./AGENTS.md reference is present, else False.
    """
    print(f"claude_files={claude_files}", file=sys.stderr)
    pattern = re.compile(r"(?:^|\s)@(?:\./)?AGENTS\.md(?:\b|$)")
    for path in claude_files:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            logger.warning("Could not read %s: %s", path, exc)
            continue
        if pattern.search(text):
            print(True, file=sys.stderr)
            return True
    print(False, file=sys.stderr)
    return False


def _project_agents_section(project_root: Path) -> str:
    """Build the SessionStart output for a project's AGENTS.md file.

    Injects the full body when a project also defines CLAUDE.md without
    importing @AGENTS.md (or when ACC_CLAUDE_FORCE_AGENTS_HOOK is truthy).
    Otherwise emits a concise pointer because Claude Code natively loads
    AGENTS.md without needing duplicate hook stdout.

    Parameters: project_root - project directory to inspect.
    Returns: formatted section string, or empty string when AGENTS.md is absent or unreadable.
    """
    print(f"project_root={project_root}", file=sys.stderr)
    agents_file = project_root / "AGENTS.md"
    if not agents_file.is_file():
        logger.debug("No AGENTS.md found at %s; nothing to inject", agents_file)
        print("", file=sys.stderr)
        return ""
    force_hook = os.environ.get("ACC_CLAUDE_FORCE_AGENTS_HOOK", "").strip().lower() in _TRUTHY
    project_claude_files = _project_claude_files(project_root)
    inject_body = force_hook or (
        bool(project_claude_files) and not _claude_md_imports_agents(project_claude_files)
    )
    if not inject_body:
        pointer = (
            f"Project instructions: `{agents_file}` "
            "(loaded natively by Claude Code; read it directly with Read if exact rules are needed).\n"
        )
        print(pointer, file=sys.stderr)
        return pointer
    try:
        body = agents_file.read_text(encoding="utf-8")
    except OSError as exc:
        # A hook must never break a session over an unreadable file.
        logger.warning("Could not read %s: %s", agents_file, exc)
        print("", file=sys.stderr)
        return ""
    result = "# AGENTS.md (shared with Codex — single source of truth)\n\n" + body
    print(result, file=sys.stderr)
    return result


def main() -> int:
    """Print active global startup policies and project AGENTS.md guidance to stdout.

    Parameters: none.
    Returns: process exit code 0.
    """
    print("parameters=none", file=sys.stderr)
    sections: list[str] = []
    global_summary = _global_policy_summary()
    if global_summary:
        sections.append(global_summary)
    project_section = _project_agents_section(_project_root())
    if project_section:
        sections.append(project_section)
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
