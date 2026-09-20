#!/usr/bin/env python3
"""Silent Kitty kitten for ACC tab, terminal, and desktop window titles.

Invoked through ``kitty @ kitten --match id:N /path/to/this.py TITLE``.
Runs inside Kitty with no overlay; the tracker owns boundary logging. Updating
its native OS title also repairs existing windows launched with ``--title``.
"""

from kittens.tui.handler import result_handler
from kitty.fast_data_types import set_os_window_title


def main(args):
    """No child process or UI is needed by this result-only kitten."""


@result_handler(no_ui=True)
def handle_result(args, data, target_window_id, boss):
    """Apply the supplied title only to the matched terminal and its owners."""
    window = boss.window_id_map.get(target_window_id)
    title = " ".join(args[1:])
    if window is None or not title:
        return
    window.set_title(title)
    tab = window.tabref()
    if tab is not None:
        tab.set_title(title)
    set_os_window_title(window.os_window_id, title)
