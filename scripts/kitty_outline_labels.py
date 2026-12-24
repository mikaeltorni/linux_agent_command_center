"""Focused sibling module of kitty_outline.py (kitty_outline_labels).
"""
from __future__ import annotations


import base64
from pathlib import Path
from typing import Any, TextIO




def banner_box_x(
    frame_x: int,
    frame_width: int,
    box_width: int,
    thickness: int,
    *,
    align: str = "left",
    reserve: int = 0,
    indent: int = 0,
) -> int:
    """Return a corner label's left edge inside one terminal frame.

    ``left`` hugs the frame's top-left corner (the CX/rate-limit strip), pushed
    right by ``indent`` when another box — the workspace number badge — already
    owns that corner. ``right`` right-aligns the label but stops ``reserve``
    pixels short of the frame edge so it stays clear of the
    minimize/maximize/close buttons. A label too wide for the remaining room is
    clamped back to the left inset rather than being pushed off-frame.

    Args:
        frame_x: Terminal frame left edge in root coordinates.
        frame_width: Terminal frame width in pixels.
        box_width: Rendered label width in pixels.
        thickness: Outline thickness, so the label sits just inside it.
        align: ``"left"`` or ``"right"`` corner.
        reserve: Pixels kept free at the right edge for window controls.
        indent: Pixels kept free at the left edge for a preceding box (badge
            width plus its gap); ignored for ``right`` alignment.

    Returns:
        The label's left edge in root coordinates.
    """
    left = int(frame_x) + int(thickness)
    if align != "right":
        return left + max(int(indent), 0)
    right_edge = int(frame_x) + int(frame_width) - int(thickness) - max(int(reserve), 0)
    return max(left, right_edge - int(box_width))


def build_frame_label_line(note_id: str, timer: Any | None) -> str:
    """Build one LABEL line for the shared top-left terminal banner.

    The payload may be a static ``CXn`` identity (deadline 0), a rate-limit
    countdown, or their composed text. The helper uses the absolute reset
    moment to tick the countdown locally. Optional fields carry the preferred
    CX flag and automatic fallback tag.

    Parameters: note_id - stable outline identity; timer - banner-like object
        containing prefix, deadline and RGB, or None to clear.
    Returns: the LABEL line without its trailing newline.
    """
    print(f"note_id={note_id} timer={timer}")
    outline_id = (note_id or "").strip()
    if timer is None:
        result = f"LABEL {outline_id} -"
    else:
        r, g, b = timer.rgb
        prefix = base64.b64encode(str(timer.prefix).encode("utf-8")).decode("ascii")
        result = f"LABEL {outline_id} {r} {g} {b} {int(timer.deadline)} {prefix}"
        preferred = bool(getattr(timer, "preferred", False))
        fallback = getattr(timer, "fallback", "")
        if preferred or fallback:
            result += f" {int(preferred)} {fallback or '-'}"
    print(result)
    return result


def build_frame_progress_line(note_id: str, in_progress: bool) -> str:
    """Build one PROGRESS line for an outlined CLI window.

    Parameters: note_id - stable outline id; in_progress - whether that
        window still counts toward the 0..N-1 display ids.

    Returns: a single protocol line without a trailing newline.
    """
    print(f"note_id={note_id} in_progress={in_progress}")
    line = f"PROGRESS {(note_id or '').strip()} {1 if in_progress else 0}"
    print(line)
    return line


def build_frame_draft_line(note_id: str, drafting: bool) -> str:
    """Build one DRAFT line toggling the animated typing indicator.

    Parameters: note_id - stable outline id; drafting - whether the terminal
        currently holds an unsent draft.

    Returns: a single protocol line without a trailing newline.
    """
    print(f"note_id={note_id} drafting={drafting}")
    line = f"DRAFT {(note_id or '').strip()} {1 if drafting else 0}"
    print(line)
    return line


def build_frame_age_line(note_id: str, age: Any | None) -> str:
    """Encode a clock and optional Git and forecast data for the outline helper.

    Parameters: note_id - stable outline ID; age - clock metadata, or None to clear.
    Returns: one AGE protocol line without a trailing newline.
    """
    print(f"note_id={note_id}, age={age}")
    outline_id = (note_id or "").strip()
    if age is None:
        line = f"AGE {outline_id} -"
        print(line)
        return line
    r, g, b = age.rgb
    line = f"AGE {outline_id} {r} {g} {b} {int(age.since)}"
    if getattr(age, "paused", False):
        mode = "pause"
    else:
        mode = "run" if getattr(age, "running", False) else "wait" if getattr(age, "waiting_reset", False) else "ago"
    behind = getattr(age, "behind", None) or 0
    unpushed = getattr(age, "unpushed", None) or 0
    estimate_label = getattr(age, "estimate_label", "")
    launch = getattr(age, "antigravity_token", "")
    if mode != "ago" or behind > 0 or estimate_label or unpushed > 0 or launch:
        line += f" {mode}"
    if behind > 0 or estimate_label or unpushed > 0 or launch:
        line += f" {int(behind)}"
    if estimate_label:
        line += " " + base64.b64encode(estimate_label.encode("utf-8")).decode("ascii")
    elif unpushed > 0 or launch:
        line += " -"
    if unpushed > 0 or launch:
        line += f" {int(unpushed)}"
    if launch:
        line += f" {base64.b64encode(launch.encode()).decode()} {age.native_start}"
    print(line)
    return line



def build_frame_tags_line(note_id: str, tags: Any | None) -> str:
    """Build one TAGS line for the box left of the top-right age label.

    Only the joined display names cross the pipe. An empty name list clears
    the box so it occupies no width. Unchanged fingerprints are skipped by
    :meth:`OutlineFrameController.tags`.

    Args:
        note_id: Stable outline id the box belongs to.
        tags: A banner-like object with ``names`` / ``text`` / ``rgb``, or
            None to clear.

    Returns:
        A single protocol line without a trailing newline.
    """
    outline_id = (note_id or "").strip()
    text = ""
    if tags is not None:
        text_fn = getattr(tags, "text", None)
        if callable(text_fn):
            text = str(text_fn() or "").strip()
        if not text:
            names = getattr(tags, "names", ()) or ()
            text = " · ".join(
                str(name).strip() for name in names if str(name).strip()
            )
    if not text:
        return f"TAGS {outline_id} -"
    rgb = getattr(tags, "rgb", (0xE8, 0xEC, 0xF4))
    r, g, b = rgb
    payload = base64.b64encode(text.encode("utf-8")).decode("ascii")
    return f"TAGS {outline_id} {int(r)} {int(g)} {int(b)} {payload}"


def build_frame_workflow_line(note_id: str, project_path: str) -> str:
    """Tell the X11 helper which launch project or session file owns the plan."""
    outline_id = (note_id or "").strip()
    project = (project_path or "").strip()
    if not project or not Path(project).is_absolute():
        return f"WORKFLOW {outline_id} -"
    payload = base64.b64encode(project.encode("utf-8")).decode("ascii")
    return f"WORKFLOW {outline_id} {payload}"
