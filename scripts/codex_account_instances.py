#!/usr/bin/env python3
"""Isolated ChatGPT Codex account instances for Agent Command Center.

ChatGPT Codex stores auth, config, and session rollouts under ``CODEX_HOME``
(default ``~/.codex``). This module keeps extra ChatGPT logins in sibling
homes (``~/.codex-account-2``, ``~/.codex-account-3``, …) so several
subscriptions or a trial plus a paid plan can run at the same time.

The registry lives at ``$ACC_TRACKER_STATE_DIR/codex-instances.json``
so the status-bar poller can discover every instance without shelling out to
ACC. Instance 1 is always the existing ``~/.codex`` home and cannot be
removed.

Commands (reserved first word of ``ca``):

    acc ca instance create [--label NAME] [--no-login]
    acc ca instance login N
    acc ca instance list [--json]
    acc ca instance remove N [--keep-home]
    acc ca instance move FROM TO
    acc ca instance retarget N [--session ID | --tmux NAME] [--no-reload]

Launch selector:

    ca2 "prompt"          # launch on instance 2 and remember it
    ca "prompt"           # reuse the last caN account
    ACC_CODEX_INSTANCE=2 ca "prompt"

The registry ``selected`` field is what later ``ca``/``cr``/``cac`` launches
read when ``ACC_CODEX_INSTANCE`` is unset.

Components:
  - ``list_instances`` / ``create_instance`` / ``remove_instance``: registry
    mutations used by the dispatcher and by tests.
  - ``resolve_selected_instance``: map ``ACC_CODEX_INSTANCE`` onto a home.
  - ``open_login_console`` / ``run_login_console``: one terminal per account
    that waits for Enter before running ``codex login``, so no browser opens
    on its own and the localhost callback stays alive until sign-in finishes.

Usage:
    from codex_account_instances import create_instance, resolve_selected_instance
    python3 codex_account_instances.py login-console N   # the console itself
"""

from __future__ import annotations

import argparse
import base64
import fcntl
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Literal

try:
    from acc_logging_utils import get_logger, log_call
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger, log_call

logger = get_logger(__name__)

# Selector consumed by ``ca``/``cr``/``cac`` and bare ``codex`` launches.
INSTANCE_ENV = "ACC_CODEX_INSTANCE"
REGISTRY_NAME = "codex-instances.json"
PRIORITY_NAME = "codex-priority"
REGISTRY_VERSION = 1
ACCOUNT_HOME_PREFIX = ".codex-account-"
# Codex's per-home SQLite store indexes threads by absolute rollout path.
CODEX_STATE_DB = "state_5.sqlite"
PRIMARY_ID = 1
# Files copied into a fresh home so the new login inherits model/config,
# lifecycle hooks, and instructions without inheriting credentials or history.
_SEED_FILES = ("config.toml", "AGENTS.md", "hooks.json")
LOGIN_CONSOLE_ACTION = "login-console"
# A freshly spawned console needs a moment before it holds its account lock.
LOGIN_CONSOLE_OPENING_SECONDS = 30.0
# Keep ``codex login`` a plain OAuth flow instead of a wrapped, tracked agent.
_LOGIN_ENV = {
    "ACC_RAW_LAUNCH": "1",
    "ACC_SKIP_TRACKER": "1",
    "ATTS_SUPPRESS_ANNOUNCEMENTS": "1",
}

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
import os as _s_os
from importlib.machinery import SourceFileLoader as _s_loader  # Reuses saved bytecode.
_s_here = _s_os.path.dirname(_s_os.path.realpath(__file__))
for _s_part in ['codex_account_instances_registry', 'codex_account_instances_auth', 'codex_account_instances_list', 'codex_account_instances_login_lock', 'codex_account_instances_login', 'codex_account_instances_tts', 'codex_account_instances_create', 'codex_account_instances_remove', 'codex_account_instances_move', 'codex_account_instances_select', 'codex_account_instances_resolve', 'codex_account_instances_cli']:
    _s_path = _s_os.path.join(_s_here, _s_part + '.py')
    exec(_s_loader(_s_part, _s_path).get_code(_s_part), globals())
del _s_os, _s_here, _s_part, _s_path, _s_loader




if __name__ == "__main__":
    sys.exit(main())
