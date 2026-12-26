"""acc_afk_indicator.py — text formatting helpers: clipping, durations, countdowns, progress and awaiting state.
"""
import math
from datetime import date, datetime, timedelta, timezone
import sys
import acc_native
from acc_logging_utils import get_logger
from workflow_stage_segments import PHASE_HEX, workflow_bar_spans, workflow_payload_stages

dashboard_logger = get_logger("acc_afk_format")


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
    """Color the shared phase slots and their measured code steps.

    Parameters: workflow - published workflow metadata; width - available bar width.
    Returns: list of start, end and color tuples for the available stages;
        every stage keeps its phase hue in every status.
    """
    print(f"workflow=<redacted> width={width}")
    data = workflow if isinstance(workflow, dict) else {}
    segments = workflow_payload_stages(data.get("segments"))
    question = isinstance(data.get("interaction"), dict) and data["interaction"].get("mode") == "question"
    result = []
    for start, end, phase, status in workflow_bar_spans(segments, float(width)):
        base = PHASE_HEX.get(phase, "#303440")
        color = "#5ca8ff" if question and status == "in_progress" else (
            base if status in ("complete", "in_progress") else workflow_dim_hex(base))
        result.append((start, end, color))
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


def dashboard_entries(snapshot, now):
    """Select the original session objects and their remaining wait times.
    Parameters: snapshot - published status; now - UTC frame time.
    Returns: visible session and optional countdown pairs in publisher order.
    """
    print(f"snapshot=<redacted> now={now}", file=sys.stderr)
    rows = snapshot.get("entries")
    if not isinstance(rows, list):
        rows = []
    selected = acc_native.call(
        dashboard_logger, "dashboard_entries", rows=rows, now=round(now.timestamp() * 1_000_000)
    )
    result = [(rows[index], wait) for index, wait in selected]
    print(f"result=<redacted sessions> count={len(result)}", file=sys.stderr)
    return result


def dashboard_sources(state):
    """Load the tracker and taskbar publications for the current frame.
    Parameters: state - tracker state directory.
    Returns: merged agent status and matching taskbar document.
    """
    print(f"state={state}", file=sys.stderr)
    result = tuple(acc_native.call(dashboard_logger, "dashboard_sources", state=str(state)))
    print("result=<redacted publications>", file=sys.stderr)
    return result
