"""Place the window number beside the title text."""
from __future__ import annotations

import re
from dataclasses import dataclass

_CX_INDICATOR = re.compile(r"^CX\d+")



@dataclass(frozen=True)
class WindowIdPaint:
    """White digits drawn with no filled background."""

    text: str
    rgb: tuple[int, int, int]
    background: None
    filled: bool
    x: int
    y: int


def cx_indicator_token(text: str | None) -> str:
    """Return the leading CXn token from one banner string.

    Parameters: text - banner text that may start with CX and a number.

    Returns: the CX token, or an empty string when the text has none.
    """
    print(f"text={text}")
    match = _CX_INDICATOR.match(str(text or "").strip())
    result = match.group(0) if match else ""
    print(result)
    return result


def paint_cli_window_id(
    display_id: int | None,
    *,
    banner_box: tuple[int, int, int, int] | None,
    cx_text: str | None = "",
    cx_text_width: int = 0,
    pad_x: int = 0,
    pad_y: int = 0,
) -> WindowIdPaint | None:
    """Place one white window id just outside the identity indicator's chip.

    Parameters: display_id - permanent numeric window id, or None when the window is
        not numbered; banner_box - left, top, width, and height of the chip
        the number sits beside; cx_text - banner text that may start with
        CXn; cx_text_width - pixel width of that CX token; pad_x - horizontal
        padding inside the chip, which the digits must not cover; pad_y -
        vertical padding that lines the digits up with the indicator text.

    Returns: the unfilled white paint, or None when there is nothing to show.
    """
    print(
        f"display_id={display_id} banner_box={banner_box} "
        f"cx_text={cx_text} cx_text_width={cx_text_width} pad_x={pad_x} "
        f"pad_y={pad_y}"
    )
    if isinstance(display_id, bool) or banner_box is None:
        print(None)
        return None
    try:
        number = int(display_id)
        box_x = int(banner_box[0])
        box_y = int(banner_box[1])
        box_width = int(banner_box[2])
        token_width = int(cx_text_width or 0)
        padding = int(pad_x or 0)
        padding_y = int(pad_y or 0)
    except (TypeError, ValueError, IndexError):
        print(None)
        return None
    if number < 0:
        print(None)
        return None
    banner_right = box_x + box_width
    token = cx_indicator_token(cx_text)
    token_right = box_x + padding + token_width if token else banner_right
    # Digits start at the chip's right edge so they are not on its black pad.
    # A chip narrower than the CX token still keeps the number to the token's right.
    origin_x = banner_right if banner_right >= token_right else token_right
    paint = WindowIdPaint(
        text=str(number),
        rgb=(255, 255, 255),
        background=None,
        filled=False,
        x=origin_x,
        y=box_y + padding_y,
    )
    print(paint)
    return paint
