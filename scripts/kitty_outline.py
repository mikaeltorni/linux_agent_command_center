"""Live visible edge outlines on ACC agent Kitty terminals.

Owned by Agent Command Center so phrase_automation reloads cannot clear or
stop refreshing outlines. Phase colors match the notes UI agent badge palette
(RUNNING/ATTN/DRAFT/STOPPED/INTERRUPTED/UNKNOWN); DONE windows receive a
bright green readiness pulse until selected. Optional project RGB is
only used when no lifecycle phase is available.

Implementation notes:
    - Pure helpers resolve color and build remote-control argv lists so unit
      tests can drive the shipped builders without a display.
    - Visible outlines are drawn by a system-Python X11 helper
      (:mod:`kitty_outline_helper`) as four click-through strips around each
      Kitty OS window. That never resizes or moves the Kitty window.
    - Kitty ``set-colors`` border colors are a secondary hint only when a real
      per-process listen socket is known — never the shared dead default.
    - I/O is injectable and intended for ACC's long-lived tracker monitor
      only — never block interactive agent shells with these subprocess calls.
    - This module has no phrase_automation imports so ACC-only installs work.
"""

from __future__ import annotations

import base64
import json
import math
import os
import re
import shutil
import subprocess
import threading
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

# Same palette as phrase_automation notes badges (kept local for ACC-only).
AGENT_PHASE_BADGE_COLORS = {
    "INIT": "7f8ea3",
    "RUNNING": "e6c200",
    "ATTN": "ffb454",
    "DONE": "22c55e",
    "DRAFT": "84c32f",
    "STOPPED": "ef4444",
    "RATE": "f472b6",
    "INTERRUPTED": "ef4444",
    "UNKNOWN": "7f8ea3",
}

# Provider-block borders share RATE's pink badge, distinct from STOPPED red.
RATE_LIMIT_OUTLINE_HEX = AGENT_PHASE_BADGE_COLORS["RATE"]

# Focus uses the same teal as linux_window_selection_indicator in
# installation_scripts; it is a selection cue while the rate-limit banner
# continues to show the account state.
FOCUSED_OUTLINE_HEX = "00ffe6"

# Outline opacity: semi-transparent but high enough to read on dark terminals.
# (Pure 0.5 of a dark project color is effectively invisible; ~0.78 stays
# translucent while remaining clearly present.)
OUTLINE_OPACITY = 0.78
# Unread ready terminals pulse from the standard DONE green to vivid green.
# The helper animates this RGB blend; the publisher sends completion identity.
READY_GLOW_PEAK_RGB = (72, 255, 128)
READY_GLOW_BASE_RGB = tuple(bytes.fromhex(AGENT_PHASE_BADGE_COLORS["DONE"]))
READY_GLOW_MIN_OPACITY = 0.4
READY_GLOW_VARIATION = 0.6
READY_GLOW_PERIOD_SECONDS = 1.6
# RGB blending alone only changes green from 220 to 255 at the raised floor.
# Modulate the entire gradient's brightness as well, since child-window
# opacity is ignored by Mutter. At the normal 0.4 trough this yields 55%.
READY_GLOW_BRIGHTNESS_FLOOR = 0.25
# Minimum opacity the visibility contract accepts (unit tests lock this).
MIN_VISIBLE_OPACITY = 0.65
# Outside-edge strip thickness in pixels. Does not change Kitty OS geometry —
# strips are separate windows parented into the terminal's frame.
OUTLINE_THICKNESS = 4
# Small internal margin so kitty draws borders even for a single window.
# Does not change outer OS-window geometry.
OUTLINE_MARGIN = 2
# Fallback when a client does not expose KITTY_LISTEN_ON (rare). Never use this
# for live apply when no real per-process listen address was resolved — the
# shared socket is usually unbound and only produces connection-refused spam.
DEFAULT_KITTY_LISTEN_ON = "unix:@agent-command-center-kitty"
PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID_ENV = "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID"
_PYTHON_CANDIDATES = (
    "/usr/bin/python3",
    "/usr/local/bin/python3",
    "python3",
)

_GEOMETRY_VERBS = frozenset(
    {
        "resize-os-window",
        "resize-window",
        "windowmove",
        "windowsize",
        "set_desktop_for_window",
        "move-window",
    }
)


@dataclass(frozen=True)
class OutlineColor:
    """Resolved outline color for one In Progress Kitty window.

    Attributes:
        rgb: 0–255 RGB channels matching the notes identity color.
        opacity: Outline alpha in ``0..1`` (default ~0.5).
        source: ``"focused"`` for the active OS window, ``"rate-limit"`` for
            a blocked account, ``"project"`` for a project color, else
            ``"phase"`` for the agent-phase badge palette.
        completion_id: Durable DONE timestamp used to consume its glow once.
    """

    rgb: tuple[int, int, int]
    opacity: float = OUTLINE_OPACITY
    source: str = "phase"
    # Durable DONE identity; empty for every other state.
    completion_id: str = ""

    @property
    def hex_rgb(self) -> str:
        """Return the identity ``RRGGBB`` (no leading ``#``) before opacity blend."""
        r, g, b = self.rgb
        return f"{r:02x}{g:02x}{b:02x}"

    @property
    def css_hex(self) -> str:
        """Return kitty-safe ``#RRGGBB`` using the full identity color.

        Kitty border colors reject ``#RRGGBBAA``. True ~50% opacity is applied
        by the GTK edge-frame helper; the secondary kitty border uses the full
        identity RGB so it remains distinguishable when it is drawn.
        """
        r, g, b = self.rgb
        return f"#{r:02x}{g:02x}{b:02x}"

    def fingerprint(self) -> str:
        """Stable identity for sync diffing (source + RGB + opacity bucket)."""
        identity = f"{self.source}:{self.hex_rgb}:{self.opacity:.2f}:{self.css_hex}"
        return f"{identity}:{self.completion_id}" if self.completion_id else identity


@dataclass
class ReadyGlow:
    """One green pulse per durable completion, with a focused finale.

    Offers are validated when delivered, then wait for the window to become
    visible. Focus acknowledges unread state but shows the selected window a
    brief final pulse; leaving focus or finishing that pulse prevents replay.
    """

    seen: str = ""
    started: float | None = None
    pending: bool = False
    focus_started: float | None = None

    def offer(self, completion_id: str, *, wall_time: float) -> None:
        """Queue a newly delivered completion even while its window is hidden."""
        if not completion_id:
            # Pause on temporary phase/marker gaps without losing unread state.
            self.pending = self.pending or self.started is not None
            self.started = None
        elif completion_id != self.seen:
            self.seen = completion_id
            self.started = None
            self.focus_started = None
            try:
                age = wall_time - datetime.fromisoformat(completion_id).timestamp()
            except ValueError:
                age = float("inf")
            # Delivery can take several monitor samples; reject restored old
            # hook records, then retain accepted events across workspace waits.
            self.pending = -1 <= age < 30

    def sample(
        self, completion_id: str, *, focused: bool, now: float, wall_time: float,
    ) -> float | None:
        """Return glow opacity, or None for the normal phase border."""
        self.offer(completion_id, wall_time=wall_time)
        if focused:
            # The publisher may omit the timestamp during a focus/phase
            # repaint. Once acknowledged, the finale owns its duration rather
            # than the transient spec; only focus loss or its deadline ends it.
            if not completion_id and self.focus_started is None:
                self.pending = False
                self.started = None
                return None
            if self.pending or self.started is not None:
                self.focus_started = now
            self.pending = False
            self.started = None
            if self.focus_started is None:
                return None
            elapsed = now - self.focus_started
            if elapsed >= 8.0:
                self.focus_started = None
                return None
            wave = (1 - math.cos(2 * math.pi * elapsed / READY_GLOW_PERIOD_SECONDS)) / 2
            fade = min(1.0, max(0.0, (8.0 - elapsed) / 2.0))
            return round((READY_GLOW_MIN_OPACITY + READY_GLOW_VARIATION * wave) * fade, 2)
        self.focus_started = None
        if not completion_id:
            return None
        if self.pending:
            self.pending = False
            self.started = now
        if self.started is None:
            return None
        elapsed = now - self.started
        # An unread cue must not expire before the user can select it.
        wave = (1 - math.cos(2 * math.pi * elapsed / READY_GLOW_PERIOD_SECONDS)) / 2
        return round(READY_GLOW_MIN_OPACITY + READY_GLOW_VARIATION * wave, 2)


def ready_glow_rgb(base: tuple[int, int, int], opacity: float) -> tuple[int, int, int]:
    """Blend the normal DONE green toward the vivid green pulse peak.

    Mutter ignores window-opacity properties on reparented child strips.
    Blending pixels directly makes the same opacity pulse visible there. The
    DONE palette remains the baseline even when a focused spec carries teal.
    """
    del base
    alpha = max(0.0, min(1.0, opacity))
    return tuple(round(channel + (peak - channel) * alpha)
                 for channel, peak in zip(READY_GLOW_BASE_RGB, READY_GLOW_PEAK_RGB))


def ready_glow_profile(
    base: tuple[int, int, int], opacity: float, thickness: int,
) -> tuple[tuple[int, int, int], ...]:
    """Return a green gradient with a visible brightness pulse.

    Two inner pixels brighten and dim over the breathing cycle; outer pixels
    fade toward DONE green. The whole gradient also dims in pixel values so
    the raised blend floor cannot make the animation look like a solid line.
    The caller restores the phase color when the pulse ends. ``base`` stays in
    the signature for compatibility; a focus tint cannot change this palette.
    """
    width = max(1, thickness)
    intensity = max(0.0, min(1.0, opacity))
    brightness = (
        READY_GLOW_BRIGHTNESS_FLOOR + (1 - READY_GLOW_BRIGHTNESS_FLOOR) * intensity
    )
    return tuple(
        tuple(
            round(channel * brightness)
            for channel in ready_glow_rgb(
                READY_GLOW_BASE_RGB,
                intensity * (1 - max(0, depth - 1) / max(1, width - 2)) ** 1.5,
            )
        )
        for depth in range(width)
    )


