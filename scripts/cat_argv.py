"""codex-agent-tracker — argv normalization for instances, goals, models and opencode.
"""
#!/usr/bin/python3
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path




def _normalize_codex_instance_argv(
    argv: list[str],
) -> tuple[list[str], str | None, bool]:
    """Rewrite ``cat2`` / ``ca2`` / ``cx2`` / ``cr2`` / ``cac2`` into the family command.

    ``caN`` and its ``cxN`` alias are thin front-ends for ChatGPT account
    instance N so the operator does not have to export ``ACC_CODEX_INSTANCE``.
    The numeric id is returned for the parser to stash on the namespace;
    unknown ids still fail in :func:`resolve_selected_instance` before any
    Codex process starts. Both fresh-launch aliases persist the choice;
    ``crN`` and ``cacN`` override one launch.
    ``catN`` is the launch-free switcher: it becomes ``codex-select N``, which
    persists the login for later plain ``ca`` runs and for a bare ``codex``
    invocation (benchmarks, Harbor jobs) without starting an agent.

    Parameters: argv - raw dispatcher arguments, subcommand first.
    Returns: rewritten arguments, optional account number and persistence flag.
    """
    print("argv=<private command>", file=sys.stderr)
    if not argv:
        print("result=<private command and account>", file=sys.stderr)
        return argv, None, False
    select_match = re.fullmatch(r"cat(\d+)", argv[0])
    if select_match:
        instance_id = select_match.group(1)
        append_log(f"codex instance switch {argv[0]} -> codex-select {instance_id}")
        print("result=<private command and account>", file=sys.stderr)
        return ["codex-select", instance_id, *argv[1:]], None, False
    match = re.fullmatch(r"(ca|cx|cr|cac)(\d+)", argv[0])
    if not match:
        print("result=<private command and account>", file=sys.stderr)
        return argv, None, False
    family, instance_id = match.group(1), match.group(2)
    append_log(
        f"codex instance shortcut {argv[0]} -> {family} "
        f"{ACC_CODEX_INSTANCE_ENV}={instance_id}"
    )
    print("result=<private command and account>", file=sys.stderr)
    return [family, *argv[1:]], instance_id, family in {"ca", "cx"}


def apply_codex_instance_arg(args) -> None:
    """Pin ``ACC_CODEX_INSTANCE`` from a ``ca2``-style parsed command.

    Parameters: args - namespace produced by the shared command parser.
    Returns: None.
    """
    print("args=<private command>", file=sys.stderr)
    instance_id = getattr(args, "codex_account_instance", None)
    if not instance_id:
        print(None, file=sys.stderr)
        return
    selected = resolve_instance(int(instance_id))
    persist = bool(getattr(args, "persist_codex_account_instance", False))
    if persist:
        select_instance(int(instance_id))
    else:
        require_selectable_codex_instance(int(instance_id))
    os.environ[ACC_CODEX_INSTANCE_ENV] = str(instance_id)
    append_log(
        f"applied {ACC_CODEX_INSTANCE_ENV}={instance_id} "
        f"persist={persist} home={selected['home']}"
    )
    print(None, file=sys.stderr)


