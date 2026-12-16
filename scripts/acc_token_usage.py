#!/usr/bin/env python3
"""Count reported CLI tokens and estimate per-harness tokens-per-second.

Agent Command Center aggregates usage across providers and delegates Codex
rollout parsing to linux_codex_token_counter_dep. It reads local Claude,
OpenCode, and Gemini history shapes Phrase Automation used to scan, plus Grok
CLI ``inference_done`` records and the per-call usage stored in Antigravity's
``~/.gemini/antigravity-cli/conversations/*.db`` stores, but it
does not import or call that project. Counters are reported values only —
records without a usage field are skipped, never estimated from prompt text.
Vibe usage is split across two sources so the same ``vibe`` harness appears in
both views without double counting: live per-turn rates come from the local
session journals (``~/.vibe/logs/session/**/journal/*.jsonl``, cumulative
``session.tokenUsage`` counters converted to timestamped deltas), while the
Mistral admin usage console (``admin.mistral.ai`` … ``view=costs``) scraped
periodically by ``vibe_admin_usage`` feeds only the retained
daily/total graph from its cached state.

Codex-family homes map to harness ids (``.codex`` / ``.codex-account-N`` →
``codex``, ``.codex-qwen`` → ``qwen``, and so on) so numbered instances never
become their own rate rows.

Components:
  - ``scan_token_increments``: walk CLI histories into timestamped deltas
  - ``collect_usage``: retain missing sources and publish daily/project totals
  - ``tokens_in_window``: sum increments whose timestamps fall in a window
  - ``harness_rates``: per-harness tok/s rows for the model-status payload
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from acc_logging_utils import get_logger, log_call

import vibe_admin_usage

logger = get_logger(__name__)

# Display order matches acc_model_status_bar.PROVIDERS. Gemini is scanned for
# daily totals but is not an ACC harness rate row.
DEFAULT_RATE_HARNESSES: tuple[tuple[str, str], ...] = (
    ("claude", "Claude"),
    ("codex", "Codex"),
    ("grok", "Grok"),
    ("qwen", "Qwen"),
    ("openrouter", "OpenRouter"),
    ("nvidia", "NVIDIA"),
    ("opencode", "OpenCode"),
    ("antigravity", "Antigravity"),
    ("cline", "Cline"),
    ("api", "API"),
    ("vibe", "Vibe"),
)

_FILE_CACHE: dict[str, tuple[tuple[float, ...], tuple[Any, ...]]] = {}

DAILY_PAYLOAD_FILENAME = "daily_token_usage.json"
SOURCE_STATE_FILENAME = "token_usage_sources.json"
SOURCE_IDS_FILENAME = "token_usage_source_ids.json"


@dataclass(frozen=True)
class TokenIncrement:
    """One reported token delta at a known timestamp.

    Attributes:
        timestamp: Unix epoch seconds of the usage record.
        tokens: Positive reported delta (Codex cumulative counters already
            converted to a delta).
        harness: ACC provider kind (``codex``, ``claude``, ``qwen``, …).
        project: Normalized session cwd, or empty when the record has none.
        source: Absolute history file that produced this increment.
        processed_tokens: Input/context/output usage for daily graphs. When
            absent, the provider's existing reported total is used.
    """

    timestamp: float
    tokens: int
    harness: str
    project: str
    source: str
    processed_tokens: int | None = None


@dataclass
class UsageSnapshot:
    """Live increments plus retained daily totals for Phrase Automation.

    Attributes:
        increments: Timestamped deltas from files that still exist.
        daily: Workspace totals keyed by local calendar day.
        by_project: Daily totals keyed by normalized project path.
    """

    increments: list[TokenIncrement] = field(default_factory=list)
    daily: dict[str, int] = field(default_factory=dict)
    by_project: dict[str, dict[str, int]] = field(default_factory=dict)


def tracker_state_dir(state_dir: Path | None = None) -> Path:
    """Return the ACC state directory that owns published token documents."""
    if state_dir is not None:
        return state_dir
    override = os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR")
    if override:
        return Path(override)
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return Path("/nonexistent-acc-token-state")
    return Path.home() / ".local" / "state" / "codex-agent-tracker"


def daily_payload_path(state_dir: Path | None = None) -> Path:
    """Return the JSON document Phrase Automation reads for daily totals."""
    return tracker_state_dir(state_dir) / DAILY_PAYLOAD_FILENAME


def calendar_day(timestamp: float) -> str:
    """Return the local calendar day for a Unix epoch timestamp."""
    return datetime.fromtimestamp(timestamp).date().isoformat()


def harness_kind_for_root(name: str) -> str:
    """Map provider homes and retained usage identifiers to ACC harnesses.

    Parameters: name - native home basename or retained source label.
    Returns: harness kind, or an empty string for an unknown source.
    """
    print(f"name={name}")
    known = {
        ".codex-qwen": "qwen",
        ".codex-openrouter": "openrouter",
        ".codex-nvidia": "nvidia",
        ".codex-api": "api",
        ".grok": "grok",
        ".gemini": "gemini",
        "opencode": "opencode",
        "antigravity": "antigravity",
        "vibe-admin": "vibe",
    }
    result = known.get(name, "")
    if not result:
        result = next((kind for kind in ("codex", "claude", "cline") if name.startswith("." + kind)), "")
    print(result)
    return result


def parse_timestamp(value: object) -> float | None:
    """Convert a CLI timestamp to Unix epoch seconds."""
    try:
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            timestamp = float(value)
            if timestamp > 1e12:
                timestamp /= 1000.0
            return timestamp
        if isinstance(value, str):
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (OverflowError, OSError, ValueError):
        return None
    return None


def project_key(cwd: object) -> str:
    """Resolve a session cwd; map sibling project worktrees to their live repo."""
    if not isinstance(cwd, str) or not cwd.startswith("/"):
        return ""
    path = Path(cwd).resolve(strict=False)
    parts = path.parts
    if ".worktrees" in parts:
        index = parts.index(".worktrees")
        if len(parts) > index + 1:
            return str(Path(*parts[:index]) / parts[index + 1])
    return str(path)


def resolve_usage_home(home: Path | None = None) -> Path:
    """Return the home directory whose CLI histories should be scanned.

    Pytest must not walk the developer's real ``~/.codex`` trees. Callers that
    need a fixture home pass it explicitly.

    Args:
        home: Explicit scan root. ``None`` uses ``Path.home()`` outside tests.

    Returns:
        Directory to glob for CLI history files.
    """
    if home is not None:
        return home
    if os.environ.get("PYTEST_CURRENT_TEST"):
        logger.debug("token scan using empty home under pytest")
        return Path("/nonexistent-acc-token-usage-home")
    return Path.home()


def _records(path: Path) -> Iterable[dict]:
    """Yield JSON objects from one history file, skipping malformed lines."""
    try:
        with path.open(encoding="utf-8", errors="replace") as source:
            for line in source:
                try:
                    value = json.loads(line)
                except ValueError:
                    continue
                if isinstance(value, dict):
                    yield value
    except OSError as error:
        logger.warning("Cannot read token history %s: %s", path, error)


def _codex_increments(path: Path, harness: str) -> tuple[TokenIncrement, ...]:
    """Adapt shared Codex deltas to the ACC provider and project model.

    Parameters: path - Codex rollout file; harness - ACC provider kind.
    Returns: increments for the ACC live-rate and retained-total pipeline.
    """
    print(f"path={path} harness={harness}")
    from linux_codex_token_counter import read_rollout

    result = tuple(
        TokenIncrement(row.timestamp, row.generated, harness, project_key(row.cwd), str(path), row.processed)
        for row in read_rollout(path)
    )
    print(result)
    return result


def format_compact_tokens(value: object) -> str:
    """Format a token count using whole thousands and compact larger units.

    Parameters: value - token count to format.
    Returns: compact label or n/a for invalid values.
    """
    print(f"value={value}")
    result = "n/a"
    if value is not None and not isinstance(value, bool):
        try:
            amount = int(value)
        except (TypeError, ValueError):
            pass
        else:
            if 0 <= amount < 1000:
                result = str(amount)
            elif amount >= 1000:
                scaled = float(amount)
                suffixes = ("k", "M", "B", "T")
                index = -1
                while scaled >= 1000 and index < len(suffixes) - 1:
                    scaled /= 1000
                    index += 1
                text = f"{scaled:.0f}" if index == 0 or scaled >= 10 else f"{scaled:.1f}".replace(".0", "")
                result = f"{text}{suffixes[index]}"
    print(result)
    return result


def _claude_increments(path: Path, harness: str) -> tuple[TokenIncrement, ...]:
    """Use each Claude assistant message's largest reported usage once."""
    messages: dict[tuple[str, str], TokenIncrement] = {}
    source = str(path)
    for event in _records(path):
        message = event.get("message") or {}
        if not isinstance(message, dict):
            continue
        usage = message.get("usage") or {}
        if not isinstance(usage, dict):
            continue
        message_id = str(message.get("id") or "")
        if not message_id:
            continue
        amount = sum(
            value
            for field in (
                "input_tokens",
                "cache_creation_input_tokens",
                "cache_read_input_tokens",
                "output_tokens",
            )
            if isinstance((value := usage.get(field)), int) and value > 0
        )
        timestamp = parse_timestamp(event.get("timestamp"))
        if amount <= 0 or timestamp is None:
            continue
        key = (str(event.get("sessionId") or path), message_id)
        previous = messages.get(key)
        if previous is None or amount > previous.tokens:
            messages[key] = TokenIncrement(
                timestamp=timestamp,
                tokens=amount,
                harness=harness,
                project=project_key(event.get("cwd")),
                source=source,
            )
    return tuple(messages.values())


