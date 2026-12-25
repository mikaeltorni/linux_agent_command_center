"""acc_afk_indicator.py — 24h presence aggregation (tokens, runtime, commits, agents) and presence lines.
"""
import math
from datetime import date, datetime, timedelta, timezone
from agent_phase_resolve import run_phase_is_active
from stale_pane_monitor import parse_iso_timestamp as parse_iso_instant




def format_activity_tokens(count):
    """Format a token count compactly for activity graph labels.

    Parameters: count - nonnegative token count.
    Returns: compact token label.
    """
    print(f"count={count}")
    result = (f"{count / 1000000000:.2f}".rstrip("0").rstrip(".") + "B") if count >= 1000000000 else f"{count / 1000000:.0f}M" if count >= 100000000 else (f"{count / 1000000:.1f}".rstrip("0").rstrip(".") + "M") if count >= 1000000 else f"{count / 1000:.0f}K" if count >= 1000 else str(count)
    print(result)
    return result


PRESENCE_WINDOW_SECS = 86400
PRESENCE_EFFORTS = {"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"}


def parse_date_key_epoch(key):
    """Convert a YYYY-MM-DD calendar key to its midnight UTC epoch seconds.

    Parameters: key - raw date key.
    Returns: epoch seconds at midnight UTC, or None when malformed.
    """
    print(f"key={key}")
    parts = str(key or "").split("-")
    result = None
    if len(parts) == 3 and all(part.isdigit() for part in parts):
        try:
            result = int(datetime(int(parts[0]), int(parts[1]), int(parts[2]), tzinfo=timezone.utc).timestamp())
        except (ValueError, OverflowError, OSError):
            result = None
    print(result)
    return result


