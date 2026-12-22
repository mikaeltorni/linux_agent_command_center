#!/usr/bin/env python3
"""Hide and restore ACC agent terminals whose harness is rate limited.

An agent terminal that hits its plan limit stops working but keeps occupying
the desktop until the window resets. This module gives that state a single
console entry point: ``hide`` minimizes every agent window whose harness is
currently blocked and records the reset each one is waiting for, and ``show``
brings those terminals back and tiles them across the screen. ``hide`` also
leaves a detached ``watch`` process behind, so the windows reappear tiled on
their own once the limit window is over even if nobody presses a key.

Nothing here re-derives usage. The taskbar poller document consumed by
:mod:`rate_limit_timer` is the one source of "this login is blocked and resets
at T", exactly as the terminal banners use it, so a hidden window and its red
banner always agree.

Windows are matched to agents through the process tree rather than titles: an
ACC terminal always has a ``tmux attach -t acc-<kind>-<id>`` descendant, which
names both the session and the harness kind. The Codex account pin
(``ACC_CODEX_INSTANCE``) comes from that session's registry row, so a limit on
one ChatGPT login never hides terminals running on the other.

Components:
  - process_table / discover_agent_windows: map X11 windows to ACC sessions.
  - rate_limited_windows: narrow those windows to blocked harnesses.
  - hide_rate_limited: minimize them and record what was hidden.
  - hidden_state_path / read_hidden_state / write_hidden_state: the ledger of
    what is hidden and when each window's limit resets.
  - restorable_windows: split the ledger into "limit is over" and "still
    waiting" using the poller, not just the recorded deadline.
  - show_hidden / tile_windows: unminimize the terminals and lay them out
    through the shared MonitorWindowHotkeys extension.
  - watch_until_restored: the detached loop that restores on reset.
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
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call
from acc_workspace_placement import call_window_hotkey_method, tile_half_method
from rate_limit_timer import RateLimitTimer, read_status, timer_for_kind
from tracker_sessions import list_sessions, state_dir

LOGGER_NAME = "acc_rate_limit_windows"
logger = get_logger(LOGGER_NAME)

# Restore ledger: which windows this tool minimized, and the reset moment each
# one is waiting for. Kept beside the session registry in the tracker state
# directory so it survives the hotkey process that wrote it.
HIDDEN_STATE_NAME = "rate-limit-hidden.json"

# ACC tmux sessions are always ``acc-<kind>-<hex id>``; the kind segment is the
# harness the terminal runs, which is all :mod:`rate_limit_timer` needs.
TMUX_SESSION_RE = re.compile(r"acc-([a-z0-9_]+)-([0-9a-f]{6,})")

# Window class of every terminal ACC launches. ``xdotool search --class`` takes
# a regular expression, so this also matches ``kitty-acc-agent-<kind>`` and
# ``kitty-agent-<command>``; non-agent kitty windows are dropped later because
# they own no ACC tmux session.
AGENT_WINDOW_CLASS = "kitty"

# Registry key pinning a Codex terminal to one ChatGPT login.
CODEX_INSTANCE_ENV = "ACC_CODEX_INSTANCE"

# Pid file of the detached watcher, so repeated hides never stack watchers.
WATCH_PID_NAME = "rate-limit-watch.pid"

# Half-screen slots restored terminals are laid out over, in assignment order.
# The shared MonitorWindowHotkeys extension exposes half tiles only, so more
# than four restored terminals reuse these slots in the same order.
TILE_CYCLE = ("left", "right", "top", "bottom")

# Seconds the detached watcher waits between reset checks. Deliberately coarse:
# it only has to notice a reset that is minutes away, and a tight loop would
# re-read the poller document for nothing.
DEFAULT_WATCH_INTERVAL = 30.0
WATCH_INTERVAL_ENV = "ACC_RATE_LIMIT_WATCH_INTERVAL"

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
import os as _s_os
from importlib.machinery import SourceFileLoader as _s_loader  # Reuses saved bytecode.
_s_here = _s_os.path.dirname(_s_os.path.realpath(__file__))
for _s_part in ['acc_rate_limit_windows_model', 'acc_rate_limit_windows_state', 'acc_rate_limit_windows_process', 'acc_rate_limit_windows_rate_limited', 'acc_rate_limit_windows_hide_restore', 'acc_rate_limit_windows_show', 'acc_rate_limit_windows_watch', 'acc_rate_limit_windows_commands', 'acc_rate_limit_windows_main']:
    _s_path = _s_os.path.join(_s_here, _s_part + '.py')
    exec(_s_loader(_s_part, _s_path).get_code(_s_part), globals())
del _s_os, _s_here, _s_part, _s_path, _s_loader




if __name__ == "__main__":
    raise SystemExit(main())
