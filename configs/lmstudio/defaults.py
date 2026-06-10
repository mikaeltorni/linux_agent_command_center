#!/usr/bin/env python3
"""
defaults.py — Read LM Studio / local-agent defaults from defaults.sh.

Returns a dict of {varname: value} parsed from the bash defaults file.
Scripts that import this should assign: globals().update(get_defaults())

Usage:
  from defaults import get_defaults
  D = get_defaults()
  context = D["LMSTUDIO_CODING_AGENT_CONTEXT"]

Or via env (PATH auto-detection):
  CONFIG_DIR is resolved relative to this file, so the defaults.sh
  location is always correct as long as defaults.py stays in the
  same directory as defaults.sh.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_DEFAULTS_SH = Path(__file__).with_name("defaults.sh")


def _parse_defaults(path: Path) -> dict:
    """Parse shell defaults into Python values."""
    pat = re.compile(r'^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*"([^"]*)"')
    out: dict = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return out
    for ln in text.splitlines():
        m = pat.match(ln.rstrip())
        if m:
            out[m.group(1)] = m.group(2)
    return out


def get_defaults() -> dict:
    """Return all defaults. Values are strings — callers convert as needed."""
    return _parse_defaults(_DEFAULTS_SH)


# Convenience access for common keys so callers can write
#   cfg.setdefault("model_context_window", int(D.CONTEXT))
# instead of a dict lookup.

class _Namespace(dict):
    def __getattr__(self, name: str) -> str:
        """Resolve a default value by attribute name."""
        return self[name]

# Re-export as both dict-style and attribute-style
defaults: _Namespace = _Namespace(get_defaults())
globals().update(defaults)
