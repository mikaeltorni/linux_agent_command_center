"""acc_afk_indicator.py — text formatting helpers: clipping, durations, countdowns, progress and awaiting state.
"""
import math
from datetime import date, datetime, timedelta, timezone
from agent_phase_resolve import run_phase_is_active
from stale_pane_monitor import parse_iso_timestamp as parse_iso_instant
from workflow_stage_segments import PHASE_HEX, workflow_bar_spans, workflow_payload_stages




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
    print(f"snapshot={type(snapshot).__name__} now={now}")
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
    print(f"count={len(result)}")
    return result


def dashboard_sources(state):
    """Join current taskbar starts before checking visibility or counting running agents.

    Parameters: state - tracker state directory.
    Returns: dashboard status and the matching taskbar document.
    """
    print(f"state={state}")
    status = read_snapshot(state / "agent_status_snapshot.json")
    bar = read_snapshot(state / "model_status_bar.json")
    observed = parse_iso_instant(bar.get("lifecycle_observed_at") or bar.get("updated_at"))
    published = parse_iso_instant(status.get("updated_at"))
    entries = status.get("entries")
    rows = [row for row in entries if isinstance(row, dict)] if isinstance(entries, list) else []
    if observed and (not published or observed >= published):
        # A prompt can update the taskbar before the next tracker tick.
        # Never let an older frame resurrect a finished session.
        positions = {row["tmux_name"]: i for i, row in enumerate(rows) if row.get("tmux_name")}
        for provider in bar.get("providers") or []:
            agents = provider.get("agents") if isinstance(provider, dict) else None
            for agent in agents if isinstance(agents, list) else ():
                name = agent.get("tmux_name") if isinstance(agent, dict) else None
                if not name or not run_phase_is_active(agent.get("phase")):
                    continue
                if name not in positions:
                    positions[name] = len(rows)
                    rows.append(agent)
                else:
                    index = positions[name]
                    old = rows[index]
                    if observed != published or old.get("phase") == "DONE":
                        rows[index] = {**old, **agent}
    if rows:
        status = {**status, "entries": rows}
    print("result=<redacted dashboard sources>")
    return status, bar
