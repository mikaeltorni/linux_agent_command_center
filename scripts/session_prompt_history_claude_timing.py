"""Read confirmed Claude Code turn timing for completed ACC workflows."""

from datetime import datetime, timezone
from pathlib import Path
import sys

from acc_runtime_history import claude_spans, timed_records, timestamp
from session_worktree import _claude_session_files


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
                         for _, start, end in claude_spans(path)]
            result = next(iter(selectors)), intervals
    print(result, file=sys.stderr)
    return result
