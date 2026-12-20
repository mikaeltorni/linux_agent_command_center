"""codex-agent-tracker — codex subcommand classification and raw launch.
"""
import os
import re
import sys




CODEX_FAMILY_KINDS = frozenset({"codex", "qwen", "api", "openrouter", "nvidia"})
# Subcommands that open their own TUI and so remain tracked terminal sessions.
CODEX_INTERACTIVE_SUBCOMMANDS = frozenset({"resume", "fork", "agents", "cloud"})
CODEX_SUBCOMMANDS = frozenset({
    "agents", "exec", "e", "review", "login", "logout", "mcp", "plugin",
    "app-server", "remote-control", "completion", "update", "doctor",
    "sandbox", "debug", "apply", "a", "resume", "queue", "archive", "delete",
    "migrate-rollouts", "unarchive", "fork", "cloud", "exec-server",
    "features", "help",
})
CODEX_VALUE_OPTIONS = frozenset({
    "-c", "--config", "--enable", "--disable", "--remote",
    "--remote-auth-token-env", "-m", "--model", "--local-provider",
    "-p", "--profile", "-s", "--sandbox", "-C", "--cd", "--add-dir",
    "-a", "--ask-for-approval",
})
CODEX_MULTI_VALUE_OPTIONS = frozenset({"-i", "--image"})


def _codex_subcommand(command: list[str]) -> str:
    """Return the Codex subcommand selected by a native argv.

    Parameters: command - native argv including its executable at position 0.
    Returns: the subcommand name, or "" for a prompt/TUI launch. Option values
        are skipped, and ``--`` or a non-subcommand positional ends the search.
    """
    print(f"command={command}", file=sys.stderr)
    args = command[1:]
    index = 0
    subcommand = ""
    while index < len(args):
        argument = args[index]
        if argument == "--":
            break
        if argument in CODEX_MULTI_VALUE_OPTIONS:
            index += 1
            while index < len(args) and not args[index].startswith("-"):
                index += 1
            continue
        if argument.startswith("-"):
            index += 2 if argument in CODEX_VALUE_OPTIONS else 1
            continue
        if argument in CODEX_SUBCOMMANDS:
            subcommand = argument
        break
    print(subcommand, file=sys.stderr)
    return subcommand


def _is_noninteractive_codex_command(kind: str, command: list[str]) -> bool:
    """Return whether a Codex-family argv is a headless management command.

    Installers and scripts call ``codex plugin list --json``, ``codex login``
    or ``codex exec`` and read their output; giving each one a tracked tmux
    pane in a new terminal window opens a window per call.

    Parameters: kind - ACC agent kind; command - native argv.
    Returns: True for a subcommand other than the interactive TUIs.
    """
    print(f"kind={kind} command={command}", file=sys.stderr)
    subcommand = _codex_subcommand(command) if kind in CODEX_FAMILY_KINDS else ""
    headless = bool(subcommand) and subcommand not in CODEX_INTERACTIVE_SUBCOMMANDS
    print(headless, file=sys.stderr)
    return headless


def _has_explicit_codex_model(command: list[str]) -> bool:
    """Return whether raw Codex argv selects a model or model-bearing profile.

    Args:
        command: Native argv including its executable at position zero.

    Returns:
        True when model/profile flags or a ``model=`` config override occurs
        before ``--``; prompt text after the separator is ignored.
    """
    args = command[1:]
    for index, argument in enumerate(args):
        if argument == "--":
            break
        if argument in {"-m", "--model", "--profile"}:
            return True
        if argument.startswith(("-m=", "--model=", "--profile=")):
            return True
        if argument in {"-c", "--config"} and index + 1 < len(args):
            if re.match(r"^model\s*=", args[index + 1]):
                return True
        if argument.startswith(("-cmodel=", "--config=model=")):
            return True
    return False


def cmd_raw_launch(args) -> int:
    """Route a native provider wrapper through ACC's normal tmux launch path.

    Raw commands such as ``codex``, ``qwen``, ``openr``, and ``nvi`` retain
    their exact native argv.  Their generated wrappers call this command only
    before the first execution; the marker prevents a direct fallback or the
    command recreated inside tmux from dispatching recursively.
    """
    kind = str(args.kind or "").strip()
    command = list(args.command or [])
    while command and command[0] == "--":
        command.pop(0)
    if not command:
        print("raw-launch requires an agent command.", file=sys.stderr)
        return 2
    if kind not in AGENT_TYPES:
        print(f"raw-launch does not support agent kind '{kind}'.", file=sys.stderr)
        return 2
    if _is_informational_agent_command(command) or _is_noninteractive_codex_command(
        kind, command
    ):
        # Re-enter the installed provider wrapper with both recursion and
        # lifecycle tracking disabled. Suppression also protects native hooks
        # that may fire while printing diagnostic information.
        env = dict(os.environ)
        env["AGENT_COMMAND_CENTER_RAW_LAUNCH"] = "1"
        env["CODEX_AGENT_SKIP_TRACKER"] = "1"
        env["ATTS_SUPPRESS_ANNOUNCEMENTS"] = "1"
        append_log(
            f"raw-launch bypassed lifecycle for non-interactive command "
            f"kind={kind} command={shell_join(command)}"
        )
        os.execvpe(command[0], command, env)
        return 127
    project_path = resolve_project_root(os.getcwd())
    project_name = human_project_name(project_path)
    with locked_state() as state:
        instance = active_project_instance_number(state, project_path, kind)
    try:
        env = agent_metadata_env(kind, project_path, project_name, instance)
    except CodexInstanceError as exc:
        append_log(f"codex instance select failed: {exc}")
        print(f"acc: {exc}", file=sys.stderr)
        return 2
    if kind == "codex" and not _has_explicit_codex_model(command):
        selected_model = resolve_codex_default_model(None, env)
        if selected_model:
            command[1:1] = ["-m", selected_model]
            env["CODEX_AGENT_MODEL_NAME"] = model_metadata_label(kind, selected_model)
    # This is inherited by the native wrapper after session-exec and also makes
    # the direct no-tmux fallback safe: it must execute its runtime, not invoke
    # raw-launch again.
    env["AGENT_COMMAND_CENTER_RAW_LAUNCH"] = "1"
    append_log(f"raw-launch kind={kind} command={shell_join(command)}")
    exec_agent_command(kind, project_path, env, command)
    return 127
