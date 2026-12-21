"""Faint per-harness Kitty backgrounds tinted by the ACC task category.

Each ACC agent runs in its own Kitty OS window.  Kitty's remote-control
``set-background-image`` command can paint an image behind terminal text, so
this module renders a centered, faint harness logo (from ``assets/afk-icons``)
on a transparent canvas and syncs it to the resolved per-session Kitty window
that the status publisher already tracks.  GdkPixbuf rasterizes SVG artwork at display resolution. The standard
library handles PNG encoding and the bitmap fallback.
"""

from __future__ import annotations

import hashlib
import math
import os
import shutil
import struct
import subprocess
import tempfile
import zlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kitty_outline import DEFAULT_KITTY_LISTEN_ON, KittyOutlineTarget

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
KNOWN_LOGO_KINDS = frozenset(
    {
        "codex",
        "claude",
        "cline",
        "grok",
        "qwen",
        "openrouter",
        "nvidia",
        "opencode",
        "vibe",
        "antigravity",
        "api",
        "generic",
    }
)
NEUTRAL_LOGO_COLOR = "e4e7ed"
DEFAULT_LOGO_OPACITY = 0.16
DEFAULT_LOGO_FRACTION = 0.5
DEFAULT_CANVAS_SIZE = (512, 512)
DEFAULT_LOGO_LAYOUT = "scaled"
DEFAULT_CACHE_SUBDIR = "kitty-background-logos"
BACKGROUND_LOGO_ENABLE_ENV = "AGENT_COMMAND_CENTER_KITTY_BACKGROUND_LOGO"
BACKGROUND_LOGO_OPACITY_ENV = "AGENT_COMMAND_CENTER_KITTY_BACKGROUND_LOGO_OPACITY"

# Focused sibling modules exec into this namespace so every public name stays
# importable from ``kitty_background_logo``.
import os as _s_os
_s_here = _s_os.path.dirname(_s_os.path.realpath(__file__))
for _s_part in [
    "kitty_background_logo_png",
    "kitty_background_logo_cache",
    "kitty_background_logo_sync",
]:
    _s_path = _s_os.path.join(_s_here, _s_part + ".py")
    with open(_s_path, encoding="utf-8") as _s_fh:
        exec(compile(_s_fh.read(), _s_path, "exec"), globals())
del _s_os, _s_here, _s_part, _s_path, _s_fh
