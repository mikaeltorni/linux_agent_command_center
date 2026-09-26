#!/usr/bin/env python3
"""Count reported CLI tokens and estimate per-harness tokens-per-second.

Agent Command Center owns this walk. It reads the same local Codex, Claude,
OpenCode, and Gemini history shapes Phrase Automation used to scan, but it
does not import or call that project. Counters are reported values only —
records without a usage field are skipped, never estimated from prompt text.

Codex-family homes map to harness ids (``.codex`` / ``.codex-account-N`` →
``codex``, ``.codex-qwen`` → ``qwen``, and so on) so numbered instances never
become their own rate rows.

Components:
  - ``scan_token_increments``: walk CLI histories into timestamped deltas
  - ``tokens_in_window``: sum increments whose timestamps fall in a window
  - ``harness_rates``: per-harness tok/s rows for the model-status payload
"""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Sequence

from acc_logging_utils import get_logger, log_call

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
    ("cline", "Cline"),
    ("api", "API"),
)

_FILE_CACHE: dict[str, tuple[float, int, tuple["TokenIncrement", ...]]] = {}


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
    """

    timestamp: float
    tokens: int
    harness: str
    project: str
    source: str


def harness_kind_for_root(name: str) -> str:
    """Map a CLI home directory name to an ACC harness kind.

    Numbered Codex accounts (``.codex-account-2``) stay on the Codex harness.
    Dedicated Codex-family homes keep their own kind.

    Args:
        name: Basename of a home directory such as ``.codex-account-2``.

    Returns:
        Harness kind string, or empty when the name is not a known CLI home.
    """
    if name == ".codex-qwen":
        return "qwen"
    if name == ".codex-openrouter":
        return "openrouter"
    if name == ".codex-nvidia":
        return "nvidia"
    if name.startswith(".codex"):
        return "codex"
    if name.startswith(".claude"):
        return "claude"
    if name == ".grok":
        return "grok"
    if name.startswith(".cline"):
        return "cline"
    if name == ".gemini":
        return "gemini"
    return ""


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
    """Emit positive deltas of Codex's cumulative session counter."""
    increments: list[TokenIncrement] = []
    previous = 0
    cwd = ""
    source = str(path)
    for event in _records(path):
        payload = event.get("payload") or {}
        if event.get("type") in {"session_meta", "turn_context"}:
            cwd = payload.get("cwd") or cwd
        if event.get("type") != "event_msg" or payload.get("type") != "token_count":
            continue
        usage = (payload.get("info") or {}).get("total_token_usage") or {}
        current = usage.get("total_tokens")
        if not isinstance(current, int) or current < 0:
            continue
        timestamp = parse_timestamp(event.get("timestamp"))
        if timestamp is None:
            continue
        delta = current - previous if current >= previous else current
        previous = current
        if delta > 0:
            increments.append(
                TokenIncrement(
                    timestamp=timestamp,
                    tokens=delta,
                    harness=harness,
                    project=project_key(cwd),
                    source=source,
                )
            )
    return tuple(increments)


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


def _opencode_increments(path: Path) -> tuple[TokenIncrement, ...]:
    """Sum assistant-message usage from OpenCode's read-only SQLite store."""
    increments: list[TokenIncrement] = []
    if not path.is_file():
        return tuple()
    source = str(path)
    try:
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1) as database:
            try:
                directories = dict(database.execute("SELECT id, directory FROM session"))
                rows = database.execute("SELECT time_created, data, session_id FROM message")
            except sqlite3.OperationalError:
                directories = {}
                rows = (
                    (timestamp, data, "")
                    for timestamp, data in database.execute("SELECT time_created, data FROM message")
                )
            for timestamp, data, session_id in rows:
                try:
                    message = json.loads(data)
                except (TypeError, ValueError):
                    continue
                if message.get("role") != "assistant":
                    continue
                tokens = message.get("tokens") or {}
                cache = tokens.get("cache") or {}
                amount = tokens.get("total")
                if not isinstance(amount, int):
                    amount = sum(
                        value
                        for value in (
                            tokens.get("input"),
                            tokens.get("output"),
                            cache.get("read"),
                            cache.get("write"),
                        )
                        if isinstance(value, int) and value > 0
                    )
                parsed = parse_timestamp(timestamp)
                if not isinstance(amount, int) or amount <= 0 or parsed is None:
                    continue
                increments.append(
                    TokenIncrement(
                        timestamp=parsed,
                        tokens=amount,
                        harness="opencode",
                        project=project_key(directories.get(session_id)),
                        source=source,
                    )
                )
    except (OSError, sqlite3.Error) as error:
        logger.warning("Cannot read OpenCode usage %s: %s", path, error)
    return tuple(increments)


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


