"""Check the painted window number and its exclusions."""

from __future__ import annotations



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
