"""Checks for CLI window identifiers.

Coverage inventory:
- success: each given window receives one stable instance id
- success: the distinguished current window is included
- success: note id wins over the tmux name
- boundary: an empty window list yields no identifiers
- rejection: a mapping with no note, tmux, or key is not given a fake id
- success: in-progress windows, including the current one, are numbered 0..N-1
- rejection: a finished window does not consume a display id
- success: the helper paint path places a white unfilled number at the CX banner's right edge
- success: the window-id glyph does not use a ParentRelative background
- success: glyph ink packs only bright digit pixels, LSB first
- rejection: black and titlebar gray are not treated as digit ink
- rejection: a missing or negative display id is not painted
- success: the per-workspace badge stays 1-based while display ids are global
- success: published cli window ids match the assigned numbers
- success: a DONE outline is marked not in progress and a running one is
- success: a DONE instance id is merged into ACC_CLI_WINDOW_DONE
- rejection: a running window is not recorded finished
- success: an in-progress window that leaves the live set is recorded finished
- rejection: pytest without ACC_CLI_WINDOW_ENV_FILE does not rewrite the user env file
- success: a quoted instance id round-trips and other export lines stay
- success: acc w 2,4 exits 0 when those instances are already recorded done
- rejection: a selector that is not an id list, a missing id, or an unfinished id exits 1
- rejection: acc w with a missing or extra selector is rejected by the dispatcher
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
    """Check that a visible idle id does not start a wait or the five-second pause.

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
    slept = {"count": 0, "delay": 0}

    def reject_sleep(seconds):
        """Record a poll that an idle id must not request.

        Parameters: seconds - poll delay that must not be requested.
        Returns: None.
        """
        print(f"seconds={seconds}")
        slept["count"] += 1
        print(None)

    def reject_delay(seconds):
        """Record a success delay that an idle id must not request.

        Parameters: seconds - delay that must not be requested.
        Returns: None.
        """
        print(f"seconds={seconds}")
        slept["delay"] += 1
        print(None)

    code = wait_for_selected_cli_windows(
        parse_cli_window_selector("0"),
        state_dir=tmp_path,
        env_file=env_file,
        sleep=reject_sleep,
        delay_sleep=reject_delay,
    )
    assert code == 1
    assert slept["count"] == 0
    assert slept["delay"] == 0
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


def test_window_id_paint_is_white_beside_the_cx_indicator():
    """Check that the helper paints a white number outside the CX chip.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from kitty_outline_helper import plan_window_id_paint

    paint = plan_window_id_paint(
        2,
        banner_box=(100, 8, 44, 20),
        cx_text="CX3",
        cx_text_width=24,
        pad_x=10,
    )
    assert paint is not None
    assert paint.text == "2"
    assert paint.rgb == (255, 255, 255)
    assert paint.background is None
    assert paint.filled is False
    assert paint.x == 144
    assert paint.y == 8
    assert paint.x >= 100 + 10 + 24
    gk = plan_window_id_paint(
        0,
        banner_box=(52, 16, 44, 22),
        cx_text="GK1",
        cx_text_width=0,
        pad_x=10,
        pad_y=3,
    )
    assert gk is not None
    assert gk.text == "0"
    assert gk.rgb == (255, 255, 255)
    assert gk.background is None
    assert gk.filled is False
    assert gk.x == 96
    assert gk.y == 19
    print(None)


def test_window_id_glyph_clips_to_white_digits():
    """Check that the glyph mask is the white digit and not a parent-relative box.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from kitty_outline_helper import (
        glyph_ink_bitmap,
        pixel_is_glyph_ink,
        window_id_uses_parent_relative,
    )

    assert window_id_uses_parent_relative() is False
    assert pixel_is_glyph_ink(0xFFFFFF) is True
    assert pixel_is_glyph_ink(0x808080) is True
    assert pixel_is_glyph_ink(0) is False
    assert pixel_is_glyph_ink(0x2C2C2C) is False
    bitmap = glyph_ink_bitmap(
        9,
        1,
        (True, True, False, False, False, False, False, False, True),
    )
    assert bitmap == bytes((0x03, 0x01))
    assert glyph_ink_bitmap(8, 1, (False,) * 8) == bytes(1)
    assert glyph_ink_bitmap(0, 1, (True,)) == b""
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
    from acc_window_grid import GridWindow, assign_workspace_indexes

    badges = assign_workspace_indexes((
        GridWindow("a", 0, 0, 0, 10, 10),
        GridWindow("b", 0, 20, 0, 10, 10),
        GridWindow("c", 1, 0, 0, 10, 10),
    ))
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


