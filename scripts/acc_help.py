#!/usr/bin/env python3
"""Full ``acc help`` reference for every Agent Command Center parameter.

This module renders the complete operator reference printed by ``acc help``:
every harness front-end command, every flag those commands accept, every
reasoning/effort level, every selectable model (flag, alias, exact upstream id),
the runtime binaries and environment variables behind each harness, and the
management subcommands of the dispatcher.

Components:
  - ``HARNESS_FAMILIES``: Ordered per-runtime grouping of the user-facing
    launch/resume/commit commands and what each one does.
  - ``MANAGEMENT_COMMANDS``: Descriptions for the non-harness dispatcher
    subcommands (tracker lifecycle, TTS, sessions, queue, internal hooks).
  - ``INACTIVE_WRAPPERS``: Shell wrappers that the installer creates but the
    dispatcher does not implement, reported so the reference never implies they
    work.
  - ``GLOBAL_ENVIRONMENT``: Cross-cutting environment variables that change
    dispatcher behavior.
  - ``render_reference``: Build the whole document (or one topic) by
    introspecting the live dispatcher parser, ``AGENT_TYPES``, and the shared
    model catalogs, so the text cannot drift from the code.

Usage:
    from acc_help import render_reference

    print(render_reference(_build_parser(), AGENT_TYPES, topic="cca"))
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import textwrap
import sys
from dataclasses import dataclass, field

try:
    from acc_native import call as _help_call
    import agent_parameter_catalog
    from active_harnesses import available_harnesses, read_current_harness_status
    from tracker_sessions import live_wrapped_sessions
    from rate_limit_timer import available_cli_instances
    from acc_logging_utils import get_logger
    from agent_model_catalog import (
        ANTIGRAVITY_MODELS,
        CODEX_COMPAT_CATALOG,
        DEFAULT_EFFORTS,
        DEFAULT_MODELS,
        VIBE_DEFAULT_MODEL,
        VIBE_MODELS,
        supported_efforts,
        MODEL_CATALOGS,
        MODEL_FLAG_COMMAND_KINDS,
        effort_specs,
        model_specs,
        resolve_model_effort_flag,
        resolve_model_flag,
    )
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_native import call as _help_call
    from scripts import agent_parameter_catalog
    from scripts.active_harnesses import available_harnesses, read_current_harness_status
    from scripts.tracker_sessions import live_wrapped_sessions
    from scripts.rate_limit_timer import available_cli_instances
    from scripts.acc_logging_utils import get_logger
    from scripts.agent_model_catalog import (
        ANTIGRAVITY_MODELS,
        CODEX_COMPAT_CATALOG,
        DEFAULT_EFFORTS,
        DEFAULT_MODELS,
        VIBE_DEFAULT_MODEL,
        VIBE_MODELS,
        supported_efforts,
        MODEL_CATALOGS,
        MODEL_FLAG_COMMAND_KINDS,
        model_specs,
        effort_specs,
        resolve_model_effort_flag,
        resolve_model_flag,
    )

logger = get_logger(__name__)

# Rendered width for wrapped flag/description lines.
_WIDTH = 100


@dataclass(frozen=True)
class HarnessCommand:
    """One user-facing front-end command and the action it performs."""

    name: str
    role: str


@dataclass(frozen=True)
class HarnessFamily:
    """One runtime family: its front-end commands and model-flag catalog."""

    kind: str
    title: str
    summary: str
    commands: tuple[HarnessCommand, ...]
    model_catalog: str = ""
    aliases: tuple[str, ...] = field(default=())


_reference = _help_call(None, "tracker_help", action="reference", compat=CODEX_COMPAT_CATALOG)
HARNESS_FAMILIES: tuple[HarnessFamily, ...] = tuple(
    HarnessFamily(
        **{
            **family,
            "commands": tuple(HarnessCommand(**command) for command in family["commands"]),
            "aliases": tuple(family["aliases"]),
        }
    )
    for family in _reference["families"]
)
MANAGEMENT_COMMANDS: dict[str, str] = _reference["MANAGEMENT_COMMANDS"]
INACTIVE_WRAPPERS: dict[str, str] = _reference["INACTIVE_WRAPPERS"]
MANAGEMENT_EXAMPLES: dict[str, tuple[str, ...]] = {
    name: tuple(examples) for name, examples in _reference["MANAGEMENT_EXAMPLES"].items()
}
GLOBAL_ENVIRONMENT: dict[str, str] = _reference["GLOBAL_ENVIRONMENT"]


# Derived from agent_parameter_catalog.PARAMETER_SPECS for callers importing FLAG_DOCS directly.
FLAG_DOCS: dict[str, str] = agent_parameter_catalog.flag_docs_map()

_EFFORT_DESTS = frozenset({"reasoning_effort", "opencode_variant"})

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
from sibling_loader import load_siblings

load_siblings(globals(), ['acc_help_harness_names', 'acc_help_render_rows', 'acc_help_render_flags', 'acc_help_sections', 'acc_help_overview', 'acc_help_topics', 'acc_help_kitty_regexes', 'acc_help_kitty_screen', 'acc_help_kitty_guide'])


