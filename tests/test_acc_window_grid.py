"""Row-major per-workspace numbering used by the badges and focus hotkeys."""

from __future__ import annotations

from acc_window_grid import (
    GridWindow,
    MonitorRect,
    _shares_row,
    assign_monitor_ranks,
    assign_workspace_indexes,
    monitor_ranks,
    grid_windows_from_samples,
    group_into_rows,
    neighbor_key,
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


def test_slightly_overlapping_stack_numbers_top_to_bottom():
    """A portrait monitor's column is 1 2 3 4 down even when the tiles kiss.

    Live geometry from a 2160x3840 monitor: consecutive terminals overlap by a
    few dozen pixels, which used to fuse the whole column into one "row" that
    was then ordered left to right — i.e. arbitrarily, since the boxes share a
    center.
    """
    windows = [
        _tile("d", 3840, 4884, w=2160, h=1264),
        _tile("b", 3840, 2393, w=2160, h=1264),
        _tile("a", 3840, 1166, w=2160, h=1264),
        _tile("c", 3840, 3657, w=2160, h=1264),
    ]

    assert [[win.key for win in row] for row in group_into_rows(windows)] == [
        ["a"],
        ["b"],
        ["c"],
        ["d"],
    ]
    assert assign_workspace_indexes(windows) == {"a": 1, "b": 2, "c": 3, "d": 4}


def test_a_sliver_of_overlap_does_not_join_a_row():
    """Vertical position wins until the windows genuinely share a band."""
    row = [_tile("left", 0, 0, w=640, h=500)]
    assert not _shares_row(row, _tile("under", 640, 480, w=640, h=500))
    assert _shares_row(row, _tile("beside", 640, 20, w=640, h=500))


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


def test_published_order_breaks_ties_before_the_key():
    """Stacked windows follow the number they already carry, not their key.

    The badges are keyed by note id and the hotkeys by X11 id, so a tie broken
    by the key alone lets the two consumers disagree about which of two
    perfectly stacked terminals is "the first one".
    """
    windows = [
        GridWindow(key="zzz", desktop=0, x=0, y=0, width=640, height=500, order=1),
        GridWindow(key="aaa", desktop=0, x=0, y=0, width=640, height=500, order=2),
    ]

    assert [win.key for win in order_workspace(windows)] == ["zzz", "aaa"]
    assert assign_workspace_indexes(windows) == {"zzz": 1, "aaa": 2}


def test_stacked_windows_keep_their_own_numbers():
    """Two terminals on the exact same box are still two addressable badges."""
    windows = [_tile("a", 0, 0), _tile("b", 0, 0), _tile("c", 640, 0)]

    assert assign_workspace_indexes(windows) == {"a": 1, "b": 2, "c": 3}


def test_arrows_walk_stacked_windows_in_published_order():
    """An arrow step through a stacked pair follows the visible numbering."""
    windows = [
        GridWindow(key="w1", desktop=0, x=0, y=0, width=640, height=500, order=1),
        GridWindow(key="w2", desktop=0, x=0, y=0, width=640, height=500, order=2),
        GridWindow(key="w3", desktop=0, x=640, y=0, width=640, height=500, order=3),
    ]

    assert neighbor_key(windows, "w3", "left") == "w2"
    assert neighbor_key(windows, "w2", "left") == "w1"
    assert neighbor_key(windows, "w1", "left") is None
    assert neighbor_key(windows, "w1", "right") == "w2"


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


#: The live three-head layout of the machine this was written on: a landscape
#: pair stacked on the left and a portrait monitor to their right.
_LAYOUT = (
    MonitorRect(x=0, y=0, width=3840, height=2160),  # DP-0, top left
    MonitorRect(x=0, y=2160, width=3840, height=2160),  # DP-4, bottom left
    MonitorRect(x=3840, y=1166, width=2160, height=3840),  # HDMI-0, portrait
)


def test_monitors_rank_left_first_then_vertically():
    """Finish the left stack before the vertically offset right monitor."""
    ranks = monitor_ranks(_LAYOUT)

    assert [(rect.x, rect.y) for rect in ranks] == [(0, 0), (0, 2160), (3840, 1166)]


def test_windows_take_the_rank_of_the_monitor_they_sit_on():
    """A window belongs to the head that covers most of it."""
    windows = assign_monitor_ranks(
        [
            _tile("portrait", 3840, 2393, w=2160, h=1264),
            _tile("bottom", 0, 3531, w=1280, h=704),
            _tile("top", 100, 100, w=1280, h=704),
            _tile("offscreen", 20000, 20000, w=200, h=200),
        ],
        _LAYOUT,
    )

    assert {win.key: win.monitor for win in windows} == {
        "top": 0,
        "portrait": 2,
        "bottom": 1,
        "offscreen": None,
    }


def test_numbering_finishes_a_monitor_before_the_next_one():
    """Finish the upper left head, then the lower left, then the portrait.

    Sorting by root y alone would put the portrait top ahead of the lower
    left terminals, despite the portrait head sitting to their right.
    """
    windows = assign_monitor_ranks(
        [
            _tile("bottom-left", 0, 3531, w=1280, h=704),
            _tile("bottom-right", 2560, 3531, w=1280, h=704),
            _tile("portrait-top", 3840, 1166, w=2160, h=1264),
            _tile("portrait-low", 3840, 3657, w=2160, h=1264),
            _tile("upper-head", 100, 100, w=1280, h=704),
        ],
        _LAYOUT,
    )

    assert assign_workspace_indexes(windows) == {
        "upper-head": 1,
        "bottom-left": 2,
        "bottom-right": 3,
        "portrait-top": 4,
        "portrait-low": 5,
    }


def test_a_window_without_a_monitor_is_numbered_last():
    """An unplaceable window still gets a badge, after the known heads."""
    windows = assign_monitor_ranks(
        [_tile("ghost", 20000, 20000), _tile("real", 100, 100)], _LAYOUT
    )

    assert assign_workspace_indexes(windows) == {"real": 1, "ghost": 2}


def test_rows_never_merge_across_monitors():
    """Two heads at the same height keep their own rows and their own order."""
    windows = assign_monitor_ranks(
        [
            _tile("portrait-a", 3840, 2200, w=2160, h=1264),
            _tile("portrait-b", 3840, 3500, w=2160, h=1264),
            _tile("left-a", 0, 2200, w=1920, h=1264),
        ],
        _LAYOUT,
    )

    assert assign_workspace_indexes(windows) == {
        "left-a": 1,
        "portrait-a": 2,
        "portrait-b": 3,
    }


def test_arrows_cross_to_the_monitor_beside_the_current_one():
    """Right off the edge of one head lands on the head next to it."""
    windows = assign_monitor_ranks(
        [
            _tile("left", 0, 2400, w=1920, h=1264),
            _tile("portrait", 3840, 2393, w=2160, h=1264),
        ],
        _LAYOUT,
    )

    assert neighbor_key(windows, "left", "right") == "portrait"
    assert neighbor_key(windows, "portrait", "left") == "left"
    assert neighbor_key(windows, "left", "up") is None


def test_arrows_cross_to_the_monitor_below_the_current_one():
    """Down off the last row of a head reaches the head underneath it."""
    windows = assign_monitor_ranks(
        [
            _tile("upper", 100, 100, w=1280, h=704),
            _tile("lower", 100, 2400, w=1280, h=704),
        ],
        _LAYOUT,
    )

    assert neighbor_key(windows, "upper", "down") == "lower"
    assert neighbor_key(windows, "lower", "up") == "upper"


def _six_tile_workspace() -> list[GridWindow]:
    """Build the ``1 2 3`` / ``4 5 6`` example workspace of the request."""
    return [
        _tile("1", 0, 0),
        _tile("2", 640, 0),
        _tile("3", 1280, 0),
        _tile("4", 0, 500),
        _tile("5", 640, 500),
        _tile("6", 1280, 500),
    ]


def test_arrows_walk_the_grid_from_the_middle():
    """On window 5: left is 4, right is 6, up is 2, down is nothing below."""
    windows = _six_tile_workspace()
    assert neighbor_key(windows, "5", "left") == "4"
    assert neighbor_key(windows, "5", "right") == "6"
    assert neighbor_key(windows, "5", "up") == "2"
    assert neighbor_key(windows, "5", "down") is None


def test_arrows_stop_at_the_edges():
    """The selection never wraps around a row or off the last row."""
    windows = _six_tile_workspace()
    assert neighbor_key(windows, "1", "left") is None
    assert neighbor_key(windows, "3", "right") is None
    assert neighbor_key(windows, "1", "up") is None
    assert neighbor_key(windows, "2", "down") == "5"


def test_vertical_move_picks_the_closest_column():
    """A wide tile below two narrow ones is what both of them move down to."""
    windows = [
        _tile("left-top", 0, 0, w=640),
        _tile("right-top", 640, 0, w=640),
        _tile("wide-bottom", 0, 500, w=1280),
    ]
    assert neighbor_key(windows, "left-top", "down") == "wide-bottom"
    assert neighbor_key(windows, "right-top", "down") == "wide-bottom"
    # Coming back up lands on the tile whose center is nearest.
    assert neighbor_key(windows, "wide-bottom", "up") in {"left-top", "right-top"}


def test_movement_stays_inside_the_current_workspace():
    """A window on another desktop is never a neighbour."""
    windows = [
        _tile("here", 0, 0, desktop=1),
        _tile("there", 640, 0, desktop=2),
    ]
    assert neighbor_key(windows, "here", "right") is None


def test_unknown_key_and_direction_are_rejected_quietly():
    """An unpublished window has no neighbour; a bad direction raises."""
    windows = _six_tile_workspace()
    assert neighbor_key(windows, "missing", "left") is None
    try:
        neighbor_key(windows, "1", "sideways")
    except ValueError:
        pass
    else:  # pragma: no cover - the guard is the assertion
        raise AssertionError("an unknown direction must raise ValueError")


def test_workspace_five_numbers_lower_left_tiles_before_right_portrait():
    """An empty upper monitor must not put the right-hand terminal first."""
    windows = [
        _tile("right", 3840, 1166, desktop=4, w=2160, h=1264),
        _tile("other-workspace", 0, 0, desktop=0),
    ]
    for key, x, y in (
        ("one", 0, 2160), ("two", 1280, 2160), ("three", 2560, 2160),
        ("four", 0, 3240), ("five", 1280, 3240),
    ):
        windows.append(_tile(key, x, y, desktop=4, w=1280, h=1080))
    indexes = assign_workspace_indexes(assign_monitor_ranks(windows, reversed(_LAYOUT)))
    assert indexes == {
        "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
        "right": 6, "other-workspace": 1,
    }