def _opencode_amount(tokens: dict) -> int:
    """Prefer a reported total, otherwise add disjoint OpenCode counters.

    Parameters: tokens - assistant usage fields without message content.
    Returns: processed token count, zero when usage is absent.
    """
    print(f"tokens={tokens}")
    amount = tokens.get("total")
    if type(amount) is not int:
        cache = tokens.get("cache")
        cache = cache if isinstance(cache, dict) else {}
        counters = (tokens.get("input"), tokens.get("output"), tokens.get("reasoning"),
                    cache.get("read"), cache.get("write"))
        amount = sum(value for value in counters if type(value) is int and value > 0)
    print(amount)
    return amount


def _opencode_increments(path: Path) -> tuple[TokenIncrement, ...]:
    """Read dated assistant usage once across both OpenCode schema versions.

    Parameters: path - native OpenCode database.
    Returns: timestamped usage increments for the available messages.
    """
    print(f"path={path}")
    increments: list[TokenIncrement] = []
    if not path.is_file():
        print(())
        return tuple()
    source = str(path)
    seen: set[str] = set()
    try:
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1) as database:
            tables = {row[0] for row in database.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            # Migrated rows retain their IDs. Keep legacy reported totals when available.
            queries = []
            if "message" in tables:
                columns = {row[1] for row in database.execute("PRAGMA table_info(message)")}
                identifier = "m.id" if "id" in columns else "NULL"
                if "session" in tables and "session_id" in columns:
                    queries.append(f"SELECT {identifier}, m.time_created, m.data, s.directory, NULL "
                                   "FROM message m LEFT JOIN session s ON s.id=m.session_id")
                else:
                    queries.append(f"SELECT {identifier}, m.time_created, m.data, NULL, NULL FROM message m")
            if "session_message" in tables:
                queries.append("SELECT m.id, m.time_created, m.data, s.directory, m.type "
                               "FROM session_message m LEFT JOIN session_v2 s ON s.id=m.session_id "
                               "WHERE m.type='assistant'")
            for query in queries:
                for message_id, timestamp, data, directory, role in database.execute(query):
                    if message_id in seen:
                        continue
                    try:
                        message = json.loads(data)
                    except (TypeError, ValueError):
                        continue
                    if not isinstance(message, dict) or (role or message.get("role")) != "assistant":
                        continue
                    tokens = message.get("tokens")
                    if not isinstance(tokens, dict):
                        continue
                    amount = _opencode_amount(tokens)
                    parsed = parse_timestamp(timestamp)
                    if amount <= 0 or parsed is None:
                        continue
                    increments.append(TokenIncrement(parsed, amount, "opencode", project_key(directory), source))
                    if message_id is not None:
                        seen.add(message_id)
    except (OSError, sqlite3.Error) as error:
        print(f"Cannot read OpenCode usage {path}: {error}")
    result = tuple(increments)
    print(result)
    return result


def _gemini_increments(path: Path) -> tuple[TokenIncrement, ...]:
    """Sum Gemini CLI message usage when chat JSON exposes token counts."""
    increments: list[TokenIncrement] = []
    try:
        chat = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return tuple()
    if not isinstance(chat, dict):
        return tuple()
    source = str(path)
    project = project_key(chat.get("cwd") or chat.get("projectPath"))
    for message in chat.get("messages", ()) or ():
        if not isinstance(message, dict):
            continue
        usage = message.get("tokens") or message.get("usageMetadata") or {}
        if not isinstance(usage, dict):
            continue
        amount = usage.get("totalTokens") or usage.get("totalTokenCount")
        parsed = parse_timestamp(message.get("timestamp") or message.get("time"))
        if not isinstance(amount, int) or amount <= 0 or parsed is None:
            continue
        increments.append(
            TokenIncrement(
                timestamp=parsed,
                tokens=amount,
                harness="gemini",
                project=project,
                source=source,
            )
        )
    return tuple(increments)


def _grok_increments(path: Path) -> tuple[TokenIncrement, ...]:
    """Emit Grok CLI generated-token deltas from ``inference_done`` log records.

    Each ``shell.turn.inference_done`` line reports completion and reasoning
    counts for one model loop. Those match Grok's own ``tokens_per_sec``
    (generated tokens), not the multi-hundred-k prompt context repeated every
    loop.
    """
    increments: list[TokenIncrement] = []
    source = str(path)
    for event in _records(path):
        if event.get("msg") != "shell.turn.inference_done":
            continue
        ctx = event.get("ctx") or {}
        if not isinstance(ctx, dict):
            continue
        amount = 0
        completion = ctx.get("completion_tokens")
        reasoning = ctx.get("reasoning_tokens")
        if isinstance(completion, int) and completion > 0:
            amount += completion
        if isinstance(reasoning, int) and reasoning > 0:
            amount += reasoning
        prompt = ctx.get("prompt_tokens")
        # cached_prompt_tokens is already part of prompt_tokens, so adding it
        # again would double-count the reused context.
        processed = amount + (prompt if isinstance(prompt, int) and not isinstance(prompt, bool) and prompt > 0 else 0)
        timestamp = parse_timestamp(event.get("ts") or event.get("timestamp"))
        if processed <= 0 or timestamp is None:
            continue
        increments.append(
            TokenIncrement(
                timestamp=timestamp,
                tokens=amount,
                harness="grok",
                project="",
                source=source,
                processed_tokens=processed,
            )
        )
    return tuple(increments)


def _cline_increments(path: Path) -> tuple[TokenIncrement, ...]:
    """Read dated assistant usage counters from Cline's retained messages.

    Parameters: path - native message transcript.
    Returns: generated and processed token counts for the recorded messages.
    """
    print(f"path={path}")
    result = []
    try:
        document = json.loads(path.read_bytes())
        messages = document.get("messages", []) if isinstance(document, dict) else []
        for message in messages:
            if not isinstance(message, dict) or message.get("role") != "assistant":
                continue
            metrics = message.get("metrics")
            at = parse_timestamp(message.get("ts"))
            if not isinstance(metrics, dict) or at is None or not math.isfinite(at) or not 0 < at < 32_503_680_000:
                continue
            output = metrics.get("outputTokens")
            generated = output if type(output) is int and output > 0 else 0
            inputs = (metrics.get(key) for key in ("inputTokens", "cacheReadTokens", "cacheWriteTokens"))
            processed = generated + sum(value for value in inputs if type(value) is int and value > 0)
            if processed:
                result.append(TokenIncrement(at, generated, "cline", "", str(path), processed))
    except (OSError, ValueError, TypeError) as error:
        logger.debug("Cannot read Cline usage path=%s error=%s", path, error)
    increments = tuple(result)
    print(increments)
    return increments


def _protobuf_fields(data: object) -> dict[int, list[int | bytes]]:
    """Decode one level of protobuf wire data into varint and byte fields.

    Parameters: data - serialized protobuf message bytes (other values yield no fields).
    Returns: field numbers mapped to their varint integers or length-delimited
        bytes, or an empty mapping when the data is not a valid message.
    """
    print(f"data_length={len(data) if isinstance(data, (bytes, bytearray)) else None}")
    fields: dict[int, list[int | bytes]] = {}
    position = 0

    def varint() -> int:
        """Read the varint at the current position.

        Parameters: none.
        Returns: the decoded unsigned integer.
        """
        print("parameters=none")
        nonlocal position
        amount = shift = 0
        while True:
            byte = data[position]
            position += 1
            amount |= (byte & 0x7F) << shift
            shift += 7
            if byte < 0x80:
                print(amount)
                return amount

    try:
        if not isinstance(data, (bytes, bytearray)):
            raise ValueError("not protobuf bytes")
        while position < len(data):
            key = varint()
            number, wire = key >> 3, key & 7
            if wire == 0:
                value: int | bytes = varint()
            elif wire == 2:
                size = varint()
                value = bytes(data[position:position + size])
                if len(value) != size:
                    raise ValueError("truncated field")
                position += size
            elif wire in (1, 5):
                position += 8 if wire == 1 else 4
                continue
            else:
                raise ValueError(f"unsupported wire type {wire}")
            fields.setdefault(number, []).append(value)
        if position != len(data):
            raise ValueError("truncated message")
    except (IndexError, ValueError):
        fields = {}
    print(f"fields={sorted(fields)}")
    return fields


def _protobuf_int(fields: dict[int, list[int | bytes]], number: int) -> int:
    """Read a non-negative varint field, treating absence as zero.

    Parameters: fields - decoded message fields; number - field number.
    Returns: the last varint value, or 0 when absent or not a varint.
    """
    print(f"fields={sorted(fields)} number={number}")
    values = [value for value in fields.get(number, ()) if isinstance(value, int)]
    result = values[-1] if values else 0
    print(result)
    return result


def _antigravity_workspace(database: sqlite3.Connection) -> str:
    """Read the workspace directory recorded for an Antigravity conversation.

    Parameters: database - open native conversation store.
    Returns: the absolute workspace path, or an empty string when unavailable.
    """
    print(f"database={database}")
    from urllib.parse import unquote, urlparse

    result = ""
    try:
        row = database.execute("SELECT data FROM trajectory_metadata_blob LIMIT 1").fetchone()
    except sqlite3.Error:
        row = None
    for workspace in _protobuf_fields(row[0] if row else b"").get(1, ()):
        uris = [value for value in _protobuf_fields(workspace).get(1, ()) if isinstance(value, bytes)]
        if uris:
            parsed = urlparse(uris[0].decode("utf-8", "replace"))
            result = unquote(parsed.path) if parsed.scheme == "file" else ""
            break
    print(result)
    return result


def _antigravity_increments(path: Path) -> tuple[TokenIncrement, ...]:
    """Read the usage of every model call stored in a native Antigravity conversation.

    Each completed model-call step's metadata carries a usage message whose
    uncached input (field 2), output (field 3) and cache-read input (field 5)
    form that request's processed tokens; output is the generated amount.

    Parameters: path - ``~/.gemini/antigravity-cli/conversations/<uuid>.db`` store.
    Returns: one increment per model call with generated and processed tokens.
    """
    print(f"path={path}")
    increments = []
    try:
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1) as database:
            project = project_key(_antigravity_workspace(database))
            for (metadata,) in database.execute("SELECT metadata FROM steps ORDER BY idx"):
                fields = _protobuf_fields(metadata)
                usage = [value for value in fields.get(9, ()) if isinstance(value, bytes)]
                if not usage:
                    continue
                counts = _protobuf_fields(usage[-1])
                generated = _protobuf_int(counts, 3)
                processed = generated + _protobuf_int(counts, 2) + _protobuf_int(counts, 5)
                stamps = [value for key in (8, 1) for value in fields.get(key, ()) if isinstance(value, bytes)]
                seconds = _protobuf_int(_protobuf_fields(stamps[0]), 1) if stamps else 0
                if processed > 0 and 0 < seconds < 32_503_680_000:
                    increments.append(TokenIncrement(seconds, generated, "antigravity", project, str(path), processed))
    except (OSError, sqlite3.Error) as error:
        logger.debug("Cannot read Antigravity usage path=%s error=%s", path, error)
    result = tuple(increments)
    print(f"increments={len(result)}")
    return result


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


