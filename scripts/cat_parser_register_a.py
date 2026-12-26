"""codex-agent-tracker — subparser registration helpers, first half (session, transfer, management commands).
"""

import sys
import argparse
import os
from pathlib import Path
from programming_prompts import HARNESS_BY_NAME, HARNESS_NAMES, HARNESS_SPECS, ProgrammingPromptError, apply_action as apply_programming_prompt_action, annotate_prompt_with_selected_skills, codex_skill_config_override, skill_in_use
from agent_model_catalog import DEFAULT_MODELS, DEFAULT_EFFORTS, HARNESS_SELECTORS, VIBE_MODELS, vibe_model_environment, effort_specs, normalize_reasoning_effort, MODEL_FLAG_COMMAND_KINDS, OPENCODE_DEEPSEEK_FLASH_FREE_MODEL, format_model_list, is_public_repo_only_model, model_specs, resolve_effort, resolve_model_flag, resolve_model_effort_flag, model_metadata_label, pronounce_decimal_points, supported_efforts


from functools import cache as _registry_cache, partial as _bind_partial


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
    if options.get("default") == "@codex_home":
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


def _bind_handler(command, words, handler, defaults):
    """Resolve the current callback without caching any dispatcher objects.
    Parameters: command - configured parser; words - command path; handler - target description; defaults - namespace defaults.
    Returns: None.
    """
    print(f"command={command} words={words} handler=<command metadata> defaults=<command metadata>", file=sys.stderr)
    if "native" in handler:
        callback = native_command(*words, **{k: tuple(v) for k, v in handler["native"].items()})
    elif "callback" in handler:
        callback = globals()[handler["callback"]]
    else:
        callback = globals()["cmd_" + "_".join(words).replace("-", "_")]
    command.set_defaults(func=callback, **defaults)
    print(None, file=sys.stderr)


def _register_tracker_command(name, sub, parser):
    """Attach the native command definition to the current dispatcher.
    Parameters: name - command key; sub - subparsers action; parser - root parser.
    Returns: the configured argparse subparser.
    """
    print(f"name={name} sub={sub} parser={parser}", file=sys.stderr)
    spec = _tracker_commands()[name]
    command = sub.add_parser(name, **spec["parser"])
    _attach_options(command, spec.get("arguments", ()))
    if "children" in spec:
        children = command.add_subparsers(**spec["selector"])
        for child in spec["children"]:
            options = {key: child[key] for key in ("help", "aliases") if key in child}
            nested = children.add_parser(child["name"], **options)
            _attach_options(nested, child.get("arguments", ()))
            _bind_handler(nested, (name, child["name"]), child, child.get("defaults", {}))
    if "handler" in spec:
        _bind_handler(command, (name,), spec["handler"], spec.get("defaults", {}))
    print(command, file=sys.stderr)
    return command


_register_start_parser = _bind_partial(_register_tracker_command, 'start')
_register_finish_parser = _bind_partial(_register_tracker_command, 'finish')
_register_window_wait_parser = _bind_partial(_register_tracker_command, 'w')
_register_shutdown_parser = _bind_partial(_register_tracker_command, 'request-shutdown')
_register_model_status_parser = _bind_partial(_register_tracker_command, 'model-status')
_register_voice_parser = _bind_partial(_register_tracker_command, 'voice')
_register_announce_parser = _bind_partial(_register_tracker_command, 'announce')
_register_clarify_parser = _bind_partial(_register_tracker_command, 'clarify')