def test_installers_copy_the_cli_window_module():
    """Check that both installers deploy the module the outline helper imports.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    for relative in ("lib/codex_agent_tracker.sh", "scripts/install_standalone.sh"):
        source = (root / relative).read_text(encoding="utf-8")
        assert '"$bin_dir/acc_cli_windows.py"' in source, relative
    print(None)


def test_done_instance_is_recorded_once_and_keeps_other_env_lines(tmp_path, monkeypatch):
    """Record a finished instance once and leave unrelated exports in place.

    Parameters: tmp_path - pytest temporary directory; monkeypatch - pytest
        environment patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from acc_cli_windows import (
        DONE_ENV_NAME,
        parse_done_instance_ids,
        remember_finished_cli_windows,
    )

    monkeypatch.setenv(DONE_ENV_NAME, "")
    env_file = tmp_path / "env"
    env_file.write_text("export ACC_KEEP='stay'\n", encoding="utf-8")
    first = remember_finished_cli_windows(
        ({"note_id": "it's", "phase": "DONE"}, {"note_id": "still", "phase": "RUNNING"}),
        state_dir=tmp_path,
        env_file=env_file,
    )
    assert first == ("it's",)
    text = env_file.read_text(encoding="utf-8")
    assert "export ACC_KEEP='stay'" in text
    assert text.count(f"export {DONE_ENV_NAME}=") == 1
    assert parse_done_instance_ids(text) == ("it's",)
    second = remember_finished_cli_windows(
        ({"note_id": "it's", "phase": "DONE"}, {"note_id": "still", "phase": "RUNNING"}),
        state_dir=tmp_path,
        env_file=env_file,
    )
    assert second == ("it's",)
    assert env_file.read_text(encoding="utf-8").count(f"export {DONE_ENV_NAME}=") == 1
    print(None)


def test_running_window_is_not_recorded_done(tmp_path, monkeypatch):
    """Leave the env record empty while every window is still in progress.

    Parameters: tmp_path - pytest temporary directory; monkeypatch - pytest
        environment patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from acc_cli_windows import DONE_ENV_NAME, remember_finished_cli_windows

    monkeypatch.setenv(DONE_ENV_NAME, "")
    env_file = tmp_path / "env"
    recorded = remember_finished_cli_windows(
        ({"note_id": "busy", "phase": "RUNNING"},),
        state_dir=tmp_path,
        env_file=env_file,
    )
    assert recorded == ()
    assert not env_file.exists()
    print(None)


def test_vanished_in_progress_window_is_recorded_done(tmp_path, monkeypatch):
    """Record an instance that was in progress and then left the live set.

    Parameters: tmp_path - pytest temporary directory; monkeypatch - pytest
        environment patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from acc_cli_windows import DONE_ENV_NAME, remember_finished_cli_windows

    monkeypatch.setenv(DONE_ENV_NAME, "")
    env_file = tmp_path / "env"
    env_file.write_text("export OTHER=1\n", encoding="utf-8")
    staying = remember_finished_cli_windows(
        ({"note_id": "live-note", "phase": "RUNNING"},),
        state_dir=tmp_path,
        env_file=env_file,
    )
    assert staying == ()
    recorded = remember_finished_cli_windows(
        (),
        state_dir=tmp_path,
        env_file=env_file,
    )
    assert recorded == ("live-note",)
    again = remember_finished_cli_windows((), state_dir=tmp_path, env_file=env_file)
    assert again == ("live-note",)
    text = env_file.read_text(encoding="utf-8")
    assert "export OTHER=1" in text
    assert text.count(f"export {DONE_ENV_NAME}=") == 1
    print(None)


