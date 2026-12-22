"""scripts/acc_token_usage.py — vibe slice.
"""
from __future__ import annotations


import json
import math
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence




def _vibe_segment_samples(path: Path) -> tuple[tuple[float, int, int, int], ...]:
    """Extract cumulative token-usage samples from one Vibe journal segment.

    Only ``projection_delta`` lines containing ``"tokenUsage"`` are decoded;
    each carries the session-wide cumulative counters plus the session's
    ``updatedAt`` millisecond timestamp.

    Parameters: path - one ``journal/*.jsonl`` segment of a Vibe session.
    Returns: tuples of ``(epoch seconds, sequence, outputTokens, totalTokens)``.
    """
    print(f"path={path}")
    from acc_runtime_history import timed_records

    samples: list[tuple[float, int, int, int]] = []
    for row in timed_records(path, (b'"tokenUsage"',)):
        sequence = row.get("sequence")
        payload = row.get("payload") or {}
        deltas = payload.get("delta") if isinstance(payload, dict) else None
        if not isinstance(deltas, list):
            continue
        for delta in deltas:
            state = delta.get("state") if isinstance(delta, dict) else None
            session = state.get("session") if isinstance(state, dict) else None
            usage = session.get("tokenUsage") if isinstance(session, dict) else None
            if not isinstance(usage, dict):
                continue
            at = parse_timestamp(session.get("updatedAt")) if isinstance(session, dict) else None
            total = usage.get("totalTokens")
            output = usage.get("outputTokens")
            if at is None or not math.isfinite(at):
                continue
            if not isinstance(total, int) or isinstance(total, bool) or total < 0:
                continue
            if not isinstance(output, int) or isinstance(output, bool) or output < 0:
                output = 0
            samples.append((at, sequence if isinstance(sequence, int) else 0, output, total))
    result = tuple(samples)
    print(result)
    return result


def _vibe_session_project(session_dir: Path) -> str:
    """Read one Vibe session's working directory from its meta document.

    Parameters: session_dir - session root holding ``meta.json`` and ``journal/``.
    Returns: normalized project path, or an empty string when unreadable.
    """
    print(f"session_dir={session_dir}")
    try:
        meta = json.loads((session_dir / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = None
    environment = meta.get("environment") if isinstance(meta, dict) else None
    cwd = environment.get("working_directory") if isinstance(environment, dict) else None
    result = project_key(cwd)
    print(result)
    return result


def _vibe_session_increments(session_dir: Path) -> tuple[TokenIncrement, ...]:
    """Convert one Vibe session's cumulative journal counters into deltas.

    ``outputTokens`` deltas measure generation (the rate metric, matching
    Codex) while ``totalTokens`` deltas carry processed usage. Subagent
    ``child-*`` sessions are skipped like in ``acc_runtime_history`` because
    their parent turn already covers them.

    Parameters: session_dir - one directory under ``~/.vibe/logs/session``.
    Returns: timestamped increments with harness ``vibe`` (generation deltas
        in ``tokens``, processed deltas in ``processed_tokens``).
    """
    print(f"session_dir={session_dir}")
    if session_dir.name.startswith("child-"):
        print(tuple())
        return tuple()
    journal_dir = session_dir / "journal"
    samples: list[tuple[float, int, int, int]] = []
    for segment in sorted(journal_dir.glob("*.jsonl")):
        samples.extend(_cached_file(segment, lambda current=segment: _vibe_segment_samples(current)))
    samples.sort(key=lambda item: (item[0], item[1]))
    project = _vibe_session_project(session_dir)
    source = str(journal_dir)
    increments: list[TokenIncrement] = []
    previous_total = 0
    previous_output = 0
    for at, _sequence, output, total in samples:
        if total > previous_total:
            generated = output - previous_output if output >= previous_output else output
            increments.append(
                TokenIncrement(at, max(generated, 0), "vibe", project, source, total - previous_total)
            )
        previous_total = max(previous_total, total)
        previous_output = max(previous_output, output)
    result = tuple(increments)
    print(result)
    return result


def _cached_file(
    path: Path, loader: Callable[[], tuple[Any, ...]],
) -> tuple[Any, ...]:
    """Return parsed rows for ``path``, reusing an mtime/size cache.

    A SQLite ``-wal`` companion is part of the cache key because write-ahead
    commits change it without touching the main database file.

    Parameters: path - history file or SQLite database; loader - parser for that file.
    Returns: the cached or freshly loaded rows, or an empty tuple when missing.
    """
    print(f"path={path} loader={loader}")
    try:
        stat = path.stat()
    except OSError as error:
        logger.debug("token history missing path=%s: %s", path, error)
        print(tuple())
        return tuple()
    try:
        wal = path.with_name(path.name + "-wal").stat()
        version = (stat.st_mtime, stat.st_size, wal.st_mtime, wal.st_size)
    except OSError:
        version = (stat.st_mtime, stat.st_size)
    key = str(path.resolve())
    cached = _FILE_CACHE.get(key)
    if cached is not None and cached[0] == version:
        print(f"cached rows={len(cached[1])}")
        return cached[1]
    increments = loader()
    _FILE_CACHE[key] = (version, increments)
    print(f"loaded rows={len(increments)}")
    return increments
