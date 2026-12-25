"""scripts/session_worktree.py — evidence slice.
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from acc_logging_utils import get_logger, log_call
from scan_pass import once_per_pass




def _provider_worktree_evidence(
    kind: str,
    files: Iterable[Path],
    *,
    tail_only: bool,
    loader: Any = None,
) -> tuple[Counter[str], dict[str, int]]:
    """Count provider tool records per linked root and retain recency order.

    Parameters: kind - normalized provider kind; files - transcript file paths;
        tail_only - whether to scan only bounded file tails; loader - optional record loader.
    Returns: tuple of per-root hit counts and last-seen sequence index per root.
    """
    print(
        f"kind={kind} files={files} tail_only={tail_only} loader={loader}",
        file=sys.stderr,
    )
    counts: Counter[str] = Counter()
    last_seen: dict[str, int] = {}
    sequence = 0
    # Transcripts repeat a few paths thousands of times; resolve each once per scan.
    resolved: dict[str, str] = {}
    load = loader or _jsonl_records
    for record in load(files, tail_only=tail_only):
        sequence += 1
        if kind == "claude":
            values: list[Any] = list(_claude_tool_inputs(record))
            cwd = record.get("cwd")
            if isinstance(cwd, str):
                values.append(cwd)
        elif kind == "vibe":
            values = list(_vibe_tool_inputs(record))
        elif kind == "antigravity":
            values = _antigravity_tool_inputs(record)
        else:
            values = list(_grok_tool_inputs(record))
        for root in _record_linked_roots(values, resolved):
            counts[root] += 1
            last_seen[root] = sequence
    result = (counts, last_seen)
    print(result, file=sys.stderr)
    return result


def _dominant_root(counts: Counter[str], last_seen: dict[str, int]) -> str:
    """Return the most frequent linked root, resolving ties by latest record."""
    if not counts:
        return ""
    return max(counts, key=lambda root: (counts[root], last_seen.get(root, -1)))


def _latest_root(last_seen: dict[str, int]) -> str:
    """Return the linked root from the newest matching provider record."""
    if not last_seen:
        return ""
    return max(last_seen, key=last_seen.__getitem__)


def _tail_evidence(
    normalized: str,
    key: tuple[str, str, str, str],
    files: list[Path],
    loader: Any = None,
) -> tuple[Counter[str], dict[str, int]]:
    """Merge tail evidence, rereading only transcripts whose size or mtime changed.

    Parameters: normalized - normalized provider kind; key - session cache key;
        files - previously scanned transcripts, oldest first; loader - optional record loader.
    Returns: merged (counts, last_seen) evidence for worktrees that still exist.
    """
    print(
        f"normalized={normalized} key={key} file_count={len(files)} loader={loader}",
        file=sys.stderr,
    )
    previous = _TAIL_EVIDENCE.get(key, {})
    current: dict[str, tuple[tuple[int, int], dict[str, int], dict[str, int]]] = {}
    counts: Counter[str] = Counter()
    last_seen: dict[str, int] = {}
    offset = 0
    for path in files:
        try:
            # Stat before reading so a concurrent append forces another read.
            stat = path.stat()
        except OSError as exc:
            logger.debug("transcript stat failed path=%s: %s", path, exc)
            continue
        signature = (stat.st_mtime_ns, stat.st_size)
        entry = previous.get(str(path))
        if entry is None or entry[0] != signature:
            file_counts, file_seen = _provider_worktree_evidence(
                normalized, [path], tail_only=True, loader=loader,
            )
            entry = (signature, dict(file_counts), file_seen)
        current[str(path)] = entry
        for root, sequence in entry[2].items():
            if linked_worktree_root(root) != root:
                continue
            counts[root] += entry[1][root]
            last_seen[root] = offset + sequence
        offset += max(entry[2].values(), default=0)
    _TAIL_EVIDENCE[key] = current
    result = (counts, last_seen)
    print(result, file=sys.stderr)
    return result


def _scan_provider_files(
    normalized: str,
    key: tuple[str, str, str, str],
    files: list[Path],
) -> tuple[Counter[str], dict[str, int]]:
    """Cold-scan new transcript files while refreshing previously scanned files by tail.

    Parameters: normalized - normalized provider kind; key - session cache key;
        files - ordered transcript files for the session and any owned subagents.
    Returns: merged (counts, last_seen) evidence across all files.
    """
    print(f"normalized={normalized} key={key} file_count={len(files)}", file=sys.stderr)
    loader = _vibe_json_records if normalized == "vibe" else None
    tail_only = _scan_tail_only(key) if files else False
    if not tail_only:
        _SCANNED_FILES[key] = {str(path) for path in files}
        result = _provider_worktree_evidence(
            normalized, files, tail_only=False, loader=loader,
        )
        print(result, file=sys.stderr)
        return result
    scanned_paths = _SCANNED_FILES.setdefault(key, set())
    seen_files = [path for path in files if str(path) in scanned_paths]
    fresh_files = [path for path in files if str(path) not in scanned_paths]
    counts, last_seen = _tail_evidence(normalized, key, seen_files, loader)
    if fresh_files:
        offset = max(last_seen.values(), default=0)
        fresh_counts, fresh_seen = _provider_worktree_evidence(
            normalized, fresh_files, tail_only=False, loader=loader,
        )
        counts.update(fresh_counts)
        for root_path, seq in fresh_seen.items():
            last_seen[root_path] = offset + seq
        scanned_paths.update(str(path) for path in fresh_files)
    result = (counts, last_seen)
    print(result, file=sys.stderr)
    return result


@once_per_pass(lambda kind, session_id, project_path, codex_home="": (kind, session_id, project_path, codex_home))
@log_call(logger)
def latest_worktree_for_kind(
    kind: str,
    session_id: str,
    project_path: str,
    codex_home: str = "",
) -> str:
    """Return the latest valid linked worktree for any tracked agent kind.

    Thin wrapper delegating to _latest_worktree_for_kind_impl.
    Parameters: kind, session_id, project_path, codex_home.
    Returns: the _latest_worktree_for_kind_impl result.
    """
    print(f"kind={kind}, session_id={session_id}, project_path={project_path}, codex_home={codex_home}", file=sys.stderr)
    _result = _latest_worktree_for_kind_impl(kind, session_id, project_path, codex_home)
    print(_result, file=sys.stderr)
    return _result

def _latest_worktree_for_kind_impl(
    kind: str,
    session_id: str,
    project_path: str,
    codex_home: str = "",
) -> str:
    """Return the latest valid linked worktree for any tracked agent kind.

    Codex-style agents resolve through rollout tool *inputs*: explicit
    ``workdir`` values, exec command text, and apply-patch / file-path
    arguments. Command stdout is ignored. Claude uses both per-record
    ``cwd`` and structured Bash/Read/Edit tool inputs because its TUI cwd
    may remain pinned to the launch checkout. Grok uses only structured
    tool-call inputs, never pasted chat text or command output. When ACC binds
    a Grok subagent id (plan-writer, etc.), parent implementer transcripts are
    scanned as well so goal sessions still publish linked worktrees.
    Antigravity scans ``PLANNER_RESPONSE`` ``tool_calls`` arguments from
    ``transcript_full.jsonl`` (falling back to ``transcript.jsonl``) and
    ignores chat text, thinking, and tool outputs. Every
    candidate must resolve to a live linked Git worktree, but it may belong to
    a sibling owner repository after setup-family routing.

    The first lookup scans every transcript line. Later calls in the same
    tracker process read bounded tails and retain the last selected worktree,
    avoiding repeated multi-megabyte scans without losing older evidence.

    Parameters: kind - ACC agent kind (codex, claude, grok, vibe, antigravity, ...);
        session_id - runtime session id recorded for the ACC launch;
        project_path - original repository root recorded for the ACC launch;
        codex_home - Codex or Vibe home override, unused for other kinds.
    Returns: an absolute worktree path, falling back to project_path when no
        valid worktree is found in the session's records.
    """
    print(
        f"kind={kind} session_id={session_id} project_path={project_path} codex_home={codex_home}",
        file=sys.stderr,
    )
    normalized = (kind or "").strip().lower()
    if normalized not in _PROVIDER_TRANSCRIPT_KINDS:
        result = latest_worktree_for_session(session_id, project_path, codex_home)
        print(result, file=sys.stderr)
        return result
    fallback = Path(project_path).expanduser()
    try:
        fallback = fallback.resolve()
    except OSError:
        pass
    provider_home = _provider_home_for_kind(normalized, codex_home)
    if normalized == "claude":
        files = _claude_session_files(session_id, provider_home)
    elif normalized == "vibe":
        files = _vibe_session_files(session_id, provider_home)
    elif normalized == "antigravity":
        files = _antigravity_session_files(session_id, provider_home)
    else:
        files = _grok_session_files(session_id, provider_home)
    key = _session_cache_key(normalized, session_id, str(fallback), provider_home)
    # Do not consume the cold full scan while a newly registered provider id
    # has no transcript file yet. Newly discovered subagent files after the
    # first scan still get one complete cold scan before tail-bounded refreshes.
    counts, last_seen = _scan_provider_files(normalized, key, files)
    minimum_hits = 2 if normalized == "grok" else 1
    _remember_all_worktrees(key, (root for root, hits in counts.items() if hits >= minimum_hits))
    # Claude, Vibe, and Antigravity tool records are sequenced and
    # provider-owned, so the newest linked target represents a deliberate move.
    # Grok streams noisier tool updates and retains the repeated/dominant-root
    # requirement.
    selected = (
        _latest_root(last_seen)
        if normalized in _SEQUENCED_PROVIDER_KINDS
        else _dominant_root(counts, last_seen)
    )
    if selected and counts[selected] >= minimum_hits:
        source = f"{normalized}-structured-tool-log"
        if normalized == "grok":
            parents = _grok_parent_session_ids(session_id, provider_home)
            if parents:
                source = "grok-parent-structured-tool-log"
        result = _remember_worktree(
            key,
            selected,
            source=source,
        )
        print(result, file=sys.stderr)
        return result
    cached = _cached_worktree(key)
    if cached:
        print(cached, file=sys.stderr)
        return cached
    result = str(fallback)
    print(result, file=sys.stderr)
    return result
