"""scripts/acc_help.py — kitty_regexes slice.
"""
from __future__ import annotations

import re




_PROMPT_PREFIX_RE = re.compile(r"^.*?(?:[$#%❯➜])(?:\s+|$)")
_SHELL_SEPARATOR_RE = re.compile(r"(?:&&|\|\||[;|`]|\$\()")
_ENV_ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")
_SHELL_WRAPPERS = frozenset({"exec", "env", "command", "nohup", "time"})
_KITTY_LISTEN_PREFIX = "unix:@agent-command-center-kitty"
