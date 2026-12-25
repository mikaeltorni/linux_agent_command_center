"""scripts/session_worktree.py — lookups answered by the native library.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Iterable

import acc_native
from acc_logging_utils import log_call
from scan_pass import once_per_pass


@once_per_pass(str)
def linked_worktree_root(path: str | Path) -> str:
    """Return the linked Git worktree root containing ``path``.

    The worktree may belong to another repository than the launch directory.

    Parameters: path - absolute file or directory, which need not exist.
    Returns: the resolved root, or "" for a main checkout, a submodule or a path outside Git.
    """
    print(f"path={path}", file=sys.stderr)
    result = acc_native.call(logger, "worktree_root", path=str(path))
    print(result, file=sys.stderr)
    return result


@once_per_pass(lambda kind, session_id, project_path, codex_home="": (kind, session_id, project_path, codex_home))
@log_call(logger)
def latest_worktree_for_kind(kind: str, session_id: str, project_path: str, codex_home: str = "") -> str:
    """Return the linked worktree a session works in now.

    Only inputs of executed tool calls count, never chat text or command output.
    The first lookup reads whole transcripts, later ones only their ends.

    Parameters: kind - ACC agent kind; session_id - native session id;
        project_path - launch directory; codex_home - Codex or Vibe home, unused for other kinds.
    Returns: an absolute worktree path, or the resolved project path when there is none.
    """
    print(f"kind={kind} session_id={session_id} project_path={project_path} codex_home={codex_home}", file=sys.stderr)
    result = acc_native.call(logger, "latest_worktree", kind=kind or "", session=session_id or "",
                             project=str(project_path), home=str(codex_home or ""))
    print(result, file=sys.stderr)
    return result


@once_per_pass(lambda kind, session_id, project_path, codex_home="": (kind, session_id, project_path, codex_home))
@log_call(logger)
def linked_worktrees_for_kind(kind: str, session_id: str, project_path: str, codex_home: str = "") -> list[str]:
    """Return every live linked worktree a session used, including its launch directory.

    Parameters: kind - ACC agent kind; session_id - native session id;
        project_path - launch directory; codex_home - Codex or Vibe home, unused for other kinds.
    Returns: sorted absolute roots, empty when the session never left a main checkout.
    """
    print(f"kind={kind} session_id={session_id} project_path={project_path} codex_home={codex_home}", file=sys.stderr)
    result = acc_native.call(logger, "linked_worktrees", kind=kind or "", session=session_id or "",
                             project=str(project_path), home=str(codex_home or ""))
    print(result, file=sys.stderr)
    return result


def _transcripts(kind: str, session_id: str, home: str) -> list[Path]:
    """Find the transcript files of one session.

    Parameters: kind - transcript kind; session_id - native session id; home - CLI home, or "" for its default.
    Returns: the files in the library's order.
    """
    print(f"kind={kind} session_id={session_id} home={home}", file=sys.stderr)
    found = acc_native.call(logger, "session_files", kind=kind, session=session_id or "", home=str(home or ""))
    result = [Path(path) for path in found]
    print(result, file=sys.stderr)
    return result


def _session_files(session_id: str, codex_home: str) -> list[Path]:
    """Return the Codex rollouts of a session.

    Parameters: session_id - native session id; codex_home - saved account home.
    Returns: the files, newest first.
    """
    print(f"session_id={session_id} codex_home={codex_home}", file=sys.stderr)
    result = _transcripts("codex", session_id, codex_home)
    print(result, file=sys.stderr)
    return result


@once_per_pass(lambda session_id, claude_home="": (session_id, claude_home))
def _claude_session_files(session_id: str, claude_home: str = "") -> list[Path]:
    """Return the transcripts of a Claude session and its subagents.

    Parameters: session_id - native session id; claude_home - optional config home.
    Returns: the files, oldest first.
    """
    print(f"session_id={session_id} claude_home={claude_home}", file=sys.stderr)
    result = _transcripts("claude", session_id, claude_home)
    print(result, file=sys.stderr)
    return result


def _grok_session_files(session_id: str, grok_home: str = "") -> list[Path]:
    """Return the histories of a Grok session and of the sessions that started it.

    Parameters: session_id - native session id; grok_home - optional Grok home.
    Returns: the files, oldest first.
    """
    print(f"session_id={session_id} grok_home={grok_home}", file=sys.stderr)
    result = _transcripts("grok", session_id, grok_home)
    print(result, file=sys.stderr)
    return result


def _vibe_session_files(session_id: str, vibe_home: str = "") -> list[Path]:
    """Return the journals and chunks of a Vibe session and its subagents.

    Parameters: session_id - native session id; vibe_home - optional Vibe home.
    Returns: the files in reading order.
    """
    print(f"session_id={session_id} vibe_home={vibe_home}", file=sys.stderr)
    result = _transcripts("vibe", session_id, vibe_home)
    print(result, file=sys.stderr)
    return result


def _antigravity_session_files(session_id: str, antigravity_home: str = "") -> list[Path]:
    """Return the transcript of an Antigravity session.

    Parameters: session_id - native session id; antigravity_home - optional Antigravity home.
    Returns: one file, or an empty list.
    """
    print(f"session_id={session_id} antigravity_home={antigravity_home}", file=sys.stderr)
    result = _transcripts("antigravity", session_id, antigravity_home)
    print(result, file=sys.stderr)
    return result


def _antigravity_edited_worktrees(session_id: str, antigravity_home: str = "") -> tuple[str, ...]:
    """Return the linked worktrees an Antigravity session edited files in.

    Parameters: session_id - native session id; antigravity_home - optional Antigravity home.
    Returns: sorted absolute roots.
    """
    print(f"session_id={session_id} antigravity_home={antigravity_home}", file=sys.stderr)
    result = tuple(acc_native.call(logger, "antigravity_edits", session=session_id or "", home=antigravity_home))
    print(result, file=sys.stderr)
    return result


def _vibe_json_records(files: Iterable[Path], *, tail_only: bool) -> list[dict[str, Any]]:
    """Read the records of Vibe journals and chunk files.

    Parameters: files - transcripts in order; tail_only - read only the last 256 KB of each.
    Returns: the decoded JSON objects.
    """
    names = [str(path) for path in files]
    print(f"files={len(names)} tail_only={tail_only}", file=sys.stderr)
    result = acc_native.call(logger, "vibe_records", files=names, tail_only=tail_only)
    print(f"records={len(result)}", file=sys.stderr)
    return result
