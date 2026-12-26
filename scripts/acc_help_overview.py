"""scripts/acc_help.py — overview slice.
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




def _render_overview() -> list[str]:
    """Render the header and shared launch semantics.
    Parameters: none
    Returns: reference lines.
    """
    print("parameters=none", file=sys.stderr)
    lines = [
        "Agent Command Center — complete parameter reference",
        "",
        "USAGE",
        "",
        "  acc help [TOPIC]        this reference; TOPIC = overview, a command (cca), or runtime (grok)",
        "  <command> [FLAGS] PROMPT...",
        "  <command>               with no arguments on a TTY, prompts for the text",
        "",
        "  Every front-end is a thin wrapper that execs `agent-command-center <command>`.",
        "  The dispatcher joins multi-word prompts, applies the default /goal prefix,",
        "  adds a read-and-apply instruction followed by selected native skill markers,",
        "  resolves model flags to --model, and forwards the reasoning effort to the",
        "  runtime's own flag",
        "  (--effort, --thinking, or model_reasoning_effort).",
        "  Codex-family uses $skill-name; Claude/Grok/OpenCode use /skill-name;",
        "  Cline uses its native skills tool; Cursor uses an always-apply rule.",
        "",
    ]
    print(lines, file=sys.stderr)
    return lines


def _render_common_flags(subparsers: dict[str, argparse.ArgumentParser]) -> list[str]:
    """Render the table of flags shared by the harness launch commands.

    Every launcher registers the same toggles through the shared
    ``_add_goal_flags`` / ``_add_note_flags`` / ``_add_image_flags`` helpers, so
    they are collected once here — with the commands that accept them — instead
    of forcing the operator to read all twenty-plus command blocks to notice
    that ``-ng`` or ``-nn`` exist.

    Parameters: subparsers - registered command parsers.
    Returns: rendered reference lines.
    """
    print(f"subparsers={subparsers}", file=sys.stderr)
    commands = [name for name in harness_command_names() if name in subparsers]
    total = len(commands)
    seen: dict[str, tuple[str, int]] = {}
    for name in commands:
        options, _ = _flag_rows(subparsers[name], command_name=name)
        for label, doc in options:
            previous = seen.get(label)
            seen[label] = (doc or (previous[0] if previous else ""), (previous[1] if previous else 0) + 1)

    rows: list[tuple[str, str]] = []
    for label, (doc, count) in seen.items():
        scope = "" if count == total else f" [{count}/{total} commands]"
        rows.append((label, f"{doc}{scope}" if doc else scope.strip()))
    logger.debug("common launch flags rendered count=%d", len(rows))

    lines = ["COMMON LAUNCH FLAGS", ""]
    lines.append(
        "  Accepted by the harness commands below; the per-command blocks repeat"
    )
    lines.append("  exactly which ones that command takes.")
    lines.append("")
    lines.extend(_render_rows("flags:", rows, indent=2))
    lines.append("")
    lines.append("  Reasoning effort is a separate mutually exclusive tier:")
    effort_rows = [(f"-{spec.suffix}", f"{spec.name} — {spec.description}") for spec in effort_specs()]
    lines.extend(_render_rows("effort:", effort_rows, indent=2))
    lines.append("")
    _reference_result = lines
    print(_reference_result, file=sys.stderr)
    return _reference_result


def _render_compact_reference(subparsers: dict, agent_types: dict) -> list[str]:
    """Render shared options once and summarize each harness command.

    Parameters: subparsers - live command parsers; agent_types - runtime definitions.
    Returns: compact reference lines.
    """
    print(f"subparsers={subparsers} agent_types=<redacted runtime definitions>", file=sys.stderr)
    available = available_harnesses()
    families = tuple(family for family in HARNESS_FAMILIES if available is not None and family.kind in available)
    commands = {command.name for family in families for command in family.commands}
    visible_parsers = {name: parser for name, parser in subparsers.items() if name in commands}
    lines = ["Agent Command Center — available command reference", "", "USAGE", "", "  acc help [TOPIC]   detailed command or runtime reference", "  <command> [FLAGS] PROMPT...", ""]
    if available is None:
        lines.extend(["  Harness availability unavailable: the usage poller has no current status.", ""])
    lines.extend(_render_common_flags(visible_parsers))
    lines.extend(["HARNESS COMMANDS", "", "  For command-specific options and models, run acc help <command>.", ""])
    for family in families:
        lines.append(f"{family.title} — {family.summary}")
        for command in family.commands:
            if command.name in visible_parsers:
                lines.append(f"  {command.name}  {command.role}")
        lines.append("")
    catalogs = tuple(dict.fromkeys(family.model_catalog for family in families if family.model_catalog))
    lines.extend(_render_models_section(catalogs, commands))
    lines.extend(_render_runtime_section({family.kind: agent_types[family.kind] for family in families if family.kind in agent_types}))
    lines.extend(["MANAGEMENT AND INTERNAL COMMANDS", "", "  Use acc help <command> for options and examples.", ""])
    qwen_commands = {"queue", "queue-worker", "process-pending-qwen-interrupts", "lmstudio-log", "lmstudio-status"}
    lines.extend(f"  {name} — {description}" for name, description in MANAGEMENT_COMMANDS.items()
                 if name not in qwen_commands or "qwen" in (available or set()))
    lines.extend(["", "ENVIRONMENT", "", "  Use acc help env for environment variables.", ""])
    print("result=<redacted runtime reference>", file=sys.stderr)
    return lines


def _render_active_models() -> list[str]:
    """Show model flags for authenticated providers and live ACC sessions.

    Parameters: none.
    Returns: reference lines ending with the reasoning selector guide.
    """
    print("parameters=none", file=sys.stderr)
    snapshot = read_current_harness_status()
    providers = snapshot["clis"] if snapshot else {}
    accounts = available_cli_instances(snapshot) if snapshot else {}
    visible = {kind for kind, _ in accounts.values()}
    visible.update(kind for kind in ("vibe", "antigravity")
                   if providers.get(kind, {}).get("available") is True)
    visible.update(row.get("kind") for row in live_wrapped_sessions())
    lines = ["ACTIVE HARNESS MODELS", ""]
    for family in HARNESS_FAMILIES:
        if family.kind not in visible:
            continue
        commands = ", ".join(command.name for command in family.commands)
        lines.append(f"{family.title} — {commands}")
        if family.kind == "codex":
            ids = sorted(number for kind, number in accounts.values() if kind == "codex")
            if ids:
                lines.append("  Accounts: " + ", ".join(f"ca{number}/cx{number}" for number in ids))
        for spec in model_specs(family.model_catalog) if family.model_catalog else ():
            tiers = supported_efforts(family.kind, spec.model)
            flags = ", ".join(f"-{flag}" for flag in (spec.flag, *spec.aliases))
            lines.append(f"  {flags:<24} {spec.label}  [{', '.join(tiers) or 'preset'}]")
        lines.append("")
    lines.extend(["REASONING EFFORT", ""])
    lines.extend(f"  -{effort.suffix:<6} --{effort.name:<8} {effort.description}"
                 for effort in effort_specs())
    lines.extend(["", "  Use a tier listed for the model. Example: aa neonh or aa -neon -h.",
                  "  An effort flag by itself selects the launcher's default model."])
    print(lines, file=sys.stderr)
    return lines
