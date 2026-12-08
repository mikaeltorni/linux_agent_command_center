"""Read trustworthy timing records from local CLI histories and cache the results."""
from __future__ import annotations

import json
import math
import sqlite3
import sys
from collections.abc import Callable, Iterable, Iterator
from contextlib import closing
from pathlib import Path

from acc_token_usage import harness_kind_for_root, parse_timestamp, resolve_usage_home
from rate_limit_timer import is_rate_limit_error

Span = tuple[str, float, float]
_START = {"task_started", "turn_started"}
_END = {"task_complete", "turn_complete", "turn_aborted"}
_CODEX_EVENTS = _START | _END
_CACHE_FILENAME = "daily_agent_runtime_history.sqlite3"
_CACHE_SCHEMA_BY_KIND = {"codex": 2, "api": 2, "qwen": 2, "openrouter": 2, "nvidia": 2, "claude": 2, "opencode": 2, "vibe": 2}


def timed_records(
    path: Path, markers: tuple[bytes, ...], conditional: Callable[[bytes], bool] | None = None,
) -> Iterator[dict]:
    """Read matching JSONL records without decoding unrelated transcript lines.

    Parameters: path - local transcript; markers - strings marking relevant lines;
        conditional - optional filter for records tied to a pending event.
    Returns: iterator of decoded record objects, skipping malformed lines.
    """
    print(f"path={path} markers={markers} conditional={conditional}")
    with path.open("rb") as rows:
        for line in rows:
            if not (any(marker in line for marker in markers) or (conditional and conditional(line))):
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


def active_segments(identity: str, start: float, end: float, waits: list[tuple[float, float]]) -> list[Span]:
    """Remove recorded wait ranges, including overlaps, from one timed run.

    Parameters: identity - stable native run identifier; start - run start;
        end - run finish; waits - known inactive epoch intervals.
    Returns: nonempty active spans in chronological order.
    """
    print(f"identity={identity} start={start} end={end} waits={waits}")
    cursor = start
    result = []
    for first, last in sorted(waits):
        if first >= end:
            break
        if last <= cursor or last <= first:
            continue
        if first > cursor:
            result.append((identity, cursor, first))
        cursor = max(cursor, last)
    if cursor < end:
        result.append((identity, cursor, end))
    print(result)
    return result


def _is_dated_quota_error(record: dict) -> bool:
    """Inspect native provider error status, code, and message fields.

    Parameters: record - typed native error event and optional error payload.
    Returns: whether that error represents rate-limited work.
    """
    print(f"record={object.__repr__(record)}")
    detail = record.get("error")
    if not isinstance(detail, dict):
        detail = {}
    fields = ("status", "statusCode", "status_code", "http_status_code", "code", "type", "message")
    parts = [str(row.get(key) or "") for row in (record, detail) for key in fields]
    parts.append(str(record.get("codex_error_info") or ""))
    result = is_rate_limit_error(" ".join(parts))
    print(result)
    return result


def _retry_end(record: dict, start: float) -> float | None:
    """Read an explicit retry delay attached to a dated provider error.

    Parameters: record - native error fields; start - error epoch in seconds.
    Returns: retry deadline in epoch seconds if the source recorded one.
    """
    print(f"record={object.__repr__(record)} start={start}")
    duration = record.get("retry_in_ms", record.get("retryInMs"))
    result = start + duration / 1000 if type(duration) in (int, float) and 0 < duration < 31_536_000_000 else None
    print(result)
    return result


