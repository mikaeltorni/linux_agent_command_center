"""scripts/session_worktree.py — review slice.
"""
from __future__ import annotations


import json
import re
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable
from agent_workflow_status import assigned_workflow_path, workflow_agent_plans
from checkout_signature import checkout_signature
from worktree_behind import WorktreeBehindCache, compute_unpushed_commits

# Share the publisher's asynchronous probes so resolving a title never waits for Git.
review_commits_cache = WorktreeBehindCache(ttl_seconds=5, compute_count=compute_unpushed_commits, signature=checkout_signature)


@lru_cache(maxsize=1024)
def _declared_review_worktrees(plan: Path, revision: tuple[int, int, int]) -> tuple[tuple[str, str], ...]:
    """Parse only the dedicated edited worktree section of an ACC plan.

    Parameters: plan - exact session plan or archive; revision - identity for cached reads.
    Returns: absolute checkout paths from plain or backticked bullets, each with the feature
        named after ``|`` or an empty string.
    """
    print(f"plan={plan} revision={revision}", file=sys.stderr)
    result = []
    reading = False
    try:
        for line in plan.read_text(encoding="utf-8").splitlines():
            if line.startswith("#"):
                reading = line.strip() == "## Edited worktrees"
            elif reading and (match := re.fullmatch(
                    r"- (?:`(/[^`]+)`|(/[^`|]*[^`|\s]))(?:\s*\|\s*(\S.*))?", line.strip())):
                result.append((match[1] or match[2], match[3] or ""))
    except (OSError, UnicodeError):
        pass
    paths = tuple(result)
    print(paths, file=sys.stderr)
    return paths


_ANTIGRAVITY_EDIT_TOOLS = frozenset({"edit_file", "write_file"})


@lru_cache(maxsize=256)
def _antigravity_edited_paths(transcript: Path, revision: tuple[int, int, int]) -> tuple[str, ...]:
    """Extract target file paths edited via Antigravity write/edit tool calls.

    Parameters: transcript - Antigravity transcript JSONL file;
        revision - file stat identity (inode, mtime_ns, size) for cached reads.
    Returns: deduplicated absolute target paths passed to edit_file or write_file.
    """
    print(f"transcript={transcript} revision={revision}", file=sys.stderr)
    seen: dict[str, None] = {}
    try:
        with transcript.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                if '"PLANNER_RESPONSE"' not in line:
                    continue
                try:
                    record = json.loads(line)
                except (TypeError, ValueError):
                    continue
                if not isinstance(record, dict) or record.get("type") != "PLANNER_RESPONSE":
                    continue
                tool_calls = record.get("tool_calls")
                if not isinstance(tool_calls, list):
                    continue
                for call in tool_calls:
                    if not isinstance(call, dict) or call.get("name") not in _ANTIGRAVITY_EDIT_TOOLS:
                        continue
                    args = call.get("args")
                    if not isinstance(args, dict):
                        continue
                    for path in _absolute_paths_from_value(args.get("Path")):
                        seen.setdefault(path, None)
    except OSError as exc:
        logger.warning("antigravity edit transcript read failed path=%s: %s", transcript, exc)
    result = tuple(seen)
    print(result, file=sys.stderr)
    return result


def _antigravity_edited_worktrees(session_id: str, antigravity_home: str = "") -> tuple[str, ...]:
    """Resolve live linked Git worktrees edited by an Antigravity conversation.

    Parameters: session_id - Antigravity runtime conversation id;
        antigravity_home - optional Antigravity CLI home override.
    Returns: sorted live linked Git worktree roots with edit_file or write_file activity.
    """
    print(f"session_id={session_id} antigravity_home={antigravity_home}", file=sys.stderr)
    roots: set[str] = set()
    for transcript in _antigravity_session_files(session_id, antigravity_home):
        try:
            stat = transcript.stat()
        except OSError:
            continue
        paths = _antigravity_edited_paths(transcript, (stat.st_ino, stat.st_mtime_ns, stat.st_size))
        for raw_path in paths:
            root = linked_worktree_root(raw_path)
            if root:
                roots.add(root)
    result = tuple(sorted(roots))
    print(result, file=sys.stderr)
    return result


def workflow_review_worktrees(registry_row: dict[str, Any]) -> tuple[str, ...]:
    """Keep the latest valid edits first, then earlier unpublished work from this session.

    Checks explicit ``## Edited worktrees`` declarations in the session plan,
    its subagent plans and their archives first. For Antigravity sessions whose plan omits that
    section, falls back to linked Git worktrees targeted by ``edit_file`` or
    ``write_file`` in the session's own transcript.

    Parameters: registry_row - saved ACC session metadata.
    Returns: deduplicated linked checkouts in review order, newest turn first.
    """
    print(f"registry_row=<redacted> id={registry_row.get('id')}", file=sys.stderr)
    plan = assigned_workflow_path(registry_row)
    if plan is not None:
        archives = sorted(plan.parent.glob(f"{plan.stem}.*.previous.md"), reverse=True)
        latest = ()
        earlier = set()
        for source in (plan, *archives):
            roots = set()
            for declared in (source, *workflow_agent_plans(source)):
                try:
                    stat = declared.stat()
                except OSError:
                    continue
                rows = _declared_review_worktrees(declared, (stat.st_ino, stat.st_mtime_ns, stat.st_size))
                roots.update(path for path, _ in rows if linked_worktree_root(path) == path)
            if latest:
                earlier.update(roots)
            elif roots:
                latest = tuple(sorted(roots))
        if latest:
            earlier.difference_update(latest)
            review_commits_cache.prime(earlier)
            result = latest + tuple(path for path in sorted(earlier) if review_commits_cache.peek(path))
            print(result, file=sys.stderr)
            return result
    if str(registry_row.get("kind") or "").strip().lower() == "antigravity":
        runtime_id = str(registry_row.get("runtime_session_id") or "").strip()
        if runtime_id:
            result = _antigravity_edited_worktrees(runtime_id)
            print(result, file=sys.stderr)
            return result
    print((), file=sys.stderr)
    return ()


def workflow_worktree_features(registry_row: dict[str, Any], worktrees: tuple[str, ...]) -> dict[str, str]:
    """Name the features each reviewed worktree was established for.

    Parameters: registry_row - saved ACC session metadata; worktrees - checkouts listed for review.
    Returns: labelled checkouts mapped to their feature names, using the newest plan that labels each.
    """
    print(f"registry_row=<redacted> id={registry_row.get('id')} worktrees={worktrees}", file=sys.stderr)
    result: dict[str, str] = {}
    plan = assigned_workflow_path(registry_row) if worktrees else None
    archives = sorted(plan.parent.glob(f"{plan.stem}.*.previous.md"), reverse=True) if plan else ()
    for source in (plan, *archives) if plan else ():
        named: dict[str, list[str]] = {}
        for declared in (source, *workflow_agent_plans(source)):
            try:
                stat = declared.stat()
            except OSError:
                continue
            for path, feature in _declared_review_worktrees(
                    declared, (stat.st_ino, stat.st_mtime_ns, stat.st_size)):
                if feature and path in worktrees and feature not in named.setdefault(path, []):
                    named[path].append(feature)
        for path, features in named.items():
            if features:
                result.setdefault(path, ", ".join(features))
    print(result, file=sys.stderr)
    return result
