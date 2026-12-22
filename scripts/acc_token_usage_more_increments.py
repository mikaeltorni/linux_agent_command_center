"""scripts/acc_token_usage.py — more_increments slice.
"""
from __future__ import annotations


import json
import math
import sqlite3
from pathlib import Path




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