def edge_strip_rects(
    x: int,
    y: int,
    width: int,
    height: int,
    thickness: int = OUTLINE_THICKNESS,
    *,
    outside: bool = False,
) -> dict[str, tuple[int, int, int, int]]:
    """Return screen rects for top/bottom/left/right edge strips.

    Default ``outside=False`` draws *inside* the OS frame. That keeps Super+T
    (edge-to-edge auto-tile) from stacking double borders into neighboring
    windows and from painting strips at negative off-monitor coordinates.
    Strips are solid override-redirect windows stacked directly above the
    Kitty frame (not globally on top), so they stay visible on top of the
    Kitty client but never bleed through windows covering the terminal. The
    Kitty window itself is never resized.

    Args:
        x: Window left edge in root coordinates.
        y: Window top edge in root coordinates.
        width: Window width in pixels.
        height: Window height in pixels.
        thickness: Strip thickness in pixels.
        outside: When True, draw outside the frame (legacy; spills into
            neighbors under Super+T). When False (default), draw inside.

    Returns:
        Mapping of edge name → ``(x, y, w, h)``. Empty when too small.
    """
    w = int(width)
    h = int(height)
    t = max(1, int(thickness))
    if w < 1 or h < 1:
        return {}
    ox = int(x)
    oy = int(y)
    if outside:
        return {
            "top": (ox - t, oy - t, w + 2 * t, t),
            "bottom": (ox - t, oy + h, w + 2 * t, t),
            "left": (ox - t, oy, t, h),
            "right": (ox + w, oy, t, h),
        }
    if w < t * 2 + 1 or h < t * 2 + 1:
        return {}
    return {
        "top": (ox, oy, w, t),
        "bottom": (ox, oy + h - t, w, t),
        "left": (ox, oy + t, t, h - 2 * t),
        "right": (ox + w - t, oy + t, t, h - 2 * t),
    }


def geometry_delta_large(
    previous: tuple[int, int, int, int] | None,
    current: tuple[int, int, int, int] | None,
    *,
    threshold_px: int = 8,
) -> bool:
    """Return True when a window frame jumped enough to count as a retile.

    Used to burst-poll after Super+T ``move_resize_frame`` batches so strips
    catch the final frame promptly.

    Args:
        previous: Prior ``(x, y, w, h)`` or None.
        current: Latest ``(x, y, w, h)`` or None.
        threshold_px: Min abs delta on any axis to count as large.

    Returns:
        True when either box is missing or any component moved by
        ``threshold_px`` or more.
    """
    if previous is None or current is None:
        return previous != current
    thr = max(0, int(threshold_px))
    return any(abs(int(a) - int(b)) >= thr for a, b in zip(previous, current))


@dataclass(frozen=True)
class OutlinePlaceKey:
    """Last successfully applied outline strip appearance for one host.

    Used by :func:`outline_place_needed` so the geometry poll can skip
    reparent / MoveResize / Clear / Map / Raise when nothing visible changed.
    The bottom strip sits on the same edge as the tmux status bar; clearing it
    every poll tick is what makes a stable green DONE outline flash.

    Attributes:
        frame: Root-coordinate ``(x, y, width, height)`` of the terminal box.
        rgb: Strip color channels 0–255.
        opacity: Strip opacity in ``0..1``.
        thickness: Strip thickness in pixels.
        parent: Frame-window id strips are reparented into, or ``None`` when
            left as root children.
    """

    frame: tuple[int, int, int, int]
    rgb: tuple[int, int, int]
    opacity: float
    thickness: int
    parent: int | None = None


def outline_place_needed(
    last: OutlinePlaceKey | None,
    desired: OutlinePlaceKey,
    *,
    geometry_threshold_px: int = 1,
) -> bool:
    """Return True when outline strips must be re-placed on X11.

    Pure decision helper for the outline helper's place/poll path. Skips
    redraw when geometry (within ``geometry_threshold_px``), color, opacity,
    thickness, and parent all match the last successful place. Always
    returns True for the first show (``last is None``).

    Args:
        last: Previously applied place key, or ``None`` before first place
            / after hide.
        desired: Desired place key for this tick.
        geometry_threshold_px: Min absolute pixel delta on any frame axis
            that counts as a geometry change (default 1 = any pixel).

    Returns:
        True when X11 place must run; False when the tick is a no-op.
    """
    if last is None:
        return True
    if tuple(last.rgb) != tuple(desired.rgb):
        return True
    if int(last.thickness) != int(desired.thickness):
        return True
    if last.parent != desired.parent:
        return True
    if abs(float(last.opacity) - float(desired.opacity)) > 1e-3:
        return True
    # Treat sub-threshold jitter as unchanged; any real move re-places.
    if geometry_delta_large(
        last.frame,
        desired.frame,
        threshold_px=max(1, int(geometry_threshold_px)),
    ):
        return True
    return False


def opacity_is_visibly_present(opacity: float) -> bool:
    """Return True when opacity is high enough to read on dark terminals."""
    return float(opacity) >= MIN_VISIBLE_OPACITY


# EWMH: window is sticky / on all virtual desktops.
ALL_DESKTOPS = 0xFFFFFFFF


def outline_visible_on_workspace(
    window_desktop: int | None,
    current_desktop: int | None,
) -> bool:
    """Return whether outline strips should be mapped for a terminal.

    Override-redirect outline windows ignore the window manager's workspace
    stacking, so they would otherwise stay visible on every desktop. Callers
    must unmap strips when this returns False.

    Args:
        window_desktop: 0-based desktop of the linked Kitty OS window, or
            ``None`` when unknown. ``0xFFFFFFFF`` means sticky / all desktops.
        current_desktop: 0-based currently viewed desktop, or ``None``.

    Returns:
        True when strips should be shown; False when they must be hidden.
        When either side is unknown, defaults to True (degraded show) so a
        missing xdotool never blanks all outlines.
    """
    if window_desktop is None or current_desktop is None:
        return True
    if int(window_desktop) == ALL_DESKTOPS:
        return True
    return int(window_desktop) == int(current_desktop)


def resolve_toplevel_ancestor(
    window: int,
    root: int,
    parent_of: Callable[[int], int | None],
    *,
    max_depth: int = 32,
) -> int | None:
    """Walk up the X11 parent chain to the top-level (child-of-root) window.

    Outline strips must be stacked directly *above* the terminal's WM frame —
    not raised to the global top — so windows covering the terminal also cover
    its outline. Under a reparenting WM (Mutter) the kitty client is wrapped in
    a frame window whose parent is the root; that frame is the valid restack
    sibling for root-level override-redirect strips.

    Args:
        window: Starting X11 window id (the kitty client window).
        root: Root window id of the screen.
        parent_of: Lookup returning the parent id of a window, or ``None`` /
            ``0`` when the query fails.
        max_depth: Cycle/pathology guard on the walk length.

    Returns:
        The ancestor whose parent is ``root`` (``window`` itself when it is a
        direct root child), or ``None`` when the chain cannot be resolved.
    """
    current = int(window)
    if current == 0 or current == int(root):
        return None
    for _ in range(max(1, int(max_depth))):
        parent = parent_of(current)
        if not parent:
            return None
        if int(parent) == int(root):
            return current
        current = int(parent)
    return None


def build_frame_upsert_line(
    note_id: str,
    x11_window_id: int,
    color: OutlineColor,
    *,
    thickness: int = OUTLINE_THICKNESS,
) -> str:
    """Build one helper protocol UPSERT line for a note-linked OS window.

    Args:
        note_id: Stable in-progress note id.
        x11_window_id: Decimal X11 window id (kitty ``platform_window_id``).
        color: Resolved outline color.
        thickness: Edge strip thickness in pixels.

    Returns:
        A single protocol line without a trailing newline.
    """
    r, g, b = color.rgb
    return (
        f"UPSERT {note_id} {int(x11_window_id)} {r} {g} {b} "
        f"{float(color.opacity):.3f} {int(thickness)}"
        + (f" {color.completion_id}" if color.completion_id else "")
    )


def build_frame_remove_line(note_id: str) -> str:
    """Build one helper protocol REMOVE line."""
    return f"REMOVE {(note_id or '').strip()}"


# Width reserved at a terminal frame's top-right corner for the window-manager
# controls (minimize, maximize, close). Mutter paints those three buttons in a
# 37 px titlebar on this desktop; 132 px clears the whole control cluster plus a
# visible gap, so a right-aligned label never sits under a button the user is
# about to click. Override with ``ACC_OUTLINE_BUTTON_ZONE_PX`` for a theme whose
# controls are wider (or narrower).
TITLEBAR_BUTTON_ZONE_PX = 132


def titlebar_button_zone_px(environ: Mapping[str, str] | None = None) -> int:
    """Return the reserved top-right width for the window controls.

    Args:
        environ: Environment mapping to read ``ACC_OUTLINE_BUTTON_ZONE_PX``
            from; defaults to the process environment.

    Returns:
        The configured non-negative reserve, or
        :data:`TITLEBAR_BUTTON_ZONE_PX` when unset or unparsable.
    """
    source = os.environ if environ is None else environ
    raw = str(source.get("ACC_OUTLINE_BUTTON_ZONE_PX", "")).strip()
    if not raw:
        return TITLEBAR_BUTTON_ZONE_PX
    try:
        return max(0, int(raw))
    except ValueError:
        return TITLEBAR_BUTTON_ZONE_PX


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


def build_frame_clickable_line(note_id: str, enabled: bool) -> str:
    """Build one CLICKABLE line for the top-left CX banner click target.

    Args:
        note_id: Stable outline id the banner belongs to.
        enabled: True to make the banner record clicks: left-click (plain or
            Alt) cycles only that console's failover target, right-click
            toggles forever-cycling mode.

    Returns:
        A single protocol line without a trailing newline.
    """
    outline_id = (note_id or "").strip()
    line = f"CLICKABLE {outline_id} {1 if enabled else 0}"
    print(f"note_id={note_id} enabled={enabled}")
    print(line)
    return line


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
    if mode != "ago" or behind > 0 or estimate_label or unpushed > 0:
        line += f" {mode}"
    if behind > 0 or estimate_label or unpushed > 0:
        line += f" {int(behind)}"
    if estimate_label:
        line += " " + base64.b64encode(estimate_label.encode("utf-8")).decode("ascii")
    elif unpushed > 0:
        line += " -"
    if unpushed > 0:
        line += f" {int(unpushed)}"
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


