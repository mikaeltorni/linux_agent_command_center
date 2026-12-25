"""test_acc_cli_windows checks: identifiers scenarios (split from tests/test_acc_cli_windows.py)."""

from __future__ import annotations
from acc_cli_windows import assign_in_progress_ids, identify_cli_windows

from test_acc_cli_windows_common import _publish_display_ids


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


def test_in_progress_windows_keep_reserved_ids_including_current():
    """Check that active windows keep IDs reserved alongside finished windows.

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
    assert [row["display_id"] for row in numbered] == [1, 2, 3]
    assert numbered[0]["current"] is True
    print(None)


def test_finished_windows_are_omitted_from_active_results():
    """Check that a done window is omitted from the in-progress result.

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


def test_present_windows_are_numbered_including_idle_ones():
    """Check that every outlined window gets a display id, idle ones included.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from acc_cli_windows import assign_present_cli_window_ids

    numbered = assign_present_cli_window_ids((
        {"note_id": "running", "desktop": 4, "x": 2560, "y": 2160, "in_progress": True},
        {"note_id": "cx2", "desktop": 4, "x": 1280, "y": 2160, "phase": "DONE"},
        {"note_id": "gk-idle", "desktop": 4, "x": 4000, "y": 2160, "in_progress": False},
    ))
    assert [row["instance_id"] for row in numbered] == ["cx2", "running", "gk-idle"]
    assert [row["display_id"] for row in numbered] == [0, 1, 2]
    assert [row["in_progress"] for row in numbered] == [False, True, False]
    print(None)


def test_idle_displayed_id_is_not_a_wait_target(tmp_path, capsys):
    """Check that a visible idle id does not start a wait.

    Parameters: tmp_path - pytest temporary directory; capsys - pytest stdout
        and stderr capture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} capsys={capsys}")
    from acc_cli_windows import (
        DONE_ENV_NAME,
        NO_IN_PROGRESS_MESSAGE,
        parse_cli_window_selector,
        publish_cli_window_ids,
        cli_window_ids_path,
        resolve_cli_window_selection,
        wait_for_selected_cli_windows,
    )

    rows = (
        {
            "instance_id": "cx2",
            "display_id": 0,
            "note_id": "cx2",
            "desktop": 4,
            "in_progress": False,
        },
        {
            "instance_id": "gk1",
            "display_id": 1,
            "note_id": "gk1",
            "desktop": 4,
            "in_progress": True,
        },
    )
    publish_cli_window_ids(rows, cli_window_ids_path(tmp_path))
    idle_ids, idle_instances = resolve_cli_window_selection(
        parse_cli_window_selector("0"),
        rows,
    )
    assert idle_ids == (0,)
    assert idle_instances is None
    running_ids, running_instances = resolve_cli_window_selection(
        parse_cli_window_selector("all"),
        rows,
    )
    assert running_ids == (1,)
    assert running_instances == ("gk1",)
    env_file = tmp_path / "env"
    env_file.write_text(f"export {DONE_ENV_NAME}=''\n", encoding="utf-8")
    capsys.readouterr()
    slept = {"count": 0}

    def reject_sleep(seconds):
        """Record a poll that an idle id must not request.

        Parameters: seconds - poll delay that must not be requested.
        Returns: None.
        """
        print(f"seconds={seconds}")
        slept["count"] += 1
        print(None)

    code = wait_for_selected_cli_windows(
        parse_cli_window_selector("0"),
        state_dir=tmp_path,
        env_file=env_file,
        sleep=reject_sleep,
    )
    assert code == 1
    assert slept["count"] == 0
    assert NO_IN_PROGRESS_MESSAGE in capsys.readouterr().out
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


def test_missing_display_id_is_not_painted():
    """Check that a window without a display id gets no number.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from kitty_outline_helper import plan_window_id_paint

    assert plan_window_id_paint(
        None,
        banner_box=(100, 8, 44, 20),
        cx_text="CX1",
        cx_text_width=20,
        pad_x=10,
    ) is None
    assert plan_window_id_paint(
        -1,
        banner_box=(100, 8, 44, 20),
        cx_text="CX1",
        cx_text_width=20,
        pad_x=10,
    ) is None
    print(None)


def test_workspace_badge_stays_separate_from_global_display_ids():
    """Check that workspace badges still restart at 1 on each desktop.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from kitty_outline_window_reads import number_windows

    badges = {key: number for key, (number, _) in number_windows({
        "a": (0, (0, 0, 10, 10)),
        "b": (0, (20, 0, 10, 10)),
        "c": (1, (0, 0, 10, 10)),
    }, ()).items()}
    assert badges == {"a": 1, "b": 2, "c": 1}
    numbered = assign_in_progress_ids((
        {"note_id": "a", "desktop": 0, "x": 0, "y": 0, "in_progress": True},
        {"note_id": "b", "desktop": 0, "x": 20, "y": 0, "in_progress": True},
        {
            "note_id": "c",
            "desktop": 1,
            "x": 0,
            "y": 0,
            "in_progress": True,
            "current": True,
        },
    ))
    assert [row["display_id"] for row in numbered] == [0, 1, 2]
    assert numbered[2]["current"] is True
    print(None)


def test_published_ids_match_the_assigned_numbers(tmp_path):
    """Check that the published id file keeps the assigned display ids.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import json

    from acc_cli_windows import publish_cli_window_ids

    numbered = assign_in_progress_ids((
        {"note_id": "current", "desktop": 0, "x": 0, "y": 0, "in_progress": True, "current": True},
        {"note_id": "other", "desktop": 0, "x": 40, "y": 0, "in_progress": True},
    ))
    path = tmp_path / "cli_window_ids.json"
    assert publish_cli_window_ids(numbered, path) is True
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert [row["display_id"] for row in payload["windows"]] == [0, 1]
    assert payload["windows"][0]["instance_id"] == "current"
    print(None)


def test_done_outline_is_excluded_from_the_progress_map():
    """Check that a DONE window is not marked in progress for the outline.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from unittest.mock import MagicMock

    from kitty_outline import KittyOutlineSync, KittyOutlineTarget, OutlineNoteInput

    frames = MagicMock()
    syncer = KittyOutlineSync(which=lambda _name: None, frame_controller=frames)
    syncer.sync(
        notes=[
            OutlineNoteInput(note_id="live"),
            OutlineNoteInput(note_id="done"),
        ],
        phases={"live": "RUNNING", "done": "DONE"},
        targets=[
            KittyOutlineTarget(
                note_id="live",
                listen_on="unix:@live",
                window_id="1",
                platform_window_id=11,
            ),
            KittyOutlineTarget(
                note_id="done",
                listen_on="unix:@done",
                window_id="2",
                platform_window_id=22,
            ),
        ],
        focused_window_id=1,
    )
    progress = frames.sync_desired.call_args.kwargs["progress"]
    assert progress["live"] is True
    assert progress["done"] is False
    print(None)