def codex_spans(path: Path) -> list[Span]:
    """Recover complete and interrupted Codex-family turns, minus answer and quota waits.

    Parameters: path - Codex rollout.
    Returns: closed active intervals with stable native turn keys.
    """
    print(f"path={path}")
    errors = {"error", "stream_error"}
    markers = tuple(f'"{name}"'.encode() for name in _CODEX_EVENTS | errors) + (b'"request_user_input"',)
    seen = set()
    started = None
    quota_since = None
    turn = ""
    questions = {}
    waits = []
    result = []
    for row in timed_records(
        path, markers,
        lambda line: (bool(questions) and (b'"function_call_output"' in line or b'"custom_tool_call_output"' in line))
        or (quota_since is not None and b'"token_count"' in line),
    ):
        payload = row.get("payload")
        if not isinstance(payload, dict):
            continue
        event = payload.get("type")
        if not isinstance(event, str):
            continue
        # Most tool output lines have no timing value.
        if (event not in _CODEX_EVENTS | errors and payload.get("name") != "request_user_input"
                and not questions and quota_since is None):
            continue
        at = timestamp(row.get("timestamp"))
        if at is None:
            continue
        turn_id = payload.get("turn_id") or ""
        if row.get("type") == "event_msg" and event in _START:
            started, turn = at, turn_id
            questions, waits, quota_since = {}, [], None
        elif row.get("type") == "event_msg" and event in _END:
            if turn_id and turn and turn_id != turn:
                continue
            beginning = started
            duration = payload.get("duration_ms")
            if beginning is None and type(duration) in (int, float) and 0 < duration < 31_536_000_000:
                beginning = at - duration / 1000
            identity = "codex:" + str(turn_id or f"{path.stem}:{beginning}")
            if beginning is not None and identity not in seen:
                waiting = waits + [(ask, at) for ask in questions.values()]
                if quota_since is not None:
                    waiting.append((quota_since, at))
                result.extend(active_segments(identity, beginning, at, waiting))
                seen.add(identity)
            started, turn = None, ""
            questions, waits, quota_since = {}, [], None
        elif started is not None:
            if row.get("type") == "event_msg" and event in errors and _is_dated_quota_error(payload):
                retry_end = _retry_end(payload, at)
                if retry_end is not None:
                    waits.append((at, retry_end))
                elif quota_since is None:
                    quota_since = at
            elif event == "token_count" and quota_since is not None and payload.get("info"):
                waits.append((quota_since, at))
                quota_since = None
            call = payload.get("call_id")
            if isinstance(call, str) and event in {"function_call", "custom_tool_call"} and payload.get("name") == "request_user_input":
                questions[call] = at
            elif isinstance(call, str) and event in {"function_call_output", "custom_tool_call_output"} and call in questions:
                waits.append((questions.pop(call), at))
    print(result)
    return result


def claude_spans(path: Path) -> list[Span]:
    """Recover Claude's dated turn durations and remove retained question and quota waits.

    Parameters: path - Claude Code project transcript.
    Returns: closed runtime intervals.
    """
    print(f"path={path}")
    pending = {}
    quota_since = None
    waits = []
    result = []
    markers = (b'"turn_duration"', b'"AskUserQuestion"', b'"api_error"')
    for row in timed_records(
        path, markers, lambda line: (bool(pending) and b'"tool_result"' in line)
        or (quota_since is not None and b'"assistant"' in line),
    ):
        if row.get("subtype") == "api_error" and _is_dated_quota_error(row):
            at = timestamp(row.get("timestamp"))
            if at is not None:
                retry_end = _retry_end(row, at)
                if retry_end is not None:
                    waits.append((at, retry_end))
                elif quota_since is None:
                    quota_since = at
            continue
        if (quota_since is not None and row.get("type") == "assistant"
                and not row.get("error") and not row.get("isApiErrorMessage")):
            at = timestamp(row.get("timestamp"))
            if at is not None:
                waits.append((quota_since, at))
                quota_since = None
        if row.get("subtype") == "turn_duration":
            end = timestamp(row.get("timestamp"))
            duration = row.get("durationMs")
            if end is not None and type(duration) in (int, float) and 0 < duration < 31_536_000_000:
                start = end - duration / 1000
                identity = "claude:" + str(row.get("uuid") or f"{path.stem}:{end}")
                waiting = waits + [(ask, end) for ask in pending.values()]
                if quota_since is not None:
                    waiting.append((quota_since, end))
                result.extend(active_segments(identity, start, end, waiting))
            waits, pending, quota_since = [], {}, None
            continue
        message = row.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use" and block.get("name") == "AskUserQuestion":
                at = timestamp(row.get("timestamp"))
                if at is not None and isinstance(block.get("id"), str):
                    pending[block["id"]] = at
            elif block.get("type") == "tool_result" and isinstance(block.get("tool_use_id"), str) and block["tool_use_id"] in pending:
                at = timestamp(row.get("timestamp"))
                if at is not None:
                    waits.append((pending.pop(block["tool_use_id"]), at))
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


def grok_spans(path: Path) -> list[Span]:
    """Recover bounded Grok turns and exclude explicit permission waits.

    Parameters: path - Grok Build per-session event stream.
    Returns: closed active intervals from retained turns.
    """
    print(f"path={path}")
    inactive = {"permission_prompt", "user_input", "waiting_for_user", "rate_limited", "rate_limit_wait"}
    markers = (b'"turn_started"', b'"turn_ended"', b'"phase_changed"')
    pause = start = None
    identity = ""
    waits = []
    result = []
    for row in timed_records(path, markers):
        event = row.get("type")
        phase = row.get("phase")
        if event == "phase_changed" and pause is None and phase not in inactive:
            continue
        at = timestamp(row.get("ts"))
        if at is None:
            continue
        if event == "turn_started":
            start, pause, waits = at, None, []
            identity = f"grok:{row.get('session_id') or path.parent.name}:{at}"
        elif start is not None and event == "phase_changed":
            if phase in inactive:
                if pause is None:
                    pause = at
            elif pause is not None:
                waits.append((pause, at))
                pause = None
        elif start is not None and event == "turn_ended":
            result.extend(active_segments(identity, start, at, waits + ([(pause, at)] if pause is not None else [])))
            start, pause, waits = None, None, []
    print(result)
    return result


