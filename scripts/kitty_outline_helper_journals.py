"""kitty_outline_helper.py — ready-glow journal and window-id glyph host state.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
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

from acc_window_index import (  # type: ignore
    IndexedWindow,
    publish_window_index,
    window_index_path,
)




class ReadyGlowJournal:
    """Persist accepted completion identities and focus acknowledgement.

    The helper writes only on a new completion or acknowledgement; geometry
    and animation ticks leave the state file untouched. Replacing the helper
    preserves unread completions without replaying already selected ones.
    """

    def __init__(self, path: Path | None = None) -> None:
        """Load state from the tracker directory, or an isolated test path."""
        self.path = path or window_index_path().with_name("ready-outline-state.json")
        self.records: dict[str, dict[str, Any]] = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self.records = {
                    note: row for note, row in data.items()
                    if isinstance(row, dict) and isinstance(row.get("completion_id"), str)
                    and isinstance(row.get("unread"), bool)
                }
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            LOGGER.warning("ready glow state read failed path=%s: %s", self.path, exc)

    def restore(self, note_id: str) -> ReadyGlow:
        """Restore a queued unread glow or an acknowledged completion identity."""
        row = self.records.get(note_id, {})
        return ReadyGlow(seen=row.get("completion_id", ""), pending=row.get("unread", False))

    def remember(self, note_id: str, pulse: ReadyGlow) -> None:
        """Atomically save a changed completion or focus acknowledgement."""
        if not pulse.seen:
            return
        row = {"completion_id": pulse.seen,
               "unread": pulse.pending or pulse.started is not None}
        if self.records.get(note_id) == row:
            return
        self.records[note_id] = row
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=self.path.parent,
                prefix=f".{self.path.name}.", delete=False,
            ) as handle:
                temporary = Path(handle.name)
                json.dump(self.records, handle)
            os.replace(temporary, self.path)
            LOGGER.info("ready glow state changed note=%s unread=%s", note_id, row["unread"])
        except OSError as exc:
            LOGGER.warning("ready glow state write failed path=%s: %s", self.path, exc)
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError as exc:
                    LOGGER.debug("ready glow temporary state cleanup failed: %s", exc)


class WindowIdGlyphHost:
    """White window-id digits with no filled background."""

    def __init__(self, display: X11Display, note_id: str) -> None:
        """Create a glyph host that opens its window on the first paint.

        Parameters: self - the glyph host; display - shared X11 display;
            note_id - outline id this number belongs to.

        Returns: None.
        """
        print(f"self={object.__repr__(self)} display={display} note_id={note_id}")
        self.display = display
        self.note_id = note_id
        self.win = 0
        self._draw: Any = None
        self._ink_pixmap = 0
        self._visible = False
        self._last_paint: Any = None
        self._last_place_pos: tuple[int, int] | None = None
        self._last_parent: int | None = None
        self._last_box: tuple[int, int, int, int] | None = None
        print(None)

    def _ensure_window(self) -> bool:
        """Create the shaped glyph window when it is missing.

        Parameters: self - the glyph host.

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
        self.win = self.display.create_glyph_window()
        self._draw = _XFT.XftDrawCreate(
            self.display.dpy, Window(self.win), self.display.visual, self.display.cmap
        )
        self._visible = False
        self._last_paint = None
        self._last_place_pos = None
        self._last_parent = None
        result = bool(self._draw)
        print(result)
        return result

    def _destroy_draw(self) -> None:
        """Release the Xft draw context if one exists.

        Parameters: self - the glyph host.

        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        if self._draw and _XFT is not None:
            _XFT.XftDrawDestroy(self._draw)
        self._draw = None
        print(None)

    def place(
        self,
        paint: Any,
        parent: int | None,
        offset: tuple[int, int, int, int] | None,
    ) -> Any:
        """Draw the white digits at the paint origin, or hide them.

        Parameters: self - the glyph host; paint - unfilled white paint, or
            None; parent - frame window to adopt; offset - parent geometry
            for parent-relative coordinates.

        Returns: the paint that was drawn, or None when nothing is shown.
        """
        print(
            f"self={object.__repr__(self)} paint={paint} "
            f"parent={parent} offset={offset}"
        )
        if paint is None or not self._ensure_window():
            self.hide()
            print(None)
            return None
        extents = self.display.text_extents(paint.text)
        if not extents:
            self.hide()
            print(None)
            return None
        text_width, line_height, ascent = extents
        effective_parent = parent if offset is not None else None
        place_x, place_y = int(paint.x), int(paint.y)
        if effective_parent is not None and offset is not None:
            place_x, place_y = place_x - offset[0], place_y - offset[1]
        place_pos = (place_x, place_y)
        same = (
            self._visible
            and self._last_paint == paint
            and getattr(self, "_last_place_pos", None) == place_pos
            and self._last_parent == effective_parent
        )
        if not same:
            self.display.place_glyph(
                self.win,
                place_x,
                place_y,
                max(1, text_width),
                max(1, line_height),
                parent=effective_parent,
            )
            pixmap = self.display.show_ink_glyph(
                self.win,
                paint.text,
                ascent,
                max(1, text_width),
                max(1, line_height),
                self._ink_pixmap,
            )
            if not pixmap:
                self.hide()
                print(None)
                return None
            self._ink_pixmap = pixmap
            self._last_paint = paint
            self._last_place_pos = place_pos
            self._last_parent = effective_parent
            self._last_box = (int(paint.x), int(paint.y), max(1, int(text_width)), max(1, int(line_height)))
            self._visible = True
        print(paint)
        return paint

    def hide(self) -> None:
        """Unmap the glyph window.

        Parameters: self - the glyph host.

        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        if self.win and self._visible:
            _X11.XUnmapWindow(self.display.dpy, self.win)
            _X11.XFlush(self.display.dpy)
        self._visible = False
        self._last_paint = None
        self._last_place_pos = None
        self._last_parent = None
        self._last_box = None
        print(None)

    def destroy(self) -> None:
        """Destroy the glyph window and release its draw context.

        Parameters: self - the glyph host.

        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        self._destroy_draw()
        if self._ink_pixmap:
            _X11.XFreePixmap(self.display.dpy, Window(int(self._ink_pixmap)))
            self._ink_pixmap = 0
        if self.win:
            self.display.destroy(self.win)
        self.win = 0
        self._visible = False
        self._last_paint = None
        self._last_place_pos = None
        self._last_parent = None
        self._last_box = None
        print(None)


class DraftTypingHost:
    """Animated three-dot typing indicator painted right of the top-left window id."""

    def __init__(self, display: X11Display, note_id: str) -> None:
        """Create a typing indicator host that opens its window when drafting starts.

        Parameters: self - the typing host; display - shared X11 display;
            note_id - outline id this indicator belongs to.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} display={display} note_id={note_id}")
        self.display = display
        self.note_id = note_id
        self.active = False
        self.win = 0
        self._visible = False
        self._last_box: tuple[int, int, int, int] | None = None
        self._last_place_pos: tuple[int, int] | None = None
        self._last_parent: int | None = None
        self._last_dots: tuple[tuple[float, float], ...] | None = None
        print(None)

    def set_active(self, active: bool) -> None:
        """Enable or hide the typing indicator.

        Parameters: self - the typing host; active - True while drafting.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} active={active}")
        self.active = bool(active)
        if not self.active:
            self.hide()
        print(None)

    def _ensure_window(self) -> bool:
        """Create the indicator window when it is missing.

        Parameters: self - the typing host.
        Returns: True when a usable window exists.
        """
        print(f"self={object.__repr__(self)}")
        if self.win and self.display.window_exists(self.win):
            print(True)
            return True
        self.win = self.display.create_strip(BANNER_BG_RGB, BANNER_OPACITY)
        self._visible = False
        self._last_box = None
        self._last_place_pos = None
        self._last_parent = None
        self._last_dots = None
        result = bool(self.win)
        print(result)
        return result

    def place(
        self,
        box: tuple[int, int, int, int] | None,
        parent: int | None,
        offset: tuple[int, int, int, int] | None,
        now: float | None = None,
    ) -> tuple[int, int, int, int] | None:
        """Position and repaint the animated typing dots, or hide when inactive.

        Parameters: self - the typing host; box - (x, y, width, height) in root
            coordinates or None; parent - frame window to adopt; offset - parent
            geometry for parent-relative coordinates; now - optional monotonic time.
        Returns: the placed box, or None when hidden.
        """
        print(f"self={object.__repr__(self)} box={box} parent={parent} offset={offset} now={now}")
        if not self.active or box is None or not self._ensure_window():
            self.hide()
            print(None)
            return None
        bx, by, bw, bh = box
        effective_parent = parent if offset is not None else None
        place_x, place_y = bx, by
        if effective_parent is not None and offset is not None:
            place_x, place_y = bx - offset[0], by - offset[1]
        place_pos = (place_x, place_y)
        dots = draft_typing_dots(time.monotonic() if now is None else float(now))
        moved = (
            not self._visible
            or self._last_box != box
            or getattr(self, "_last_place_pos", None) != place_pos
            or self._last_parent != effective_parent
        )
        if moved:
            self.display.place(
                self.win,
                place_x,
                place_y,
                bw,
                bh,
                BANNER_BG_RGB,
                BANNER_OPACITY,
                parent=effective_parent,
            )
            self._last_box = box
            self._last_place_pos = place_pos
            self._last_parent = effective_parent
            self._visible = True
            self._last_dots = None
        if moved or dots != self._last_dots:
            self.display.paint_draft_dots(self.win, bw, bh, dots)
            self._last_dots = dots
        print(box)
        return box

    def hide(self) -> None:
        """Unmap the typing indicator window.

        Parameters: self - the typing host.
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
        self._last_dots = None
        print(None)

    def destroy(self) -> None:
        """Destroy the typing indicator window.

        Parameters: self - the typing host.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        if self.win:
            self.display.destroy(self.win)
            self.win = 0
        self._visible = False
        self._last_box = None
        self._last_place_pos = None
        self._last_parent = None
        self._last_dots = None
        print(None)