def presence_window_includes(key, now):
    """Check whether a date key's UTC day intersects the trailing 24-hour window.

    Parameters: key - raw YYYY-MM-DD date key; now - current epoch seconds.
    Returns: True when the day intersects [now - 86400, now].
    """
    print(f"key={key} now={now}")
    day = parse_date_key_epoch(key)
    hi = (int(now) // PRESENCE_WINDOW_SECS) * PRESENCE_WINDOW_SECS
    lo = hi - PRESENCE_WINDOW_SECS
    result = day is not None and lo <= day <= hi
    print(result)
    return result


def activity_day_weight(key, now):
    """Compute the share of a local calendar day inside the trailing 24-hour window.

    Parameters: key - raw local date key; now - current epoch seconds.
    Returns: proration fraction from 0.0 to 1.0.
    """
    print(f"key={key} now={now}")
    result = 0.0
    try:
        day = date.fromisoformat(str(key))
        start = datetime(day.year, day.month, day.day).timestamp()
        nxt = day + timedelta(days=1)
        end = datetime(nxt.year, nxt.month, nxt.day).timestamp()
        recorded_end = min(end, now)
        recorded_length = recorded_end - start
        if recorded_length > 0:
            overlap = max(0.0, recorded_end - max(start, now - PRESENCE_WINDOW_SECS))
            result = overlap / recorded_length
    except (ValueError, TypeError, OverflowError, OSError):
        result = 0.0
    print(result)
    return result


def finite_seconds(value):
    """Accept a finite nonnegative duration field from a published document.

    Parameters: value - decoded JSON field.
    Returns: float seconds, or None when the value is unusable.
    """
    print(f"value={value}")
    result = None
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0:
        result = float(value)
    print(result)
    return result


def sum_window_daily(values, now):
    """Sum a per-day integer map over the days intersecting the 24-hour window.

    Parameters: values - decoded daily map (date key to count) or None; now - current epoch seconds.
    Returns: total of in-window positive integer values.
    """
    print(f"values={values} now={now}")
    total = 0
    for key, value in values.items() if isinstance(values, dict) else ():
        if presence_window_includes(key, now) and type(value) is int and value > 0:
            total += value
    print(total)
    return total


def presence_tokens_24h(state, activity, now):
    """Read tokens processed in the trailing 24 hours from the shared token snapshot.

    Parameters: state - ACC tracker state directory; activity - published daily activity document; now - current epoch seconds.
    Returns: in-window token total, preferring daily_token_usage.json and falling back to the activity document's daily tokens.
    """
    print(f"state={state} activity={type(activity).__name__} now={now}")
    primary = read_snapshot(state / "daily_token_usage.json")
    primary_daily = primary.get("daily") if isinstance(primary, dict) else None
    total = sum_window_daily(primary_daily, now)
    if total <= 0:
        daily = activity.get("daily") if isinstance(activity, dict) else None
        total = sum_window_daily(daily.get("tokens") if isinstance(daily, dict) else None, now)
    print(total)
    return total


def presence_runtime_24h(state, activity, now):
    """Sum agent runtime seconds inside the trailing 24-hour window, prorated per local day.

    Parameters: state - ACC tracker state directory; activity - published daily activity document; now - current epoch seconds.
    Returns: prorated runtime seconds from the activity runtime cells plus the sampled harness ledger for uncovered days.
    """
    print(f"state={state} activity={type(activity).__name__} now={now}")
    daily = activity.get("daily") if isinstance(activity, dict) else None
    cells = daily.get("runtime") if isinstance(daily, dict) else None
    cells = cells if isinstance(cells, dict) else {}
    sampled = read_snapshot(state / "daily_agent_runtime.json")
    samples = sampled.get("daily") if isinstance(sampled, dict) else None
    samples = samples if isinstance(samples, dict) else {}
    total = 0.0
    for day, cell in cells.items():
        seconds = finite_seconds(cell.get("seconds") if isinstance(cell, dict) else None)
        if seconds is not None:
            total += seconds * activity_day_weight(day, now)
    for day, kinds in samples.items():
        cell = cells.get(day)
        if isinstance(cell, dict) and finite_seconds(cell.get("seconds")) is not None:
            continue
        if not isinstance(kinds, dict):
            continue
        day_total = sum(value for value in (finite_seconds(item) for item in kinds.values()) if value is not None)
        total += day_total * activity_day_weight(day, now)
    print(total)
    return total


def presence_commits_24h(activity, now):
    """Read commits in the trailing 24-hour window from the shared activity document.

    Parameters: activity - published daily activity document; now - current epoch seconds.
    Returns: the published rolling commits_24h count while the document is fresh, else the prorated daily-commit estimate.
    """
    print(f"activity={type(activity).__name__} now={now}")
    result = 0
    updated = parse_iso_instant(activity.get("updated_at")) if isinstance(activity, dict) else None
    rolling = activity.get("commits_24h") if isinstance(activity, dict) else None
    if updated is not None and type(rolling) is int and rolling >= 0 and 0 <= now - updated.timestamp() <= 360:
        result = rolling
    else:
        daily = activity.get("daily") if isinstance(activity, dict) else None
        commits = daily.get("commits") if isinstance(daily, dict) else None
        if isinstance(commits, dict):
            result = round(sum(value * activity_day_weight(day, now)
                               for day, value in commits.items() if type(value) is int and value >= 0))
    print(result)
    return result


def presence_has_estimate(row):
    """Recognize a usable estimate on snapshots without active flags.

    Parameters: row - one agent snapshot row.
    Returns: True when the row has an estimated finite nonnegative remaining task time.
    """
    print(f"row={row}")
    estimate = row.get("task_time_estimate") if isinstance(row, dict) else None
    estimate = estimate if isinstance(estimate, dict) else {}
    remaining = estimate.get("remaining_seconds")
    result = (estimate.get("status") == "estimated"
              and isinstance(remaining, (int, float)) and not isinstance(remaining, bool)
              and math.isfinite(remaining) and remaining >= 0)
    print(result)
    return result


def presence_agents_running(status, bar):
    """Count agents currently running from the tracker snapshot, falling back to the status-bar total.

    Parameters: status - agent status snapshot document; bar - model status bar document.
    Returns: (running count, whether a count was published) tuple; waiting RUNNING rows are not counted.
    """
    print("status=<redacted> bar=<redacted>")
    entries = status.get("entries") if isinstance(status, dict) else None
    by_note = status.get("by_note_id") if isinstance(status, dict) else None
    total = bar.get("total_running") if isinstance(bar, dict) else None
    if isinstance(by_note, dict) or (isinstance(entries, list) and type(total) is int):
        count = 0
        for agent in entries if isinstance(entries, list) else by_note.values():
            if not isinstance(agent, dict):
                continue
            phase = agent.get("phase")
            if isinstance(phase, str) and phase != "RUNNING":
                continue
            active = agent.get("run_active") is True or agent.get("active_turn") is True
            workflow = agent.get("workflow")
            interaction = workflow.get("interaction") if isinstance(workflow, dict) else None
            started = isinstance(interaction, dict) and interaction.get("state") == "active"
            if active or (phase == "RUNNING" and (started or presence_has_estimate(agent))):
                count += 1
        result = (count, True)
    else:
        result = (total, True) if type(total) is int and total >= 0 else (0, False)
    print(result)
    return result


def presence_model_label(agent):
    """Accept a short single-line model display label from a status-bar agent row.

    Parameters: agent - one status-bar agent row, which can contain unrelated private fields.
    Returns: model label when usable, else None.
    """
    print(f"agent={agent}")
    name = agent.get("model") if isinstance(agent, dict) else None
    result = None
    if isinstance(name, str):
        text = name.strip()
        kind = str(agent.get("kind") or "")
        windows = (text[index:index + 15] for index in range(max(0, len(text) - 14)))
        if (text and len(text.encode("utf-8")) <= 48
                and all(char.isalnum() or char in " ._+-" for char in text)
                and text.lower() != kind.lower()
                and not any(run and all("0" <= char <= "9" for char in run) for run in windows)):
            result = text
    print(result)
    return result


def presence_favorite_model(bar, now):
    """Pick the most common model among status-bar agents active in the trailing 24-hour window.

    Parameters: bar - model status bar document; now - current epoch seconds.
    Returns: (model name, most common effort or None) tuple, or None when unavailable; ties resolve to the alphabetically last label.
    """
    print(f"bar={type(bar).__name__} now={now}")
    providers = bar.get("providers") if isinstance(bar, dict) else None
    models = {}
    for provider in providers if isinstance(providers, list) else []:
        agents = provider.get("agents") if isinstance(provider, dict) else None
        for agent in agents if isinstance(agents, list) else []:
            name = presence_model_label(agent)
            if name is None:
                continue
            stamps = [parse_iso_instant(agent.get(key)) for key in ("last_activity_at", "last_worked_at", "run_started_at")]
            moments = [int(stamp.timestamp()) for stamp in stamps if stamp is not None]
            if not moments or not (int(now) - PRESENCE_WINDOW_SECS <= max(moments) <= int(now)):
                continue
            entry = models.setdefault(name, [0, {}])
            entry[0] += 1
            effort = agent.get("reasoning_effort")
            if isinstance(effort, str) and effort.strip() in PRESENCE_EFFORTS:
                efforts = entry[1]
                efforts[effort.strip()] = efforts.get(effort.strip(), 0) + 1
    result = None
    if models:
        name = max(models, key=lambda item: (models[item][0], item))
        efforts = models[name][1]
        effort = max(efforts, key=lambda item: (efforts[item], item)) if efforts else None
        result = (name, effort)
    print(result)
    return result


def format_presence_duration(seconds):
    """Format a duration in seconds as e.g. "3h05m", "45m" or "30s", matching the Discord overlay.

    Parameters: seconds - duration in seconds.
    Returns: compact duration string.
    """
    print(f"seconds={seconds}")
    total = max(0, round(seconds)) if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and math.isfinite(seconds) else 0
    if total >= 3600:
        result = f"{total // 3600}h{(total % 3600) // 60:02d}m"
    elif total >= 60:
        result = f"{total // 60}m"
    else:
        result = f"{total}s"
    print(result)
    return result


def format_presence_line(running, commits, tokens, runtime_seconds, favorite):
    """Build the footer summary in the Discord rich presence details format.

    Parameters: running - running agent count; commits - trailing 24h commit count; tokens - trailing 24h token count; runtime_seconds - trailing 24h runtime seconds; favorite - (model, effort) tuple or None.
    Returns: "N running | N commits | N tokens | N total runtime | Model (effort) as favourite model".
    """
    print(f"running={running} commits={commits} tokens={tokens} runtime_seconds={runtime_seconds} favorite={favorite}")
    name, effort = favorite if favorite else ("Unavailable", "")
    effort_text = f" ({effort})" if effort else ""
    result = (f"{running} running | {commits} commits | {format_activity_tokens(tokens)} tokens | "
              f"{format_presence_duration(runtime_seconds)} total runtime | {name}{effort_text} as favourite model")
    print(result)
    return result


def activity_presence_line(state, status, bar, activity, now):
    """Aggregate the trailing-24h stats that the Discord rich presence overlay publishes.

    Parameters: state - ACC tracker state directory; status - agent status snapshot; bar - model status bar document; activity - published daily activity document; now - current epoch seconds.
    Returns: the overlay-format summary line, or None when no activity data exists at all.
    """
    print(f"state={state} status={type(status).__name__} bar={type(bar).__name__} activity={type(activity).__name__} now={now}")
    running, known = presence_agents_running(status, bar)
    commits = presence_commits_24h(activity, now)
    tokens = presence_tokens_24h(state, activity, now)
    runtime_seconds = presence_runtime_24h(state, activity, now)
    favorite = presence_favorite_model(bar, now)
    if not isinstance(activity, dict) or not activity:
        result = None if not known and tokens == 0 and runtime_seconds == 0 and favorite is None else format_presence_line(running, commits, tokens, runtime_seconds, favorite)
    else:
        result = format_presence_line(running, commits, tokens, runtime_seconds, favorite)
    print(result)
    return result
