"""Read exact OpenCode v2 session intervals for ACC's status publisher."""

from contextlib import closing
from datetime import datetime, timezone
import sqlite3

from acc_runtime_history import opencode_session_database


def session_id(reg):
    """Resolve the current binding or the exact session requested at launch.
    Parameters: reg - ACC OpenCode registry record.
    Returns: native session identifier or empty string.
    """
    print(f"reg={object.__repr__(reg)}")
    result = str(reg.get("runtime_session_id") or reg.get("opencode_hook_session_id") or "").strip()
    if not result:
        args = reg.get("launch_command") or []
        for index, arg in enumerate(args):
            if arg == "--":
                break
            if arg in ("--session", "-s") and index + 1 < len(args):
                result = str(args[index + 1])
                break
            if isinstance(arg, str) and arg.startswith("--session="):
                result = arg.partition("=")[2]
                break
    print(result)
    return result


def interval(row, now):
    """Reject missing, malformed and future native timestamps.
    Parameters: row - SQLite busy and idle milliseconds; now - sample time.
    Returns: UTC start and optional finish, or None without reliable evidence.
    """
    print(f"row={row} now={now}")
    result = None
    if row and all(type(value) is int and 0 < value <= now.timestamp() * 1000
                   for value in (row[0], row[1] or row[0])):
        start, end = row
        result = (datetime.fromtimestamp(start / 1000, timezone.utc),
                  datetime.fromtimestamp(end / 1000, timezone.utc) if end and end >= start else None)
    print(result)
    return result


def native_turn(reg, now):
    """Read the current native interval independently of plugin and pane activity.
    Parameters: reg - exact registered launch; now - publisher observation.
    Returns: interval or None for legacy, unavailable or unbound sessions.
    """
    print(f"reg={object.__repr__(reg)} now={now}")
    identity = session_id(reg)
    result = None
    if identity:
        path = opencode_session_database((reg.get("launch_env") or {}).get("XDG_DATA_HOME") or "")
        try:
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.05)) as db:
                row = db.execute("SELECT time_busy, time_idle FROM session_v2 WHERE id=?", (identity,)).fetchone()
                result = interval(row, now)
        except (OSError, sqlite3.Error, ValueError):
            pass
    print(result)
    return result
