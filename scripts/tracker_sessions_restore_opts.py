"""tracker_sessions.py — per-harness restore options, model/reasoning restore and build_restore_command.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

from acc_native import call as _restore_call
from agent_model_catalog import CODEX_STATUS_EFFORTS
from session_worktree import latest_codex_effort_checkpoint


def cline_storage_options(command: list[str]) -> tuple[list[str], dict[str, str]]:
    """Parse Cline storage options and take the native selector out of the restore prefix.

    Parameters: command - saved native Cline argv including the executable.
    Returns: argv with joined storage options and no native selector, plus parsed values.
    """
    print("command=<redacted>", file=sys.stderr)
    result = tuple(_restore_call(None, "session_restore", action="cline", command=command))
    print("result=<redacted argv>", file=sys.stderr)
    return result


def antigravity_restore_options(command: list[str]) -> tuple[list[str], str]:
    """Parse saved Antigravity flags for interactive conversation restore.

    Parameters: command - saved launcher arguments including the executable.
    Returns: interactive launch options and the explicit conversation ID, if present.
    """
    print(f"command={object.__repr__(command)}", file=sys.stderr)
    from antigravity_images import INITIAL_IMAGES_OPTION
    result = tuple(_restore_call(
        None, "session_restore", action="antigravity", command=command,
        images=INITIAL_IMAGES_OPTION.removesuffix("="),
    ))
    print("result=<redacted argv>", file=sys.stderr)
    return result


def claude_resume_options(command: list[str]) -> tuple[list[str], str]:
    """Extract an exact Claude resume UUID and remove its selector from saved argv.

    Parameters: command - native Claude command with its executable and options.
    Returns: original argv and an empty ID, or argv with the exact selector removed and its UUID.
    """
    print(f"command={object.__repr__(command)}", file=sys.stderr)
    result = tuple(_restore_call(None, "session_restore", action="claude", command=command))
    print("result=<redacted argv>", file=sys.stderr)
    return result


def _vibe_restore_prefix(command: list[str], *, exact_resume: bool) -> list[str]:
    """Keep the Vibe executable and persistent options for interactive restore.

    Parameters: command - nonempty Vibe argv from the session registry;
        exact_resume - whether a native session id selects the saved checkout.
    Returns: executable and reusable options without saved prompts or session selectors,
        and without worktree creation for an exact resume.
    """
    print(f"command=<redacted> exact_resume={exact_resume}", file=sys.stderr)
    result = _restore_call(None, "session_restore", action="vibe", command=command, exact=exact_resume)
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
    launch_command = _restore_call(None, "session_restore", action="repair", command=raw_launch_command)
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
    codex_style = kind in CODEX_STYLE_RESUME_KINDS
    effort = _restore_reasoning_effort(entry, runtime_id) if codex_style and prefix else None
    command = _restore_call(
        None, "session_restore", action="resume", prefix=prefix, kind=kind,
        id=runtime_id, path=resume_path, prompt=continuation_prompt,
        codex_style=codex_style, wrapper_model=kind in LAUNCHER_MODEL_KINDS,
        effort=effort if isinstance(effort, str) and effort in CODEX_STATUS_EFFORTS else None,
    )
    print("command=<redacted argv>", file=sys.stderr)
    return command
