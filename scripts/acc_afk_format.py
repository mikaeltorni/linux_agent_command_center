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
    print("row=<redacted>", file=sys.stderr)
    workflow = row.get("workflow")
    estimate = row.get("task_time_estimate")
    estimate = estimate if isinstance(estimate, dict) else {}
    seconds = estimate.get("remaining_seconds")
    result = tuple(acc_native.call(
        dashboard_logger, "dashboard_progress",
        workflow=workflow if isinstance(workflow, dict) else {},
        estimated=estimate.get("status") == "estimated",
        seconds=seconds if type(seconds) in (float, int) and math.isfinite(seconds) else None,
    ))
    print("result=<redacted progress>", file=sys.stderr)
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
    try:
        result = acc_native.call(
            dashboard_logger, "afk_workflow_format", action="dim_hex",
            base=base, alpha=alpha, background=background,
        )
    except RuntimeError as error:
        raise ValueError(str(error)) from None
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
    spans = [
        {"start": start, "end": end, "phase": phase, "status": status}
        for start, end, phase, status in workflow_bar_spans(segments, float(width))
    ]
    try:
        native = acc_native.call(
            dashboard_logger, "afk_workflow_format", action="segments",
            spans=spans, phase_hex=PHASE_HEX, question=question,
        )
    except RuntimeError as error:
        raise ValueError(str(error)) from None
    result = [tuple(segment) for segment in native]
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
                result = acc_native.call(
                    dashboard_logger, "dashboard_elapsed", seconds=int((now - start).total_seconds())
                )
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
