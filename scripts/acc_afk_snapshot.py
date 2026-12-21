"""acc_afk_indicator.py — snapshot reading, screensaver/idle detection and quota/limit status lines.
"""
import time
import json
import math
import os
import re
import subprocess
from datetime import date, datetime, timedelta, timezone
from agent_model_catalog import display_model, split_model_effort
from agent_task_estimation import task_time_dimensions
from rate_limit_timer import codex_weekly_restrictions
from session_prompt_history import compact_context_images, vibe_session_effort, vibe_session_model




def dashboard_bg(manual):
    """Pick the dashboard background for an automatic or manually requested show.

    Parameters: manual - True when the user opened the dashboard explicitly via the Super key hotkey or --show.
    Returns: the slightly shifted manual-open color, else the automatic idle color.
    """
    print(f"manual={manual}")
    result = DASHBOARD_BG_MANUAL if manual else DASHBOARD_BG
    print(result)
    return result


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
    lines = [" · ".join(filter(None, [f"{row.get('tmux_name') or row.get('key') or 'Agent'}: {row.get('phase') or 'UNKNOWN'}", str(row.get("kind") or ""), str(row.get("project_path") or ""), str(row.get("last_activity_ago") or "")])) for row in rows if isinstance(row, dict)]
    result = "\n".join(lines) if lines else "No agents"
    print(result)
    return result


def default_audio_sink_muted():
    """Read whether the current default audio output is muted.

    Parameters: none.
    Returns: True for a muted output, or False if unmuted or unavailable.
    """
    print("parameters=none")
    try:
        mute = subprocess.check_output(
            ["env", "LC_ALL=C", "pactl", "get-sink-mute", "@DEFAULT_SINK@"],
            text=True, stderr=subprocess.DEVNULL, timeout=1,
        )
        result = mute.strip() == "Mute: yes"
    except (OSError, subprocess.SubprocessError):
        result = False
    print(result)
    return result


def idle_delay_or(value, fallback):
    """Use a positive integer idle delay or its configured fallback.

    Parameters: value - converted delay candidate; fallback - delay to use if invalid.
    Returns: the effective delay in seconds.
    """
    print(f"value={value} fallback={fallback}")
    result = value if type(value) is int and value > 0 else fallback
    print(result)
    return result


def read_screensaver_delay():
    """Read the automatic dashboard delay from the watcher's environment.

    Parameters: none.
    Returns: a positive delay in seconds, defaulting to 60.
    """
    print("parameters=none")
    try:
        value = int(os.environ.get("ACC_AFK_SCREENSAVER_SECONDS", ""))
    except ValueError:
        value = None
    result = idle_delay_or(value, DEFAULT_SCREENSAVER_SECONDS)
    print(result)
    return result


def read_afk_timeout(path):
    """Select the configured monitor standby delay for the current output mute state.

    Parameters: path - tracker settings file.
    Returns: a positive timeout in seconds, defaulting to 300. A missing muted
        override or unavailable audio output uses the base delay.
    """
    print(f"path={path}")
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        settings = {}
    if not isinstance(settings, dict):
        settings = {}

    result = idle_delay_or(settings.get("afk_timeout_seconds"), 300)
    muted_delay = idle_delay_or(settings.get("afk_muted_timeout_seconds"), result)
    if muted_delay != result and default_audio_sink_muted():
        result = muted_delay
    print(result)
    return result


def idle_milliseconds():
    """Read GNOME's desktop-wide idle counter.

    Parameters: none.
    Returns: idle milliseconds, or None when the monitor is unavailable.
    """
    print("parameters=none")
    try:
        output = subprocess.check_output(["gdbus", "call", "--session", "--dest", "org.gnome.Mutter.IdleMonitor", "--object-path", "/org/gnome/Mutter/IdleMonitor/Core", "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime"], text=True, stderr=subprocess.DEVNULL, timeout=2)
        match = re.fullmatch(r"\(uint64 (\d+),\)\s*", output)
        result = int(match.group(1)) if match else None
    except (OSError, subprocess.SubprocessError):
        result = None
    print(result)
    return result


