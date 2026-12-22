#!/usr/bin/env python3
"""Resolve Agent Command Center projects to Phrase Automation placement settings.

Phrase Automation owns the project catalog and its per-workspace placement
settings. Agent Command Center reads that document without importing Phrase
Automation, keeping both repositories independently installable while making
raw CLI and restored-session terminal windows follow the same desktop
workspace and monitor choice.

A project tag carries a 1-based ``workspace``; the ``workspace_placements``
map optionally pins that workspace to a monitor. Placement therefore always
applies the workspace move first (the window belongs to that desktop even when
no monitor is pinned) and only then hands the window to the
MonitorWindowHotkeys extension, mirroring Phrase Automation's own
``run_terminal_placement`` order.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from acc_logging_utils import get_logger, log_call
from acc_model_status_bar import canonical_repo_path, resolve_workspace

# The module doubles as the detached placement runner, where ``__name__`` is
# ``"__main__"``. A fixed logger name keeps every record for this component in
# one ``.log/acc_workspace_placement.log`` file instead of splitting the
# runner's results into a stray ``__main__.log``.
LOGGER_NAME = "acc_workspace_placement"
logger = get_logger(LOGGER_NAME)

NOTES_FILE_ENV = "KBW_NOTES_FILE"
MONITOR_MIN = 1
MONITOR_MAX = 6
WORKSPACE_MIN = 1
WORKSPACE_MAX = 10
TILE_MODES = ("right", "left", "top", "bottom")
_TILE_HALF_METHODS = {
    "right": "TileRightHalf",
    "left": "TileLeftHalf",
    "top": "TileTopHalf",
    "bottom": "TileBottomHalf",
}
MONITOR_WINDOW_HOTKEYS_BUS = "org.gnome.shell.extensions.MonitorWindowHotkeys"
MONITOR_WINDOW_HOTKEYS_PATH = "/org/gnome/shell/extensions/monitor_window_hotkeys"
MONITOR_WINDOW_HOTKEYS_INTERFACE = "org.gnome.shell.extensions.MonitorWindowHotkeys"
AUTOMATIC_TILING_BUS = "org.gnome.shell.extensions.AutomaticWindowTiling"
AUTOMATIC_TILING_PATH = "/org/gnome/shell/extensions/automatic_window_tiling"

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
import os as _s_os
from importlib.machinery import SourceFileLoader as _s_loader  # Reuses saved bytecode.
_s_here = _s_os.path.dirname(_s_os.path.realpath(__file__))
for _s_part in ['acc_workspace_placement_candidates', 'acc_workspace_placement_normalize', 'acc_workspace_placement_documents', 'acc_workspace_placement_resolve', 'acc_workspace_placement_window_ids', 'acc_workspace_placement_settle', 'acc_workspace_placement_tile', 'acc_workspace_placement_place', 'acc_workspace_placement_current', 'acc_workspace_placement_process', 'acc_workspace_placement_schedule', 'acc_workspace_placement_main']:
    _s_path = _s_os.path.join(_s_here, _s_part + '.py')
    exec(_s_loader(_s_part, _s_path).get_code(_s_part), globals())
del _s_os, _s_here, _s_part, _s_path, _s_loader




if __name__ == "__main__":
    raise SystemExit(main())
