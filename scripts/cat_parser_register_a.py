"""Bind native command descriptions to the ACC argument parser."""
import sys
import argparse
import os
from pathlib import Path
from programming_prompts import HARNESS_BY_NAME, HARNESS_NAMES, HARNESS_SPECS, ProgrammingPromptError, apply_action as apply_programming_prompt_action, annotate_prompt_with_selected_skills, codex_skill_config_override, skill_in_use
from agent_model_catalog import DEFAULT_MODELS, DEFAULT_EFFORTS, HARNESS_SELECTORS, VIBE_MODELS, vibe_model_environment, effort_specs, normalize_reasoning_effort, MODEL_FLAG_COMMAND_KINDS, OPENCODE_DEEPSEEK_FLASH_FREE_MODEL, format_model_list, is_public_repo_only_model, model_specs, resolve_effort, resolve_model_flag, resolve_model_effort_flag, model_metadata_label, pronounce_decimal_points, supported_efforts


from functools import cache as _registry_cache


@_registry_cache
def _tracker_commands():
    """Load immutable command descriptions once per tracker.
    Parameters: none.
    Returns: native argument definitions indexed by command.
    """
    print("parameters=none", file=sys.stderr)
    from acc_native import call
    commands = call(None, "tracker_commands")
    print("commands=<command metadata>", file=sys.stderr)
    return commands


def _attach_argument(target, definition):
    """Bind Python converters and per-invocation defaults to an option.
    Parameters: target - parser or group; definition - native argument description.
    Returns: None.
    """
    print(f"target={target} definition=<command metadata>", file=sys.stderr)
    options = {key: value.copy() if isinstance(value, list) else value for key, value in definition.items()}
    names = options.pop("names")
    if "type" in options:
        options["type"] = {"int": int, "float": float}[options["type"]]
    if options.get("choices") == "agents":
        options["choices"] = sorted(AGENT_TYPES)
    if options.pop("tuple_choices", False):
        options["choices"] = tuple(options["choices"])
    if options.get("default") == "@active_voice":
        options["default"] = os.environ.get("CODEX__TTS_VOICE", "af_sky")
    elif options.get("default") == "@active_codex_home":
        options["default"] = os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))
    elif options.get("default") == "@codex_home":
        options["default"] = str(Path.home() / ".codex")
    elif options.get("default") == "@claude_model":
        options["default"] = default_model_for_kind("claude") or resolve_model_flag("claude", "opus")
    target.add_argument(*names, **options)
    print(None, file=sys.stderr)


def _add_prompt_harness_flags(parser):
    """Bind the harnesses available to this tracker process.
    Parameters: parser - programming prompt action parser.
    Returns: None.
    """
    print(f"parser={parser}", file=sys.stderr)
    for name in HARNESS_NAMES:
        parser.add_argument(
            f"-{name}", f"--{name}", dest="harnesses", action="append_const",
            const=name, help=f"limit the operation to {HARNESS_BY_NAME[name].title}",
        )
    print(None, file=sys.stderr)


def _attach_options(command, arguments):
    """Bind native argument descriptions to live argparse groups and converters.
    Parameters: command - current parser; arguments - ordered argument descriptions.
    Returns: None.
    """
    print(f"command={command} arguments=<command metadata>", file=sys.stderr)
    for argument in arguments:
        if "flags" in argument:
            fields = argument.copy()
            flags = fields.pop("flags")
            if fields.get("default") == "@codex_effort":
                fields["default"] = DEFAULT_EFFORTS.get("codex", "medium")
            globals()[f"_add_{flags}_flags"](command, **fields)
        elif "group" in argument:
            group = command.add_mutually_exclusive_group(**argument["group"])
            for member in argument["members"]:
                _attach_argument(group, member)
        else:
            _attach_argument(command, argument)
    print(None, file=sys.stderr)


def _command_handler(words, handler):
    """Resolve the current callback without caching dispatcher objects.
    Parameters: words - command path; handler - native or Python target description.
    Returns: dispatcher callback.
    """
    print(f"words={words} handler=<command metadata>", file=sys.stderr)
    if "native" in handler:
        callback = native_command(*words, **{k: tuple(v) for k, v in handler["native"].items()})
    elif handler.get("callback") == "transfer":
        from portable_cli import transfer
        callback = transfer
    elif "callback" in handler:
        callback = globals()[handler["callback"]]
    else:
        callback = globals()["cmd_" + "_".join(words).replace("-", "_")]
    print(callback, file=sys.stderr)
    return callback


def _register_tracker_command(name, sub, spec):
    """Attach a native description to the current dispatcher.
    Parameters: name - command key; sub - subparsers action; spec - ordered command metadata.
    Returns: the configured argparse subparser.
    """
    print(f"name={name} sub={sub} spec=<command metadata>", file=sys.stderr)
    options = spec["parser"]
    if spec.get("environment"):
        command = EnvironmentCommands(sub).add(
            name, options["help"], _command_handler((name,), spec["handler"]),
            aliases=options.get("aliases", ()),
        )
    else:
        command = sub.add_parser(name, **options)
    _attach_options(command, spec.get("arguments", ()))
    if "children" in spec:
        children = command.add_subparsers(**spec["selector"])
        for child in spec["children"]:
            options = {key: child[key] for key in ("help", "aliases") if key in child}
            nested = children.add_parser(child["name"], **options)
            _attach_options(nested, child.get("arguments", ()))
            nested.set_defaults(
                func=_command_handler((name, child["name"]), child), **child.get("defaults", {})
            )
    if "handler" in spec and not spec.get("environment"):
        command.set_defaults(
            func=_command_handler((name,), spec["handler"]), **spec.get("defaults", {})
        )
    print(command, file=sys.stderr)
    return command
