"""tracker_sessions.py — tmux session creation and wrapped launch command construction.
"""
from __future__ import annotations

import json
import re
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
          f"environment_keys={tuple(env)} command_length={len(command)}", file=sys.stderr)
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
    """Wrap an agent launch so Ctrl+C keeps the tmux pane open."""
    inner = " ".join(shlex.quote(part) for part in inner_argv)
    return (
        f"{inner}; "
        "acc_status=$?; "
        "printf '\\n[acc] Agent exited (%s). Session kept open — pick it again in Super+S or press Ctrl-d to close.\\n' \"$acc_status\"; "
        "exec bash -l"
    )


@log_call(logger)
def create_tmux_agent_session(
    tmux_name: str,
    project_path: str,
    inner_argv: list[str],
    *,
    quiet: bool = False,
) -> int:
    """Create a persistent detached session with maximum history from its first row.

    Args:
        tmux_name: Unique tmux session name to create.
        project_path: Working directory for the new pane.
        inner_argv: Command executed inside the persistent shell.
        quiet: Suppress tmux's stdout/stderr for intentionally backgrounded
            launches whose caller owns its own logging and user-facing output.
    """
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
        return 1
    if result.returncode != 0:
        return result.returncode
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


def _canonical_observed_model(kind: str, model: str) -> str:
    """Map a Codex pane's display label to its catalog model ID.

    The pane may show ``GPT-6.1-Sol`` while the ChatGPT Codex API accepts only
    ``gpt-6.1-sol``. Legacy Sol labels resolve through the catalog alias. Keep
    unknown values and other runtimes untouched.
    Parameters: kind - provider; model - pane label.
    Returns: catalog ID or trimmed label.
    """
    print(f"kind={kind} model=<redacted label>", file=sys.stderr)
    observed = str(model or "").strip()
    if kind != "codex" or not observed:
        print("result=<redacted label>", file=sys.stderr)
        return observed
    normalized = re.sub(r"[^a-z0-9]", "", observed.casefold())
    for spec in model_specs("codex"):
        catalog_spellings = (spec.model, spec.label, *spec.aliases)
        if normalized in {
            re.sub(r"[^a-z0-9]", "", spelling.casefold())
            for spelling in catalog_spellings
        }:
            print("result=<redacted label>", file=sys.stderr)
            return spec.model
    print("result=<redacted label>", file=sys.stderr)
    return observed


@log_call(logger)
def record_observed_model(
    tmux_name: str,
    model: str,
    root: Path | None = None,
) -> dict[str, Any] | None:
    """Persist a live agent model and repair its future restore argv.

    Thin wrapper delegating to _record_observed_model_impl.
    Parameters: tmux_name - pane name; model - display label; root - registry directory.
    Returns: the _record_observed_model_impl result.
    """
    print(f"tmux_name={tmux_name}, model=<redacted label>, root={root}", file=sys.stderr)
    _result = _record_observed_model_impl(tmux_name, model, root)
    print("result=<redacted session>" if _result else None, file=sys.stderr)
    return _result

