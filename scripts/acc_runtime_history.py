"""Read trustworthy timing records from local CLI histories.

The native library reads whole histories and keeps the results of unchanged ones.
"""
from __future__ import annotations

import json
import logging
import math
import sqlite3
import sys
from collections.abc import Iterable, Iterator
from contextlib import closing
from pathlib import Path

import acc_native
from acc_token_usage import parse_timestamp, resolve_usage_home

logger = logging.getLogger(__name__)
Span = tuple[str, float, float]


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
    """Check the saved Claude conversation for completion or a pending answer.

    Parameters: session_id - native conversation id; claude_home - saved configuration
        directory; requested_ns - ACC turn receipt time; boot_ns - current boot time.
    Returns: whether the transcript permits continuing the recorded work.
    """
    print(f"session_id={session_id} claude_home={claude_home} requested_ns={requested_ns} "
          f"boot_ns={boot_ns}", file=sys.stderr)
    from session_worktree import _claude_session_files

    files = _claude_session_files(session_id, claude_home)
    if len(files) != 1 or files[0].stem != session_id:
        print(False, file=sys.stderr)
        return False
    pending = set()
    finished = False
    final_reply = False
    try:
        for row in timed_records(files[0], (b'"assistant"', b'"user"', b'"turn_duration"')):
            if row.get("sessionId") != session_id or row.get("isSidechain"):
                continue
            at = timestamp(row.get("timestamp"))
            if at is None or at * 1_000_000_000 < requested_ns:
                continue
            if at * 1_000_000_000 >= boot_ns or (row.get("subtype") == "turn_duration" and final_reply):
                finished = True
                break
            message = row.get("message") or {}
            if row.get("type") == "assistant":
                final_reply = message.get("stop_reason") in {"end_turn", "stop_sequence"} and not (
                    row.get("error") or row.get("isApiErrorMessage")
                )
            content = message.get("content")
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict):
                    continue
                if (block.get("type") == "tool_use" and block.get("name") in {"AskUserQuestion", "ExitPlanMode"}
                        and isinstance(block.get("id"), str)):
                    pending.add(block["id"])
                elif block.get("type") == "tool_result" and not block.get("is_error"):
                    pending.discard(block.get("tool_use_id"))
    except (OSError, AttributeError, TypeError, ValueError):
        print(False, file=sys.stderr)
        return False
    result = not finished and not final_reply and not pending
    print(result, file=sys.stderr)
    return result


def cline_local_session_exists(session_id: str, database: Path, sessions: Path) -> bool:
    """Look up one exact top-level conversation in Cline's local history.

    Parameters: session_id - native conversation id; database - Cline session index;
        sessions - directory of Cline session manifests.
    Returns: whether the index or a saved manifest identifies the conversation.
    """
    print(f"session_id={session_id} database={database} sessions={sessions}", file=sys.stderr)
    if not session_id or session_id in {".", ".."} or "/" in session_id or "\\" in session_id:
        print(False, file=sys.stderr)
        return False
    try:
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            row = db.execute("SELECT is_subagent FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
        if row is not None:
            result = row[0] == 0
            print(result, file=sys.stderr)
            return result
    except (OSError, sqlite3.Error, ValueError):
        pass
    result = False
    try:
        manifest = json.loads((sessions / session_id / f"{session_id}.json").read_bytes())
        result = (isinstance(manifest, dict) and manifest.get("session_id") == session_id
                  and not manifest.get("is_subagent") and not manifest.get("parent_session_id"))
    except (OSError, ValueError):
        pass
    print(result, file=sys.stderr)
    return result


def vibe_projection_is_subagent(data: dict) -> bool:
    """Return whether a saved Vibe projection belongs to a subagent session.

    Parameters: data - decoded projection-state document.
    Returns: True when the snapshot session names a parent session.
    """
    print(f"data={object.__repr__(data)}")
    snapshot = data.get("snapshot") if isinstance(data, dict) else None
    session = snapshot.get("session") if isinstance(snapshot, dict) else None
    result = isinstance(session, dict) and bool(session.get("parentSessionId"))
    print(result)
    return result


def opencode_session_database(data_home: str) -> Path:
    """Locate OpenCode's session database under its saved data directory.

    Parameters: data_home - saved XDG data directory, or empty for the default.
    Returns: native SQLite path without opening the database.
    """
    print(f"data_home={data_home}", file=sys.stderr)
    path = Path(data_home or Path.home() / ".local/share").expanduser() / "opencode" / "opencode.db"
    print(path, file=sys.stderr)
    return path


def opencode_recovery_turn_state(path: Path, session_id: str, turn_id: str, boot_ns: int) -> tuple[str, int]:
    """Read the state of the latest saved OpenCode prompt for boot recovery.

    Parameters: path - native SQLite database; session_id - exact session id;
        turn_id - ACC's saved user message id; boot_ns - current boot time.
    Returns: open, interrupted or empty state, plus the end epoch in nanoseconds
        when interrupted and zero otherwise.
    """
    print(f"path={path} session_id={session_id} turn_id={turn_id} boot_ns={boot_ns}", file=sys.stderr)
    result = ("", 0)
    if not turn_id:
        print(result, file=sys.stderr)
        return result
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.execute("BEGIN")
            user = db.execute("""
                SELECT id, time_created FROM message
                WHERE session_id = ? AND json_extract(data, '$.role') = 'user'
                ORDER BY time_created DESC, id DESC LIMIT 1
            """, (session_id,)).fetchone()
            if not user or user[0] != turn_id or not 0 < user[1] * 1_000_000 < boot_ns:
                print(result, file=sys.stderr)
                return result
            last_reply = db.execute("""
                SELECT id, time_created, json_extract(data, '$.finish'),
                       json_extract(data, '$.time.completed'), json_extract(data, '$.error.name')
                FROM message WHERE session_id = ? AND json_extract(data, '$.role') = 'assistant'
                  AND json_extract(data, '$.parentID') = ?
                ORDER BY time_created DESC, id DESC LIMIT 1
            """, (session_id, turn_id)).fetchone()
            if last_reply is None:
                result = ("open", 0)
                print(result, file=sys.stderr)
                return result
            message_id, created, finish, completed, error = last_reply
            tools = db.execute("""
                SELECT json_extract(data, '$.tool'), json_extract(data, '$.state.status'),
                       json_extract(data, '$.metadata.providerExecuted'),
                       json_extract(data, '$.state.metadata.interrupted')
                FROM part WHERE session_id = ? AND message_id = ? AND json_extract(data, '$.type') = 'tool'
            """, (session_id, message_id)).fetchall()
    except (OSError, sqlite3.Error, TypeError, ValueError):
        print(result, file=sys.stderr)
        return result
    waiting_for_input = any(
        tool in {"question", "plan_exit"} and (status in {"pending", "running"} or bool(interrupted))
        for tool, status, _, interrupted in tools
    )
    has_tool_calls = any(
        not provider_executed and not (status == "error" and interrupted)
        for _, status, provider_executed, interrupted in tools
    )
    if not waiting_for_input and type(created) is int and 0 < created * 1_000_000 < boot_ns:
        if (error == "MessageAbortedError" and type(completed) is int
                and created <= completed and completed * 1_000_000 < boot_ns):
            result = ("interrupted", completed * 1_000_000)
        elif (not error and finish != "error"
                and (not completed or not finish or finish in ("tool-calls", "unknown") or has_tool_calls)):
            result = ("open", 0)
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