def _unique_codex_copies(
    by_source: dict[str, tuple[TokenIncrement, ...]],
) -> list[TokenIncrement]:
    """Keep the most complete snapshot of a copied Codex rollout session."""
    selected: dict[str, tuple[TokenIncrement, ...]] = {}
    for source, increments in by_source.items():
        name = Path(source).name
        harness = increments[0].harness if increments else ""
        key = f"{harness}:{name}" if harness == "codex" and name.startswith("rollout-") else source
        previous = selected.get(key)
        total = sum(item.tokens for item in increments)
        previous_total = sum(item.tokens for item in previous) if previous else -1
        if total > previous_total:
            selected[key] = increments
    merged: list[TokenIncrement] = []
    for increments in selected.values():
        merged.extend(item for item in increments if item.tokens > 0)
    return merged


def _increments_to_projects(increments: Sequence[TokenIncrement]) -> dict[str, dict[str, int]]:
    """Fold processed usage into per-project local-day totals."""
    totals: dict[str, dict[str, int]] = {}
    for item in increments:
        amount = item.processed_tokens if item.processed_tokens is not None else item.tokens
        if amount <= 0:
            continue
        day = calendar_day(item.timestamp)
        project = item.project
        days = totals.setdefault(project, {})
        days[day] = days.get(day, 0) + amount
    return totals


