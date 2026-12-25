"""Resolve native OpenCode sessions for ACC recovery and status publishing."""

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import os
import re
import sqlite3
import subprocess
import sys

from acc_runtime_history import opencode_session_database


def restore_options(command):
    """Separate an OpenCode launch selector from reusable arguments.

    Parameters: command - saved OpenCode argv including any startup prompt.
    Returns: cleaned arguments and selected ID, or empty arguments on invalid selectors.
    """
    print(f"command={object.__repr__(command)}", file=sys.stderr)
    args = list(command[:1])
    selected = ""
    tokens = iter(command[1:])
    for arg in tokens:
        if arg == "--":
            break
        if arg == "--prompt":
            next(tokens, None)
            continue
        if arg in ("--continue", "-c", "--fork") or arg.startswith(("--continue=", "--fork=", "--prompt=")):
            continue
        if arg in ("--session", "-s"):
            value = next(tokens, "")
        elif arg.startswith(("--session=", "-s=")):
            value = arg.partition("=")[2]
        else:
            args.append(arg)
            continue
        if not value or value.startswith("-") or selected and value != selected:
            print(([], ""), file=sys.stderr)
            return [], ""
        selected = value
    print((object.__repr__(args), selected), file=sys.stderr)
    return args, selected


def session_id(reg):
    """Resolve the current binding or the exact session requested at launch.
    Parameters: reg - ACC OpenCode registry record.
    Returns: native session identifier or empty string.
    """
    print(f"reg={object.__repr__(reg)}", file=sys.stderr)
    result = str(reg.get("runtime_session_id") or reg.get("opencode_hook_session_id") or "").strip()
    if not result:
        _, result = restore_options(reg.get("launch_command") or [])
    print(result, file=sys.stderr)
    return result


def project_session_id(project_path, *, data_home="", since_epoch=None, exclude_ids=None, exact=""):
    """Find an eligible root conversation across both native database generations.

    Parameters: project_path - launch directory; data_home - saved XDG root; exact - required ID
        or empty for newest; since_epoch - optional launch time; exclude_ids - prior claims.
    Returns: matching native ID, or empty when no eligible row can be verified.
    """
    print(f"project_path={project_path} data_home={data_home} exact={exact} since_epoch={since_epoch} "
          f"exclude_ids={exclude_ids}", file=sys.stderr)
    path = opencode_session_database(data_home)
    blocked = {str(item or "").strip() for item in (exclude_ids or set())}
    rows = []
    try:
        directory = str(Path(project_path).resolve())
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            for table in ("session_v2", "session"):
                columns = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
                if not columns:
                    continue
                updated = "time_updated" if "time_updated" in columns else "time_created"
                query = f"SELECT {updated}, time_created, id FROM {table} WHERE directory = ?"
                params = [directory]
                if "parent_id" in columns:
                    query += " AND parent_id IS NULL"
                if exact:
                    query += " AND id = ?"
                    params.append(exact)
                if since_epoch is not None:
                    # Native and ACC creation timestamps can differ by up to two seconds.
                    query += " AND time_created >= ?"
                    params.append(int(since_epoch * 1000) - 2000)
                rows.extend(db.execute(query, params))
                if exact and rows:
                    break
        eligible = (row for row in rows if row[2] and row[2] not in blocked)
        result = max(eligible, default=(0, 0, ""))[2]
    except (OSError, sqlite3.Error, TypeError, ValueError):
        result = ""
    print(result, file=sys.stderr)
    return result


