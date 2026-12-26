#!/usr/bin/env python3
"""Read the ACC agent snapshot for the AFK indicator."""
import argparse
import ast
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import hashlib
import shutil
import socket
import struct
import time
import json
import math
import os
import re
import subprocess
import tkinter as tk
from tkinter import Canvas as TkCanvas, TclError
from tkinter import font as tkfont
from pathlib import Path
from typing import NamedTuple
from datetime import date, datetime, timedelta, timezone

from acc_daily_runtime import runtime_cell
from agent_activity_age import TASK_COLORS, format_run_timer
from agent_phase_resolve import run_phase_is_active
from stale_pane_monitor import parse_iso_timestamp as parse_iso_instant
from agent_model_catalog import display_model
from agent_task_estimation import task_time_dimensions
from rate_limit_timer import codex_weekly_restrictions
from session_prompt_history import compact_context_images, vibe_session_effort, vibe_session_model


DEFAULT_SCREENSAVER_SECONDS = 60

DASHBOARD_BG = "#0a1421"
DASHBOARD_BG_MANUAL = "#0c2422"

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
from sibling_loader import load_siblings

load_siblings(globals(), ['acc_afk_snapshot', 'acc_afk_quota_rate', 'acc_afk_format', 'acc_afk_render_text', 'acc_afk_spotify', 'acc_afk_presence', 'acc_afk_daily', 'acc_afk_review', 'acc_afk_cards', 'acc_afk_activity_socket', 'acc_afk_media', 'acc_afk_x11', 'acc_afk_recovery', 'acc_afk_positions', 'acc_afk_idle', 'acc_afk_standby', 'acc_afk_dashboard_load', 'acc_afk_watch', 'acc_afk_main'])




if __name__ == "__main__":
    main()
