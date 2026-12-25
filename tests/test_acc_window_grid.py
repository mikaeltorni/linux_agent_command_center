"""Per-workspace numbering used by the badges, and the arrow steps between windows."""

import subprocess

import pytest

import window_selector
from acc_window_index import IndexedWindow, publish_window_index
from kitty_outline_window_reads import MonitorRect, number_windows

LAYOUT = (
    MonitorRect(3840, 1166, 2160, 3840),  # portrait
    MonitorRect(0, 2160, 3840, 2160),  # bottom left
    MonitorRect(0, 0, 3840, 2160),  # top left
)
SIX = {
    "1": (0, 0, 640, 500), "2": (640, 0, 640, 500), "3": (1280, 0, 640, 500),
    "4": (0, 500, 640, 500), "5": (640, 500, 640, 500), "6": (1280, 500, 640, 500),
}
SIDE = {"left": (0, 2400, 1920, 1264), "portrait": (3840, 2393, 2160, 1264)}
BELOW = {"upper": (100, 100, 1280, 1080), "lower": (100, 2400, 1920, 1264)}
WIDE = {"left-top": (0, 0, 640, 500), "right-top": (640, 0, 640, 500), "wide": (0, 500, 1280, 500)}


def _order(boxes, monitors=()):
    """List the windows of one workspace in badge order.

    Parameters: boxes - box per window; monitors - layout.
    Returns: the keys by number.
    """
    print(f"boxes={boxes} monitors={monitors}")
    placed = number_windows({key: (0, box) for key, box in boxes.items()}, monitors)
    result = sorted(placed, key=lambda key: placed[key][0])
    assert [placed[key][0] for key in result] == list(range(1, len(boxes) + 1))
    print(result)
    return result


@pytest.mark.parametrize("boxes, monitors", [
    pytest.param(SIX, (), id="rows of three"),
    pytest.param({"tall": (0, 0, 960, 1000), "top": (960, 0, 960, 500), "bottom": (960, 500, 960, 500)}, (),
                 id="full height column takes one number"),
    pytest.param({"a": (3840, 1166, 2160, 1264), "b": (3840, 2393, 2160, 1264), "c": (3840, 3657, 2160, 1264)}, (),
                 id="slight overlap does not join rows"),
    pytest.param({"a": (0, 0, 640, 500), "b": (0, 0, 640, 500)}, (), id="same box falls back to the key"),
    pytest.param({"upper": (100, 100, 1280, 704), "bottom-left": (0, 3531, 1280, 704),
                  "bottom-right": (2560, 3531, 1280, 704), "portrait-top": (3840, 1166, 2160, 1264),
                  "portrait-low": (3840, 3657, 2160, 1264)}, LAYOUT, id="a monitor ends before the next starts"),
    pytest.param({"real": (100, 100, 640, 500), "ghost": (20000, 20000, 640, 500)}, LAYOUT,
                 id="window outside every monitor comes last"),
    pytest.param({"left": (0, 2200, 1920, 1264), "portrait-a": (3840, 2200, 2160, 1264),
                  "portrait-b": (3840, 3500, 2160, 1264)}, LAYOUT, id="rows stay on their monitor"),
    pytest.param({"one": (0, 2160, 1280, 1080), "two": (1280, 2160, 1280, 1080), "three": (2560, 2160, 1280, 1080),
                  "four": (0, 3240, 1280, 1080), "five": (1280, 3240, 1280, 1080),
                  "right": (3840, 1166, 2160, 1264)}, LAYOUT, id="empty upper monitor changes nothing"),
    pytest.param({}, LAYOUT, id="no windows"),
])
def test_windows_are_numbered_in_reading_order(boxes, monitors):
    """Badges follow the listed order whatever order the windows arrive in.

    Parameters: boxes - boxes in expected order; monitors - layout.
    Returns: None.
    """
    print(f"boxes={boxes} monitors={monitors}")
    assert _order(boxes, monitors) == list(boxes)
    assert _order(dict(reversed(boxes.items())), monitors) == list(boxes)
    print(None)


def test_each_workspace_starts_at_one_and_missing_windows_get_no_number():
    """Workspaces count separately; an unknown workspace is one of its own.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    box = (0, 0, 640, 500)
    placed = number_windows({
        "a": (0, box), "b": (0, (640, 0, 640, 500)), "c": (1, box), "x": (None, box), "gone": (0, None),
    }, LAYOUT)
    assert placed == {"a": [1, 0], "b": [2, 0], "c": [1, 0], "x": [1, 0]}
    print(None)


def test_monitor_ranks_go_left_then_top():
    """Each window gets the rank of the monitor that covers most of it.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    boxes = {"top": (100, 100, 1280, 704), "bottom": (0, 3531, 1280, 704),
             "portrait": (3840, 2393, 2160, 1264), "off": (20000, 20000, 200, 200)}
    placed = number_windows({key: (0, box) for key, box in boxes.items()}, LAYOUT)
    assert {key: rank for key, (_, rank) in placed.items()} == {"top": 0, "bottom": 1, "portrait": 2, "off": None}
    print(None)


@pytest.mark.parametrize("boxes, monitors, start, steps", [
    pytest.param(SIX, (), "5", {"left": "4", "right": "6", "up": "2", "down": None}, id="middle of a grid"),
    pytest.param(SIX, (), "1", {"left": None, "up": None, "right": "2", "down": "4"}, id="corner never wraps"),
    pytest.param(SIDE, LAYOUT, "left", {"right": "portrait", "up": None}, id="across to the next monitor"),
    pytest.param(SIDE, LAYOUT, "portrait", {"left": "left"}, id="back across"),
    pytest.param(BELOW, LAYOUT, "upper", {"down": "lower"}, id="monitor below"),
    pytest.param(BELOW, LAYOUT, "lower", {"up": "upper"}, id="monitor above"),
    pytest.param(WIDE, (), "right-top", {"down": "wide"}, id="wide window below"),
    pytest.param(WIDE, (), "wide", {"up": "left-top"}, id="equally close columns take the first"),
])
def test_arrows_step_between_windows(tmp_path, monkeypatch, boxes, monitors, start, steps):
    """An arrow reaches the window that lies that way, on the published numbering.

    Parameters: tmp_path - state folder; monkeypatch - environment fixture; boxes - box per window;
        monitors - layout; start - focused window; steps - expected window per direction.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} boxes={boxes} monitors={monitors} start={start} steps={steps}")
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    placed = number_windows({key: (0, box) for key, box in boxes.items()}, monitors)
    ids = {key: 100 + index for index, key in enumerate(boxes)}
    publish_window_index(
        [IndexedWindow(key, placed[key][0], ids[key], 0, *box, placed[key][1]) for key, box in boxes.items()],
        tmp_path / "outline_window_index.json",
    )
    for direction, expected in steps.items():
        focused = []

        def run(argv, **kwargs):
            """Answer as xdotool.

            Parameters: argv - command; kwargs - unused options.
            Returns: the finished command.
            """
            print(f"argv={argv} kwargs={kwargs}")
            if argv[1] == "windowactivate":
                focused.append(int(argv[-1]))
            output = {"get_desktop": "0", "getactivewindow": str(ids[start])}.get(argv[1], "")
            result = subprocess.CompletedProcess(argv, 0, stdout=output, stderr="")
            print(result)
            return result

        status = window_selector.main(["--move", direction], which=lambda _name: "xdotool", run=run)
        assert (status, focused) == ((0, [ids[expected]]) if expected else (1, [])), direction
    print(None)
