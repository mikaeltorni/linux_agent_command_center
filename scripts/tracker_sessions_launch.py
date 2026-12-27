"""tracker_sessions.py — tmux session creation and wrapped launch command construction.
"""
from __future__ import annotations

import json
import shlex
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from acc_native import call as _launch_call
from acc_logging_utils import get_logger, log_call
from agent_model_catalog import CODEX_STATUS_EFFORTS, model_specs




def session_exec_argv(
    tracker_executable: str,
    kind: str,
    project_path: str,
    env: dict[str, str],
    command: list[str],
) -> list[str]:
    """Build argv for ``session-exec`` inside a persistent tmux pane.

    Parameters: tracker_executable - dispatcher; kind - runtime; project_path - working directory;
        env - persisted launch environment; command - native argv.
    Returns: dispatcher argv including the Antigravity tracker root before Python startup.
    """
    print(f"tracker_executable={tracker_executable} kind={kind} project_path={project_path} "
          f"env=<redacted> command=<redacted>", file=sys.stderr)
    prefix = []
    if kind == "antigravity" and env.get("ACC_TRACKER_STATE_DIR"):
        prefix = ["env", f"ACC_TRACKER_STATE_DIR={env['ACC_TRACKER_STATE_DIR']}"]
    result = [
        *prefix,
        tracker_executable,
        "session-exec",
        "--kind",
        kind,
        "--project",
        project_path,
        "--env-json",
        json.dumps(env, sort_keys=True),
        *command,
    ]
    print(f"argument_count={len(result)}", file=sys.stderr)
    return result


def build_persistent_shell_command(inner_argv: list[str]) -> str:
    """Wrap an agent launch so Ctrl+C keeps the tmux pane open.

    Parameters: inner_argv - dispatcher and arguments for the agent.
    Returns: quoted login shell script.
    """
    print("inner_argv=<redacted>", file=sys.stderr)
    inner = " ".join(shlex.quote(part) for part in inner_argv)
    result = (
        f"{inner}; "
        "acc_status=$?; "
        "printf '\\n[acc] Agent exited (%s). Session kept open — pick it again in Super+S or press Ctrl-d to close.\\n' \"$acc_status\"; "
        "exec bash -l"
    )
    print("result=<redacted script>", file=sys.stderr)
    return result


