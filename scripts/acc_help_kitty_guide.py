"""scripts/acc_help.py — kitty_guide slice.
"""
from __future__ import annotations


import argparse
import re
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




def _normalize_launcher_command(command: str) -> tuple[str, str | None]:
    """Normalize a numbered ACC launcher command into its base parser command and instance suffix.

    Parameters: command - raw command token typed in the shell.
    Returns: tuple of (base_command, instance_number_or_None).
    """
    print(f"command={command}", file=sys.stderr)
    raw = (command or "").strip()
    codex_match = re.fullmatch(r"(ca|cx|cr|cac)(\d+)", raw)
    if codex_match:
        result = (codex_match.group(1), codex_match.group(2))
        print(result, file=sys.stderr)
        return result
    vibe_match = re.fullmatch(r"(va|vx)([1-9])", raw)
    if vibe_match:
        result = (vibe_match.group(1), vibe_match.group(2))
        print(result, file=sys.stderr)
        return result
    result = (raw, None)
    print(result, file=sys.stderr)
    return result


def _default_model_for_kind(kind: str) -> str:
    """Return the configured default model id for one harness kind.

    Parameters: kind - harness kind identifier.
    Returns: default model id string, or an empty string when none is configured.
    """
    print(f"kind={kind}", file=sys.stderr)
    if kind == "vibe":
        result = VIBE_DEFAULT_MODEL[2]
    elif kind == "antigravity" and ANTIGRAVITY_MODELS:
        result = ANTIGRAVITY_MODELS[0].model
    else:
        result = DEFAULT_MODELS.get(kind, "")
    print(result, file=sys.stderr)
    return result


def render_kitty_command_guide(
    parser: argparse.ArgumentParser,
    command_name: str,
    typed_tokens: tuple[str, ...] | list[str] = (),
) -> str:
    """Render a compact tooltip of models, reasoning efforts, and options for one ACC command.

    Thin wrapper delegating to _render_kitty_command_guide_impl.
    Parameters: parser, command_name, typed_tokens.
    Returns: the _render_kitty_command_guide_impl result.
    """
    print(f"parser={parser}, command_name={command_name}, typed_tokens={typed_tokens}", file=sys.stderr)
    _result = _render_kitty_command_guide_impl(parser, command_name, typed_tokens)
    print(_result, file=sys.stderr)
    return _result

def _render_kitty_command_guide_impl(
    parser: argparse.ArgumentParser,
    command_name: str,
    typed_tokens: tuple[str, ...] | list[str] = (),
) -> str:
    """Render a compact tooltip of models, reasoning efforts, and options for one ACC command.

    Parameters: parser - live dispatcher parser; command_name - typed launcher command;
        typed_tokens - optional trailing tokens already typed on the command line.
    Returns: formatted tooltip text, or an empty string when command_name is not an ACC launcher.
    """
    print(f"parser={parser} command_name={command_name} typed_tokens={typed_tokens}", file=sys.stderr)
    subparsers = _subparsers(parser)
    base_command, instance_id = _normalize_launcher_command(command_name)
    family = _family_for_command(base_command)
    subparser = subparsers.get(base_command)
    if family is None or subparser is None:
        print("", file=sys.stderr)
        return ""

    suffix_by_effort = {spec.name: spec.suffix for spec in effort_specs()}
    catalog_kind = (
        subparser.get_default("model_catalog")
        or MODEL_FLAG_COMMAND_KINDS.get(base_command, "")
        or family.model_catalog
        or (family.kind if model_specs(family.kind) else "")
    )
    specs = model_specs(catalog_kind) if catalog_kind else ()
    default_model = _default_model_for_kind(family.kind)
    selected_model = None
    if catalog_kind:
        for token in typed_tokens:
            if not token.startswith("-"):
                continue
            resolved = resolve_model_flag(catalog_kind, token)
            if resolved is not None:
                selected_model = resolved
                break
            composed = resolve_model_effort_flag(catalog_kind, token)
            if composed is not None:
                selected_model = composed[0]
                break

    account_note = ""
    if instance_id:
        account_note = f" · account {instance_id}" if family.kind == "codex" else f" · slot {instance_id}"
    lines = [f"{command_name} — {family.title}{account_note}"]

    if specs:
        lines.append("")
        lines.append("Models & reasoning efforts")
        first_alias = ""
        for spec in specs:
            efforts = supported_efforts(family.kind, spec.model)
            if efforts:
                effort_text = "/".join(suffix_by_effort.get(name, name) for name in efforts)
            else:
                effort_text = "no reasoning"
            aliases = [f"-{alias}" for alias in spec.aliases]
            if not first_alias and spec.aliases:
                first_alias = spec.aliases[0]
            alias_part = f" ({', '.join(aliases)})" if aliases else ""
            is_default = bool(default_model and spec.resolved_id == default_model)
            is_selected = bool(selected_model and spec.resolved_id == selected_model)
            marker = "▸ " if is_selected else "  "
            default_tag = " [default]" if is_default else ""
            lines.append(f"{marker}-{spec.flag}{alias_part}  ·  {spec.label}{default_tag}  [{effort_text}]")
        if family.kind != "vibe":
            example_alias = first_alias or specs[0].flag
            example_suffix = suffix_by_effort.get(
                (supported_efforts(family.kind, specs[0].model) or ("high",))[-1],
                "h",
            )
            lines.append(f"  Shorthand: -<model><effort> (e.g. -{example_alias}{example_suffix})")

    options, efforts = _flag_rows(subparser, command_name=base_command)
    if efforts:
        seen_tiers: list[str] = []
        effort_parts: list[str] = []
        default_effort = subparser.get_default("reasoning_effort") or DEFAULT_EFFORTS.get(family.kind)
        for flag, desc in efforts:
            tier = desc.split(" ", 1)[0].strip()
            if tier in seen_tiers:
                continue
            seen_tiers.append(tier)
            suffix = suffix_by_effort.get(tier, flag.lstrip("-"))
            marker = " (default)" if tier == default_effort or "(default)" in desc else ""
            effort_parts.append(f"-{suffix} {tier}{marker}")
        lines.append("")
        lines.append("Reasoning: " + "  ·  ".join(effort_parts))

    if options:
        lines.append("")
        lines.append("Options")
        for label, description in options:
            short_desc = description.split(";", 1)[0].strip() if description else ""
            lines.append(f"  {label:<22} {short_desc}".rstrip())

    result = "\n".join(lines).rstrip()
    print(f"lines={len(lines)}", file=sys.stderr)
    return result


def render_kitty_guide_from_text(
    parser: argparse.ArgumentParser,
    screen_text: str,
) -> str:
    """Parse a Kitty screen capture and render the matching ACC launcher tooltip.

    Parameters: parser - live dispatcher parser; screen_text - visible Kitty terminal text.
    Returns: formatted tooltip text, or an empty string if no ACC launcher command is active.
    """
    print(f"parser={parser} screen_text_len={len(screen_text or '')}", file=sys.stderr)
    tokens = extract_kitty_command_tokens(screen_text)
    if not tokens:
        print("", file=sys.stderr)
        return ""
    result = render_kitty_command_guide(parser, tokens[0], tokens[1:])
    print(f"len={len(result)}", file=sys.stderr)
    return result
