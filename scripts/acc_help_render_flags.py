"""scripts/acc_help.py — render_flags slice.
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




def _flag_rows(
    subparser: argparse.ArgumentParser,
    command_name: str = "",
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Split one command's options into ordinary flags and effort selectors.

    Parameters: subparser - harness argument parser; command_name - optional base launcher command.
    Returns: option and effort reference rows derived from live ParameterSpec entries.
    """
    print(f"subparser={subparser} command_name={command_name}", file=sys.stderr)
    options: list[tuple[str, str]] = []
    efforts: list[tuple[str, str]] = []
    seen_labels: set[str] = set()
    for action in subparser._actions:
        if not action.option_strings or _is_help_action(action):
            continue
        if action.dest == "model" and isinstance(action, argparse._StoreConstAction):
            continue
        spec = agent_parameter_catalog.parameter_spec_for_flag(action.option_strings[0])
        if (
            action.dest in _EFFORT_DESTS
            and isinstance(action, argparse._StoreConstAction)
            and spec is None
        ):
            default = subparser.get_default(action.dest)
            const = getattr(action, "const", None)
            marker = " (default)" if const is not None and const == default else ""
            note = next((item.description for item in effort_specs() if item.name == str(const)), "")
            description = f"{const}{marker}" + (f" — {note}" if note else "")
            efforts.extend((option, description) for option in action.option_strings)
            continue
        label = spec.label if spec is not None else _option_label(action)
        doc = spec.description if spec is not None else (action.help or "")
        options.append((label, doc))
        seen_labels.add(label)
    trailing_specs = agent_parameter_catalog.trailing_parameter_specs_for_command(
        command_name,
        allow_trailing_title=bool(getattr(subparser, "acc_trailing_title", False)),
    )
    for spec in trailing_specs:
        if spec.label not in seen_labels:
            options.append((spec.label, spec.description))
            seen_labels.add(spec.label)
    _reference_result = options, efforts
    print(_reference_result, file=sys.stderr)
    return _reference_result


def _render_command(name: str, role: str, subparser: argparse.ArgumentParser) -> list[str]:
    """Render one harness command: its role, options, efforts, and models.

    Parameters: name - frontend command name; role - frontend operation description; subparser - harness argument parser.
    Returns: rendered reference lines.
    """
    print(f"name={name} role={role} subparser={subparser}", file=sys.stderr)
    lines = [f"  {name}  {role}"]

    positional = [
        action for action in subparser._actions if not action.option_strings
    ]
    if positional:
        note = (
            "joined; /goal-prefixed by default (-ng opts out)"
            if subparser.get_default("goal") is not None
            else "joined and forwarded verbatim"
        )
        lines.extend(_wrap("prompt:", [f"PROMPT... (multi-word; {note})"]))

    options, efforts = _flag_rows(subparser, command_name=name)
    lines.extend(_render_rows("options:", options))
    lines.extend(_render_rows("effort:", efforts))

    family = _family_for_command(name)
    catalog_kind = (
        subparser.get_default("model_catalog")
        or MODEL_FLAG_COMMAND_KINDS.get(name, "")
        or (family.model_catalog if family is not None else "")
    )
    if catalog_kind:
        rows = [
            (f"-{spec.flag}", f"{spec.label} ({spec.model})".strip())
            for spec in model_specs(catalog_kind)
        ]
        lines.extend(_render_rows("models:", rows))
        lines.append(
            f"        (aliases and exact ids: MODELS / {catalog_kind})"
        )
        suffixes = "/".join(spec.suffix for spec in effort_specs())
        lines.append(f"        selectors: MODEL_ALIAS + EFFORT_SUFFIX ({suffixes}); bare or single-dash, before PROMPT")
    elif [action.dest for action in subparser._actions].count("model") == 1:
        lines.extend(
            _render_rows("models:", [("--model ID", "no shortcut flags for this runtime")])
        )
    lines.append("")
    _reference_result = lines
    print(_reference_result, file=sys.stderr)
    return _reference_result