def _normalize_goal_argv(argv: list[str], parser=None) -> list[str]:
    """Normalize optional supergoal operands before dispatch parsing.

    Parameters: argv - command and raw arguments; parser - optional live root parser.
    Returns: arguments with omitted supergoal operands made explicit.
    """
    print(f"argv=<private command> parser={parser}", file=sys.stderr)
    if not argv:
        print("result=<private command>", file=sys.stderr)
        return argv
    supports_supergoal = False
    if parser is not None:
        subparsers = next(
            (action for action in parser._actions if isinstance(action, argparse._SubParsersAction)),
            None,
        )
        command_parser = subparsers.choices.get(argv[0]) if subparsers is not None else None
        supports_supergoal = bool(
            command_parser is not None and "-sg" in command_parser._option_string_actions
        )
    else:
        supports_supergoal = argv[0] in {
            "va", "vx", "ca", "cx", "aa", "ag", "cap", "cr", "cra", "cac",
            "cca", "ccr", "ccc", "cla", "clr", "clac", "ga", "gr", "gra", "gac",
            "ka", "qa", "qr", "qra", "qac", "oa", "ora", "oac", "na", "nr", "nra", "nac",
            "oca", "ocr", "ocac",
        }
    if not supports_supergoal:
        print("result=<private command>", file=sys.stderr)
        return argv

    normalized: list[str] = []
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg in {"-sg", "--supergoal"}:
            if index + 1 >= len(argv):
                normalized.extend([arg, SUPERGOAL_DEFAULT_PROMPT_TOKEN])
            elif not _looks_like_repo_arg(argv[index + 1]):
                normalized.extend([arg, SUPERGOAL_DEFAULT_PROMPT_TOKEN, *argv[index + 1:]])
                break
            else:
                normalized.append(arg)
        elif arg.startswith("--supergoal="):
            value = arg.split("=", 1)[1]
            if not value or _looks_like_repo_arg(value):
                normalized.append(arg)
            else:
                normalized.extend([arg, SUPERGOAL_DEFAULT_PROMPT_TOKEN, *argv[index + 1:]])
                break
        else:
            normalized.append(arg)
        index += 1
    print("result=<private command>", file=sys.stderr)
    return normalized


def _normalize_model_argv(argv: list[str], parser=None) -> list[str]:
    """Translate leading selectors without consuming prompt or option operands.

    Parameters: argv - dispatcher arguments; parser - root parser, built if absent.
    Returns: arguments with composed selectors expanded to native ACC options.
    """
    print(f"argv=<private command> parser={parser}", file=sys.stderr)
    if not argv:
        print("result=<private command>", file=sys.stderr)
        return argv
    kind = MODEL_FLAG_COMMAND_KINDS.get(argv[0])
    if not kind:
        print("result=<private command>", file=sys.stderr)
        return argv
    parser = parser if parser is not None else _build_parser()
    subparsers = next(action for action in parser._actions if isinstance(action, argparse._SubParsersAction))
    command_parser = subparsers.choices[argv[0]]
    normalized = [argv[0]]
    index = 1
    while index < len(argv):
        value = argv[index]
        if value == "--":
            normalized.extend(argv[index:])
            break
        option = value.split("=", 1)[0]
        action = command_parser._option_string_actions.get(option)
        if action:
            normalized.append(value)
            index += 1
            if action.nargs != 0 and "=" not in value and index < len(argv):
                # All harness value options take one operand (or an optional
                # supergoal operand). Never reinterpret their contents.
                if not argv[index].startswith("-"):
                    normalized.append(argv[index])
                    index += 1
            continue
        combined = resolve_model_effort_flag(kind, value)
        model = resolve_model_flag(kind, value) if value.startswith("-") or kind == "antigravity" else None
        if combined:
            model, effort = combined
            normalized.extend(["--model", model, f"--{effort}"])
        elif model is not None:
            normalized.extend(["--model", model])
        else:
            normalized.extend(argv[index:])
            break
        index += 1
    print("result=<private command>", file=sys.stderr)
    return normalized


def format_opencode_model_arg(model_id: str, variant: str | None) -> str:
    """Format an OpenCode v2 --model operand as provider/model[#variant].

    Parameters: model_id - provider/model identifier; variant - optional OpenCode variant.
    Returns: model selector string accepted by OpenCode v2 mini/run.
    """
    print(f"model_id={model_id} variant={variant}", file=sys.stderr)
    result = acc_native.call(
        None, "opencode_launch", action="model_arg", model=model_id, variant=variant,
    )
    print(result, file=sys.stderr)
    return result


def runtime_selector_args(kind: str, model: str | None, effort: str | None) -> list[str]:
    """Build provider-native selectors from the shared harness and model policies.

    Parameters: kind - runtime key; model - selected upstream id; effort - requested tier or Persistent mode.
    Returns: native model and supported fixed effort or Persistent mode options.
    """
    print(f"kind={kind} model={model} effort={effort}", file=sys.stderr)
    profile = HARNESS_SELECTORS.get(kind)
    result = []
    effective = resolve_effort(kind, model or default_model_for_kind(kind), effort or "")
    if kind == "opencode":
        if model:
            result.extend([profile.model_flag if profile else "--model", format_opencode_model_arg(model, effective)])
        print(result, file=sys.stderr)
        return result
    if model:
        result.extend([profile.model_flag if profile else "-m", model])
    if effective and profile:
        value = f'model_reasoning_effort="{effective}"' if profile.effort_flag == "-c" else effective
        result.extend([profile.effort_flag, value])
    print(result, file=sys.stderr)
    return result


