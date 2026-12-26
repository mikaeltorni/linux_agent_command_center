"""acc_afk_indicator.py — dashboard section/grid layout and per-card drawing.
"""
import sys
import shutil
import time
import math
import re
from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from agent_activity_age import TASK_COLORS, format_run_timer
from agent_run_start import parse_iso_instant, run_phase_is_active
from rate_limit_timer import codex_weekly_restrictions
from session_prompt_history import compact_context_preview, vibe_session_effort, vibe_session_model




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


def dashboard_grid(width, scale, sections, top, footer_top):
    """Choose the largest card scale that fits every group on one screen.

    Parameters: width - viewport pixels; scale - preferred zoom; sections - grouped cards;
        top - first available pixel; footer_top - start of the fixed activity panel.
    Returns: fitted scale and column count, preferring wider cards on ties.
    """
    print(f"width={width} scale={scale} sections=<redacted> top={top} footer_top={footer_top}")
    largest = max((len(group) for _, group in sections), default=1)
    headings = sum(SECTION_HEADING_HEIGHT for label, _ in sections if label)
    breaks = max(0, len(sections) - 1) * 2 * CARD_GAP
    best = (0, 1)
    for columns in range(1, largest + 1):
        rows = sum(math.ceil(len(group) / columns) for _, group in sections)
        required = headings + breaks + rows * CARD_HEIGHT + (rows - len(sections)) * CARD_GAP
        candidate = min(scale, width / (96 + columns * 300), (footer_top - top) / max(1, required))
        if candidate > best[0]:
            best = (candidate, columns)
        if candidate == scale:
            break
    print(best)
    return best


