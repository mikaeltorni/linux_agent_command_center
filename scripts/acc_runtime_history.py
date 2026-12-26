"""Read trustworthy timing records from local CLI histories.

The native library reads whole histories and keeps the results of unchanged ones.
"""
from __future__ import annotations

import json
import logging
import math
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path

import acc_native
from acc_token_usage import parse_timestamp, resolve_usage_home

logger = logging.getLogger(__name__)
Span = tuple[str, float, float]


def _call(action: str, **fields: object) -> object:
    """Call one recovery action. Parameters: action - helper name; fields - operands. Returns: decoded result."""
    print(f"action={action} fields={sorted(fields)}", file=sys.stderr)
    try:
        result = acc_native.call(logger, "runtime_recovery", action=action, **fields)
    except RuntimeError as error:
        print(f"error_type={type(error).__name__}", file=sys.stderr)
        message = str(error)
        prefix = "native runtime_recovery failed: "
        if message.startswith(prefix):
            raise RuntimeError(message[len(prefix):]) from error
        raise
    print(f"result_type={type(result).__name__}", file=sys.stderr)
    return result


def timed_records(path: Path, markers: tuple[bytes, ...]) -> Iterator[dict]:
    """Read matching JSONL records without decoding unrelated transcript lines.

    Parameters: path - local transcript; markers - strings marking relevant lines.
    Returns: iterator of decoded record objects, skipping malformed lines.
    """
    print(f"path={path} markers={markers}")
    with path.open("rb") as rows:
        for line in rows:
            if not any(marker in line for marker in markers):
                continue
            try:
                row = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if isinstance(row, dict):
                yield row
    print(None)


def timestamp(value: object) -> float | None:
    """Convert the native time and reject unrepresentable epochs.

    Parameters: value - ISO date-time or native seconds/milliseconds.
    Returns: Unix seconds for a valid time or None.
    """
    print(f"value={value}")
    parsed = parse_timestamp(value)
    result = parsed if parsed is not None and math.isfinite(parsed) and 0 < parsed < 32_503_680_000 else None
    print(result)
    return result


def claude_turn_can_continue(session_id: str, claude_home: str, requested_ns: int, boot_ns: int) -> bool:
    """Check Claude continuation. Parameters: session_id - conversation; claude_home - config home; requested_ns - receipt; boot_ns - boot. Returns: whether work may continue."""
    print(f"session_id={session_id} requested_ns={requested_ns} boot_ns={boot_ns}", file=sys.stderr)
    from session_worktree import _claude_session_files
    files = _claude_session_files(session_id, claude_home)
    result = _call("claude_turn_can_continue", session_id=session_id, requested_ns=requested_ns,
        boot_ns=boot_ns, files=[str(path) for path in files])
    print(result, file=sys.stderr)
    return result


def cline_local_session_exists(session_id: str, database: Path, sessions: Path) -> bool:
    """Check one Cline conversation. Parameters: session_id - native ID; database - index; sessions - manifests. Returns: whether a top-level conversation exists."""
    print(f"session_id={session_id} database={database}", file=sys.stderr)
    result = _call("cline_local_session_exists", session_id=session_id,
        database=str(database), sessions=str(sessions))
    print(result, file=sys.stderr)
    return result


def vibe_projection_is_subagent(data: dict) -> bool:
    """Check a Vibe projection. Parameters: data - decoded projection. Returns: whether its session has a parent."""
    print(f"data_type={type(data).__name__}", file=sys.stderr)
    result = _call("vibe_projection_is_subagent", data=data)
    print(result, file=sys.stderr)
    return result


def opencode_session_database(data_home: str) -> Path:
    """Locate OpenCode's database. Parameters: data_home - saved XDG root or empty. Returns: the native SQLite path."""
    print(f"data_home={data_home}", file=sys.stderr)
    result = Path(_call("opencode_session_database", data_home=data_home))
    print(result, file=sys.stderr)
    return result


def opencode_recovery_turn_state(path: Path, session_id: str, turn_id: str, boot_ns: int) -> tuple[str, int]:
    """Read OpenCode recovery state. Parameters: path - database; session_id - session; turn_id - user message; boot_ns - boot. Returns: state and end ns."""
    print(f"session_id={session_id} turn_id={turn_id} boot_ns={boot_ns}", file=sys.stderr)
    result = tuple(_call("opencode_recovery_turn_state", path=str(path), session_id=session_id,
        turn_id=turn_id, boot_ns=boot_ns))
    print(result, file=sys.stderr)
    return result


def _native_spans(operation: str, **fields: object) -> list[Span]:
    """Ask the native library for working periods.

    Parameters: operation - library operation; fields - its inputs.
    Returns: turn names with start and end epochs; raises OSError for an unreadable history.
    """
    print(f"operation={operation} fields={sorted(fields)}", file=sys.stderr)
    try:
        result = [tuple(span) for span in acc_native.call(logger, operation, **fields)]
    except RuntimeError as exc:
        raise OSError(str(exc)) from exc
    print(f"spans={len(result)}", file=sys.stderr)
    return result


def source_spans(kind: str, path: Path) -> list[Span]:
    """Read the working periods of one history without waits for answers and rate limits.

    Parameters: kind - ACC harness; path - its transcript or status journal.
    Returns: closed periods in recorded order.
    """
    print(f"kind={kind} path={path}", file=sys.stderr)
    result = _native_spans("source_spans", kind=kind, path=str(path))
    print(f"spans={len(result)}", file=sys.stderr)
    return result


def vibe_turn_spans(turn: str, start: float, end: float, journals: Iterable[Path]) -> list[Span]:
    """Cut the waits for answers out of one Vibe turn.

    Parameters: turn - native turn ID; start - turn start; end - turn end; journals - session journals in order.
    Returns: closed periods in order.
    """
    print(f"turn={turn} start={start} end={end}", file=sys.stderr)
    result = _native_spans("turn_spans", turn=turn, start=start, end=end, journals=[str(path) for path in journals])
    print(f"spans={len(result)}", file=sys.stderr)
    return result


def collect_runtime_spans(home: Path | None, state_dir: Path) -> list[tuple[str, Span]]:
    """Read the working periods of all harnesses, scanning only changed histories.

    Parameters: home - optional fixture history root; state_dir - private tracker state.
    Returns: each period once with its harness.
    """
    print(f"home={home} state_dir={state_dir}", file=sys.stderr)
    spans = _native_spans("runtime_spans", home=str(resolve_usage_home(home)), state=str(state_dir))
    result = [(kind, (identity, start, end)) for kind, identity, start, end in spans]
    print(f"spans={len(result)}", file=sys.stderr)
    return result
