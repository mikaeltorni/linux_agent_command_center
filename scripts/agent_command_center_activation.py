#!/usr/bin/env python3
"""Agent Command Center programming-instruction helpers.

Components:
  - tracker_config_value(): Reads shared configuration from the environment or
    the installed tracker env file.
  - resolve_programming_md(): Locates project-local or shared programming
    instructions.
  - inject_programming_instructions(): Appends a harness-native skill reference
    to every dispatcher prompt.

Usage:
  from agent_command_center_activation import inject_programming_instructions
  prompt = inject_programming_instructions("Fix tests", "/repo")
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping
from pathlib import Path

try:
    from acc_logging_utils import get_logger
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger

# Module logger for internal diagnostics. Callers also pass an ``append_log``
# callback (see ``LogFunction``) for tracker-facing messages; this logger
# captures low-level boundary failures into the repository ``.log/`` tree.
logger = get_logger(__name__)

TRACKER_ENV_FILE = Path.home() / ".config/codex-agent-tracker/env"
GENERAL_PROGRAMMING_SKILL = Path("skills") / "general-programming-guidelines" / "SKILL.md"
GENERAL_PROGRAMMING_SKILL_NAME = "general-programming-guidelines"
VERSION_PATTERN = re.compile(r"\bv(\d+\.\d+(?:\.\d+)?)\s+—\s+Mandatory\b")

# Single source of truth: ACC runtime kind -> harness-native skill invocation token.
# Codex-family runtimes recognize ``$skill-name``; slash-command hosts expose
# installed skills as ``/skill-name``; opencode uses the native ``skill`` tool.
CODEX_FAMILY_KINDS = frozenset({"codex", "api", "qwen", "openrouter", "nvidia"})
SLASH_COMMAND_KINDS = frozenset({"claude", "cline", "grok"})
PROGRAMMING_SKILL_KINDS = CODEX_FAMILY_KINDS | SLASH_COMMAND_KINDS | frozenset({"opencode"})

LogFunction = Callable[[str], None]


def noop_log(_message: str) -> None:
    """Ignore a log message when no tracker logger is provided.

    Args:
        _message: Message that would otherwise be logged.

    Returns:
        None.
    """
    return None


def programming_skill_invocation_tag(kind: str) -> str:
    """Return the harness-native invocation token embedded in the directive.

    Args:
        kind: ACC agent runtime kind (``codex``, ``claude``, ``opencode``, …).

    Returns:
        The documented invocation token for that harness.

    Raises:
        ValueError: When ``kind`` has no supported invocation form.
    """
    if kind in CODEX_FAMILY_KINDS:
        return f"${GENERAL_PROGRAMMING_SKILL_NAME}"
    if kind in SLASH_COMMAND_KINDS:
        return f"/{GENERAL_PROGRAMMING_SKILL_NAME}"
    if kind == "opencode":
        return GENERAL_PROGRAMMING_SKILL_NAME
    raise ValueError(f"unsupported skill invocation kind={kind}")


def programming_skill_directive(kind: str, version: str) -> str:
    """Build the short mandatory-guidelines directive for one runtime kind.

    Args:
        kind: ACC agent runtime kind.
        version: Parsed guidelines version string (without a leading ``v``).

    Returns:
        A one-line directive that tells the agent how to load the skill.

    Raises:
        ValueError: When ``kind`` has no supported invocation form.
    """
    if kind == "opencode":
        return (
            f"Read the instructions: load {GENERAL_PROGRAMMING_SKILL_NAME} v{version} "
            "with the skill tool — they are mandatory for this task."
        )
    tag = programming_skill_invocation_tag(kind)
    return (
        f"Read the instructions: {tag} v{version} — "
        "they are mandatory for this task."
    )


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


def versioned_guidelines_file(path: Path | None) -> Path | None:
    """Return a readable guidelines file only when it exposes its version."""
    if path is None or not path.is_file():
        return None
    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        logger.debug("Could not read candidate guidelines file %s: %s", path, exc)
        return None
    return path if VERSION_PATTERN.search(content) else None


def resolve_programming_md(
    project_path: str,
    *,
    environ: Mapping[str, str] | None = None,
    tracker_env_file: Path = TRACKER_ENV_FILE,
) -> Path | None:
    """Find the canonical mandatory skill used for prompt injection.

    Args:
        project_path: Absolute path to the target project root.
        environ: Environment mapping to read before the env file.
        tracker_env_file: Installed tracker env file to inspect.

    Returns:
        The canonical shared skill path, otherwise the configured shared
        instructions path, or None when neither exists.
    """
    prompts_dir = tracker_config_value(
        "PROGRAMMING_PROMPTS_DIR",
        environ=environ,
        tracker_env_file=tracker_env_file,
    )
    if prompts_dir:
        canonical_skill = Path(prompts_dir).expanduser() / GENERAL_PROGRAMMING_SKILL
        if canonical_skill.is_file():
            return canonical_skill.resolve()

    configured = versioned_guidelines_file(configured_existing_file(
        "AGENT_COMMAND_CENTER_PROGRAMMING_MD",
        "CODEX_AGENT_TRACKER_PROGRAMMING_MD",
        environ=environ,
        tracker_env_file=tracker_env_file,
    ))
    if configured:
        return configured

    default_skill = Path.home() / "projects" / "programming_prompts" / GENERAL_PROGRAMMING_SKILL
    if default_skill.is_file():
        return default_skill.resolve()

    project_programming_md = versioned_guidelines_file(Path(project_path) / "programming.md")
    if project_programming_md:
        return project_programming_md.resolve()
    return None


def inject_programming_instructions(
    prompt: str,
    project_path: str,
    *,
    kind: str = "codex",
    append_log: LogFunction = noop_log,
    environ: Mapping[str, str] | None = None,
    tracker_env_file: Path = TRACKER_ENV_FILE,
) -> str:
    """Append a harness-native skill reference to the original agent prompt.

    Codex-family runtimes recognize ``$skill-name``. Claude Code, Cline, and
    Grok expose installed skills as slash commands. OpenCode loads skills via
    its native ``skill`` tool. Keeping the complete skill out of the prompt
    preserves short command lines for tmux and every launcher.

    Args:
        prompt: Original prompt text supplied to ca/cca/cla/qa or resume variants.
        project_path: Absolute path to the project repository root.
        kind: ACC agent runtime kind whose invocation form should be used.
        append_log: Logger callback for injection diagnostics.
        environ: Environment mapping used for testable configuration lookup.
        tracker_env_file: Installed tracker env file used for configuration.

    Returns:
        The original user task followed by the versioned skill directive.
    """
    resolved_kind = (kind or "codex").strip()
    if resolved_kind not in PROGRAMMING_SKILL_KINDS:
        message = f"unsupported skill invocation kind={kind}"
        append_log(message)
        raise ValueError(message)

    source = resolve_programming_md(
        project_path,
        environ=environ,
        tracker_env_file=tracker_env_file,
    )
    if source is None:
        message = "mandatory programming guidelines unavailable; refusing unverified agent launch"
        append_log(message)
        raise RuntimeError(message)

    try:
        instructions = source.read_text(encoding="utf-8").strip()
    except OSError as exc:
        message = f"mandatory programming guidelines unreadable source={source}: {exc}"
        append_log(message)
        raise RuntimeError(message) from exc
    if not instructions:
        message = f"mandatory programming guidelines empty source={source}"
        append_log(message)
        raise RuntimeError(message)

    version_match = VERSION_PATTERN.search(instructions)
    version = version_match.group(1) if version_match else "unknown"
    if version == "unknown":
        message = f"mandatory programming guidelines have no version source={source}"
        append_log(message)
        raise RuntimeError(message)

    directive = programming_skill_directive(resolved_kind, version)
    if prompt.rstrip().endswith(directive):
        append_log(
            "mandatory programming guidelines already present "
            f"kind={resolved_kind} version=v{version}"
        )
        return prompt

    enriched = f"{prompt}\n\n{directive}"
    append_log(
        "mandatory programming guidelines injected "
        f"kind={resolved_kind} version=v{version} source={source}"
    )
    return enriched