def primary_geometry():
    """Read the X11 primary monitor geometry or another active monitor.

    Parameters: none.
    Returns: Tk geometry string, or None when unavailable.
    """
    print("parameters=none")
    try:
        output = subprocess.check_output(["xrandr", "--current"], text=True, stderr=subprocess.DEVNULL, timeout=2)
        match = re.search(r"^\S+ connected primary (\d+x\d+[+-]\d+[+-]\d+)", output, re.MULTILINE)
        if match is None:
            match = re.search(r"^\S+ connected (\d+x\d+[+-]\d+[+-]\d+)", output, re.MULTILINE)
        result = match.group(1) if match else None
    except (OSError, subprocess.SubprocessError):
        result = None
    print(result)
    return result


def inset_geometry(geometry):
    """Center a window at ninety percent of the monitor dimensions.

    Parameters: geometry - X11 monitor geometry.
    Returns: centered Tk geometry and drawing dimensions, or (None, None) for invalid geometry.
    """
    print(f"geometry={geometry}")
    match = re.fullmatch(r"(\d+)x(\d+)([+-]\d+)([+-]\d+)", geometry or "")
    result = (None, None)
    if match:
        width, height, x, y = map(int, match.groups())
        inner_width, inner_height = round(width * 0.9), round(height * 0.9)
        left, top = x + (width - inner_width) // 2, y + (height - inner_height) // 2
        result = (f"{inner_width}x{inner_height}{left:+d}{top:+d}", (inner_width, inner_height))
    print(result)
    return result


def read_session_metadata(path, tmux_names):
    """Resolve model and effort for published sessions in one registry read.

    Parameters: path - registry JSON file path; tmux_names - published tmux session names.
    Returns: two mappings keyed by tmux name, for model and reasoning effort.
    """
    print(f"path={path} tmux_names={tmux_names}")
    models, efforts = {}, {}
    if tmux_names:
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            document = {}
        sessions = document.get("sessions", {}) if isinstance(document, dict) else {}
        rows = sessions.values() if isinstance(sessions, dict) else sessions if isinstance(sessions, list) else []
        for row in rows:
            if not isinstance(row, dict):
                continue
            name = str(row.get("tmux_name") or "")
            if name not in tmux_names:
                continue
            model = row.get("observed_model") or ""
            command = row.get("launch_command")
            if not model and isinstance(command, list):
                for index, token in enumerate(command[:-1]):
                    if token in ("-m", "--model") and isinstance(command[index + 1], str):
                        model = command[index + 1]
                        break
            if not model and str(row.get("kind") or "").lower() == "vibe":
                model = vibe_session_model(row)
            if isinstance(model, str) and model.strip():
                models[name] = model.strip()
            _, effort = task_time_dimensions(row)
            if not effort and str(row.get("kind") or "").lower() == "vibe":
                effort = vibe_session_effort(row)
            if effort:
                efforts[name] = effort
    result = (models, efforts)
    print(result)
    return result


def workspace_snapshot(snapshot, bar, models, efforts=None):
    """Join the workspace bar's metadata to the published status entries.

    Parameters: snapshot - agent status document; bar - model status bar document; models - tmux to actual model mapping; efforts - tmux to recorded effort mapping.
    Returns: status document with workspace, title, model, branch and current effort.
    """
    print(f"snapshot={snapshot} bar={bar} models={models} efforts={efforts}")
    providers = bar.get("providers", [])
    metadata = {}
    for provider in providers if isinstance(providers, list) else []:
        if isinstance(provider, dict):
            for agent in provider.get("agents", []):
                if isinstance(agent, dict) and agent.get("tmux_name"):
                    metadata[agent["tmux_name"]] = agent
    entries = snapshot.get("entries", [])
    result = {"entries": [{**metadata.get(row.get("tmux_name"), {}), **row} for row in entries if isinstance(row, dict)] if isinstance(entries, list) else [], "codex_instance_count": bar.get("codex_instance_count", 1)}
    for row in result["entries"]:
        raw_model = models.get(row.get("tmux_name")) or row.get("model")
        row["model"] = display_model(row.get("kind"), raw_model)
        row["reasoning_effort"] = (
            row.get("reasoning_effort")
            or (efforts or {}).get(row.get("tmux_name"))
            or split_model_effort(row.get("kind"), raw_model)[1]
        )
    print(result)
    return result


def finite_number(value):
    """Accept a finite numeric field from the local limit snapshot.

    Parameters: value - decoded JSON field.
    Returns: finite float, or None when the field is unusable.
    """
    print(f"value={value}")
    result = float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None
    print(result)
    return result


