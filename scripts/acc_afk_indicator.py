#!/usr/bin/env python3
"""Read the ACC agent snapshot for the AFK indicator."""
import argparse
import ast
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import hashlib
import shutil
import socket
import struct
import time
import json
import math
import os
import re
import subprocess
import tkinter as tk
from tkinter import Canvas as TkCanvas, TclError
from tkinter import font as tkfont
from pathlib import Path
from typing import NamedTuple
from datetime import date, datetime, timedelta, timezone

from acc_daily_runtime import runtime_cell
from agent_activity_age import TASK_COLORS, format_run_timer
from agent_run_start import parse_iso_instant, run_phase_is_active
from agent_model_catalog import display_model
from agent_task_estimation import task_time_dimensions
from rate_limit_timer import codex_weekly_restrictions
from session_prompt_history import compact_context_images, vibe_session_effort, vibe_session_model


DEFAULT_SCREENSAVER_SECONDS = 10

DASHBOARD_BG = "#0a1421"
DASHBOARD_BG_MANUAL = "#0c2422"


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
    Returns: a positive delay in seconds, defaulting to 10.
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
        row["model"] = display_model(row.get("kind"), models.get(row.get("tmux_name")) or row.get("model"))
        row["reasoning_effort"] = row.get("reasoning_effort") or (efforts or {}).get(row.get("tmux_name"))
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
    print(f"status={status} now={now} active={active}")
    result = None
    for window in current_quota_windows(quota_provider_status(status, "vibe")):
        label = str(window.get("label") or "month")
        summary, remaining_percent = quota_window_summary(window, label, now)
        if summary is not None:
            if remaining_percent == 0:
                rate_detail, color = None, "#b6c8d8"
            else:
                rate_detail, color = quota_rate_text(window, now, False, active)
            result = ("Mistral Vibe", "#ffb46d", [(summary, rate_detail, color)])
            break
    print(result)
    return result


def antigravity_limit_line(status, now, active=False):
    """Summarize Antigravity quotas for Gemini and Claude/GPT in one provider row, with rate detail.

    Parameters: status - taskbar status document; now - current epoch seconds; active - whether an Antigravity session is currently running.
    Returns: the Antigravity quota or refresh status row, or None when the provider is disabled or unknown.
    """
    print(f"status={status} now={now} active={active}")
    labels = {"5h": "Gemini 5h", "week": "Gemini week"}
    account = quota_provider_status(status, "antigravity")
    pieces = []
    for window in current_quota_windows(account):
        label = str(window.get("label") or "limit")
        summary, remaining_percent = quota_window_summary(window, labels.get(label, label), now)
        if summary is not None:
            if remaining_percent == 0:
                rate_detail, color = None, "#b6c8d8"
            else:
                rate_detail, color = quota_rate_text(window, now, False, active)
            pieces.append((summary, rate_detail, color))
    if not pieces and account.get("enabled") is True:
        message = "Quota unavailable · retrying" if account.get("error") else "Waiting for quota refresh"
        pieces.append((message, None, "#b6c8d8"))
    result = ("Antigravity", "#8ab4f8", pieces) if pieces else None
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


def queued_seconds(row, now):
    """Read a future auto-continue deadline from a published session.

    Parameters: row - session with an optional queued reset timestamp; now - frame time in UTC.
    Returns: seconds until automatic resume, or None without a future deadline.
    """
    print(f"row={row} now={now}")
    deadline = parse_iso_instant(row.get("queued_reset_at"))
    remaining = math.ceil((deadline - now).total_seconds()) if deadline else 0
    result = remaining if remaining > 0 else None
    print(result)
    return result


def session_progress(row):
    """Format measured workflow progress and remaining-time estimate.

    Parameters: row - published session metadata with workflow and timing.
    Returns: progress label, completion fraction or None, and estimate label.
    """
    print(f"row={row}")
    workflow = row.get("workflow")
    workflow = workflow if isinstance(workflow, dict) else {}
    label = str(workflow.get("label") or "Awaiting plan")
    completed, total = workflow.get("completed"), workflow.get("total")
    fraction = None
    if workflow.get("available") and isinstance(completed, int) and not isinstance(completed, bool) and isinstance(total, int) and not isinstance(total, bool) and total > 0 and 0 <= completed <= total:
        fraction = completed / total
        label = f"{label}  ·  {completed} / {total}"
    estimate = row.get("task_time_estimate")
    estimate = estimate if isinstance(estimate, dict) else {}
    seconds = estimate.get("remaining_seconds")
    if estimate.get("status") == "estimated" and isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and math.isfinite(seconds) and seconds >= 0:
        minutes = max(1, math.ceil(seconds / 60))
        eta = f"~{minutes // 60}h {minutes % 60}m left" if minutes >= 60 else f"~{minutes}m left"
    else:
        eta = "Estimating time"
    result = (label, fraction, eta)
    print(result)
    return result


def _hex_rgb(value: str) -> tuple[int, int, int]:
    """Convert a #rrggbb string to RGB bytes.

    Parameters: value - hex color string.
    Returns: red, green and blue bytes.
    """
    print(f"value={value}")
    result = tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))
    print(result)
    return result


def _rgb_hex(rgb: tuple[int, int, int]) -> str:
    """Format RGB bytes as a #rrggbb string.

    Parameters: rgb - red, green and blue bytes.
    Returns: the hex color string.
    """
    print(f"rgb={rgb}")
    result = "#{:02x}{:02x}{:02x}".format(*rgb)
    print(result)
    return result


def workflow_dim_hex(base: str, alpha: float = 0.35, background: str = "#142235") -> str:
    """Dim a phase color toward the card background without changing its hue.

    Parameters: base - the phase's steady hex color; alpha - retained intensity from 0 to 1;
        background - card background hex the dimming blends toward.
    Returns: the dimmed hex color for pending or skipped segments.
    """
    print(f"base={base} alpha={alpha} background={background}")
    bg = _hex_rgb(background)
    fg = _hex_rgb(base)
    result = _rgb_hex(tuple(round(channel + (fg_channel - channel) * alpha)
                            for channel, fg_channel in zip(bg, fg)))
    print(result)
    return result


