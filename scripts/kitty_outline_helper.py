"""Edge-outline helper using solid X11 windows (not GTK).

GTK RGBA/POPUP strips mapped correctly but painted pure black on this session
(xwd of the window was 100% black). A libX11 ``XCreateSimpleWindow`` with an
allocated ``background_pixel`` produces real coral pixels (verified by
screenshot + xwd).

This process is still launched with system Python (no special deps beyond
libX11). Strips are override-redirect windows stacked directly *above* the
linked Kitty frame window (sibling restack) — never raised to the global top —
so any window covering the terminal also covers its outline. Strips never
resize the Kitty OS window.

Protocol (one UTF-8 command per line on stdin)::

    UPSERT <note_id> <x11_window_id> <r> <g> <b> <opacity> <thickness> [completion_iso]
    LABEL <note_id> <r> <g> <b> <deadline_epoch> <base64 prefix> [preferred fallback]
    LABEL <note_id> -
    AGE <note_id> <r> <g> <b> <since_epoch>
    AGE <note_id> -
    TAGS <note_id> <r> <g> <b> <base64 names>
    TAGS <note_id> -
    WORKFLOW <note_id> <base64 project-or-plan-path>
    WORKFLOW <note_id> -
    REMOVE <note_id>
    CLEAR
    QUIT

``LABEL`` owns the terminal's single top-left status banner. It can carry a
static ``CXn`` account identity (deadline 0), a rate-limit countdown, or both
as one composed prefix. This is a read-only view of the taskbar schedule.
``AGE`` owns the grey
top-right "last activity"
label, right-aligned but kept clear of the window's minimize/maximize/close
buttons. ``TAGS`` owns a separate box immediately left of that age label
with the linked note's catalog display names; an empty/cleared spec takes
no width. LABEL and AGE carry an absolute instant only: countdowns and
``N ago`` tokens are re-rendered on the helper's own poll, so the tracker
does not push a new line every second.
The optional UPSERT completion timestamp queues one white breathing glow
for the first visible display. Its alpha is blended into the strip pixels because
Mutter ignores opacity properties on child windows. Focus consumes the glow;
unchanged completion timestamps never replay it.

``WORKFLOW`` selects a project-local plan or one session's own plan file. The
helper reads it on its own poll and draws the checklist below the controls.

The workspace number badge in the top-left corner (its own box, left of the
``LABEL`` banner) has no protocol verb: the helper numbers its own frames
``1..N`` per workspace from the geometry it already polls, using the shared
row-major rule in :mod:`acc_window_grid`. Retiling or moving a terminal to
another workspace therefore renumbers the badges on the next poll.
"""

from __future__ import annotations

import base64
import binascii
import ctypes
import ctypes.util
import json
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
from collections import Counter
from session_skills import workflow_skill_reads
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path
from typing import Any, Callable

# Flat script layout: installed next to kitty_outline.py under ACC bin_dir.
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
from kitty_outline import (  # type: ignore
    OUTLINE_OPACITY,
    OUTLINE_THICKNESS,
    ready_glow_profile,
    ReadyGlow,
    OutlinePlaceKey,
    banner_box_x,
    edge_strip_rects,
    frame_geometry_from_client_and_extents,
    geometry_delta_large,
    outline_place_needed,
    outline_poll_seconds,
    outline_select_timeout,
    outline_visible_on_workspace,
    parse_xrandr_max_refresh_hz,
    resolve_toplevel_ancestor,
    titlebar_button_zone_px,
)

from acc_window_grid import (  # type: ignore
    MonitorRect,
    assign_monitor_ranks,
    assign_workspace_indexes,
    grid_windows_from_samples,
)

from acc_window_index import (  # type: ignore
    IndexedWindow,
    publish_window_index,
    window_index_path,
)
from acc_cli_windows import (  # type: ignore
    assign_present_cli_window_ids,
    cx_indicator_token,
    paint_cli_window_id,
    publish_cli_window_ids,
)
from agent_task_estimation import read_plan_estimate
from workflow_code_summaries import read_workflow_code_summaries
from agent_workflow_status import (  # type: ignore
    AWAITING_WORKFLOW_LABEL,
    INVESTIGATE_PHASE,
    WorkflowTask,
    WorkflowMicrostep,
    WorkflowProgress,
    read_workflow_progress,
    workflow_file_signature,
    workflow_current_code_step,
    workflow_feature_numbers,
    workflow_phase_order,
    STAGE_LABELS,
)

try:
    from acc_logging_utils import get_logger
except ImportError:  # pragma: no cover - keep helper best-effort

    def get_logger(*_args: Any, **_kwargs: Any) -> Any:
        """Return a null-handler stdlib logger when the shared logging module is absent."""
        import logging

        logger = logging.getLogger("kitty_outline_helper")
        logger.addHandler(logging.NullHandler())
        return logger