def local_timestamp(value):
    """Format a numeric epoch in local weekday and clock time.

    Parameters: value - epoch seconds from the rate-limit snapshot.
    Returns: local weekday and time, or None when unavailable.
    """
    print(f"value={value}")
    epoch = finite_number(value)
    result = None
    if epoch is not None:
        try:
            result = datetime.fromtimestamp(epoch).astimezone().strftime("%a %H:%M")
        except (OverflowError, OSError, ValueError):
            pass
    print(result)
    return result


def reset_timestamp(value, now):
    """Format a reset instant at the precision its remaining distance warrants.

    Parameters: value - epoch seconds from the rate-limit snapshot; now - current epoch seconds.
    Returns: clock time when under a day away, weekday and clock time within a week, weekday with date and clock time beyond a week, or None when unavailable.
    """
    print(f"value={value} now={now}")
    epoch = finite_number(value)
    reference = finite_number(now)
    result = None
    if epoch is not None and reference is not None:
        try:
            moment = datetime.fromtimestamp(epoch).astimezone()
            remaining = epoch - reference
            if remaining < 86400:
                result = moment.strftime("%H:%M")
            elif remaining <= 7 * 86400:
                result = moment.strftime("%a %H:%M")
            else:
                result = moment.strftime("%a %d %b %H:%M")
        except (OverflowError, OSError, ValueError):
            pass
    print(result)
    return result


def format_usage_duration(duration):
    """Format a usage panel duration at the precision appropriate to its length.

    Parameters: duration - finite nonnegative duration in seconds.
    Returns: days and hours from 36 hours, hours and minutes from one hour, or MM:SS below one hour.
    """
    print(f"duration={duration}")
    hours, remainder = divmod(int(duration), 3600)
    if hours >= 36:
        days, remaining_hours = divmod(hours, 24)
        result = f"{days}d{remaining_hours}h"
    elif hours >= 1:
        result = f"{hours}h{remainder // 60}m"
    else:
        minutes, seconds = divmod(min(math.ceil(duration), 3599), 60)
        result = f"{minutes:02d}:{seconds:02d}"
    print(result)
    return result


def reset_countdown(value, now):
    """Format the live time remaining before a published usage reset.

    Parameters: value - reset epoch from the usage poller; now - current epoch seconds.
    Returns: countdown, reset-due label, or None when no valid reset exists.
    """
    print(f"value={value} now={now}")
    epoch = finite_number(value)
    reference = finite_number(now)
    result = None
    if epoch is not None and reference is not None and local_timestamp(epoch) is not None:
        remaining = epoch - reference
        if remaining <= 0:
            result = "reset due"
        else:
            result = format_usage_duration(remaining)
    print(result)
    return result


def quota_rate_text(window, now, stale, active):
    """Format the projected depletion countdown or the measured zero-rate outcome for a quota window.

    Parameters: window - published rate-limit window; now - current epoch seconds; stale - stale account flag; active - whether a session is running on this account.
    Returns: rate detail or None, with the display color; a projected limit also carries the panel-format countdown to its exhaustion time.
    """
    print(f"window={window} now={now} stale={stale} active={active}")
    deadline = finite_number(window.get("exhaustion_at"))
    expires = finite_number(window.get("exhaustion_valid_until"))
    state = window.get("exhaustion_state")
    reference = finite_number(now)
    result = (None, "#b6c8d8")
    if not stale and state in ("active", "after_reset") and deadline is not None and expires is not None and reference is not None and min(deadline, expires) > reference:
        when = local_timestamp(deadline)
        if when is not None:
            timer = format_usage_duration(deadline - reference)
            reset = finite_number(window.get("resets_at"))
            color = "#b6c8d8"
            difference = ""
            if reset is not None:
                delta = deadline - reset
                offset = format_usage_duration(abs(delta))
                direction = "before" if delta < 0 else "after" if delta > 0 else "at"
                difference = f" · {offset} {direction} reset"
                color = "#ff7185" if delta < 0 else "#42e68b"
            result = (f"Projected limit {when}  ·  {timer}{difference}", color)
    if result[0] is None and active:
        if stale:
            rate = "unavailable"
        elif state == "flat" and expires is not None and expires > now:
            rate = "0%/h · no depletion"
        else:
            rate = "estimating"
        result = (f"Observed rate · {rate}", "#b6c8d8")
    print(result)
    return result