def cmd_vibe_login(args) -> int:
    """Open the dedicated Mistral login window and refresh Vibe usage.
    Parameters: args - parsed zero-operand command.
    Returns: login and refresh status.
    """
    print(f"args={args}", file=sys.stderr)
    from acc_native import native_path

    command = [str(native_path("acc-vibe-usage")), "--login", "--state-dir", str(STATE_DIR)]
    result = subprocess.run(command).returncode
    print(result, file=sys.stderr)
    return result


def cmd_help(args) -> int:
    """Print the full parameter/model reference for every ACC command.

    Args:
        args: Parsed namespace; ``args.topic`` optionally narrows the output to
            one command, runtime kind, ``models``, or ``env``.

    Returns:
        0 always — the reference is informational and never fails the caller.
    """
    from acc_help import render_reference

    topic = getattr(args, "topic", None)
    append_log(f"acc help reference requested (topic={topic or 'all'})")
    print(render_reference(_build_parser(), AGENT_TYPES, topic=topic))
    return 0


def cmd_kitty_guide(args) -> int:
    """Print a compact models/efforts/options tooltip for a Kitty launcher command.

    Parameters: args - parsed namespace with optional pid, text, or command.
    Returns: 0 always; prints empty output when no ACC launcher command is active.
    """
    print(f"args={args}", file=sys.stderr)
    import acc_help

    parser = _build_parser()
    command = (getattr(args, "command_name", None) or "").strip()
    text = getattr(args, "text", None)
    pid = getattr(args, "pid", None)
    if command:
        output = acc_help.render_kitty_command_guide(parser, command)
    elif text is not None:
        output = acc_help.render_kitty_guide_from_text(parser, text)
    elif pid is not None:
        screen = acc_help.read_kitty_screen_text(int(pid))
        output = acc_help.render_kitty_guide_from_text(parser, screen)
    else:
        output = ""
    if output:
        print(output)
    result = 0
    print(result, file=sys.stderr)
    return result


def _supergoal_args(args) -> tuple[str, bool]:
    """Resolve supergoal repository options from parsed arguments."""
    value = getattr(args, "supergoal_repo", "") or ""
    if value == SUPERGOAL_DEFAULT_PROMPT_TOKEN:
        return "", True
    return value, bool(value)


def _lookup_lmstudio_profile_model_key(selected: str) -> str:
    """Look up an LM Studio profile id, command, or model key in the installed catalog.

    Parameters: selected - profile id, command name, or model key to match.
    Returns: matching profile's model_key string, or empty string when not found.
    """
    print(f"selected={selected}", file=sys.stderr)
    if not selected:
        print("", file=sys.stderr)
        return ""
    home = Path.home()
    # The model registry lives in linux_lmstudio_local_agents; fall back to the
    # legacy Agent Command Center path for machines installed before the split.
    catalogs = (
        home / ".config" / "lmstudio-local-agents" / "configs" / "lmstudio" / "model-profiles.json",
        home / ".config" / "agent-command-center" / "configs" / "lmstudio" / "model-profiles.json",
    )
    profiles = None
    for catalog in catalogs:
        try:
            profiles = json.loads(catalog.read_text(encoding="utf-8"))["profiles"]
            break
        except (OSError, ValueError, KeyError):
            continue
    if profiles is None:
        print("", file=sys.stderr)
        return ""
    for profile in profiles:
        if selected in (profile.get("id"), profile.get("command"), profile.get("model_key")):
            resolved = str(profile.get("model_key") or "")
            print(resolved, file=sys.stderr)
            return resolved
    print("", file=sys.stderr)
    return ""


