"""Read confirmed Claude Code turn timing for completed ACC workflows."""

from datetime import datetime, timezone
from functools import lru_cache
import json
from pathlib import Path
import sys

from acc_runtime_history import source_spans, timed_records, timestamp
from session_worktree import _claude_session_files

TAIL_BYTES = 256 * 1024


def claude_transcript(row: dict) -> Path | None:
    """Locate the session's own transcript, excluding its subagent files.

    Parameters: row - registry metadata.
    Returns: the main transcript path or None before Claude creates it.
    """
    print("row=<private session>", file=sys.stderr)
    env = row.get("launch_env")
    env = env if isinstance(env, dict) else {}
    session = str(row.get("runtime_session_id") or "")
    files = _claude_session_files(session, str(env.get("CLAUDE_CONFIG_DIR") or ""))
    result = next((path for path in reversed(files) if path.stem == session), None)
    print(result, file=sys.stderr)
    return result


def native_model(record: dict) -> str:
    """Read the model behind a main-conversation reply.

    Parameters: record - one decoded transcript record.
    Returns: the native model id, or empty text for helper, error and other records.
    """
    print("record=<private transcript record>", file=sys.stderr)
    message = record.get("message")
    model = message.get("model") if isinstance(message, dict) else None
    usable = (record.get("type") == "assistant" and not record.get("isSidechain")
              and isinstance(model, str) and not model.startswith("<"))
    result = model.strip() if usable else ""
    print(result, file=sys.stderr)
    return result


def claude_task_timing(row: dict, started: datetime, cutoff: datetime) -> tuple | None:
    """Time finished turns that ran under a single model and reasoning effort.

    Parameters: row - registry metadata; started - task boundary; cutoff - last plan edit.
    Returns: (model, effort) and UTC active intervals, or None without unambiguous evidence.
    """
    print(f"row=<private session> started={started} cutoff={cutoff}", file=sys.stderr)
    result = None
    path = claude_transcript(row)
    if path is not None:
        selectors = set()
        for record in timed_records(path, (b'"assistant"',)):
            model, effort = native_model(record), record.get("effort")
            at = timestamp(record.get("timestamp"))
            if (model and isinstance(effort, str) and effort.strip() and at is not None
                    and started.timestamp() <= at <= cutoff.timestamp()):
                selectors.add((model, effort.strip().lower()))
        if len(selectors) == 1:
            intervals = [(datetime.fromtimestamp(start, timezone.utc), datetime.fromtimestamp(end, timezone.utc))
                         for _, start, end in source_spans("claude", path)]
            result = next(iter(selectors)), intervals
    print(result, file=sys.stderr)
    return result


def claude_live_selectors(row: dict) -> tuple[str, str]:
    """Read the model and effort of the latest main reply from the transcript's end.

    Parameters: row - registry metadata.
    Returns: native model and normalized effort, both empty before the first reply.
    """
    print("row=<private session>", file=sys.stderr)
    result = "", ""
    path = claude_transcript(row)
    if path is not None:
        info = path.stat()
        result = _reply_selectors(path, (info.st_ino, info.st_mtime_ns, info.st_size))
    print(result, file=sys.stderr)
    return result


@lru_cache(maxsize=256)
def _reply_selectors(path: Path, version: tuple[int, int, int]) -> tuple[str, str]:
    """Search one version of a transcript backwards for its latest main reply.

    Parameters: path - transcript; version - inode, change time and size, so an
        unchanged transcript is read once.
    Returns: native model and normalized effort, both empty before the first reply.
    """
    print(f"path=<private transcript> version={version}", file=sys.stderr)
    result = "", ""
    with path.open("rb") as stream:
        size = stream.seek(0, 2)
        window = TAIL_BYTES
        while not result[0]:
            stream.seek(max(0, size - window))
            for line in reversed(stream.read(window).splitlines()):
                if b'"assistant"' not in line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue  # the window may start inside a record
                model = native_model(record) if isinstance(record, dict) else ""
                if model:
                    result = model, str(record.get("effort") or "").strip().lower()
                    break
            if window >= size:
                break
            window *= 4
    print(result, file=sys.stderr)
    return result
