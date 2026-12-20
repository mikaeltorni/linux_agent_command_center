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
from session_prompt_history import compact_context_images, vibe_session_effort, vibe_session_model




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

    Thin wrapper delegating to _draw_dashboard_impl.
    Parameters: canvas, snapshot, viewport.
    Returns: the _draw_dashboard_impl result.
    """
    print(f"canvas={canvas}, snapshot={snapshot}, viewport={viewport}", file=sys.stderr)
    _result = _draw_dashboard_impl(canvas, snapshot, viewport)
    print(_result, file=sys.stderr)
    return _result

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