def resolve_lmstudio_model_override(raw: str) -> str:
    """Resolve an explicit LM Studio model env value to its API model key.

    Parameters: raw - profile id, command, or model key from an environment override.
    Returns: catalog model_key when matched, raw verbatim when custom, or empty string.
    """
    print(f"raw={raw}", file=sys.stderr)
    cleaned = (raw or "").strip()
    if not cleaned:
        print("", file=sys.stderr)
        return ""
    resolved = _lookup_lmstudio_profile_model_key(cleaned) or cleaned
    print(resolved, file=sys.stderr)
    return resolved


def persisted_lmstudio_model() -> str:
    """Resolve the model key last selected by the standalone `lmstudio-model` command.

    Parameters: none; reads ~/.config/lm-studio/selected-model and model-profiles.json.
    Returns: persisted profile's model_key string, or empty string when absent.
    """
    print("parameters=none", file=sys.stderr)
    state_file = Path.home() / ".config" / "lm-studio" / "selected-model"
    try:
        selected = state_file.read_text(encoding="utf-8").strip()
    except OSError:
        print("", file=sys.stderr)
        return ""
    resolved = _lookup_lmstudio_profile_model_key(selected)
    print(resolved, file=sys.stderr)
    return resolved


def default_model_for_kind(kind: str) -> str:
    """Read the configured default model identifier for an agent runtime.

    Each provider declares its model env var in :data:`AGENT_TYPES` via the
    ``model_env`` key (``qwen`` uses ``lmstudio_model_env`` for historical
    reasons), so a single lookup covers Codex, OpenRouter (``oa``), NVIDIA
    (``na``), Local/Qwen, API, Claude, Cline, Grok, and OpenCode. Claude Code
    prefers ``CLAUDE_MODEL`` and falls back to its ``settings.json`` model;
    OpenCode falls back to its documented default when its env var is unset.
    """
    try:
        entry = AGENT_TYPES.get(kind, {})
        model_env = entry.get("model_env") or entry.get("lmstudio_model_env")
        if kind == "claude":
            env_model = os.environ.get(model_env, "").strip() if model_env else ""
            if env_model:
                return env_model
            settings_path = Path(AGENT_TYPES["claude"]["codex_home"]) / "settings.json"
            settings = json.loads(settings_path.read_text(encoding="utf-8"))
            return str(settings.get("model") or "")
        if kind == "opencode":
            return os.environ.get(AGENT_TYPES["opencode"]["model_env"], OPENCODE_DEEPSEEK_FLASH_FREE_MODEL)
        if model_env:
            # Prefer the env override; fall back to a shipped model when the
            # runtime defines a no-flag default (e.g. Grok → grok-4.6).
            return os.environ.get(model_env, DEFAULT_MODELS.get(kind, ""))
        if kind in DEFAULT_MODELS:
            return DEFAULT_MODELS[kind]
        config_path = Path(entry.get("codex_home", str(Path.home() / ".codex"))) / "config.toml"
        match = re.search(r'^\s*model\s*=\s*"([^"]+)"', config_path.read_text(encoding="utf-8"), re.MULTILINE)
        return match.group(1) if match else ""
    except Exception:
        return ""


def resolve_codex_default_model(
    model: str | None,
    env: dict[str, str],
) -> str | None:
    """Resolve the no-flag Codex launch to its shared GPT-6.3 Astra default.

    The selected account remains relevant to authentication and rate-limit
    reporting, but no longer changes model selection. Explicit model choices
    always take precedence over the shared default.

    Parameters: model - explicit model selection or None; env - launch environment whose selected account id is used for the default-selection record.
    Returns: explicit model or GPT-6.3 Astra when no model was selected.
    """
    print(
        f"model={model} env[{ACC_CODEX_INSTANCE_ENV}]={env.get(ACC_CODEX_INSTANCE_ENV, '')}",
        file=sys.stderr,
    )
    if model:
        print(model, file=sys.stderr)
        return model
    account = str(env.get(ACC_CODEX_INSTANCE_ENV, "")).strip()
    append_log(
        "codex default model selected "
        f"instance={account or 'default'} model={CODEX_DEFAULT_MODEL}"
    )
    print(CODEX_DEFAULT_MODEL, file=sys.stderr)
    return CODEX_DEFAULT_MODEL
