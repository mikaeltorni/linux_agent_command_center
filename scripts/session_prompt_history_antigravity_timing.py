"""Read confirmed Antigravity turn timing and live selectors for ACC workflows."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from acc_runtime_history import source_spans, timed_records, timestamp
from agent_model_catalog import split_model_effort
from session_prompt_antigravity import antigravity_transcript_files

TAIL_BYTES = 256 * 1024


def _valid_antigravity_session_id(session_id: str) -> str:
    """Accept a conversation ID only when it is one safe path segment.

    Parameters: session_id - candidate conversation identifier.
    Returns: the stripped identifier, or an empty string when unsafe.
    """
    print(f"session_id={session_id}", file=sys.stderr)
    cleaned = (session_id or "").strip()
    unsafe = cleaned in {"", ".", ".."} or "/" in cleaned or "\\" in cleaned
    result = "" if unsafe else cleaned
    print(result, file=sys.stderr)
    return result


def antigravity_journal(row: dict, state_dir: Path) -> Path | None:
    """Locate the ACC-sanitized Antigravity status journal for one session.

    Parameters: row - registry metadata; state_dir - ACC tracker state directory.
    Returns: the conversation journal path, or None when absent or unsafe.
    """
    print(f"row=<private session> state_dir={state_dir}", file=sys.stderr)
    safe_id = _valid_antigravity_session_id(str(row.get("runtime_session_id") or ""))
    candidate = Path(state_dir) / "antigravity" / f"{safe_id}.jsonl" if safe_id else None
    result = candidate if candidate is not None and candidate.is_file() else None
    print(result, file=sys.stderr)
    return result


def native_model(record: dict) -> str:
    """Read the model slug recorded on a native Antigravity planner reply.

    Parameters: record - one decoded transcript record.
    Returns: the native model slug, or empty text for non-model or helper records.
    """
    print("record=<private transcript record>", file=sys.stderr)
    model = record.get("model")
    usable = (
        record.get("type") == "PLANNER_RESPONSE"
        and isinstance(model, str)
        and bool(model.strip())
        and not model.strip().startswith("<")
    )
    result = model.strip() if usable else ""
    print(result, file=sys.stderr)
    return result


def antigravity_task_timing(row: dict, started: datetime, cutoff: datetime,
                            state_dir: Path) -> tuple | None:
    """Time finished Antigravity turns that ran under one model and reasoning effort.

    Parameters: row - registry metadata; started - task boundary; cutoff - last plan edit;
        state_dir - ACC tracker state directory containing Antigravity status journals.
    Returns: (model, effort) and UTC active intervals, or None without unambiguous evidence.
    """
    print(f"row=<private session> started={started} cutoff={cutoff} state_dir={state_dir}", file=sys.stderr)
    result = None
    journal = antigravity_journal(row, state_dir)
    files = antigravity_transcript_files(row)
    if journal is not None and files:
        selectors = set()
        for path in files:
            for record in timed_records(path, (b'"PLANNER_RESPONSE"',)):
                model = native_model(record)
                at = timestamp(record.get("created_at"))
                if model and at is not None and started.timestamp() <= at <= cutoff.timestamp():
                    _, effort = split_model_effort("antigravity", model)
                    selectors.add((model, effort))
        if len(selectors) == 1:
            intervals = [
                (datetime.fromtimestamp(start, timezone.utc), datetime.fromtimestamp(end, timezone.utc))
                for _, start, end in source_spans("antigravity", journal)
            ]
            result = next(iter(selectors)), intervals
    print(result, file=sys.stderr)
    return result


def antigravity_live_selectors(row: dict) -> tuple[str, str]:
    """Read the model and effort of the latest planner reply from the transcript's end.

    Parameters: row - registry metadata.
    Returns: native model slug and normalized effort, both empty before the first reply.
    """
    print("row=<private session>", file=sys.stderr)
    result = "", ""
    files = antigravity_transcript_files(row)
    if files:
        with files[0].open("rb") as stream:
            size = stream.seek(0, 2)
            window = TAIL_BYTES
            while not result[0]:
                stream.seek(max(0, size - window))
                for line in reversed(stream.read(window).splitlines()):
                    if b'"PLANNER_RESPONSE"' not in line:
                        continue
                    try:
                        record = json.loads(line)
                    except ValueError:
                        continue  # the window may start inside a record
                    model = native_model(record) if isinstance(record, dict) else ""
                    if model:
                        _, effort = split_model_effort("antigravity", model)
                        result = model, effort
                        break
                if window >= size:
                    break
                window *= 4
    print(result, file=sys.stderr)
    return result
