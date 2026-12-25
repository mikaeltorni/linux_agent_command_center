"""kitty_outline_helper.py — skill line wrapping and the terminal banner host that renders banner text.
"""
from __future__ import annotations
import sys

import ctypes
import ctypes.util
import time
from dataclasses import dataclass
from typing import Any, Callable
from kitty_outline import (  # type: ignore
    OUTLINE_OPACITY,
    OUTLINE_THICKNESS,
    ready_glow_profile,
    ReadyGlow,
    OutlinePlaceKey,
    banner_box_x,
    edge_strip_rects,
    frame_geometry_from_client_and_extents,
    geometry_delta_large,
    outline_place_needed,
    outline_poll_seconds,
    outline_select_timeout,
    outline_visible_on_workspace,
    parse_xrandr_max_refresh_hz,
    resolve_toplevel_ancestor,
    titlebar_button_zone_px,
)




WRAP_CACHE_LIMIT = 512


def wrap_skill_lines(names: tuple[str, ...], width: int,
                     measure: Callable[[str], tuple[int, int, int] | None]) -> list[str]:
    """Wrap observed skill names inside an existing panel's measured text area.

    Parameters: names - ordered skill names; width - available pixels;
        measure - font extent operation returning width, height and ascent.
    Returns: comma-separated lines that fit, splitting oversized individual names when needed.
    """
    print(f'names={names} width={width} measure={measure}')
    remaining = ', '.join(names)
    result = []
    while remaining:
        low, high, fitted = 1, len(remaining), 0
        while low <= high:
            middle = (low + high) // 2
            extent = measure(remaining[:middle])
            if extent is not None and extent[0] <= width:
                fitted, low = middle, middle + 1
            else:
                high = middle - 1
        end = max(1, fitted)
        if end < len(remaining):
            boundary = remaining.rfind(' ', 0, end + 1)
            if boundary > 0:
                end = boundary
        result.append(remaining[:end].rstrip())
        remaining = remaining[end:].lstrip()
    print(result)
    return result