LOGGER = get_logger("kitty_outline_helper")

try:
    from rate_limit_timer import cli_banner_identity, timer_text  # type: ignore
except ImportError:  # pragma: no cover - banner disabled without the module
    cli_banner_identity = lambda identity, _target, _forever: identity

    def timer_text(prefix: str, deadline: int, now: float | None = None) -> str:
        """Fallback banner text when the rate-limit module is unavailable."""
        del deadline, now
        return prefix


try:
    from agent_activity_age import (  # type: ignore
        ACTIVITY_AGE_RGB,
        activity_age_text,
        format_age_with_commit_counts,
        format_run_timer,
        run_timer_text,
        task_estimate_label,
    )
except ImportError:  # pragma: no cover - age label disabled without the module
    ACTIVITY_AGE_RGB = (0x7D, 0x82, 0x8C)
    format_age_with_commit_counts = lambda token, *_counts: token

    def task_estimate_label(row: dict) -> str:
        """Hide forecasts when the shared numeric-label formatter is unavailable.

        Parameters: row - published metadata unavailable to the optional formatter.
        Returns: empty display text.
        """
        print(f"row={row}")
        print("")
        return ""

    def activity_age_text(since: int, now: float | None = None) -> str:
        """Fallback age text when the shared activity module is unavailable."""
        del since, now
        return ""

    def run_timer_text(since: int, now: float | None = None) -> str:
        """Fallback run timer when the shared activity module is unavailable."""
        del since, now
        return ""

    def format_run_timer(seconds: int) -> str:
        """Fallback queued-reset timer when the shared module is unavailable."""
        return "" if seconds < 0 else str(int(seconds))


DEFAULT_THICKNESS = OUTLINE_THICKNESS
DEFAULT_OPACITY = OUTLINE_OPACITY

# --- rate-limit countdown banner --------------------------------------------
# A single small strip pinned to the top-left corner of the terminal, painted by
# the same helper (and inside the same frame parent) as the outline so it moves,
# clips, and occludes with the window exactly like the borders do.
BANNER_FONT_CANDIDATES = (
    "DejaVu Sans Mono:bold:size=10",
    "monospace:bold:size=10",
    "sans:bold:size=10",
)
BANNER_BG_RGB = (0x14, 0x14, 0x18)
CODEX_FAILOVER_BG_RGB = (0x0D, 0x39, 0x35)
CLI_FAILOVER_BG_RGB = {
    "CX": (0x21, 0x36, 0x68),
    "VB": (0x55, 0x2C, 0x15),
    "CC": (0x54, 0x26, 0x3B),
    "GK": (0x35, 0x2D, 0x4C),
    "OC": (0x27, 0x39, 0x21),
    "OA": (0x4B, 0x39, 0x18),
}
# Purple square outline drawn around a teal failover badge while the
# session's forever-cycling mode is on (right-click on the banner).
CODEX_FAILOVER_FOREVER_RGB = (0x9B, 0x59, 0xF0)
FAILOVER_OUTLINE_THICKNESS = 2
CX_PRIORITY_UNDERLINE_RGB = (0x38, 0xD6, 0xC6)
UNPUSHED_COUNT_RGB = (94, 234, 174)
BEHIND_COUNT_RGB = (255, 184, 92)
BANNER_OPACITY = 0.92
BANNER_PAD_X = 10
BANNER_PAD_Y = 3
# X11 ParentRelative. A 24-bit glyph with this pixmap cannot reparent into
# the 32-bit terminal frame (BadMatch), so the window-id path must not use it.
PARENT_RELATIVE_PIXMAP = 1
# A channel above this value is the white digit. Titlebar gray stays outside.
GLYPH_INK_MIN_CHANNEL = 64
Z_PIXMAP = 2
ALL_PLANES = (1 << 32) - 1
SHAPE_BOUNDING = 0
SHAPE_SET = 0

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
import os as _s_os
from importlib.machinery import SourceFileLoader as _s_loader  # Reuses saved bytecode.
_s_here = _s_os.path.dirname(_s_os.path.realpath(__file__))
for _s_part in ['kitty_outline_helper_glyphs', 'kitty_outline_helper_x11', 'kitty_outline_helper_specs', 'kitty_outline_helper_display', 'kitty_outline_helper_banner_host', 'kitty_outline_helper_journals', 'kitty_outline_helper_frame_host', 'kitty_outline_helper_geometry', 'kitty_outline_helper_app', 'kitty_outline_helper_main']:
    _s_path = _s_os.path.join(_s_here, _s_part + '.py')
    exec(_s_loader(_s_part, _s_path).get_code(_s_part), globals())
del _s_os, _s_here, _s_part, _s_path, _s_loader




if __name__ == "__main__":
    raise SystemExit(main())