@log_call(logger)
def create_tmux_agent_session(
    tmux_name: str,
    project_path: str,
    inner_argv: list[str],
    *,
    quiet: bool = False,
) -> int:
    """Create a persistent detached session with maximum history from its first row.

    Parameters: tmux_name - Unique tmux session name to create.
        project_path: Working directory for the new pane.
        inner_argv: Command executed inside the persistent shell.
        quiet: Suppress tmux's stdout/stderr for intentionally backgrounded
            launches whose caller owns its own logging and user-facing output.
    Returns: tmux exit status, or one when spawning failed.
    """
    print(f"tmux_name={tmux_name} project_path={project_path} inner_argv=<redacted> quiet={quiet}", file=sys.stderr)
    shell_cmd = build_persistent_shell_command(inner_argv)
    run_kwargs: dict[str, Any] = {"check": False}
    if quiet:
        run_kwargs.update(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        result = subprocess.run(
            [
                "tmux",
                "set-option",
                "-g",
                "history-limit",
                str(SESSION_HISTORY_LIMIT),
                ";",
                "new-session",
                "-d",
                "-s",
                tmux_name,
                "-c",
                project_path,
                "bash",
                "-lc",
                shell_cmd,
                ";",
                "set-option",
                "-t",
                tmux_name,
                "remain-on-exit",
                "on",
                ";",
                "set-option",
                "-t",
                tmux_name,
                "history-limit",
                str(SESSION_HISTORY_LIMIT),
            ],
            **run_kwargs,
        )
    except OSError as exc:
        logger.warning("tmux new-session failed name=%s: %s", tmux_name, exc)
        print(1, file=sys.stderr)
        return 1
    if result.returncode != 0:
        print(result.returncode, file=sys.stderr)
        return result.returncode
    print(0, file=sys.stderr)
    return 0


def _prompt_index_in_launch_command(command: list[str]) -> int:
    """Find the initial prompt boundary in a saved fresh-launch command.

    Parameters: command - executable, options and original positional prompt.
    Returns: prompt or prompt-separator index, or -1 without a prompt.
    """
    print("command=<redacted>", file=sys.stderr)
    result = _launch_call(None, "session_launch", action="prompt", command=command)
    print(result, file=sys.stderr)
    return result


def launch_command_prefix(launch_command: list[str]) -> list[str]:
    """Return executable and static flags from a fresh launch argv (no prompt).
    Parameters: launch_command - fresh launch arguments.
    Returns: executable and static options before the prompt.
    """
    print("launch_command=<redacted>", file=sys.stderr)
    if not launch_command:
        print("result=<redacted argv>", file=sys.stderr)
        return []
    prompt_index = _prompt_index_in_launch_command(launch_command)
    if prompt_index >= 0:
        print("result=<redacted argv>", file=sys.stderr)
        return list(launch_command[:prompt_index])
    print("result=<redacted argv>", file=sys.stderr)
    return list(launch_command)


def prepare_wrapped_launch_command(
    kind: str,
    launch_command: list[str],
) -> tuple[list[str], str]:
    """Return a race-free wrapped launch argv and its known runtime id.

    Claude Code supports assigning a UUID before a new conversation starts.
    ACC uses that native identity instead of polling for the newest same-project
    transcript, which can cross-assign concurrent Phrase Automation launches.
    Resume/continue commands retain their provider-selected identity and use the
    legacy post-launch capture path.

    Parameters: kind - provider, launch_command - native arguments including any prompt.
    Returns: prepared arguments and explicit or assigned Claude session ID.
    """
    print(f"kind={kind} launch_command=<redacted>", file=sys.stderr)
    command = list(launch_command)
    runtime_id, insertion = _launch_call(
        None, "session_launch", action="prepare", kind=kind, command=command,
    )
    if insertion is not None:
        runtime_id = str(uuid.uuid4())
        command[insertion:insertion] = ["--session-id", runtime_id]
        logger.info("assigned deterministic Claude runtime session id=%s", runtime_id)
    print("result=<redacted argv and identity>", file=sys.stderr)
    return command, runtime_id


def assigned_runtime_session_id(entry: dict[str, Any]) -> str:
    """Return the provider session id explicitly assigned by a stored launch.

    Parameters: entry - persisted ACC session metadata containing kind and launch_command.
    Returns: explicit Claude or OpenCode ID, falling back to the OpenCode hook ID or empty.
    """
    print(f"entry={object.__repr__(entry)}", file=sys.stderr)
    result = _launch_call(
        None, "session_launch", action="assigned", kind=str(entry.get("kind") or ""),
        command=list(entry.get("launch_command") or []),
        hook=str(entry.get("opencode_hook_session_id") or ""),
    )
    print("result=<redacted identity>", file=sys.stderr)
    return result


def _command_with_model(
    kind: str, launch_command: list[str], model: str
) -> list[str]:
    """Return a fresh launch argv with the observed model explicitly selected.
    Parameters: kind - provider, launch_command - saved arguments, model - observed model ID.
    Returns: arguments updated when the launcher accepts an explicit model.
    """
    print(f"kind={kind} launch_command=<redacted> model={model}", file=sys.stderr)
    updated = _launch_call(
        None, "session_launch", action="model", kind=kind, command=launch_command,
        model=model, managed=kind not in SESSION_KINDS or kind in LAUNCHER_MODEL_KINDS,
    )
    print("result=<redacted argv>", file=sys.stderr)
    return updated


def _pane_label(kind: str, model: str) -> dict[str, Any]:
    """Supply the native matcher with Python's Unicode case folding and catalog data.
    Parameters: kind - provider or empty for a registry lookup; model - pane label.
    Returns: native label fields and current Codex spellings.
    """
    print(f"kind={kind} model=<redacted label>", file=sys.stderr)
    value = str(model or "")
    catalog = [
        (spec.model, [name.casefold() for name in (spec.model, spec.label, *spec.aliases)])
        for spec in model_specs("codex")
    ]
    result = dict(kind=kind, model=value, folded=value.casefold(), catalog=catalog)
    print("result=<redacted label and catalog>", file=sys.stderr)
    return result


def _canonical_observed_model(kind: str, model: str) -> str:
    """Resolve the same display labels on restore as when saving a live model.
    Parameters: kind - provider; model - pane label.
    Returns: catalog ID or trimmed label.
    """
    print(f"kind={kind} model=<redacted label>", file=sys.stderr)
    result = _launch_call(None, "sessions", action="canonical", **_pane_label(kind, model))
    print("result=<redacted label>", file=sys.stderr)
    return result


def record_observed_model(
    tmux_name: str,
    model: str,
    root: Path | None = None,
) -> dict[str, Any] | None:
    """Persist a live agent model and repair its future restore arguments.
    Parameters: tmux_name - pane name; model - display label; root - registry directory.
    Returns: updated session or None for ignored observations.
    """
    print(f"tmux_name={tmux_name} model=<redacted label> root={root}", file=sys.stderr)
    result = _launch_call(
        None, "sessions", action="observe", root=str(root or state_dir()),
        tmux=str(tmux_name or ""), label=_pane_label("", model),
        kinds=sorted(SESSION_KINDS), managed=sorted(LAUNCHER_MODEL_KINDS),
    )
    print("result=<redacted session>" if result else None, file=sys.stderr)
    return result


def save_observed_reasoning_efforts(
    observations: dict[tuple[str, str], str], root: Path, observed_at: float,
) -> None:
    """Commit a batch of changed live effort selections to the session registry.

    Parameters: observations - effort labels keyed by registry ID and pane name;
        root - tracker state directory; observed_at - pane sample epoch.
    Returns: None.
    """
    print(f"observations={observations} root={root} observed_at={observed_at}", file=sys.stderr)
    _launch_call(
        None, "sessions", action="efforts", root=str(root or state_dir()),
        observations=[(sid, pane, effort) for (sid, pane), effort in observations.items()],
        allowed=sorted(CODEX_STATUS_EFFORTS), kinds=sorted(CODEX_STYLE_RESUME_KINDS),
        observed_at=observed_at,
    )
    print(None, file=sys.stderr)