def vibe_waits(journals: Iterable[Path]) -> dict[str, list[tuple[float, float]]]:
    """Read Vibe input request and continuation timestamps from its journal.

    Parameters: journals - journal segments in sequence order for one session.
    Returns: mapping of turn IDs to closed or ongoing answer waits.
    """
    print(f"journals={journals}")
    pending = {}
    resolved = []
    waits: dict[str, list[tuple[float, float]]] = {}
    for path in journals:
        for row in timed_records(
            path, (b'"callback_registered"', b'"callback_resolved"'),
            lambda line: bool(resolved) and b'"core_input"' in line,
        ):
            payload = row.get("payload") or {}
            event = row.get("type")
            callback = payload.get("callback_id")
            if event == "callback_registered" and payload.get("kind") == "user_input":
                route = payload.get("routing") or {}
                at = timestamp(route.get("createdAt"))
                if at is not None and isinstance(callback, str) and isinstance(route.get("turnId"), str):
                    pending[callback] = (route["turnId"], at)
            elif event == "callback_resolved" and isinstance(callback, str) and callback in pending:
                resolved.append(pending.pop(callback))
            elif event == "core_input" and resolved:
                determinism = (payload.get("input") or {}).get("determinism") or {}
                at = timestamp(determinism.get("time_unix_ms"))
                if at is not None:
                    for turn, start in resolved:
                        waits.setdefault(turn, []).append((start, at))
                    resolved.clear()
    for turn, start in (*pending.values(), *resolved):
        waits.setdefault(turn, []).append((start, math.inf))
    print(waits)
    return waits


def vibe_session_dir_is_subagent(session_dir: Path) -> bool:
    """Return whether one Vibe session directory belongs to a subagent.

    Vibe stores subagent conversations in their own ``child-<id>`` directories
    next to root sessions; their turns are already covered by the parent turn
    that waited on them, so scanning them as agent sessions double-counts time.

    Parameters: session_dir - directory under ``logs/session`` holding generations.
    Returns: True when the directory name marks a subagent child session.
    """
    print(f"session_dir={session_dir}")
    result = session_dir.name.startswith("child-")
    print(result)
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


def vibe_spans(path: Path, journals: tuple[Path, ...]) -> list[Span]:
    """Read Vibe's retained turn outcomes and dated input waits.

    Parameters: path - saved session projection; journals - associated journals.
    Returns: time ranges from completed or interrupted turns, empty for a
        subagent session whose parent turn already covers this time.
    """
    print(f"path={path} journals={journals}")
    data = json.loads(path.read_bytes())
    if vibe_projection_is_subagent(data):
        print([])
        return []
    outcomes = (data.get("session_api") or {}).get("turn_outcomes") or {}
    waits = vibe_waits(journals) if journals and outcomes else {}
    result = []
    for key, turn in outcomes.items():
        if not isinstance(turn, dict):
            continue
        start, end = timestamp(turn.get("startedAt")), timestamp(turn.get("completedAt"))
        if start is not None and end is not None:
            result.extend(active_segments(f"vibe:{key}", start, end, waits.get(key, [])))
    print(result)
    return result


def opencode_spans(path: Path) -> list[Span]:
    """Read completed assistant message spans from OpenCode's SQLite store.

    Parameters: path - OpenCode message database.
    Returns: dated completed assistant intervals.
    """
    print(f"path={path}")
    result = []
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1) as db:
        rows = db.execute("""
            SELECT id, json_extract(data, '$.time.created'), json_extract(data, '$.time.completed'),
                   json_extract(data, '$.error.data.statusCode')
            FROM message
            WHERE json_valid(data) AND json_extract(data, '$.role') = 'assistant'
                AND json_extract(data, '$.time.completed') IS NOT NULL
        """)
        for key, first, last, error_status in rows:
            if error_status in (429, "429"):
                continue
            start = parse_timestamp(first)
            end = parse_timestamp(last)
            if start is not None and end is not None and 0 < start < end < 32_503_680_000:
                result.append((f"opencode:{key}", start, end))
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


