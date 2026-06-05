#!/usr/bin/env python3
"""Agent Command Center activation helpers.

Components:
  - tracker_config_value(): Reads shared configuration from the environment or
    the installed tracker env file.
  - resolve_programming_md(): Locates project-local or shared programming
    instructions.
  - resolve_activation_script(): Locates project-local or shared activation
    automation.
  - inject_programming_instructions(): Appends programming instructions to an
    agent prompt.
  - activate_agent_instructions(): Runs AGENTS.md merge automation for a
    command-specific agent environment.

Usage:
  from agent_command_center_activation import activate_agent_instructions
  activate_agent_instructions("/repo", "qa", append_log=logger)
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path


AGENT_ACTIVATION_ENV_VARS = {
    "qa": "QA",
    "ca": "CA",
    "qr": "QR",
    "cr": "CR",
    "ka": "KA",
    "fla": "FLA",
    "fr": "FR",
    "qwen": "QWEN",
    "codex": "CODEX",
}
ACTIVATION_LOG_OUTPUT_LIMIT = 4000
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


def activation_output_snippet(output: object, limit: int = ACTIVATION_LOG_OUTPUT_LIMIT) -> str:
    """Normalize subprocess output for compact single-line event logging.

    Args:
        output: Captured stdout or stderr from an activation subprocess.
        limit: Maximum output characters to retain from the end of the stream.

    Returns:
        A trimmed, newline-escaped string suitable for the tracker event log.

    Example:
        activation_output_snippet("line 1\nline 2") returns "line 1\\nline 2".
    """
    if output is None:
        return ""
    if isinstance(output, bytes):
        text = output.decode("utf-8", errors="replace")
    else:
        text = str(output)
    text = text.strip()
    if not text:
        return ""
    text = text.replace("\n", "\\n")
    if len(text) > limit:
        text = f"...{text[-limit:]}"
    return text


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
    except Exception:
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
    kilo_agents_md: Path | None = None,
    home: Path | None = None,
) -> list[Path]:
    """Refresh generated Codex plugin and always-on Kilo instruction files."""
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
        resolved_home
        / ".kilo"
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
    resolved_kilo_agents = kilo_agents_md or (resolved_home / ".config" / "kilo" / "AGENTS.md")
    generated_skill = f"{PROGRAMMING_SKILL_HEADER}{instructions.rstrip()}\n"

    changed: list[Path] = []
    synchronized_files = [(path, generated_skill) for path in resolved_plugin_skills]
    synchronized_files.append((resolved_kilo_agents, instructions))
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
    """Find programming.md for prompt injection and AGENTS merging.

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


