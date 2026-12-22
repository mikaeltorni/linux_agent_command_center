"""Stable identifiers for Agent Command Center CLI windows.

Each outlined CLI window keeps one instance id and one durable numeric ID.
Closed windows retain their allocations; display numbers are never recycled.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from acc_window_index import window_index_path

_CX_INDICATOR = re.compile(r"^CX\d+")
_ID_LIST = re.compile(r"^\d+(?:\s*,\s*\d+)*$")
_WORKSPACE_RANGE = re.compile(r"^WS(\d+)-(\d+)$", re.IGNORECASE)
CLI_WINDOW_IDS_FILENAME = "cli_window_ids.json"

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
from sibling_loader import load_siblings

load_siblings(globals(), ['acc_cli_windows_identify', 'acc_cli_windows_paint', 'acc_cli_windows_publish', 'acc_cli_windows_done_env', 'acc_cli_windows_active', 'acc_cli_windows_finished', 'acc_cli_windows_select', 'acc_cli_windows_details', 'acc_cli_windows_resolve'])