def _cached_file(
    path: Path, loader: Callable[[], tuple[TokenIncrement, ...]],
) -> tuple[TokenIncrement, ...]:
    """Return parsed increments for ``path``, reusing an mtime/size cache."""
    try:
        stat = path.stat()
    except OSError as error:
        logger.debug("token history missing path=%s: %s", path, error)
        return tuple()
    key = str(path.resolve())
    cached = _FILE_CACHE.get(key)
    if cached is not None and cached[0] == stat.st_mtime and cached[1] == stat.st_size:
        return cached[2]
    increments = loader()
    _FILE_CACHE[key] = (stat.st_mtime, stat.st_size, increments)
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
        merged.extend(increments)
    return merged


def scan_token_increments(home: Path | None = None) -> list[TokenIncrement]:
    """Walk CLI histories under ``home`` into timestamped token increments.

    Args:
        home: Directory containing ``.codex``, ``.claude``, and related trees.

    Returns:
        Increments with harness ids already applied. Empty when nothing
        reported a counter.
    """
    root = resolve_usage_home(home)
    by_source: dict[str, tuple[TokenIncrement, ...]] = {}
    seen: set[Path] = set()

    def remember(path: Path, increments: tuple[TokenIncrement, ...]) -> None:
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        if resolved in seen:
            return
        seen.add(resolved)
        if increments:
            by_source[str(resolved)] = increments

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
            )

    opencode_db = root / ".local" / "share" / "opencode" / "opencode.db"
    remember(opencode_db, _cached_file(opencode_db, lambda: _opencode_increments(opencode_db)))

    gemini_files: set[Path] = set()
    for folder in ("tmp", "chats", "sessions"):
        gemini_root = root / ".gemini" / folder
        if gemini_root.is_dir():
            gemini_files.update(gemini_root.rglob("*.json"))
    for path in sorted(gemini_files):
        remember(path, _cached_file(path, lambda current=path: _gemini_increments(current)))

    increments = _unique_codex_copies(by_source)
    logger.debug(
        "token scan home=%s sources=%s increments=%s",
        root,
        len(by_source),
        len(increments),
    )
    return increments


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
        window_seconds: Window length (1 for tok/s, 60 for tok/min, …).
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
    window_seconds: float = 1.0,
    harnesses: Iterable[tuple[str, str]] = DEFAULT_RATE_HARNESSES,
) -> list[dict[str, object]]:
    """Build per-harness rate rows for the model-status payload.

    A harness that never reported a counter is ``tokens_per_second: None``
    (render as n/a). A harness with counters but nothing in the window is 0.

    Args:
        increments: Timestamped deltas.
        now: Window end.
        window_seconds: Rolling window length in seconds.
        harnesses: ``(kind, label)`` pairs to emit, in display order.

    Returns:
        JSON-ready rows with ``kind``, ``label``, and ``tokens_per_second``.
    """
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now_ts = now.timestamp()
    known = {item.harness for item in increments}
    rows: list[dict[str, object]] = []
    for kind, label in harnesses:
        if kind not in known:
            rate: int | None = None
        else:
            rate = tokens_in_window(
                increments, now=now_ts, window_seconds=window_seconds, harness=kind
            )
        rows.append({"kind": kind, "label": label, "tokens_per_second": rate})
    return rows


@log_call(logger)
def build_published_harness_rates(
    home: Path | None = None,
    now: datetime | None = None,
) -> list[dict[str, object]]:
    """Scan CLI histories and return the tok/s rows published on the payload.

    Args:
        home: CLI history root; defaults via :func:`resolve_usage_home`.
        now: Window end; defaults to UTC now.

    Returns:
        Harness rate rows including ``tokens_per_second``.
    """
    reference = now or datetime.now(timezone.utc)
    increments = scan_token_increments(home)
    rows = harness_rates(increments, now=reference)
    logger.debug(
        "harness rates built home=%s rows=%s known=%s",
        home,
        len(rows),
        sum(1 for row in rows if row["tokens_per_second"] is not None),
    )
    return rows
