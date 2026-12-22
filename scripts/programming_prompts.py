#!/usr/bin/env python3
"""Manage independently selectable programming skills in each ACC harness.

The module owns two deliberately separate concerns:

* ``apply_action`` installs or removes only managed skill blocks and skill
  directories for selected harnesses.
* ``OperationResult`` renders the final per-harness state so an operator can
  confirm what an environment override changed.

The skill catalog is discovered from the configured ``programming_prompts``
checkout. The family catalog below describes only where to look; skill names
and the V2 skill set are never baked into the launcher. Native harness files
are one skill surface, while Codex-family launches also receive a
session-scoped skill filter when their persisted harness state is disabled.
Launch prompts use each runtime's documented skill protocol: Codex-family
references use ``$``, slash-command runtimes use ``/``, and runtimes whose
selected content is loaded through native configuration receive no invented
text marker.
"""

from __future__ import annotations

import json
import importlib.util
import os
import re
import shutil
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

try:
    from acc_logging_utils import get_logger
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger


logger = get_logger(__name__)

SKILL_NAME = "general-programming-guidelines"
MARKER_START = f"<!-- programming-prompts:{SKILL_NAME}:start -->"
MARKER_END = f"<!-- programming-prompts:{SKILL_NAME}:end -->"
V2_SKILL_NAME = "programming-skill"
V2_MARKER_START = f"<!-- programming-prompts:{V2_SKILL_NAME}:start -->"
V2_MARKER_END = f"<!-- programming-prompts:{V2_SKILL_NAME}:end -->"
LINUX_SKILL_NAME = "linux-configuration"
LINUX_MARKER_START = f"<!-- programming-prompts:{LINUX_SKILL_NAME}:start -->"
LINUX_MARKER_END = f"<!-- programming-prompts:{LINUX_SKILL_NAME}:end -->"
CURSOR_RULE_NAME = "agent-command-center-guidelines.mdc"
DEFAULT_PROMPTS_DIR_NAME = "programming_prompts"
SETTINGS_KEY = "programming_prompts"
TRUTHY = frozenset({"1", "true", "yes", "y", "on", "enable", "enabled"})
FALSY = frozenset({"0", "false", "no", "n", "off", "disable", "disabled"})
ACTION_NAMES = frozenset({"enable", "disable", "status", "rebuild"})
SKILLS_CONFIG_KEY = "skills"
# These are source-layout contracts, not a list of skills. Each directory is
# scanned for immediate child ``SKILL.md`` files, so adding a skill to the
# checkout makes it available without a code change. A manually configured
# entry can point at any other ``SKILL.md`` path.
SKILL_ROOT_RELATIVES = {
    "original": "skills",
    "v2": "programming_prompt_rewritten_with_evals/prompts/programming-skills",
    "linux": "plugins/linux-desktop-configuration/skills",
}

LogFunction = Callable[[str], None]

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
import os as _s_os
from importlib.machinery import SourceFileLoader as _s_loader  # Reuses saved bytecode.
_s_here = _s_os.path.dirname(_s_os.path.realpath(__file__))
for _s_part in ['programming_prompts_specs', 'programming_prompts_harnesses', 'programming_prompts_settings', 'programming_prompts_discover', 'programming_prompts_skill_config', 'programming_prompts_deploy', 'programming_prompts_instruction', 'programming_prompts_selectors', 'programming_prompts_apply']:
    _s_path = _s_os.path.join(_s_here, _s_part + '.py')
    exec(_s_loader(_s_part, _s_path).get_code(_s_part), globals())
del _s_os, _s_here, _s_part, _s_path, _s_loader


