"""Focused sibling module of kitty_outline.py (kitty_outline_colors).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import datetime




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


def draft_typing_dots(now: float) -> tuple[tuple[float, float], ...]:
    """Compute staggered bounce lift and brightness for three typing dots.

    Parameters: now - monotonic or epoch time in seconds.
    Returns: three (lift, brightness) pairs in [0.0, 1.0] for left-to-right dots.
    """
    print(f"now={now}")
    period = float(DRAFT_TYPING_PERIOD_SECONDS)
    stagger = float(DRAFT_TYPING_DOT_STAGGER)
    dots: list[tuple[float, float]] = []
    for index in range(3):
        phase = ((float(now) + 0.15 - index * stagger) % period) / period
        wave = (1.0 - math.cos(2.0 * math.pi * (phase / 0.55))) / 2.0 if phase < 0.55 else 0.0
        dots.append((round(wave, 3), round(0.38 + 0.62 * wave, 3)))
    result = tuple(dots)
    print(result)
    return result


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
