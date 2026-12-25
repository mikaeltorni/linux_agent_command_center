#!/usr/bin/env python3
"""Read the Antigravity state that the native acc-antigravity-hook records."""

import os
import sys

# Sessions opened before an upgrade still run this file as their hook.
if __name__ == "__main__":
    hook = os.path.join(os.path.dirname(os.path.abspath(__file__)), "acc-antigravity-hook")
    os.execv(hook, [hook, *sys.argv[1:]])

from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
from uuid import UUID

ACTIVE = {"working", "tool_use"}
OPEN = ACTIVE | {"reviewing"}
CONTINUATION_PREFIX = "ag-resume-"


def antigravity_question_picker(pane_text: str) -> bool:
    """Identify a numbered question with live picker controls near the footer.

    Parameters: pane_text - current Antigravity terminal capture.
    Returns: whether the picker is waiting for a selection.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    tail = "\n".join(pane_text.rstrip().splitlines()[-4:])
    result = bool(
        re.search(r"^\s*Question\s+\d+/\d+:", pane_text, re.MULTILINE)
        and re.search(r"Navigate\s*·\s*enter Select\s*·\s*esc Skip(?:\s*·\s*ctrl\+r Review)?\s*$",
                      tail, re.MULTILINE | re.IGNORECASE)
    )
    print(result, file=sys.stderr)
    return result


def antigravity_footer_model(pane_text: str) -> str:
    """Read the selected model only from the last nonblank native status line.

    Parameters: pane_text - current Antigravity terminal capture including scrollback.
    Returns: catalog display label or an empty string when the footer is hidden.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    from agent_model_catalog import ANTIGRAVITY_MODELS

    footer = pane_text.rstrip().rpartition("\n")[2].strip()
    match = re.fullmatch(
        r"(?:\? for shortcuts\s+[\w-]+|accept-edits)\s*·\s*([^·]+?)(?:\s*·\s*[\w-]+)?",
        footer,
    )
    label = match[1].casefold() if match else ""
    result = next((spec.label for spec in ANTIGRAVITY_MODELS if spec.label.casefold() == label), "")
    print(result, file=sys.stderr)
    return result


def saved_conversation_exists(home, conversation):
    """Check that an exact native conversation can be selected on this machine.

    Parameters: home - Antigravity user's home directory; conversation - native conversation UUID.
    Returns: whether the provider's corresponding conversation database exists.
    """
    print(f"home={home} conversation={conversation}", file=sys.stderr)
    try:
        canonical = str(UUID(conversation))
    except (ValueError, TypeError, AttributeError):
        print(False, file=sys.stderr)
        return False
    result = conversation == canonical and (
        home / ".gemini" / "antigravity-cli" / "conversations" / f"{canonical}.db"
    ).is_file()
    print(result, file=sys.stderr)
    return result


def launch_status_path(root, token):
    """Locate the native status sample for one tracker launch.

    Parameters: root - tracker state directory; token - exact tracker launch token.
    Returns: the launch-specific sample path alongside the native journals.
    """
    print(f"root={root} token=<redacted>", file=sys.stderr)
    path = root / "antigravity" / f"{sha256(token.encode()).hexdigest()}.launch"
    print(path, file=sys.stderr)
    return path


@lru_cache(maxsize=128)
def finished_turn(path, token, modified_ns):
    """Recover the last native turn boundary for an idle launch, including older journals.

    Parameters: path - conversation journal, token - exact launch identity,
        modified_ns - journal revision for cache invalidation.
    Returns: ISO start and finish times, or an empty mapping without a confirmed end.
    """
    print(f"path={path} token=<redacted> modified_ns={modified_ns}", file=sys.stderr)
    result = {}
    previous = {}
    with path.open("rb") as stream:
        for line in stream:
            try:
                row = json.loads(line)
            except ValueError:
                previous = {}
                continue
            if not isinstance(row, dict) or row.get("launch") != token:
                previous = {}
                continue
            if row.get("turn"):
                result = {}
            elif previous.get("turn") and row.get("state") in {"idle", "error"}:
                start = previous.get("started_at") or previous["at"]
                result = {
                    "started_at": datetime.fromtimestamp(start, timezone.utc).isoformat(),
                    "completed_at": datetime.fromtimestamp(row["at"], timezone.utc).isoformat(),
                }
            previous = row
    print(result, file=sys.stderr)
    return result


def read_launch_status(root, token, *, include_finish=False):
    """Read the latest native sample for a specific running instance.

    Parameters: root - tracker state directory, token - exact tracker launch token,
        include_finish - recover the last completed turn for an idle taskbar tile.
    Returns: a status object, or an empty dict when no valid sample is available.
    """
    print(f"root={root} token=<redacted> include_finish={include_finish}", file=sys.stderr)
    result = {}
    if token:
        try:
            row = json.loads(launch_status_path(root, token).read_text())
            if isinstance(row, dict) and isinstance(row.get("state"), str):
                result = row
                if include_finish and row["state"] in {"idle", "error"}:
                    journal = root / "antigravity" / f"{UUID(str(row['conversation']))}.jsonl"
                    result.update(finished_turn(journal, token, journal.stat().st_mtime_ns))
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            pass
    print(result, file=sys.stderr)
    return result


def is_antigravity_continuation(kind, turn_id):
    """Recognize automatic turn IDs created by this bridge.

    Parameters: kind - owning provider; turn_id - native hook identifier.
    Returns: whether the turn continues the previous task clock.
    """
    print(f"kind={kind} turn_id={turn_id}", file=sys.stderr)
    result = kind == "antigravity" and turn_id.startswith(CONTINUATION_PREFIX)
    print(result, file=sys.stderr)
    return result