def valid_session(entry, identity, created_at):
    """Check a native binding against the launch, project and saved database.

    Parameters: entry - ACC bookmark; identity - candidate ID; created_at - ACC launch epoch or None.
    Returns: whether the exact native conversation can be restored.
    """
    print(f"entry={object.__repr__(entry)} identity={identity} created_at={created_at}", file=sys.stderr)
    args, selected = restore_options(entry.get("launch_command") or [])
    hook = entry.get("opencode_hook_session_id")
    bound = hook or selected
    # ACC creates a goal before taking its pre-launch snapshot. That exact
    # selection (or a witnessed hook) is stronger evidence than launch time.
    if not args or not entry.get("project_path") or (bound and identity != bound):
        print(False, file=sys.stderr)
        return False
    env = entry.get("launch_env") or {}
    result = project_session_id(
        entry["project_path"], data_home=env.get("XDG_DATA_HOME") or "", exact=identity,
        since_epoch=None if bound else created_at,
        exclude_ids=None if bound else {entry.get("pre_launch_runtime_session_id")},
    ) == identity
    print(result, file=sys.stderr)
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


def retry_deadline(created, delay):
    """Validate the native millisecond fields before scheduling an attempt.
    Parameters: created - error epoch in ms; delay - provider retryAfterMs.
    Returns: UTC deadline or None when the provider supplied no usable time.
    """
    print(f"created={created} delay={delay if type(delay) is int else type(delay).__name__}")
    result = None
    if type(created) is int and type(delay) is int and created > 0 and delay >= 0:
        try:
            result = datetime.fromtimestamp((created + delay) / 1000, timezone.utc)
        except (OverflowError, OSError, ValueError):
            pass
    print(result)
    return result


def free_limit_state(reg, db_path=None):
    """Read only the bound conversation's latest idle result, ignoring older errors.
    Parameters: reg - ACC launch record; db_path - optional native database override.
    Returns: clear, legacy or blocked state and optional native deadline.
    """
    print(f"reg={object.__repr__(reg)} db_path={db_path}")
    identity = session_id(reg)
    path = db_path or opencode_session_database((reg.get("launch_env") or {}).get("XDG_DATA_HOME") or "")
    result = ("clear", None)
    if identity:
        try:
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.05)) as db:
                row = db.execute("""
                    SELECT m.type, m.time_created, json_extract(m.data,'$.error.type'),
                           json_extract(m.data,'$.error.retryAfterMs')
                    FROM session_message m JOIN session_v2 s ON s.id=m.session_id
                    WHERE m.session_id=? AND s.time_idle >= s.time_busy AND m.time_created >= s.time_busy
                    ORDER BY m.time_created DESC, m.rowid DESC LIMIT 1
                """, (identity,)).fetchone()
                if row and row[0] == "idle" and row[2] == "provider.free-limit":
                    result = ("blocked", retry_deadline(row[1], row[3]))
        except sqlite3.OperationalError as exc:
            if "no such column: s.time_" in str(exc):
                result = ("legacy", None)
        except (OSError, sqlite3.Error, ValueError):
            pass
    print(result)
    return result


def auto_continue_enabled():
    """Tell whether acc-opencode-free may continue blocked sessions.
    Parameters: none.
    Returns: False only when ACC_OPENCODE_FREE_AUTOCONTINUE is "0".
    """
    print("parameters=none")
    result = os.environ.get("ACC_OPENCODE_FREE_AUTOCONTINUE", "1").strip() != "0"
    print(result)
    return result


def session_wait(reg, decision, now, exhausted, reset_at):
    """Apply a native free-limit result even when the idle hook looks completed.
    Parameters: reg - launch binding; decision - ordinary lifecycle; now - publisher UTC time;
        exhausted - account block; reset_at - account deadline.
    Returns: lifecycle, queued retry time and window block flag.
    """
    print(f"reg={object.__repr__(reg)} decision={decision} now={now} exhausted={exhausted} reset_at={reset_at}")
    from agent_phase_resolve import LifecycleDecision
    state, deadline = free_limit_state(reg)
    if state == "blocked" and decision.phase not in {"STOPPED", "INTERRUPTED", "ATTN"}:
        decision = LifecycleDecision("RATE", "opencode-free-limit")
        reset_at = deadline if deadline and deadline > now and auto_continue_enabled() else None
        exhausted = True
    print((decision, reset_at, exhausted))
    return decision, reset_at, exhausted