def _register_title_parser(sub, parser):
    """Register the 'title' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new title subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    title = sub.add_parser("title", help="summarize a prompt and set the terminal title")
    title.add_argument("--prompt", required=True)
    title.add_argument("--project-path", default="")
    title.add_argument("--codex-home", default="")
    title.add_argument("--kitty-window-id", default="")
    title.add_argument("--kitty-listen-on", default="")
    title.add_argument("--kitty-pid", default="")
    title.add_argument("--terminal-device", default="")
    title.add_argument("--feature-key", default="")
    title.add_argument("--kind", default="")
    title.set_defaults(func=cmd_title)

    silent = EnvironmentCommands(sub).add("silent", "mute or unmute ACC announcements", native_command("silent", values=("action",), options=("voice", "codex_home")), aliases=("sil",))
    silent.add_argument(
        "action",
        nargs="?",
        choices=["on", "off", "toggle", "status"],
        default="toggle",
    )
    silent.add_argument("--voice", default=os.environ.get("CODEX__TTS_VOICE", "af_sky"))
    silent.add_argument(
        "--codex-home",
        default=os.environ.get("CODEX_HOME", str(Path.home() / ".codex")),
    )

    speed = EnvironmentCommands(sub).add("speed", "read or set announcement speed multiplier", native_command("speed", values=("value",)), aliases=("sp",))
    speed.add_argument("value", nargs="?", default=None, help="positive speed multiplier, or status")

    volume = EnvironmentCommands(sub).add("volume", "read or set announcement volume percentage", native_command("volume", values=("value",)), aliases=("vol",))
    volume.add_argument("value", nargs="?", default=None, help="positive volume percentage, or status")
    print(title, file=sys.stderr)
    return title


_register_programming_prompts_parser = _bind_partial(_register_tracker_command, 'pp')


_register_session_exec_parser = _bind_partial(_register_tracker_command, 'session-exec')
_register_raw_launch_parser = _bind_partial(_register_tracker_command, 'raw-launch')
_register_capture_runtime_parser = _bind_partial(_register_tracker_command, 'capture-runtime-session-id')
_register_reassert_title_parser = _bind_partial(_register_tracker_command, 'reassert-session-title')


def _register_sessions_parser(sub, parser):
    """Register the 'sessions' subparser, nested subparsers, options and defaults.

    Thin wrapper delegating to __register_sessions_parser_impl.
    Parameters: sub, parser.
    Returns: the __register_sessions_parser_impl result.
    """
    print(f"sub={sub}, parser={parser}", file=sys.stderr)
    _result = __register_sessions_parser_impl(sub, parser)
    print(_result, file=sys.stderr)
    return _result

__register_sessions_parser_impl = _bind_partial(_register_tracker_command, 'sessions')


def _register_transfer_parser(sub, parser):
    """Register the 'transfer' subparser, nested subparsers, options and defaults.

    Thin wrapper delegating to __register_transfer_parser_impl.
    Parameters: sub, parser.
    Returns: the __register_transfer_parser_impl result.
    """
    print(f"sub={sub}, parser={parser}", file=sys.stderr)
    _result = __register_transfer_parser_impl(sub, parser)
    print(_result, file=sys.stderr)
    return _result

__register_transfer_parser_impl = _bind_partial(_register_tracker_command, 'transfer')
_register_transfer_menu_parser = _bind_partial(_register_tracker_command, 'transfer-menu')
_register_transfer_window_parser = _bind_partial(_register_tracker_command, 'transfer-window')
_register_copy_window_parser = _bind_partial(_register_tracker_command, 'copy-window')
_register_prompt_history_parser = _bind_partial(_register_tracker_command, 'prompt-history')


_register_parser_ca_parser = _bind_partial(_register_tracker_command, 'ca')


def _register_parser_aa_parser(sub, parser):
    """Register the 'parser_aa' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_aa subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_aa = sub.add_parser("aa", aliases=["ag"], add_help=False, help="launch Google Antigravity")
    parser_aa.add_argument("--help", action="help")
    parser_aa.add_argument("--model")
    parser_aa.add_argument("--effort", dest="reasoning_effort",
                           choices=HARNESS_SELECTORS["antigravity"].efforts)
    for effort in effort_specs():
        if effort.name in HARNESS_SELECTORS["antigravity"].efforts:
            parser_aa.add_argument(f"-{effort.suffix}", f"--{effort.name}",
                                   dest="reasoning_effort", action="store_const", const=effort.name)
    _add_image_flags(parser_aa)
    _add_goal_flags(parser_aa)
    _add_note_flags(parser_aa)
    parser_aa.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_aa.set_defaults(func=cmd_launch_antigravity)
    print(parser_aa, file=sys.stderr)
    return parser_aa


def _register_parser_va_parser(sub, parser):
    """Register the 'parser_va' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_va subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_va = sub.add_parser("va", aliases=["vx"], add_help=False)
    parser_va.add_argument("--help", action="help")
    _add_goal_flags(parser_va)
    _add_note_flags(parser_va)
    _add_image_flags(parser_va)
    parser_va.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
    vibe_models = parser_va.add_mutually_exclusive_group()
    vibe_models.add_argument("--model", default="", help="Vibe model alias (VIBE_ACTIVE_MODEL)")
    for flag, label, alias, _, levels, _vision in VIBE_MODELS:
        vibe_models.add_argument(flag, dest="model", action="store_const", const=alias,
                                 help=f"{label} ({alias}), thinking: {', '.join(levels)}")
    vibe_efforts = parser_va.add_mutually_exclusive_group()
    for effort in effort_specs():
        if any(effort.name in levels for *_, levels, _vision in VIBE_MODELS):
            vibe_efforts.add_argument(*effort.flags, dest="reasoning_effort", action="store_const",
                                      const=effort.name, help=f"use {effort.name} thinking with a supported Vibe model")
    parser_va.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_va.set_defaults(func=cmd_launch_vibe)
    print(parser_va, file=sys.stderr)
    return parser_va


def _register_parser_cap_parser(sub, parser):
    """Register the 'parser_cap' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_cap subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_cap = sub.add_parser("cap", add_help=False)
    parser_cap.add_argument("--help", action="help")
    _add_goal_flags(parser_cap, include_no_skills=False)
    parser_cap.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
    parser_cap.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_cap.set_defaults(func=cmd_copy_prompt)
    print(parser_cap, file=sys.stderr)
    return parser_cap


_register_parser_codex_select_parser = _bind_partial(_register_tracker_command, 'codex-select')


def _register_rate_limit_start_parser(sub, parser):
    """Register the 'rate_limit_start' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new rate_limit_start subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    rate_limit_start = sub.add_parser(
        "s",
        help="refresh harnesses and probe Codex accounts with idle rate-limit windows",
    )
    rate_limit_start.add_argument("--automatic", action="store_true", help="check for expired or idle Codex and Antigravity windows without active work")
    _add_note_flags(rate_limit_start)
    rate_limit_start.set_defaults(func=native_command("s", flags=("automatic",)))
    print(rate_limit_start, file=sys.stderr)
    return rate_limit_start


_register_parser_oa_parser = _bind_partial(_register_tracker_command, 'oa')
