"""Recolor one renamed session's Kitty logo without waiting for the publisher.

A publisher tick resolves every registered session and can take many seconds.
A rename knows its session, so it only looks up that session's windows.
"""

from __future__ import annotations

import contextlib
import os
import sys
from typing import Any

from kitty_background_logo import (
    BackgroundLogoStyle,
    KittyBackgroundLogoSync,
    background_logo_enabled,
)
from kitty_outline import resolve_kitty_targets_for_tmux


def push_session_logo(registry_entry: dict[str, Any], *, category: str) -> bool:
    """Apply one session's category color to its attached Kitty windows.

    Parameters: registry_entry - renamed session record; category - resolved task category.
    Returns: True when every attached window accepted the logo.
    """
    # The rename command's stdout is read by UIs, so diagnostics use stderr.
    with contextlib.redirect_stdout(sys.stderr):
        print(f"registry_entry={object.__repr__(registry_entry)} category={category}")
        tmux_name = str(registry_entry.get("tmux_name") or "").strip()
        if not tmux_name or not background_logo_enabled(os.environ):
            print(False)
            return False
        targets = resolve_kitty_targets_for_tmux({tmux_name: tmux_name})
        style = BackgroundLogoStyle(
            kind=str(registry_entry.get("kind") or "").strip() or "generic",
            category=category,
        )
        applied = KittyBackgroundLogoSync().sync(styles={tmux_name: style}, targets=targets)
        result = tmux_name in applied
        print(result)
        return result
