"""kitty_outline_helper.py — X11Display: the ctypes display wrapper that paints outline frames and banners.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import time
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

from kitty_outline_shell_pause import window_manager_ready  # type: ignore
import acc_native
from kitty_outline_window_reads import read_cardinals, read_client_box  # type: ignore
from acc_window_grid import (  # type: ignore
    MonitorRect,
    assign_monitor_ranks,
    assign_workspace_indexes,
    grid_windows_from_samples,
)




# A pass over all terminals shares one window manager check.
MANAGER_CHECK_SECONDS = 0.02
TEXT_CACHE_LIMIT = 4096


class X11Display:
    """Thin owner for the X connection + color cache."""

    def __init__(self) -> None:
        """Open the X11 display and initialize its caches.

        Parameters: self - the display wrapper being initialized.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        self.dpy = _X11.XOpenDisplay(None)
        if not self.dpy:
            raise RuntimeError("XOpenDisplay failed")
        _X11.XSetErrorHandler(_ERROR_HANDLER)
        self.screen = _X11.XDefaultScreen(self.dpy)
        self.root = _X11.XRootWindow(self.dpy, self.screen)
        self.cmap = _X11.XDefaultColormap(self.dpy, self.screen)
        self._pixels: dict[tuple[int, int, int], int] = {}
        self._property_atoms: dict[str, int] = {}
        self.atom_net_wm_state = _X11.XInternAtom(
            self.dpy, b"_NET_WM_STATE", False
        )
        self.atom_hidden = _X11.XInternAtom(self.dpy, b"_NET_WM_STATE_HIDDEN", False)
        self.atom_skip_taskbar = _X11.XInternAtom(
            self.dpy, b"_NET_WM_STATE_SKIP_TASKBAR", False
        )
        self.atom_skip_pager = _X11.XInternAtom(
            self.dpy, b"_NET_WM_STATE_SKIP_PAGER", False
        )
        self.atom_opacity = _X11.XInternAtom(
            self.dpy, b"_NET_WM_WINDOW_OPACITY", False
        )
        self.atom_cardinal = _X11.XInternAtom(self.dpy, b"CARDINAL", False)
        self.atom_atom = _X11.XInternAtom(self.dpy, b"ATOM", False)
        self.visual = _X11.XDefaultVisual(self.dpy, self.screen)
        self._xft_font: Any = None
        self._xft_font_tried = False
        self._xft_colors: dict[tuple[int, int, int], XftColor] = {}
        self._monitors: tuple[MonitorRect, ...] = ()
        self._monitors_read_at: float | None = None
        print(None)

    def monitor_layout(self) -> tuple[MonitorRect, ...]:
        """Return the desktop's heads, re-reading them at most every few seconds.

        Returns:
            The layout in Xinerama order, or an empty tuple when Xinerama is
            unavailable or answered with nothing — the numbering then treats
            the desktop as one sheet, exactly as it did before the layout was
            consulted.
        """
        now = time.monotonic()
        cached_at = self._monitors_read_at
        if cached_at is not None and now - cached_at < MONITOR_LAYOUT_TTL_SECONDS:
            return self._monitors
        self._monitors_read_at = now
        layout = self._read_monitor_layout()
        if layout != self._monitors:
            LOGGER.info("monitor layout: %s", layout)
            self._monitors = layout
        return self._monitors

    def _read_monitor_layout(self) -> tuple[MonitorRect, ...]:
        """Ask Xinerama for the current heads.

        Returns:
            One :class:`MonitorRect` per head, or an empty tuple when the
            extension is missing or the query failed.
        """
        if _XINERAMA is None:
            return ()
        count = ctypes.c_int(0)
        screens = _XINERAMA.XineramaQueryScreens(self.dpy, ctypes.byref(count))
        if not screens:
            return ()
        try:
            return tuple(
                MonitorRect(
                    x=int(screens[index].x_org),
                    y=int(screens[index].y_org),
                    width=int(screens[index].width),
                    height=int(screens[index].height),
                )
                for index in range(max(count.value, 0))
            )
        finally:
            _X11.XFree(screens)

    def xft_font(self) -> Any:
        """Return the shared banner font, opening it on first use.

        Returns:
            ``XftFont`` pointer, or None when libXft is missing or no
            candidate font resolves (the banner is then skipped entirely).
        """
        if self._xft_font_tried:
            return self._xft_font
        self._xft_font_tried = True
        if _XFT is None:
            LOGGER.warning("libXft unavailable; rate-limit banner disabled")
            return None
        for name in BANNER_FONT_CANDIDATES:
            font = _XFT.XftFontOpenName(self.dpy, self.screen, name.encode())
            if font:
                self._xft_font = font
                LOGGER.info("banner font opened name=%s", name)
                return font
        LOGGER.warning("no banner font matched; rate-limit banner disabled")
        return None

    def xft_color(self, rgb: tuple[int, int, int]) -> Any:
        """Return (and cache) an allocated Xft color for an RGB triple.

        Args:
            rgb: 8-bit color triple.

        Returns:
            ``XftColor`` instance, or None when allocation failed.
        """
        key = (int(rgb[0]), int(rgb[1]), int(rgb[2]))
        cached = self._xft_colors.get(key)
        if cached is not None:
            return cached
        if _XFT is None:
            return None
        render = XRenderColor(
            red=key[0] * 257, green=key[1] * 257, blue=key[2] * 257, alpha=0xFFFF
        )
        color = XftColor()
        ok = _XFT.XftColorAllocValue(
            self.dpy,
            self.visual,
            self.cmap,
            ctypes.byref(render),
            ctypes.byref(color),
        )
        if not ok:
            return None
        self._xft_colors[key] = color
        return color

    def text_extents(self, text: str) -> tuple[int, int, int] | None:
        """Return the size of banner text, measuring each text only once.

        Every label is laid out again on each poll, so unchanged text must not
        be measured again.

        Parameters: self - open X11 display; text - UTF-8 text to measure.
        Returns: ``(advance_width, line_height, ascent)`` or None without a font.
        """
        print(f"self={object.__repr__(self)} text={text!r}")
        cache = self.__dict__.setdefault("_text_extents", {})
        result = cache.get(text)
        if result is None:
            result = self._measure_text(text)
            if len(cache) >= TEXT_CACHE_LIMIT:
                cache.clear()
            if result is not None:
                cache[text] = result
        print(result)
        return result

    def _measure_text(self, text: str) -> tuple[int, int, int] | None:
        """Measure banner text with libXft.

        Args:
            text: UTF-8 text to measure.

        Returns:
            ``(advance_width, line_height, ascent)`` in pixels, or None when
            no font is available.
        """
        font = self.xft_font()
        if font is None or _XFT is None:
            return None
        encoded = text.encode("utf-8")
        info = XGlyphInfo()
        _XFT.XftTextExtentsUtf8(
            self.dpy, font, encoded, len(encoded), ctypes.byref(info)
        )
        metrics = font.contents
        return (
            int(info.xOff) or int(info.width),
            int(metrics.height),
            int(metrics.ascent),
        )

    def pixel_for(self, rgb: tuple[int, int, int]) -> int:
        """Allocate (and cache) a colormap pixel for an RGB triple."""
        if rgb in self._pixels:
            return self._pixels[rgb]
        col = XColor()
        r, g, b = rgb
        col.red = int(r) * 257
        col.green = int(g) * 257
        col.blue = int(b) * 257
        col.flags = 0x07
        if not _X11.XAllocColor(self.dpy, self.cmap, ctypes.byref(col)):
            # Fallback: pack 24-bit (may be wrong on weird visuals but rare).
            pixel = (int(r) << 16) | (int(g) << 8) | int(b)
        else:
            pixel = int(col.pixel)
        self._pixels[rgb] = pixel
        return pixel

    def create_strip(self, rgb: tuple[int, int, int], opacity: float) -> int:
        """Create an unmapped override-redirect strip; map only from ``place``.

        Mapping at 1×1 before geometry is known left visible dots at (0,0) when
        Super+T / workspace checks deferred placement — that looked like broken
        outlines. Strips stay unmapped until ``place`` has a real frame.
        """
        pixel = self.pixel_for(rgb)
        win = _X11.XCreateSimpleWindow(
            self.dpy,
            self.root,
            0,
            0,
            1,
            1,
            0,
            0,
            pixel,
        )
        attrs = XSetWindowAttributes()
        attrs.override_redirect = 1
        _X11.XChangeWindowAttributes(
            self.dpy, win, CWOverrideRedirect, ctypes.byref(attrs)
        )
        _X11.XStoreName(self.dpy, win, b"phrase-outline-strip")
        self._set_skip_hints(win)
        self._set_opacity(win, opacity)
        # Intentionally NOT mapped here — place() maps after sizing.
        _X11.XFlush(self.dpy)
        return int(win)

    def _set_skip_hints(self, win: int) -> None:
        """Hide strips from taskbar/pager without forcing global ABOVE state.

        ``_NET_WM_STATE_ABOVE`` kept outlines painted over unrelated windows
        that covered the terminal; occlusion is handled by reparenting each
        strip into the terminal's frame (children stack with their parent).
        """
        atoms = (Atom * 2)(self.atom_skip_taskbar, self.atom_skip_pager)
        _X11.XChangeProperty(
            self.dpy,
            win,
            self.atom_net_wm_state,
            self.atom_atom,
            32,
            PropModeReplace,
            ctypes.cast(atoms, ctypes.c_void_p),
            2,
        )

    def parent_of(self, win: int) -> int | None:
        """Return the X11 parent of ``win`` via ``XQueryTree``, or None."""
        root_ret = Window(0)
        parent_ret = Window(0)
        children = ctypes.POINTER(Window)()
        count = ctypes.c_uint(0)
        status = _X11.XQueryTree(
            self.dpy,
            Window(int(win)),
            ctypes.byref(root_ret),
            ctypes.byref(parent_ret),
            ctypes.byref(children),
            ctypes.byref(count),
        )
        if children:
            _X11.XFree(children)
        if not status:
            return None
        return int(parent_ret.value)

    def window_manager_ready(self) -> bool:
        """Check whether the window manager has published its windows.

        A pass asks before every terminal, so an answer is reused briefly.

        Parameters: self - open X11 display.
        Returns: False while GNOME Shell is restarting.
        """
        print(f"self={object.__repr__(self)}")
        now = time.monotonic()
        checked_at, result = self.__dict__.get("_manager_check", (float("-inf"), False))
        if now - checked_at >= MANAGER_CHECK_SECONDS:
            result = window_manager_ready(_X11, self.dpy, self.screen, self.root)
            self._manager_check = (now, result)
        print(result)
        return result

    def load_windows(self, windows: list[int]) -> None:
        """Read the state of all terminals together for one layout pass.

        Parameters: self - open X11 display; windows - terminal window IDs.
        Returns: None; without the native library each value is read singly.
        """
        print(f"self={object.__repr__(self)} windows={windows}")
        self._windows, self._frames = {}, {}
        # The library has its own connection, so finish pending strip changes first.
        _X11.XSync(self.dpy, 0)
        try:
            states = acc_native.call(LOGGER, "window_states", windows=windows)
        except (OSError, RuntimeError) as exc:
            if not getattr(self, "_batch_failed", False):
                LOGGER.warning("reading terminals one by one: %s", exc)
            self._batch_failed = True
            print(None)
            return
        self._batch_failed = False
        for window, state in zip(windows, states):
            self._windows[window] = state
            if state["toplevel"]:
                self._frames[state["toplevel"]] = state
        print(None)

    def forget_windows(self) -> None:
        """Drop the shared reads when a layout pass ends.

        Parameters: self - open X11 display.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        self._windows, self._frames = {}, {}
        print(None)

    def loaded_window(self, win: int, *, frame: bool = False) -> dict[str, Any] | None:
        """Look up a window in the current pass.

        Parameters: self - open X11 display; win - window ID; frame - whether
            to look for a terminal's frame instead of the terminal.
        Returns: its state, or None outside a pass.
        """
        print(f"self={object.__repr__(self)} win={win} frame={frame}")
        result = self.__dict__.get("_frames" if frame else "_windows", {}).get(win)
        print(result is not None)
        return result

    def load_children(self, parent: int | None) -> None:
        """Remember one frame's child windows so they need no separate probes.

        Parameters: self - open X11 display; parent - frame window or None to forget.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} parent={parent}")
        frame = self.loaded_window(parent, frame=True) if parent is not None else None
        if frame is not None:
            self._live_children = frozenset(frame["toplevel_children"])
            print(None)
            return
        self._live_children = frozenset()
        if parent is None:
            print(None)
            return
        root_ret, parent_ret, count = Window(0), Window(0), ctypes.c_uint(0)
        children = ctypes.POINTER(Window)()
        if _X11.XQueryTree(
            self.dpy, Window(int(parent)), ctypes.byref(root_ret), ctypes.byref(parent_ret),
            ctypes.byref(children), ctypes.byref(count),
        ) and children:
            self._live_children = frozenset(children[: count.value])
            _X11.XFree(children)
        print(None)

    def cardinals(self, win: int, name: str) -> tuple[int, ...]:
        """Read a CARDINAL list property on the open connection.

        Parameters: self - open X11 display; win - window ID; name - property name.
        Returns: property values, or an empty tuple when missing.
        """
        print(f"self={object.__repr__(self)} win={win} name={name}")
        state = self.loaded_window(win)
        field = {"_NET_FRAME_EXTENTS": "extents", "_NET_WM_DESKTOP": "desktop"}.get(name)
        if state is not None and field:
            result = tuple(state[field])
            print(result)
            return result
        if name not in self._property_atoms:
            self._property_atoms[name] = _X11.XInternAtom(self.dpy, name.encode(), False)
        result = read_cardinals(_X11, self.dpy, win, self._property_atoms[name], self.atom_cardinal)
        print(result)
        return result

    def client_box(self, win: int) -> tuple[int, int, int, int] | None:
        """Read a window's root-relative box on the open connection.

        Parameters: self - open X11 display; win - window ID.
        Returns: (x, y, width, height), or None when the window is gone.
        """
        print(f"self={object.__repr__(self)} win={win}")
        state = self.loaded_window(win)
        if state is not None:
            result = tuple(state["client_box"]) if state["client_box"] else None
            print(result)
            return result
        result = read_client_box(_X11, self.dpy, win, self.root)
        print(result)
        return result

    def window_is_hidden(self, win: int) -> bool:
        """Read the window manager's EWMH hidden state on the existing connection.

        Parameters: self - open X11 display; win - terminal's client window ID.
        Returns: True when the window manager marks the terminal hidden.
        """
        print(f"self={object.__repr__(self)} win={win}")
        state = self.loaded_window(win)
        if state is not None:
            result = state["hidden"]
            print(result)
            return result
        property_type = Atom()
        property_format = ctypes.c_int()
        count = ctypes.c_ulong()
        remaining = ctypes.c_ulong()
        value = ctypes.c_void_p()
        # Request the full atom list, measured in 32-bit units by Xlib.
        status = _X11.XGetWindowProperty(
            self.dpy, win, self.atom_net_wm_state, 0, 0x1FFFFFFF, False, self.atom_atom,
            ctypes.byref(property_type), ctypes.byref(property_format),
            ctypes.byref(count), ctypes.byref(remaining), ctypes.byref(value),
        )
        try:
            hidden = False
            if (
                status == 0 and value
                and property_type.value == self.atom_atom and property_format.value == 32
            ):
                atoms = ctypes.cast(value, ctypes.POINTER(Atom))
                hidden = self.atom_hidden in atoms[:count.value]
        finally:
            if value:
                _X11.XFree(value)
        print(hidden)
        return hidden

    def window_exists(self, win: int) -> bool:
        """Return whether ``win`` still exists on this X11 connection.

        Mutter can discard foreign child windows while an off-workspace frame
        is unmapped. ``XQueryTree`` gives a cheap validity probe that uses the
        helper's non-fatal X error handler for already-destroyed window IDs.

        Args:
            win: X11 window ID to probe.

        Returns:
            True when the window still has a queryable parent.
        """
        return bool(win) and (
            int(win) in self.__dict__.get("_live_children", ())
            or self.parent_of(int(win)) is not None
        )

    def toplevel_ancestor(self, win: int) -> int | None:
        """Return the child-of-root frame ancestor of a client window.

        Parameters: self - open X11 display; win - window ID.
        Returns: the ancestor, or None when the chain cannot be read.
        """
        print(f"self={object.__repr__(self)} win={win}")
        state = self.loaded_window(win)
        result = (state["toplevel"] if state is not None else
                  resolve_toplevel_ancestor(int(win), int(self.root), self.parent_of))
        print(result)
        return result

    def focused_toplevel(self) -> int | None:
        """Return the WM frame for the keyboard-focused X11 window.

        Pointer-root focus, the root window, and failed lookups have no
        comparable application frame; callers should preserve their outlines
        when focus cannot be resolved.
        """
        focused = Window(0)
        revert_to = ctypes.c_int(0)
        if not _X11.XGetInputFocus(
            self.dpy, ctypes.byref(focused), ctypes.byref(revert_to)
        ):
            return None
        focused_id = int(focused.value)
        if focused_id in (0, 1, int(self.root)):
            return None
        return self.toplevel_ancestor(focused_id)

    def window_geometry(self, win: int) -> tuple[int, int, int, int] | None:
        """Return ``win``'s (x, y, w, h) relative to its parent, or None.

        Parameters: self - open X11 display; win - window ID.
        Returns: the box, or None when the window is gone.
        """
        print(f"self={object.__repr__(self)} win={win}")
        state, field = self.loaded_window(win), "geometry"
        if state is None:
            state, field = self.loaded_window(win, frame=True), "toplevel_geometry"
        if state is not None:
            result = tuple(state[field]) if state[field] else None
            print(result)
            return result
        root_ret = Window(0)
        x = ctypes.c_int(0)
        y = ctypes.c_int(0)
        w = ctypes.c_uint(0)
        h = ctypes.c_uint(0)
        border = ctypes.c_uint(0)
        depth = ctypes.c_uint(0)
        status = _X11.XGetGeometry(
            self.dpy,
            Window(int(win)),
            ctypes.byref(root_ret),
            ctypes.byref(x),
            ctypes.byref(y),
            ctypes.byref(w),
            ctypes.byref(h),
            ctypes.byref(border),
            ctypes.byref(depth),
        )
        result = ((int(x.value), int(y.value), int(w.value), int(h.value))
                  if status else None)
        print(result)
        return result

    def reparent(self, win: int, parent: int, x: int, y: int) -> None:
        """Make ``win`` a child of ``parent`` at parent-relative (x, y).

        Child windows stack *with* their parent, so strips parented into the
        terminal's frame can never paint over other windows — mutter restacks
        toplevels against each other and would otherwise keep floating
        root-level override-redirect strips above every frame.
        """
        _X11.XReparentWindow(
            self.dpy, Window(int(win)), Window(int(parent)), int(x), int(y)
        )

    def _set_opacity(self, win: int, opacity: float) -> None:
        """Set ``_NET_WM_WINDOW_OPACITY`` on a strip window, clamped to 0.2-1.0."""
        alpha = max(0.2, min(1.0, float(opacity)))
        value = ctypes.c_ulong(int(round(alpha * 0xFFFFFFFF)))
        _X11.XChangeProperty(
            self.dpy,
            win,
            self.atom_opacity,
            self.atom_cardinal,
            32,
            PropModeReplace,
            ctypes.byref(value),
            1,
        )

    def place(
        self,
        win: int,
        x: int,
        y: int,
        w: int,
        h: int,
        rgb: tuple[int, int, int],
        opacity: float,
        parent: int | None = None,
        *,
        background_pixmap: int = 0,
    ) -> None:
        """Move/resize one strip and refresh color/parenting.

        Parameters: self - open X11 display; win - strip window id; x - left
            edge; y - top edge; w - width in pixels; h - height in pixels;
            rgb - background color; opacity - strip opacity (0.2–1.0);
            parent - terminal frame for parent-relative coordinates, or None
            for root coordinates; background_pixmap - painted background to
            install and release, or 0 for a solid strip.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} win={win} x={x} y={y} w={w} h={h} "
              f"rgb={rgb} opacity={opacity} parent={parent} background_pixmap={background_pixmap}")
        if background_pixmap:
            target_parent = self.root if parent is None else parent
            if self.parent_of(win) != target_parent:
                self.reparent(win, target_parent, x, y)
            _X11.XSetWindowBackgroundPixmap(self.dpy, win, background_pixmap)
            _X11.XFreePixmap(self.dpy, background_pixmap)
        else:
            _X11.XSetWindowBackground(self.dpy, win, self.pixel_for(rgb))
            if parent is not None:
                self.reparent(win, parent, x, y)
        _X11.XMoveResizeWindow(
            self.dpy,
            win,
            int(x),
            int(y),
            max(1, int(w)),
            max(1, int(h)),
        )
        _X11.XClearWindow(self.dpy, win)
        self._set_skip_hints(win)
        self._set_opacity(win, opacity)
        _X11.XMapWindow(self.dpy, win)
        _X11.XRaiseWindow(self.dpy, win)  # top among the frame's own children
        _X11.XFlush(self.dpy)
        print(None)

    def create_banner_pixmap(self, win: int, width: int, height: int) -> int:
        """Prepare a panel-sized background before touching the visible window.

        Parameters: self - open X11 display; win - panel window; width - width
            in pixels; height - height in pixels.
        Returns: background pixmap owned by the caller, or 0 on allocation failure.
        """
        print(f"self={object.__repr__(self)} win={win} width={width} height={height}")
        depth = _X11.XDefaultDepth(self.dpy, self.screen)
        pixmap = _X11.XCreatePixmap(self.dpy, win, width, height, depth)
        if pixmap:
            self.paint_progress(pixmap, ((0, 0, width, height, BANNER_BG_RGB),))
        print(pixmap)
        return pixmap

    def set_banner_drawable(self, draw: Any, drawable: int) -> None:
        """Direct the existing Xft context to a window or its backing pixmap.

        Parameters: self - open X11 display; draw - banner Xft context;
            drawable - destination X11 window or pixmap id.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} draw={draw} drawable={drawable}")
        if draw:
            _XFT.XftDrawChange(draw, drawable)
        print(None)

    def repaint_strip(self, win: int, rgb: tuple[int, int, int], opacity: float) -> None:
        """Update border pixels without remapping, moving, or raising the strip."""
        _X11.XSetWindowBackground(self.dpy, win, self.pixel_for(rgb))
        _X11.XClearWindow(self.dpy, win)
        self._set_opacity(win, opacity)

    def paint_progress(
        self, win: int,
        rectangles: tuple[tuple[int, int, int, int, tuple[int, int, int]], ...],
    ) -> None:
        """Paint solid colored segments with the display's reusable graphics context."""
        gc = getattr(self, "_glow_gc", None)
        if gc is None:
            gc = self._glow_gc = _X11.XCreateGC(self.dpy, self.root, 0, None)
        for x, y, width, height, rgb in rectangles:
            _X11.XSetForeground(self.dpy, gc, self.pixel_for(rgb))
            _X11.XFillRectangle(self.dpy, win, gc, x, y, width, height)
        _X11.XFlush(self.dpy)

    def paint_rect_outline(
        self, win: int, width: int, height: int,
        rgb: tuple[int, int, int], thickness: int = 2,
    ) -> None:
        """Draw a hollow rectangular outline along a window's inner edges.

        Parameters: self - open X11 display; win - target window; width -
            window width in pixels; height - window height in pixels; rgb -
            outline color; thickness - stroke width in pixels.
        Returns: None.
        """
        print(
            f"self={object.__repr__(self)} win={win} width={width} "
            f"height={height} rgb={rgb} thickness={thickness}"
        )
        gc = getattr(self, "_glow_gc", None)
        if gc is None:
            gc = self._glow_gc = _X11.XCreateGC(self.dpy, self.root, 0, None)
        w = max(1, int(width))
        h = max(1, int(height))
        t = max(1, int(thickness))
        _X11.XSetForeground(self.dpy, gc, self.pixel_for(rgb))
        for x, y, rw, rh in (
            (0, 0, w, t),
            (0, h - t, w, t),
            (0, 0, t, h),
            (w - t, 0, t, h),
        ):
            _X11.XFillRectangle(self.dpy, win, gc, x, y, rw, rh)
        _X11.XFlush(self.dpy)
        print(None)

    def paint_ready_glow(
        self, win: int, edge: str, width: int, height: int,
        base: tuple[int, int, int], intensity: float,
    ) -> None:
        """Replace the phase border with a white core and neutral inward falloff.

        Draw directly into the existing child strip, without moving, mapping,
        or raising it. Child-window opacity is ignored by the compositor, so
        every gradient pixel carries its own white alpha blend instead.
        """
        gc = getattr(self, "_glow_gc", None)
        if gc is None:
            gc = self._glow_gc = _X11.XCreateGC(self.dpy, self.root, 0, None)
        horizontal = edge in ("top", "bottom")
        thickness = height if horizontal else width
        for depth, rgb in enumerate(ready_glow_profile(base, intensity, thickness)):
            position = thickness - 1 - depth if edge in ("bottom", "right") else depth
            _X11.XSetForeground(self.dpy, gc, self.pixel_for(rgb))
            _X11.XFillRectangle(
                self.dpy, win, gc,
                0 if horizontal else position, position if horizontal else 0,
                width if horizontal else 1, 1 if horizontal else height,
            )

    def paint_draft_dots(
        self,
        win: int,
        width: int,
        height: int,
        dots: tuple[tuple[float, float], ...],
    ) -> None:
        """Paint three animated typing dots on a dark badge window.

        Parameters: self - X11 display; win - draft indicator window; width -
            window width in pixels; height - window height in pixels; dots -
            three (lift, brightness) tuples in [0.0, 1.0].
        Returns: None.
        """
        print(f"self={object.__repr__(self)} win={win} width={width} height={height} dots={dots}")
        gc = getattr(self, "_glow_gc", None)
        if gc is None:
            gc = self._glow_gc = _X11.XCreateGC(self.dpy, self.root, 0, None)
        _X11.XSetForeground(self.dpy, gc, self.pixel_for(BANNER_BG_RGB))
        _X11.XFillRectangle(self.dpy, win, gc, 0, 0, max(1, int(width)), max(1, int(height)))
        dot_size = 4
        spacing = 7
        total_w = dot_size * 3 + (spacing - dot_size) * 2
        start_x = max(2, (int(width) - total_w) // 2)
        base_y = max(4, (int(height) - dot_size) // 2 + 2)
        for index, (lift, brightness) in enumerate(dots[:3]):
            channel = max(0, min(255, round(248 * float(brightness))))
            rgb = (channel, min(255, channel + 2), min(255, channel + 6))
            _X11.XSetForeground(self.dpy, gc, self.pixel_for(rgb))
            dx = start_x + index * spacing
            dy = max(1, base_y - round(4.0 * float(lift)))
            _X11.XFillArc(self.dpy, win, gc, dx, dy, dot_size, dot_size, 0, 360 * 64)
        _X11.XFlush(self.dpy)
        print(None)

    def create_glyph_window(self) -> int:
        """Create an unmapped glyph window that can join a 32-bit frame.

        Parameters: self - the X11 display.

        Returns: the new window id.
        """
        print(f"self={object.__repr__(self)}")
        win = _X11.XCreateSimpleWindow(
            self.dpy,
            self.root,
            0,
            0,
            1,
            1,
            0,
            0,
            0,
        )
        attrs = XSetWindowAttributes()
        attrs.override_redirect = 1
        _X11.XChangeWindowAttributes(
            self.dpy, win, CWOverrideRedirect, ctypes.byref(attrs)
        )
        _X11.XStoreName(self.dpy, win, b"phrase-outline-window-id")
        self._set_skip_hints(win)
        # A plain pixel, never ParentRelative: that pixmap makes reparent
        # into the frame fail, and the digits stay on the root.
        _X11.XSetWindowBackground(self.dpy, win, 0)
        _X11.XFlush(self.dpy)
        result = int(win)
        print(result)
        return result

    def place_glyph(
        self,
        win: int,
        x: int,
        y: int,
        w: int,
        h: int,
        parent: int | None = None,
    ) -> None:
        """Reparent one glyph window and leave it unmapped until the digits exist.

        Parameters: self - the X11 display; win - glyph window id; x - left
            edge; y - top edge; w - width in pixels; h - height in pixels;
            parent - frame window to adopt, or None.

        Returns: None.
        """
        print(
            f"self={object.__repr__(self)} win={win} x={x} y={y} "
            f"w={w} h={h} parent={parent}"
        )
        if window_id_uses_parent_relative():
            _X11.XSetWindowBackgroundPixmap(self.dpy, win, PARENT_RELATIVE_PIXMAP)
        else:
            _X11.XSetWindowBackground(self.dpy, win, 0)
        if parent is not None:
            self.reparent(win, parent, x, y)
        _X11.XMoveResizeWindow(
            self.dpy,
            win,
            int(x),
            int(y),
            max(1, int(w)),
            max(1, int(h)),
        )
        self._set_skip_hints(win)
        _X11.XFlush(self.dpy)
        print(None)

    def _draw_glyph_pixmap(
        self, win: int, text: str, ascent: int, width: int, height: int,
    ) -> int:
        """Draw white digits on a black pixmap the size of the glyph window.

        Parameters: self - the X11 display; win - glyph window used as the
            pixmap drawable; text - the display id digits; ascent - font
            baseline; width - pixmap width; height - pixmap height.

        Returns: the pixmap id, or 0 when the digits cannot be drawn.
        """
        print(
            f"self={object.__repr__(self)} win={win} text={text} "
            f"ascent={ascent} width={width} height={height}"
        )
        font = self.xft_font()
        color = self.xft_color((255, 255, 255))
        if _XFT is None or font is None or color is None or not text:
            print(0)
            return 0
        depth = int(_X11.XDefaultDepth(self.dpy, self.screen))
        pixmap = int(_X11.XCreatePixmap(
            self.dpy, Window(int(win)), int(width), int(height), depth,
        ))
        if not pixmap:
            print(0)
            return 0
        gc = _X11.XCreateGC(self.dpy, Window(pixmap), 0, None)
        _X11.XSetForeground(self.dpy, gc, 0)
        _X11.XFillRectangle(
            self.dpy, Window(pixmap), gc, 0, 0, int(width), int(height),
        )
        _X11.XFreeGC(self.dpy, gc)
        draw = _XFT.XftDrawCreate(
            self.dpy, Window(pixmap), self.visual, self.cmap,
        )
        if not draw:
            _X11.XFreePixmap(self.dpy, Window(pixmap))
            print(0)
            return 0
        encoded = str(text).encode("utf-8")
        _XFT.XftDrawStringUtf8(
            draw, ctypes.byref(color), font, 0, int(ascent), encoded, len(encoded),
        )
        _XFT.XftDrawDestroy(draw)
        print(pixmap)
        return pixmap

    def _ink_bitmap_from_pixmap(self, pixmap: int, width: int, height: int) -> bytes:
        """Read a glyph pixmap and pack only its bright digit pixels.

        Parameters: self - the X11 display; pixmap - drawn digit pixmap;
            width - pixmap width; height - pixmap height.

        Returns: the LSB ink bitmap, or empty bytes when the image is unreadable.
        """
        print(
            f"self={object.__repr__(self)} pixmap={pixmap} "
            f"width={width} height={height}"
        )
        image = _X11.XGetImage(
            self.dpy,
            Window(int(pixmap)),
            0,
            0,
            int(width),
            int(height),
            ALL_PLANES,
            Z_PIXMAP,
        )
        if not image:
            print(b"")
            return b""
        bright = []
        for y in range(int(height)):
            for x in range(int(width)):
                bright.append(pixel_is_glyph_ink(int(_X11.XGetPixel(image, x, y))))
        _X11.XDestroyImage(image)
        bitmap = glyph_ink_bitmap(width, height, bright)
        print(bitmap)
        return bitmap

    def _clip_glyph_window(
        self, win: int, bitmap: bytes, width: int, height: int,
    ) -> bool:
        """Clip one glyph window to the bright pixels in an ink bitmap.

        Parameters: self - the X11 display; win - glyph window; bitmap -
            LSB-first ink mask; width - mask width; height - mask height.

        Returns: True when the window's bounding region is shaped.
        """
        print(
            f"self={object.__repr__(self)} win={win} bitmap={bitmap} "
            f"width={width} height={height}"
        )
        if _XEXT is None or not bitmap or not any(bitmap):
            print(False)
            return False
        raw = (ctypes.c_char * len(bitmap)).from_buffer_copy(bitmap)
        mask = int(_X11.XCreateBitmapFromData(
            self.dpy,
            Window(int(win)),
            ctypes.cast(raw, ctypes.c_void_p),
            int(width),
            int(height),
        ))
        if not mask:
            print(False)
            return False
        _XEXT.XShapeCombineMask(
            self.dpy, Window(int(win)), SHAPE_BOUNDING, 0, 0, Window(mask), SHAPE_SET,
        )
        _X11.XFreePixmap(self.dpy, Window(mask))
        shaped = ctypes.c_int(0)
        box_x = ctypes.c_int(0)
        box_y = ctypes.c_int(0)
        box_w = ctypes.c_uint(0)
        box_h = ctypes.c_uint(0)
        clip_shaped = ctypes.c_int(0)
        clip_x = ctypes.c_int(0)
        clip_y = ctypes.c_int(0)
        clip_w = ctypes.c_uint(0)
        clip_h = ctypes.c_uint(0)
        queried = _XEXT.XShapeQueryExtents(
            self.dpy,
            Window(int(win)),
            ctypes.byref(shaped),
            ctypes.byref(box_x),
            ctypes.byref(box_y),
            ctypes.byref(box_w),
            ctypes.byref(box_h),
            ctypes.byref(clip_shaped),
            ctypes.byref(clip_x),
            ctypes.byref(clip_y),
            ctypes.byref(clip_w),
            ctypes.byref(clip_h),
        )
        result = bool(queried) and bool(shaped.value)
        print(result)
        return result

    def show_ink_glyph(
        self,
        win: int,
        text: str,
        ascent: int,
        width: int,
        height: int,
        previous_pixmap: int,
    ) -> int:
        """Shape a glyph to its white digits and map it only after that clip.

        Parameters: self - the X11 display; win - glyph window; text - digits
            to draw; ascent - font baseline; width - glyph width; height -
            glyph height; previous_pixmap - pixmap to release after the new
            one is installed, or 0.

        Returns: the live text pixmap id, or 0 when the glyph stays unmapped.
        """
        print(
            f"self={object.__repr__(self)} win={win} text={text} "
            f"ascent={ascent} width={width} height={height} "
            f"previous_pixmap={previous_pixmap}"
        )
        pixmap = self._draw_glyph_pixmap(win, text, ascent, width, height)
        if not pixmap:
            print(0)
            return 0
        bitmap = self._ink_bitmap_from_pixmap(pixmap, width, height)
        if not self._clip_glyph_window(win, bitmap, width, height):
            _X11.XFreePixmap(self.dpy, Window(pixmap))
            print(0)
            return 0
        _X11.XSetWindowBackgroundPixmap(self.dpy, Window(int(win)), pixmap)
        _X11.XClearWindow(self.dpy, Window(int(win)))
        _X11.XMapWindow(self.dpy, Window(int(win)))
        _X11.XRaiseWindow(self.dpy, Window(int(win)))
        if previous_pixmap and int(previous_pixmap) != pixmap:
            _X11.XFreePixmap(self.dpy, Window(int(previous_pixmap)))
        _X11.XFlush(self.dpy)
        print(pixmap)
        return pixmap

    def destroy(self, win: int) -> None:
        """Destroy one strip window and flush the X11 connection."""
        _X11.XDestroyWindow(self.dpy, win)
        _X11.XFlush(self.dpy)

    def close(self) -> None:
        """Close the X11 display connection."""
        gc = getattr(self, "_glow_gc", None)
        if gc is not None:
            _X11.XFreeGC(self.dpy, gc)
        _X11.XCloseDisplay(self.dpy)