class TerminalBannerHost:
    """One corner text strip or multiline panel on a terminal frame.

    Owns a single override-redirect window reparented into the terminal frame
    exactly like the outline strips, so it moves, clips, and is occluded with
    the terminal. The string is re-rendered from the spec's absolute instant on
    every placement tick, which is what makes both the rate-limit countdown and
    the ``N ago`` age live without per-second traffic. Workflow panels reread
    their local Markdown source separately and fit their rows in one Xft box.

    Four corners share this one host: the workspace number badge and the
    CX/rate-limit banner (both left-aligned, the banner indented past the
    badge), the right-aligned grey activity age, which reserves the
    window-control cluster's width so it never lands under the
    minimize/maximize/close buttons, and the tags box immediately left of
    that age label.
    """

    _workflow_click_window = 0
    _workflow_collapsed = False

    def _set_workflow_clickable(self, enabled: bool) -> None:
        """Bind left-click to the entire workflow window when it has details.

        Parameters: self - banner host; enabled - whether the panel has collapsible details.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} enabled={enabled}")
        if self._workflow_click_window != self.win:
            # Recreating a destroyed window also discards its X11 grabs.
            self._workflow_click_window = 0
        if enabled and not self._workflow_click_window:
            _X11.XGrabButton(
                self.display.dpy, 1, ANY_MODIFIER, self.win, False, BUTTON_PRESS_MASK,
                GRAB_MODE_ASYNC, GRAB_MODE_ASYNC, 0, 0,
            )
            self._workflow_click_window = self.win
        elif not enabled and self._workflow_click_window:
            _X11.XUngrabButton(self.display.dpy, 1, ANY_MODIFIER, self.win)
            self._workflow_click_window = 0
        if not enabled and self._workflow_collapsed:
            self._workflow_collapsed = False
            self._last_text = ""
        print(None)

    def toggle_workflow_details(self) -> None:
        """Flip detail visibility for the next placement of a visible workflow box.

        Parameters: self - banner host for the clicked X11 window.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        if self._visible and self.win and self._workflow_click_window == self.win:
            self._workflow_collapsed = not self._workflow_collapsed
        print(None)

    def _apply_review_grab(self) -> None:
        """Reserve left clicks only when the age box has unpushed session commits.

        Parameters: self - banner host.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        wanted = (
            self.win
            if self.clickable and isinstance(self.spec, AgeSpec) and bool(self.spec.unpushed)
            else 0
        )
        if self._click_window != wanted:
            if self._click_window:
                _X11.XUngrabButton(self.display.dpy, 1, ANY_MODIFIER, self._click_window)
            if wanted:
                _X11.XGrabButton(
                    self.display.dpy, 1, ANY_MODIFIER, wanted, False,
                    BUTTON_PRESS_MASK, GRAB_MODE_ASYNC, GRAB_MODE_ASYNC, 0, 0,
                )
            self._click_window = wanted
        print(None)

    def __init__(
        self,
        display: X11Display,
        note_id: str,
        *,
        align: str = "left",
        reserve: int = 0,
        indent: int = 0,
        y_offset: int = 0,
    ) -> None:
        """Store the display, note id, and corner; the window opens on first paint.

        Parameters: self - banner host; display - shared X11 display; note_id - outline identity;
            align - left or right edge; reserve - space for window controls;
            indent - space for a preceding badge; y_offset - extra titlebar inset.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} display={display} note_id={note_id} "
              f"align={align} reserve={reserve} indent={indent} y_offset={y_offset}")
        self.display = display
        self.note_id = note_id
        self.align = align
        self.reserve = max(int(reserve), 0)
        self.indent = max(int(indent), 0)
        self.y_offset = max(int(y_offset), 0)
        self.spec: (
            BannerSpec | AgeSpec | IndexSpec | TagsSpec
            | WorkflowProgressSpec | None
        ) = None
        self.win = 0
        self._draw: Any = None
        self._last_text = ""
        self._last_box: tuple[int, int, int, int] | None = None
        self._last_place_pos: tuple[int, int] | None = None
        self._last_parent: int | None = None
        self._last_rgb: tuple[int, int, int] | None = None
        self._last_draw = 0.0
        self._visible = False
        self._line_height = 0
        self.clickable = False
        self._click_window = 0
        print(None)

    def update_spec(
        self,
        spec: (
            BannerSpec | AgeSpec | IndexSpec | TagsSpec
            | WorkflowProgressSpec | None
        ),
    ) -> None:
        """Apply the latest published content and update the review action.

        Parameters: self - banner host; spec - next content, or None to hide.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} spec={spec}")
        if spec == self.spec:
            print(None)
            return
        self.spec = spec
        self.clickable = isinstance(spec, AgeSpec) and bool(spec.unpushed)
        if self._click_window or (self.clickable and self.win):
            self._apply_review_grab()
        if not isinstance(spec, WorkflowProgressSpec):
            self._last_text = ""
        if spec is None:
            self.hide()
        print(None)

    def _ensure_window(self) -> bool:
        """Create the banner window and its Xft draw context when needed.

        Parameters: self - banner host.
        Returns: True when a usable window exists.
        """
        print(f"self={object.__repr__(self)}")
        if self.win and self.display.window_exists(self.win):
            print(True)
            return True
        if _XFT is None or self.display.xft_font() is None:
            print(False)
            return False
        self._destroy_draw()
        self.win = self.display.create_strip(BANNER_BG_RGB, BANNER_OPACITY)
        self._draw = _XFT.XftDrawCreate(
            self.display.dpy, Window(self.win), self.display.visual, self.display.cmap
        )
        self._last_box = None
        self._last_place_pos = None
        self._last_parent = None
        self._visible = False
        result = bool(self._draw)
        print(result)
        return result

    def _destroy_draw(self) -> None:
        """Release the Xft draw context if one exists."""
        if self._draw and _XFT is not None:
            _XFT.XftDrawDestroy(self._draw)
        self._draw = None

    def place(
        self,
        x: int,
        y: int,
        width: int,
        thickness: int,
        parent: int | None,
        offset: tuple[int, int, int, int] | None,
        now: float | None = None,
        *,
        max_size: tuple[int, int] | None = None,
    ) -> int:
        """Position the banner and paint the background for its current content.

        Thin wrapper delegating to _place_impl.
        Parameters: self, x, y, width, thickness, parent, offset, now, max_size.
        Returns: the _place_impl result.
        """
        print(f"self={self}, x={x}, y={y}, width={width}, thickness={thickness}, parent={parent}, offset={offset}, now={now}, max_size={max_size}", file=sys.stderr)
        _result = self._place_impl(x, y, width, thickness, parent, offset, now, max_size=max_size)
        print(_result, file=sys.stderr)
        return _result

    def _wrap(self, names: tuple[str, ...], width: int) -> list[str]:
        """Wrap text for the panel, reusing the lines worked out on earlier polls.

        Parameters: self - banner host; names - text pieces to join; width -
            available pixels.
        Returns: lines that fit.
        """
        print(f"self={object.__repr__(self)} names={names} width={width}")
        cache = self.__dict__.setdefault("_wrapped", {})
        key = (tuple(names), width)
        if key not in cache:
            if len(cache) >= WRAP_CACHE_LIMIT:
                cache.clear()
            cache[key] = wrap_skill_lines(names, width, self.display.text_extents)
        result = cache[key]
        print(result)
        return result

    def _place_impl(
        self,
        x: int,
        y: int,
        width: int,
        thickness: int,
        parent: int | None,
        offset: tuple[int, int, int, int] | None,
        now: float | None = None,
        *,
        max_size: tuple[int, int] | None = None,
    ) -> int:
        """Position the banner and paint the background for its current content.

        Parameters: self - banner host; x - terminal left edge; y - terminal
            top edge; width - terminal width; thickness - outline inset;
            parent - frame window or None; offset - parent geometry or None;
            now - optional epoch-seconds override; max_size - optional workflow
            panel width and height limits in pixels.
        Returns: rendered box width in pixels, or 0 when nothing is shown.
        """
        print(f"self={object.__repr__(self)} x={x} y={y} width={width} "
              f"thickness={thickness} parent={parent} offset={offset} now={now} "
              f"max_size={max_size}")
        if self.spec is None:
            self.hide()
            print(0)
            return 0
        moment = time.time() if now is None else now
        workflow = isinstance(self.spec, WorkflowProgressSpec)
        status_text = self.spec.without_skills.text(moment) if workflow else self.spec.text(moment)
        if not status_text and not (workflow and self.spec.loaded_skills):
            self.hide()
            print(0)
            return 0
        caption = self.spec.text(moment, details=False) if workflow else status_text
        clickable = workflow and not self.spec.awaiting_plan and bool(caption) and (
            status_text != caption or bool(self.spec.loaded_skills)
        )
        collapsed = clickable and self._workflow_collapsed
        if collapsed:
            status_text = caption
        text = status_text
        lines = status_text.splitlines() or ['']
        extents = [self.display.text_extents(line) for line in lines]
        if not all(extents) or not self._ensure_window():
            self.hide()
            print(0)
            return 0
        if self._workflow_click_window != (self.win if clickable else 0):
            self._set_workflow_clickable(clickable)
        if self.clickable or self._click_window:
            self._apply_review_grab()
        text_width = max(item[0] for item in extents if item is not None)
        line_height = max(item[1] for item in extents if item is not None)
        ascent = max(item[2] for item in extents if item is not None)
        box_width = min(
            max(1, int(width) - 2 * thickness), text_width + 2 * BANNER_PAD_X
        )
        if workflow:
            panel_padding = WORKFLOW_TEXT_OFFSET + 2 * BANNER_PAD_Y
            available_width = max(1, int(width) - 2 * thickness)
            if max_size is not None:
                max_width, max_height = max_size
                if max_width < 1 or max_height < panel_padding:
                    self.hide()
                    print(0)
                    return 0
                available_width = min(available_width, max_width)
            box_width = min(available_width, max(280, text_width + 2 * BANNER_PAD_X))
            text_area = max(1, box_width - 2 * BANNER_PAD_X)
            lines = [part for line, extent in zip(lines, extents)
                     for part in (self._wrap((line,), text_area)
                                  if extent and extent[0] > text_area else [line])]
            if self.spec.loaded_skills and not collapsed:
                lines.extend(['', *self._wrap(self.spec.loaded_skills, text_area)])
            if max_size is not None:
                lines = lines[:(max_size[1] - panel_padding) // line_height]
            text = '\n'.join(lines)
            box_height = panel_padding + line_height * len(lines)
        else:
            box_height = line_height * len(lines) + 2 * BANNER_PAD_Y
        # Tucked just inside the outline; the right-aligned age additionally
        # stops short of the window controls (see ``banner_box_x``).
        box_x = banner_box_x(
            x,
            width,
            box_width,
            thickness,
            align=self.align,
            reserve=self.reserve,
            indent=self.indent,
        )
        box_y = int(y) + thickness + self.y_offset
        box = (box_x, box_y, box_width, box_height)
        effective_parent = parent if offset is not None else None
        place_x, place_y = box_x, box_y
        if effective_parent is not None and offset is not None:
            place_x, place_y = box_x - offset[0], box_y - offset[1]
        place_pos = (place_x, place_y)
        progress_rects = (self.spec.rectangles(max(1, box_width - 2 * BANNER_PAD_X), now=moment)
                          if workflow else ())
        last_rects = getattr(self, "_last_progress_rects", ())
        same_bar_layout = progress_rects == last_rects or (
            tuple(rect[:2] for rect in progress_rects) == tuple(rect[:2] for rect in last_rects)
        )
        stale = not workflow and (moment - self._last_draw) >= BANNER_REDRAW_SECONDS
        if (
            self._visible
            and not stale
            and text == self._last_text
            and box == self._last_box
            and place_pos == getattr(self, "_last_place_pos", None)
            and effective_parent == self._last_parent
            and self.spec.rgb == self._last_rgb
            and (not workflow or same_bar_layout)
        ):
            if progress_rects != last_rects:
                self._paint_progress(progress_rects)
            print(box_width)
            return box_width
        self._line_height = line_height
        pixmap = self.display.create_banner_pixmap(self.win, box_width, box_height) if workflow else 0
        if pixmap:
            self.display.set_banner_drawable(self._draw, pixmap)
            self._paint_workflow(pixmap, progress_rects, text, ascent, box_width, box_height, collapsed)
            self.display.set_banner_drawable(self._draw, self.win)
        background = self.spec.background_rgb if isinstance(self.spec, BannerSpec) else BANNER_BG_RGB
        self.display.place(
            self.win,
            place_x,
            place_y,
            box_width,
            box_height,
            background,
            BANNER_OPACITY,
            parent=effective_parent,
            background_pixmap=pixmap,
        )
        if workflow and not pixmap:
            self._paint_workflow(self.win, progress_rects, text, ascent, box_width, box_height, collapsed)
        elif not workflow:
            self._paint(text, ascent)
            if isinstance(self.spec, BannerSpec) and self.spec.cycle_forever:
                self.display.paint_rect_outline(
                    self.win,
                    box_width,
                    box_height,
                    CODEX_FAILOVER_FOREVER_RGB,
                    FAILOVER_OUTLINE_THICKNESS,
                )
            if isinstance(self.spec, BannerSpec) and self.spec.preferred:
                self.display.paint_progress(
                    self.win, ((0, box_height - 2, box_width, 2, CX_PRIORITY_UNDERLINE_RGB),),
                )
        self._last_text = text
        self._last_box = box
        self._last_place_pos = place_pos
        self._last_parent = effective_parent
        self._last_rgb = tuple(self.spec.rgb)  # type: ignore[assignment]
        self._last_draw = moment
        self._visible = True
        print(box_width)
        return box_width

    def _paint_workflow(
        self, drawable: int, rectangles: tuple, text: str, ascent: int,
        width: int, height: int, collapsed: bool,
    ) -> None:
        """Compose the progress bar, caption and collapse chevron.

        Parameters: self - banner host; drawable - X11 window or pixmap;
            rectangles - progress segments; text - lines to draw; ascent -
            font baseline; width - panel width; height - panel height;
            collapsed - whether to show the chevron.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} drawable={drawable} rectangles={rectangles} "
              f"text={text} ascent={ascent} width={width} height={height} collapsed={collapsed}")
        self._paint_progress(rectangles, drawable)
        self._paint(text, ascent)
        if collapsed and width >= 7:
            center = width // 2
            self.display.paint_progress(drawable, tuple(
                (center + dx, height + dy, length, 1, self.spec.rgb)
                for dx, dy, length in ((-3, -3, 2), (2, -3, 2), (-2, -2, 2), (1, -2, 2), (-1, -1, 3))
            ))
        print(None)

    def _paint_progress(self, rectangles: tuple, drawable: int | None = None) -> None:
        """Paint and remember bar pixels without moving or clearing the panel.

        Parameters: self - banner host; rectangles - bar offsets, widths, colors;
            drawable - target pixmap, or None to paint the visible window.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} rectangles={rectangles} drawable={drawable}")
        self.display.paint_progress(self.win if drawable is None else drawable, tuple(
            (BANNER_PAD_X + left, BANNER_PAD_Y, length, 8, rgb)
            for left, length, rgb in rectangles))
        self._last_progress_rects = rectangles
        print(None)

    def _paint(self, text: str, ascent: int) -> None:
        """Draw each line onto the current Xft banner drawable.

        Parameters: self - banner host; text - rendered banner or workflow caption;
            ascent - font baseline offset.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} text={text} ascent={ascent}")
        font = self.display.xft_font()
        if font is None or self._draw is None or _XFT is None or self.spec is None:
            print(None)
            return
        for index, line in enumerate(text.splitlines()):
            runs = [(line, self.spec.rgb)]
            if isinstance(self.spec, AgeSpec):
                badges, separator, clock = line.partition(" · ")
                if separator and badges.startswith(("↑", "↓")):
                    runs = [
                        (f"{badge} ", UNPUSHED_COUNT_RGB if badge.startswith("↑") else BEHIND_COUNT_RGB)
                        for badge in badges.split()
                    ]
                    runs.append((f"· {clock}", self.spec.rgb))
            prefix = ""
            baseline = (BANNER_PAD_Y + ascent + index * self._line_height
                        + (WORKFLOW_TEXT_OFFSET if isinstance(self.spec, WorkflowProgressSpec) else 0))
            for run, rgb in runs:
                extents = self.display.text_extents(prefix) if prefix else None
                color = self.display.xft_color(rgb)
                if color is not None:
                    encoded = run.encode("utf-8")
                    _XFT.XftDrawStringUtf8(
                        self._draw, ctypes.byref(color), font,
                        BANNER_PAD_X + (extents[0] if extents else 0),
                        baseline, encoded, len(encoded),
                    )
                prefix += run
        _X11.XFlush(self.display.dpy)
        print(None)

    def hide(self) -> None:
        """Unmap the banner and forget its placement state.

        Parameters: self - terminal banner host.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        if self.win and self._visible:
            _X11.XUnmapWindow(self.display.dpy, self.win)
            _X11.XFlush(self.display.dpy)
        self._visible = False
        self._last_box = None
        self._last_place_pos = None
        self._last_parent = None
        print(None)

    def destroy(self) -> None:
        """Destroy the banner window and release its draw context.

        Parameters: self - terminal banner host.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        self._destroy_draw()
        if self._click_window:
            try:
                _X11.XUngrabButton(self.display.dpy, 1, ANY_MODIFIER, self._click_window)
            except Exception:
                pass
            self._click_window = 0
        if self.win:
            self.display.destroy(self.win)
        self.win = 0
        self._visible = False
        self._last_box = None
        self._last_place_pos = None
        self._last_parent = None
        print(None)
