"""acc_afk_indicator.py — daily activity heatmap drawing and day popup handling.
"""
import sys
import math
import re
import tkinter as tk
from tkinter import Canvas as TkCanvas, TclError
from pathlib import Path
from datetime import date, datetime, timedelta, timezone

from acc_daily_runtime import runtime_cell

# Meter tints composited over each day cell (Tk rectangles are opaque, so the
# blend is precomputed per cell). The time meter keeps its muted violet; the
# token meter uses a violet-blue tint so both vertical bars recede into the
# cell family instead of washing each other out. The token bar was a fixed
# amber until 2026-12-25, when the user asked for the time-meter look.
TIME_METER_TINT = (110, 89, 158)
TOKEN_METER_TINT = (80, 100, 190)
METER_CELL_SHARE = .68
METER_TINT_SHARE = .32


def blend_meter_tint(cell_rgb, tint):
    """Composite one meter tint over a day cell's commit shade for an opaque Tk fill.

    Parameters: cell_rgb - (r, g, b) commit shade of the day cell; tint - (r, g, b) meter tint to blend in.
    Returns: the (r, g, b) tuple with the cell at 68% and the tint at 32%.
    """
    print(f"cell_rgb={cell_rgb} tint={tint}")
    result = tuple(
        round(base * METER_CELL_SHARE + channel * METER_TINT_SHARE)
        for base, channel in zip(cell_rgb, tint)
    )
    print(result)
    return result


def draw_daily_activity(canvas, activity, top, width, scale, presence=None):
    """Show the rolling 24h presence summary above the dated weekly activity grid.

    Thin wrapper delegating to _draw_daily_activity_impl.
    Parameters: canvas, activity, top, width, scale, presence.
    Returns: the _draw_daily_activity_impl result.
    """
    print(f"canvas={canvas}, activity={activity}, top={top}, width={width}, scale={scale}, presence={presence}", file=sys.stderr)
    _result = _draw_daily_activity_impl(canvas, activity, top, width, scale, presence)
    print(_result, file=sys.stderr)
    return _result

def _draw_daily_activity_impl(canvas, activity, top, width, scale, presence=None):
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
            # Tk rectangles use opaque colors, so composite each meter's tint
            # over the cell before painting it beneath the text.
            time_color = "#%02x%02x%02x" % blend_meter_tint(cell_rgb, TIME_METER_TINT)
            token_color = "#%02x%02x%02x" % blend_meter_tint(cell_rgb, TOKEN_METER_TINT)
            canvas.create_rectangle(x, y, x + cell_width - 3 * scale, y + cell_height - 3 * scale, fill=color, outline="")
            if day <= today:
                day_cells.append((x, y, x + cell_width - 3 * scale, y + cell_height - 3 * scale, key))
            meter_bottom = y + cell_height - 3 * scale
            right = x + cell_width - 3 * scale
            for fraction, left_edge, fill, tag in (
                (weekly_seconds[week] / seconds_peak, x, time_color, "activity-time-meter"),
                # The token bar blends over the cell with its own violet-blue
                # tint (same formula as the time meter), so it recedes into
                # the cell family like the time bar instead of standing out
                # as a fixed color (requested 2026-12-25).
                (weekly_tokens[week] / token_peak, right - meter_width, token_color, "activity-token-meter"),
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
