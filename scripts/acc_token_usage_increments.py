"""scripts/acc_token_usage.py — increments slice.
"""
from __future__ import annotations


import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence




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
