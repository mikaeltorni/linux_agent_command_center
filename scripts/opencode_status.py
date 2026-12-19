"""Read exact OpenCode v2 session intervals for ACC's status publisher."""

from contextlib import closing
from datetime import datetime, timezone
import re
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


def session_row(reg, query):
    """Read one session-scoped row without creating or waiting on a missing store.
    Parameters: reg - ACC launch record; query - SQL taking one native ID.
    Returns: first selected row or None.
    """
    print(f"reg={object.__repr__(reg)} query={query}")
    identity = session_id(reg)
    result = None
    if identity:
        path = opencode_session_database((reg.get("launch_env") or {}).get("XDG_DATA_HOME") or "")
        try:
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.05)) as db:
                result = db.execute(query, (identity,)).fetchone()
        except (OSError, sqlite3.Error, ValueError):
            pass
    print(object.__repr__(result))
    return result


def native_turn(reg, now):
    """Read the current native interval independently of plugin and pane activity.
    Parameters: reg - exact registered launch; now - publisher observation.
    Returns: interval or None for legacy, unavailable or unbound sessions.
    """
    print(f"reg={object.__repr__(reg)} now={now}")
    row = session_row(reg, "SELECT time_busy, time_idle FROM session_v2 WHERE id=?")
    result = interval(row, now)
    print(result)
    return result


def goal_objective(reg):
    """Extract the latest native goal introduced during this busy interval.
    Parameters: reg - ACC launch record.
    Returns: unwrapped objective or empty text without a current goal.
    """
    print(f"reg={object.__repr__(reg)}")
    row = session_row(reg, """
        SELECT json_extract(m.data, '$.text')
        FROM session_v2 s JOIN session_message m ON m.session_id=s.id
        WHERE s.id=? AND (s.time_idle IS NULL OR s.time_busy > s.time_idle)
          AND m.time_created >= s.time_busy AND m.type='synthetic'
          AND json_valid(m.data) AND json_extract(m.data, '$.metadata.source')='goal'
        ORDER BY m.time_created DESC LIMIT 1
    """)
    text = row[0] if row and isinstance(row[0], str) else ""
    body, closing_tag, _ = text.partition("<untrusted_objective>")[2].partition("</untrusted_objective>")
    result = body.strip() if closing_tag else ""
    print(f"objective_length={len(result)}")
    return result


def active_goal(reg, pane, running):
    """Recognize the live OpenCode goal footer or its native message during redraws.
    Parameters: reg - ACC launch; pane - visible screen; running - active task evidence.
    Returns: whether this task is pursuing a goal.
    """
    print(f"reg={object.__repr__(reg)} pane_length={len(pane)} running={running}")
    footer = "\n".join(pane.rstrip().splitlines()[-3:])
    result = running and bool(re.search(r"esc interrupt.*◎\s+goal(?:\s+·|\s*$)", footer)
                              or goal_objective(reg))
    print(result)
    return result
