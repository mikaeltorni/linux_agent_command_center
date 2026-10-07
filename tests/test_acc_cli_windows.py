"""Checks for CLI window identifiers.

Coverage inventory:
- success: each given window receives one stable instance id
- success: the distinguished current window is included
- success: note id wins over the tmux name
- boundary: an empty window list yields no identifiers
- rejection: a mapping with no note, tmux, or key is not given a fake id
- success: in-progress windows, including the current one, are numbered 0..N-1
- rejection: a finished window does not consume a display id
"""

from __future__ import annotations

from acc_cli_windows import assign_in_progress_ids, identify_cli_windows


def test_each_cli_window_receives_one_identifier():
    """Check that every CLI window gets one stable identifier.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    windows = (
        {"note_id": "note-a", "tmux_name": "acc-a"},
        {"note_id": "note-b", "tmux_name": "acc-b"},
        {"note_id": "note-current", "tmux_name": "acc-current", "current": True},
    )
    identified = identify_cli_windows(windows)
    assert [row["instance_id"] for row in identified] == [
        "note-a",
        "note-b",
        "note-current",
    ]
    assert "display_id" not in identified[0]
    print(None)


def test_current_window_is_identified():
    """Check that the current CLI window keeps an identifier.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    identified = identify_cli_windows(
        ({"note_id": "note-current", "current": True},)
    )
    assert identified[0]["instance_id"] == "note-current"
    assert identified[0]["current"] is True
    print(None)


def test_identifier_prefers_note_id():
    """Check that the note id is the identifier when a tmux name is also set.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    identified = identify_cli_windows(
        ({"note_id": "note-a", "tmux_name": "acc-a", "key": "other"},)
    )
    assert identified[0]["instance_id"] == "note-a"
    print(None)


def test_identifier_falls_back_to_tmux_name():
    """Check that a window without a note id uses its tmux name.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    identified = identify_cli_windows(({"tmux_name": "acc-only"},))
    assert identified[0]["instance_id"] == "acc-only"
    print(None)


def test_empty_windows_have_no_identifiers():
    """Check that no windows produce no identifiers.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert identify_cli_windows(()) == ()
    print(None)


def test_in_progress_windows_are_numbered_from_zero_including_current():
    """Check that in-progress windows, including the current one, get 0..N-1.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    windows = (
        {"note_id": "right", "desktop": 0, "x": 400, "y": 10, "in_progress": True},
        {"note_id": "done", "desktop": 0, "x": 10, "y": 10, "phase": "DONE"},
        {
            "note_id": "current",
            "desktop": 0,
            "x": 10,
            "y": 10,
            "current": True,
            "in_progress": True,
        },
        {"note_id": "next-desk", "desktop": 1, "x": 0, "y": 0, "in_progress": True},
    )
    numbered = assign_in_progress_ids(windows)
    assert [row["instance_id"] for row in numbered] == [
        "current",
        "right",
        "next-desk",
    ]
    assert [row["display_id"] for row in numbered] == [0, 1, 2]
    assert numbered[0]["current"] is True
    print(None)


def test_finished_windows_do_not_take_a_display_id():
    """Check that a done window leaves the in-progress numbers contiguous.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    numbered = assign_in_progress_ids(
        (
            {"note_id": "live", "in_progress": True},
            {"note_id": "finished", "in_progress": False},
        )
    )
    assert [row["instance_id"] for row in numbered] == ["live"]
    assert numbered[0]["display_id"] == 0
    print(None)


def test_blank_window_is_not_given_a_fake_identifier():
    """Check that a mapping with no identity is left out.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    identified = identify_cli_windows(({"note_id": "  ", "tmux_name": ""},))
    assert identified == ()
    print(None)