@dataclass(frozen=True)
class OutlineNoteInput:
    """One In Progress note fed into the outline sync planner.

    Attributes:
        note_id: Stable in-progress note id.
        project_color: Primary project RGB when the note has a project tag;
            ``None`` falls back to the phase badge color.
    """

    note_id: str
    project_color: tuple[int, int, int] | None = None


@dataclass(frozen=True)
class KittyOutlineTarget:
    """One remote-control destination for a note-linked Kitty window.

    Attributes:
        note_id: In-progress note id this target belongs to.
        listen_on: Kitty ``--to`` address (per-process abstract socket).
        window_id: Kitty window id for ``--match id:…`` (preferred).
        platform_window_id: X11 window id for the OS frame (GTK helper).
        kitty_pid: Outer Kitty process id (xdotool fallback).
    """

    note_id: str
    listen_on: str
    window_id: str
    platform_window_id: int = 0
    kitty_pid: int = 0


@dataclass(frozen=True)
class OutlineSpec:
    """Description of an edge-outline apply or clear for one note/window.

    Attributes:
        note_id: In-progress note id used for kitty ``env:`` matching.
        color: Resolved outline color, or ``None`` when clearing.
        action: ``"apply"``, ``"clear"``, or ``"hide"``. ``hide`` clears
            Kitty's native border color while retaining its spacing.
        opacity: Target opacity (informative; encoded into color CSS on apply).
        edge_only: Always True — outline is borders/margin only.
        changes_geometry: Always False — never resize/move the OS window.
        margin: Internal margin used so borders draw (apply/hide only).
    """

    note_id: str
    color: OutlineColor | None
    action: str
    opacity: float = OUTLINE_OPACITY
    edge_only: bool = True
    changes_geometry: bool = False
    margin: int = OUTLINE_MARGIN

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-friendly snapshot for tests and diagnostics."""
        payload: dict[str, Any] = {
            "note_id": self.note_id,
            "action": self.action,
            "opacity": self.opacity,
            "edge_only": self.edge_only,
            "changes_geometry": self.changes_geometry,
            "margin": self.margin,
        }
        if self.color is not None:
            payload["color"] = {
                "rgb": list(self.color.rgb),
                "hex_rgb": self.color.hex_rgb,
                "css_hex": self.color.css_hex,
                "source": self.color.source,
                "opacity": self.color.opacity,
            }
        return payload


@dataclass(frozen=True)
class OutlineCommand:
    """One injectable kitty remote-control argv list.

    Attributes:
        argv: Full command including ``kitty`` binary path or name.
        action: ``apply_colors`` / ``apply_margin`` / ``clear_colors`` /
            ``clear_margin``.
        changes_geometry: Always False for this feature.
    """

    argv: list[str]
    action: str
    changes_geometry: bool = False


@dataclass(frozen=True)
class OutlineSyncPlan:
    """Diff between desired and currently applied outline fingerprints.

    Attributes:
        to_apply: note_id → color that must be (re)applied.
        to_clear: note_ids whose outline must be removed.
    """

    to_apply: dict[str, OutlineColor]
    to_clear: list[str]


def resolve_outline_color(
    project_color: tuple[int, int, int] | None,
    phase: str | None,
    *,
    rate_limited: bool = False,
    focused: bool = False,
) -> OutlineColor:
    """Resolve phase, account and focus cues for one terminal outline.

    Interruption red takes precedence over selection and account cues until
    native resumed work clears the interruption. Other phases retain focus
    teal, followed by account RATE pink, then phase or project color.

    Parameters: project_color - optional project RGB; phase - lifecycle phase;
        rate_limited - account blocked; focused - terminal owns focus.
    Returns: resolved outline identity with the shared opacity.
    """
    print(f"project_color={project_color} phase={phase} rate_limited={rate_limited} focused={focused}")
    phase_key = (phase or "").strip().upper()
    source = "phase"
    if phase_key == "INTERRUPTED":
        hex_color = AGENT_PHASE_BADGE_COLORS[phase_key]
    elif focused:
        hex_color = FOCUSED_OUTLINE_HEX
        source = "focused"
    elif rate_limited:
        hex_color = RATE_LIMIT_OUTLINE_HEX
        source = "rate-limit"
    elif phase_key:
        hex_color = AGENT_PHASE_BADGE_COLORS.get(phase_key, AGENT_PHASE_BADGE_COLORS["UNKNOWN"])
    elif project_color is not None:
        rgb = tuple(max(0, min(255, int(channel))) for channel in project_color)
        result = OutlineColor(rgb=rgb, opacity=OUTLINE_OPACITY, source="project")
        print(result)
        return result
    else:
        hex_color = AGENT_PHASE_BADGE_COLORS["UNKNOWN"]
    rgb = tuple(bytes.fromhex(hex_color))
    result = OutlineColor(rgb=rgb, opacity=OUTLINE_OPACITY, source=source)
    print(result)
    return result


def rate_limited_outline_ids(banners: Mapping[str, Any] | None) -> set[str]:
    """Return the outline ids whose account is currently rate limited.

    The banner map published for the top-left corner label already covers
    every live terminal, and only a blocked account carries a countdown, so
    its ``limited`` flag is reused here instead of re-reading poller status.
    Banner objects predating that flag (or plain mappings from tests) simply
    report no limit.

    Args:
        banners: Optional outline_id → banner object/mapping as handed to
            :meth:`KittyOutlineSync.sync`.

    Returns:
        Set of outline ids to paint with the rate-limit border.
    """
    limited: set[str] = set()
    for outline_id, banner in (banners or {}).items():
        key = (outline_id or "").strip()
        if not key:
            continue
        if isinstance(banner, Mapping):
            flag = banner.get("limited", False)
        else:
            flag = getattr(banner, "limited", False)
        if bool(flag):
            limited.add(key)
    return limited


def frame_geometry_from_parent(
    parent_abs_x: int,
    parent_abs_y: int,
    parent_width: int,
    parent_height: int,
) -> tuple[int, int, int, int]:
    """Return the WM reparent parent box (includes CSD shadows — avoid for outlines).

    Kept for diagnostics/tests. Live outlines use
    :func:`frame_geometry_from_client_and_extents` so Super+T borders hug the
    visible window, not the drop-shadow bounding box.

    Args:
        parent_abs_x: Parent Absolute upper-left X.
        parent_abs_y: Parent Absolute upper-left Y.
        parent_width: Parent Width.
        parent_height: Parent Height.

    Returns:
        Parent box in root coordinates (shadow-inflated on Mutter).
    """
    return (
        int(parent_abs_x),
        int(parent_abs_y),
        max(1, int(parent_width)),
        max(1, int(parent_height)),
    )


def frame_geometry_from_xwininfo(
    *,
    absolute_x: int,
    absolute_y: int,
    relative_x: int,
    relative_y: int,
    width: int,
    height: int,
    right_extent: int | None = None,
    bottom_extent: int | None = None,
) -> tuple[int, int, int, int]:
    """Build outer frame ``(x, y, w, h)`` from *client* xwininfo fields.

    On this WM, Absolute is the **client** root position (not the frame).
    Relative is the client offset inside the frame, so::

        frame_origin = (absolute - relative)
        frame_size   = client_size + left + right / top + bottom

    Left/top extents equal Relative X/Y. Right/bottom must be supplied when
    known (from the parent frame or ``_NET_FRAME_EXTENTS``); when omitted,
    right defaults to left (``relative_x``) and bottom defaults to 0 so we
    never invent a fake bottom chrome.

    Args:
        absolute_x: Client Absolute upper-left X.
        absolute_y: Client Absolute upper-left Y.
        relative_x: Client Relative upper-left X (left chrome).
        relative_y: Client Relative upper-left Y (top chrome).
        width: Client width.
        height: Client height.
        right_extent: Optional right chrome width (defaults to ``relative_x``).
        bottom_extent: Optional bottom chrome height (defaults to 0).

    Returns:
        Outer frame box in root coordinates.
    """
    ax = int(absolute_x)
    ay = int(absolute_y)
    rx = max(0, int(relative_x))
    ry = max(0, int(relative_y))
    right = rx if right_extent is None else max(0, int(right_extent))
    bottom = 0 if bottom_extent is None else max(0, int(bottom_extent))
    return (
        ax - rx,
        ay - ry,
        max(1, int(width) + rx + right),
        max(1, int(height) + ry + bottom),
    )


def frame_geometry_from_client_and_extents(
    client_x: int,
    client_y: int,
    client_w: int,
    client_h: int,
    *,
    left: int = 0,
    right: int = 0,
    top: int = 0,
    bottom: int = 0,
) -> tuple[int, int, int, int]:
    """Expand client geometry by ``_NET_FRAME_EXTENTS`` (left,right,top,bottom)."""
    l = max(0, int(left))
    r = max(0, int(right))
    t = max(0, int(top))
    b = max(0, int(bottom))
    return (
        int(client_x) - l,
        int(client_y) - t,
        max(1, int(client_w) + l + r),
        max(1, int(client_h) + t + b),
    )


def outline_poll_seconds(max_refresh_hz: float) -> float:
    """Return the geometry poll interval for the highest connected refresh rate.

    Args:
        max_refresh_hz: Peak active monitor rate (e.g. 119.98). Clamped to a
            practical 30–144 Hz band so X11 isn't flooded on bogus values.

    Returns:
        Seconds between geometry polls (``1 / hz``).
    """
    hz = float(max_refresh_hz)
    if hz <= 0 or hz != hz:  # noqa: PLR0124 — NaN check
        hz = 60.0
    hz = max(30.0, min(hz, 144.0))
    return 1.0 / hz


# Floor for ``select`` when the poll interval has already elapsed: keep the
# loop responsive without spinning. Must stay well below outline_poll_seconds
# at 144 Hz (~6.9 ms) so it never becomes the effective poll rate.
OUTLINE_SELECT_MIN_TIMEOUT = 0.001


def outline_select_timeout(
    poll_seconds: float,
    elapsed_since_poll: float,
    *,
    min_timeout: float = OUTLINE_SELECT_MIN_TIMEOUT,
) -> float:
    """Return the ``select`` wait for one outline-helper loop iteration.

    Must never clamp to a large fixed floor (e.g. 50 ms) that overrides a
    monitor-matched ``poll_seconds`` (~8 ms at 120 Hz).

    Args:
        poll_seconds: Target geometry poll interval from
            :func:`outline_poll_seconds`.
        elapsed_since_poll: Seconds since the last geometry poll.
        min_timeout: Tiny positive floor when the next poll is due immediately
            (avoids a busy-spin ``select`` with timeout 0 in a tight loop).

    Returns:
        Seconds to pass to ``select.select``; always ``<= poll_seconds`` when
        ``elapsed_since_poll >= 0`` and ``poll_seconds > 0``.
    """
    poll = max(0.0, float(poll_seconds))
    if poll <= 0.0:
        return max(0.0, float(min_timeout))
    remaining = poll - max(0.0, float(elapsed_since_poll))
    if remaining <= 0.0:
        return max(0.0, min(float(min_timeout), poll))
    return remaining


def parse_xrandr_max_refresh_hz(xrandr_text: str) -> float:
    """Parse ``xrandr`` output for the highest starred (active) refresh rate.

    Args:
        xrandr_text: Full or partial ``xrandr --current`` text.

    Returns:
        Max Hz among modes marked with ``*``, or 60.0 when none found.
    """
    import re

    rates: list[float] = []
    # e.g. "3840x2160    119.98*+" or "59.98*"
    for match in re.finditer(r"(\d+(?:\.\d+)?)\s*\*", xrandr_text or ""):
        try:
            rates.append(float(match.group(1)))
        except ValueError:
            continue
    return max(rates) if rates else 60.0


def build_outline_spec(
    note_id: str,
    color: OutlineColor | None,
    *,
    preserve_spacing: bool = False,
) -> OutlineSpec:
    """Build an edge-only outline apply/clear description.

    Args:
        note_id: Stable in-progress note id.
        color: Color to apply, or ``None`` to clear the outline.
        preserve_spacing: Clear only Kitty's native border color, retaining the
            margin used by the helper's primary edge frame.

    Returns:
        An :class:`OutlineSpec` that never requests geometry changes.
    """
    normalized = (note_id or "").strip()
    if color is None:
        action = "hide" if preserve_spacing else "clear"
        return OutlineSpec(
            note_id=normalized,
            color=None,
            action=action,
            opacity=OUTLINE_OPACITY,
            edge_only=True,
            changes_geometry=False,
            margin=OUTLINE_MARGIN if preserve_spacing else 0,
        )
    return OutlineSpec(
        note_id=normalized,
        color=color,
        action="apply",
        opacity=color.opacity,
        edge_only=True,
        changes_geometry=False,
        margin=OUTLINE_MARGIN,
    )


def _match_clause(
    note_id: str,
    *,
    window_id: str | None = None,
) -> str:
    """Return the kitty ``--match`` expression for one note-linked window.

    Prefers ``id:`` when the outer Kitty window id is known (tmux-client
    path). Falls back to env match for tests / direct-env launches.
    """
    wid = (window_id or "").strip()
    if wid:
        return f"id:{wid}"
    return f"env:{PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID_ENV}={note_id}"


def _kitty_base(kitty: str, listen_on: str | None) -> list[str]:
    """Return the ``kitty @ [--to ADDR]`` prefix for remote control."""
    base = [kitty, "@"]
    address = (listen_on or "").strip()
    if address:
        base.extend(["--to", address])
    return base


def build_outline_commands(
    spec: OutlineSpec,
    *,
    kitty: str = "kitty",
    listen_on: str | None = DEFAULT_KITTY_LISTEN_ON,
    window_id: str | None = None,
) -> list[OutlineCommand]:
    """Build kitty remote-control commands for one outline apply/clear/hide.

    Commands only set border colors and a tiny internal margin. They never
    include resize/move verbs.

    Args:
        spec: Outline apply/clear description from :func:`build_outline_spec`.
        kitty: Path or name of the kitty binary.
        listen_on: Optional ``--to`` listen address; empty skips ``--to``.
        window_id: Optional kitty window id for ``--match id:…``.

    Returns:
        Ordered :class:`OutlineCommand` list ready for an injectable runner.
    """
    note_id = (spec.note_id or "").strip()
    if not note_id:
        return []
    base = _kitty_base(kitty, listen_on)
    match = _match_clause(note_id, window_id=window_id)
    commands: list[OutlineCommand] = []
    if spec.action in {"clear", "hide"} or spec.color is None:
        if spec.action != "hide":
            commands.append(
                OutlineCommand(
                    argv=[
                        *base,
                        "set-spacing",
                        "--match",
                        match,
                        "margin=0",
                    ],
                    action="clear_margin",
                    changes_geometry=False,
                )
            )
        commands.append(
            OutlineCommand(
                argv=[
                    *base,
                    "set-colors",
                    # Border colors only stick when --configured is set; without
                    # it kitty accepts the args (rc=0) but get-colors stays default.
                    "--configured",
                    "--match",
                    match,
                    # Kitty accepts none only for the active border. Its
                    # inactive and bell borders require actual colors.
                    "active_border_color=none",
                ],
                action="clear_colors",
                changes_geometry=False,
            )
        )
        return _assert_no_geometry(commands)

    css = spec.color.css_hex
    commands.append(
        OutlineCommand(
            argv=[
                *base,
                "set-colors",
                # Border colors only stick when --configured is set; without it
                # kitty accepts the args (rc=0) but get-colors stays default.
                "--configured",
                "--match",
                match,
                f"active_border_color={css}",
                f"inactive_border_color={css}",
                f"bell_border_color={css}",
            ],
            action="apply_colors",
            changes_geometry=False,
        )
    )
    commands.append(
        OutlineCommand(
            argv=[
                *base,
                "set-spacing",
                "--match",
                match,
                f"margin={int(spec.margin)}",
            ],
            action="apply_margin",
            changes_geometry=False,
        )
    )
    return _assert_no_geometry(commands)


def _assert_no_geometry(commands: list[OutlineCommand]) -> list[OutlineCommand]:
    """Raise if any command argv contains a geometry-changing verb."""
    for command in commands:
        for verb in _GEOMETRY_VERBS:
            if verb in command.argv:
                raise ValueError(f"outline command must not change geometry: {verb}")
    return commands


def environ_from_pid(pid: int) -> dict[str, str]:
    """Read ``/proc/<pid>/environ`` into a string map (best-effort).

    Args:
        pid: Process id to inspect.

    Returns:
        Decoded environment mapping, or empty on failure.
    """
    if not pid:
        return {}
    try:
        raw = Path(f"/proc/{int(pid)}/environ").read_bytes()
    except (OSError, ValueError):
        return {}
    env: dict[str, str] = {}
    for item in raw.split(b"\0"):
        if not item or b"=" not in item:
            continue
        key, value = item.split(b"=", 1)
        try:
            env[key.decode()] = value.decode(errors="replace")
        except Exception:
            continue
    return env


def list_tmux_client_pids(
    tmux_name: str,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    which: Callable[[str], str | None] | None = None,
) -> list[int]:
    """Return tmux client pids attached to ``tmux_name``.

    Args:
        tmux_name: Live ``acc-*`` session name.
        run: Injectable subprocess runner.
        which: Injectable executable lookup.

    Returns:
        Client process ids (may be empty).
    """
    name = (tmux_name or "").strip()
    if not name:
        return []
    executable_lookup = which or shutil.which
    tmux = executable_lookup("tmux")
    if not tmux:
        return []
    try:
        result = run(
            [tmux, "list-clients", "-t", name, "-F", "#{client_pid}"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode != 0:
        return []
    pids: list[int] = []
    for line in (result.stdout or "").splitlines():
        text = line.strip()
        if text.isdigit():
            pids.append(int(text))
    return pids


def resolve_platform_window_id(
    *,
    kitty: str,
    listen_on: str,
    window_id: str,
    kitty_pid: int = 0,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    which: Callable[[str], str | None] | None = None,
) -> int:
    """Resolve the X11 ``platform_window_id`` for one Kitty window.

    Prefers ``kitty @ ls`` JSON (authoritative). Falls back to
    ``xdotool search --pid`` when remote control fails.

    Args:
        kitty: Path to the kitty binary.
        listen_on: Kitty remote-control listen address.
        window_id: Kitty internal window id (string digits).
        kitty_pid: Outer Kitty process id for xdotool fallback.
        run: Injectable subprocess runner.
        which: Injectable executable lookup.

    Returns:
        Decimal X11 window id, or ``0`` when unknown.
    """
    if kitty and listen_on:
        try:
            result = run(
                [*_kitty_base(kitty, listen_on), "ls"],
                check=False,
                capture_output=True,
                text=True,
                timeout=2,
            )
        except (OSError, subprocess.TimeoutExpired):
            result = None
        if result is not None and getattr(result, "returncode", 1) == 0:
            try:
                payload = json.loads(result.stdout or "[]")
            except json.JSONDecodeError:
                payload = None
            if isinstance(payload, list):
                wanted = str(window_id).strip()
                for os_window in payload:
                    if not isinstance(os_window, dict):
                        continue
                    platform_id = int(os_window.get("platform_window_id") or 0)
                    if not platform_id:
                        continue
                    # Match any tab/window id inside this OS window.
                    for tab in os_window.get("tabs") or []:
                        if not isinstance(tab, dict):
                            continue
                        for win in tab.get("windows") or []:
                            if not isinstance(win, dict):
                                continue
                            if str(win.get("id", "")).strip() == wanted or not wanted:
                                return platform_id
                    # Single-window OS frames: use platform id even if id match
                    # failed (common when only one window exists).
                    if platform_id and not wanted:
                        return platform_id
                # Fallback: first OS window on this listen socket.
                for os_window in payload:
                    if isinstance(os_window, dict):
                        platform_id = int(os_window.get("platform_window_id") or 0)
                        if platform_id:
                            return platform_id

    if kitty_pid:
        executable_lookup = which or shutil.which
        xdotool = executable_lookup("xdotool")
        if xdotool:
            try:
                result = run(
                    [xdotool, "search", "--pid", str(int(kitty_pid))],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=2,
                )
            except (OSError, subprocess.TimeoutExpired):
                return 0
            if getattr(result, "returncode", 1) == 0:
                for line in (result.stdout or "").splitlines():
                    text = line.strip()
                    if text.isdigit():
                        return int(text)
    return 0


def resolve_kitty_targets_for_tmux(
    note_tmux: Mapping[str, str],
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    which: Callable[[str], str | None] | None = None,
    environ_for: Callable[[int], dict[str, str]] | None = None,
) -> list[KittyOutlineTarget]:
    """Resolve Kitty remote-control targets for note→tmux pairs.

    Mirrors Agent Command Center title updates: each attached tmux client
    exposes ``KITTY_WINDOW_ID`` and ``KITTY_LISTEN_ON`` on its process
    environment; those identify the outer OS window without env-matching the
    nested agent process.

    Args:
        note_tmux: note_id → live tmux session name.
        run: Injectable subprocess runner.
        which: Injectable executable lookup.
        environ_for: Injectable ``/proc`` environ reader (tests).

    Returns:
        One :class:`KittyOutlineTarget` per discoverable client window.
    """
    read_env = environ_for or environ_from_pid
    executable_lookup = which or shutil.which
    kitty = executable_lookup("kitty") or "kitty"
    targets: list[KittyOutlineTarget] = []
    seen: set[tuple[str, str, str]] = set()
    for note_id, tmux_name in note_tmux.items():
        nid = (note_id or "").strip()
        if not nid:
            continue
        for pid in list_tmux_client_pids(tmux_name, run=run, which=which):
            env = read_env(pid)
            window_id = (env.get("KITTY_WINDOW_ID") or "").strip()
            listen_on = (env.get("KITTY_LISTEN_ON") or "").strip()
            kitty_pid_raw = (env.get("KITTY_PID") or "").strip()
            kitty_pid = int(kitty_pid_raw) if kitty_pid_raw.isdigit() else 0
            if not window_id:
                continue
            if not listen_on:
                listen_on = DEFAULT_KITTY_LISTEN_ON
            key = (nid, listen_on, window_id)
            if key in seen:
                continue
            seen.add(key)
            platform_id = resolve_platform_window_id(
                kitty=kitty,
                listen_on=listen_on,
                window_id=window_id,
                kitty_pid=kitty_pid,
                run=run,
                which=which,
            )
            targets.append(
                KittyOutlineTarget(
                    note_id=nid,
                    listen_on=listen_on,
                    window_id=window_id,
                    platform_window_id=platform_id,
                    kitty_pid=kitty_pid,
                )
            )
    return targets


def plan_outline_sync(
    *,
    desired: Mapping[str, OutlineColor],
    applied: Mapping[str, str],
    border_hidden_ids: Collection[str] | None = None,
) -> OutlineSyncPlan:
    """Diff desired note→color map against applied fingerprints.

    Args:
        desired: note_id → resolved outline color for currently In Progress
            notes that should show an outline.
        applied: note_id → :meth:`OutlineColor.fingerprint` last successfully
            applied.
        border_hidden_ids: Note ids whose native Kitty border color is hidden
            while the helper paints the primary DONE outline.

    Returns:
        :class:`OutlineSyncPlan` with applies (new or changed) and clears
        (previously applied notes no longer desired).
    """
    to_apply: dict[str, OutlineColor] = {}
    hidden_ids = set(border_hidden_ids or ())
    for note_id, color in desired.items():
        key = (note_id or "").strip()
        if not key:
            continue
        fingerprint = color.fingerprint()
        if key in hidden_ids:
            fingerprint = f"{fingerprint}:native-hidden"
        if applied.get(key) != fingerprint:
            to_apply[key] = color
    # Clear anything previously applied that is no longer desired.
    to_clear = sorted(key for key in applied if key not in desired)
    return OutlineSyncPlan(to_apply=to_apply, to_clear=to_clear)


def _log(logger: Any, level: str, source: str, **params: Any) -> None:
    """Best-effort log through the centralized logger facade."""
    if logger is None:
        return
    sink = getattr(logger, level, None)
    if callable(sink):
        try:
            sink(source, **params)
        except Exception:  # pragma: no cover - logging must never raise
            return


def sync_kitty_outlines(
    *,
    notes: Sequence[OutlineNoteInput],
    phases: Mapping[str, str],
    applied: Mapping[str, str] | None = None,
    targets: Sequence[KittyOutlineTarget] | None = None,
    rate_limited: Collection[str] | None = None,
    focused_note_ids: Collection[str] | None = None,
    border_hidden_ids: Collection[str] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    which: Callable[[str], str | None] | None = None,
    listen_on: str | None = DEFAULT_KITTY_LISTEN_ON,
    logger: Any = None,
) -> dict[str, str]:
    """Apply/update/clear edge outlines for the current In Progress set.

    Safe for the agent-monitor background thread: subprocess failures are
    logged and never re-raised to the caller.

    Args:
        notes: Current In Progress notes with optional project colors.
        phases: note_id → phase string (``RUNNING``, ``DONE``, …).
        applied: Previously successful note_id → fingerprint map (mutated
            copy returned).
        targets: Optional resolved Kitty windows (listen_on + window_id). When
            empty/None, falls back to env match on ``listen_on`` (tests).
        rate_limited: Optional note_ids whose account is blocked by a rate
            limit; those borders turn red regardless of phase.
        focused_note_ids: Optional note ids with an X11-focused Kitty target;
            their border uses the teal selection color.
        border_hidden_ids: Optional note ids whose redundant native Kitty
            border should be hidden while the helper owns the primary outline.
        run: Injectable subprocess runner.
        which: Injectable executable lookup (defaults to :func:`shutil.which`).
        listen_on: Fallback kitty remote-control listen address.
        logger: Centralized project logger (``info``/``warn``/``error``).

    Returns:
        Updated note_id → fingerprint map reflecting successful applies. Failed
        applies leave the previous fingerprint (or omit the note) so the next
        poll retries.
    """
    previous = dict(applied or {})
    executable_lookup = which or shutil.which
    kitty = executable_lookup("kitty")
    if not kitty:
        _log(logger, "warn", "kitty_outline.py:sync_no_kitty")
        return previous

    # Only outline In Progress notes that the monitor has linked to a live
    # agent (present in ``phases``). Unlinked rows clear on the next plan.
    desired: dict[str, OutlineColor] = {}
    limited_ids = set(rate_limited or ())
    focused_ids = set(focused_note_ids or ())
    hidden_ids = set(border_hidden_ids or ())
    for note in notes:
        note_id = (note.note_id or "").strip()
        if not note_id or note_id not in phases:
            continue
        desired[note_id] = resolve_outline_color(
            note.project_color,
            phases.get(note_id),
            rate_limited=note_id in limited_ids,
            focused=note_id in focused_ids,
        )

    targets_by_note: dict[str, list[KittyOutlineTarget]] = {}
    for target in targets or ():
        targets_by_note.setdefault(target.note_id, []).append(target)

    plan = plan_outline_sync(
        desired=desired, applied=previous, border_hidden_ids=hidden_ids
    )
    next_applied = dict(previous)
    # Live callers pass ``targets`` (possibly empty). Only use the env-match
    # fallback when targets was omitted entirely (unit tests / direct harness).
    allow_env_fallback = targets is None

    for note_id in plan.to_clear:
        note_targets = list(targets_by_note.get(note_id) or [])
        if not note_targets:
            if allow_env_fallback:
                note_targets = previous_targets_fallback(note_id, listen_on)
            else:
                # No real socket to hit — drop applied state without spam.
                next_applied.pop(note_id, None)
                _log(
                    logger,
                    "info",
                    "kitty_outline.py:outline_cleared",
                    note_id=note_id,
                    reason="no_target",
                )
                continue
        # Skip known-dead shared default when a real listen was never resolved.
        note_targets = [
            t
            for t in note_targets
            if (t.listen_on or "").strip()
            and not (
                (t.listen_on or "").strip() == DEFAULT_KITTY_LISTEN_ON
                and not (t.window_id or "").strip()
                and not t.platform_window_id
            )
        ]
        if not note_targets:
            next_applied.pop(note_id, None)
            continue
        spec = build_outline_spec(note_id, None)
        ok = _run_outline_for_note(
            spec,
            kitty=kitty,
            note_targets=note_targets,
            fallback_listen_on=None if not allow_env_fallback else listen_on,
            run=run,
            logger=logger,
        )
        if ok:
            next_applied.pop(note_id, None)
            _log(
                logger,
                "info",
                "kitty_outline.py:outline_cleared",
                note_id=note_id,
            )

    for note_id, color in plan.to_apply.items():
        hidden = note_id in hidden_ids
        spec = (
            build_outline_spec(note_id, None, preserve_spacing=True)
            if hidden else build_outline_spec(note_id, color)
        )
        note_targets = list(targets_by_note.get(note_id) or [])
        if not note_targets:
            if allow_env_fallback:
                note_targets = previous_targets_fallback(note_id, listen_on)
            else:
                # Frames are the primary outline; missing kitty remote is idle.
                _log(
                    logger,
                    "info",
                    "kitty_outline.py:outline_no_target",
                    note_id=note_id,
                )
                continue
        # Prefer targets that look like real per-process listen sockets.
        real_targets = [
            t
            for t in note_targets
            if (t.listen_on or "").strip()
            and (t.listen_on or "").strip() != DEFAULT_KITTY_LISTEN_ON
        ]
        if real_targets:
            note_targets = real_targets
        elif not allow_env_fallback:
            # Live path: refuse the shared dead default that always connection-refuses.
            _log(
                logger,
                "info",
                "kitty_outline.py:outline_skip_dead_default_listen",
                note_id=note_id,
            )
            continue
        ok = _run_outline_for_note(
            spec,
            kitty=kitty,
            note_targets=note_targets,
            fallback_listen_on=None if not allow_env_fallback else listen_on,
            run=run,
            logger=logger,
        )
        if ok:
            fingerprint = color.fingerprint()
            if hidden:
                fingerprint = f"{fingerprint}:native-hidden"
            next_applied[note_id] = fingerprint
            _log(
                logger,
                "info",
                "kitty_outline.py:outline_applied",
                note_id=note_id,
                color_source=color.source,
                hex_rgb=color.hex_rgb,
                css_hex=color.css_hex,
                opacity=color.opacity,
                native_border_hidden=hidden,
                target_count=len(note_targets),
                platform_window_ids=[
                    t.platform_window_id for t in note_targets if t.platform_window_id
                ],
            )

    return next_applied


def previous_targets_fallback(
    note_id: str, listen_on: str | None
) -> list[KittyOutlineTarget]:
    """Env-match fallback target when no tmux/Kitty window id is known."""
    return [
        KittyOutlineTarget(
            note_id=note_id,
            listen_on=(listen_on or DEFAULT_KITTY_LISTEN_ON),
            window_id="",  # triggers env: match
            platform_window_id=0,
            kitty_pid=0,
        )
    ]


def resolve_session_display_env(
    *,
    environ_for: Callable[[int], dict[str, str]] | None = None,
) -> dict[str, str]:
    """Return DISPLAY/XAUTHORITY from a live GUI process when unset.

    The ACC tracker monitor often runs under systemd/tmux without a display.
    Outline helpers need the user's graphical session; borrow DISPLAY and
    XAUTHORITY from an attached Kitty client when the current environment
    lacks them.

    Args:
        environ_for: Injectable ``/proc/<pid>/environ`` reader (tests).

    Returns:
        Mapping with zero or more of ``DISPLAY`` / ``XAUTHORITY``.
    """
    read_env = environ_for or environ_from_pid
    found: dict[str, str] = {}
    for key in ("DISPLAY", "XAUTHORITY"):
        value = (os.environ.get(key) or "").strip()
        if value:
            found[key] = value
    if found.get("DISPLAY") and found.get("XAUTHORITY"):
        return found
    try:
        result = subprocess.run(
            ["pgrep", "-u", str(os.getuid()), "-x", "kitty"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return found
    if result.returncode != 0:
        return found
    for line in (result.stdout or "").splitlines()[:12]:
        text = line.strip()
        if not text.isdigit():
            continue
        env = read_env(int(text))
        display = (env.get("DISPLAY") or "").strip()
        xauth = (env.get("XAUTHORITY") or "").strip()
        if display and "DISPLAY" not in found:
            found["DISPLAY"] = display
        if xauth and "XAUTHORITY" not in found:
            found["XAUTHORITY"] = xauth
        if found.get("DISPLAY") and found.get("XAUTHORITY"):
            break
    return found


def _find_outline_helper_interpreter(
    which: Callable[[str], str | None] | None = None,
) -> str | None:
    """Return a Python that can run the X11 outline helper (ctypes + libX11).

    Prefers system ``/usr/bin/python3`` over the uv venv. The helper no longer
    needs PyGObject — only libX11 via ctypes.
    """
    executable_lookup = which or shutil.which
    candidates: list[str] = []
    for name in _PYTHON_CANDIDATES:
        found = (
            executable_lookup(name)
            if "/" not in name
            else (name if Path(name).exists() else None)
        )
        if found:
            candidates.append(found)
    for interpreter in candidates:
        try:
            result = subprocess.run(
                [
                    interpreter,
                    "-c",
                    "import ctypes,ctypes.util; assert ctypes.util.find_library('X11')",
                ],
                check=False,
                capture_output=True,
                timeout=3,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0:
            return interpreter
    return None


class OutlineFrameController:
    """Drive the system-Python GTK edge-frame helper over stdin.

    Args:
        spawn: Optional factory returning a started ``Popen`` with stdin pipe.
        logger: Centralized project logger.
    """

    def __init__(
        self,
        *,
        spawn: Callable[[], subprocess.Popen[Any]] | None = None,
        logger: Any = None,
    ) -> None:
        """Store the spawn factory and logger; the helper starts lazily on first write.

        Parameters: self - the frame controller; spawn - optional helper
            process factory; logger - project logger.

        Returns: None.
        """
        print(f"self={object.__repr__(self)} spawn={spawn} logger={logger}")
        self._logger = logger
        self._spawn = spawn or self._default_spawn
        self._process: subprocess.Popen[Any] | None = None
        self._lock = threading.Lock()
        self._active: set[str] = set()
        # note_id → last sent top-left banner fingerprint.
        self._labels: dict[str, str] = {}
        # note_id → last sent CLICKABLE token ("1"/"0").
        self._clickables: dict[str, str] = {}
        # note_id → last sent top-right activity-age fingerprint.
        self._ages: dict[str, str] = {}
        # note_id → last sent tags-box fingerprint.
        self._tags: dict[str, str] = {}
        self._workflows: dict[str, str] = {}
        self._progress: dict[str, str] = {}
        print(None)

    def _default_spawn(self) -> subprocess.Popen[Any]:
        """Spawn the X11 outline helper process with a pipe-connected stdin."""
        interpreter = _find_outline_helper_interpreter()
        if interpreter is None:
            raise RuntimeError("No Python with libX11 (ctypes) found for outline helper")
        helper_path = Path(__file__).resolve().with_name("kitty_outline_helper.py")
        if not helper_path.is_file():
            raise RuntimeError(f"outline helper missing: {helper_path}")
        env = dict(os.environ)
        # Prefer the installed scripts directory so flat imports resolve.
        scripts_dir = str(helper_path.parent)
        env["PYTHONPATH"] = (
            scripts_dir
            if not env.get("PYTHONPATH")
            else f"{scripts_dir}{os.pathsep}{env['PYTHONPATH']}"
        )
        # Tracker monitor often lacks DISPLAY; inherit from live Kitty clients.
        for key, value in resolve_session_display_env().items():
            env.setdefault(key, value)
        _log(
            self._logger,
            "info",
            "kitty_outline.py:frame_helper_spawn",
            interpreter=interpreter,
            helper=str(helper_path),
            backend="x11-simple-window",
            display=env.get("DISPLAY", ""),
        )
        return subprocess.Popen(
            [interpreter, str(helper_path)],
            cwd=scripts_dir,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )

    def _ensure(self) -> TextIO | None:
        """Return the helper's stdin, restarting the helper when it is not running.

        Parameters: self - the frame controller.

        Returns: the helper stdin, or None when the helper cannot start.
        """
        print(f"self={object.__repr__(self)}")
        with self._lock:
            if self._process is None or self._process.poll() is not None:
                try:
                    self._process = self._spawn()
                    # A new helper has no prior frame or label state. Send all
                    # desired sources again on this sync, including workflow
                    # and the CLICKABLE banner flags (the fresh helper has not
                    # grabbed any CX banner yet).
                    self._active.clear()
                    self._labels.clear()
                    self._clickables.clear()
                    self._ages.clear()
                    self._tags.clear()
                    self._workflows.clear()
                    self._progress.clear()
                except Exception as error:
                    _log(
                        self._logger,
                        "warn",
                        "kitty_outline.py:frame_helper_spawn_failed",
                        error=str(error),
                    )
                    self._process = None
                    print(None)
                    return None
            stdin = self._process.stdin
            print(stdin)
            return stdin

    def upsert(
        self,
        note_id: str,
        x11_window_id: int,
        color: OutlineColor,
        *,
        thickness: int = OUTLINE_THICKNESS,
    ) -> bool:
        """Create or update the visible edge frame for one note window."""
        if not note_id or not x11_window_id:
            return False
        line = build_frame_upsert_line(
            note_id, x11_window_id, color, thickness=thickness
        )
        ok = self._write(line)
        if ok:
            self._active.add(note_id)
        return ok

    def label(self, note_id: str, timer: Any | None) -> bool:
        """Set or clear the shared CX/rate-limit banner for one note window.

        Unchanged banners are not re-sent: the helper keeps ticking the
        countdown from the deadline it already has.

        Args:
            note_id: Stable outline id.
            timer: Banner-like object, or None to clear.

        Returns:
            True when a line was written or the banner was already current.
        """
        if not note_id:
            return False
        fingerprint = timer.fingerprint() if timer is not None else ""
        if self._labels.get(note_id, "") == fingerprint:
            return True
        ok = self._write(build_frame_label_line(note_id, timer))
        if ok:
            if timer is None:
                self._labels.pop(note_id, None)
            else:
                self._labels[note_id] = fingerprint
        return ok

    def clickable(self, note_id: str, enabled: bool) -> bool:
        """Set whether one note's top-left CX banner accepts failover clicks.

        Unchanged tokens are not re-sent.

        Args:
            note_id: Stable outline id.
            enabled: True to grab and record left-clicks (plain or Alt, both
            single-console) on the banner.

        Returns:
            True when a line was written or the state was already current.
        """
        if not note_id:
            return False
        token = "1" if enabled else "0"
        if self._clickables.get(note_id) == token:
            return True
        ok = self._write(build_frame_clickable_line(note_id, enabled))
        if ok:
            if enabled:
                self._clickables[note_id] = token
            else:
                self._clickables.pop(note_id, None)
        return ok

    def age(self, note_id: str, age: Any | None) -> bool:
        """Set or clear the grey top-right activity age for one note window.

        Unchanged ages are not re-sent: the helper keeps re-rendering ``N ago``
        from the instant it already has.

        Args:
            note_id: Stable outline id.
            age: An age-like object with ``since`` and ``rgb``, or None to clear.

        Returns:
            True when a line was written or the label was already current.
        """
        if not note_id:
            return False
        fingerprint = age.fingerprint() if age is not None else ""
        if self._ages.get(note_id, "") == fingerprint:
            return True
        ok = self._write(build_frame_age_line(note_id, age))
        if ok:
            if age is None:
                self._ages.pop(note_id, None)
            else:
                self._ages[note_id] = fingerprint
        return ok

    def tags(self, note_id: str, tags: Any | None) -> bool:
        """Set or clear the tags box left of the top-right age label.

        Unchanged names are not re-sent. An empty name list is treated as a
        clear so the helper frees the width.

        Args:
            note_id: Stable outline id.
            tags: Banner-like object with ``names``/``fingerprint``, or None
                to clear.

        Returns:
            True when a line was written or the box was already current.
        """
        if not note_id:
            return False
        payload = tags
        fingerprint = ""
        if payload is not None:
            text_fn = getattr(payload, "text", None)
            text = str(text_fn() or "").strip() if callable(text_fn) else ""
            names = tuple(getattr(payload, "names", ()) or ())
            if not text and not any(str(name).strip() for name in names):
                payload = None
            else:
                fingerprint = (
                    payload.fingerprint()
                    if hasattr(payload, "fingerprint")
                    else text
                )
        if self._tags.get(note_id, "") == fingerprint:
            return True
        ok = self._write(build_frame_tags_line(note_id, payload))
        if ok:
            logger = getattr(self, "_logger", None)
            if payload is None:
                self._tags.pop(note_id, None)
                _log(
                    logger,
                    "info",
                    f"kitty_outline.py:tags_cleared note_id={note_id}",
                )
            else:
                self._tags[note_id] = fingerprint
                count = len(getattr(payload, "names", ()) or ())
                _log(
                    logger,
                    "info",
                    f"kitty_outline.py:tags_set note_id={note_id} count={count}",
                )
        return ok

    def workflow(self, note_id: str, project_path: str) -> bool:
        """Set the plan source once; the helper watches file updates locally."""
        if not note_id:
            return False
        project = (project_path or "").strip()
        if self._workflows.get(note_id, "") == project:
            return True
        ok = self._write(build_frame_workflow_line(note_id, project))
        if ok:
            if project:
                self._workflows[note_id] = project
            else:
                self._workflows.pop(note_id, None)
        return ok

    def progress(self, note_id: str, in_progress: bool) -> bool:
        """Tell the helper whether one window still receives a display id.

        Parameters: self - the frame controller; note_id - stable outline id;
            in_progress - False for a finished window.

        Returns: True when the line was written or was already current.
        """
        print(
            f"self={object.__repr__(self)} note_id={note_id} "
            f"in_progress={in_progress}"
        )
        if not note_id:
            print(False)
            return False
        token = "1" if in_progress else "0"
        if self._progress.get(note_id) == token:
            print(True)
            return True
        ok = self._write(build_frame_progress_line(note_id, in_progress))
        if ok:
            self._progress[note_id] = token
        print(ok)
        return ok

    def remove(self, note_id: str) -> bool:
        """Remove the edge frame for one note.

        Parameters: self - the frame controller; note_id - stable outline id.

        Returns: True when the remove line was written.
        """
        print(f"self={object.__repr__(self)} note_id={note_id}")
        ok = self._write(build_frame_remove_line(note_id))
        if ok:
            self._active.discard(note_id)
            self._labels.pop(note_id, None)
            self._clickables.pop(note_id, None)
            self._ages.pop(note_id, None)
            self._tags.pop(note_id, None)
            self._workflows.pop(note_id, None)
            self._progress.pop(note_id, None)
        print(ok)
        return ok

    def clear(self) -> bool:
        """Remove every edge frame.

        Parameters: self - the frame controller.

        Returns: True when the clear line was written.
        """
        print(f"self={object.__repr__(self)}")
        ok = self._write("CLEAR")
        if ok:
            self._active.clear()
            self._labels.clear()
            self._clickables.clear()
            self._ages.clear()
            self._tags.clear()
            self._workflows.clear()
            self._progress.clear()
        print(ok)
        return ok

    def sync_desired(
        self,
        desired: Mapping[str, tuple[int, OutlineColor]],
        timers: Mapping[str, Any] | None = None,
        ages: Mapping[str, Any] | None = None,
        tags: Mapping[str, Any] | None = None,
        workflow_projects: Mapping[str, str] | None = None,
        progress: Mapping[str, bool] | None = None,
        clickable_labels: Collection[str] | None = None,
    ) -> None:
        """Apply frames for desired note→(x11_id, color); remove the rest.

        Args:
            desired: note_id → (platform_window_id, outline color).
            timers: Optional note_id → static identity and/or rate-limit banner
                drawn at the top-left corner. Missing ids are cleared.
            ages: Optional note_id → grey last-activity label drawn at the
                top-right corner. Missing ids are cleared.
            tags: Optional note_id → catalog display-name box drawn immediately
                left of the age label. Missing ids are cleared.
            workflow_projects: Optional note_id → launch directory whose plan
                the helper reads and renders. Missing ids clear the panel.
            progress: Optional note_id → whether the window is still in
                progress. Sent before the frame so a finished window is not
                numbered. Missing maps leave the helper's previous flag.
            clickable_labels: Optional outline ids whose top-left CX banner
                accepts failover clicks. Missing ids clear the click target.

        Parameters: self - the frame controller; desired - note id to window
            and color; timers - CX banners; ages - activity labels; tags -
            tag boxes; workflow_projects - plan paths; progress - in-progress
            flags; clickable_labels - clickable CX banner ids.

        Returns: None.
        """
        print(
            f"self={object.__repr__(self)} desired={desired} timers={timers} "
            f"ages={ages} tags={tags} workflow_projects={workflow_projects} "
            f"progress={progress} clickable_labels={clickable_labels}"
        )
        clickable = set(clickable_labels or ())
        for note_id, (x11_id, color) in desired.items():
            if progress is not None:
                self.progress(note_id, bool(progress.get(note_id, False)))
            self.upsert(note_id, x11_id, color)
            self.label(note_id, (timers or {}).get(note_id))
            self.clickable(note_id, note_id in clickable)
            self.age(note_id, (ages or {}).get(note_id))
            self.tags(note_id, (tags or {}).get(note_id))
            self.workflow(note_id, (workflow_projects or {}).get(note_id, ""))
        for note_id in list(self._active - set(desired)):
            self.remove(note_id)
        print(None)

    def _write(self, line: str) -> bool:
        """Write one helper command line, returning False when the pipe is unusable."""
        stdin = self._ensure()
        if stdin is None:
            return False
        try:
            stdin.write(line.rstrip("\n") + "\n")
            stdin.flush()
            return True
        except (BrokenPipeError, OSError) as error:
            _log(
                self._logger,
                "warn",
                "kitty_outline.py:frame_helper_write_failed",
                error=str(error),
                line=line[:80],
            )
            with self._lock:
                self._process = None
            return False

    def close(self) -> None:
        """Ask the helper to quit and drop the process handle."""
        try:
            self._write("QUIT")
        except Exception:
            pass
        with self._lock:
            process = self._process
            self._process = None
        if process is not None:
            try:
                process.terminate()
            except Exception:
                pass


def _run_outline_for_note(
    spec: OutlineSpec,
    *,
    kitty: str,
    note_targets: Sequence[KittyOutlineTarget],
    fallback_listen_on: str | None,
    run: Callable[..., subprocess.CompletedProcess[str]],
    logger: Any,
) -> bool:
    """Apply one outline spec to every resolved target for a note.

    Returns True when at least one target applied successfully, or when every
    target reported a soft no-match (idle-safe). Hard failures return False so
    the next poll retries.
    """
    if not note_targets:
        if fallback_listen_on is None:
            return False
        note_targets = previous_targets_fallback(spec.note_id, fallback_listen_on)
    any_hard_ok = False
    any_attempt = False
    for target in note_targets:
        any_attempt = True
        ok = _run_outline_spec(
            spec,
            kitty=kitty,
            listen_on=target.listen_on,
            window_id=target.window_id,
            run=run,
            logger=logger,
        )
        if ok:
            any_hard_ok = True
    if not any_attempt:
        return False
    return any_hard_ok


def _run_outline_spec(
    spec: OutlineSpec,
    *,
    kitty: str,
    listen_on: str | None,
    window_id: str | None,
    run: Callable[..., subprocess.CompletedProcess[str]],
    logger: Any,
) -> bool:
    """Execute remote-control commands for one spec; log failures, never raise.

    Args:
        spec: Apply or clear description.
        kitty: Absolute path to the kitty binary.
        listen_on: Optional listen address.
        window_id: Optional kitty window id for ``id:`` matching.
        run: Subprocess runner.
        logger: Centralized logger.

    Returns:
        ``True`` when every command returned exit status 0 (or soft no-match).
    """
    commands = build_outline_commands(
        spec, kitty=kitty, listen_on=listen_on, window_id=window_id
    )
    if not commands:
        return False
    real_success = False
    saw_no_match = False
    for command in commands:
        if command.changes_geometry:
            _log(
                logger,
                "error",
                "kitty_outline.py:geometry_command_blocked",
                argv=command.argv,
            )
            return False
        try:
            result = run(
                command.argv,
                check=False,
                capture_output=True,
                text=True,
                timeout=2,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            _log(
                logger,
                "warn",
                "kitty_outline.py:outline_command_failed",
                note_id=spec.note_id,
                action=command.action,
                error=str(error),
            )
            return False
        if getattr(result, "returncode", 1) != 0:
            stderr = (getattr(result, "stderr", None) or "")[:200]
            # No matching OS window is idle-safe (note linked but kitty gone).
            # For apply: do not count as success so a later window still gets
            # outlined. For clear: treat as success so we stop retrying every poll.
            if _is_no_match_stderr(stderr):
                saw_no_match = True
                _log(
                    logger,
                    "info",
                    "kitty_outline.py:outline_no_matching_window",
                    note_id=spec.note_id,
                    action=command.action,
                    outline_action=spec.action,
                )
                continue
            _log(
                logger,
                "warn",
                "kitty_outline.py:outline_command_nonzero",
                note_id=spec.note_id,
                action=command.action,
                returncode=getattr(result, "returncode", None),
                stderr=stderr,
            )
            return False
        real_success = True
    if real_success:
        return True
    # Window already gone: clearing is complete; applying must retry later.
    return saw_no_match and spec.action == "clear"


def _is_no_match_stderr(stderr: str) -> bool:
    """Return True when kitty reports no windows matched the env clause."""
    text = (stderr or "").lower()
    return (
        "no matches" in text
        or "no matching" in text
        or "matched 0" in text
        or "0 windows" in text
    )


def active_x11_window_id(
    *, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
) -> int | None:
    """Return the X11 window with keyboard focus, or ``None`` when unavailable.

    Args:
        run: Injectable subprocess runner used to query the EWMH active-window
            property. Callers run this helper from ACC's monitor worker.
    """
    try:
        result = run(
            ["xprop", "-root", "_NET_ACTIVE_WINDOW"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if getattr(result, "returncode", 1) != 0:
        return None
    match = re.search(
        r"window id # (0x[0-9a-fA-F]+)",
        str(getattr(result, "stdout", "") or ""),
    )
    if match is None:
        return None
    try:
        window_id = int(match.group(1), 16)
    except ValueError:
        return None
    return window_id or None


class KittyOutlineSync:
    """Stateful continuous outline sync for the agent-monitor poll path.

    Holds the last successful fingerprint map so each poll only applies
    changes. All I/O stays on the caller thread (monitor daemon). Visible
    edge frames are drawn by :class:`OutlineFrameController` (system GTK);
    kitty border colors remain a secondary remote-control hint.

    Args:
        run: Injectable subprocess runner.
        which: Injectable executable lookup.
        listen_on: Kitty remote-control listen address.
        logger: Centralized project logger.
        read_notes: Optional callback returning current
            :class:`OutlineNoteInput` rows (In Progress + project colors).
        frame_controller: Optional prebuilt frame controller (tests).
    """

    def __init__(
        self,
        *,
        run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
        which: Callable[[str], str | None] | None = None,
        listen_on: str | None = DEFAULT_KITTY_LISTEN_ON,
        logger: Any = None,
        read_notes: Callable[[], Sequence[OutlineNoteInput]] | None = None,
        environ_for: Callable[[int], dict[str, str]] | None = None,
        frame_controller: OutlineFrameController | None = None,
    ) -> None:
        """Store injected collaborators; see the class docstring for each argument."""
        self._run = run
        self._which = which
        self._listen_on = listen_on
        self._logger = logger
        self._read_notes = read_notes
        self._environ_for = environ_for
        self._applied: dict[str, str] = {}
        self._frames = frame_controller or OutlineFrameController(logger=logger)

    @property
    def applied(self) -> dict[str, str]:
        """Return a copy of the last successful note_id → fingerprint map."""
        return dict(self._applied)

    def sync(
        self,
        *,
        notes: Sequence[OutlineNoteInput] | None = None,
        phases: Mapping[str, str],
        note_tmux: Mapping[str, str] | None = None,
        targets: Sequence[KittyOutlineTarget] | None = None,
        rate_limit_timers: Mapping[str, Any] | None = None,
        activity_ages: Mapping[str, Any] | None = None,
        note_tags: Mapping[str, Any] | None = None,
        workflow_projects: Mapping[str, str] | None = None,
        focused_window_id: int | None = None,
        completion_ids: Mapping[str, str] | None = None,
        clickable_labels: Collection[str] | None = None,
    ) -> dict[str, str]:
        """Sync outlines to match the current In Progress notes and phases.

        Args:
            notes: Current In Progress notes with optional project colors. When
                ``None``, uses the ``read_notes`` callback if configured.
            phases: note_id → phase string from the latest monitor snapshot.
            note_tmux: Optional note_id → live tmux session name used to resolve
                outer Kitty window ids via attached clients.
            targets: Optional pre-resolved Kitty targets (tests); when omitted,
                derived from ``note_tmux`` when provided.
            rate_limit_timers: Optional note_id → composed identity/rate-limit
                banner rendered at the top-left corner of the agent terminal.
            activity_ages: Optional note_id → grey ``N ago`` last-activity
                label rendered at the top-right corner, left of the window's
                minimize/maximize/close buttons.
            note_tags: Optional note_id → catalog display-name box drawn
                immediately left of the age label. Missing ids hide the box.
            workflow_projects: Optional note_id → launch project directory or
                explicit session plan file shown beneath the window controls.
            completion_ids: Durable DONE timestamps for the once-only glow.
            focused_window_id: Optional X11 focus id override for tests or
                callers that already sampled the active window. When omitted,
                this monitor worker probes the active X11 window itself.
            clickable_labels: Optional outline ids whose top-left CX banner
                accepts failover clicks (``CLICKABLE`` protocol lines).

        Returns:
            Updated applied fingerprint map (also stored on ``self``).

        Parameters: self - the outline syncer; notes - in-progress notes;
            phases - note id to phase; note_tmux - note id to tmux name;
            targets - resolved kitty windows; rate_limit_timers - CX banners;
            activity_ages - age labels; note_tags - tag boxes;
            workflow_projects - plan paths; focused_window_id - focused X11
            window; completion_ids - done timestamps;
            clickable_labels - clickable CX banner ids.

        Returns: the applied fingerprint map.
        """
        print(
            f"self={object.__repr__(self)} notes={notes} phases={phases} "
            f"note_tmux={note_tmux} targets={targets} "
            f"rate_limit_timers={rate_limit_timers} activity_ages={activity_ages} "
            f"note_tags={note_tags} workflow_projects={workflow_projects} "
            f"focused_window_id={focused_window_id} completion_ids={completion_ids} "
            f"clickable_labels={clickable_labels}"
        )
        resolved_notes: Sequence[OutlineNoteInput]
        if notes is not None:
            resolved_notes = notes
        elif self._read_notes is not None:
            try:
                resolved_notes = list(self._read_notes())
            except Exception as error:  # pragma: no cover - defensive boundary
                _log(
                    self._logger,
                    "warn",
                    "kitty_outline.py:read_notes_failed",
                    error=str(error),
                )
                resolved_notes = []
        else:
            resolved_notes = []

        resolved_targets: Sequence[KittyOutlineTarget] | None = targets
        if resolved_targets is None and note_tmux:
            try:
                resolved_targets = resolve_kitty_targets_for_tmux(
                    note_tmux,
                    run=self._run,
                    which=self._which,
                    environ_for=self._environ_for,
                )
            except Exception as error:  # pragma: no cover - defensive boundary
                _log(
                    self._logger,
                    "warn",
                    "kitty_outline.py:resolve_targets_failed",
                    error=str(error),
                )
                resolved_targets = []

        # Resolve account-limit banners once, then mark whichever live Kitty
        # platform window currently owns X11 focus.
        limited_ids = rate_limited_outline_ids(rate_limit_timers)
        if focused_window_id is None and resolved_targets:
            focused_window_id = active_x11_window_id(run=self._run)
        focused_note_ids = {
            (target.note_id or "").strip()
            for target in resolved_targets or ()
            if focused_window_id
            and int(target.platform_window_id or 0) == focused_window_id
            and (target.note_id or "").strip()
        }

        # Visible edge frames (true RGBA) — primary user-facing outline.
        frame_desired: dict[str, tuple[int, OutlineColor]] = {}
        notes_by_id = {
            (note.note_id or "").strip(): note for note in resolved_notes
        }
        for target in resolved_targets or ():
            note_id = (target.note_id or "").strip()
            if not note_id or note_id not in phases:
                continue
            if not target.platform_window_id:
                continue
            note = notes_by_id.get(note_id)
            project_color = note.project_color if note is not None else None
            color = resolve_outline_color(
                project_color,
                phases.get(note_id),
                rate_limited=note_id in limited_ids,
                focused=note_id in focused_note_ids,
            )
            if note_id not in limited_ids:
                color = replace(color, completion_id=(completion_ids or {}).get(note_id, ""))
            frame_desired[note_id] = (int(target.platform_window_id), color)
        try:
            previous_frames = getattr(self, "_frame_fingerprint", None)
            fingerprint = tuple(
                sorted(
                    (note_id, x11, color.fingerprint())
                    for note_id, (x11, color) in frame_desired.items()
                )
            )
            progress_flags = {
                note_id: str(phases.get(note_id) or "").strip().upper() != "DONE"
                for note_id in frame_desired
            }
            self._frames.sync_desired(
                frame_desired, rate_limit_timers, activity_ages, note_tags,
                workflow_projects,
                progress=progress_flags,
                clickable_labels=clickable_labels,
            )
            if fingerprint != previous_frames:
                self._frame_fingerprint = fingerprint
                _log(
                    self._logger,
                    "info",
                    "kitty_outline.py:frames_synced",
                    count=len(frame_desired),
                    note_ids=sorted(frame_desired),
                    rate_limited=sorted(limited_ids),
                    focused_note_ids=sorted(focused_note_ids),
                    focused_window_id=focused_window_id,
                    thickness=OUTLINE_THICKNESS,
                    opacity=OUTLINE_OPACITY,
                    platform_window_ids=[
                        frame_desired[n][0] for n in sorted(frame_desired)
                    ],
                )
        except Exception as error:  # pragma: no cover - defensive boundary
            _log(
                self._logger,
                "warn",
                "kitty_outline.py:frames_sync_failed",
                error=str(error),
            )

        # Secondary: kitty border colors only when real per-process listen
        # targets exist (never spam the shared dead default socket). For DONE,
        # the helper owns the visible edge so Kitty's native green line cannot
        # remain alongside its green completion pulse.
        hidden_border_ids = {
            note_id
            for note_id, (_, color) in frame_desired.items()
            if color.source == "phase"
            and (phases.get(note_id) or "").strip().upper() == "DONE"
        }
        self._applied = sync_kitty_outlines(
            notes=resolved_notes,
            phases=phases,
            applied=self._applied,
            targets=resolved_targets if resolved_targets is not None else None,
            rate_limited=limited_ids,
            focused_note_ids=focused_note_ids,
            border_hidden_ids=hidden_border_ids,
            run=self._run,
            which=self._which,
            listen_on=self._listen_on,
            logger=self._logger,
        )
        result = self.applied
        print(result)
        return result


def outline_notes_from_status_entries(
    entries: Sequence[Mapping[str, Any]],
) -> list[OutlineNoteInput]:
    """Build outline inputs from ACC-published agent status entries.

    Uses each entry's stable outline id (note id when present, otherwise the
    tmux session name). Optional ``project_color`` RGB lists are honored when
    phase is later absent; with a phase present, phase colors win.

    Args:
        entries: Published agent status dicts with at least ``note_id`` or
            ``tmux_name``, and optional ``project_color`` as ``[r,g,b]``.

    Returns:
        One :class:`OutlineNoteInput` per outlineable entry.
    """
    results: list[OutlineNoteInput] = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        note_id = str(entry.get("note_id") or "").strip()
        tmux_name = str(entry.get("tmux_name") or "").strip()
        outline_id = note_id or tmux_name
        if not outline_id:
            continue
        project_color: tuple[int, int, int] | None = None
        raw = entry.get("project_color")
        if (
            isinstance(raw, (tuple, list))
            and len(raw) == 3
            and all(isinstance(channel, int) for channel in raw)
        ):
            project_color = (int(raw[0]), int(raw[1]), int(raw[2]))
        results.append(
            OutlineNoteInput(note_id=outline_id, project_color=project_color)
        )
    return results