def _record_observed_model_impl(
    tmux_name: str,
    model: str,
    root: Path | None = None,
) -> dict[str, Any] | None:
    """Persist a live agent model and repair its future restore argv.

    The monitor observes the provider's bottom status row because launch-time
    metadata can be stale after a user selects another model in the TUI. The
    model is stored in the registry and inserted/replaced in ``launch_command``
    unless another writer changed the command or its environment meanwhile.
    Parameters: tmux_name - pane name; model - display label; root - registry directory.
    Returns: updated session or None for ignored observations.
    """
    print(f"tmux_name={tmux_name} model=<redacted label> root={root}", file=sys.stderr)
    wanted_tmux = str(tmux_name or "").strip()
    observed_model = str(model or "").strip()
    if not wanted_tmux or not observed_model:
        print(None, file=sys.stderr)
        return None
    raw_entry = next((row for row in list_sessions(root)
                      if str(row.get("tmux_name") or "").strip() == wanted_tmux), None)
    if raw_entry is None:
        print(None, file=sys.stderr)
        return None
    kind = str(raw_entry.get("kind") or "").strip()
    if kind not in SESSION_KINDS:
        print(None, file=sys.stderr)
        return None
    model_id = _canonical_observed_model(kind, observed_model)
    if kind == "opencode":
        base_model = model_id.split("#", 1)[0].strip()
        provider_part, sep, model_part = base_model.partition("/")
        if not sep or not provider_part or not model_part or any(ch.isspace() for ch in base_model):
            logger.info(
                "ignoring non-model OpenCode status label tmux=%s value=%s",
                wanted_tmux,
                observed_model,
            )
            print(None, file=sys.stderr)
            return None
    if model_id != observed_model:
        logger.info(
            "observed Codex model normalized tmux=%s display=%s model=%s",
            wanted_tmux,
            observed_model,
            model_id,
        )
    updated_command = _command_with_model(
        kind,
        list(raw_entry.get("launch_command") or []),
        model_id,
    )
    updated_env = dict(raw_entry.get("launch_env") or {})
    if kind == "opencode" and updated_command[1:2] not in (["mini"], ["run"]):
        existing_cfg: dict[str, Any] = {}
        try:
            parsed_cfg = json.loads(updated_env.get("OPENCODE_CONFIG_CONTENT") or "{}")
            if isinstance(parsed_cfg, dict):
                existing_cfg = parsed_cfg
        except ValueError:
            existing_cfg = {}
        prior_model = str(existing_cfg.get("model") or "")
        suffix = f"#{prior_model.split('#', 1)[1]}" if "#" in prior_model and "#" not in model_id else ""
        model_spec = f"{model_id}{suffix}"
        existing_cfg["model"] = model_spec
        agents_cfg = dict(existing_cfg.get("agents") or {}) if isinstance(existing_cfg.get("agents"), dict) else {}
        for role in ("build", "plan"):
            role_cfg = dict(agents_cfg.get(role) or {}) if isinstance(agents_cfg.get(role), dict) else {}
            role_cfg["model"] = model_spec
            agents_cfg[role] = role_cfg
        existing_cfg["agents"] = agents_cfg
        updated_env["OPENCODE_MODEL"] = model_id
        updated_env["OPENCODE_CONFIG_CONTENT"] = json.dumps(existing_cfg, separators=(",", ":"))
    # Another writer may have changed the row since it was read; the next sample then retries.
    changed = patch_sessions([{
        "id": raw_entry["id"],
        "expected": {key: raw_entry.get(key) for key in ("tmux_name", "launch_command", "launch_env")},
        "set": {"observed_model": model_id, "launch_command": updated_command, "launch_env": updated_env},
    }], root)
    if not changed:
        print(None, file=sys.stderr)
        return None
    logger.info(
        "observed model recorded tmux=%s kind=%s model=%s",
        wanted_tmux,
        kind,
        model_id,
    )
    print("result=<redacted session>", file=sys.stderr)
    return changed[0]


def save_observed_reasoning_efforts(
    observations: dict[tuple[str, str], str], root: Path, observed_at: float,
) -> None:
    """Commit a batch of changed live effort selections to the session registry.

    Parameters: observations - effort labels keyed by registry ID and pane name;
        root - tracker state directory; observed_at - pane sample epoch.
    Returns: None.
    """
    print(f"observations={observations} root={root} observed_at={observed_at}", file=sys.stderr)
    patch_sessions([
        {"id": session_id, "expected": {"tmux_name": tmux_name, "kind": kind}, "newest": "observed_reasoning_effort_at",
         "set": {"observed_reasoning_effort": effort, "observed_reasoning_effort_at": observed_at}}
        for (session_id, tmux_name), effort in observations.items() if effort in CODEX_STATUS_EFFORTS
        for kind in CODEX_STYLE_RESUME_KINDS
    ], root)
    print(None, file=sys.stderr)