def codex_instance_tag(instance, count):
    """Match the bottom bar's numbered Codex account label and gradient.

    Parameters: instance - one-based Codex account id; count - number of registered accounts.
    Returns: label and color pair for multiple accounts, or None when unavailable.
    """
    print(f"instance={instance} count={count}")
    result = None
    try:
        if not isinstance(instance, bool) and not isinstance(count, bool):
            index, total = int(instance), int(count)
            if index >= 1 and total > 1:
                ratio = min(1.0, (index - 1) / (total - 1))
                first, last = (0x7e, 0xc8, 0xff), (0xa8, 0x56, 0xe8)
                color = "#" + "".join(f"{math.floor(start + (end - start) * ratio + 0.5):02x}" for start, end in zip(first, last))
                result = (f"CX{index}", color)
    except (TypeError, ValueError, OverflowError):
        pass
    print(result)
    return result


def session_identity_tag(row, instance_count, restricted_codex_tags):
    """Resolve the identity badge drawn left of a card's provider logo.

    Only a multi-instance Codex session gets a badge: the bare account number
    ("1", "2", …) in the same blue-to-purple gradient, because several accounts
    can be live at once. Single-instance harnesses (Vibe, OpenCode, …) show
    only their provider logo, so they return None here.

    Parameters: row - published agent session row; instance_count - registered Codex account count; restricted_codex_tags - weekly-restricted Codex account ids as strings.
    Returns: (badge text, #rrggbb color) pair, or None when the card shows only the logo.
    """
    print(f"row={row} instance_count={instance_count} restricted_codex_tags={restricted_codex_tags}")
    result = None
    kind = str(row.get("kind") or "").strip().lower() if isinstance(row, dict) else ""
    if kind == "codex":
        tag = codex_instance_tag(row.get("codex_instance"), instance_count)
        if tag is not None and str(row.get("codex_instance")) not in restricted_codex_tags:
            result = (tag[0][2:], tag[1])
    print(result)
    return result


def show_weekly_forecast(account):
    """Identify plans with a documented weekly allowance and no five-hour limit.

    Parameters: account - individual Codex usage snapshot with its plan.
    Returns: True only for a known eligible plan.
    """
    print(f"account={account}")
    plan = account.get("plan") if isinstance(account, dict) else None
    result = isinstance(plan, str) and plan.strip().casefold() == "pro"
    print(result)
    return result


def quota_window_summary(window, label, now):
    """Format the allowance and reset fields shared by provider quota rows.

    Parameters: window - published usage window; label - display label; now - current epoch seconds.
    Returns: the summary and remaining percentage, with None for unavailable values.
    """
    print(f"window={window} label={label} now={now}")
    used = finite_number(window.get("used_percent"))
    reset_epoch = window.get("resets_at")
    reset = reset_timestamp(reset_epoch, now)
    remaining_percent = max(0, min(100, round(100 - used))) if used is not None else None
    summary = None
    if used is not None or reset is not None:
        remaining = f"{remaining_percent}% left" if remaining_percent is not None else "usage unavailable"
        countdown = reset_countdown(reset_epoch, now)
        countdown_label = f"  ·  {countdown}" if countdown else ""
        reset_label = f"reset {reset}" if reset else "reset unavailable"
        summary = f"{label} {remaining}{countdown_label}  ·  {reset_label}"
    result = (summary, remaining_percent)
    print(result)
    return result


def codex_limit_lines(status, instance_count, active_instances):
    """Summarize each Codex account window with its quota and rate detail.

    Parameters: status - taskbar poller's status document; instance_count - registered Codex account count; active_instances - IDs of accounts with an active session.
    Returns: labeled account rows with colors and window details.
    """
    print(f"status={status} instance_count={instance_count} active_instances={active_instances}")
    clis = status.get("clis")
    codex = clis.get("codex") if isinstance(clis, dict) else {}
    codex = codex if isinstance(codex, dict) else {}
    accounts = codex.get("instances") or [codex]
    count = max(instance_count if isinstance(instance_count, int) and not isinstance(instance_count, bool) else 1, len(accounts))
    result = []
    now = time.time()
    restricted = codex_weekly_restrictions(status, now=now)
    for account in accounts:
        if not isinstance(account, dict):
            continue
        instance = account.get("id", codex.get("selected", 1) if account is codex else None)
        if instance in restricted:
            continue
        active = str(instance) in active_instances
        pieces = []
        windows = account.get("windows") or []
        for window in windows:
            if not isinstance(window, dict):
                continue
            label = str(window.get("label") or "limit")
            summary, remaining_percent = quota_window_summary(window, label, now)
            if summary is not None:
                is_weekly = label.strip().casefold() in {"week", "weekly", "7d", "7-day"}
                if remaining_percent == 0 or (is_weekly and not show_weekly_forecast(account)):
                    rate_detail, color = None, "#b6c8d8"
                else:
                    rate_detail, color = quota_rate_text(window, now, bool(account.get("stale")), active)
                pieces.append((summary, rate_detail, color))
        if pieces:
            tag = codex_instance_tag(account.get("id"), count)
            label, label_color = tag if tag else (f"Codex {account.get('id', '')}".strip(), "#c0e1d6")
            result.append((label, label_color, pieces))
    if not result:
        result = [("Codex limits unavailable", "#c0e1d6", [])]
    print(result)
    return result


