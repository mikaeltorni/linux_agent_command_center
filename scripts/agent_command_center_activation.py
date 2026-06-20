#!/usr/bin/env python3
"""Agent Command Center programming-instruction helpers.

Components:
  - tracker_config_value(): Reads shared configuration from the environment or
    the installed tracker env file.
  - resolve_programming_md(): Locates project-local or shared programming
    instructions.
  - inject_programming_instructions(): Appends programming instructions to an
    agent prompt.

Usage:
  from agent_command_center_activation import inject_programming_instructions
  prompt = inject_programming_instructions("Fix tests", "/repo")
"""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path

try:
    from logging_utils import get_logger
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.logging_utils import get_logger

# Module logger for internal diagnostics. Callers also pass an ``append_log``
# callback (see ``LogFunction``) for tracker-facing messages; this logger
# captures low-level boundary failures into the repository ``.log/`` tree.
logger = get_logger(__name__)

TRACKER_ENV_FILE = Path.home() / ".config/codex-agent-tracker/env"
LogFunction = Callable[[str], None]
PROGRAMMING_SKILL_HEADER = """---
name: programming-guidelines
description: >-
  Mandatory general engineering workflow and coding standards. Use for every
  software task, including implementation, debugging, review, testing, and
  refactoring.
---

# General Programming Guidelines

"""


def noop_log(_message: str) -> None:
    """Ignore a log message when no tracker logger is provided.

    Args:
        _message: Message that would otherwise be logged.

    Returns:
        None.
    """
    return None


def tracker_config_value(
    name: str,
    *,
    environ: Mapping[str, str] | None = None,
    tracker_env_file: Path = TRACKER_ENV_FILE,
    home: Path | None = None,
) -> str:
    """Read a tracker configuration value from the environment or env file.

    Args:
        name: Environment variable name to resolve.
        environ: Environment mapping to read before the env file.
        tracker_env_file: Installed tracker env file to inspect.
        home: Home directory used for `$HOME` expansion.

    Returns:
        The resolved string value, or an empty string if unset.
    """
    env = environ if environ is not None else os.environ
    value = env.get(name, "")
    if value:
        return value

    try:
        lines = tracker_env_file.read_text(encoding="utf-8").splitlines()
    except Exception as exc:
        logger.debug("Could not read tracker env file %s: %s", tracker_env_file, exc)
        return ""

    pattern = re.compile(rf"^\s*(?:export\s+)?{re.escape(name)}=(.*)\s*$")
    for line in lines:
        match = pattern.match(line)
        if not match:
            continue
        raw_value = match.group(1).strip()
        if len(raw_value) >= 2 and raw_value[0] == raw_value[-1] and raw_value[0] in {"'", '"'}:
            raw_value = raw_value[1:-1]
        resolved_home = str(home or Path.home())
        return raw_value.replace("$HOME", resolved_home)
    return ""


def configured_existing_file(
    *names: str,
    environ: Mapping[str, str] | None = None,
    tracker_env_file: Path = TRACKER_ENV_FILE,
) -> Path | None:
    """Return the first existing file configured by any variable name.

    Args:
        *names: Environment/config variable names to check in order.
        environ: Environment mapping to read before the env file.
        tracker_env_file: Installed tracker env file to inspect.

    Returns:
        A resolved Path for the first configured existing file, otherwise None.
    """
    for name in names:
        value = tracker_config_value(name, environ=environ, tracker_env_file=tracker_env_file)
        if not value:
            continue
        path = Path(value).expanduser()
        if path.is_file():
            return path.resolve()
    return None


def write_text_if_changed(path: Path, content: str) -> bool:
    """Atomically write text only when the destination content differs."""
    try:
        if path.read_text(encoding="utf-8") == content:
            return False
    except FileNotFoundError:
        pass

    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=path.parent,
        delete=False,
    ) as temporary_file:
        temporary_file.write(content)
        temporary_path = Path(temporary_file.name)
    temporary_path.replace(path)
    return True


def sync_programming_plugin(
    programming_md: Path,
    *,
    plugin_skill: Path | None = None,
    home: Path | None = None,
) -> list[Path]:
    """Refresh generated Codex plugin instruction files."""
    instructions = programming_md.read_text(encoding="utf-8")
    resolved_home = home or Path.home()
    repository_plugin_skill = (
        programming_md.parent
        / "plugins"
        / "general-programming-guidelines"
        / "skills"
        / "programming-guidelines"
        / "SKILL.md"
    )
    resolved_plugin_skills = [plugin_skill] if plugin_skill else [
        resolved_home
        / "plugins"
        / "general-programming-guidelines"
        / "skills"
        / "programming-guidelines"
        / "SKILL.md",
    ]
    if plugin_skill is None:
        repository_plugin_manifest = (
            programming_md.parent
            / "plugins"
            / "general-programming-guidelines"
            / ".codex-plugin"
            / "plugin.json"
        )
        if repository_plugin_manifest.is_file():
            resolved_plugin_skills.insert(0, repository_plugin_skill)
        resolved_plugin_skills.extend(
            resolved_home.glob(
                ".codex/plugins/cache/personal/general-programming-guidelines/"
                "*/skills/programming-guidelines/SKILL.md"
            )
        )
    generated_skill = f"{PROGRAMMING_SKILL_HEADER}{instructions.rstrip()}\n"

    changed: list[Path] = []
    synchronized_files = [(path, generated_skill) for path in resolved_plugin_skills]
    for path, content in synchronized_files:
        if path is None:
            continue
        if write_text_if_changed(path, content):
            changed.append(path)
    return changed


def resolve_programming_md(
    project_path: str,
    *,
    environ: Mapping[str, str] | None = None,
    tracker_env_file: Path = TRACKER_ENV_FILE,
) -> Path | None:
    """Find programming.md for prompt injection and skill synchronization.

    Args:
        project_path: Absolute path to the target project root.
        environ: Environment mapping to read before the env file.
        tracker_env_file: Installed tracker env file to inspect.

    Returns:
        The project-local programming.md path when present, otherwise the
        configured shared programming.md path, or None when neither exists.
    """
    project_programming_md = Path(project_path) / "programming.md"
    if project_programming_md.is_file():
        return project_programming_md
    return configured_existing_file(
        "AGENT_COMMAND_CENTER_PROGRAMMING_MD",
        "CODEX_AGENT_TRACKER_PROGRAMMING_MD",
        environ=environ,
        tracker_env_file=tracker_env_file,
    )


def inject_programming_instructions(
    prompt: str,
    project_path: str,
    *,
    append_log: LogFunction = noop_log,
    environ: Mapping[str, str] | None = None,
    tracker_env_file: Path = TRACKER_ENV_FILE,
) -> str:
    """Return the prompt unchanged.

    Programming instructions (AGENTS.md / programming.md) are read automatically
    by the agent runtimes via their `instructions` configuration, so there is no
    need to append the contents to the prompt itself. This function is retained
    as a no-op so existing call sites keep working.

    Args:
        prompt: Original prompt text supplied to ca/qa/cr/qr.
        project_path: Absolute path to the project repository root.
        append_log: Logger callback for diagnostics (unused).
        environ: Environment mapping (unused).
        tracker_env_file: Installed tracker env file (unused).

    Returns:
        The original prompt, unmodified.
    """
    del project_path, append_log, environ, tracker_env_file
    return prompt
