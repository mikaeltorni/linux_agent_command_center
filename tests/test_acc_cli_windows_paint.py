"""test_acc_cli_windows checks: paint scenarios (split from tests/test_acc_cli_windows.py)."""

from __future__ import annotations
from acc_cli_windows import assign_in_progress_ids, identify_cli_windows

from test_acc_cli_windows_common import _publish_display_ids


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
