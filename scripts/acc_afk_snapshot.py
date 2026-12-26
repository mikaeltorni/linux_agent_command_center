"""acc_afk_indicator.py — snapshot reading, screensaver/idle detection and quota/limit status lines.
"""
import time
import acc_native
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
    result = acc_native.call(None, "afk_snapshot", action="read_snapshot", path=str(path))
    print(f"count={len(result)}")
    return result


def _display_value(value):
    """Normalize non-JSON Python containers for native status formatting.

    Parameters: value - published field that may contain Python containers.
    Returns: the original JSON scalar, empty text for falsy containers, or Python repr for truthy containers.
    """
    print(f"value={type(value).__name__}")
    if value is None or isinstance(value, (str, int, float, bool)):
        result = value
    elif not value:
        result = ""
    else:
        result = repr(value)
    print(f"result={type(result).__name__}")
    return result


def format_status(snapshot):
    """Format the published agent identities and phases.

    Parameters: snapshot - decoded publisher document.
    Returns: human-readable status lines.
    """
    print(f"snapshot={type(snapshot).__name__}")
    rows = snapshot.get("entries", [])
    normalized = snapshot
    if isinstance(rows, list):
        normalized = {**snapshot, "entries": [
            {key: _display_value(value) for key, value in row.items()} if isinstance(row, dict) else row
            for row in rows
        ]}
    result = acc_native.call(None, "afk_snapshot", action="format_status", snapshot=normalized)
    print(f"result=<redacted status> characters={len(result)}")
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
    result = acc_native.call(
        None, "afk_snapshot", action="idle_delay", value=value, fallback=fallback
    )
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
    settings = read_snapshot(path)
    result, muted_delay = acc_native.call(
        None, "afk_snapshot", action="timeout_delays", settings=settings
    )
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
    geometry, dimensions = acc_native.call(
        None, "afk_snapshot", action="inset_geometry", geometry=geometry or ""
    )
    result = (geometry, None if dimensions is None else tuple(dimensions))
    print(result)
    return result


def read_session_metadata(path, tmux_names):
    """Resolve model and effort for published sessions in one registry read.

    Parameters: path - registry JSON file path; tmux_names - published tmux session names.
    Returns: two mappings keyed by tmux name, for model and reasoning effort.
    """
    print(f"path={path} tmux_names={len(tmux_names)}")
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
    print(f"count={len(result)}")
    return result


def workspace_snapshot(snapshot, bar, models, efforts=None):
    """Join the workspace bar's metadata to the published status entries.

    Parameters: snapshot - agent status document; bar - model status bar document; models - tmux to actual model mapping; efforts - tmux to recorded effort mapping.
    Returns: status document with workspace, title, model, branch and current effort.
    """
    print(f"snapshot={type(snapshot).__name__} bar={type(bar).__name__} models={type(models).__name__} efforts={type(efforts).__name__}")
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
    print(f"count={len(result)}")
    return result


def finite_number(value):
    """Accept a finite numeric field from the local limit snapshot.

    Parameters: value - decoded JSON field.
    Returns: finite float, or None when the field is unusable.
    """
    print(f"value={value}")
    result = None if isinstance(value, float) and not math.isfinite(value) else acc_native.call(
        None, "afk_snapshot", action="finite_number", value=value
    )
    print(result)
    return result




def codex_instance_tag(instance, count):
    """Match the bottom bar's numbered Codex account label and gradient.

    Parameters: instance - one-based Codex account id; count - number of registered accounts.
    Returns: label and color pair for multiple accounts, or None when unavailable.
    """
    print(f"instance={instance} count={count}")
    try:
        index = None if isinstance(instance, bool) else int(instance)
        total = 0 if isinstance(count, bool) else int(count)
    except (TypeError, ValueError, OverflowError):
        index, total = None, 0
    tag = acc_native.call(None, "account_badge", instance=index, count=total)
    result = tuple(tag) if tag else None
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
    print(f"row=<redacted> instance_count={instance_count} restricted_codex_tags={restricted_codex_tags}")
    data = row if isinstance(row, dict) else {}
    native = acc_native.call(
        None, "afk_snapshot", action="session_identity",
        kind=str(data.get("kind") or ""), instance=data.get("codex_instance"),
        instance_key=str(data.get("codex_instance")), count=instance_count,
        restricted=list(restricted_codex_tags),
    )
    result = tuple(native) if native else None
    print(result)
    return result


def _quota_row(row):
    """Preserve tuple fields for card drawing.
    Parameters: row - decoded provider quota.
    Returns: name, color and window tuples.
    """
    print("row=<quota>")
    result = (row[0], row[1], [tuple(piece) for piece in row[2]])
    print(result)
    return result


def codex_limit_lines(status, instance_count, active_instances):
    """Summarize each Codex account window with its quota and rate detail.

    Parameters: status - taskbar poller's status document; instance_count - registered Codex account count; active_instances - IDs of accounts with an active session.
    Returns: labeled account rows with colors and window details.
    """
    print(f"status=<quota> instance_count={instance_count} active_instances={active_instances}")
    now = time.time()
    rows = acc_native.call(
        None, "codex_rows", account=quota_provider_status(status, "codex"), count=instance_count,
        now=now, active=list(active_instances), restricted=list(codex_weekly_restrictions(status, now=now)),
    )
    result = [_quota_row(row) for row in rows]
    print(result)
    return result


def quota_provider_status(status, provider):
    """Read one provider's account status from the poller snapshot.

    Parameters: status - taskbar status document; provider - provider key in the published snapshot.
    Returns: the provider's account object or an empty dict.
    """
    print(f"status=<redacted> provider={provider}")
    result = acc_native.call(
        None, "afk_snapshot", action="quota_provider", status=status, provider=provider
    )
    print(f"result=<redacted account> fields={len(result)}")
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

    Parameters: status - taskbar snapshot; now - epoch seconds; active - whether Antigravity is running (bool or active pool names).
    Returns: the quota or refresh row, or None when hidden.
    """
    print(f"status=<quota snapshot> now={now} active={active}")
    result = provider_limit_line(status, "antigravity", now, active)
    print(result)
    return result


def provider_limit_line(status, provider, now, active):
    """Format current windows and refresh messages for a dashboard provider.

    Parameters: status - taskbar snapshot; provider - poller key; now - epoch seconds; active - whether the provider is running (bool or active pool names).
    Returns: a label, color and window list, or None when hidden.
    """
    print(f"status=<quota> provider={provider} now={now} active={active}")
    row = acc_native.call(
        None, "provider_row", provider=provider, account=quota_provider_status(status, provider),
        now=now, active=list(active) if isinstance(active, (set, frozenset)) else active,
    )
    result = _quota_row(row) if row else None
    print(result)
    return result


def clip_card_text(value, limit):
    """Fit a card field on one line while indicating omitted text.

    Parameters: value - field to display; limit - maximum character count.
    Returns: single-line field shortened when necessary.
    """
    print(f"value=<redacted> limit={limit}")
    result = acc_native.call(
        None, "afk_snapshot", action="clip_card_text", value=str(value), limit=limit
    )
    print(result)
    return result
