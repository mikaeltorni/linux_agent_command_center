"""scripts/acc_help.py — sections slice.
"""
from __future__ import annotations


import argparse
import sys

try:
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




def _render_harness_section(
    subparsers: dict[str, argparse.ArgumentParser],
    families: tuple[HarnessFamily, ...],
    agent_types: dict,
) -> list[str]:
    """Render the per-runtime harness command section.
    Parameters: subparsers - command parsers; families - harness groups; agent_types - runtime definitions
    Returns: reference lines.
    """
    print(f"subparsers={subparsers} families={families} agent_types=<redacted runtime definitions>", file=sys.stderr)
    lines = ["HARNESS COMMANDS", ""]
    for family in families:
        config = agent_types.get(family.kind, {})
        lines.append(f"{family.title} — kind '{family.kind}' — {family.summary}")
        env_bits = []
        if config.get("model_env"):
            env_bits.append(f"model env {config['model_env']}")
        if config.get("api_key_env"):
            env_bits.append(f"key env {config['api_key_env']}")
        if config.get("queue"):
            env_bits.append("queued runtime")
        if env_bits:
            lines.append(f"  ({'; '.join(env_bits)})")
        lines.append("")
        for command in family.commands:
            subparser = subparsers.get(command.name)
            if subparser is None:
                logger.warning("documented command %s has no subparser", command.name)
                continue
            lines.extend(_render_command(command.name, command.role, subparser))
    print("result=<redacted runtime reference>", file=sys.stderr)
    return lines


def _render_models_section(catalogs: tuple[str, ...], allowed_commands: set[str] | None = None) -> list[str]:
    """Render selectable model flags, aliases, and exact upstream ids.

    Parameters: catalogs - catalog identifiers; allowed_commands - optional visible command names.
    Returns: rendered model reference lines.
    """
    print(f"catalogs={catalogs} allowed_commands={allowed_commands}", file=sys.stderr)
    lines = ["MODELS", ""]
    for kind in catalogs:
        specs = MODEL_CATALOGS.get(kind, ())
        commands = [
            command for command, mapped in MODEL_FLAG_COMMAND_KINDS.items() if mapped == kind and (allowed_commands is None or command in allowed_commands)
        ]
        lines.append(f"{kind} catalog — accepted by: {', '.join(commands) or 'none'}")
        for spec in specs:
            alias_text = (
                "  aliases: " + ", ".join(f"-{alias}" for alias in spec.aliases)
                if spec.aliases
                else ""
            )
            note = f"  [{spec.note}]" if spec.note else ""
            lines.append(f"  -{spec.flag:<22} {spec.model:<32} {spec.label}{note}")
            if alias_text:
                lines.append(f"   {alias_text}")
        lines.append("")
    lines.append("  'ls' as the prompt prints the model list for that command.")
    lines.append("")
    print(lines, file=sys.stderr)
    return lines


def _render_runtime_section(agent_types: dict) -> list[str]:
    """Render the runtime binary, args, home dir, and env var of each kind.
    Parameters: agent_types - runtime definitions
    Returns: reference lines.
    """
    print("agent_types=<redacted runtime definitions>", file=sys.stderr)
    lines = ["RUNTIMES", ""]
    for kind, config in agent_types.items():
        lines.append(f"  {kind} — {config.get('display', kind)}")
        lines.append(f"      binary:   {config.get('command', '')}")
        if config.get("args"):
            lines.append(f"      args:     {' '.join(config['args'])}")
        lines.append(f"      home:     {config.get('codex_home', '')}")
        lines.append(f"      queued:   {'yes' if config.get('queue') else 'no'}")
        if config.get("model_env"):
            lines.append(f"      model:    ${config['model_env']}")
        if config.get("api_key_env"):
            lines.append(f"      api key:  ${config['api_key_env']}")
        lines.append("")
    print("result=<redacted runtime reference>", file=sys.stderr)
    return lines


def _render_parser_reference(parser: argparse.ArgumentParser) -> list[str]:
    """Render accepted operands and flags, including nested subcommands.

    Parameters: parser - management parser whose usage is being documented.
    Returns: indented argparse help lines for this parser and its descendants.
    """
    print(f"parser={parser}", file=sys.stderr)
    lines = [f"      {line}" if line else "" for line in parser.format_help().splitlines()]
    for nested in _subparsers(parser).values():
        lines.append("")
        lines.extend(_render_parser_reference(nested))
    print(lines, file=sys.stderr)
    return lines


def _render_management_command(name: str, subparser: argparse.ArgumentParser | None) -> list[str]:
    """Render a command summary and any maintained detailed operator guidance.

    Parameters: name - registered management command; subparser - its live parser, or None.
    Returns: shared lines used by the full reference and the command topic.
    """
    print(f"name={name} subparser={subparser}", file=sys.stderr)
    lines = [f"  {name} — {MANAGEMENT_COMMANDS[name]}"]
    if subparser is not None:
        nested = _subparsers(subparser)
        if nested:
            lines.extend(_wrap("subcmds:", sorted(nested)))
        options = [
            _option_label(action)
            for action in subparser._actions
            if action.option_strings and not _is_help_action(action)
        ]
        lines.extend(_wrap("options:", options))
        lines.extend(_render_parser_reference(subparser))
    if name in MANAGEMENT_EXAMPLES:
        lines.append("      examples:")
        lines.extend(f"        {example}" for example in MANAGEMENT_EXAMPLES[name])
    print(lines, file=sys.stderr)
    return lines


def _render_management_section(
    subparsers: dict[str, argparse.ArgumentParser],
) -> list[str]:
    """Render every non-harness dispatcher command through its shared owner.

    Parameters: subparsers - registered dispatcher command parsers.
    Returns: the complete management reference section.
    """
    print(f"subparsers={subparsers}", file=sys.stderr)
    lines = ["MANAGEMENT AND INTERNAL COMMANDS", ""]
    for name in MANAGEMENT_COMMANDS:
        lines.extend(_render_management_command(name, subparsers.get(name)))
    lines.append("")
    print(lines, file=sys.stderr)
    return lines


def _render_environment_section(subparsers: dict[str, argparse.ArgumentParser]) -> list[str]:
    """Render environment variables and registered environment commands.

    Parameters: subparsers - dispatcher command parsers and their metadata.
    Returns: environment reference lines.
    """
    print(f"subparsers={subparsers}", file=sys.stderr)
    lines = ["ENVIRONMENT", ""]
    for name, description in GLOBAL_ENVIRONMENT.items():
        lines.append(f"  {name}")
        lines.append(f"      {description}")
    lines.extend(["", "ENVIRONMENT COMMANDS", ""])
    for name, parser in subparsers.items():
        description = getattr(parser, "acc_environment_description", None)
        if description:
            lines.append(f"  {name} — {description}")
    lines.append("")
    print(lines, file=sys.stderr)
    return lines


def _render_wrapper_section() -> list[str]:
    """Render installed wrappers that have no dispatcher subcommand.
    Parameters: none
    Returns: reference lines.
    """
    print("parameters=none", file=sys.stderr)
    lines = ["INSTALLED WRAPPERS WITHOUT A SUBCOMMAND", ""]
    for name, reason in INACTIVE_WRAPPERS.items():
        lines.append(f"  {name} — {reason}")
    lines.append("")
    print(lines, file=sys.stderr)
    return lines
