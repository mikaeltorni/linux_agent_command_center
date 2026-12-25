"""acc_afk_indicator.py — read everything one dashboard frame shows."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any


def _load_dashboard(
    sources: tuple[dict[str, Any], dict[str, Any]], state: Path, status_root: Path, refresh_song: bool,
) -> tuple[str | None, dict[str, Any]]:
    """Read monitor and dashboard sources without accessing Tk.

    Parameters: sources - paired dashboard status and taskbar documents; state - tracker state directory;
        status_root - XDG state directory; refresh_song - whether to query the current song now.
    Returns: monitor geometry and joined dashboard snapshot.
    """
    print("sources=<redacted>")
    status, bar = sources
    monitor = primary_geometry()
    entries = status.get("entries")
    tmux_names = {
        str(row["tmux_name"])
        for row in (entries if isinstance(entries, list) else ())
        if isinstance(row, dict) and row.get("tmux_name")
    }
    models, efforts = read_session_metadata(state / "sessions/registry.json", tmux_names)
    snapshot = workspace_snapshot(status, bar, models, efforts)
    attach_review_stats(snapshot["entries"], read_snapshot(state / "session_review_stats.json"))
    snapshot["codex_status"] = read_snapshot(status_root / "agentic-cli-status/status.json")
    snapshot["daily_activity"] = read_snapshot(state / "daily_activity.json")
    snapshot["presence"] = activity_presence_line(state, status, bar, snapshot["daily_activity"], time.time())
    snapshot["spotify_title"] = spotify_playback_title(force=refresh_song)
    result = monitor, snapshot
    print("result=<redacted dashboard>")
    return result
