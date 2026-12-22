"""scripts/session_prompt_history.py — popup_images slice.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

#: Largest inline picture size; clicking opens the full image.
POPUP_IMAGE_WIDTH = 560
POPUP_IMAGE_HEIGHT = 320


def _popup_image_offsets(
    prompts: list[str | dict[str, Any]], message_starts: list[int],
) -> list[tuple[int, list[str]]]:
    """Locate the end of each turn that has pictures.

    Parameters: prompts - displayed turns; message_starts - text offset of each turn.
    Returns: insertion offset and image paths, in reading order.
    """
    print(f"prompts={len(prompts)} message_starts={message_starts}", file=sys.stderr)
    result = [
        (start + len(_popup_turn(turn).rstrip("\n")), turn["images"])
        for turn, start in zip(prompts, message_starts)
        if isinstance(turn, dict) and turn.get("images")
    ]
    print(f"image_turns={len(result)}", file=sys.stderr)
    return result


def _open_popup_image(path: str) -> None:
    """Open one picture in the desktop's default image viewer.

    Parameters: path - absolute image path.
    Returns: None.
    """
    print(f"path={path}", file=sys.stderr)
    from gi.repository import Gio, GLib

    try:
        Gio.AppInfo.launch_default_for_uri(Path(path).as_uri(), None)
    except GLib.Error as error:
        logger.error("prompt image could not be opened: %s", error)
    print(None, file=sys.stderr)


def _popup_image_button(path: str) -> Any:
    """Build one clickable thumbnail.

    Parameters: path - absolute image path.
    Returns: Gtk.Button, or None when the picture cannot be decoded.
    """
    print(f"path={path}", file=sys.stderr)
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import GdkPixbuf, GLib, Gtk

    button = None
    try:
        picture = GdkPixbuf.Pixbuf.new_from_file(path)
        scale = min(1, POPUP_IMAGE_WIDTH / picture.get_width(), POPUP_IMAGE_HEIGHT / picture.get_height())
        if scale < 1:
            picture = picture.scale_simple(
                max(1, round(picture.get_width() * scale)), max(1, round(picture.get_height() * scale)),
                GdkPixbuf.InterpType.BILINEAR,
            )
        button = Gtk.Button()
        button.set_image(Gtk.Image.new_from_pixbuf(picture))
        button.set_always_show_image(True)
        button.set_relief(Gtk.ReliefStyle.NONE)
        button.set_focus_on_click(False)
        button.set_tooltip_text("Open image")
        button.connect("clicked", lambda _button: _open_popup_image(path))
    except GLib.Error as error:
        logger.warning("prompt image could not be shown: %s", error)
    print(f"button={button is not None}", file=sys.stderr)
    return button


def _insert_popup_images(
    text_view: Any, message_starts: list[int], images: list[tuple[int, list[str]]],
) -> list[int]:
    """Place thumbnails below their prompts and keep message navigation aligned.

    Parameters: text_view - filled conversation view; message_starts - turn offsets;
        images - insertion offsets and paths from _popup_image_offsets.
    Returns: turn offsets after the inserted content.
    """
    print(f"message_starts={message_starts} image_turns={len(images)}", file=sys.stderr)
    buffer = text_view.get_buffer()
    result = list(message_starts)
    for offset, paths in reversed(images):
        before = buffer.get_char_count()
        position = min(offset, before)
        for button in filter(None, [_popup_image_button(path) for path in paths]):
            buffer.insert(buffer.get_iter_at_offset(position), "\n\t")
            anchor = buffer.create_child_anchor(buffer.get_iter_at_offset(position + 2))
            text_view.add_child_at_anchor(button, anchor)
            position += 3
        added = buffer.get_char_count() - before
        result = [start + added if start > offset else start for start in result]
    print(result, file=sys.stderr)
    return result
