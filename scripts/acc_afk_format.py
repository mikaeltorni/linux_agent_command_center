"""acc_afk_indicator.py — text formatting helpers: clipping, durations, countdowns, progress and awaiting state.
"""
import math
from datetime import date, datetime, timedelta, timezone
from agent_run_start import parse_iso_instant, run_phase_is_active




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
