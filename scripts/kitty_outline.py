"""Live visible edge outlines on ACC agent Kitty terminals.

Owned by Agent Command Center so phrase_automation reloads cannot clear or
stop refreshing outlines. Phase colors match the notes UI agent badge palette
(RUNNING/ATTN/DRAFT/STOPPED/INTERRUPTED/UNKNOWN); DONE windows receive a
bright green readiness pulse until selected. Optional project RGB is
only used when no lifecycle phase is available.

Implementation notes:
    - Pure helpers resolve color and build remote-control argv lists so unit
      tests can drive the shipped builders without a display.
    - Visible outlines are drawn by a system-Python X11 helper
      (:mod:`kitty_outline_helper`) as four click-through strips around each
      Kitty OS window. That never resizes or moves the Kitty window.
    - Kitty ``set-colors`` border colors are a secondary hint only when a real
      per-process listen socket is known — never the shared dead default.
    - I/O is injectable and intended for ACC's long-lived tracker monitor
      only — never block interactive agent shells with these subprocess calls.
    - This module has no phrase_automation imports so ACC-only installs work.
"""

from __future__ import annotations

import base64
import json
import math
import os
import re
import shutil
import subprocess
import threading
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

# Same palette as phrase_automation notes badges (kept local for ACC-only).
AGENT_PHASE_BADGE_COLORS = {
    "INIT": "7f8ea3",
    "RUNNING": "e6c200",
    "ATTN": "ffb454",
    "DONE": "22c55e",
    "DRAFT": "84c32f",
    "STOPPED": "ef4444",
    "RATE": "f472b6",
    "WAITING": "ffb454",
    "INTERRUPTED": "ef4444",
    "UNKNOWN": "7f8ea3",
}

# Provider-block borders share RATE's pink badge, distinct from STOPPED red.
RATE_LIMIT_OUTLINE_HEX = AGENT_PHASE_BADGE_COLORS["RATE"]

# Focus uses the same teal as linux_window_selection_indicator in
# installation_scripts; it is a selection cue while the rate-limit banner
# continues to show the account state.
FOCUSED_OUTLINE_HEX = "00ffe6"

# Outline opacity: semi-transparent but high enough to read on dark terminals.
# (Pure 0.5 of a dark project color is effectively invisible; ~0.78 stays
# translucent while remaining clearly present.)
OUTLINE_OPACITY = 0.78
# Unread ready terminals pulse from the standard DONE green to vivid green.
# The helper animates this RGB blend; the publisher sends completion identity.
READY_GLOW_PEAK_RGB = (72, 255, 128)
READY_GLOW_BASE_RGB = tuple(bytes.fromhex(AGENT_PHASE_BADGE_COLORS["DONE"]))
READY_GLOW_MIN_OPACITY = 0.4
READY_GLOW_VARIATION = 0.6
READY_GLOW_PERIOD_SECONDS = 1.6
# RGB blending alone only changes green from 220 to 255 at the raised floor.
# Modulate the entire gradient's brightness as well, since child-window
# opacity is ignored by Mutter. At the normal 0.4 trough this yields 55%.
READY_GLOW_BRIGHTNESS_FLOOR = 0.25
# Minimum opacity the visibility contract accepts (unit tests lock this).
MIN_VISIBLE_OPACITY = 0.65
# Outside-edge strip thickness in pixels. Does not change Kitty OS geometry —
# strips are separate windows parented into the terminal's frame.
OUTLINE_THICKNESS = 4
# Small internal margin so kitty draws borders even for a single window.
# Does not change outer OS-window geometry.
OUTLINE_MARGIN = 2
# Fallback when a client does not expose KITTY_LISTEN_ON (rare). Never use this
# for live apply when no real per-process listen address was resolved — the
# shared socket is usually unbound and only produces connection-refused spam.
DEFAULT_KITTY_LISTEN_ON = "unix:@agent-command-center-kitty"
KBW_IN_PROGRESS_NOTE_ID_ENV = "KBW_IN_PROGRESS_NOTE_ID"
_PYTHON_CANDIDATES = (
    "/usr/bin/python3",
    "/usr/local/bin/python3",
    "python3",
)

_GEOMETRY_VERBS = frozenset(
    {
        "resize-os-window",
        "resize-window",
        "windowmove",
        "windowsize",
        "set_desktop_for_window",
        "move-window",
    }
)

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
import os as _s_os
from importlib.machinery import SourceFileLoader as _s_loader  # Reuses saved bytecode.
_s_here = _s_os.path.dirname(_s_os.path.realpath(__file__))
for _s_part in ['kitty_outline_colors', 'kitty_outline_place', 'kitty_outline_frame', 'kitty_outline_labels', 'kitty_outline_specs', 'kitty_outline_resolve', 'kitty_outline_xrandr', 'kitty_outline_build', 'kitty_outline_env', 'kitty_outline_targets', 'kitty_outline_sync', 'kitty_outline_session_env', 'kitty_outline_outliner', 'kitty_outline_notes']:
    _s_path = _s_os.path.join(_s_here, _s_part + '.py')
    exec(_s_loader(_s_part, _s_path).get_code(_s_part), globals())
del _s_os, _s_here, _s_part, _s_path, _s_loader


