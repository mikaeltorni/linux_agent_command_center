"""Anchor a cached ACC background in Kitty without reloading kitty.conf."""

import sys
from contextlib import suppress

from kittens.tui.handler import result_handler
from kitty.fast_data_types import get_options


def main(args):
    """Provide Kitty's required entry point for a result-only kitten.

    Parameters: args - kitten script and cached PNG path.
    Returns: None.
    """
    with suppress(OSError, ValueError):
        print(f"args={args}", file=sys.stderr)
        print(None, file=sys.stderr)


@result_handler(no_ui=True)
def handle_result(args, data, target_window_id, boss):
    """Let Kitty center the image on each redraw, including between polls.

    Parameters: args - script and cached PNG path; data - unused UI response;
        target_window_id - matched Kitty terminal; boss - running Kitty controller.
    Returns: None.
    """
    # The launcher's stderr reader can disappear while Kitty stays open.
    with suppress(OSError, ValueError):
        print(
            f"args={args} data={data} target_window_id={target_window_id} "
            f"boss={object.__repr__(boss)}", file=sys.stderr,
        )
    window = boss.window_id_map[target_window_id]
    # Kitty 0.32 draws with the process layout even for per-window images.
    # Retain the configured default image and target no windows in this call.
    boss.set_background_image(get_options().background_image, (), True, "centered")
    boss.set_background_image(args[1], (window.os_window_id,), False, "centered")
    with suppress(OSError, ValueError):
        print(None, file=sys.stderr)