def history_sources(home: Path) -> Iterator[tuple[str, Path, tuple[Path, ...]]]:
    """Discover local logs and sidecars for timing-capable harnesses.

    Parameters: home - root that holds native CLI histories.
    Returns: iterator of harness, native record path and auxiliary paths.
    """
    print(f"home={home}")
    for root in sorted(home.glob(".codex*")):
        kind = harness_kind_for_root(root.name)
        for directory in ("sessions", "archived_sessions"):
            for path in (root / directory).rglob("rollout-*.jsonl"):
                yield kind, path, ()
    for root in home.glob(".claude*"):
        for path in (root / "projects").rglob("*.jsonl"):
            yield "claude", path, ()
    for path in (home / ".grok/sessions").rglob("events.jsonl"):
        yield "grok", path, ()
    for path in (home / ".vibe/logs/session").rglob("projection-state.json"):
        if path.parent.parent.name == "generations":
            if vibe_session_dir_is_subagent(path.parents[2]):
                continue
            journals = tuple(sorted((path.parents[2] / "journal").glob("*.jsonl")))
            yield "vibe", path, journals
    opencode = home / ".local/share/opencode/opencode.db"
    if opencode.is_file():
        yield "opencode", opencode, tuple(opencode.parent.glob("opencode.db-wal"))
    print(None)


def antigravity_spans(path: Path) -> list[Span]:
    """Measure finished active intervals between native status transitions.

    Parameters: path - sanitized status samples for one conversation.
    Returns: observed active spans with user-review intervals excluded.
    """
    print(f"path={path}")
    from antigravity_status import ACTIVE

    spans = []
    start = None
    launch = None
    for row in timed_records(path, (b'"state"',)):
        at = timestamp(row.get("at"))
        if at is None:
            continue
        if row.get("launch") != launch:
            start = None
            launch = row.get("launch")
        active = row.get("state") in ACTIVE
        if active and start is None:
            start = at
        elif not active and start is not None:
            if at > start:
                spans.append((f"antigravity:{path.stem}", start, at))
            start = None
    print(spans)
    return spans


def collect_runtime_spans(home: Path | None, state_dir: Path) -> Iterator[tuple[str, Span]]:
    """Scan changed sources and retain normalized native intervals across restarts.

    Parameters: home - optional fixture history root; state_dir - private tracker state.
    Returns: iterator of unique harness and timing spans.
    """
    print(f"home={home} state_dir={state_dir}")
    root = resolve_usage_home(home)
    sources = list(history_sources(root))
    sources.extend(("antigravity", path, ()) for path in (state_dir / "antigravity").glob("*.jsonl"))
    cache = state_dir / _CACHE_FILENAME
    if sources or cache.is_file():
        state_dir.mkdir(parents=True, exist_ok=True)
        if not cache.exists():
            cache.touch(mode=0o600, exist_ok=True)
        with sqlite3.connect(cache, timeout=2) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS source (
                path TEXT PRIMARY KEY, signature TEXT, kind TEXT, spans TEXT
            )""")
            signatures = dict(db.execute("SELECT path, signature FROM source"))
            for kind, path, sidecars in sources:
                try:
                    stats = [(stat.st_ino, stat.st_mtime_ns, stat.st_size) for stat in
                             (item.stat() for item in (path, *sidecars))]
                    signature = json.dumps([_CACHE_SCHEMA_BY_KIND.get(kind, 1), kind, stats])
                    key = str(path)
                    if signatures.get(key) == signature:
                        continue
                    if kind == "claude":
                        spans = claude_spans(path)
                    elif kind == "grok":
                        spans = grok_spans(path)
                    elif kind == "vibe":
                        spans = vibe_spans(path, sidecars)
                    elif kind == "antigravity":
                        spans = antigravity_spans(path)
                    elif kind == "opencode":
                        spans = opencode_spans(path)
                    else:
                        spans = codex_spans(path)
                    db.execute("INSERT OR REPLACE INTO source VALUES (?, ?, ?, ?)",
                               (key, signature, kind, json.dumps(spans, separators=(",", ":"))))
                except (OSError, ValueError, TypeError, AttributeError, sqlite3.OperationalError) as exc:
                    print(f"runtime history source unreadable: {path} {exc}")
            db.commit()
            seen = set()
            for kind, payload in db.execute("SELECT kind, spans FROM source ORDER BY path"):
                for identity, start, end in json.loads(payload):
                    key = (identity, start, end)
                    if key not in seen:
                        seen.add(key)
                        yield kind, key
    print(None)