def workflow_segments(workflow, width):
    """Lay out workflow blocks using the command-window phase palette.

    Parameters: workflow - published workflow metadata; width - available bar width.
    Returns: list of start, end and color tuples for the available segments;
        every segment keeps its phase hue in every status.
    """
    print(f"workflow={workflow} width={width}")
    phases = {"Investigate": "#97c46f", "Establish worktree": "#5ca8ff", "Plan": "#ae81ff",
              "Write code": "#37d3be", "Write documentation": "#eeab57"}
    raw = workflow.get("segments", []) if isinstance(workflow, dict) else []
    rows = [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []
    result = []
    if rows and width > 0:
        gaps = [7 if left.get("phase") != right.get("phase") else 5 if left.get("feature") != right.get("feature") else 2 for left, right in zip(rows, rows[1:])]
        if width < len(rows) * 3 + sum(gaps):
            gaps = [min(1, gap) for gap in gaps]
        if width < len(rows) + sum(gaps):
            gaps = [0 for gap in gaps]
        usable = max(0.0, width - sum(gaps))
        inset = 0.0
        question = isinstance(workflow.get("interaction"), dict) and workflow["interaction"].get("mode") == "question"
        for index, item in enumerate(rows):
            status = item.get("status")
            base = phases.get(item.get("phase"), "#303440")
            # Every step keeps its phase hue in every status; the active step
            # keeps the full phase color instead of switching to gold.
            color = "#5ca8ff" if question and status == "in_progress" else (
                base if status in ("complete", "in_progress") else workflow_dim_hex(base))
            start = usable * index / len(rows) + inset
            end = usable * (index + 1) / len(rows) + inset
            result.append((start, end, color))
            if index < len(gaps):
                inset += gaps[index]
    print(result)
    return result


def elapsed_run_time(started_at, now):
    """Compute elapsed time from a published run start when it is valid.

    Parameters: started_at - ISO timestamp of the run start; now - current aware UTC datetime.
    Returns: compact elapsed duration, or None when unavailable.
    """
    print(f"started_at={started_at} now={now}")
    result = None
    if isinstance(started_at, str) and started_at:
        try:
            start = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
            if start.tzinfo is not None:
                elapsed = int((now - start).total_seconds())
                if elapsed >= 0:
                    hours, remainder = divmod(elapsed, 3600)
                    minutes, seconds = divmod(remainder, 60)
                    result = f"{hours}h {minutes:02d}m" if hours else f"{minutes}m {seconds:02d}s" if minutes else f"{seconds}s"
        except (ValueError, OverflowError, TypeError):
            pass
    print(result)
    return result


def awaiting_answer(row):
    """Recognize a session paused at a question for the user.

    Parameters: row - published lifecycle row.
    Returns: whether this row is waiting for an answer.
    """
    print(f"row={row}")
    result = row.get("phase") == "ATTN" and row.get("phase_reason") == "awaiting-user-answer"
    print(result)
    return result


def dashboard_entries(snapshot, now):
    """Select running, scheduled, capacity-blocked and unanswered question sessions.

    Parameters: snapshot - decoded tracker status document; now - current time in UTC.
    Returns: list of session rows paired with remaining wait seconds or None.
    """
    print(f"snapshot={snapshot} now={now}")
    rows = snapshot.get("entries", [])
    result = []
    for row in rows if isinstance(rows, list) else ():
        if isinstance(row, dict):
            wait_seconds = queued_seconds(row, now)
            if (
                wait_seconds is not None
                or row.get("model_at_capacity") is True
                or awaiting_answer(row)
                or run_phase_is_active(row.get("phase"))
            ):
                result.append((row, wait_seconds))
    print(result)
    return result


class SmoothTextRenderer:
    """Render antialiased text with the system Cairo and Pango libraries."""

    def __init__(self):
        """Load the system text renderer.

        Parameters: self - renderer instance.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        import ctypes
        self.ctypes = ctypes
        self.cairo = ctypes.CDLL("libcairo.so.2")
        self.pango = ctypes.CDLL("libpango-1.0.so.0")
        self.pc = ctypes.CDLL("libpangocairo-1.0.so.0")
        self.gobject = ctypes.CDLL("libgobject-2.0.so.0")
        ptr, integer, string = ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p
        definitions = [(self.cairo, "cairo_image_surface_create", ptr, [integer, integer, integer]), (self.cairo, "cairo_create", ptr, [ptr]), (self.cairo, "cairo_destroy", None, [ptr]), (self.cairo, "cairo_surface_destroy", None, [ptr]), (self.cairo, "cairo_set_source_rgba", None, [ptr, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]), (self.cairo, "cairo_move_to", None, [ptr, ctypes.c_double, ctypes.c_double]), (self.pc, "pango_cairo_create_layout", ptr, [ptr]), (self.pc, "pango_cairo_show_layout", None, [ptr, ptr]), (self.pango, "pango_layout_set_text", None, [ptr, string, integer]), (self.pango, "pango_font_description_from_string", ptr, [string]), (self.pango, "pango_font_description_free", None, [ptr]), (self.pango, "pango_layout_set_font_description", None, [ptr, ptr]), (self.pango, "pango_layout_get_pixel_size", None, [ptr, ctypes.POINTER(integer), ctypes.POINTER(integer)]), (self.gobject, "g_object_unref", None, [ptr])]
        for library, name, result, arguments in definitions:
            function = getattr(library, name)
            function.restype, function.argtypes = result, arguments
        self.callback_type = ctypes.CFUNCTYPE(integer, ptr, ctypes.POINTER(ctypes.c_ubyte), ctypes.c_uint)
        self.cairo.cairo_surface_write_to_png_stream.restype = integer
        self.cairo.cairo_surface_write_to_png_stream.argtypes = [ptr, self.callback_type, ptr]
        print(None)

    @lru_cache(maxsize=1024)
    def measure(self, text, size, bold):
        """Reuse label widths across dashboard refreshes.

        Parameters: self - renderer, text - label, size - point size, bold - font weight flag.
        Returns: width in pixels.
        """
        print(f"self={self} text={text} size={size} bold={bold}")
        result = self.render(text, size, bold, "#ffffff", pixels=False)[0]
        print(result)
        return result

    def render(self, text, size, bold, color, pixels=True):
        """Measure or paint a UTF-8 text label using Pango.

        Parameters: self - renderer; text - label; size - point size; bold - bold flag; color - Tk color; pixels - whether to generate PNG bytes.
        Returns: measured width, height, and optional PNG data.
        """
        print(f"self={object.__repr__(self)} text={text} size={size} bold={bold} color={color} pixels={pixels}")
        c, p, ct = self.cairo, self.pango, self.ctypes
        surface = c.cairo_image_surface_create(0, 1, 1)
        context = c.cairo_create(surface)
        layout = self.pc.pango_cairo_create_layout(context)
        description = p.pango_font_description_from_string(f"Sans {'Bold' if bold else 'Regular'} {max(1, size)}".encode())
        p.pango_layout_set_font_description(layout, description)
        p.pango_layout_set_text(layout, text.encode("utf-8"), -1)
        width, height = ct.c_int(), ct.c_int()
        p.pango_layout_get_pixel_size(layout, ct.byref(width), ct.byref(height))
        p.pango_font_description_free(description)
        self.gobject.g_object_unref(layout)
        c.cairo_destroy(context)
        c.cairo_surface_destroy(surface)
        data = b""
        if pixels and text:
            surface = c.cairo_image_surface_create(0, max(1, width.value + 2), max(1, height.value + 2))
            context = c.cairo_create(surface)
            layout = self.pc.pango_cairo_create_layout(context)
            description = p.pango_font_description_from_string(f"Sans {'Bold' if bold else 'Regular'} {max(1, size)}".encode())
            p.pango_layout_set_font_description(layout, description)
            p.pango_layout_set_text(layout, text.encode("utf-8"), -1)
            rgb = tuple(int(color[index:index + 2], 16) / 255 for index in (1, 3, 5))
            c.cairo_set_source_rgba(context, *rgb, 1.0)
            c.cairo_move_to(context, 1, 1)
            self.pc.pango_cairo_show_layout(context, layout)
            chunks = []
            callback = self.callback_type(lambda closure, buffer, length: (chunks.append(ct.string_at(buffer, length)), 0)[1])
            status = c.cairo_surface_write_to_png_stream(surface, callback, None)
            p.pango_font_description_free(description)
            self.gobject.g_object_unref(layout)
            c.cairo_destroy(context)
            c.cairo_surface_destroy(surface)
            if status:
                raise RuntimeError("Cairo PNG encoding failed")
            data = b"".join(chunks)
        result = (width.value, height.value, data)
        print(f"width={result[0]} height={result[1]} png_bytes={len(result[2])}")
        return result


def enable_smooth_text(canvas):
    """Use antialiased image labels on the existing Tk canvas.

    Parameters: canvas - dashboard drawing canvas.
    Returns: None.
    """
    print(f"canvas={canvas}")
    renderer = SmoothTextRenderer()
    original = canvas.create_text
    canvas._afk_text_cache = {}
    canvas._afk_frame_images = []
    canvas._afk_text_renderer = renderer
    def create_text(x, y, **options):
        """Draw a retained transparent image for a dashboard text item.

        Parameters: x - horizontal position; y - vertical position; options - Tk text options.
        Returns: canvas image identifier.
        """
        print(f"x={x} y={y} options={options}")
        text = str(options.get("text", ""))
        if not text:
            result = original(x, y, **options)
            print(result)
            return result
        font = options.get("font", ("Sans", 12))
        size = abs(int(font[1]))
        bold = len(font) > 2 and font[2] == "bold"
        color = options.get("fill", "#ffffff")
        key = (text, size, bold, color)
        if key not in canvas._afk_text_cache:
            _, _, data = renderer.render(text, size, bold, color)
            if len(canvas._afk_text_cache) >= 512:
                canvas._afk_text_cache.pop(next(iter(canvas._afk_text_cache)))
            canvas._afk_text_cache[key] = tk.PhotoImage(master=canvas, data=data)
        image = canvas._afk_text_cache[key]
        canvas._afk_frame_images.append(image)
        result = canvas.create_image(x, y, anchor=options.get("anchor", "center"), image=image, tags=options.get("tags", ()))
        print(result)
        return result
    canvas.create_text = create_text
    print(None)


def fit_card_text(canvas, value, width, size, bold=False):
    """Fit a single text line to its actual pixel width on the drawing surface.

    Parameters: canvas - Tk drawing surface; value - displayed text; width - available pixels; size - font size; bold - bold font flag.
    Returns: normalized text clipped with an ellipsis when needed.
    """
    print(f"canvas={canvas} value={value} width={width} size={size} bold={bold}")
    text = " ".join(str(value or "").split())
    try:
        renderer = canvas.__dict__.get("_afk_text_renderer")
        cache = canvas.__dict__.setdefault("_afk_fonts", {})
        key = (size, bold)
        if renderer is not None:
            measure = lambda value: renderer.measure(value, size, bold)
        else:
            if key not in cache:
                cache[key] = tkfont.Font(root=canvas, family="Sans", size=size, weight="bold" if bold else "normal")
            measure = cache[key].measure
        if measure(text) > width:
            low, high = 0, len(text)
            while low < high:
                middle = (low + high + 1) // 2
                if measure(text[:middle].rstrip() + "…") <= width:
                    low = middle
                else:
                    high = middle - 1
            text = text[:low].rstrip() + "…" if measure("…") <= width else ""
    except (TclError, RuntimeError, AttributeError, TypeError, ValueError):
        text = clip_card_text(text, max(1, int(width / max(1, size * 0.6))))
    print(text)
    return text


def measure_card_text(canvas, value, size, bold=False):
    """Measure a card label with the same font used to draw it.

    Parameters: canvas - Tk drawing surface; value - label text; size - font size; bold - bold font flag.
    Returns: estimated or measured label width in pixels.
    """
    print(f"canvas={canvas} value={value} size={size} bold={bold}")
    try:
        renderer = canvas.__dict__.get("_afk_text_renderer")
        cache = canvas.__dict__.setdefault("_afk_fonts", {})
        key = (size, bold)
        if renderer is not None:
            measured = renderer.measure(value, size, bold)
        else:
            if key not in cache:
                cache[key] = tkfont.Font(root=canvas, family="Sans", size=size, weight="bold" if bold else "normal")
            measured = cache[key].measure(value)
        if not isinstance(measured, (int, float)) or isinstance(measured, bool) or not math.isfinite(measured):
            raise ValueError("font measurement unavailable")
        result = float(measured)
    except (TclError, RuntimeError, AttributeError, TypeError, ValueError):
        result = len(value) * max(1, size * 0.75)
    print(result)
    return result


def provider_icon(canvas, kind, scale):
    """Load and retain the matching bundled provider mark for one canvas.

    Parameters: canvas - Tk drawing surface; kind - provider identifier; scale - dashboard scale.
    Returns: Tk image, or None when artwork is unavailable.
    """
    print(f"canvas={canvas} kind={kind} scale={scale}")
    names = {"codex", "claude", "grok", "qwen", "openrouter", "nvidia", "opencode", "cline", "api", "vibe", "antigravity"}
    name = str(kind or "").lower()
    name = name if name in names else "generic"
    size = max(1, round(20 * scale))
    cache = canvas.__dict__.setdefault("_afk_icons", {})
    key = (name, size)
    if key not in cache:
        source = Path(__file__).resolve().parent.parent / "assets" / "afk-icons" / f"{name}.png"
        installed = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "acc-afk-icons" / f"{name}.png"
        default_installed = Path.home() / ".local/share/acc-afk-icons" / f"{name}.png"
        path = source if source.is_file() else installed if installed.is_file() else default_installed
        try:
            image = tk.PhotoImage(file=str(path))
            divisor = math.gcd(64, size)
            cache[key] = image.zoom(size // divisor).subsample(64 // divisor)
        except (AttributeError, OSError, TclError):
            cache[key] = None
    result = cache[key]
    print(result)
    return result


_spotify_title = None
_spotify_checked = 0.0
_spotify_refreshing = False


def spotify_artists(metadata):
    """Read the ordered artist names from Spotify's MPRIS metadata.

    Parameters: metadata - textual GVariant response from the player.
    Returns: nonempty artist names in their published order.
    """
    print(f"metadata={metadata}")
    result = []
    match = re.search(r"[\"']xesam:artist[\"']:\s*<(\[(?:(?:'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\")\s*,?\s*)*\])>", metadata)
    if match:
        try:
            values = ast.literal_eval(match.group(1))
            result = [value.strip() for value in values if isinstance(value, str) and value.strip()]
        except (ValueError, SyntaxError):
            pass
    print(result)
    return result


def query_spotify_playback():
    """Query Spotify's MPRIS player for its playing artist and title off the UI thread.

    Parameters: none.
    Returns: artist and title, title alone, or None if paused, unavailable, or untitled.
    """
    print("parameters=none")
    try:
        result = subprocess.run(["gdbus", "call", "--session", "--dest", "org.mpris.MediaPlayer2.spotify", "--object-path", "/org/mpris/MediaPlayer2", "--method", "org.freedesktop.DBus.Properties.GetAll", "org.mpris.MediaPlayer2.Player"], capture_output=True, text=True, timeout=1, check=False)
        playing = re.search(r"['\"]PlaybackStatus['\"]:\s*<(['\"])Playing\1>", result.stdout)
        match = re.search(r"['\"]xesam:title['\"]:\s*<((?:'[^'\\]*(?:\\.[^'\\]*)*'|\"[^\"\\]*(?:\\.[^\"\\]*)*\"))>", result.stdout)
        title = ast.literal_eval(match.group(1)).strip() if result.returncode == 0 and playing and match else None
        artists = spotify_artists(result.stdout) if title else []
        result = (f"{', '.join(artists)} - {title}" if artists else title) if title and title != "Spotify Premium" else None
    except (OSError, subprocess.SubprocessError, ValueError, SyntaxError):
        result = None
    print(result)
    return result


def refresh_spotify_playback():
    """Refresh the cached title without blocking the desktop event loop.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    global _spotify_title, _spotify_checked, _spotify_refreshing
    try:
        _spotify_title = query_spotify_playback()
        _spotify_checked = time.monotonic()
    finally:
        _spotify_refreshing = False
    print(None)


def spotify_playback_title(force=False):
    """Return the latest Spotify title, querying synchronously when forced.

    Parameters: force - True to query the player on the calling thread and return the fresh title in the same frame, e.g. when the window opens or a media key is pressed; False keeps at most one background query per 5-second throttle window.
    Returns: most recently observed playing title or None.
    """
    print(f"force={force}")
    global _spotify_refreshing
    if force:
        if not _spotify_refreshing:
            refresh_spotify_playback()
    elif not _spotify_refreshing and time.monotonic() - _spotify_checked >= 5:
        _spotify_refreshing = True
        threading.Thread(target=refresh_spotify_playback, daemon=True, name="acc-spotify-status").start()
    result = _spotify_title
    print(result)
    return result


def format_activity_tokens(count):
    """Format a token count compactly for activity graph labels.

    Parameters: count - nonnegative token count.
    Returns: compact token label.
    """
    print(f"count={count}")
    result = f"{count / 1000000000:.2f}B" if count >= 1000000000 else f"{count / 1000000:.0f}M" if count >= 100000000 else f"{count / 1000000:.1f}M" if count >= 1000000 else f"{count / 1000:.0f}K" if count >= 1000 else str(count)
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
    print(f"state={state} activity={activity} now={now}")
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
    print(f"state={state} activity={activity} now={now}")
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
    print(f"activity={activity} now={now}")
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
    print(f"status={status} bar={bar}")
    by_note = status.get("by_note_id") if isinstance(status, dict) else None
    if isinstance(by_note, dict):
        count = 0
        for agent in by_note.values():
            if not isinstance(agent, dict):
                continue
            phase = agent.get("phase")
            if isinstance(phase, str) and phase != "RUNNING":
                continue
            active = agent.get("run_active") is True or agent.get("active_turn") is True
            if active or (phase == "RUNNING" and presence_has_estimate(agent)):
                count += 1
        result = (count, True)
    else:
        total = bar.get("total_running") if isinstance(bar, dict) else None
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
    print(f"bar={bar} now={now}")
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
    print(f"state={state} status={status} bar={bar} activity={activity} now={now}")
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


def draw_daily_activity(canvas, activity, top, width, scale, presence=None):
    """Show the rolling 24h presence summary above the dated weekly activity grid.

    Parameters: canvas - Tk drawing surface; activity - published activity document; top - vertical position; width - canvas width; scale - display scale; presence - optional overlay-format 24h summary line, falling back to the rolling commit count when absent.
    Returns: the bottom edge of the grid.
    """
    print(f"canvas={canvas} activity={activity} top={top} width={width} scale={scale} presence={presence}")
    daily = activity.get("daily", {}) if isinstance(activity, dict) else {}
    daily = daily if isinstance(daily, dict) else {}
    commits = daily.get("commits", {}) if isinstance(daily.get("commits"), dict) else {}
    stars = daily.get("stars", {}) if isinstance(daily.get("stars"), dict) else {}
    minus_stars = daily.get("minus_stars", {}) if isinstance(daily.get("minus_stars"), dict) else {}
    tokens = daily.get("tokens", {}) if isinstance(daily.get("tokens"), dict) else {}
    runtime = daily.get("runtime") if isinstance(daily.get("runtime"), dict) else {}
    margin = 48 * scale
    heading = "STARS GAINED  /  STARS LOST  /  COMMITS  /  TOKENS"
    if runtime:
        heading += "  /  AGENT TIME"
    canvas.create_text(width - margin, top, anchor="ne", text=heading, fill="#7d9aab", font=("Sans", int(10 * scale), "bold"))
    if isinstance(presence, str) and presence.strip():
        line = fit_card_text(canvas, presence, max(1.0, width - 2 * margin - measure_card_text(canvas, heading, int(10 * scale), True) - 8 * scale), int(10 * scale), True)
        canvas.create_text(margin, top, anchor="nw", text=line,
                           fill="#e0f4ef", font=("Sans", int(10 * scale), "bold"), tags="activity-presence")
    else:
        rolling = activity.get("commits_24h") if isinstance(activity, dict) else None
        if type(rolling) is int and rolling >= 0:
            canvas.create_text(margin, top, anchor="nw", text=f"{rolling} COMMITS (24H)",
                               fill="#e0f4ef", font=("Sans", int(10 * scale), "bold"))
    header_y = top + 32 * scale
    start_y = header_y + 20 * scale
    cell_width = (width - 2 * margin - 46 * scale) / 12
    cell_height = (32 if runtime else 22) * scale
    today = date.today()
    sunday = today - timedelta(days=(today.weekday() + 1) % 7)
    weekly_tokens = []
    weekly_seconds = []
    for week in range(12):
        start = sunday - timedelta(weeks=week)
        token_total = 0
        seconds_total = 0
        estimated = False
        for offset in range(7):
            day = start + timedelta(days=offset)
            if day > today:
                break
            key = day.isoformat()
            value = tokens.get(key, 0)
            if isinstance(value, (int, float)) and math.isfinite(value):
                token_total += max(0, int(value))
            run = runtime.get(key)
            seconds = run.get("seconds") if isinstance(run, dict) else None
            if type(seconds) in (int, float) and math.isfinite(seconds) and seconds > 0:
                seconds_total += seconds
                estimated |= run.get("estimated") is True
        weekly_tokens.append(token_total)
        weekly_seconds.append(seconds_total)
        x = margin + 46 * scale + week * cell_width
        week_monday = start + timedelta(days=1)
        label = f"W{week_monday.isocalendar().week:02d}  {format_activity_tokens(token_total) if token_total else '0K'}"
        font_size = max(1, int(9 * scale))
        if runtime:
            elapsed = runtime_cell(seconds_total, estimated=estimated)["label"] if seconds_total else "0s"
            label += f"  {elapsed}"
            while font_size > 1 and measure_card_text(canvas, label, font_size, True) > cell_width - 3 * scale:
                font_size -= 1
        canvas.create_text(x + cell_width / 2, header_y, text=label, fill="#91b2bf", font=("Sans", font_size, "bold"))
        # Day.month only (no year) of the column's Sunday in the empty band between header and SUN row.
        date_label = f"{start.day}.{start.month}"
        canvas.create_text(x + cell_width / 2, header_y + 12 * scale, anchor="center", text=date_label,
                           fill="#5f7f93", font=("Sans", max(1, int(7 * scale)), "bold"), tags="activity-week-date")
    token_peak = max(weekly_tokens) or 1
    seconds_peak = max(weekly_seconds) or 1
    meter_width = cell_width * .28 - 3 * scale
    peak = max([int(value) for value in commits.values() if isinstance(value, (int, float)) and math.isfinite(value)] + [1])
    day_cells = []
    for weekday, name in enumerate(("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT")):
        y = start_y + weekday * cell_height
        canvas.create_text(margin, y + cell_height / 2, anchor="w", text=name, fill="#7d9aab", font=("Sans", int(9 * scale), "bold"))
        for week in range(12):
            day = sunday - timedelta(weeks=week) + timedelta(days=weekday)
            key = day.isoformat()
            x = margin + 46 * scale + week * cell_width
            count = commits.get(key, 0) if day <= today else 0
            count = max(0, int(count)) if isinstance(count, (int, float)) and math.isfinite(count) else 0
            star = stars.get(key, 0) if day <= today else 0
            star = max(0, int(star)) if isinstance(star, (int, float)) and math.isfinite(star) else 0
            minus = minus_stars.get(key, 0) if day <= today else 0
            minus = max(0, int(minus)) if isinstance(minus, (int, float)) and math.isfinite(minus) else 0
            token = tokens.get(key, 0) if day <= today else 0
            token = max(0, int(token)) if isinstance(token, (int, float)) and math.isfinite(token) else 0
            intensity = min(1.0, count / peak)
            cell_rgb = (int(19 + 26 * intensity), int(39 + 119 * intensity), int(52 + 75 * intensity))
            color = "#%02x%02x%02x" % cell_rgb
            # Tk rectangles use opaque colors, so composite the 32% time tint
            # over the cell before painting it beneath the text.
            time_color = "#%02x%02x%02x" % tuple(
                round(base * .68 + tint * .32) for base, tint in zip(cell_rgb, (110, 89, 158))
            )
            canvas.create_rectangle(x, y, x + cell_width - 3 * scale, y + cell_height - 3 * scale, fill=color, outline="")
            if day <= today:
                day_cells.append((x, y, x + cell_width - 3 * scale, y + cell_height - 3 * scale, key))
            meter_bottom = y + cell_height - 3 * scale
            right = x + cell_width - 3 * scale
            for fraction, left_edge, fill, tag in (
                (weekly_seconds[week] / seconds_peak, x, time_color, "activity-time-meter"),
                (weekly_tokens[week] / token_peak, right - meter_width, "#235d61", "activity-token-meter"),
            ):
                meter_top = start_y + 7 * cell_height * (1 - fraction)
                if meter_width > 0 and meter_bottom > meter_top:
                    canvas.create_rectangle(left_edge, max(y, meter_top), left_edge + meter_width, meter_bottom, fill=fill, outline="", tags=tag)
            run = runtime.get(key) if day <= today else None
            has_run = (isinstance(run, dict) and isinstance(run.get("label"), str)
                       and re.fullmatch(r"#[0-9a-fA-F]{6}", str(run.get("color", ""))))
            middle = y + (cell_height - 3 * scale) / 2
            painted_width = cell_width - 3 * scale
            center = x + painted_width / 2
            plain_label = "  ".join(part for part in (
                str(count) if count else "", format_activity_tokens(token) if token else "",
            ) if part)
            metrics = []
            if plain_label:
                metrics.append((plain_label, y + 8 * scale if has_run else middle,
                                "#e0f4ef", 8, ""))
            if has_run:
                metrics.append((run["label"], y + 21 * scale if plain_label else middle,
                                run["color"], 9, "activity-runtime"))
            left_limit = center
            for label, label_y, color, size, tag in metrics:
                font_size = max(1, int(size * scale))
                label_width = measure_card_text(canvas, label, font_size, True)
                while label_width > painted_width * .66 and font_size > 1:
                    font_size -= 1
                    label_width = measure_card_text(canvas, label, font_size, True)
                left_limit = min(left_limit, center - label_width / 2)
                canvas.create_text(center, label_y, text=label, anchor="center",
                                   fill=color, font=("Sans", font_size, "bold"), tags=tag)

            stars_to_draw = [
                (f"★{amount}", color, tag)
                for amount, color, tag in (
                    (minus, "#ff6b6b", "activity-redstar"),
                    (star, "#f6cf53", "activity-star"),
                )
                if amount
            ]
            if stars_to_draw:
                inset = 2 * scale
                available = left_limit - x - 2 * inset
                font_size = max(1, int(8 * scale))
                gap = scale
                while True:
                    widths = [measure_card_text(canvas, label, font_size, True) for label, _, _ in stars_to_draw]
                    total = sum(widths) + gap * (len(widths) - 1)
                    if total <= available or font_size == 1:
                        break
                    font_size -= 1
                quarter = x + painted_width / 4
                cursor = max(x + inset, min(quarter - total / 2, left_limit - inset - total))
                font = ("Sans", font_size, "bold")
                for (label, color, tag), star_width in zip(stars_to_draw, widths):
                    canvas.create_text(cursor, middle, anchor="w", text=label, fill=color, font=font, tags=tag)
                    cursor += star_width + gap
    canvas._afk_day_cells = day_cells
    result = start_y + 7 * cell_height + 24 * scale
    print(result)
    return result


def day_cell_at(cells, x, y):
    """Find the daily activity cell under a canvas point.

    Parameters: cells - list of (x0, y0, x1, y1, day) cell boxes; x - canvas x; y - canvas y.
    Returns: the matching (x0, y0, x1, y1, day) box, or None.
    """
    print(f"cells={cells} x={x} y={y}")
    result = None
    for box in cells if isinstance(cells, (list, tuple)) else []:
        if isinstance(box, (list, tuple)) and len(box) == 5 and box[0] <= x <= box[2] and box[1] <= y <= box[3]:
            result = box
            break
    print(result)
    return result


def harness_day_breakdown(activity, day):
    """Break one day down per harness: runtime, tokens and attributed commits.

    Commits have no native harness attribution, so the day's commit total is
    split across harnesses by runtime share (largest remainder), falling back
    to token share when no runtime was measured; derived commit counts are
    flagged as estimated.

    Parameters: activity - published daily activity document; day - ISO date key.
    Returns: list of {"kind", "seconds", "label", "color", "estimated", "tokens", "commits", "commits_estimated"} dicts, heaviest runtime first.
    """
    print(f"activity={activity} day={day}")
    daily = activity.get("daily", {}) if isinstance(activity, dict) else {}
    daily = daily if isinstance(daily, dict) else {}
    runtime_by_harness = daily.get("runtime_by_harness")
    runtime_by_harness = runtime_by_harness if isinstance(runtime_by_harness, dict) else {}
    tokens_by_harness = daily.get("tokens_by_harness")
    tokens_by_harness = tokens_by_harness if isinstance(tokens_by_harness, dict) else {}
    day_runtime = runtime_by_harness.get(day)
    day_runtime = day_runtime if isinstance(day_runtime, dict) else {}
    commits = daily.get("commits")
    commits = commits if isinstance(commits, dict) else {}
    total_commits = commits.get(day, 0)
    total_commits = max(0, int(total_commits)) if type(total_commits) in (int, float) and math.isfinite(total_commits) else 0
    kinds = sorted(set(day_runtime) | {
        str(kind) for kind, counts in tokens_by_harness.items()
        if isinstance(counts, dict) and type(counts.get(day)) in (int, float) and counts.get(day)
    })
    weights = {}
    for kind in kinds:
        cell = day_runtime.get(kind)
        seconds = cell.get("seconds") if isinstance(cell, dict) else None
        weights[kind] = float(seconds) if type(seconds) in (int, float) and math.isfinite(seconds) and seconds > 0 else 0.0
    if not any(weights.values()):
        for kind in kinds:
            counts = tokens_by_harness.get(kind)
            token = counts.get(day) if isinstance(counts, dict) else None
            weights[kind] = float(token) if type(token) in (int, float) and math.isfinite(token) and token > 0 else 0.0
    weight_total = sum(weights.values())
    shares = {}
    if weight_total > 0 and total_commits > 0:
        raw = {kind: total_commits * weights[kind] / weight_total for kind in kinds}
        shares = {kind: int(raw[kind]) for kind in kinds}
        remainder = total_commits - sum(shares.values())
        for kind in sorted(kinds, key=lambda item: raw[item] - shares[item], reverse=True)[:remainder]:
            shares[kind] += 1
    rows = []
    for kind in kinds:
        cell = day_runtime.get(kind)
        cell = cell if isinstance(cell, dict) else {}
        counts = tokens_by_harness.get(kind)
        token = counts.get(day) if isinstance(counts, dict) else 0
        token = max(0, int(token)) if type(token) in (int, float) and math.isfinite(token) else 0
        seconds = cell.get("seconds", 0)
        seconds = float(seconds) if type(seconds) in (int, float) and math.isfinite(seconds) else 0.0
        rows.append({
            "kind": str(kind),
            "seconds": seconds,
            "label": str(cell.get("label") or ""),
            "color": str(cell.get("color") or "#8ca3bb"),
            "estimated": cell.get("estimated") is True,
            "tokens": token,
            "commits": shares.get(kind, 0) if weight_total > 0 else None,
            "commits_estimated": weight_total > 0 and total_commits > 0,
        })
    rows.sort(key=lambda row: (row["seconds"], row["tokens"]), reverse=True)
    print(rows)
    return rows


def star_day_details(activity, day):
    """List per-repository star and unstar actors for one day.

    Parameters: activity - published daily activity document; day - ISO date key.
    Returns: list of {"repo", "added", "removed"} dicts for repositories with star activity that day, sorted by repo name.
    """
    print(f"activity={activity} day={day}")
    projects = activity.get("projects") if isinstance(activity, dict) else None
    projects = projects if isinstance(projects, dict) else {}
    result = []
    for path, project in sorted(projects.items()):
        if not isinstance(project, dict):
            continue
        actors = project.get("star_actors")
        actors = actors if isinstance(actors, dict) else {}
        entry = actors.get(day)
        if not isinstance(entry, dict):
            continue
        added_raw = entry.get("added")
        removed_raw = entry.get("removed")
        added = sorted(str(name) for name in added_raw if isinstance(name, str) and name) if isinstance(added_raw, list) else []
        removed = sorted(str(name) for name in removed_raw if isinstance(name, str) and name) if isinstance(removed_raw, list) else []
        if not added and not removed:
            continue
        slug = str(project.get("slug") or "").strip()
        result.append({"repo": slug or Path(str(path)).name or str(path), "added": added, "removed": removed})
    print(result)
    return result


def day_detail_lines(activity, day):
    """Build the hover popup's colored text lines for one day cell.

    Parameters: activity - published daily activity document; day - ISO date key.
    Returns: list of (text, color, bold) tuples: header, totals, per-repo star actors, per-harness breakdown rows.
    """
    print(f"activity={activity} day={day}")
    daily = activity.get("daily", {}) if isinstance(activity, dict) else {}
    daily = daily if isinstance(daily, dict) else {}
    try:
        header = date.fromisoformat(day).strftime("%a %Y-%m-%d")
    except (TypeError, ValueError):
        header = str(day)
    lines = [(header, "#f2f7ff", True)]
    commits = daily.get("commits")
    commits = commits if isinstance(commits, dict) else {}
    commit_count = commits.get(day, 0)
    commit_count = max(0, int(commit_count)) if type(commit_count) in (int, float) and math.isfinite(commit_count) else 0
    tokens = daily.get("tokens")
    tokens = tokens if isinstance(tokens, dict) else {}
    token_count = tokens.get(day, 0)
    token_count = max(0, int(token_count)) if type(token_count) in (int, float) and math.isfinite(token_count) else 0
    runtime = daily.get("runtime")
    runtime = runtime if isinstance(runtime, dict) else {}
    cell = runtime.get(day)
    time_label = str(cell.get("label") or "") if isinstance(cell, dict) else ""
    totals = f"commits {commit_count}  ·  tokens {format_activity_tokens(token_count)}"
    if time_label:
        totals += f"  ·  time {time_label}"
    if commit_count > 0 or token_count > 0 or time_label:
        lines.append((totals, "#c0e1d6", False))
    else:
        lines.append(("no activity recorded", "#7d9aab", False))
    for star in star_day_details(activity, day):
        if star["added"]:
            lines.append((f"★ {star['repo']}  +" + ", +".join(star["added"]), "#f6cf53", False))
        if star["removed"]:
            lines.append((f"✖ {star['repo']}  -" + ", -".join(star["removed"]), "#ff6b6b", False))
    rows = harness_day_breakdown(activity, day)
    if rows:
        lines.append(("HARNESS   TIME      TOKENS   COMMITS", "#7d9aab", True))
        for row in rows:
            commits = f"~{row['commits']}" if row["commits"] is not None else "—"
            label = row["label"] or "0s"
            lines.append((f"{row['kind'].upper():<8} {label:>8}  {format_activity_tokens(row['tokens']):>7}  {commits:>7}", row["color"], False))
    print(lines)
    return lines


DAY_POPUP_ALPHA = 0.5


def hide_day_popup(canvas):
    """Destroy the day detail popup when it exists.

    Parameters: canvas - dashboard canvas holding the popup reference.
    Returns: None.
    """
    print(f"canvas={canvas}")
    popup = getattr(canvas, "_afk_day_popup", None)
    if popup is not None:
        try:
            popup.destroy()
        except (TclError, RuntimeError, AttributeError, TypeError):
            pass
    try:
        canvas._afk_day_popup = None
        canvas._afk_popup_day = None
    except AttributeError:
        pass
    print(None)


def position_day_popup(popup, canvas, cell):
    """Place a day popup above its cell, clamped to the screen edges.

    Parameters: popup - popup Toplevel; canvas - dashboard canvas; cell - (x0, y0, x1, y1, day) box in canvas coordinates.
    Returns: None.
    """
    print(f"popup={popup} canvas={canvas} cell={cell}")
    x0, y0, x1, y1, _day = cell
    width = popup.winfo_reqwidth()
    height = popup.winfo_reqheight()
    try:
        screen_width = canvas.winfo_screenwidth()
        screen_height = canvas.winfo_screenheight()
        root_x = canvas.winfo_rootx()
        root_y = canvas.winfo_rooty()
    except (TclError, RuntimeError, AttributeError, TypeError):
        screen_width, screen_height, root_x, root_y = 1920, 1080, 0, 0
    left = root_x + (x0 + x1) / 2 - width / 2
    top = root_y + y0 - height - 8
    if top < 4:
        top = root_y + y1 + 8
    left = max(4, min(left, screen_width - width - 4))
    top = max(4, min(top, screen_height - height - 4))
    popup.geometry(f"{int(width)}x{int(height)}+{int(left)}+{int(top)}")
    print(None)


def show_day_popup(window, canvas, activity, cell):
    """Show the instant semi-transparent detail popup for one day cell.

    Parameters: window - parent dashboard Tk; canvas - dashboard canvas; activity - published daily activity document; cell - (x0, y0, x1, y1, day) box.
    Returns: the popup Toplevel.
    """
    print(f"window={window} canvas={canvas} activity={activity} cell={cell}")
    hide_day_popup(canvas)
    day = cell[4]
    bg = canvas.__dict__.get("_afk_bg", DASHBOARD_BG)
    popup = tk.Toplevel(window)
    popup.overrideredirect(True)
    popup.attributes("-topmost", True)
    popup.attributes("-alpha", DAY_POPUP_ALPHA)
    popup.configure(bg=bg)
    inner = tk.Canvas(popup, bg=bg, highlightthickness=0)
    inner.pack(fill="both", expand=True)
    lines = day_detail_lines(activity, day)
    size, line_height, pad = 11, 19, 10
    width = max(int(measure_card_text(inner, text, size, bold)) for text, _color, bold in lines) + 2 * pad
    height = len(lines) * line_height + 2 * pad
    inner.configure(width=width, height=height)
    inner.create_rectangle(1, 1, width - 1, height - 1, outline="#344d63", width=2)
    for index, (text, color, bold) in enumerate(lines):
        inner.create_text(pad, pad + index * line_height, anchor="nw", text=text,
                          fill=color, font=("Sans", size, "bold" if bold else "normal"))
    canvas._afk_day_popup = popup
    canvas._afk_popup_day = day
    popup.update_idletasks()
    position_day_popup(popup, canvas, cell)
    popup.lift()
    print(popup)
    return popup


def make_day_motion_handler(window, canvas):
    """Create the instant hover handler that shows day popups over daily cells.

    Parameters: window - parent dashboard Tk; canvas - dashboard canvas.
    Returns: event handler for <Motion> that shows or hides the day popup.
    """
    print(f"window={window} canvas={canvas}")
    def on_day_motion(event):
        """Show the popup for the hovered day cell, or hide it when none is hovered.

        Parameters: event - Tk motion event carrying x and y.
        Returns: None.
        """
        print(f"event={event}")
        cell = day_cell_at(getattr(canvas, "_afk_day_cells", None), event.x, event.y)
        day = cell[4] if cell is not None else None
        if day == getattr(canvas, "_afk_popup_day", None):
            print(None)
            return
        hide_day_popup(canvas)
        if cell is not None:
            show_day_popup(window, canvas, getattr(canvas, "_afk_activity", None) or {}, cell)
        print(None)
    print(on_day_motion)
    return on_day_motion


def reanchor_day_popup(window, canvas):
    """Move an open day popup to its cell's current position after a redraw.

    Parameters: window - parent dashboard Tk; canvas - dashboard canvas.
    Returns: None when no popup is open.
    """
    print(f"window={window} canvas={canvas}")
    popup = getattr(canvas, "_afk_day_popup", None)
    day = getattr(canvas, "_afk_popup_day", None)
    result = None
    if popup is not None and day:
        cell = next((box for box in (getattr(canvas, "_afk_day_cells", None) or []) if box[4] == day), None)
        if cell is None:
            hide_day_popup(canvas)
        else:
            position_day_popup(popup, canvas, cell)
            result = popup
    print(result)
    return result


def draw_music_note(canvas, x, y, scale):
    """Draw a scalable beamed music note without depending on a font glyph.

    Parameters: canvas - Tk drawing surface; x - left edge; y - top edge; scale - display scale.
    Returns: None.
    """
    print(f"canvas={canvas} x={x} y={y} scale={scale}")
    color = "#f4f8ff"
    canvas.create_oval(x, y + 22 * scale, x + 11 * scale, y + 29 * scale, fill=color, outline="", tags="spotify-note")
    canvas.create_oval(x + 18 * scale, y + 18 * scale, x + 29 * scale, y + 25 * scale, fill=color, outline="", tags="spotify-note")
    canvas.create_line(x + 10 * scale, y + 25 * scale, x + 10 * scale, y + 4 * scale, fill=color, width=max(1, 3 * scale), tags="spotify-note")
    canvas.create_line(x + 28 * scale, y + 21 * scale, x + 28 * scale, y, fill=color, width=max(1, 3 * scale), tags="spotify-note")
    canvas.create_polygon(x + 9 * scale, y + 4 * scale, x + 30 * scale, y, x + 30 * scale, y + 6 * scale, x + 9 * scale, y + 10 * scale, fill=color, outline="", tags="spotify-note")
    print(None)


def workspace_number(row):
    """Read a valid workspace number or the sentinel for an unassigned card.

    Parameters: row - published agent session.
    Returns: positive workspace number or zero.
    """
    print(f"row={row}")
    workspace = row.get("workspace")
    result = workspace if isinstance(workspace, int) and not isinstance(workspace, bool) and workspace > 0 else 0
    print(result)
    return result


def task_category_badge(row):
    """Resolve the top-right card badge from the published task category.

    Uses the same category data as the bottom taskbar logo tint: the row's
    category name and its category_color, falling back to the shared
    TASK_COLORS palette when the published color is missing or invalid. The
    badge text is the category in ALL CAPS.

    Parameters: row - published agent session row.
    Returns: (badge text, #rrggbb color) pair; empty text when uncategorized.
    """
    print(f"row={row}")
    category = str(row.get("category") or "").strip().lower()
    color = str(row.get("category_color") or "").strip()
    if category not in TASK_COLORS:
        result = ("", "")
    else:
        resolved = color if re.fullmatch(r"[0-9a-fA-F]{6}", color) else TASK_COLORS[category]
        result = (category.upper(), f"#{resolved}")
    print(result)
    return result


def card_at(regions, x, y):
    """Find the agent card whose box contains a click point.

    Parameters: regions - list of (x0, y0, x1, y1, row) card boxes; x - click x; y - click y.
    Returns: the published row of the hit card, or None.
    """
    print(f"regions={regions} x={x} y={y}")
    result = None
    for x0, y0, x1, y1, row in regions:
        if x0 <= x <= x1 and y0 <= y <= y1:
            result = row
            break
    print(result)
    return result


def focus_agent_argv(row):
    """Build the command that focuses one agent's window, like a taskbar tile click.

    Parameters: row - published agent session row.
    Returns: argv list for acc-window-select --note-id, or None when the row has no note id.
    """
    print(f"row={row}")
    note_id = str(row.get("note_id") or "").strip() if isinstance(row, dict) else ""
    if note_id:
        selector = shutil.which("acc-window-select") or str(Path.home() / ".local" / "bin" / "acc-window-select")
        result = [selector, "--note-id", note_id]
    else:
        result = None
    print(result)
    return result


QUESTION_HEADING = "AWAITING ANSWERS"
CARD_HEIGHT = 155
CARD_GAP = 20
SECTION_HEADING_HEIGHT = 24


def dashboard_sections(rows):
    """Group workspace-sorted cards so questions precede work and quota waits.

    Parameters: rows - visible session rows with optional countdowns.
    Returns: ordered nonempty sections with their headings.
    """
    print(f"rows=<redacted> count={len(rows)}")
    cards = sorted(
        ((workspace_number(row), row, wait) for row, wait in rows),
        key=lambda card: (card[0] == 0, card[0]),
    )
    questions, running, waiting = [], [], []
    for card in cards:
        workspace, row, wait_seconds = card
        if awaiting_answer(row):
            questions.append(card)
        elif wait_seconds is not None or row.get("model_at_capacity") is True:
            waiting.append(card)
        else:
            running.append(card)
    sections = [(label, group) for label, group in (
        (QUESTION_HEADING, questions), ("RUNNING AGENTS" if questions else "", running), ("", waiting)
    ) if group]
    print([(label, len(group)) for label, group in sections])
    return sections


def dashboard_grid(width, height, scale, sections, header_height, footer_height):
    """Fit the question group and at least one full row of cycling cards.

    Parameters: width - viewport width; height - viewport height; scale - preferred zoom;
        sections - ordered card groups; header_height - unscaled usage area; footer_height - unscaled activity area.
    Returns: fitted scale and maximum number of columns.
    """
    print(f"width={width} height={height} scale={scale} sections=<redacted> "
          f"header_height={header_height} footer_height={footer_height}")
    margin = int(48 * scale)
    max_columns = min(5, max([1, *(len(group) for _, group in sections)]),
                      max(1, int((width - 2 * margin) // (300 * scale))))
    if sections and sections[0][0] == QUESTION_HEADING:
        question_rows = math.ceil(len(sections[0][1]) / max_columns)
        # Each card row includes its gap. Reserve both headings and the
        # section break when other sessions need room below the questions.
        stride = CARD_HEIGHT + CARD_GAP
        required = header_height + footer_height + SECTION_HEADING_HEIGHT + question_rows * stride
        if len(sections) > 1:
            required += (len(sections) - 1) * CARD_GAP + SECTION_HEADING_HEIGHT + stride
        scale = min(scale, height / required)
    result = scale, max_columns
    print(result)
    return result


def draw_dashboard(canvas, snapshot, viewport=None):
    """Draw active cards above waiting cards, ordered by workspace within each group.

    Parameters: canvas - Tk drawing surface; snapshot - published agent status document; viewport - target pixel dimensions when supplied by the window.
    Returns: list of (x0, y0, x1, y1, row) hit boxes for the drawn agent cards.
    """
    print(f"canvas={canvas} snapshot=<redacted> viewport={viewport}")
    canvas.delete("all")
    if "_afk_frame_images" in canvas.__dict__:
        canvas._afk_frame_images.clear()
    bg = canvas.__dict__.get("_afk_bg", DASHBOARD_BG)
    width, height = viewport or (max(canvas.winfo_width(), 1), max(canvas.winfo_height(), 1))
    now = datetime.now(timezone.utc)
    rows = dashboard_entries(snapshot, now)
    scale = max(0.1, min(2.0, max(1.0, width / 1600), width / 800, height / 600))
    codex_status = snapshot.get("codex_status", {})
    status_clis = codex_status.get("clis", {}) if isinstance(codex_status, dict) else {}
    codex = status_clis.get("codex", {}) if isinstance(status_clis, dict) else {}
    accounts = codex.get("instances", []) if isinstance(codex, dict) else []
    declared = snapshot.get("codex_instance_count", 1)
    instance_count = max(declared if isinstance(declared, int) and not isinstance(declared, bool) else 1, len(accounts) if isinstance(accounts, list) else 0)
    active_instances = {
        str(row["codex_instance"])
        for row, _ in rows
        if str(row.get("kind") or "").lower() == "codex"
        and run_phase_is_active(row.get("phase"))
        and row.get("codex_instance")
    }
    restricted_codex_tags = {str(instance) for instance in codex_weekly_restrictions(codex_status)}
    limit_lines = codex_limit_lines(codex_status, instance_count, active_instances)
    vibe_active = any(
        str(row.get("kind") or "").lower() == "vibe" and run_phase_is_active(row.get("phase"))
        for row, _ in rows
    )
    antigravity_active = any(
        str(row.get("kind") or "").lower() == "antigravity" and run_phase_is_active(row.get("phase"))
        for row, _ in rows
    )
    quota_now = time.time()
    other_limit_lines = [
        vibe_limit_line(codex_status, quota_now, vibe_active),
        antigravity_limit_line(codex_status, quota_now, antigravity_active),
    ]
    other_limit_lines = [line for line in other_limit_lines if line is not None]
    limit_lines.extend(other_limit_lines)
    row_stride = 26
    limit_rows = sum(max(1, (len(windows) + 1) // 2) for _, _, windows in limit_lines)
    activity = snapshot.get("daily_activity") or {}
    daily = activity.get("daily") if isinstance(activity, dict) else None
    runtime = daily.get("runtime") if isinstance(daily, dict) else None
    footer_height = 300 if isinstance(runtime, dict) and runtime else 230
    sections = dashboard_sections(rows)
    header_height = 162 + row_stride * limit_rows
    scale, max_columns = dashboard_grid(width, height, scale, sections, header_height, footer_height)
    palette = {"RUNNING": "#42e68b", "DONE": "#58d9aa", "WAITING": "#f5c451", "STOPPED": "#ff7185", "ERROR": "#ff7185", "DRAFT": "#a78bfa"}
    canvas.create_rectangle(0, 0, width, 7, fill="#5ee5af", outline="")
    title = snapshot.get("spotify_title")
    heading = str(title) if title else "No song playing"
    heading_x = 90 * scale if title else 48 * scale
    if title:
        draw_music_note(canvas, 48 * scale, 31 * scale, scale)
    canvas.create_text(heading_x, 26 * scale, anchor="nw", text=fit_card_text(canvas, heading, width - heading_x - 352 * scale, int(28 * scale), True), fill="#f4f8ff", font=("Sans", int(28 * scale), "bold"))
    canvas.create_text(width - 48 * scale, 24 * scale, anchor="ne", text=datetime.now().astimezone().strftime("%H:%M:%S"), fill="#f4f8ff", font=("Sans", int(30 * scale), "bold"))
    canvas.create_line(48 * scale, 80 * scale, width - 48 * scale, 80 * scale, fill="#2b4053", width=2)
    if not rows:
        canvas.create_text(width // 2, height // 2, text="No agents to display", fill="#95a8bd", font=("Sans", 24))
    rate_top = 97 * scale
    rate_bottom = (134 + row_stride * limit_rows) * scale
    canvas.create_rectangle(48 * scale, rate_top, width - 48 * scale, rate_bottom, fill="#101f2d", outline="#294455", width=2)
    canvas.create_rectangle(48 * scale, rate_top, 53 * scale, rate_bottom, fill="#5ee5af", outline="")
    canvas.create_text(68 * scale, (107) * scale, anchor="nw", text="AGENT USAGE  /  CODEX OBSERVED RATE" if other_limit_lines else "CODEX USAGE  /  OBSERVED RATE", fill="#7d9aab", font=("Sans", int(10 * scale), "bold"))
    limit_row = 0
    detail_start = 200 * scale
    detail_width = max(1, (width - 48 * scale - detail_start - 16 * scale) / 2)
    for account, account_color, windows in limit_lines:
        y = (128 + row_stride * limit_row) * scale
        canvas.create_text(68 * scale, y, anchor="nw", text=account, fill=account_color, font=("Sans", int(11 * scale), "bold"))
        for index, (summary, detail, line_color) in enumerate(windows):
            x = detail_start + (index % 2) * (detail_width + 16 * scale)
            window_y = y + (index // 2) * row_stride * scale
            summary_size = int(11 * scale)
            detail_size = int(10 * scale)
            rate_gap = 8 * scale
            fitted_detail = fit_card_text(canvas, detail, detail_width, detail_size) if detail is not None else None
            rate_reserve = measure_card_text(canvas, fitted_detail, detail_size) + rate_gap if fitted_detail else 0
            fitted_summary = fit_card_text(canvas, summary, max(1, detail_width - rate_reserve), summary_size, True)
            canvas.create_text(x, window_y, anchor="nw", text=fitted_summary, fill="#c0e1d6", font=("Sans", summary_size, "bold"), width=detail_width)
            if fitted_detail is not None:
                rate_x = x + measure_card_text(canvas, fitted_summary, summary_size, True) + rate_gap
                rate_room = max(1, x + detail_width - rate_x)
                canvas.create_text(rate_x, window_y, anchor="nw", text=fit_card_text(canvas, fitted_detail, rate_room, detail_size), fill=line_color, font=("Sans", detail_size), width=rate_room)
        limit_row += max(1, (len(windows) + 1) // 2)
    gap, margin, top = int(CARD_GAP * scale), int(48 * scale), int(header_height * scale)
    card_height = int(CARD_HEIGHT * scale)
    header_background = canvas.create_rectangle(0, 0, width, top, fill=bg, outline="")
    canvas.tag_lower(header_background)
    footer_top = max(0, height - footer_height * scale)
    card_stride = card_height + gap
    heading_height = SECTION_HEADING_HEIGHT * scale
    cards_bottom = top
    for columns in range(1, max_columns + 1):
        section_tops = []
        cards_bottom = top
        for label, group in sections:
            section_tops.append(cards_bottom)
            cards_bottom += (heading_height if label else 0) + math.ceil(len(group) / columns) * card_stride + gap
        cards_bottom -= 2 * gap if sections else 0
        if cards_bottom <= footer_top:
            break
    card_width = min((width - margin * 2 - gap * (columns - 1)) / columns, 900 * scale)
    badge_size = int(11 * scale)
    frame_time = time.monotonic()
    question_color = "#ffc456" if int(frame_time) % 2 == 0 else "#b88132"
    pin_questions = len(sections) > 1 and sections[0][0] == QUESTION_HEADING
    if pin_questions:
        canvas.create_rectangle(0, top, width, section_tops[1], fill=bg, outline="")
    scroll_top = section_tops[1] if pin_questions else top
    visible_height = max(1, footer_top - scroll_top)
    overflow = max(0, cards_bottom - footer_top)
    # Page by whole card rows so no card is ever sliced at the viewport edges.
    page_offset = 0
    if overflow:
        step = card_stride * max(1, int(visible_height // (2 * card_stride)))
        pages = math.ceil(overflow / step) + 1
        page_offset = min(overflow, (int(frame_time // 8) % pages) * step)
    layout = []
    regions = []
    for (label, group), group_top in zip(sections, section_tops):
        for index, card in enumerate(group):
            layout.append((card, label, index, group_top))
    for ((_workspace, row, wait_seconds), label, index, group_top) in layout:
        asking = label == QUESTION_HEADING
        queued = wait_seconds is not None
        model_at_capacity = row.get("model_at_capacity") is True
        scrolled = overflow and not (pin_questions and asking)
        shift = page_offset if scrolled else 0
        head_y = group_top - shift
        y = head_y + (heading_height if label else 0) + (index // columns) * card_stride
        if scrolled and (y < scroll_top or y + card_height > footer_top):
            continue
        if index == 0 and label and (not scrolled or scroll_top <= head_y < footer_top):
            canvas.create_text(margin, head_y, anchor="nw", text=label,
                               fill="#ffc456" if asking else "#95a8bd",
                               font=("Sans", badge_size, "bold"))
        x = margin + (index % columns) * (card_width + gap)
        regions.append((x, y, x + card_width, y + card_height, row))
        badge, badge_color = task_category_badge(row)
        badge_width = measure_card_text(canvas, badge, badge_size, True) if badge else 0
        phase = str(row.get("phase") or "UNKNOWN").upper()
        color = question_color if asking else "#f5c451" if queued else palette.get(phase, "#8ca3bb")
        if model_at_capacity:
            color = palette["ERROR"]
        kind = str(row.get("kind") or "agent").upper()
        title = str(row.get("title") or "").strip()
        if not title or title == str(row.get("tmux_name") or row.get("key") or ""):
            title = f"{kind.title()} session"
        max_title = max(12, min(38, int((card_width - 40 * scale) / (14 * scale))))
        title = clip_card_text(title, max_title)
        project = str(row.get("project_path") or row.get("worktree") or "No project")
        project = clip_card_text(Path(project).name or project, max_title + 5)
        if queued:
            hours, remainder = divmod(wait_seconds, 3600)
            minutes, seconds = divmod(remainder, 60)
            duration = f"-{hours}:{minutes:02d}:{seconds:02d}" if hours else f"-{minutes}:{seconds:02d}"
        elif type(row.get("paused_elapsed_seconds")) is int:
            duration = format_run_timer(row["paused_elapsed_seconds"])
        else:
            duration = elapsed_run_time(row.get("run_started_at"), now)
        model = str(row.get("model") or "")
        branch = str(row.get("branch") or "")
        progress_label, fraction, eta = session_progress(row)
        canvas.create_rectangle(x + 4 * scale, y + 5 * scale, x + card_width + 4 * scale, y + card_height + 5 * scale, fill="#071019", outline="")
        canvas.create_rectangle(x, y, x + card_width, y + card_height, fill="#142235", outline="#344d63", width=2)
        blocks = workflow_segments(row.get("workflow"), card_width)
        field_colors = {"#5ca8ff": "#1b344e", "#ae81ff": "#322b4a", "#37d3be": "#173d3c", "#eeab57": "#443524", "#ffc64f": "#453b27", "#484d59": "#242c39", "#303440": "#192534"}
        if blocks:
            for start, end, block_color in blocks:
                canvas.create_rectangle(x + start, y, x + end, y + card_height, fill=field_colors.get(block_color, "#192534"), outline="", tags="progress-field")
                canvas.create_rectangle(x + start, y + card_height - 9 * scale, x + end, y + card_height, fill=block_color, outline="")
        else:
            canvas.create_rectangle(x, y + card_height - 9 * scale, x + card_width, y + card_height, fill="#303440", outline="")
            if fraction is not None and fraction > 0:
                canvas.create_rectangle(x, y, x + card_width * fraction, y + card_height, fill="#453b27", outline="", tags="progress-field")
                canvas.create_rectangle(x, y + card_height - 9 * scale, x + card_width * fraction, y + card_height, fill="#ffc64f", outline="")
        canvas.create_rectangle(x, y, x + card_width, y + card_height, fill="", outline="#344d63", width=2)
        canvas.create_rectangle(x, y, x + card_width, y + 6, fill=color, outline=color)
        icon = provider_icon(canvas, row.get("kind"), scale)
        if icon is not None:
            canvas.create_image(x + 30 * scale, y + 24 * scale, image=icon, anchor="center")
        title_inset = (50 if icon is not None else 20) * scale
        title_width = max(1, card_width - title_inset - 28 * scale - badge_width)
        title_size = int(16 * scale)
        canvas.create_text(x + title_inset, y + 12 * scale, anchor="nw",
                           text=fit_card_text(canvas, title, title_width, title_size, True),
                           fill="#f2f7ff", font=("Sans", title_size, "bold"), width=title_width)
        if badge:
            canvas.create_text(x + card_width - 20 * scale, y + 12 * scale, anchor="ne",
                               text=badge, fill=badge_color, font=("Sans", badge_size, "bold"))
        status_size = int(12 * scale)
        status_width = card_width - 40 * scale
        if model_at_capacity:
            notice = "! Model at capacity"
            if duration:
                status_width -= measure_card_text(canvas, duration, status_size, True) + 10 * scale
            canvas.create_text(x + 20 * scale, y + 39 * scale, anchor="nw",
                               text=fit_card_text(canvas, notice, status_width, status_size, True),
                               fill=color, font=("Sans", status_size, "bold"), width=status_width)
        if duration:
            timer_x = x + card_width - 20 * scale if model_at_capacity else x + 20 * scale
            canvas.create_text(timer_x, y + 39 * scale, anchor="ne" if model_at_capacity else "nw",
                               text=fit_card_text(canvas, duration, card_width - 40 * scale, status_size, True),
                               fill=color, font=("Sans", status_size, "bold"), width=card_width - 40 * scale)
        left_width = card_width * 0.52 - 20 * scale
        detail_width = card_width * 0.43 - 20 * scale
        if card_width < 450 * scale:
            phase_label, separator, count_label = progress_label.partition("  ·  ")
            phase_label = clip_card_text(phase_label, max(8, int(detail_width / (7 * scale))))
            progress_label = phase_label + (" · " + count_label if separator else "")
        canvas.create_text(x + 20 * scale, y + 65 * scale, anchor="nw", text=fit_card_text(canvas, project, left_width, int(11 * scale)), fill="#d5e2f0", font=("Sans", int(11 * scale)), width=left_width)
        account_id = row.get("codex_instance")
        tag = (codex_instance_tag(account_id, instance_count)
               if kind == "CODEX" and str(account_id) not in restricted_codex_tags else None)
        if tag:
            canvas.create_text(x + 20 * scale, y + 90 * scale, anchor="nw", text=tag[0], fill=tag[1], font=("Sans", int(11 * scale), "bold"), width=40 * scale)
            model_x, model_width = x + 60 * scale, max(1, left_width - 40 * scale)
            model_text = "  •  ".join(part for part in (model, branch) if part)
        else:
            model_x, model_width = x + 20 * scale, left_width
            model_text = "  •  ".join(part for part in (kind, model, branch) if part)
        effort = str(row.get("reasoning_effort") or "").strip().lower()
        effort_colors = {"minimal": "#70e7a4", "low": "#42e68b", "medium": "#b5dd59", "high": "#ffc64f", "xhigh": "#ff9860", "max": "#f37cbd", "ultra": "#c39bff"}
        if effort in effort_colors:
            model_text = "  •  ".join(part for part in (("" if tag else kind), model) if part)
            effort_label = effort.upper()
            effort_width = measure_card_text(canvas, effort_label, int(10 * scale), True)
            gap_width = 8 * scale
            available_model = max(1, model_width - effort_width - gap_width)
            fitted_model = fit_card_text(canvas, model_text, available_model, int(11 * scale))
            measured_model = measure_card_text(canvas, fitted_model, int(11 * scale))
            canvas.create_text(model_x, y + 90 * scale, anchor="nw", text=fitted_model, fill="#95a8bd", font=("Sans", int(11 * scale)), width=available_model)
            effort_x = model_x + min(measured_model, available_model) + gap_width
            canvas.create_text(effort_x, y + 90 * scale, anchor="nw", text=effort_label, fill=effort_colors[effort], font=("Sans", int(10 * scale), "bold"))
            branch_x = effort_x + effort_width + gap_width
            branch_width = max(0, model_x + model_width - branch_x)
            if branch and branch_width > 10 * scale:
                branch_text = fit_card_text(canvas, "• " + branch, branch_width, int(11 * scale))
                canvas.create_text(branch_x, y + 90 * scale, anchor="nw", text=branch_text, fill="#95a8bd", font=("Sans", int(11 * scale)), width=branch_width)
        else:
            canvas.create_text(model_x, y + 90 * scale, anchor="nw", text=fit_card_text(canvas, model_text, model_width, int(11 * scale)), fill="#95a8bd", font=("Sans", int(11 * scale)), width=model_width)
        canvas.create_text(x + card_width - 20 * scale, y + 65 * scale, anchor="ne", text=fit_card_text(canvas, progress_label, detail_width, int(10 * scale), True), fill="#e1e8ec", font=("Sans", int(10 * scale), "bold"), width=detail_width, justify="right")
        if not queued:
            canvas.create_text(x + card_width - 20 * scale, y + 95 * scale, anchor="ne", text=fit_card_text(canvas, eta, detail_width, int(11 * scale)), fill="#c1d2df", font=("Sans", int(11 * scale)), width=detail_width, justify="right")
        context = row.get("session_context")
        if isinstance(context, dict) and isinstance(context.get("text"), str) and context["text"].strip():
            is_goal = context.get("kind") == "goal"
            context_text = clip_card_text(compact_context_images(context["text"]), max(20, int((card_width - 40 * scale) / (7 * scale))))
            canvas.create_text(x + 20 * scale, y + 121 * scale, anchor="nw", text=fit_card_text(canvas, context_text, card_width - 40 * scale, int(10 * scale)), fill="#c59af4" if is_goal else "#a9bac8", font=("Sans", int(10 * scale)), width=card_width - 40 * scale)
    canvas.create_rectangle(0, footer_top, width, height, fill=bg, outline="")
    draw_daily_activity(canvas, activity, footer_top, width, scale, presence=snapshot.get("presence"))
    canvas.configure(scrollregion=(0, 0, width, height))
    canvas._afk_card_regions = regions
    print(f"regions=<redacted> count={len(regions)}")
    return regions


def activity_socket(channel="acc-afk-"):
    """Open a local, per-session authenticated datagram receiver.

    Parameters: channel - abstract socket name prefix for activity or toggles.
    Returns: a nonblocking socket, or None when unavailable.
    """
    print(f"channel={channel}")
    runtime = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    identity = runtime
    if channel == "acc-afk-toggle-":
        identity = f"{runtime}\0{Path.home()}\0{os.environ.get('DISPLAY', ':0')}"
    address = "\0" + channel + hashlib.sha256(os.fsencode(identity)).hexdigest()
    receiver = None
    try:
        receiver = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_NONBLOCK)
        receiver.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
        receiver.bind(address)
    except OSError:
        if receiver is not None:
            receiver.close()
        receiver = None
    print(receiver)
    return receiver


def captured_activity(receiver, toggle=False):
    """Consume pending activity signals from the current user.

    Parameters: receiver - optional local datagram socket, toggle - read one hotkey request instead of a batch of input events.
    Returns: the set of authenticated activity kinds received.
    """
    print(f"receiver={receiver} toggle={toggle}")
    result = set()
    if receiver is not None:
        for _ in range(1 if toggle else 256):
            try:
                data, credentials, _, _ = receiver.recvmsg(32, socket.CMSG_SPACE(struct.calcsize("3i")))
            except (BlockingIOError, OSError):
                break
            for level, kind, value in credentials:
                if level == socket.SOL_SOCKET and kind == socket.SCM_CREDENTIALS and len(value) >= struct.calcsize("3i"):
                    _, uid, _ = struct.unpack("3i", value[:struct.calcsize("3i")])
                    accepted = data == b"toggle" if toggle else (
                        data in (b"activity", b"media") or data.startswith(b"media:")
                    )
                    if uid == os.getuid() and accepted:
                        result.add(data)
    print(result)
    return result



class DesktopMediaMonitor:
    """Read XInput raw media key events without grabbing the desktop."""

    def __init__(self, process, media_codes):
        """Retain a raw-event process and the keycodes mapped to media actions.

        Parameters: self - monitor; process - XInput process; media_codes - recognized X keycodes.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} process={process} media_codes={media_codes}")
        self.process = process
        self.media_codes = media_codes
        self.buffer = b""
        self.raw_key = False
        self.event_time = None
        os.set_blocking(process.stdout.fileno(), False)
        print(None)

    def drain(self):
        """Read available raw events and return timestamped media notifications.

        Parameters: self - monitor.
        Returns: set of media notifications.
        """
        print(f"self={self}")
        result = set()
        try:
            for _ in range(4):
                chunk = os.read(self.process.stdout.fileno(), 65536)
                if not chunk:
                    break
                self.buffer += chunk
        except BlockingIOError:
            pass
        except OSError:
            pass
        lines = self.buffer.split(b"\n")
        self.buffer = lines.pop()[-65536:]
        for line in lines:
            if b"EVENT type" in line:
                self.raw_key = b"RawKeyPress" in line or b"RawKeyRelease" in line
                self.event_time = None
            elif self.raw_key:
                time_match = re.search(rb"time:\s*(\d+)", line)
                if time_match:
                    self.event_time = int(time_match.group(1))
                match = re.search(rb"detail:\s*(\d+)", line)
                if match:
                    if int(match.group(1)) in self.media_codes:
                        now = time.monotonic()
                        age = ((int(now * 1000) - self.event_time) & 0xffffffff) / 1000 if self.event_time is not None else 0
                        timestamp = now - age if age <= 5 else now
                        result.add(f"media:{timestamp:.6f}".encode())
                    self.raw_key = False
        print(result)
        return result

    def close(self):
        """Stop the observer process and release its output pipe.

        Parameters: self - monitor.
        Returns: None.
        """
        print(f"self={self}")
        self.process.terminate()
        try:
            self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.process.stdout.close()
        print(None)


def start_desktop_media_monitor():
    """Start an XInput observer when the X11 desktop tools are available.

    Parameters: none.
    Returns: media monitor or None when unavailable.
    """
    print("parameters=none")
    result = None
    try:
        mapping = subprocess.check_output(["xmodmap", "-pke"], text=True, stderr=subprocess.DEVNULL, timeout=2)
        names = ("XF86Audio", "XF86Eject", "XF86Music", "XF86Media")
        codes = {int(match.group(1)) for line in mapping.splitlines()
                 if any(name in line for name in names)
                 for match in [re.match(r"\s*keycode\s+(\d+)\s*=", line)] if match}
        if codes:
            process = subprocess.Popen(["stdbuf", "-oL", "xinput", "test-xi2", "--root", "Virtual core keyboard"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            result = DesktopMediaMonitor(process, codes)
    except (OSError, subprocess.SubprocessError):
        pass
    print(result)
    return result


MUTTER_DISPLAY_CONFIG = "org.gnome.Mutter.DisplayConfig"
MUTTER_DISPLAY_CALL = [
    "busctl", "--user", "--json=short", "call", MUTTER_DISPLAY_CONFIG,
    "/org/gnome/Mutter/DisplayConfig", MUTTER_DISPLAY_CONFIG,
]
X11_WAKE_CHECK_SECONDS = 20


class X11DisplayLayout(NamedTuple):
    """Mutter's current display identities and restorable layout."""

    serial: int
    connected: set
    active: set
    primary: set
    layout_mode: int
    arguments: list
    positions: dict


def read_x11_display_layout():
    """Read the connected monitors and prepare the current layout for temporary reapplication.

    Parameters: none.
    Returns: the available Mutter layout snapshot, or None if it could not be read.
    """
    print("parameters=none")
    result = None
    try:
        reply = subprocess.check_output(
            [*MUTTER_DISPLAY_CALL, "GetCurrentState"], text=True, stderr=subprocess.DEVNULL, timeout=1,
        )
        serial, monitors, logical, properties = json.loads(reply)["data"]
        connected, active, primary = set(), set(), set()
        current_modes, underscanning, positions = {}, {}, {}
        for spec, modes, options in monitors:
            identity = tuple(spec)
            connected.add(identity)
            for mode_id, width, height, *_, flags in modes:
                if flags.get("is-current", {}).get("data", False):
                    current_modes[identity] = (mode_id, width, height)
            underscanning[identity] = options.get("is-underscanning", {}).get("data")

        arguments = [str(len(logical))]
        complete = True
        for x, y, scale, transform, is_primary, specs, _ in logical:
            arguments.extend([str(x), str(y), str(scale), str(transform), str(is_primary).lower(), str(len(specs))])
            for connector, *details in specs:
                identity = (connector, *details)
                if is_primary:
                    primary.add(identity)
                if identity not in current_modes:
                    complete = False
                    continue
                active.add(identity)
                mode_id, width, height = current_modes[identity]
                positions[identity] = (x, y, width, height, scale, transform)
                arguments.extend([connector, mode_id])
                underscan = underscanning.get(identity)
                if underscan is None:
                    arguments.append("0")
                else:
                    arguments.extend(["1", "enable_underscanning", "b", str(underscan).lower()])

        layout_mode = properties.get("layout-mode", {}).get("data", 1)
        if properties.get("supports-changing-layout-mode", {}).get("data", False):
            arguments.extend(["1", "layout-mode", "u", str(layout_mode)])
        else:
            arguments.append("0")
        result = X11DisplayLayout(serial, connected, active, primary, layout_mode, arguments if complete else [], positions)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError) as error:
        print(f"AFK display layout unavailable: {error}", flush=True)
    print(result)
    return result


def same_display_set(saved, current):
    """Limit wake recovery to reconfigurations of the original set of displays.
    Parameters: saved - standby layout; current - latest Mutter layout or None.
    Returns: whether a display change occurred with the same hardware and layout mode.
    """
    print(f"saved={saved} current={current}")
    result = (current is not None and saved.serial != current.serial
              and saved.connected == current.connected and saved.layout_mode == current.layout_mode)
    print(result)
    return result


def matching_desktop(saved, current):
    """Require the original physical displays and coordinate system before moving windows.
    Parameters: saved - standby layout; current - latest Mutter layout or None.
    Returns: whether the original desktop is available.
    """
    print(f"saved={saved} current={current}")
    result = (same_display_set(saved, current) and bool(current.arguments)
              and saved.primary == current.primary and saved.positions == current.positions)
    print(result)
    return result


def exchange_window_positions(snapshot):
    """Use system GI independently of the Tk interpreter, without blocking standby on failure.
    Parameters: snapshot - empty string to capture, otherwise the saved JSON for restoration.
    Returns: helper output, or an empty string on failure.
    """
    print(f"snapshot={snapshot}")
    try:
        reply = subprocess.run(
            ["/usr/bin/python3", "-I", str(Path(__file__).with_name("afk_windows.py"))],
            input=snapshot, text=True, capture_output=True, timeout=2, check=True,
        )
        result = reply.stdout
    except (OSError, subprocess.SubprocessError) as error:
        print(f"AFK window recovery unavailable: {error}")
        result = ""
    print(result)
    return result


def primary_needs_restore(saved, current):
    """Allow recovery only for a changed layout that left a known primary inactive.

    Parameters: saved - layout captured before standby; current - latest layout reported after wake.
    Returns: whether the old layout can be reapplied without disabling a newly active display.
    """
    print(f"saved={saved} current={current}")
    result = (
        same_display_set(saved, current)
        and current.active <= saved.active
        and not saved.primary <= current.active
    )
    print(result)
    return result


def restore_x11_display_layout(saved, current):
    """Temporarily reapply the pre-standby layout using the latest configuration serial.

    Parameters: saved - layout captured before standby; current - latest layout reported after wake.
    Returns: whether Mutter accepted the temporary configuration.
    """
    print(f"saved={saved} current={current}")
    try:
        subprocess.run(
            [*MUTTER_DISPLAY_CALL, "ApplyMonitorsConfig", "uua(iiduba(ssa{sv}))a{sv}",
             str(current.serial), "1", *saved.arguments],
            capture_output=True, text=True, timeout=2, check=True,
        )
        print("AFK wake restored the pre-standby display layout", flush=True)
        result = True
    except (OSError, subprocess.SubprocessError) as error:
        detail = getattr(error, "stderr", None) or str(error)
        print(f"AFK wake could not restore the display layout: {detail.strip()}", flush=True)
        result = False
    print(result)
    return result


def set_x11_display_power(awake):
    """Request the X server's DPMS off or on state for the displays.

    Parameters: awake - True to wake the displays, False to let them enter standby.
    Returns: whether the X server accepted the request.
    """
    print(f"awake={awake}")
    try:
        subprocess.run(
            ["xset", "dpms", "force", "on" if awake else "off"],
            capture_output=True, timeout=2, check=True,
        )
        result = True
    except (OSError, subprocess.SubprocessError) as error:
        print(f"AFK display power request failed: {error}")
        result = False
    print(f"AFK X11 display power request awake={awake} accepted={result}", flush=True)
    print(result)
    return result


def dashboard_has_focus(window):
    """Distinguish a temporary shortcut grab from a genuine X11 focus change.

    Parameters: window - Tk dashboard root receiving FocusOut.
    Returns: True if X11 still focuses a window owned by this Tk application.
    """
    print(f"window={window}")
    result = False
    if hasattr(window, "winfo_pathname"):
        try:
            # Tk reports NotifyNormal even for a keyboard grab. X11 keeps the
            # original focus, usually on Tk's wrapper rather than winfo_id().
            focused = subprocess.check_output(
                ["xdotool", "getwindowfocus", "-f"], stderr=subprocess.DEVNULL, timeout=0.1,
            )
            window.winfo_pathname(int(focused))
            result = True
        except (OSError, ValueError, subprocess.SubprocessError, TclError):
            pass
    print(result)
    return result


def watch(manual=False):
    """Show the agent status dashboard and manage X11 monitor standby on separate timers.

    Parameters: manual - True to open immediately and keep the window until the user clicks outside it.
    Returns: None when the standalone window closes or the watcher stops.
    """
    print(f"manual={manual}")
    manage_power = not manual and os.environ.get("XDG_SESSION_TYPE") == "x11"
    # None allows a request this idle period, False records a failed request.
    power_saved = None
    standby_layout = None
    window_snapshot = ""
    restored_serial = None
    wake_deadline = None
    previous_serial = None
    attempted_serial = None
    window = tk.Tk()
    window.withdraw()
    window.overrideredirect(True)
    window.attributes("-topmost", True)
    canvas = tk.Canvas(window, bg=dashboard_bg(manual), highlightthickness=0)
    if isinstance(canvas, TkCanvas):
        enable_smooth_text(canvas)
    canvas.pack(fill="both", expand=True)
    geometry = None
    visible = False
    closed = False
    state = Path(os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR", Path.home() / ".local/state/codex-agent-tracker"))
    status_path = state / "agent_status_snapshot.json"
    status_root = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))

    requested = manual
    canvas._afk_bg = dashboard_bg(requested)
    hotkey = None

    def close_window():
        """Dismiss the visible frame, keeping the watcher and its canvas alive.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal closed, visible, requested, last_captured
        if visible and not closed:
            requested = False
            visible = False
            hide_day_popup(canvas)
            if manual:
                closed = True
                window.destroy()
            else:
                window.withdraw()
                last_captured = time.monotonic()
        print(None)

    def on_card_click(event):
        """Focus the agent whose card was clicked, like a taskbar tile click.

        Parameters: event - Tk button event carrying x and y.
        Returns: None.
        """
        print(f"event={event}")
        regions = getattr(canvas, "_afk_card_regions", None) or []
        row = card_at(regions, event.x, event.y)
        argv = focus_agent_argv(row) if row is not None else None
        if argv is not None:
            subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            close_window()
        print(None)

    canvas.bind("<Button-1>", on_card_click)
    canvas.bind("<Motion>", make_day_motion_handler(window, canvas))
    canvas.bind("<Leave>", lambda _event: hide_day_popup(canvas))
    if not manual and isinstance(canvas, TkCanvas) and hasattr(window, "createfilehandler"):
        hotkey = activity_socket("acc-afk-toggle-")
    if manual or hotkey is not None:
        window.bind("<FocusOut>", lambda _event: (
            close_window() if requested and not dashboard_has_focus(window) else None
        ))
    receiver = None if manual else activity_socket()
    media_monitor = None if manual else start_desktop_media_monitor()
    last_captured = None
    previous_idle = None
    idle_offset = 0
    media_pending = None
    pending_reset = None

    def load_dashboard(status):
        """Read monitor and dashboard sources without accessing Tk.

        Parameters: status - published agent status document.
        Returns: monitor geometry and joined dashboard snapshot.
        """
        print(f"status={status}")
        monitor = primary_geometry()
        entries = status.get("entries")
        tmux_names = {
            str(row["tmux_name"])
            for row in (entries if isinstance(entries, list) else ())
            if isinstance(row, dict) and row.get("tmux_name")
        }
        models, efforts = read_session_metadata(state / "sessions/registry.json", tmux_names)
        bar = read_snapshot(state / "model_status_bar.json")
        snapshot = workspace_snapshot(status, bar, models, efforts)
        snapshot["codex_status"] = read_snapshot(status_root / "agentic-cli-status/status.json")
        snapshot["daily_activity"] = read_snapshot(state / "daily_activity.json")
        snapshot["presence"] = activity_presence_line(state, status, bar, snapshot["daily_activity"], time.time())
        snapshot["spotify_title"] = spotify_playback_title(force=not visible and hotkey is None)
        result = monitor, snapshot
        print(result)
        return result

    def prepare_dashboard(monitor, snapshot):
        """Draw a complete frame at the target monitor size without mapping it.

        Parameters: monitor - primary display geometry, snapshot - joined dashboard data.
        Returns: None.
        """
        print(f"monitor={monitor} snapshot={snapshot}")
        nonlocal geometry
        if monitor is None and isinstance(canvas, TkCanvas):
            monitor = f"{window.winfo_screenwidth()}x{window.winfo_screenheight()}+0+0"
        desired_geometry, viewport = inset_geometry(monitor)
        if desired_geometry and desired_geometry != geometry:
            window.geometry(desired_geometry)
            geometry = desired_geometry

        draw_dashboard(canvas, snapshot, viewport)
        canvas._afk_activity = snapshot.get("daily_activity") or {}
        reanchor_day_popup(window, canvas)
        print(None)

    def finish_refresh():
        """Paint completed background reads on the Tk thread without blocking input.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal pending_frame
        if pending_frame.done():
            frame, pending_frame = pending_frame, None
            prepare_dashboard(*frame.result())
        else:
            window.after(16, finish_refresh)
        print(None)

    def focus_dashboard():
        """Give the mapped dashboard X11 focus so click-away produces FocusOut.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        # Tk 9 skips the X focus request for override-redirect windows.
        # Keep the window unmanaged during mapping and restore that flag immediately.
        window.overrideredirect(False)
        try:
            window.focus_force()
        finally:
            window.overrideredirect(True)
        print(None)

    def show_dashboard():
        """Map the prepared canvas and focus it for an explicit request.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal visible
        bg = dashboard_bg(requested)
        canvas.configure(bg=bg)
        canvas._afk_bg = bg
        if not visible:
            window.deiconify()
            window.update_idletasks()
            window.attributes("-alpha", 0.95 if requested else 0.8)
            if requested:
                focus_dashboard()
        window.lift()
        visible = True
        print(None)

    def toggle_dashboard(source, mask):
        """Handle each authenticated hotkey immediately on the Tk event loop.

        Parameters: source - readable socket, mask - Tk readiness flags.
        Returns: None.
        """
        print(f"source={source} mask={mask}")
        nonlocal requested, last_captured
        if captured_activity(source, toggle=True):
            if visible:
                close_window()
            else:
                last_captured = time.monotonic()
                requested = True
                show_dashboard()
        print(None)

    def refresh_manual():
        """Refresh an explicitly opened window without checking for desktop idle.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        if not closed:
            prepare_dashboard(*load_dashboard(read_snapshot(status_path)))
            show_dashboard()
            window.after(1000, refresh_manual)
        print(None)

    def tick():
        """Refresh idle state and apply display power or update the dashboard.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal pending_frame
        nonlocal visible, last_captured, previous_idle, idle_offset, media_pending, pending_reset
        nonlocal power_saved, standby_layout, wake_deadline, previous_serial, attempted_serial
        nonlocal window_snapshot, restored_serial
        if closed:
            print(None)
            return
        activity = captured_activity(receiver)
        idle = idle_milliseconds()
        activity.update(captured_activity(receiver))
        if media_monitor is not None:
            activity.update(media_monitor.drain())
        # Keep the song cache fresh in the background and re-query instantly
        # when a media key was pressed, so the window opens on the current song.
        spotify_playback_title(force=any(message.startswith(b"media") for message in activity))
        if b"activity" in activity:
            last_captured = time.monotonic()
            idle_offset = 0
            media_pending = None
            pending_reset = None
        elif visible:
            received_at = time.monotonic()
            media_times = [received_at] if b"media" in activity else []
            for message in activity:
                if message.startswith(b"media:"):
                    try:
                        timestamp = float(message[6:])
                    except ValueError:
                        continue
                    if math.isfinite(timestamp) and received_at - 5 <= timestamp <= received_at:
                        media_times.append(timestamp)
            if media_times:
                media_pending = max(media_times)
        if pending_reset is not None:
            saved_idle, reset_time = pending_reset
            idle_offset = saved_idle if (media_pending is not None and abs(media_pending - reset_time) < 0.35 and b"activity" not in activity) else 0
            pending_reset = None
            media_pending = None
        if idle is not None:
            if previous_idle is not None and idle < previous_idle:
                if media_pending is not None and abs(time.monotonic() - idle / 1000 - media_pending) < 0.35:
                    idle_offset += previous_idle
                elif visible and (receiver is not None or media_monitor is not None) and not activity:
                    pending_reset = (idle_offset + previous_idle, time.monotonic() - idle / 1000)
                    media_pending = None
                    previous_idle = idle
                    window.after(350, tick)
                    print(None)
                    return
                else:
                    idle_offset = 0
                media_pending = None
            previous_idle = idle
            idle += idle_offset
        idle_seconds = idle / 1000 if idle is not None else 0
        if last_captured is not None:
            idle_seconds = min(idle_seconds, time.monotonic() - last_captured)
        if manage_power:
            standby_seconds = read_afk_timeout(state / "settings.json")
            standby_due = idle_seconds >= standby_seconds
            if standby_due and power_saved is None:
                standby_layout = read_x11_display_layout()
                restored_serial = None
                window_snapshot = ""
                if standby_layout and standby_layout.arguments and len(standby_layout.positions) > 1:
                    window_snapshot = exchange_window_positions("")
                wake_deadline = None
                previous_serial = None
                attempted_serial = None
                power_saved = set_x11_display_power(awake=False)
            elif not standby_due and (idle is not None or b"activity" in activity):
                if not power_saved or set_x11_display_power(awake=True):
                    if power_saved and standby_layout and standby_layout.primary and standby_layout.arguments:
                        wake_deadline = time.monotonic() + X11_WAKE_CHECK_SECONDS
                    power_saved = None

            if wake_deadline is not None:
                if time.monotonic() >= wake_deadline:
                    wake_deadline = None
                    window_snapshot = ""
                else:
                    current = read_x11_display_layout()
                    # Let Mutter settle for a tick. A second disconnect may follow
                    # the first recovery, so handle each stable configuration once.
                    if current and current.serial == previous_serial:
                        if attempted_serial != current.serial and primary_needs_restore(standby_layout, current):
                            attempted_serial = current.serial
                            if restore_x11_display_layout(standby_layout, current) and not window_snapshot:
                                wake_deadline = None
                        elif (window_snapshot and restored_serial != current.serial
                              and matching_desktop(standby_layout, current)):
                            if exchange_window_positions(window_snapshot):
                                restored_serial = current.serial
                    previous_serial = current.serial if current else None
        show_status = idle_seconds >= screensaver_seconds and not power_saved
        status = read_snapshot(status_path) if show_status or hotkey is not None else {}
        automatic = show_status and dashboard_entries(status, datetime.now(timezone.utc))
        if loader is not None:
            if pending_frame is None and not power_saved:
                pending_frame = loader.submit(load_dashboard, status)
                window.after(16, finish_refresh)
        elif automatic or hotkey is not None:
            # Prime the canvas once before accepting hotkeys.
            prepare_dashboard(*load_dashboard(status))
        if requested or automatic:
            show_dashboard()
        elif visible:
            window.withdraw()
            visible = False
        if not closed:
            window.after(1000, tick)
        print(None)

    pending_frame = loader = None
    try:
        if manual:
            refresh_manual()
        else:
            screensaver_seconds = read_screensaver_delay()
            tick()
            if hotkey is not None:
                loader = ThreadPoolExecutor(max_workers=1)
                window.createfilehandler(hotkey, tk.READABLE, toggle_dashboard)
        window.mainloop()
    finally:
        if power_saved:
            set_x11_display_power(awake=True)
        if hotkey is not None:
            if loader is not None:
                loader.shutdown(wait=False)
            window.deletefilehandler(hotkey)
            hotkey.close()
        if receiver is not None:
            receiver.close()
        if media_monitor is not None:
            media_monitor.close()
    print(None)


def main():
    """Dispatch the indicator's watch, manual dashboard, or terminal status mode.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    parser = argparse.ArgumentParser(description="Show ACC agent status")
    parser.add_argument(
        "--watch", action="store_true",
        help=f"show the agent status dashboard after {DEFAULT_SCREENSAVER_SECONDS} seconds of idle by default "
             "and apply the configured X11 monitor standby delay",
    )
    parser.add_argument("--show", action="store_true", help="open the status window now and keep it until clicked away")
    args = parser.parse_args()
    if args.show:
        watch(manual=True)
        print(None)
        return
    if args.watch:
        watch()
        print(None)
        return
    state = Path(os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR", Path.home() / ".local/state/codex-agent-tracker"))
    snapshot = read_snapshot(state / "agent_status_snapshot.json")
    result = format_status(snapshot)
    print(result)
    print(None)


if __name__ == "__main__":
    main()
