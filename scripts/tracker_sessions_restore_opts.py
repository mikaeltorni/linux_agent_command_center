"""tracker_sessions.py — per-harness restore options, model/reasoning restore and build_restore_command.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call
from agent_model_catalog import CODEX_STATUS_EFFORTS, model_specs
from session_worktree import (
    latest_codex_effort_checkpoint,
    latest_worktree_for_kind,
    linked_worktrees_for_kind,
    linked_worktree_root,
    workflow_review_worktrees,
    vibe_projection_checkpoint,
    with_worktree_count_mark,
)




_MODEL_VALUE_FLAGS = frozenset(
    {
        "--model",
        "-m",
        "--effort",
        "--thinking",
        "-c",
        "--id",
        "--prompt",
        "--permission-mode",
        "--session-id",
        "--variant",
        "--session",
    }
)


def _repair_launch_command_order(command: list[str]) -> list[str]:
    """Move a misplaced executable back to the front of a stored launch argv.

    A historical bug (fixed in :func:`_prompt_index_in_launch_command`) inserted
    the observed model *before* argv[0] for bare launches, leaving corrupt rows
    like ``['-m', 'gpt-5', '/home/mk/.local/bin/codex']`` in the registry. Those
    sessions can no longer be reopened because the executable gets stripped as if
    it were the prompt. Detect a leading flag and rotate the first standalone
    (non-flag, non-flag-value) token — the executable — back to the front so the
    resume argv is rebuilt correctly without rewriting the registry on disk.
    Parameters: command - saved launch arguments.
    Returns: arguments with the executable first when identifiable.
    """
    print("command=<redacted>", file=sys.stderr)
    if len(command) < 2 or not command[0].startswith("-"):
        print("result=<redacted argv>", file=sys.stderr)
        return list(command)
    for index, value in enumerate(command):
        if value.startswith("-"):
            continue
        if index > 0 and command[index - 1] in _MODEL_VALUE_FLAGS:
            continue
        print("result=<redacted argv>", file=sys.stderr)
        return [command[index], *command[:index], *command[index + 1:]]
    print("result=<redacted argv>", file=sys.stderr)
    return list(command)


def _strip_model_flags(command: list[str]) -> list[str]:
    """Drop every ``-m``/``--model <value>`` pair from an argv.

    Used for LAUNCHER_MODEL_KINDS on resume: their wrapper re-injects the model,
    so any model flag carried over from the stored launch argv would duplicate it.
    Parameters: command - saved launch arguments.
    Returns: arguments without model overrides.
    """
    print("command=<redacted>", file=sys.stderr)
    result: list[str] = []
    skip_next = False
    for value in command:
        if skip_next:
            skip_next = False
            continue
        if value in {"--model", "-m"}:
            skip_next = True
            continue
        result.append(value)
    print("result=<redacted argv>", file=sys.stderr)
    return result


def _strip_flag_values(command: list[str], flags: frozenset[str]) -> list[str]:
    """Drop each named option and its following value from ``command``.
    Parameters: command - saved arguments, flags - options to remove.
    Returns: arguments without selected option pairs.
    """
    print(f"command=<redacted> flags={flags}", file=sys.stderr)
    result: list[str] = []
    skip_next = False
    for value in command:
        if skip_next:
            skip_next = False
            continue
        if value in flags:
            skip_next = True
            continue
        result.append(value)
    print("result=<redacted argv>", file=sys.stderr)
    return result


def cline_storage_options(command: list[str]) -> tuple[list[str], dict[str, str]]:
    """Parse Cline storage options and take the native selector out of the restore prefix.

    Parameters: command - saved native Cline argv including the executable.
    Returns: argv with joined storage options and no native selector, plus parsed values.
    """
    print(f"command=<redacted>", file=sys.stderr)
    options = {}
    normalized = command[:1]
    index = 1
    while index < len(command):
        argument = command[index]
        if argument == "--":
            normalized.extend(command[index:])
            break
        flag, equals, value = argument.partition("=")
        flag = "--cwd" if flag == "-c" else flag
        if flag in {"--config", "--data-dir", "--cwd", "--id"}:
            if not equals and index + 1 < len(command) and not command[index + 1].startswith("-"):
                index += 1
                value = command[index]
            if value:
                options[flag] = value.strip()
                argument = f"{flag}={value}"
        if flag != "--id":
            normalized.append(argument)
        index += 1
    result = (normalized, options)
    print("result=<redacted argv>", file=sys.stderr)
    return result



def antigravity_restore_options(command: list[str]) -> tuple[list[str], str]:
    """Parse saved Antigravity flags for interactive conversation restore.

    Parameters: command - saved launcher arguments including the executable.
    Returns: interactive launch options and the explicit conversation ID, if present.
    """
    print(f"command={object.__repr__(command)}", file=sys.stderr)
    selectors = {"--conversation", "--resume", "-r"}
    from antigravity_images import INITIAL_IMAGES_OPTION

    startup_prompts = {"--prompt-interactive", "-i", "--prompt", "--print", "-p",
                       INITIAL_IMAGES_OPTION.removesuffix("=")}
    print_options = {"--input-format", "--output-format", "--json-schema", "--print-timeout"}
    valued_options = selectors | startup_prompts | print_options | {
        "--add-dir", "--agent", "--effort", "--log-file", "--mode", "--model",
        "--project", "--settings", "-m",
    }
    prefix = command[:1]
    selected = ""
    index = 1
    while index < len(command):
        argument = command[index]
        if argument == "--" or not argument.startswith("-"):
            break
        flag, equals, value = argument.partition("=")
        options = [argument]
        if flag in valued_options and not equals and index + 1 < len(command):
            index += 1
            value = command[index]
            options.append(value)
        if flag in selectors:
            selected = value
        elif flag not in startup_prompts | print_options | {
            "--continue", "-c", "--new-project", "--disable-slash-commands",
        }:
            prefix.extend(options)
        index += 1
    result = (prefix, selected)
    print("result=<redacted argv>", file=sys.stderr)
    return result


def claude_resume_options(command: list[str]) -> tuple[list[str], str]:
    """Extract an exact Claude resume UUID and remove its selector from saved argv.

    Parameters: command - native Claude command with its executable and options.
    Returns: original argv and an empty ID, or argv with the exact selector removed and its UUID.
    """
    print(f"command={object.__repr__(command)}", file=sys.stderr)
    end = command.index("--", 1) if "--" in command[1:] else len(command)
    result = (command, "")
    if "--fork-session" not in command[1:end]:
        for index in range(1, end):
            flag, joined, value = command[index].partition("=")
            if flag not in {"--resume", "-r"}:
                continue
            stop = min(end, index + (1 if joined else 2))
            selected = value if joined else command[index + 1] if stop > index + 1 else ""
            if re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", selected):
                result = (command[:index] + command[stop:], selected)
            break
    print((object.__repr__(result[0]), result[1]), file=sys.stderr)
    return result


def _vibe_restore_prefix(command: list[str], *, exact_resume: bool) -> list[str]:
    """Keep the Vibe executable and persistent options for interactive restore.

    Parameters: command - nonempty Vibe argv from the session registry;
        exact_resume - whether a native session id selects the saved checkout.
    Returns: executable and reusable options without saved prompts or session selectors,
        and without worktree creation for an exact resume.
    """
    print(f"command=<redacted> exact_resume={exact_resume}", file=sys.stderr)
    executable, *arguments = command
    result = [executable]
    omitted = {"-c", "--continue", "--resume", "-p", "--prompt", "--prompt-file"}
    if exact_resume:
        omitted.add("--worktree")
    required_value = {
        "--workdir", "--output", "--max-turns", "--max-price", "--max-tokens",
        "--time-limit", "--prompt-file", "--system-prompt-file", "--output-dir",
        "--agent", "--approval-policy", "--model", "--thinking", "--enabled-tools",
        "--disabled-tools", "--add-dir", "--agent-socket",
    }
    optional_value = {"--resume", "-p", "--prompt", "--worktree"}
    pending_option = ""
    for argument in arguments:
        if argument == "--":
            break
        if pending_option and (pending_option in required_value or not argument.startswith("-")):
            if pending_option not in omitted:
                result.append(argument)
            pending_option = ""
            continue
        pending_option = ""
        if not argument.startswith("-"):
            continue
        option, assigned, _ = argument.partition("=")
        if option.startswith("-p") and option != "-p":
            continue
        if not assigned and (option in required_value or option in optional_value):
            pending_option = option
        if option not in omitted:
            result.append(argument)
    print("result=<redacted argv>", file=sys.stderr)
    return result


def _saved_vibe_transfer_command(entry: dict[str, Any]) -> list[str]:
    """Identify a saved fresh Vibe transfer that can be retried on request.

    Parameters: entry - Vibe registry row without a resolved conversation.
    Returns: original interactive transfer argv, or an empty list.
    """
    print(f"entry={object.__repr__(entry)}", file=sys.stderr)
    command = list(entry.get("launch_command") or [])
    prompt = str(entry.get("copy_prompt") or "")
    result = []
    if (
        not entry.get("runtime_session_id")
        and not entry.get("vibe_transcript_path")
        and TRANSFER_SESSION_TAG in (entry.get("session_tags") or ())
        and (entry.get("launch_env") or {}).get(ACC_TRANSFER_SOURCE_TMUX_ENV)
        and len(command) >= 2
        and prompt
        and command[-1].startswith(prompt)
        and _vibe_restore_prefix(command, exact_resume=False) == command[:-1]
    ):
        result = command
    print("result=<redacted argv>", file=sys.stderr)
    return result


def _confirm_vibe_transfer_retry() -> bool:
    """Get the user's choice before restarting a transfer without a native ID.

    Parameters: none.
    Returns: whether the user chose to retry the saved launch.
    """
    print("parameters=none", file=sys.stderr)
    message = (
        "ACC has no Vibe conversation ID for this transfer. "
        "Retry the saved prompt in its original worktree?"
    )
    ensure_gui_session_env()
    confirmed = False
    try:
        if gui_overlay_available():
            result = subprocess.run(
                ["zenity", "--question", "--title=ACC Agent Sessions", f"--text={message}",
                 "--ok-label=Retry transfer", "--cancel-label=Cancel", "--width=420"],
                check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            confirmed = result.returncode == 0
        elif sys.stdin.isatty():
            print(f"{message} [y/N] ", end="", flush=True, file=sys.stderr)
            confirmed = sys.stdin.readline().strip().lower() in {"y", "yes"}
    except OSError as exc:
        print(f"Vibe transfer retry confirmation failed: {exc}", file=sys.stderr)
    print(confirmed, file=sys.stderr)
    return confirmed


@log_call(logger)
def _without_codex_effort_override(prefix: list[str]) -> list[str]:
    """Parse native config options and keep every option except saved effort.

    Parameters: prefix - executable and static launcher arguments.
    Returns: argv without split or joined model_reasoning_effort overrides.
    """
    print(f"prefix={object.__repr__(prefix)}", file=sys.stderr)
    result = prefix[:1]
    args = iter(prefix[1:])
    for arg in args:
        flag, joined, setting = arg.partition("=")
        if flag in {"-c", "--config"}:
            value = setting if joined else next(args, None)
            if value is not None:
                key, equals, _ = value.partition("=")
                if equals and key.strip() == "model_reasoning_effort":
                    continue
                if not joined:
                    result.extend([arg, value])
                    continue
        result.append(arg)
    print(object.__repr__(result), file=sys.stderr)
    return result


def _restore_codex_effort(prefix: list[str], effort: object) -> list[str]:
    """Use a recognized observed effort when rebuilding the Codex command.

    Parameters: prefix - executable and static launcher arguments;
        effort - persisted live status label.
    Returns: argv with the observed effort override, or the original prefix.
    """
    print(f"prefix={object.__repr__(prefix)} effort={effort}", file=sys.stderr)
    result = prefix
    if isinstance(effort, str) and effort in CODEX_STATUS_EFFORTS:
        value = "none" if effort == "default" else effort
        result = [*_without_codex_effort_override(prefix), "-c", f'model_reasoning_effort="{value}"']
    print(object.__repr__(result), file=sys.stderr)
    return result


def _restore_reasoning_effort(entry: dict[str, Any], runtime_id: str) -> object:
    """Resolve the saved selection and any newer exact native checkpoint.

    Parameters: entry - saved registry row; runtime_id - resolved conversation ID.
    Returns: observed effort label, if available.
    """
    print(f"entry={object.__repr__(entry)} runtime_id={runtime_id}", file=sys.stderr)
    effort = entry.get("observed_reasoning_effort")
    home = (entry.get("launch_env") or {}).get("CODEX_HOME")
    if not home and entry.get("kind") == "codex":
        home = str(Path.home() / ".codex")
    if home and runtime_id:
        checkpoint = latest_codex_effort_checkpoint(runtime_id, str(home))
        observed_at = entry.get("observed_reasoning_effort_at") or 0
        if checkpoint and checkpoint[0] > observed_at:
            effort = checkpoint[1]
    print(effort, file=sys.stderr)
    return effort


def build_restore_command(
    entry: dict[str, Any],
    *,
    runtime_session_id: str = "",
    resume_path: str = "",
    continuation_prompt: str = "",
) -> list[str]:
    """Build agent argv that resumes in the session's default project.

    Thin wrapper delegating to _build_restore_command_impl.
    Parameters: entry - saved session, runtime_session_id - native conversation ID,
        resume_path - explicit project, continuation_prompt - interrupted turn prompt.
    Returns: the _build_restore_command_impl result.
    """
    print(f"entry=<redacted>, runtime_session_id={runtime_session_id}, resume_path={resume_path}, continuation_prompt=<redacted>", file=sys.stderr)
    _result = _build_restore_command_impl(entry, runtime_session_id=runtime_session_id, resume_path=resume_path, continuation_prompt=continuation_prompt)
    print("result=<redacted argv>", file=sys.stderr)
    return _result

def _build_restore_command_impl(
    entry: dict[str, Any],
    *,
    runtime_session_id: str = "",
    resume_path: str = "",
    continuation_prompt: str = "",
) -> list[str]:
    """Build agent argv that resumes in the session's default project.

    Parameters: entry - persisted ACC session metadata;
        runtime_session_id - native provider conversation identifier;
        resume_path - primary checkout explicitly selected for Codex-style CLIs;
        continuation_prompt - new prompt for a verified interrupted turn.
    Returns: native resume argv with any requested continuation prompt.
    """
    print(f"entry={object.__repr__(entry)} runtime_session_id={runtime_session_id} "
          f"resume_path={resume_path} continuation_prompt=<redacted>", file=sys.stderr)
    kind = str(entry.get("kind") or "")
    raw_launch_command = list(entry.get("launch_command") or [])
    launch_command = _repair_launch_command_order(raw_launch_command)
    if launch_command != raw_launch_command:
        logger.info(
            "session restore repaired corrupt launch argv id=%s kind=%s",
            entry.get("id"),
            kind,
        )
    selected_id = ""
    if kind == "cline":
        launch_command, cline_options = cline_storage_options(launch_command)
        selected_id = cline_options.get("--id", "")
    elif kind == "claude":
        launch_command, selected_id = claude_resume_options(launch_command)
    elif kind == "antigravity":
        launch_command, selected_id = antigravity_restore_options(launch_command)
    elif kind == "opencode":
        from opencode_status import restore_options

        launch_command, selected_id = restore_options(launch_command)
    observed_model = str(entry.get("observed_model") or "").strip()
    if observed_model and kind != "vibe":
        model_id = _canonical_observed_model(kind, observed_model)
        if model_id != observed_model:
            logger.info(
                "session restore normalized saved Codex model id=%s display=%s model=%s",
                entry.get("id"),
                observed_model,
                model_id,
            )
        launch_command = _command_with_model(kind, launch_command, model_id)
    runtime_id = str(runtime_session_id or selected_id).strip()
    if kind == "antigravity":
        prefix = launch_command
    elif kind == "vibe" and launch_command:
        prefix = _vibe_restore_prefix(launch_command, exact_resume=bool(runtime_id))
    else:
        prefix = launch_command_prefix(launch_command)
    if kind in CODEX_STYLE_RESUME_KINDS:
        # Initial attachments already belong to the saved conversation.
        prefix = _strip_flag_values(prefix, frozenset({"--image", "-i"}))
    # Launcher-managed kinds inject their own ``-m`` inside the wrapper, so a
    # model flag surviving in the resume argv would make ``codex`` see it twice.
    if kind in LAUNCHER_MODEL_KINDS:
        prefix = _strip_model_flags(prefix)
    if kind == "claude":
        # ``--session-id`` creates a fresh conversation and conflicts with the
        # identity selected by ``--resume`` below.
        prefix = _strip_flag_values(prefix, frozenset({"--session-id"}))
    if not prefix:
        print([], file=sys.stderr)
        return []
    command = (
        _restore_codex_effort(prefix, _restore_reasoning_effort(entry, runtime_id))
        if kind in CODEX_STYLE_RESUME_KINDS else list(prefix)
    )
    if continuation_prompt and kind == "grok":
        command = [arg for arg in command if arg not in {"--single", "--single-turn", "-p", "--print"}]
    elif continuation_prompt and kind == "claude":
        command = [arg for arg in command if arg not in {"-p", "--print", "--fork-session"}]
    elif continuation_prompt and kind == "opencode":
        # OpenCode 1.x full-screen resume drops the startup prompt. Remove
        # renderer opt-outs so the dispatcher can apply its usual mini mode.
        command = [arg for arg in command if arg != "--no-mini" and not arg.startswith("--mini=false")]
    if kind == "grok":
        if runtime_id:
            command.extend(["--resume", runtime_id])
        else:
            command.append("--continue")
    elif kind == "cline":
        if runtime_id:
            command.extend(["--id", runtime_id])
    elif kind == "claude":
        if runtime_id:
            command.extend(["--resume", runtime_id])
        else:
            command.append("--resume")
    elif kind == "antigravity":
        if runtime_id:
            command.extend(["--conversation", runtime_id])
        else:
            command.append("--continue")
    elif kind == "vibe":
        command.append("--resume")
        if runtime_id:
            command.append(runtime_id)
    elif kind == "opencode":
        if runtime_id:
            command.extend(["--session", runtime_id])
        else:
            command.append("--continue")
    elif kind in CODEX_STYLE_RESUME_KINDS:
        if kind == "codex" and runtime_id and continuation_prompt:
            # The original quota wait lived in the process replaced by respawn-pane.
            command.extend(["-c", "auto_resume_on_usage_limit=true"])
        if resume_path:
            command.extend(["--cd", resume_path])
        command.append("resume")
        if runtime_id:
            command.append(runtime_id)
    else:
        command.append("resume")
        if runtime_id:
            command.append(runtime_id)
    if continuation_prompt and runtime_id:
        if kind == "cline":
            if not any(arg in {"-i", "--tui"} for arg in command):
                command.append("-i")
        else:
            if kind == "grok" or (kind == "opencode" and command[1:2] != ["run"]):
                command.append("--prompt")
            elif kind == "antigravity":
                command.append("--prompt-interactive")
            command.append(continuation_prompt)
    print(object.__repr__(command), file=sys.stderr)
    return command
