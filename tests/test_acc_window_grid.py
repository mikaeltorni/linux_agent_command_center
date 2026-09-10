"""Row-major per-workspace numbering used by the badges and focus hotkeys."""

from __future__ import annotations

from acc_window_grid import (
    GridWindow,
    assign_workspace_indexes,
    grid_windows_from_samples,
    group_into_rows,
    order_workspace,
)


def _tile(key: str, x: int, y: int, desktop: int = 0, w: int = 640, h: int = 500):
    """Build one grid window at a tile position."""
    return GridWindow(key=key, desktop=desktop, x=x, y=y, width=w, height=h)


def test_six_windows_number_row_major():
    """Three across the top row are 1 2 3; the second row is 4 5 6."""
    windows = [
        _tile("c", 1280, 0),
        _tile("f", 1280, 500),
        _tile("a", 0, 0),
        _tile("e", 640, 500),
        _tile("b", 640, 0),
        _tile("d", 0, 500),
    ]
    assert assign_workspace_indexes(windows) == {
        "a": 1,
        "b": 2,
        "c": 3,
        "d": 4,
        "e": 5,
        "f": 6,
    }


def test_each_workspace_restarts_at_one():
    """Numbering is per workspace, so every desktop has its own window 1."""
    windows = [
        _tile("w0-left", 0, 0, desktop=0),
        _tile("w0-right", 640, 0, desktop=0),
        _tile("w1-left", 0, 0, desktop=1),
        _tile("w1-right", 640, 0, desktop=1),
    ]
    assert assign_workspace_indexes(windows) == {
        "w0-left": 1,
        "w0-right": 2,
        "w1-left": 1,
        "w1-right": 2,
    }


def test_moving_a_window_renumbers_from_geometry():
    """Swapping two tiles swaps their numbers — the order is purely visual."""
    before = assign_workspace_indexes([_tile("a", 0, 0), _tile("b", 640, 0)])
    after = assign_workspace_indexes([_tile("a", 640, 0), _tile("b", 0, 0)])
    assert before == {"a": 1, "b": 2}
    assert after == {"a": 2, "b": 1}


def test_full_height_column_beside_stacked_tiles_stays_its_own_row_member():
    """A tall left tile must not swallow the right column's second window."""
    windows = [
        _tile("tall", 0, 0, w=960, h=1000),
        _tile("top", 960, 0, w=960, h=500),
        _tile("bottom", 960, 500, w=960, h=500),
    ]
    rows = group_into_rows(windows)
    assert [[win.key for win in row] for row in rows] == [["tall", "top"], ["bottom"]]
    assert assign_workspace_indexes(windows) == {"tall": 1, "top": 2, "bottom": 3}


def test_unknown_desktop_windows_group_together():
    """Windows whose desktop could not be read still get stable numbers."""
    windows = [
        GridWindow("x", None, 640, 0, 640, 500),
        GridWindow("y", None, 0, 0, 640, 500),
    ]
    assert assign_workspace_indexes(windows) == {"y": 1, "x": 2}


def test_order_workspace_is_stable_for_identical_boxes():
    """Perfectly overlapping windows fall back to their key for a stable order."""
    windows = [_tile("b", 0, 0), _tile("a", 0, 0)]
    assert [win.key for win in order_workspace(windows)] == ["a", "b"]


def test_grid_windows_from_samples_skips_frames_without_geometry():
    """A frame X11 could not measure has no place in the visual grid."""
    windows = grid_windows_from_samples(
        {
            "live": (2, (0, 0, 640, 500)),
            "gone": (2, None),
        }
    )
    assert [win.key for win in windows] == ["live"]
    assert windows[0].desktop == 2
    assert (windows[0].x, windows[0].y, windows[0].width, windows[0].height) == (
        0,
        0,
        640,
        500,
    )


def test_single_window_is_number_one():
    """The common one-terminal workspace still gets a badge."""
    assert assign_workspace_indexes([_tile("only", 0, 0)]) == {"only": 1}


def test_no_windows_yields_no_numbers():
    """An empty workspace produces an empty mapping, not an error."""
    assert assign_workspace_indexes([]) == {}
