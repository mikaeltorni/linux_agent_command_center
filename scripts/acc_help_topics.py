"""scripts/acc_help.py — topics slice.
"""
from __future__ import annotations


import argparse
import textwrap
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




def _topic_lines(
    topic: str,
    subparsers: dict[str, argparse.ArgumentParser],
    agent_types: dict,
) -> list[str] | None:
    """Render the reference narrowed to one command, runtime, or section.

    Parameters: topic - requested reference selector; subparsers - live command parsers; agent_types - runtime definitions.
    Returns: narrowed reference lines, or None for an unknown selector.
    """
    print(f"topic={topic} subparsers={subparsers} agent_types={agent_types}", file=sys.stderr)
    normalized = topic.strip().lower()
    if normalized == "active":
        lines = _render_active_models()
        print(lines, file=sys.stderr)
        return lines
    if normalized == "overview":
        lines = _render_compact_reference(subparsers, agent_types)
        print(lines, file=sys.stderr)
        return lines
    family = _family_for_command(normalized)
    if family is not None:
        command = next(c for c in family.commands if c.name == normalized)
        lines = ["HARNESS COMMANDS", "", f"{family.title} — {family.summary}", ""]
        lines.extend(_render_command(command.name, command.role, subparsers[normalized]))
        if family.model_catalog:
            lines.extend(_render_models_section((family.model_catalog,)))
        lines.extend(
            _render_runtime_section({family.kind: agent_types.get(family.kind, {})})
        )
        print(lines, file=sys.stderr)
        return lines

    for candidate in HARNESS_FAMILIES:
        if normalized in {candidate.kind, candidate.title.lower(), *candidate.aliases}:
            lines = _render_harness_section(subparsers, (candidate,), agent_types)
            if candidate.model_catalog:
                lines.extend(_render_models_section((candidate.model_catalog,)))
            lines.extend(
                _render_runtime_section(
                    {candidate.kind: agent_types.get(candidate.kind, {})}
                )
            )
            print(lines, file=sys.stderr)
            return lines

    if normalized in {"flags", "flag", "options"}:
        lines = _render_common_flags(subparsers)
        print(lines, file=sys.stderr)
        return lines
    if normalized in {"models", "model"}:
        lines = _render_models_section(tuple(MODEL_CATALOGS))
        print(lines, file=sys.stderr)
        return lines
    if normalized in {"env", "environment"}:
        lines = _render_environment_section(subparsers)
        print(lines, file=sys.stderr)
        return lines
    if normalized in MANAGEMENT_COMMANDS:
        lines = ["MANAGEMENT AND INTERNAL COMMANDS", ""]
        lines.extend(_render_management_command(normalized, subparsers.get(normalized)))
        print(lines, file=sys.stderr)
        return lines
    print(None, file=sys.stderr)
    return None


def render_reference(
    parser: argparse.ArgumentParser,
    agent_types: dict,
    topic: str | None = None,
) -> str:
    """Render the complete ``acc help`` reference.

    Args:
        parser: The live dispatcher parser, introspected for every subcommand
            and flag so the reference cannot drift from the implementation.
        agent_types: The dispatcher's ``AGENT_TYPES`` runtime table.
        topic: Optional command name, runtime kind, ``models``, ``env``, or a
            management command to narrow the output to.

    Returns:
        The rendered reference text (no trailing newline).
    """
    subparsers = _subparsers(parser, warn_when_empty=True)
    logger.debug("rendering acc help reference (topic=%r)", topic)

    if topic:
        narrowed = _topic_lines(topic, subparsers, agent_types)
        if narrowed is None:
            logger.info("unknown acc help topic %r", topic)
            valid = ", ".join(
                [*harness_command_names(), *(f.kind for f in HARNESS_FAMILIES), "overview", "models", "env"]
            )
            return "\n".join(
                [
                    f"Unknown help topic: {topic}",
                    "",
                    *textwrap.wrap(f"Valid topics: {valid}", width=_WIDTH, subsequent_indent="  "),
                ]
            )
        return "\n".join(narrowed).rstrip()

    lines: list[str] = []
    lines.extend(_render_overview())
    lines.extend(_render_common_flags(subparsers))
    lines.extend(_render_harness_section(subparsers, HARNESS_FAMILIES, agent_types))
    lines.extend(_render_models_section(tuple(MODEL_CATALOGS)))
    lines.extend(_render_runtime_section(agent_types))
    lines.extend(_render_management_section(subparsers))
    lines.extend(_render_environment_section(subparsers))
    lines.extend(_render_wrapper_section())
    return "\n".join(lines).rstrip()
