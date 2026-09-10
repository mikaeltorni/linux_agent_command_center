"""Per-workspace row-major numbering for ACC agent terminals.

The outlined agent CLI terminals of one workspace are numbered ``1 2 3`` across
the top row, ``4 5 6`` across the next one, and so on, exactly as they appear on
screen. That single ordering feeds every consumer:

    - :mod:`kitty_outline_helper` paints the number in its own small box at the
      terminal's top-left corner, just left of the ``CXn`` identity banner.
    - The focus hotkeys resolve "window N of this workspace" to a real X11
      window.

Components:
    - :class:`GridWindow`: one candidate window's identity, workspace, and box.
    - :func:`group_into_rows`: split one workspace's windows into visual rows.
    - :func:`order_workspace`: flatten those rows into row-major order.
    - :func:`assign_workspace_indexes`: 1-based number per window, per workspace.
    - :func:`neighbor_key`: the window one arrow step away in that same grid.

Everything here is pure and dependency-free (stdlib only, no X11, no ACC
imports) so the system-Python X11 helper, the tracker, and unit tests can all
share the same rule. Windows are re-numbered from live geometry on every
placement poll, which is what makes the numbers follow retiling and moves
between workspaces without any bookkeeping.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

#: Arrow steps the selection understands, in the order the keys sit on a
#: keyboard row. Consumers validate against this tuple instead of repeating the
#: literals.
DIRECTIONS = ("left", "right", "up", "down")

#: Share of the shorter window that two windows must overlap vertically before
#: they count as the same row. Tiled neighbours overlap fully; a stacked pair
#: that merely bleeds a few pixels into each other stays two rows.
ROW_OVERLAP_RATIO = 0.5


@dataclass(frozen=True)
class GridWindow:
    """One numbered window: its identity, workspace, and on-screen box.

    Attributes:
        key: Stable identity of the window for the caller (the outline note id
            in the helper, the X11 window id in the hotkey path).
        desktop: 0-based virtual desktop, ``None`` when unknown, or the EWMH
            sticky marker. Windows are numbered inside one desktop group only;
            a sticky window forms its own group rather than being duplicated
            into every workspace.
        x: Left edge in root coordinates.
        y: Top edge in root coordinates.
        width: Window width in pixels.
        height: Window height in pixels.
        order: Number this window already carries, when the caller has one
            (the hotkey path passes the published badge number). It only ever
            breaks ties between windows sharing the exact same box — see
            :attr:`tie_break`. The helper derives the numbers in the first
            place and leaves this None.
    """

    key: str
    desktop: int | None
    x: int
    y: int
    width: int
    height: int
    order: int | None = None

    @property
    def tie_break(self) -> tuple[int, int, str]:
        """Return the last-resort sort key for windows on the same box.

        Perfectly stacked terminals have identical geometry, so something else
        has to decide which one is first. The key alone cannot: the badges are
        keyed by outline note id and the hotkeys by X11 window id, so each
        consumer would sort the pair its own way and the arrows would land on a
        different terminal than the badge says. Whoever knows the published
        number therefore passes it in, and it wins over the key.
        """
        if self.order is None:
            return (1, 0, self.key)
        return (0, self.order, self.key)

    @property
    def center_x(self) -> float:
        """Return the horizontal center used to order windows inside a row."""
        return self.x + self.width / 2.0

    @property
    def center_y(self) -> float:
        """Return the vertical center used to group windows into rows."""
        return self.y + self.height / 2.0

    @property
    def bottom(self) -> int:
        """Return the bottom edge in root coordinates."""
        return self.y + self.height


def _shares_row(row: list[GridWindow], candidate: GridWindow) -> bool:
    """Return True when ``candidate`` belongs to the row being built.

    A window joins the current row while it genuinely shares a horizontal band
    with every member: it must overlap each of them vertically by more than
    :data:`ROW_OVERLAP_RATIO` of the shorter window. Equal-height tiles group
    exactly; a full-height column shares the top row with the tile beside it
    without swallowing the tile stacked below that one.

    Requiring a real overlap — rather than any overlap at all — is what keeps a
    portrait monitor's column numbered straight down. Stacked terminals there
    routinely bleed a few dozen pixels into each other, and a bare
    "starts above the bottom edge" test fused the whole column into a single
    row that was then ordered left to right across identical centers.

    Args:
        row: Windows already collected for the current row (non-empty).
        candidate: Next window in ascending top-edge order.

    Returns:
        True when the candidate should extend ``row`` instead of starting a new
        one.
    """
    return all(_overlaps_band(member, candidate) for member in row)


def _overlaps_band(member: GridWindow, candidate: GridWindow) -> bool:
    """Return True when two windows sit on the same horizontal band.

    Args:
        member: Window already placed in the row.
        candidate: Window being tested against it.

    Returns:
        True when their vertical overlap exceeds :data:`ROW_OVERLAP_RATIO` of
        the shorter of the two windows. Zero-height windows never match.
    """
    overlap = min(member.bottom, candidate.bottom) - max(member.y, candidate.y)
    shortest = min(member.height, candidate.height)
    if shortest <= 0:
        return False
    return overlap > shortest * ROW_OVERLAP_RATIO


def group_into_rows(windows: Iterable[GridWindow]) -> list[list[GridWindow]]:
    """Split one workspace's windows into visual rows, top row first.

    Args:
        windows: Windows of a single workspace, in any order.

    Returns:
        Rows ordered top to bottom; each row ordered left to right.
    """
    ordered = sorted(windows, key=lambda win: (win.y, win.x, win.tie_break))
    rows: list[list[GridWindow]] = []
    for window in ordered:
        if rows and _shares_row(rows[-1], window):
            rows[-1].append(window)
        else:
            rows.append([window])
    return [sorted(row, key=lambda win: (win.center_x, win.tie_break)) for row in rows]


def order_workspace(windows: Iterable[GridWindow]) -> list[GridWindow]:
    """Return one workspace's windows in row-major (``1 2 3`` / ``4 5 6``) order.

    Args:
        windows: Windows of a single workspace, in any order.

    Returns:
        A flat list: top row left to right, then the next row down.
    """
    return [window for row in group_into_rows(windows) for window in row]


def neighbor_key(
    windows: Iterable[GridWindow], key: str, direction: str
) -> str | None:
    """Return the window one step ``direction`` from ``key`` in the same grid.

    This is the rule behind the arrow shortcuts: the selection walks the very
    grid the badges number. With ``1 2 3`` over ``4 5 6``, standing on ``5``,
    left is ``4``, right is ``6`` and up is ``2``. Horizontal steps stay inside
    the window's own row; vertical steps land on the window of the adjacent row
    whose horizontal center is nearest, so rows of unequal width still line up
    the way they look on screen. The walk never wraps — at an edge there is
    simply no neighbour — and never leaves the window's own workspace.

    Args:
        windows: Candidate windows across any number of workspaces.
        key: :attr:`GridWindow.key` of the window holding the selection.
        direction: One of :data:`DIRECTIONS`.

    Returns:
        The neighbour's key, or None when ``key`` is unknown or the step would
        leave the workspace grid.

    Raises:
        ValueError: When ``direction`` is not one of :data:`DIRECTIONS`.
    """
    if direction not in DIRECTIONS:
        raise ValueError(f"unknown direction: {direction!r}")
    candidates = list(windows)
    current = next((window for window in candidates if window.key == key), None)
    if current is None:
        return None
    rows = group_into_rows(
        window for window in candidates if window.desktop == current.desktop
    )
    position = next(
        (
            (row_index, column_index)
            for row_index, row in enumerate(rows)
            for column_index, window in enumerate(row)
            if window.key == key
        ),
        None,
    )
    if position is None:
        return None
    row_index, column_index = position
    if direction in ("left", "right"):
        step = -1 if direction == "left" else 1
        target_column = column_index + step
        row = rows[row_index]
        return row[target_column].key if 0 <= target_column < len(row) else None
    target_row = row_index + (-1 if direction == "up" else 1)
    if not 0 <= target_row < len(rows):
        return None
    closest = min(
        rows[target_row],
        key=lambda window: (abs(window.center_x - current.center_x), window.tie_break),
    )
    return closest.key


def assign_workspace_indexes(windows: Iterable[GridWindow]) -> dict[str, int]:
    """Number every window ``1..N`` inside its own workspace.

    Args:
        windows: Candidate windows across any number of workspaces.

    Returns:
        Mapping of :attr:`GridWindow.key` to its 1-based row-major number.
        Every workspace restarts at ``1``.
    """
    by_desktop: dict[object, list[GridWindow]] = {}
    for window in windows:
        by_desktop.setdefault(window.desktop, []).append(window)
    indexes: dict[str, int] = {}
    for group in by_desktop.values():
        for position, window in enumerate(order_workspace(group), start=1):
            indexes[window.key] = position
    return indexes


def grid_windows_from_samples(
    samples: Mapping[str, tuple[int | None, tuple[int, int, int, int] | None]],
) -> list[GridWindow]:
    """Build grid windows from the helper's per-frame geometry samples.

    Args:
        samples: Mapping of key to ``(desktop, (x, y, width, height))`` as
            sampled from X11. Entries without geometry are skipped: an
            unmapped or unreadable window has no place in the visual grid.

    Returns:
        One :class:`GridWindow` per sample that carries geometry.
    """
    windows: list[GridWindow] = []
    for key, (desktop, geometry) in samples.items():
        if geometry is None:
            continue
        x, y, width, height = geometry
        windows.append(
            GridWindow(
                key=str(key),
                desktop=desktop,
                x=int(x),
                y=int(y),
                width=int(width),
                height=int(height),
            )
        )
    return windows
