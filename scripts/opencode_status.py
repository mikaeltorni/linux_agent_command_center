"""Read exact OpenCode v2 session intervals for ACC's status publisher."""

from contextlib import closing
from datetime import datetime, timezone
import re
import sqlite3
import subprocess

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


def clock_format(entry):
    """Build a tmux expression evaluated each second without spawning a shell.
    Parameters: entry - published lifecycle entry with the pause-adjusted start.
    Returns: clock prefix or empty text while idle.
    """
    print(f"entry={object.__repr__(entry)}")
    result = ""
    if entry.paused_elapsed_seconds is not None:
        from agent_activity_age import format_run_timer
        result = f"Paused {format_run_timer(entry.paused_elapsed_seconds)}  "
    elif entry.run_started_at is not None and entry.phase == "RUNNING":
        elapsed = "#{e|-:%s," + str(int(entry.run_started_at.timestamp())) + "}"
        minutes = "#{e|/:" + elapsed + ",60}"
        hours = "#{e|/:" + minutes + ",60}"
        minute = "#{=-2:0#{e|m:" + minutes + ",60}}"
        second = "#{=-2:0#{e|m:" + elapsed + ",60}}"
        label = "Goal" if entry.goal_active else "Run"
        result = f"{label} {hours}:{minute}:{second}  "
    print(result)
    return result


_CLOCK_PREFIX = "#{T:@acc-clock}"


def install_clock(name, clock):
    """Set a session-local prefix, preserving original options across monitor restarts.
    Parameters: name - exact registered tmux session; clock - trusted timer format or empty.
    Returns: None.
    """
    print(f"name={name} clock={clock}")
    tmux = lambda *args: subprocess.check_output(
        ["tmux", *args], text=True, timeout=1, stderr=subprocess.DEVNULL,
    ).removesuffix("\n")
    identity = tmux("display", "-pt", name, "#{session_name} #{session_id}")
    if not identity.startswith(name + " $"):
        raise ValueError("tmux session no longer matches")
    target = identity.split()[-1]
    local = lambda key: tmux("show", "-vqt", target, key)
    right = local("status-right")
    if clock:
        if not right.startswith(_CLOCK_PREFIX):
            # A missing local option must return to inheritance on completion.
            interval = local("status-interval")
            length = local("status-right-length")
            width = int(tmux("show", "-Avt", target, "status-right-length"))
            custom = tmux("show", "-qt", target, "status-right")
            tmux("set", "-t", target, "@acc-prior-interval", interval or "inherit",
                 ";", "set", "-t", target, "@acc-prior-right", "local" if custom else "inherit",
                 ";", "set", "-t", target, "@acc-prior-length", length or "inherit",
                 ";", "set", "-t", target, "status-interval", "1",
                 ";", "set", "-Ft", target, "status-right", "##{T:@acc-clock}#{status-right}")
            if width < 56:
                tmux("set", "-t", target, "status-right-length", "56")
        tmux("set", "-t", target, "@acc-clock", clock)
    elif local("@acc-prior-interval"):
        if right.startswith(_CLOCK_PREFIX):
            if local("@acc-prior-right") == "local":
                tmux("set", "-t", target, "status-right", right.removeprefix(_CLOCK_PREFIX))
            else:
                tmux("set", "-ut", target, "status-right")
        for option, saved, applied in (("status-interval", "@acc-prior-interval", "1"),
                                       ("status-right-length", "@acc-prior-length", "56")):
            prior = local(saved)
            if local(option) == applied:
                if prior == "inherit":
                    tmux("set", "-ut", target, option)
                elif prior:
                    tmux("set", "-t", target, option, prior)
            tmux("set", "-ut", target, saved)
        for option in ("@acc-clock", "@acc-prior-right"):
            tmux("set", "-ut", target, option)
    print(None)


_applied = {}


def sync_terminal_clocks(entries):
    """Apply changed OpenCode timers only to live ACC terminals.
    Parameters: entries - current publisher entries.
    Returns: None.
    """
    print(f"entries={object.__repr__(entries)}")
    current = {}
    for entry in entries:
        name = entry.tmux_name
        if entry.kind != "opencode" or not name.startswith("acc-opencode-"):
            continue
        clock = clock_format(entry)
        key = (entry.session_started_at, clock)
        if _applied.get(name) != key:
            try:
                install_clock(name, clock)
            except (OSError, ValueError, subprocess.SubprocessError):
                continue
        current[name] = key
    _applied.clear()
    _applied.update(current)
    print(None)