def dashboard_positions(sections, top, scale, columns):
    """Place each workspace-ordered group below the previous group's last row.

    Parameters: sections - headings and grouped cards; top - starting pixel;
        scale - fitted zoom; columns - cards per row.
    Returns: cards with heading, group index, heading position and row position.
    """
    print(f"sections=<redacted> top={top} scale={scale} columns={columns}")
    positions = []
    stride = int(CARD_HEIGHT * scale) + int(CARD_GAP * scale)
    for label, group in sections:
        start = top + (SECTION_HEADING_HEIGHT * scale if label else 0)
        for index, card in enumerate(group):
            positions.append((card, label, index, top, start + (index // columns) * stride))
        top = start + math.ceil(len(group) / columns) * stride + int(CARD_GAP * scale)
    print(f"positions=<redacted> count={len(positions)}")
    return positions


def draw_dashboard(canvas, snapshot, viewport=None):
    """Draw active cards above waiting cards, ordered by workspace within each group.

    Thin wrapper delegating to _draw_dashboard_impl.
    Parameters: canvas - drawing surface; snapshot - published agent data; viewport - optional pixel dimensions.
    Returns: card hit boxes and their session rows.
    """
    print(f"canvas={canvas}, snapshot=<redacted>, viewport={viewport}", file=sys.stderr)
    _result = _draw_dashboard_impl(canvas, snapshot, viewport)
    print(f"regions=<redacted> count={len(_result)}", file=sys.stderr)
    return _result

def antigravity_active_pools(rows):
    """Identify which Antigravity quota pools have a currently running session.

    Parameters: rows - dashboard entries with their ages.
    Returns: set of active Antigravity quota pool names ("gemini", "claude_gpt").
    """
    print(f"rows=<redacted> count={len(rows)}")
    pools = set()
    for row, _ in rows:
        if str(row.get("kind") or "").lower() != "antigravity" or not run_phase_is_active(row.get("phase")):
            continue
        estimate = row.get("task_time_estimate")
        raw_model = row.get("model") or (estimate.get("model") if isinstance(estimate, dict) else None)
        model = str(raw_model or "").strip().lower()
        if not model:
            pools.update(("gemini", "claude_gpt"))
        elif model.startswith(("claude", "gpt")):
            pools.add("claude_gpt")
        else:
            pools.add("gemini")
    print(pools)
    return pools


def dashboard_provider_lines(status, rows, now):
    """Match running session kinds to the poller's quota rows in display order.

    Parameters: status - taskbar snapshot; rows - dashboard entries with their ages; now - epoch seconds.
    Returns: visible non-Codex rows.
    """
    print(f"status=<quota snapshot> rows=<redacted> now={now}")
    active = {str(row.get("kind") or "").lower() for row, _ in rows if run_phase_is_active(row.get("phase"))}
    antigravity_pools = antigravity_active_pools(rows)
    lines = []
    for provider, kind in (("claude_code", "claude"), ("vibe", "vibe"), ("antigravity", "antigravity")):
        provider_active = antigravity_pools if provider == "antigravity" else (kind in active)
        line = provider_limit_line(status, provider, now, provider_active)
        if line is not None:
            lines.append(line)
    print(lines)
    return lines


def _draw_dashboard_impl(canvas, snapshot, viewport=None):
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
    other_limit_lines = dashboard_provider_lines(codex_status, rows, time.time())
    limit_lines.extend(other_limit_lines)
    row_stride = 26
    limit_rows = sum(max(1, (len(windows) + 1) // 2) for _, _, windows in limit_lines)
    activity = snapshot.get("daily_activity") or {}
    daily = activity.get("daily") if isinstance(activity, dict) else None
    runtime = daily.get("runtime") if isinstance(daily, dict) else None
    footer_height = 300 if isinstance(runtime, dict) and runtime else 230
    sections = dashboard_sections(rows)
    header_height = 162 + row_stride * limit_rows
    # Reserve room for cards even on short displays with many quota lines.
    scale = min(scale, height / (header_height + footer_height + CARD_HEIGHT))
    panel_scale = scale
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
    top = int(header_height * scale)
    header_background = canvas.create_rectangle(0, 0, width, top, fill=bg, outline="")
    canvas.tag_lower(header_background)
    footer_top = height - footer_height * panel_scale
    scale, columns = dashboard_grid(width, panel_scale, sections, top, footer_top)
    margin, gap = int(48 * scale), int(CARD_GAP * scale)
    card_height = int(CARD_HEIGHT * scale)
    card_width = min((width - margin * 2 - gap * (columns - 1)) / columns, 900 * scale)
    card_rows = dashboard_positions(sections, top, scale, columns)
    badge_size = int(11 * scale)
    frame_time = time.monotonic()
    question_color = "#ffc456" if int(frame_time) % 2 == 0 else "#b88132"
    regions = []
    for ((_workspace, row, wait_seconds), label, index, group_top, y) in card_rows:
        x = margin + (index % columns) * (card_width + gap)
        asking = label == QUESTION_HEADING
        queued = wait_seconds is not None
        model_at_capacity = row.get("model_at_capacity") is True
        if index == 0 and label:
            canvas.create_text(margin, group_top, anchor="nw", text=label,
                               fill="#ffc456" if asking else "#95a8bd",
                               font=("Sans", badge_size, "bold"))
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
        # Neither the repo name nor the branch is drawn on the card.
        if queued:
            hours, remainder = divmod(wait_seconds, 3600)
            minutes, seconds = divmod(remainder, 60)
            duration = f"-{hours}:{minutes:02d}:{seconds:02d}" if hours else f"-{minutes}:{seconds:02d}"
        elif type(row.get("paused_elapsed_seconds")) is int:
            duration = format_run_timer(row["paused_elapsed_seconds"])
        else:
            duration = elapsed_run_time(row.get("run_started_at"), now)
        model = str(row.get("model") or "")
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
        # Only a multi-instance Codex card draws a badge left of the provider
        # logo (the bare account number); every other harness shows just the
        # logo, which already names the CLI.
        identity = session_identity_tag(row, instance_count, restricted_codex_tags)
        if identity is not None:
            if icon is not None:
                canvas.create_text(x + 12 * scale, y + 24 * scale, anchor="center",
                                   text=identity[0], fill=identity[1], font=("Sans", int(12 * scale), "bold"))
            else:
                canvas.create_text(x + 20 * scale, y + 12 * scale, anchor="nw",
                                   text=identity[0], fill=identity[1], font=("Sans", int(12 * scale), "bold"))
        title_inset = (50 if icon is not None else (44 if identity is not None else 20)) * scale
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
        # The second row carries the timer (or capacity notice) on one side
        # and the model line next to it; both track their reserved widths so
        # the model text never overlaps them.
        row2_left = 0.0
        row2_right = 0.0
        if model_at_capacity:
            notice = "! Model at capacity"
            if duration:
                status_width -= measure_card_text(canvas, duration, status_size, True) + 10 * scale
            notice_text = fit_card_text(canvas, notice, status_width, status_size, True)
            canvas.create_text(x + 20 * scale, y + 39 * scale, anchor="nw",
                               text=notice_text,
                               fill=color, font=("Sans", status_size, "bold"), width=status_width)
            row2_left = measure_card_text(canvas, notice_text, status_size, True) + 10 * scale
        if duration:
            timer_text = fit_card_text(canvas, duration, card_width - 40 * scale, status_size, True)
            timer_x = x + card_width - 20 * scale if model_at_capacity else x + 20 * scale
            canvas.create_text(timer_x, y + 39 * scale, anchor="ne" if model_at_capacity else "nw",
                               text=timer_text,
                               fill=color, font=("Sans", status_size, "bold"), width=card_width - 40 * scale)
            if model_at_capacity:
                row2_right = measure_card_text(canvas, timer_text, status_size, True) + 10 * scale
            else:
                row2_left = measure_card_text(canvas, timer_text, status_size, True) + 10 * scale
        model_x = x + 20 * scale + row2_left
        model_width = max(1, card_width - 40 * scale - row2_left - row2_right)
        model_text = model
        effort = str(row.get("reasoning_effort") or "").strip().lower()
        effort_colors = {"minimal": "#70e7a4", "low": "#42e68b", "medium": "#b5dd59", "high": "#ffc64f", "xhigh": "#ff9860", "max": "#f37cbd", "ultra": "#c39bff"}
        if effort in effort_colors:
            effort_label = effort.upper()
            effort_width = measure_card_text(canvas, effort_label, int(10 * scale), True)
            gap_width = 8 * scale
            available_model = max(1, model_width - effort_width - gap_width)
            fitted_model = fit_card_text(canvas, model_text, available_model, int(11 * scale))
            measured_model = measure_card_text(canvas, fitted_model, int(11 * scale))
            canvas.create_text(model_x, y + 39 * scale, anchor="nw", text=fitted_model, fill="#95a8bd", font=("Sans", int(11 * scale)), width=available_model)
            effort_x = model_x + min(measured_model, available_model) + gap_width
            canvas.create_text(effort_x, y + 39 * scale, anchor="nw", text=effort_label, fill=effort_colors[effort], font=("Sans", int(10 * scale), "bold"))
        else:
            canvas.create_text(model_x, y + 39 * scale, anchor="nw", text=fit_card_text(canvas, model_text, model_width, int(11 * scale)), fill="#95a8bd", font=("Sans", int(11 * scale)), width=model_width)
        detail_width = card_width * 0.43 - 20 * scale
        draw_review_details(canvas, row, x + 20 * scale, y + 67 * scale, card_width - 40 * scale, scale)
        # The status row carries the workflow status on the left and the remaining-time
        # estimate on the right; an unknown estimate is just "~est". The status takes
        # all the space left of the estimate instead of hiding behind an ellipsis.
        eta_text = "~est" if eta == "Estimating time" else eta
        fitted_eta = fit_card_text(canvas, eta_text, detail_width, int(11 * scale)) if not queued else ""
        status_width = card_width - 40 * scale
        if fitted_eta:
            status_width = max(1, card_width - 40 * scale - measure_card_text(canvas, fitted_eta, int(11 * scale)) - 10 * scale)
        if card_width < 450 * scale:
            phase_label, separator, count_label = progress_label.partition("  ·  ")
            phase_label = clip_card_text(phase_label, max(8, int(status_width / (7 * scale))))
            progress_label = phase_label + (" · " + count_label if separator else "")
        canvas.create_text(x + 20 * scale, y + 95 * scale, anchor="nw", text=fit_card_text(canvas, progress_label, status_width, int(10 * scale), True), fill="#e1e8ec", font=("Sans", int(10 * scale), "bold"), width=status_width)
        if not queued:
            canvas.create_text(x + card_width - 20 * scale, y + 95 * scale, anchor="ne", text=fitted_eta, fill="#c1d2df", font=("Sans", int(11 * scale)), width=detail_width, justify="right")
        context = row.get("session_context")
        if isinstance(context, dict) and isinstance(context.get("text"), str) and context["text"].strip():
            is_goal = context.get("kind") == "goal"
            context_text = compact_context_preview(context["text"], max(20, int((card_width - 40 * scale) / (7 * scale))))
            canvas.create_text(x + 20 * scale, y + 121 * scale, anchor="nw", text=fit_card_text(canvas, context_text, card_width - 40 * scale, int(10 * scale)), fill="#c59af4" if is_goal else "#a9bac8", font=("Sans", int(10 * scale)), width=card_width - 40 * scale)
    canvas.create_rectangle(0, footer_top, width, height, fill=bg, outline="")
    draw_daily_activity(canvas, activity, footer_top, width, panel_scale, presence=snapshot.get("presence"))
    canvas.configure(scrollregion=(0, 0, width, height))
    canvas._afk_card_regions = regions
    print(f"regions=<redacted> count={len(regions)}")
    return regions