def _read_json_object(path: Path) -> dict[str, Any]:
    """Read a JSON object, returning empty on missing or malformed files."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        logger.warning("Cannot load token usage document %s: %s", path, error)
        return {}
    return raw if isinstance(raw, dict) else {}


def _write_json_object(path: Path, document: dict[str, Any]) -> None:
    """Atomically write a JSON object with user-only permissions on the file."""
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(prefix=".token-usage-", dir=path.parent)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(document, output, separators=(",", ":"))
            os.replace(name, path)
            os.chmod(path, 0o600)
        finally:
            if os.path.exists(name):
                os.unlink(name)
    except OSError as error:
        logger.warning("Cannot save token usage document %s: %s", path, error)


def _read_source_state(path: Path) -> dict[str, dict[str, dict[str, int]]]:
    """Read retained per-source daily aggregates."""
    raw = _read_json_object(path)
    sources: dict[str, dict[str, dict[str, int]]] = {}
    for identifier, projects in raw.items():
        if not isinstance(identifier, str) or not isinstance(projects, dict):
            continue
        valid = {
            cwd: {
                day: amount
                for day, amount in days.items()
                if isinstance(day, str) and isinstance(amount, int) and amount > 0
            }
            for cwd, days in projects.items()
            if isinstance(cwd, str) and isinstance(days, dict)
        }
        sources[identifier] = valid
    return sources


def _unique_project_maps(
    sources: dict[str, dict[str, dict[str, int]]],
    identifiers: dict[str, str],
) -> list[tuple[str, dict[str, dict[str, int]]]]:
    """Select the most complete retained usage snapshot of each native source.

    Parameters: sources - source paths with project day counts; identifiers -
        source paths with provider home or registry label.
    Returns: harness and deduplicated project usage maps.
    """
    print(f"sources={object.__repr__(sources)} identifiers={object.__repr__(identifiers)}")
    selected = {}
    harnesses = {account: harness_kind_for_root(account) for account in set(identifiers.values())}
    for path, projects in sources.items():
        name = Path(path).name
        account = identifiers.get(path, "")
        harness = harnesses.get(account, "")
        key = f"{harness}:{name}" if harness == "codex" and name.startswith("rollout-") else path
        total = sum(sum(days.values()) for days in projects.values())
        previous = selected.get(key)
        if previous is None or total > previous[0]:
            selected[key] = (total, harness, projects)
    result = [(kind, projects) for _, kind, projects in selected.values()]
    print(f"result sources={len(result)}")
    return result


def _merge_project_maps(
    maps: Iterable[dict[str, dict[str, int]]],
) -> dict[str, dict[str, int]]:
    """Sum per-project daily totals from unique source snapshots."""
    totals: dict[str, dict[str, int]] = {}
    for projects in maps:
        for cwd, days in projects.items():
            bucket = totals.setdefault(cwd, {})
            for day, amount in days.items():
                if amount > 0:
                    bucket[day] = bucket.get(day, 0) + amount
    return totals


def _daily_from_projects(by_project: dict[str, dict[str, int]]) -> dict[str, int]:
    """Sum every project into workspace-level daily totals."""
    totals: dict[str, int] = {}
    for days in by_project.values():
        for day, amount in days.items():
            if amount > 0:
                totals[day] = totals.get(day, 0) + amount
    return totals


def _local_noon_timestamp(day: str) -> float:
    """Return the Unix timestamp of local noon on an ISO calendar day.

    Daily aggregates are anchored mid-day so ``calendar_day`` maps them back
    to the same local day regardless of timezone offset.

    Args:
        day: ISO local date string such as ``2026-11-25``.

    Returns:
        Epoch seconds at 12:00 local time on that day.
    """
    return datetime.fromisoformat(f"{day}T12:00:00").timestamp()


def _vibe_admin_increments(
    base: Path,
) -> tuple[dict[str, Any], tuple[TokenIncrement, ...]]:
    """Read the cached Vibe admin daily tokens and convert them to increments.

    The scrape itself runs periodically from the activity publisher (see
    ``acc_activity_stats``); this read-only path only loads the cached state so
    the fast token scan never blocks on the network. The noon-anchored daily
    totals feed only the retained daily/total graph — never the live rate
    stream, which the local journal owns (see ``_vibe_session_increments``) —
    so an hourly rate window never mixes a full-day total with live deltas.

    Args:
        base: ACC tracker state directory holding ``vibe_admin_usage.json``.

    Returns:
        ``(state, increments)`` where increments carry harness ``vibe``, one
        per cached local day, anchored at local noon.
    """
    if not vibe_admin_usage.scraping_enabled():
        return {}, tuple()
    state = vibe_admin_usage.load_state(base)
    identifier = f"{vibe_admin_usage.VIBE_SOURCE_PREFIX}{vibe_admin_usage.workspace_id()}"
    increments = tuple(
        TokenIncrement(
            timestamp=_local_noon_timestamp(day),
            tokens=amount,
            harness="vibe",
            project="",
            source=identifier,
            processed_tokens=amount,
        )
        for day, amount in sorted(vibe_admin_usage.daily_map(state).items())
    )
    return state, increments


def collect_usage(
    home: Path | None = None,
    *,
    state_dir: Path | None = None,
) -> UsageSnapshot:
    """Walk native histories and publish retained workspace and harness totals.

    Parameters: home - optional isolated CLI history root; state_dir - tracker
        directory for retained and published usage.
    Returns: current token deltas and retained daily/project totals.
    """
    print(f"home={home} state_dir={state_dir}")
    root = resolve_usage_home(home)
    base = tracker_state_dir(state_dir)
    state_path = base / SOURCE_STATE_FILENAME
    ids_path = base / SOURCE_IDS_FILENAME
    sources = _read_source_state(state_path)
    identifiers = {
        key: value
        for key, value in _read_json_object(ids_path).items()
        if isinstance(key, str) and isinstance(value, str)
    }
    by_source: dict[str, tuple[TokenIncrement, ...]] = {}
    seen: set[Path] = set()

    def remember(path: Path, increments: tuple[TokenIncrement, ...], account: str) -> None:
        """Record a distinct token source and its latest project increments."""
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        if resolved in seen:
            return
        seen.add(resolved)
        identifier = str(resolved)
        identifiers.setdefault(identifier, account)
        if increments:
            by_source[identifier] = increments
            sources[identifier] = _increments_to_projects(increments)

    for cli_root in sorted(root.glob(".codex*")):
        harness = harness_kind_for_root(cli_root.name)
        if not harness:
            continue
        sessions = cli_root / "sessions"
        if not sessions.is_dir():
            continue
        for path in sessions.rglob("*.jsonl"):
            remember(
                path,
                _cached_file(path, lambda current=path, kind=harness: _codex_increments(current, kind)),
                cli_root.name,
            )

    for cli_root in sorted(root.glob(".claude*")):
        harness = harness_kind_for_root(cli_root.name) or "claude"
        projects = cli_root / "projects"
        if not projects.is_dir():
            continue
        for path in projects.rglob("*.jsonl"):
            remember(
                path,
                _cached_file(path, lambda current=path, kind=harness: _claude_increments(current, kind)),
                cli_root.name,
            )

    opencode_db = root / ".local" / "share" / "opencode" / "opencode.db"
    remember(opencode_db, _cached_file(opencode_db, lambda: _opencode_increments(opencode_db)), "opencode")

    gemini_files: set[Path] = set()
    for folder in ("tmp", "chats", "sessions"):
        gemini_root = root / ".gemini" / folder
        if gemini_root.is_dir():
            gemini_files.update(gemini_root.rglob("*.json"))
    for path in sorted(gemini_files):
        remember(path, _cached_file(path, lambda current=path: _gemini_increments(current)), "gemini")

    grok_log = root / ".grok" / "logs" / "unified.jsonl"
    remember(grok_log, _cached_file(grok_log, lambda: _grok_increments(grok_log)), ".grok")

    for path in (root / ".cline/data/sessions").rglob("*.messages.json"):
        remember(path, _cached_file(path, lambda current=path: _cline_increments(current)), ".cline")

    stale_streams = str((base / "antigravity").resolve()) + os.sep
    for stale in [key for key in sources if key.startswith(stale_streams) and key.endswith(".jsonl")]:
        sources.pop(stale, None)
        identifiers.pop(stale, None)
    for path in sorted((root / ".gemini" / "antigravity-cli" / "conversations").glob("*.db")):
        remember(path, _cached_file(path, lambda current=path: _antigravity_increments(current)), "antigravity")

    # Live Vibe rate rows come from the local session journals only; they feed
    # the increment stream (rates) but not the retained daily sources, which
    # the admin scrape owns workspace-wide.
    vibe_sessions = root / ".vibe" / "logs" / "session"
    if vibe_sessions.is_dir():
        for journal_dir in sorted(path for path in vibe_sessions.rglob("journal") if path.is_dir()):
            session_dir = journal_dir.parent
            vibe_rows = _vibe_session_increments(session_dir)
            if vibe_rows:
                by_source[str(session_dir)] = vibe_rows

    vibe_state, vibe_increments = _vibe_admin_increments(base)
    if vibe_increments:
        identifier = vibe_increments[0].source
        sources[identifier] = _increments_to_projects(vibe_increments)
        identifiers.setdefault(identifier, "vibe-admin")
    else:
        for stale in [key for key in sources if key.startswith(vibe_admin_usage.VIBE_SOURCE_PREFIX)]:
            sources.pop(stale, None)
            identifiers.pop(stale, None)

    unique_maps = _unique_project_maps(sources, identifiers)
    by_project = _merge_project_maps(projects for _, projects in unique_maps)
    daily = _daily_from_projects(by_project)
    daily_by_harness: dict[str, dict[str, int]] = {}
    for kind, projects in unique_maps:
        if not kind:
            continue
        counts = daily_by_harness.setdefault(kind, {})
        for day, count in _daily_from_projects(projects).items():
            counts[day] = counts.get(day, 0) + count
    increments = _unique_codex_copies(by_source)
    _write_json_object(state_path, sources)
    _write_json_object(ids_path, identifiers)
    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "token_metric": "processed",
        "daily": daily,
        "daily_by_harness": daily_by_harness,
        "by_project": by_project,
        "vibe_admin": {
            "enabled": vibe_admin_usage.scraping_enabled(),
            "login_required": vibe_admin_usage.needs_login(vibe_state),
            "fetched_day": vibe_state.get("fetched_day"),
            "error": vibe_state.get("error"),
        },
    }
    _write_json_object(base / DAILY_PAYLOAD_FILENAME, payload)
    logger.debug(
        "Published daily token usage days=%s projects=%s sources=%s increments=%s path=%s",
        len(daily),
        len(by_project),
        len(sources),
        len(increments),
        base / DAILY_PAYLOAD_FILENAME,
    )
    result = UsageSnapshot(increments=increments, daily=daily, by_project=by_project)
    print(f"increments={len(increments)} daily={daily} by_project={by_project}")
    return result


def scan_token_increments(home: Path | None = None, *, state_dir: Path | None = None) -> list[TokenIncrement]:
    """Walk CLI histories under ``home`` into timestamped token increments.

    Args:
        home: Directory containing ``.codex``, ``.claude``, and related trees.
        state_dir: ACC tracker state directory used to retain daily totals.

    Returns:
        Increments with harness ids already applied. Empty when nothing
        reported a counter.
    """
    return collect_usage(home, state_dir=state_dir).increments


def tokens_in_window(
    increments: Sequence[TokenIncrement],
    *,
    now: float,
    window_seconds: float,
    harness: str | None = None,
) -> int:
    """Return the reported tokens whose timestamps fall in ``(now - window, now]``.

    Args:
        increments: Timestamped deltas from :func:`scan_token_increments`.
        now: Window end as Unix epoch seconds.
        window_seconds: Window length in seconds; this helper returns counts, not rates.
        harness: When set, only this harness is summed.

    Returns:
        Non-negative token count. Zero when nothing fell in the window.
    """
    start = now - window_seconds
    total = 0
    for item in increments:
        if harness is not None and item.harness != harness:
            continue
        if start < item.timestamp <= now and item.tokens > 0:
            total += item.tokens
    return total


def harness_rates(
    increments: Sequence[TokenIncrement],
    *,
    now: datetime,
    window_seconds: float = 60.0,
    harnesses: Iterable[tuple[str, str]] = DEFAULT_RATE_HARNESSES,
) -> list[dict[str, object]]:
    """Build per-harness rate rows for the model-status payload.

    CLI usage often arrives once per response, so a one-second count produces
    completion-sized spikes. Publish the rolling minute count divided by 60
    as tok/s by default. Minute/hour fields remain reported token counts.
    A harness without any counters is ``None``; an empty window is zero.

    Args:
        increments: Timestamped deltas.
        now: Window end.
        window_seconds: Positive finite averaging interval for ``tokens_per_second``.
        harnesses: ``(kind, label)`` pairs to emit, in display order.

    Returns:
        JSON-ready rows with ``kind``, ``label``, ``tokens_per_second``,
        ``tokens_per_minute``, and ``tokens_per_hour``.

    Raises:
        ValueError: When the averaging interval is not positive and finite.
    """
    if not math.isfinite(window_seconds) or window_seconds <= 0:
        raise ValueError("Rate window must be positive finite seconds")
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now_ts = now.timestamp()
    known = {item.harness for item in increments}
    rows: list[dict[str, object]] = []
    for kind, label in harnesses:
        if kind not in known:
            per_second: float | None = None
            per_minute: int | None = None
            per_hour: int | None = None
        else:
            per_second = tokens_in_window(
                increments, now=now_ts, window_seconds=window_seconds, harness=kind
            ) / window_seconds
            per_minute = tokens_in_window(
                increments, now=now_ts, window_seconds=60.0, harness=kind
            )
            per_hour = tokens_in_window(
                increments, now=now_ts, window_seconds=3600.0, harness=kind
            )
        rows.append(
            {
                "kind": kind,
                "label": label,
                "tokens_per_second": per_second,
                "tokens_per_minute": per_minute,
                "tokens_per_hour": per_hour,
            }
        )
    return rows


def harness_has_minute_activity(row: dict[str, object]) -> bool:
    """True when a published harness row reported tokens in the last minute."""
    value = row.get("tokens_per_minute")
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def active_harness_rates(rows: Sequence[dict[str, object]]) -> list[dict[str, object]]:
    """Keep harness rows that have tokens-per-minute activity.

    Idle 0 tok/s rows and missing counters are omitted from the status menu
    and ``model-status`` plain text. Hour-only totals stay in the JSON payload.
    """
    return [row for row in rows if harness_has_minute_activity(row)]


@log_call(logger)
def build_published_harness_rates(
    home: Path | None = None,
    now: datetime | None = None,
    state_dir: Path | None = None,
) -> list[dict[str, object]]:
    """Scan CLI histories, publish daily totals, and return tok/s rows.

    Args:
        home: CLI history root; defaults via :func:`resolve_usage_home`.
        now: Window end; defaults to UTC now.
        state_dir: Tracker state directory for the daily document PA reads.

    Returns:
        Harness rate rows including ``tokens_per_second``.
    """
    reference = now or datetime.now(timezone.utc)
    snapshot = collect_usage(home, state_dir=state_dir)
    rows = harness_rates(snapshot.increments, now=reference)
    logger.debug(
        "harness rates built home=%s rows=%s known=%s daily_days=%s",
        home,
        len(rows),
        sum(1 for row in rows if row["tokens_per_second"] is not None),
        len(snapshot.daily),
    )
    return rows
