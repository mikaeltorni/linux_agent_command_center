#!/usr/bin/env python3
"""Read the ACC agent snapshot for the AFK indicator."""
import json
import os
from pathlib import Path


def read_snapshot(path):
    """Read a published snapshot, tolerating missing or malformed data.

    Parameters: path - snapshot file path.
    Returns: snapshot dictionary or an empty dictionary.
    """
    print(f"path={path}")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        result = value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        result = {}
    print(result)
    return result


def format_status(snapshot):
    """Format the published agent identities and phases.

    Parameters: snapshot - decoded publisher document.
    Returns: human-readable status lines.
    """
    print(f"snapshot={snapshot}")
    rows = snapshot.get("entries", [])
    if not isinstance(rows, list):
        rows = []
    lines = [f"{row.get('tmux_name') or row.get('key') or 'Agent'}: {row.get('phase') or 'UNKNOWN'}" for row in rows if isinstance(row, dict)]
    result = "\n".join(lines) if lines else "No agents"
    print(result)
    return result


def main():
    """Print the current indicator status.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    state = Path(os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR", Path.home() / ".local/state/codex-agent-tracker"))
    snapshot = read_snapshot(state / "agent_status_snapshot.json")
    result = format_status(snapshot)
    print(result)
    print(None)


if __name__ == "__main__":
    main()