def test_pytest_guard_does_not_touch_the_user_env_file(tmp_path, monkeypatch):
    """Skip the user's tracker env file when pytest has no env override.

    Parameters: tmp_path - pytest temporary directory; monkeypatch - pytest
        environment patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import os
    from pathlib import Path

    from acc_cli_windows import cli_window_env_path, remember_finished_cli_windows

    monkeypatch.delenv("ACC_CLI_WINDOW_ENV_FILE", raising=False)
    assert os.environ.get("PYTEST_CURRENT_TEST")
    assert cli_window_env_path() is None
    user_env = Path.home() / ".config" / "codex-agent-tracker" / "env"
    before = user_env.read_bytes() if user_env.is_file() else None
    remember_finished_cli_windows(
        ({"note_id": "should-not-land", "phase": "DONE"},),
        state_dir=tmp_path,
    )
    after = user_env.read_bytes() if user_env.is_file() else None
    assert before == after
    print(None)


def _publish_display_ids(state_dir, rows):
    """Publish display-id rows into one temporary tracker state directory.

    Parameters: state_dir - temporary state directory; rows - window rows.
    Returns: None.
    """
    print(f"state_dir={state_dir} rows={rows}")
    from acc_cli_windows import cli_window_ids_path, publish_cli_window_ids

    publish_cli_window_ids(rows, cli_window_ids_path(state_dir))
    print(None)


def test_id_selector_parses_two_and_four():
    """Check that 2,4 is the display ids two and four.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from acc_cli_windows import parse_cli_window_selector

    assert parse_cli_window_selector("2,4") == ("ids", (2, 4))
    assert parse_cli_window_selector("all") == ("all", ())
    assert parse_cli_window_selector("WS1-8") == ("workspaces", (1, 8))
    assert parse_cli_window_selector("ws1-2") == ("workspaces", (1, 2))
    assert parse_cli_window_selector("WS8-1") is None
    assert parse_cli_window_selector("") is None
    assert parse_cli_window_selector("2,x") is None
    print(None)


def test_acc_w_exits_zero_only_when_selected_instances_are_done(tmp_path, monkeypatch):
    """Exit 0 for ids 2 and 4 only after both instances are recorded done.

    Parameters: tmp_path - pytest temporary directory; monkeypatch - pytest
        environment patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import time

    from acc_cli_windows import DONE_ENV_NAME, finish_selected_cli_windows

    monkeypatch.setenv(DONE_ENV_NAME, "")
    env_file = tmp_path / "env"
    env_file.write_text(f"export {DONE_ENV_NAME}='id-2'\n", encoding="utf-8")
    _publish_display_ids(tmp_path, (
        {"instance_id": "id-0", "display_id": 0, "note_id": "id-0"},
        {"instance_id": "id-2", "display_id": 2, "note_id": "id-2"},
        {"instance_id": "id-4", "display_id": 4, "note_id": "id-4"},
    ))
    started = time.monotonic()
    waiting = finish_selected_cli_windows(
        (2, 4),
        state_dir=tmp_path,
        env_file=env_file,
    )
    assert waiting == 1
    assert time.monotonic() - started < 1
    env_file.write_text(f"export {DONE_ENV_NAME}='id-2,id-4'\n", encoding="utf-8")
    finished = finish_selected_cli_windows(
        (2, 4),
        state_dir=tmp_path,
        env_file=env_file,
    )
    assert finished == 0
    missing = finish_selected_cli_windows(
        (2, 9),
        state_dir=tmp_path,
        env_file=env_file,
    )
    assert missing == 1
    print(None)


def test_wait_follows_the_snapshotted_instance_not_a_reused_display_id(tmp_path):
    """Keep waiting when a new window reuses the display id of the one we chose.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from acc_cli_windows import (
        DONE_ENV_NAME,
        parse_cli_window_selector,
        publish_cli_window_ids,
        cli_window_ids_path,
        wait_for_selected_cli_windows,
    )

    env_file = tmp_path / "env"
    env_file.write_text(f"export {DONE_ENV_NAME}=''\n", encoding="utf-8")
    rows = (
        {"instance_id": "old-2", "display_id": 2, "note_id": "old-2"},
        {"instance_id": "old-4", "display_id": 4, "note_id": "old-4"},
    )
    publish_cli_window_ids(rows, cli_window_ids_path(tmp_path))
    calls = {"count": 0}
    delays = []

    def release(seconds):
        """Record the original instances only after a reused id is already done.

        Parameters: seconds - poll delay requested by the wait.
        Returns: None.
        """
        print(f"seconds={seconds}")
        calls["count"] += 1
        if calls["count"] == 1:
            publish_cli_window_ids((
                {"instance_id": "new-2", "display_id": 2, "note_id": "new-2"},
                {"instance_id": "old-4", "display_id": 4, "note_id": "old-4"},
            ), cli_window_ids_path(tmp_path))
            env_file.write_text(
                f"export {DONE_ENV_NAME}='new-2,old-4'\n",
                encoding="utf-8",
            )
        else:
            env_file.write_text(
                f"export {DONE_ENV_NAME}='new-2,old-4,old-2'\n",
                encoding="utf-8",
            )
        print(None)

    def record_delay(seconds):
        """Record the success delay without sleeping.

        Parameters: seconds - delay requested after the instances are done.
        Returns: None.
        """
        print(f"seconds={seconds}")
        delays.append(seconds)
        print(None)

    code = wait_for_selected_cli_windows(
        parse_cli_window_selector("2,4"),
        state_dir=tmp_path,
        env_file=env_file,
        poll_seconds=0.2,
        sleep=release,
        delay_sleep=record_delay,
    )
    assert code == 0
    assert calls["count"] >= 2
    assert delays == [5]
    print(None)