def quota_provider_status(status, provider):
    """Read one provider's account status from the poller snapshot.

    Parameters: status - taskbar status document; provider - provider key in the published snapshot.
    Returns: the provider's account object or an empty dict.
    """
    print(f"status={status} provider={provider}")
    clis = status.get("clis") if isinstance(status, dict) else None
    account = clis.get(provider) if isinstance(clis, dict) else None
    result = account if isinstance(account, dict) else {}
    print(result)
    return result


def current_quota_windows(account):
    """Read usable windows from a provider with a current account reading.

    Parameters: account - decoded status for one quota provider.
    Returns: a list of published window objects from a current reading.
    """
    print(f"account={account}")
    result = []
    if account.get("enabled") is not False and account.get("available") is True and not account.get("stale") and not account.get("error"):
        windows = account.get("windows")
        if isinstance(windows, list):
            result = [window for window in windows if isinstance(window, dict)]
    print(result)
    return result


def vibe_limit_line(status, now, active=False):
    """Summarize the Vibe monthly window like a Codex account row, with rate detail.

    Parameters: status - taskbar status document; now - current epoch seconds; active - whether a Vibe session is currently running.
    Returns: the Vibe row when a current reading exists, otherwise None.
    """
    print(f"status=<quota snapshot> now={now} active={active}")
    result = provider_limit_line(status, "vibe", now, active)
    print(result)
    return result


def antigravity_limit_line(status, now, active=False):
    """Summarize Antigravity's Gemini and Claude/GPT quotas.

    Parameters: status - taskbar snapshot; now - epoch seconds; active - whether Antigravity is running.
    Returns: the quota or refresh row, or None when hidden.
    """
    print(f"status=<quota snapshot> now={now} active={active}")
    result = provider_limit_line(status, "antigravity", now, active)
    print(result)
    return result


def provider_limit_line(status, provider, now, active):
    """Format current windows and refresh messages for a dashboard provider.

    Parameters: status - taskbar snapshot; provider - poller key; now - epoch seconds; active - whether the provider is running.
    Returns: a label, color and window list, or None when hidden.
    """
    print(f"status=<quota snapshot> provider={provider} now={now} active={active}")
    name, color_code = {
        "claude_code": ("CC", "#e89b79"),
        "vibe": ("Mistral Vibe", "#ffb46d"),
        "antigravity": ("Antigravity", "#8ab4f8"),
    }[provider]
    labels = {"5h": "Gemini 5h", "week": "Gemini week"} if provider == "antigravity" else {}
    default_label = "month" if provider == "vibe" else "limit"
    account = quota_provider_status(status, provider)
    pieces = []
    for window in current_quota_windows(account):
        label = str(window.get("label") or default_label)
        summary, remaining_percent = quota_window_summary(window, labels.get(label, label), now)
        if summary is not None:
            if remaining_percent == 0:
                rate_detail, color = None, "#b6c8d8"
            else:
                rate_detail, color = quota_rate_text(window, now, False, active)
            pieces.append((summary, rate_detail, color))
            if provider == "vibe":
                break
    if not pieces and provider != "vibe" and account.get("enabled") is True:
        message = "Quota unavailable · retrying" if account.get("error") else "Waiting for quota refresh"
        pieces.append((message, None, "#b6c8d8"))
    result = (name, color_code, pieces) if pieces else None
    print(result)
    return result


def clip_card_text(value, limit):
    """Fit a card field on one line while indicating omitted text.

    Parameters: value - field to display; limit - maximum character count.
    Returns: single-line field shortened when necessary.
    """
    print(f"value={value} limit={limit}")
    text = " ".join(str(value).split())
    result = text if len(text) <= limit else text[:limit - 1].rstrip() + "…"
    print(result)
    return result
