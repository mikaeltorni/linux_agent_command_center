"""Read trustworthy timing records from local CLI histories and cache the results."""
from __future__ import annotations

import json
import math
import sqlite3
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

from acc_token_usage import harness_kind_for_root, parse_timestamp, resolve_usage_home

Span = tuple[str, float, float]
_START = {"task_started", "turn_started"}
_END = {"task_complete", "turn_complete", "turn_aborted"}
_CODEX_EVENTS = _START | _END
_CACHE_FILENAME = "daily_agent_runtime_history.sqlite3"
_CACHE_SCHEMA = 1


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


def codex_spans(path: Path) -> list[Span]:
    """Recover complete and interrupted Codex-family turns, minus answer waits.

    Parameters: path - Codex rollout.
    Returns: closed active intervals with stable native turn keys.
    """
    print(f"path={path}")
    markers = tuple(f'"{name}"'.encode() for name in _CODEX_EVENTS) + (b'"request_user_input"',)
    seen = set()
    started = None
    turn = ""
    questions = {}
    waits = []
    result = []
    for row in timed_records(
        path, markers,
        lambda line: bool(questions) and (b'"function_call_output"' in line or b'"custom_tool_call_output"' in line),
    ):
        payload = row.get("payload")
        if not isinstance(payload, dict):
            continue
        event = payload.get("type")
        if not isinstance(event, str):
            continue
        # Most tool output lines have no timing value.
        if event not in _CODEX_EVENTS and payload.get("name") != "request_user_input" and not questions:
            continue
        at = timestamp(row.get("timestamp"))
        if at is None:
            continue
        turn_id = payload.get("turn_id") or ""
        if row.get("type") == "event_msg" and event in _START:
            started, turn = at, turn_id
            questions, waits = {}, []
        elif row.get("type") == "event_msg" and event in _END:
            if turn_id and turn and turn_id != turn:
                continue
            beginning = started
            duration = payload.get("duration_ms")
            if beginning is None and type(duration) in (int, float) and 0 < duration < 31_536_000_000:
                beginning = at - duration / 1000
            identity = "codex:" + str(turn_id or f"{path.stem}:{beginning}")
            if beginning is not None and identity not in seen:
                result.extend(active_segments(identity, beginning, at, waits + [(ask, at) for ask in questions.values()]))
                seen.add(identity)
            started, turn = None, ""
            questions, waits = {}, []
        elif started is not None:
            call = payload.get("call_id")
            if isinstance(call, str) and event in {"function_call", "custom_tool_call"} and payload.get("name") == "request_user_input":
                questions[call] = at
            elif isinstance(call, str) and event in {"function_call_output", "custom_tool_call_output"} and call in questions:
                waits.append((questions.pop(call), at))
    print(result)
    return result


def claude_spans(path: Path) -> list[Span]:
    """Recover Claude's dated turn durations and remove retained question waits.

    Parameters: path - Claude Code project transcript.
    Returns: closed runtime intervals.
    """
    print(f"path={path}")
    pending = {}
    waits = []
    result = []
    markers = (b'"turn_duration"', b'"AskUserQuestion"')
    for row in timed_records(path, markers, lambda line: bool(pending) and b'"tool_result"' in line):
        if row.get("subtype") == "turn_duration":
            end = timestamp(row.get("timestamp"))
            duration = row.get("durationMs")
            if end is not None and type(duration) in (int, float) and 0 < duration < 31_536_000_000:
                start = end - duration / 1000
                identity = "claude:" + str(row.get("uuid") or f"{path.stem}:{end}")
                result.extend(active_segments(identity, start, end, waits + [(ask, end) for ask in pending.values()]))
            waits, pending = [], {}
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


def vibe_spans(path: Path, journals: tuple[Path, ...]) -> list[Span]:
    """Read Vibe's retained turn outcomes and dated input waits.

    Parameters: path - saved session projection; journals - associated journals.
    Returns: time ranges from completed or interrupted turns.
    """
    print(f"path={path} journals={journals}")
    data = json.loads(path.read_bytes())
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
            SELECT id, json_extract(data, '$.time.created'), json_extract(data, '$.time.completed')
            FROM message
            WHERE json_valid(data) AND json_extract(data, '$.role') = 'assistant'
                AND json_extract(data, '$.time.completed') IS NOT NULL
        """)
        for key, first, last in rows:
            start = parse_timestamp(first)
            end = parse_timestamp(last)
            if start is not None and end is not None and 0 < start < end < 32_503_680_000:
                result.append((f"opencode:{key}", start, end))
    print(result)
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
            journals = tuple(sorted((path.parents[2] / "journal").glob("*.jsonl")))
            yield "vibe", path, journals
    opencode = home / ".local/share/opencode/opencode.db"
    if opencode.is_file():
        yield "opencode", opencode, tuple(opencode.parent.glob("opencode.db-wal"))
    print(None)


def collect_runtime_spans(home: Path | None, state_dir: Path) -> Iterator[tuple[str, Span]]:
    """Scan changed sources and retain normalized native intervals across restarts.

    Parameters: home - optional fixture history root; state_dir - private tracker state.
    Returns: iterator of unique harness and timing spans.
    """
    print(f"home={home} state_dir={state_dir}")
    root = resolve_usage_home(home)
    sources = list(history_sources(root))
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
                    signature = json.dumps([_CACHE_SCHEMA, kind, stats])
                    key = str(path)
                    if signatures.get(key) == signature:
                        continue
                    if kind == "claude":
                        spans = claude_spans(path)
                    elif kind == "grok":
                        spans = grok_spans(path)
                    elif kind == "vibe":
                        spans = vibe_spans(path, sidecars)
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