def test_all_and_workspace_range_wait_for_matching_in_progress_windows(tmp_path, capsys):
    """Wait for every in-progress window, or only the windows on a workspace range.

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
        wait_for_selected_cli_windows,
    )

    env_file = tmp_path / "env"
    env_file.write_text(f"export {DONE_ENV_NAME}=''\n", encoding="utf-8")
    publish_cli_window_ids((
        {"instance_id": "desk-0", "display_id": 0, "note_id": "desk-0", "desktop": 0},
        {"instance_id": "desk-7", "display_id": 1, "note_id": "desk-7", "desktop": 7},
        {"instance_id": "desk-8", "display_id": 2, "note_id": "desk-8", "desktop": 8},
    ), cli_window_ids_path(tmp_path))
    slept = {"count": 0, "delay": 0}

    def reject_sleep(seconds):
        """Record a poll that an empty selection must not request.

        Parameters: seconds - poll delay that must not be requested.
        Returns: None.
        """
        print(f"seconds={seconds}")
        slept["count"] += 1
        print(None)

    def reject_delay(seconds):
        """Record a success delay that an empty selection must not request.

        Parameters: seconds - delay that must not be requested.
        Returns: None.
        """
        print(f"seconds={seconds}")
        slept["delay"] += 1
        print(None)

    capsys.readouterr()
    empty = wait_for_selected_cli_windows(
        parse_cli_window_selector("all"),
        state_dir=tmp_path / "missing",
        env_file=env_file,
        sleep=reject_sleep,
        delay_sleep=reject_delay,
    )
    empty_out = capsys.readouterr().out
    assert empty == 1
    assert slept["count"] == 0
    assert slept["delay"] == 0
    assert NO_IN_PROGRESS_MESSAGE in empty_out
    calls = {"count": 0}
    delays = []

    def release(seconds):
        """Mark the snapshotted instances done after the wait has started.

        Parameters: seconds - poll delay requested by the wait.
        Returns: None.
        """
        print(f"seconds={seconds}")
        calls["count"] += 1
        env_file.write_text(
            f"export {DONE_ENV_NAME}='desk-0,desk-7,desk-8'\n",
            encoding="utf-8",
        )
        print(None)

    def record_delay(seconds):
        """Record the success delay without sleeping.

        Parameters: seconds - delay requested after the instances are done.
        Returns: None.
        """
        print(f"seconds={seconds}")
        delays.append(seconds)
        print(None)

    code = wait_for_selected_cli_windows(
        parse_cli_window_selector("all"),
        state_dir=tmp_path,
        env_file=env_file,
        sleep=release,
        delay_sleep=record_delay,
    )
    assert code == 0
    assert calls["count"] == 1
    assert delays == [5]
    env_file.write_text(f"export {DONE_ENV_NAME}='desk-8'\n", encoding="utf-8")
    outside = {"count": 0}

    def release_range(seconds):
        """Mark only the workspace-range instances done.

        Parameters: seconds - poll delay requested by the wait.
        Returns: None.
        """
        print(f"seconds={seconds}")
        outside["count"] += 1
        env_file.write_text(
            f"export {DONE_ENV_NAME}='desk-0,desk-7'\n",
            encoding="utf-8",
        )
        print(None)

    range_delays = []

    def record_range_delay(seconds):
        """Record the workspace-range success delay without sleeping.

        Parameters: seconds - delay requested after the instances are done.
        Returns: None.
        """
        print(f"seconds={seconds}")
        range_delays.append(seconds)
        print(None)

    ranged = wait_for_selected_cli_windows(
        parse_cli_window_selector("WS1-8"),
        state_dir=tmp_path,
        env_file=env_file,
        sleep=release_range,
        delay_sleep=record_range_delay,
    )
    assert ranged == 0
    assert outside["count"] == 1
    assert range_delays == [5]
    print(None)


def test_acc_w_command_continues_only_for_finished_ids(tmp_path):
    """Run the dispatcher w command for a finished id list and an unfinished one.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import json
    import os
    import subprocess
    import sys
    import time
    from pathlib import Path

    from acc_cli_windows import cli_window_ids_path, publish_cli_window_ids

    root = Path(__file__).resolve().parent.parent
    env_file = tmp_path / "env"
    env_file.write_text("export ACC_CLI_WINDOW_DONE='id-2,id-4'\n", encoding="utf-8")
    publish_cli_window_ids((
        {"instance_id": "id-2", "display_id": 2, "note_id": "id-2", "desktop": 0, "x": 1, "y": 2},
        {"instance_id": "id-4", "display_id": 4, "note_id": "id-4", "desktop": 1, "x": 3, "y": 4},
    ), cli_window_ids_path(tmp_path))
    snapshot = {
        "by_note_id": {
            "id-2": {
                "phase": "RUNNING",
                "phase_reason": "in-flight-footer",
                "tmux_name": "acc-codex-2",
                "project_path": "/tmp/demo",
                "task_time_estimate": {
                    "status": "learning",
                    "label": "learning time estimates",
                    "remaining_seconds": None,
                },
            },
            "id-4": {
                "phase": "RUNNING",
                "task_time_estimate": {
                    "status": "unavailable",
                    "label": "",
                    "remaining_seconds": None,
                },
            },
        }
    }
    (tmp_path / "agent_status_snapshot.json").write_text(
        json.dumps(snapshot),
        encoding="utf-8",
    )
    child_env = os.environ.copy()
    child_env["CODEX_AGENT_TRACKER_STATE_DIR"] = str(tmp_path)
    child_env["AGENT_COMMAND_CENTER_STATE_DIR"] = str(tmp_path)
    child_env["ACC_CLI_WINDOW_ENV_FILE"] = str(env_file)
    child_env.pop("ACC_CLI_WINDOW_DONE", None)
    script = root / "scripts" / "codex-agent-tracker"
    started = time.monotonic()
    done = subprocess.run(
        [sys.executable, str(script), "w", "2,4"],
        cwd=tmp_path,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    finished_elapsed = time.monotonic() - started
    assert done.returncode == 0
    assert finished_elapsed >= 5
    assert finished_elapsed < 9
    assert "id=2" in done.stdout
    assert "estimate=learning" in done.stdout
    assert "label=learning time estimates" in done.stdout
    assert "id=4" in done.stdout
    assert "estimate=unavailable" in done.stdout
    assert "no instances detected" not in done.stdout
    assert "no instances detected" not in done.stderr
    env_file.write_text("export ACC_CLI_WINDOW_DONE='id-2'\n", encoding="utf-8")
    started = time.monotonic()
    pending = subprocess.Popen(
        [sys.executable, str(script), "w", "2,4"],
        cwd=tmp_path,
        env=child_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    time.sleep(0.4)
    assert pending.poll() is None
    marked = time.monotonic()
    env_file.write_text("export ACC_CLI_WINDOW_DONE='id-2,id-4'\n", encoding="utf-8")
    time.sleep(1)
    assert pending.poll() is None
    stdout, stderr = pending.communicate(timeout=12)
    assert pending.returncode == 0
    assert time.monotonic() - marked >= 5
    assert time.monotonic() - marked < 9
    assert "no instances detected" not in stdout
    assert "no instances detected" not in stderr
    missing = subprocess.run(
        [sys.executable, str(script), "w"],
        cwd=tmp_path,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    extra = subprocess.run(
        [sys.executable, str(script), "w", "2,4", "extra"],
        cwd=tmp_path,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert missing.returncode != 0
    assert extra.returncode != 0
    refusal = "no instances detected that are in progress with these ids, or at all"
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    empty_env = child_env.copy()
    empty_env["CODEX_AGENT_TRACKER_STATE_DIR"] = str(empty_dir)
    empty_env["AGENT_COMMAND_CENTER_STATE_DIR"] = str(empty_dir)
    started = time.monotonic()
    none_at_all = subprocess.run(
        [sys.executable, str(script), "w", "all"],
        cwd=empty_dir,
        env=empty_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert none_at_all.returncode != 0
    assert refusal in none_at_all.stdout
    assert time.monotonic() - started < 2
    started = time.monotonic()
    missing_id = subprocess.run(
        [sys.executable, str(script), "w", "9"],
        cwd=tmp_path,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert missing_id.returncode != 0
    assert refusal in missing_id.stdout
    assert time.monotonic() - started < 2
    started = time.monotonic()
    outside = subprocess.run(
        [sys.executable, str(script), "w", "WS8-8"],
        cwd=tmp_path,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert outside.returncode != 0
    assert refusal in outside.stdout
    assert time.monotonic() - started < 2
    print(None)