def resolve_activation_script(
    project_path: str,
    *,
    environ: Mapping[str, str] | None = None,
    tracker_env_file: Path = TRACKER_ENV_FILE,
) -> Path | None:
    """Find the activation script for a target project.

    Args:
        project_path: Absolute path to the target project root.
        environ: Environment mapping to read before the env file.
        tracker_env_file: Installed tracker env file to inspect.

    Returns:
        The project-local activation script when present, otherwise the
        configured shared activation script, or None when neither exists.
    """
    project_activation_script = Path(project_path) / "scripts" / "activate_agent_instructions.sh"
    if project_activation_script.is_file():
        return project_activation_script
    return configured_existing_file(
        "AGENT_COMMAND_CENTER_ACTIVATION_SCRIPT",
        "CODEX_AGENT_TRACKER_ACTIVATION_SCRIPT",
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
    """Append programming.md contents to an agent prompt when available.

    Args:
        prompt: Original prompt text supplied to ca/qa/cr/qr.
        project_path: Absolute path to the project repository root.
        append_log: Logger callback for diagnostics.
        environ: Environment mapping to read before the env file.
        tracker_env_file: Installed tracker env file to inspect.

    Returns:
        Prompt text with programming.md appended, or the original prompt if no
        readable instructions are available.
    """
    if not prompt:
        return prompt
    programming_md = resolve_programming_md(
        project_path,
        environ=environ,
        tracker_env_file=tracker_env_file,
    )
    if programming_md is None:
        return prompt

    try:
        instructions = programming_md.read_text(encoding="utf-8")
    except Exception as exc:
        append_log(f"programming injection failed project={project_path} error={exc}")
        return prompt
    if instructions.strip():
        return f"{prompt}\n\n--- INSTRUCTIONS ---\n{instructions}"
    return prompt


def activate_agent_instructions(
    project_path: str,
    agent_type: str,
    *,
    append_log: LogFunction = noop_log,
    environ: Mapping[str, str] | None = None,
    tracker_env_file: Path = TRACKER_ENV_FILE,
    timeout_seconds: int = 30,
) -> None:
    """Run project activation automation for ca/qa/cr/qr agent commands.

    Args:
        project_path: Absolute path to the project repository root.
        agent_type: Agent command identifier such as qa, ca, qr, cr, fla, or fr.
        append_log: Logger callback for diagnostics.
        environ: Environment mapping to copy into the subprocess environment.
        tracker_env_file: Installed tracker env file to inspect.
        timeout_seconds: Maximum activation runtime before logging a timeout.

    Returns:
        None. Activation is best-effort so agent launch is not blocked by merge
        or git failures.
    """
    var_name = AGENT_ACTIVATION_ENV_VARS.get(agent_type)
    if not var_name:
        append_log(f"agent activation skipped unknown-agent agent={agent_type} project={project_path}")
        return

    source_env = environ if environ is not None else os.environ
    activation_script = resolve_activation_script(
        project_path,
        environ=source_env,
        tracker_env_file=tracker_env_file,
    )
    if activation_script is None:
        append_log(f"agent activation skipped missing-script agent={agent_type} project={project_path}")
        return

    programming_md = resolve_programming_md(
        project_path,
        environ=source_env,
        tracker_env_file=tracker_env_file,
    )
    if programming_md is None:
        append_log(f"agent activation skipped missing-programming-md agent={agent_type} project={project_path}")
        return

    try:
        changed_paths = sync_programming_plugin(programming_md)
    except Exception as exc:
        append_log(f"programming plugin sync failed agent={agent_type} project={project_path} error={exc}")
    else:
        for changed_path in changed_paths:
            append_log(f"programming plugin sync updated agent={agent_type} path={changed_path}")

    env = dict(source_env)
    env["PROJECT_PATH"] = project_path
    env["PROGRAMMING_MD"] = str(programming_md)
    env["AGENT_COMMAND_CENTER_PROGRAMMING_MD"] = str(programming_md)
    env[var_name] = "1"

    try:
        result = subprocess.run(
            ["bash", str(activation_script)],
            cwd=project_path,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        append_log(
            "agent activation timeout "
            f"agent={agent_type} env={var_name} project={project_path} script={activation_script}"
        )
        stdout = activation_output_snippet(exc.stdout)
        stderr = activation_output_snippet(exc.stderr)
        if stdout:
            append_log(f"agent activation stdout agent={agent_type}: {stdout}")
        if stderr:
            append_log(f"agent activation stderr agent={agent_type}: {stderr}")
        return
    except Exception as exc:
        append_log(
            "agent activation exception "
            f"agent={agent_type} env={var_name} project={project_path} script={activation_script} error={exc}"
        )
        return

    status = "ok" if result.returncode == 0 else "failed"
    append_log(
        "agent activation "
        f"{status} agent={agent_type} env={var_name} project={project_path} returncode={result.returncode}"
    )
    stdout = activation_output_snippet(result.stdout)
    stderr = activation_output_snippet(result.stderr)
    if stdout:
        append_log(f"agent activation stdout agent={agent_type}: {stdout}")
    if stderr:
        append_log(f"agent activation stderr agent={agent_type}: {stderr}")
