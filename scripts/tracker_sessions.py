#!/usr/bin/env python3
"""Agent session registry and tmux-wrap helpers for Agent Command Center.

Persists launched agent runs as attachable tmux sessions under
``CODEX_AGENT_TRACKER_STATE_DIR/sessions/registry.json``. The registry stores the
OpenRouter-generated prompt summary (from the feature-label cache), project path,
agent kind, tmux session name, and open/attach timestamps.

Usage (via codex-agent-tracker):
    agent-command-center sessions list --plain
    agent-command-center sessions browse
    agent-command-center sessions attach <session-id>
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import select
import shlex
import shutil
import sqlite3
import subprocess
import sys
import termios
import time
import tty
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call
from agent_model_catalog import CODEX_STATUS_EFFORTS, model_specs
from acc_workspace_placement import (
    current_window_id,
    current_window_wm_class,
    default_placement_monitor,
    place_terminal_process,
    resolve_project_placement,
    schedule_terminal_placement,
    schedule_window_placement,
)
from acc_session_monitors import read_monitor_layout, remember_session_monitors, saved_monitor_target
from acc_window_icons import ensure_provider_window_icon, window_can_attach_in_place
from openrouter_key import fallback_session_label
from rate_limit_timer import gradient_rgb
from session_worktree import (
    latest_codex_effort_checkpoint,
    latest_worktree_for_kind,
    linked_worktrees_for_kind,
    linked_worktree_root,
    workflow_review_worktrees,
    vibe_projection_checkpoint,
    with_worktree_count_mark,
)
from tracker_project_context import (
    build_window_title,
    clean_title_prompt,
    default_project_root,
    prompt_title_with_git_context,
    window_title_description,
)

logger = get_logger(__name__)

SESSION_KINDS = frozenset(
    {"codex", "claude", "cline", "qwen", "api", "grok", "openrouter", "nvidia", "opencode", "vibe", "antigravity"}
)
# Kinds wrapped in a dedicated detached ``acc-*`` tmux session at launch time.
# Keep this aligned with SESSION_KINDS so front-ends and native wrappers share
# one worktree-preserving launch path, including Grok's interactive TUI.
TMUX_WRAP_KINDS = SESSION_KINDS
CODEX_STYLE_RESUME_KINDS = frozenset({"codex", "qwen", "openrouter", "nvidia", "api"})
# Agent kinds whose transcripts expose a live cwd/worktree outside Codex
# rollouts (Claude Code per-record ``cwd``, Grok history absolute paths, Vibe
# journal/chunk tool-call arguments, Antigravity transcript tool_calls args).
TRANSCRIPT_WORKTREE_KINDS = frozenset({"claude", "grok", "vibe", "antigravity"})
# Codex-style kinds whose native launcher wrapper already injects its own
# ``-m <model>`` (and provider/config flags) on every invocation. Re-adding the
# model to their resume argv makes the underlying ``codex`` CLI see ``--model``
# twice and abort with "the argument '--model <MODEL>' cannot be used multiple
# times". Plain ``codex`` is intentionally excluded: its wrapper execs the raw
# CLI with no injected model, so its resume argv must still carry ``-m``.
LAUNCHER_MODEL_KINDS = frozenset({"qwen", "openrouter", "nvidia", "api"})
BOOT_CONTINUATION_PROMPT = (
    "Continue the interrupted work in this conversation. Use the existing workflow plan "
    "and check the current state before repeating any action."
)
# Only the compatibility project-wide label expires. A keyed label belongs to
# one launch session and remains its authoritative initialization title.
FEATURE_LABEL_TTL_SECONDS = 2 * 60 * 60
TITLE_PENDING_SUMMARY = "Task"
# How often the monitor re-asserts full Kitty/tmux titles on live sessions.
# Frequent enough to catch worktree moves; cheap when the composed title is
# unchanged (compare-then-skip).
TITLE_RESCAN_INTERVAL_SECONDS = 5.0
# tmux has no unlimited history value: use its maximum accepted line count.
# Set this before pane creation, when tmux allocates the history buffer.
SESSION_HISTORY_LIMIT = 2_147_483_647
# Persisted only on a transfer receiver. The close tool reads it from the
# caller's own registry row instead of accepting an arbitrary session argument.
ACC_TRANSFER_SOURCE_TMUX_ENV = "ACC_TRANSFER_SOURCE_TMUX"
# Reserved registry tag applied by ACC itself to receiver sessions. It is kept
# separate from Phrase Automation's user tags and cannot be supplied through a
# launcher flag.
TRANSFER_SESSION_TAG = "context-transfer"
# Reserved registry tag applied to the old/source session after its receiver
# tmux is live. The spelling intentionally matches the user-facing workflow.
TRANSFERRED_SOURCE_SESSION_TAG = "trasfered"
REGISTRY_NAME = "sessions/registry.json"
REGISTRY_LOCK_NAME = "sessions/registry.lock"
TRUTHY = frozenset({"1", "true", "yes", "y", "on"})
PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID_ENV = (
    "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID"
)
PHRASE_AUTOMATION_NOTES_FILE_ENV = "PHRASE_AUTOMATION_NOTES_FILE"


class PruneNoCurrentSession(RuntimeError):
    """Raised when prune cannot identify which wrapped session to keep."""
_LAUNCH_ARG_SKIP = frozenset(
    {
        "resume",
        "continue",
        "--continue",
        "--resume",
        "--single",
        "-i",
        "--id",
        "--all",
        "--yolo",
        "--permission-mode",
        "bypassPermissions",
        "--auto",
        "--prompt",
        "--session-id",
        "--variant",
        "--session",
    }
)
_CLAUDE_RESUME_FLAGS = frozenset(
    {"--continue", "-c", "--resume", "-r", "--fork-session"}
)


def state_dir() -> Path:
    """Return the tracker state directory from the environment."""
    return Path(
        os.environ.get(
            "CODEX_AGENT_TRACKER_STATE_DIR",
            Path.home() / ".local/state/codex-agent-tracker",
        )
    )


def sessions_enabled() -> bool:
    """Return whether fresh launches should be wrapped in dedicated tmux sessions."""
    raw = os.environ.get("AGENT_COMMAND_CENTER_SESSIONS", "").strip().lower()
    return raw in TRUTHY


def session_run_active() -> bool:
    """Return whether the current process is executing inside a wrapped session."""
    return os.environ.get("AGENT_COMMAND_CENTER_SESSION_RUN", "").strip().lower() in TRUTHY


def registry_path(root: Path | None = None) -> Path:
    """Return the on-disk session registry file path."""
    return (root or state_dir()) / REGISTRY_NAME


def registry_lock_path(root: Path | None = None) -> Path:
    """Return the lock file used while mutating the session registry."""
    return (root or state_dir()) / REGISTRY_LOCK_NAME


def _iso_now() -> str:
    """Return the current UTC time as an ISO-8601 timestamp."""
    return datetime.now(timezone.utc).isoformat()


def _feature_label_path(root: Path, project_path: str, feature_key: str = "") -> Path:
    """Map a project/session scope to its cached feature-label file path."""
    project_identity = (project_path or "").strip()
    session_identity = (feature_key or "").strip()
    identity = (
        f"{project_identity}\0{session_identity}"
        if session_identity
        else project_identity
    )
    key = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return root / "feature-label" / f"{key}.txt"


def store_task_category(root: Path, project_path: str, feature_key: str, category: str) -> None:
    """Save classification beside the session label without changing spoken text.
    Parameters: root - state directory; project_path - launch checkout; feature_key - session identity; category - model classification.
    Returns: None.
    """
    print(f"root={root} project_path={project_path} feature_key={feature_key} category={category}", file=sys.stderr)
    if feature_key and category:
        path = _feature_label_path(root, project_path, feature_key).with_suffix(".category")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(f".{os.getpid()}.category.tmp")
            temporary.write_text(category, encoding="utf-8")
            temporary.replace(path)
        except OSError as exc:
            print(f"Category cache unavailable: {exc}", file=sys.stderr)
    print(None, file=sys.stderr)


def read_task_category(root: Path, project_path: str, feature_key: str) -> str:
    """Read the session category without falling back to another task.
    Parameters: root - state directory; project_path - launch checkout; feature_key - session identity.
    Returns: cached category or an empty string.
    """
    print(f"root={root} project_path={project_path} feature_key={feature_key}", file=sys.stderr)
    result = ""
    if feature_key:
        path = _feature_label_path(root, project_path, feature_key).with_suffix(".category")
        try:
            result = path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            pass
    print(result, file=sys.stderr)
    return result


@log_call(logger)
def read_feature_label(
    project_path: str,
    feature_key: str = "",
    root: Path | None = None,
) -> str:
    """Read a cached feature label, expiring only legacy project-wide rows."""
    try:
        path = _feature_label_path(root or state_dir(), project_path, feature_key)
        if not path.is_file():
            return ""
        if not feature_key and (
            time.time() - path.stat().st_mtime
        ) > FEATURE_LABEL_TTL_SECONDS:
            return ""
        return path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        logger.warning("feature label read failed project=%s: %s", project_path, exc)
        return ""


def resolve_summary_label(
    project_path: str,
    kind: str,
    feature_key: str = "",
    raw_prompt: str = "",
    root: Path | None = None,
) -> str:
    """Resolve a session label without exposing an unsummarized prompt.

    Returns the cached AI label when available; otherwise returns ``Task`` when
    OpenRouter is configured or ``(<kind>)`` when OpenRouter is not configured.

    Parameters: project_path - launch project; kind - agent kind; feature_key - session scope; raw_prompt - original prompt; root - optional state directory.
    Returns: cached AI label, neutral placeholder, or agent-kind fallback label.
    """
    print(f"project_path={project_path} kind={kind} feature_key={feature_key} raw_prompt={raw_prompt} root={root}", file=sys.stderr)
    result = read_feature_label(project_path, feature_key, root=root) or fallback_session_label(kind)
    print(result, file=sys.stderr)
    return result


def _empty_registry() -> dict[str, Any]:
    """Return a fresh, empty session registry document."""
    return {"sessions": {}}


@contextmanager
def locked_registry(root: Path | None = None):
    """Yield the session registry while holding an exclusive file lock."""
    base = root or state_dir()
    base.mkdir(parents=True, exist_ok=True)
    path = registry_path(base)
    lock_path = registry_lock_path(base)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            if path.is_file():
                data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    data = _empty_registry()
            else:
                data = _empty_registry()
            data.setdefault("sessions", {})
            yield data
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            tmp.replace(path)
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


@log_call(logger)
def build_tmux_session_name(kind: str, session_id: str) -> str:
    """Return a predictable tmux session name for one registry entry."""
    slug = "".join(ch for ch in session_id if ch.isalnum())[:12] or "session"
    return f"acc-{kind}-{slug}"


@log_call(logger)
def tmux_has_session(name: str) -> bool:
    """Return whether a tmux session with ``name`` exists."""
    if not shutil.which("tmux"):
        return False
    try:
        result = subprocess.run(
            ["tmux", "has-session", "-t", name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except OSError as exc:
        logger.warning("tmux has-session failed name=%s: %s", name, exc)
        return False
    return result.returncode == 0


def tmux_pane_cwd(tmux_name: str) -> str:
    """Return the live pane cwd for ``tmux_name``, or empty when unavailable.

    This is the ground truth for "where is the agent shell" — stronger than
    Grok chat path mentions or stale transcript cwds after the pane returned
    to the main checkout.
    """
    name = (tmux_name or "").strip()
    if not name or not shutil.which("tmux"):
        return ""
    try:
        result = subprocess.run(
            ["tmux", "display-message", "-p", "-t", name, "#{pane_current_path}"],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        logger.debug("tmux pane cwd probe failed session=%s: %s", name, exc)
        return ""
    if result.returncode != 0:
        return ""
    return " ".join((result.stdout or "").split())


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
    if kind == "antigravity" and env.get("CODEX_AGENT_TRACKER_STATE_DIR"):
        prefix = ["env", f"CODEX_AGENT_TRACKER_STATE_DIR={env['CODEX_AGENT_TRACKER_STATE_DIR']}"]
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
    print(f"command={command}")
    if "--" in command[1:]:
        result = command.index("--", 1)
        print(result)
        return result
    for index in range(len(command) - 1, -1, -1):
        part = command[index]
        if not part or part.startswith("-") or part in _LAUNCH_ARG_SKIP:
            continue
        if index > 0 and command[index - 1] == "--prompt":
            print(index - 1)
            return index - 1
        if index > 0 and command[index - 1] in {
            "--model",
            "-m",
            "--effort",
            "--thinking",
            "-c",
            "--config",
            "--id",
            "--permission-mode",
            "--session-id",
            "--variant",
            "--session",
        }:
            continue
        # Index 0 is always the executable, never the user prompt. Returning it
        # would let callers insert flags before argv[0] or strip the executable
        # off a bare launch (['/path/codex']) when treating the prefix as the
        # command minus its prompt.
        if index == 0:
            continue
        print(index)
        return index
    print(-1)
    return -1


def launch_command_prefix(launch_command: list[str]) -> list[str]:
    """Return executable and static flags from a fresh launch argv (no prompt)."""
    if not launch_command:
        return []
    prompt_index = _prompt_index_in_launch_command(launch_command)
    if prompt_index >= 0:
        return list(launch_command[:prompt_index])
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

    Args:
        kind: Agent runtime kind for the wrapped launch.
        launch_command: Native provider argv, including any initial prompt.

    Returns:
        A pair of ``(argv, runtime_session_id)``. The id is non-empty for fresh
        Claude launches and commands that already supplied ``--session-id``.
    """
    command = list(launch_command)
    if kind != "claude":
        return command, ""
    for index, value in enumerate(command):
        if value == "--session-id" and index + 1 < len(command):
            return command, str(command[index + 1]).strip()
    if any(value in _CLAUDE_RESUME_FLAGS for value in command):
        return command, ""
    runtime_id = str(uuid.uuid4())
    prompt_index = _prompt_index_in_launch_command(command)
    insertion = prompt_index if prompt_index >= 0 else len(command)
    command[insertion:insertion] = ["--session-id", runtime_id]
    logger.info("assigned deterministic Claude runtime session id=%s", runtime_id)
    return command, runtime_id


def assigned_runtime_session_id(entry: dict[str, Any]) -> str:
    """Return the provider UUID explicitly assigned by a stored Claude launch.

    Args:
        entry: Persisted ACC session metadata containing ``kind`` and
            ``launch_command``.

    Returns:
        The value following ``--session-id`` for Claude, otherwise ``""``.
    """
    if str(entry.get("kind") or "") != "claude":
        return ""
    command = list(entry.get("launch_command") or [])
    for index, value in enumerate(command[:-1]):
        if value == "--session-id":
            return str(command[index + 1]).strip()
    return ""


def _command_with_model(
    kind: str, launch_command: list[str], model: str
) -> list[str]:
    """Return a fresh launch argv with the observed model explicitly selected."""
    if kind not in SESSION_KINDS or not model:
        return list(launch_command)
    # Launcher-managed kinds inject their own ``-m`` in the wrapper; adding it to
    # the stored argv would duplicate the flag on resume (see LAUNCHER_MODEL_KINDS).
    if kind in LAUNCHER_MODEL_KINDS:
        return list(launch_command)
    # Normal full-screen OpenCode v2 rejects --model on argv and selects its
    # model through OPENCODE_CONFIG_CONTENT in launch_env instead.
    if kind == "opencode" and launch_command[1:2] not in (["mini"], ["run"]):
        return list(launch_command)
    flags = {"--model", "-m"}
    model_flag = "--model" if kind in {"claude", "cline", "opencode"} else "-m"
    updated = list(launch_command)
    for index, value in enumerate(updated[:-1]):
        if value in flags:
            updated[index + 1] = model
            return updated
    prompt_index = _prompt_index_in_launch_command(updated)
    insertion = prompt_index if prompt_index >= 0 else len(updated)
    updated[insertion:insertion] = [model_flag, model]
    return updated


def _canonical_observed_model(kind: str, model: str) -> str:
    """Map a Codex pane's display label to its catalog model ID.

    The pane may show ``GPT-6.1-Sol`` while the ChatGPT Codex API accepts only
    ``gpt-6.1-sol``. Legacy Sol labels resolve through the catalog alias. Keep
    unknown values and other runtimes untouched.
    """
    observed = str(model or "").strip()
    if kind != "codex" or not observed:
        return observed
    normalized = re.sub(r"[^a-z0-9]", "", observed.casefold())
    for spec in model_specs("codex"):
        catalog_spellings = (spec.model, spec.label, *spec.aliases)
        if normalized in {
            re.sub(r"[^a-z0-9]", "", spelling.casefold())
            for spelling in catalog_spellings
        }:
            return spec.model
    return observed


@log_call(logger)
def record_observed_model(
    tmux_name: str,
    model: str,
    root: Path | None = None,
) -> dict[str, Any] | None:
    """Persist a live agent model and repair its future restore argv.

    The monitor observes the provider's bottom status row because launch-time
    metadata can be stale after a user selects another model in the TUI. The
    model is stored in the registry and inserted/replaced in ``launch_command``
    under the same lock used by all other registry writes.
    """
    wanted_tmux = str(tmux_name or "").strip()
    observed_model = str(model or "").strip()
    if not wanted_tmux or not observed_model:
        return None
    with locked_registry(root) as data:
        for session_id, raw_entry in data["sessions"].items():
            if str(raw_entry.get("tmux_name") or "").strip() != wanted_tmux:
                continue
            kind = str(raw_entry.get("kind") or "").strip()
            if kind not in SESSION_KINDS:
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
            updated_entry = {
                **raw_entry,
                "observed_model": model_id,
                "launch_command": updated_command,
                "launch_env": updated_env,
            }
            data["sessions"][session_id] = updated_entry
            logger.info(
                "observed model recorded tmux=%s kind=%s model=%s",
                wanted_tmux,
                kind,
                model_id,
            )
            return dict(updated_entry)
    return None


def save_observed_reasoning_efforts(
    observations: dict[tuple[str, str], str], root: Path, observed_at: float,
) -> None:
    """Commit a batch of changed live effort selections to the session registry.

    Parameters: observations - effort labels keyed by registry ID and pane name;
        root - tracker state directory; observed_at - pane sample epoch.
    Returns: None.
    """
    print(f"observations={observations} root={root} observed_at={observed_at}", file=sys.stderr)
    with locked_registry(root) as registry:
        for (session_id, tmux_name), effort in observations.items():
            entry = registry["sessions"].get(session_id)
            if (entry and entry.get("tmux_name") == tmux_name
                    and entry.get("kind") in CODEX_STYLE_RESUME_KINDS
                    and effort in CODEX_STATUS_EFFORTS
                    and observed_at >= (entry.get("observed_reasoning_effort_at") or 0)):
                entry["observed_reasoning_effort"] = effort
                entry["observed_reasoning_effort_at"] = observed_at
    print(None, file=sys.stderr)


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
    """
    if len(command) < 2 or not command[0].startswith("-"):
        return list(command)
    for index, value in enumerate(command):
        if value.startswith("-"):
            continue
        if index > 0 and command[index - 1] in _MODEL_VALUE_FLAGS:
            continue
        return [command[index], *command[:index], *command[index + 1:]]
    return list(command)


def _strip_model_flags(command: list[str]) -> list[str]:
    """Drop every ``-m``/``--model <value>`` pair from an argv.

    Used for LAUNCHER_MODEL_KINDS on resume: their wrapper re-injects the model,
    so any model flag carried over from the stored launch argv would duplicate it.
    """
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
    return result


def _strip_flag_values(command: list[str], flags: frozenset[str]) -> list[str]:
    """Drop each named option and its following value from ``command``."""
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
    return result


def cline_storage_options(command: list[str]) -> tuple[list[str], dict[str, str]]:
    """Parse Cline storage options and take the native selector out of the restore prefix.

    Parameters: command - saved native Cline argv including the executable.
    Returns: argv with joined storage options and no native selector, plus parsed values.
    """
    print(f"command={command}", file=sys.stderr)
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
    print(result, file=sys.stderr)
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
    print(result, file=sys.stderr)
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
    print(f"command={command} exact_resume={exact_resume}", file=sys.stderr)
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
    print(result, file=sys.stderr)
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
    print(result, file=sys.stderr)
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
        print([])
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


def _native_turn_can_continue(
    state: str, ended_ns: int, requested_ns: int, boot_ns: int, *, ended: bool, confirmed: bool,
) -> bool:
    """Check whether a native turn is still open or ended during shutdown.

    Parameters: state - native recovery state; ended_ns - native abort time;
        requested_ns - saved request time; boot_ns - current boot time;
        ended - ACC recorded an interruption; confirmed - ACC confirmed shutdown.
    Returns: whether the native turn is eligible for continuation.
    """
    print(f"state={state} ended_ns={ended_ns} requested_ns={requested_ns} boot_ns={boot_ns} "
          f"ended={ended} confirmed={confirmed}", file=sys.stderr)
    from agent_workflow_status import previous_shutdown_interrupted

    result = state == "open" and (not ended or confirmed)
    if state == "interrupted" and 0 < requested_ns <= ended_ns < boot_ns:
        result = confirmed or previous_shutdown_interrupted(ended_ns, boot_ns)
    print(result, file=sys.stderr)
    return result


def vibe_home_at_project(home: str, project_path: str) -> str:
    """Resolve the Vibe home using the directory where the provider runs.

    Parameters: home - saved or configured Vibe home; project_path - provider launch directory.
    Returns: the absolute Vibe home for this project.
    """
    print(f"home={home} project_path={project_path}", file=sys.stderr)
    result = str(Path(project_path).absolute() / Path(home or Path.home() / ".vibe").expanduser())
    print(result, file=sys.stderr)
    return result


def _boot_continuation(
    entry: dict[str, Any], runtime_id: str, boot_at: int, state_root: Path,
) -> tuple[str, str]:
    """Choose an immediate login continuation or a Vibe turn to watch during reopen.

    Parameters: entry - saved ACC session metadata; runtime_id - resolved native id;
        boot_at - current boot epoch in nanoseconds; state_root - ACC state directory.
    Returns: immediate prompt and Vibe turn id to watch, each empty when unused.
    """
    print(f"entry={object.__repr__(entry)} runtime_id={runtime_id} boot_at={boot_at} state_root={state_root}", file=sys.stderr)
    from agent_workflow_status import (
        finish_registered_workflow,
        read_workflow_completion,
        read_workflow_request,
        workflow_ended_during_shutdown,
        workflow_request_source,
    )

    kind = entry.get("kind")
    if (kind not in SESSION_KINDS or kind == "codex" or not runtime_id
            or runtime_id != entry.get("runtime_session_id")
            or TRANSFERRED_SOURCE_SESSION_TAG in (entry.get("session_tags") or ())):
        print(("", ""), file=sys.stderr)
        return "", ""
    plan = workflow_request_source(entry)
    if plan is None:
        print(("", ""), file=sys.stderr)
        return "", ""
    request = read_workflow_request(plan)
    requested_at = request.get("requested_at_ns", 0)
    if (not 0 < requested_at < boot_at or request.get("boot_continuation_ns", 0) >= boot_at
            or request.get("mode") == "question" or request.get("awaiting_input")):
        print(("", ""), file=sys.stderr)
        return "", ""
    completion = read_workflow_completion(plan)
    ended = completion.get("requested_at_ns") == requested_at
    if ended and completion.get("outcome") != "Interrupted":
        print(("", ""), file=sys.stderr)
        return "", ""
    interrupted_by_shutdown = workflow_ended_during_shutdown(completion, requested_at, boot_at)
    may_resume_open_turn = not ended or interrupted_by_shutdown
    env = entry.get("launch_env") or {}
    result = ""
    vibe_turn_to_watch = ""
    if kind == "vibe":
        from session_worktree import vibe_turn_recovery_state

        turn_id = request.get("turn_id", "")
        vibe_home = vibe_home_at_project(
            env.get("VIBE_HOME") or env.get("CODEX_HOME") or "", str(entry.get("project_path") or ""),
        )
        state, completed_ns = vibe_turn_recovery_state(
            runtime_id, turn_id, vibe_home,
            boot_ns=boot_at, shutdown_interrupted=interrupted_by_shutdown,
            transcript_path=entry.get("vibe_transcript_path") or "",
            storage_root=env.get("VIBE_SESSION_LOGGING__SAVE_DIR") or "",
        )
        if state == "complete" and requested_at <= completed_ns <= time.time_ns():
            finish_registered_workflow(entry, completed_ns / 1_000_000_000, state_root)
        elif state == "prompt":
            result = BOOT_CONTINUATION_PROMPT
        elif state == "open" and may_resume_open_turn:
            vibe_turn_to_watch = turn_id
    elif kind == "grok":
        from session_worktree import grok_recovery_turn_state

        grok_home = Path(env.get("GROK_HOME") or env.get("CODEX_HOME") or Path.home() / ".grok").expanduser()
        home = Path(str(entry.get("project_path") or "")).absolute() / grok_home
        state, end_ns = grok_recovery_turn_state(runtime_id, str(home), requested_at, boot_at)
        if state == "shutdown" or _native_turn_can_continue(
            state, end_ns, requested_at, boot_at, ended=ended, confirmed=interrupted_by_shutdown,
        ):
            result = BOOT_CONTINUATION_PROMPT
    elif kind in LAUNCHER_MODEL_KINDS:
        from agent_status_publisher import codex_thread_has_active_goal
        from session_worktree import latest_provider_rollout_turn

        native = latest_provider_rollout_turn(runtime_id, str(env.get("CODEX_HOME") or ""))
        workflow_turn = request.get("turn_id")
        if native and (not workflow_turn or native[0] == workflow_turn):
            _, started_at, event, end_ns = native
            start_ns = int(started_at * 1_000_000_000)
            state = {"task_started": "open", "turn_aborted": "interrupted"}.get(event, "")
            if (0 < start_ns < boot_at and not codex_thread_has_active_goal(entry)
                    and _native_turn_can_continue(
                        state, end_ns, max(start_ns, requested_at), boot_at,
                        ended=ended, confirmed=interrupted_by_shutdown,
                    )):
                result = BOOT_CONTINUATION_PROMPT
    elif kind == "opencode":
        from acc_runtime_history import opencode_recovery_turn_state, opencode_session_database

        state, end_ns = opencode_recovery_turn_state(
            opencode_session_database(env.get("XDG_DATA_HOME") or ""),
            runtime_id, request.get("turn_id", ""), boot_at,
        )
        if _native_turn_can_continue(
            state, end_ns, requested_at, boot_at, ended=ended, confirmed=interrupted_by_shutdown,
        ):
            result = BOOT_CONTINUATION_PROMPT
    elif may_resume_open_turn:
        result = BOOT_CONTINUATION_PROMPT
        if kind == "claude":
            from acc_runtime_history import claude_turn_can_continue

            if not claude_turn_can_continue(runtime_id, env.get("CLAUDE_CONFIG_DIR") or "", requested_at, boot_at):
                result = ""
    print((result, vibe_turn_to_watch), file=sys.stderr)
    return result, vibe_turn_to_watch


def session_restore_context(
    entry: dict[str, Any],
    runtime_session_id: str = "",
) -> tuple[str, dict[str, str]]:
    """Return the default-project restore directory and child metadata.

    Codex-style transcripts can record a task worktree as their latest cwd.
    Resuming from the primary checkout and passing it explicitly keeps an old
    task branch from becoming the next session's working root.

    Args:
        entry: Persisted ACC session metadata.
        runtime_session_id: Native session id retained for API compatibility
            and diagnostic logging; it does not select a worktree.
    """
    project_path = str(entry.get("project_path") or "").strip()
    launch_env = {
        str(key): str(value)
        for key, value in dict(entry.get("launch_env") or {}).items()
    }
    kind = str(entry.get("kind") or "").strip()
    runtime_id = str(runtime_session_id or entry.get("runtime_session_id") or "").strip()
    restore_path = (
        default_project_root(project_path)
        if kind in CODEX_STYLE_RESUME_KINDS and project_path
        else project_path
    )
    if restore_path and kind in CODEX_STYLE_RESUME_KINDS:
        launch_env["CODEX_AGENT_PROJECT_PATH"] = restore_path
        launch_env["CODEX_AGENT_PROJECT_NAME"] = Path(restore_path).name
        logger.info(
            "session restore pinned to default project session=%s project=%s",
            runtime_id or "(latest)",
            restore_path,
        )
    return restore_path, launch_env


def session_has_launch_metadata(entry: dict[str, Any]) -> bool:
    """Return whether a registry row carries enough data to recreate its tmux pane."""
    return bool(build_restore_command(entry))


def session_status(entry: dict[str, Any]) -> str:
    """Return ``live``, ``reopen``, or ``gone`` for one registry row."""
    tmux_name = str(entry.get("tmux_name") or "")
    if tmux_has_session(tmux_name):
        return "live"
    if session_has_launch_metadata(entry):
        return "reopen"
    return "gone"


@log_call(logger)
def live_wrapped_sessions(
    root: Path | None = None,
    *,
    exclude_tmux_name: str | None = None,
) -> list[dict[str, Any]]:
    """Return registry entries whose tmux panes are currently live."""
    live: list[dict[str, Any]] = []
    for entry in list_sessions(root=root):
        tmux_name = str(entry.get("tmux_name") or "")
        if exclude_tmux_name and tmux_name == exclude_tmux_name:
            continue
        if session_status(entry) == "live":
            live.append(entry)
    return live


def should_attach_in_new_terminal(
    *,
    launch_env: dict[str, str] | None = None,
    root: Path | None = None,
    exclude_tmux_name: str | None = None,
    kind: str = "",
    window_class: str | None = None,
) -> bool:
    """Return whether post-wrap attach should open a separate terminal.

    Notes-originated launches already arrive inside a provider-branded Kitty
    window owned by Phrase Automation, so they continue attaching in place.
    A transfer picker window is branded for the source rather than the selected
    receiver, so transfer receivers always open their own provider terminal.
    All raw command-line launches need a new OS window because an existing
    Kitty window's application class cannot be changed reliably after mapping.
    Nested tmux callers also keep spawning separately so their monitor remains.

    A command-line launch in a Phrase-tagged project still inherits notes env
    vars. That used to look like a notes-originated launch and attach inside
    generic Kitty, so Grok (and the other providers) showed as Kitty. Only a
    window that already carries a Phrase or ACC provider class may attach in
    place.
    """
    _ = (root, exclude_tmux_name)
    transfer_receiver = bool(
        str((launch_env or {}).get(ACC_TRANSFER_SOURCE_TMUX_ENV) or "").strip()
    )
    if transfer_receiver or bool(os.environ.get("TMUX")):
        return True
    linked_to_notes = bool(
        (launch_env or {}).get(PHRASE_AUTOMATION_NOTES_FILE_ENV)
        or (launch_env or {}).get(PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID_ENV)
    )
    if not linked_to_notes:
        return True
    cls = window_class if window_class is not None else current_window_wm_class()
    in_place = window_can_attach_in_place(kind, cls)
    logger.info(
        "notes-linked attach class=%s kind=%s in_place=%s",
        cls or "(none)",
        kind or "(none)",
        in_place,
    )
    return not in_place


@log_call(logger)
def record_session(
    *,
    kind: str,
    project_path: str,
    project_name: str,
    summary: str,
    tmux_name: str,
    session_id: str | None = None,
    launch_env: dict[str, str] | None = None,
    launch_command: list[str] | None = None,
    copy_prompt: str = "",
    tracker_executable: str = "",
    runtime_session_id: str = "",
    pre_launch_runtime_session_id: str = "",
    root: Path | None = None,
) -> dict[str, Any]:
    """Create or replace a registry entry for a wrapped launch.

    A Phrase Automation note is a single direct session identity. When a new
    wrapped launch claims that note id, older registry rows remain available as
    normal ACC history but lose the two Phrase Automation link variables. This
    prevents reboot recovery and title synchronization from targeting multiple
    tmux instances for one note.
    """
    session_id = session_id or uuid.uuid4().hex
    stamp = _iso_now()
    persisted_launch_env = dict(launch_env or {})
    session_tags = (
        [TRANSFER_SESSION_TAG]
        if str(persisted_launch_env.get(ACC_TRANSFER_SOURCE_TMUX_ENV) or "").strip()
        else []
    )
    entry = {
        "id": session_id,
        "kind": kind,
        "summary": summary,
        "project_path": project_path,
        "project_name": project_name,
        "tmux_name": tmux_name,
        "created_at": stamp,
        "last_opened_at": stamp,
        "launch_env": persisted_launch_env,
        "session_tags": session_tags,
        "launch_command": list(launch_command or []),
        "copy_prompt": str(copy_prompt or ""),
        "tracker_executable": tracker_executable,
        "runtime_session_id": str(runtime_session_id or "").strip(),
        "pre_launch_runtime_session_id": str(pre_launch_runtime_session_id or "").strip(),
    }
    displaced_session_ids: list[str] = []
    note_id = str(
        entry["launch_env"].get(PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID_ENV) or ""
    ).strip()
    with locked_registry(root) as data:
        if note_id:
            for existing_id, existing in data["sessions"].items():
                if existing_id == session_id or not isinstance(existing, dict):
                    continue
                existing_env = existing.get("launch_env") or {}
                if not isinstance(existing_env, dict):
                    continue
                if (
                    str(
                        existing_env.get(
                            PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID_ENV
                        )
                        or ""
                    ).strip()
                    != note_id
                ):
                    continue
                updated_env = dict(existing_env)
                updated_env.pop(PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID_ENV, None)
                updated_env.pop(PHRASE_AUTOMATION_NOTES_FILE_ENV, None)
                existing["launch_env"] = updated_env
                data["sessions"][existing_id] = existing
                displaced_session_ids.append(existing_id)
        data["sessions"][session_id] = entry
    if displaced_session_ids:
        logger.info(
            "phrase automation note link reassigned note_id=%s new_session=%s old_sessions=%s",
            note_id,
            session_id,
            ",".join(sorted(displaced_session_ids)),
        )
    logger.info(
        "session recorded id=%s kind=%s tmux=%s project=%s",
        session_id,
        kind,
        tmux_name,
        project_path,
    )
    return entry


@log_call(logger)
def mark_transfer_source_session(
    tmux_name: str,
    root: Path | None = None,
) -> bool:
    """Add the reserved transfer marker to an existing source session.

    Existing and unknown tags are preserved, and repeated takeover attempts do
    not duplicate the marker. The caller invokes this only after its receiver
    tmux has been created successfully.

    Args:
        tmux_name: Exact tmux name persisted on the receiver as its source.
        root: Optional registry root for tests and isolated installations.

    Returns:
        ``True`` when the source registry row exists, otherwise ``False``.
    """
    wanted_tmux = str(tmux_name or "").strip()
    if not wanted_tmux:
        return False
    with locked_registry(root) as data:
        for session_id, entry in data["sessions"].items():
            if not isinstance(entry, dict):
                continue
            if str(entry.get("tmux_name") or "").strip() != wanted_tmux:
                continue
            raw_tags = entry.get("session_tags")
            tags = list(raw_tags) if isinstance(raw_tags, list) else []
            if TRANSFERRED_SOURCE_SESSION_TAG not in tags:
                tags.append(TRANSFERRED_SOURCE_SESSION_TAG)
                entry["session_tags"] = tags
                data["sessions"][session_id] = entry
                logger.info(
                    "transfer source tagged session=%s tmux=%s tag=%s",
                    session_id,
                    wanted_tmux,
                    TRANSFERRED_SOURCE_SESSION_TAG,
                )
            return True
    logger.warning("transfer source tag skipped; session missing tmux=%s", wanted_tmux)
    return False


@log_call(logger)
def restore_failed_transfer_source(receiver_id: str, root: Path | None = None) -> bool:
    """Return a failed receiver's note link and transfer eligibility to its source.

    The receiver remains in the registry for diagnosis, but loses its direct
    note link and authority to close the source. The source pane is untouched.
    """
    with locked_registry(root) as data:
        receiver = data["sessions"].get(receiver_id)
        if not isinstance(receiver, dict):
            return False
        receiver_env = dict(receiver.get("launch_env") or {})
        source_tmux = str(receiver_env.get(ACC_TRANSFER_SOURCE_TMUX_ENV) or "").strip()
        source = next(
            (row for row in data["sessions"].values()
             if isinstance(row, dict) and row.get("tmux_name") == source_tmux),
            None,
        )
        if not source:
            logger.warning("failed transfer source missing receiver=%s source=%s", receiver_id, source_tmux)
            return False
        source_env = dict(source.get("launch_env") or {})
        for key in (PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID_ENV, PHRASE_AUTOMATION_NOTES_FILE_ENV):
            value = receiver_env.pop(key, None)
            if value:
                source_env[key] = value
        receiver_env.pop(ACC_TRANSFER_SOURCE_TMUX_ENV, None)
        receiver["launch_env"] = receiver_env
        source["launch_env"] = source_env
        source["session_tags"] = [
            tag for tag in (source.get("session_tags") or [])
            if tag != TRANSFERRED_SOURCE_SESSION_TAG
        ]
    logger.warning("failed transfer restored source receiver=%s source=%s", receiver_id, source_tmux)
    return True


def transfer_receiver_health(receiver_id: str, root: Path | None = None, *, wait_seconds: float = 9.0) -> str:
    """Check that a new receiver attached and did not enter a usage-limit wait."""
    receiver = get_session(receiver_id, root=root)
    if not receiver:
        return "missing"
    tmux_name = str(receiver.get("tmux_name") or "")
    deadline = time.monotonic() + wait_seconds
    attached = False
    while True:
        if not tmux_has_session(tmux_name):
            return "missing"
        attached = attached or bool(_tmux_clients_for_session(tmux_name))
        try:
            pane = subprocess.run(
                ["tmux", "capture-pane", "-p", "-t", tmux_name, "-S", "-30"],
                capture_output=True, text=True, check=False, timeout=2,
            )
            if pane.returncode == 0 and "Usage limit reached" in pane.stdout:
                logger.warning("transfer receiver usage limited session=%s", receiver_id)
                return "usage_limited"
        except (OSError, subprocess.TimeoutExpired) as exc:
            logger.warning("transfer receiver pane unavailable session=%s error=%s", receiver_id, exc)
        if time.monotonic() >= deadline:
            break
        time.sleep(min(0.5, max(0, deadline - time.monotonic())))
    if not attached:
        logger.warning("transfer receiver not attached session=%s", receiver_id)
    return "ready" if attached else "detached"


@log_call(logger)
def touch_last_opened(session_id: str, root: Path | None = None) -> dict[str, Any] | None:
    """Update ``last_opened_at`` for one registry entry."""
    with locked_registry(root) as data:
        entry = data["sessions"].get(session_id)
        if not entry:
            return None
        entry["last_opened_at"] = _iso_now()
        data["sessions"][session_id] = entry
        return dict(entry)


@log_call(logger)
def list_sessions(root: Path | None = None) -> list[dict[str, Any]]:
    """Read registry entries sorted by ``last_opened_at`` descending.

    Writers replace the JSON atomically, so readers see a complete generation
    without taking the write lock. Status polling must not wait on a launcher
    holding that lock or rewrite thousands of unchanged bookmarks every tick.
    Missing registries are empty; other read failures propagate to the caller.
    """
    try:
        data = json.loads(registry_path(root).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    if not isinstance(data, dict):
        data = _empty_registry()
    rows = [dict(item) for item in data.get("sessions", {}).values()]
    rows.sort(key=lambda item: str(item.get("last_opened_at") or ""), reverse=True)
    return rows


@log_call(logger)
def get_session(session_id: str, root: Path | None = None) -> dict[str, Any] | None:
    """Return one registry entry by id."""
    with locked_registry(root) as data:
        entry = data.get("sessions", {}).get(session_id)
        return dict(entry) if entry else None


@log_call(logger)
def get_session_by_tmux_name(tmux_name: str, root: Path | None = None) -> dict[str, Any] | None:
    """Return the registry entry whose tmux session name matches."""
    wanted = (tmux_name or "").strip()
    if not wanted:
        return None
    for entry in list_sessions(root=root):
        if str(entry.get("tmux_name") or "") == wanted:
            return entry
    return None


@log_call(logger)
def resolve_transfer_session(
    reference: str, root: Path | None = None
) -> dict[str, Any] | None:
    """Resolve a transfer source by stable registry id or tmux session name.

    The returned copy carries ``transfer_worktree``: the live pane's linked
    worktree when detectable, otherwise the recorded project directory. The
    source session is only inspected; it remains registered and running while
    the receiving agent starts.

    Args:
        reference: ACC registry id or ``acc-*`` tmux session name.
        root: Optional registry root used by tests and alternate stores.

    Returns:
        A copied registry row with ``transfer_worktree``, or ``None`` when the
        reference is empty or unknown.
    """
    wanted = str(reference or "").strip()
    if not wanted:
        return None
    entry = get_session(wanted, root=root) or get_session_by_tmux_name(
        wanted, root=root
    )
    if entry is None:
        return None
    resolved = dict(entry)
    resolved["transfer_worktree"] = _session_worktree_path(entry)
    logger.info(
        "resolved transfer source id=%s tmux=%s worktree=%s",
        resolved.get("id"),
        resolved.get("tmux_name"),
        resolved.get("transfer_worktree"),
    )
    return resolved


@log_call(logger)
def resolve_transfer_session_by_window_title(
    title: str, root: Path | None = None
) -> dict[str, Any] | None:
    """Resolve a focused Kitty title to its registered transfer source.

    Match the title published to the live tmux window first. The desktop can
    still show that title when newer transcript activity changes the inferred
    worktree. Compare the reconstructed title for sessions without a live
    match. The changing `` ·N`` worktree-count badge is decoration.

    Parameters: title - focused Kitty window title reported by Phrase Automation;
        root - optional registry root used by tests and alternate stores.
    Returns: resolved transfer metadata, or None for ambiguous live titles or
        titles that cannot be found.
    """
    print(f"title={title} root={root}", file=sys.stderr)
    wanted = str(title or "").strip()
    if not wanted:
        print(None, file=sys.stderr)
        return None
    wanted_identity = re.sub(r" ·[0-9]+$", "", wanted)
    candidates = []
    for entry in list_sessions(root=root):
        summary = " ".join(str(entry.get("summary") or "(no summary)").split())
        description = _sanitize_window_title(window_title_description(summary), max_length=255)
        # Keep matching windows from the legacy 120-character publisher until
        # rescan reasserts their full title. Full title validation still follows.
        prefixes = {description, _sanitize_window_title(description, max_length=120)}
        if any(
            wanted_identity == prefix or wanted_identity.startswith(prefix + " - ")
            for prefix in prefixes
        ):
            candidates.append(entry)

    matches = []
    for entry in candidates:
        tmux_name = str(entry.get("tmux_name") or "").strip()
        # The exact session target also rules out tmux's prefix matching.
        live_title = current_tmux_window_name(f"={tmux_name}:") if tmux_name else ""
        if re.sub(r" ·[0-9]+$", "", live_title) == wanted_identity:
            matches.append(entry)
    if len(matches) > 1:
        logger.warning("focused transfer title matched multiple live sessions")
        print(None, file=sys.stderr)
        return None

    if not matches:
        for entry in candidates:
            composed = session_window_title(entry).strip()
            published_titles = {
                composed,
                _sanitize_window_title(composed),
                _sanitize_window_title(composed, max_length=200),
                _sanitize_window_title(composed, max_length=120),
            }
            if wanted_identity in {re.sub(r" ·[0-9]+$", "", value) for value in published_titles}:
                matches.append(entry)
                break

    if not matches:
        logger.warning("focused transfer title did not match a registered session")
        print(None, file=sys.stderr)
        return None
    entry = matches[0]
    resolved = dict(entry)
    resolved["transfer_worktree"] = _session_worktree_path(entry)
    logger.info(
        "resolved focused transfer source id=%s tmux=%s",
        resolved.get("id"),
        resolved.get("tmux_name"),
    )
    print(resolved, file=sys.stderr)
    return resolved


def worktree_list_text_for_entry(entry: dict[str, Any]) -> str:
    """Return the linked-worktree list for one ACC registry row.

    Args:
        entry: Session registry row with runtime id and project path.

    Returns:
        Repo/worktree rows, or ``""`` when the session has no linked worktrees.
    """
    from session_worktree import session_worktree_list_text

    session_id = str(entry.get("runtime_session_id") or "").strip()
    session_project = str(entry.get("project_path") or "").strip()
    if not session_id or not session_project:
        return ""
    env = dict(entry.get("launch_env") or {})
    return session_worktree_list_text(
        str(entry.get("kind") or "codex").strip() or "codex",
        session_id,
        session_project,
        str(env.get("CODEX_HOME") or ""),
    )


def resolve_session_by_window_title(
    title: str, root: Path | None = None
) -> dict[str, Any] | None:
    """Return the ACC session owning a focused Kitty title.

    Matches the stored summary as a title prefix. This must not call
    :func:`session_window_title`, which scans every session transcript and
    froze the §tw overlay on ``Linked worktrees…``.

    Args:
        title: Focused Kitty window title.
        root: Optional registry root used by tests.

    Returns:
        The matching registry row, or ``None``.
    """
    wanted = str(title or "").strip()
    if not wanted:
        return None
    matches: list[dict[str, Any]] = []
    for entry in list_sessions(root=root):
        summary = " ".join(str(entry.get("summary") or "").split())
        if summary and (wanted == summary or wanted.startswith(summary)):
            matches.append(entry)
    if not matches:
        return None
    if len(matches) == 1:
        return matches[0]

    def _score(entry: dict[str, Any]) -> int:
        """Rank a session by project and tmux-title matches."""
        score = 0
        project = Path(str(entry.get("project_path") or "")).name
        if project and project in wanted:
            score += 2
        tmux_name = str(entry.get("tmux_name") or "").strip()
        if tmux_name and tmux_name in wanted:
            score += 1
        return score

    return max(matches, key=_score)


def focused_kitty_window_title() -> str:
    """Return the focused Kitty OS window title, or ``""``.

    Uses ``xprop`` on the active window. Phrase's §tw path passes ``--title``
    explicitly; this is the CLI fallback when that flag is omitted.
    """
    try:
        root = subprocess.run(
            ["xprop", "-root", "_NET_ACTIVE_WINDOW"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except OSError:
        return ""
    match = re.search(r"window id # (0x[0-9a-fA-F]+)", root.stdout or "")
    if match is None or int(match.group(1), 16) == 0:
        return ""
    try:
        window = subprocess.run(
            ["xprop", "-id", match.group(1), "WM_CLASS", "_NET_WM_NAME"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except OSError:
        return ""
    class_match = re.search(r"WM_CLASS\(STRING\) = (.*)", window.stdout or "")
    classes = [
        value.lower()
        for value in re.findall(r'"([^"]*)"', class_match.group(1) if class_match else "")
    ]
    if not any("kitty" in name for name in classes):
        return ""
    title_match = re.search(
        r'_NET_WM_NAME\((?:UTF8_STRING|STRING)\) = "(.*)"',
        window.stdout or "",
    )
    if title_match is None:
        return ""
    title = title_match.group(1).encode().decode("unicode_escape", errors="ignore").strip()
    return title


def worktree_list_text_for_title(title: str, root: Path | None = None) -> str:
    """Return linked worktrees for the ACC session behind ``title``.

    Args:
        title: Focused Kitty window title.
        root: Optional registry root used by tests.

    Returns:
        Repo/worktree rows for that session only, or a short notice when none
        match or the session has no linked worktrees.
    """
    entry = resolve_session_by_window_title(title, root=root)
    if entry is None:
        return "No ACC session matches the focused window."
    try:
        body = worktree_list_text_for_entry(entry)
    except OSError as exc:
        logger.warning("focused worktree list failed title=%s: %s", title, exc)
        return "Could not list worktrees."
    return body.strip() or "No linked worktrees."


def bind_opencode_runtime_session(acc_id: str, feature_key: str, runtime_id: str) -> None:
    """Bind the OpenCode root conversation reported by its wrapped process.

    Parameters: acc_id - ACC registry row id; feature_key - tracked process launch key;
        runtime_id - OpenCode session id witnessed by the native plugin.
    Returns: None.
    """
    print(f'acc_id={acc_id} feature_key={feature_key} runtime_id={runtime_id}', file=sys.stderr)
    if acc_id and feature_key and re.fullmatch(r"ses_[a-zA-Z0-9]+", runtime_id):
        with locked_registry() as data:
            row = data["sessions"].get(acc_id)
            if (row and row.get("kind") == "opencode"
                    and (row.get("launch_env") or {}).get("CODEX_AGENT_FEATURE_KEY") == feature_key):
                row["runtime_session_id"] = runtime_id
                row["opencode_hook_session_id"] = runtime_id
    print(None, file=sys.stderr)


def bind_vibe_runtime_session(entry: dict[str, Any], runtime_id: str, transcript_path: Path) -> None:
    """Record the Vibe conversation and the native directory that contains its journal.

    Parameters: entry - Vibe registry row observed by the launch hook; runtime_id - native
        conversation ID; transcript_path - absolute transcript directory reported by Vibe.
    Returns: None after recording or ignoring the identity.
    """
    print(f"entry={object.__repr__(entry)} runtime_id={runtime_id} transcript_path={transcript_path}", file=sys.stderr)
    if should_accept_runtime_session_id(entry, runtime_id):
        with locked_registry() as data:
            row = data["sessions"].get(entry["id"])
            if (row and row.get("kind") == "vibe"
                    and row.get("runtime_session_id") in (None, "", runtime_id)):
                row["runtime_session_id"] = runtime_id
                row["vibe_transcript_path"] = str(transcript_path)
    print(None, file=sys.stderr)


def recover_vibe_resumed_turn(entry: dict, runtime_id: str, transcript: Path, root: Path) -> str:
    """Reconcile the workflow with the exact turn Vibe carried across reboot.

    Parameters: entry - saved ACC session; runtime_id - conversation reported by Vibe;
        transcript - native conversation directory; root - tracker state directory.
    Returns: the open resumed turn ID, or an empty string after a finish or no match.
    """
    print(f"entry={object.__repr__(entry)} runtime_id={runtime_id} transcript={transcript} root={root}", file=sys.stderr)
    from agent_workflow_status import (
        finish_registered_workflow,
        read_workflow_completion,
        read_workflow_request,
        reopen_vibe_workflow,
        workflow_ended_during_shutdown,
        workflow_request_source,
    )
    from session_worktree import vibe_turn_recovery_state

    plan = workflow_request_source(entry)
    if (plan is None or entry.get("runtime_session_id") != runtime_id
            or not transcript.is_absolute() or transcript.name != runtime_id):
        print("", file=sys.stderr)
        return ""
    request = read_workflow_request(plan)
    turn_id = request.get("turn_id")
    requested_at = request.get("requested_at_ns", 0)
    boot_at = time.time_ns() - time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    if not turn_id or not 0 < requested_at < boot_at:
        print("", file=sys.stderr)
        return ""
    try:
        receipt = transcript / "recovery-attempts.json"
        attempt = json.loads(receipt.read_bytes()) if receipt.stat().st_mtime_ns >= boot_at else None
        attempted = isinstance(attempt, dict) and attempt.get("turnId") == turn_id
    except (OSError, ValueError):
        attempted = False
    completion = read_workflow_completion(plan)
    has_saved_end = completion.get("requested_at_ns") == requested_at
    if not attempted or (has_saved_end and not workflow_ended_during_shutdown(completion, requested_at, boot_at)):
        print("", file=sys.stderr)
        return ""
    state, completed_ns = vibe_turn_recovery_state(
        runtime_id, turn_id, "", boot_ns=boot_at, transcript_path=str(transcript),
    )
    if state == "complete" and boot_at <= completed_ns <= time.time_ns():
        finish_registered_workflow(entry, completed_ns / 1_000_000_000, root)
    elif state == "open":
        if not has_saved_end or reopen_vibe_workflow(entry, requested_at, turn_id, completion, root):
            print(turn_id, file=sys.stderr)
            return turn_id
    print("", file=sys.stderr)
    return ""


@log_call(logger)
def update_runtime_session_id(
    acc_session_id: str,
    runtime_session_id: str,
    root: Path | None = None,
    *,
    require_unclaimed: bool = False,
    preserve_existing: bool = False,
) -> dict[str, Any] | None:
    """Persist the upstream agent runtime session ID for one registry row.

    Parameters: acc_session_id - registry row ID; runtime_session_id - native
        conversation ID; root - optional ACC state root; require_unclaimed -
        reject IDs already owned by another same-kind bookmark in this project;
        preserve_existing - reject a different ID if already bound.
    Returns: the updated registry row, or None when the update is rejected. An Antigravity
        bookmark keeps its first bound conversation.
    """
    print(f"acc_session_id={acc_session_id} runtime_session_id={runtime_session_id} root={root} "
          f"require_unclaimed={require_unclaimed} preserve_existing={preserve_existing}", file=sys.stderr)
    runtime_id = str(runtime_session_id or "").strip()
    if not runtime_id:
        print(None, file=sys.stderr)
        return None
    with locked_registry(root) as data:
        entry = data.get("sessions", {}).get(acc_session_id)
        if not entry:
            print(None, file=sys.stderr)
            return None
        if entry.get("kind") == "opencode" and entry.get("opencode_hook_session_id") not in (None, runtime_id):
            print(None, file=sys.stderr)
            return None
        if (preserve_existing or entry.get("kind") == "antigravity") and entry.get("runtime_session_id") not in (None, "", runtime_id):
            print(None, file=sys.stderr)
            return None
        # Read the current claims while the same lock holds off other writers.
        if require_unclaimed and runtime_id in claimed_runtime_session_ids(
            str(entry.get("project_path") or ""), str(entry.get("kind") or ""),
            exclude_session_id=acc_session_id, root=root,
        ):
            logger.info("session restore could not claim runtime id=%s acc=%s", runtime_id, acc_session_id)
            print(None, file=sys.stderr)
            return None
        if str(entry.get("runtime_session_id") or "").strip() == runtime_id:
            result = dict(entry)
            print(object.__repr__(result), file=sys.stderr)
            return result
        entry["runtime_session_id"] = runtime_id
        data["sessions"][acc_session_id] = entry
        logger.info(
            "runtime session id recorded acc=%s runtime=%s",
            acc_session_id,
            runtime_id,
        )
        result = dict(entry)
        print(object.__repr__(result), file=sys.stderr)
        return result


@log_call(logger)
def update_runtime_session_id_by_tmux(
    tmux_name: str,
    runtime_session_id: str,
    root: Path | None = None,
) -> dict[str, Any] | None:
    """Persist the upstream runtime session id keyed by tmux session name."""
    entry = get_session_by_tmux_name(tmux_name, root=root)
    if not entry:
        return None
    return update_runtime_session_id(str(entry.get("id") or ""), runtime_session_id, root=root)


def _require_retarget_rollout(entry: dict, destination_home: Path) -> tuple[str, Path, Path]:
    """Validate the exact conversation and its destination before account changes.
    Parameters: entry - current registry row; destination_home - selected account home.
    Returns: runtime id, existing rollout and accepted destination rollout path.
    """
    print(f"entry={entry} destination_home={destination_home}", file=sys.stderr)
    if entry.get("kind") != "codex":
        raise ValueError("account retargeting requires a native Codex session")
    env = entry.get("launch_env") or {}
    runtime_id = str(entry.get("runtime_session_id") or assigned_runtime_session_id(entry) or "")
    if not runtime_id or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-" for c in runtime_id):
        raise ValueError("no recorded Codex conversation to preserve; wait until its session id is available")
    source_root = Path(env.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
    from session_worktree import _session_files

    rollouts = _session_files(runtime_id, str(source_root.parent))
    if not rollouts:
        raise ValueError(f"conversation {runtime_id} is missing from the current Codex home")
    source = rollouts[0]
    destination = destination_home / "sessions" / source.relative_to(source_root)
    if (destination.exists() or destination.is_symlink()) and not (
        destination.exists() and destination.samefile(source)
    ):
        raise ValueError(f"destination already has a separate copy of conversation {runtime_id}")
    result = runtime_id, source, destination
    print(result, file=sys.stderr)
    return result


def _require_goal_schema(source: sqlite3.Connection, target: sqlite3.Connection) -> None:
    """Require matching native goal tables before changing destination records.
    Parameters: source - read-only source snapshot; target - destination transaction.
    Returns: None.
    """
    print(f"source={source} target={target}", file=sys.stderr)
    for table in ("_sqlx_migrations", "thread_goals", "thread_goal_continuation_deferrals"):
        source_columns = source.execute(f'PRAGMA table_info("{table}")').fetchall()
        target_columns = target.execute(f'PRAGMA table_info("{table}")').fetchall()
        if source_columns != target_columns or (table == "thread_goals" and not source_columns):
            raise ValueError("incompatible native Codex goal databases; update both accounts before switching")
    print(None, file=sys.stderr)


def _copy_codex_thread_goal(source_home: Path, destination_home: Path, runtime_id: str) -> None:
    """Copy one conversation's native goal and deferral using SQLite transactions.

    Read committed WAL state and retain native migration metadata for a new store.
    The current source owns absence as well as status, so return switches cannot
    resurrect stale or deleted goals. Other conversations and credentials stay local.
    Parameters: source_home - current Codex home; destination_home - selected home;
        runtime_id - exact native conversation id.
    Returns: None.
    """
    print(f"source_home={source_home} destination_home={destination_home} runtime_id={runtime_id}", file=sys.stderr)
    source_path = source_home / "goals_1.sqlite"
    target_path = destination_home / "goals_1.sqlite"
    if source_home.resolve() == destination_home.resolve():
        print(None, file=sys.stderr)
        return
    try:
        # No source store means no native goal. Avoid creating an empty store;
        # remove an older destination goal if this thread once had one there.
        if not source_path.exists():
            if target_path.exists():
                with closing(sqlite3.connect(target_path)) as target, target:
                    target.execute("DELETE FROM thread_goal_continuation_deferrals WHERE thread_id=?", (runtime_id,))
                    target.execute("DELETE FROM thread_goals WHERE thread_id=?", (runtime_id,))
            print(None, file=sys.stderr)
            return
        with closing(sqlite3.connect(source_path.resolve().as_uri() + "?mode=ro", uri=True)) as source:
            source.execute("BEGIN")
            goal = source.execute("SELECT * FROM thread_goals WHERE thread_id=?", (runtime_id,)).fetchone()
            if goal is None and not target_path.exists():
                print(None, file=sys.stderr)
                return
            fresh = not target_path.exists()
            with closing(sqlite3.connect(target_path)) as target, target:
                target.execute("PRAGMA foreign_keys=ON")
                target.execute("BEGIN IMMEDIATE")
                if fresh:
                    for (ddl,) in source.execute(
                        "SELECT sql FROM sqlite_master WHERE type='table' AND name IN "
                        "('_sqlx_migrations', 'thread_goals', 'thread_goal_continuation_deferrals')"
                    ):
                        target.execute(ddl)
                    if source.execute("SELECT 1 FROM sqlite_master WHERE name='_sqlx_migrations'").fetchone():
                        for migration in source.execute("SELECT * FROM _sqlx_migrations"):
                            target.execute("INSERT INTO _sqlx_migrations VALUES (?, ?, ?, ?, ?, ?)", migration)
                _require_goal_schema(source, target)
                deferrals = bool(source.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='thread_goal_continuation_deferrals'"
                ).fetchone())
                if deferrals:
                    target.execute("DELETE FROM thread_goal_continuation_deferrals WHERE thread_id=?", (runtime_id,))
                target.execute("DELETE FROM thread_goals WHERE thread_id=?", (runtime_id,))
                if goal is not None:
                    placeholders = ", ".join("?" for _ in goal)
                    target.execute(f"INSERT INTO thread_goals VALUES ({placeholders})", goal)
                    if deferrals:
                        for row in source.execute("SELECT * FROM thread_goal_continuation_deferrals WHERE thread_id=?", (runtime_id,)):
                            target.execute("INSERT INTO thread_goal_continuation_deferrals VALUES (?)", row)
    except sqlite3.Error as exc:
        raise ValueError(f"could not preserve native Codex goal: {exc}") from exc
    print(None, file=sys.stderr)


def update_session_codex_home(
    session_id: str,
    *,
    home: str,
    instance_id: int,
    root: Path | None = None,
    expected_runtime_id: str | None = None,
) -> dict[str, Any] | None:
    """Point one wrapped session at another ChatGPT login.

    Link the current rollout and copy its native goal before changing metadata.
    Sharing the rollout preserves appended history on return switches. Missing
    or conflicting transcripts and incompatible goal stores reject the switch
    before interrupting the pane. Boot recovery can also pin an account whose
    home already matches without moving the rollout. Credentials remain isolated.
    Parameters: session_id - ACC registry id; home - destination CODEX_HOME;
        instance_id - chosen account number; root - optional tracker state root;
        expected_runtime_id - exact ID required for a startup switch, or empty when unresolved.
    Returns: the updated registry row, or None for missing or changed session metadata.
    """
    print(f"session_id={session_id} home={home} instance_id={instance_id} root={root} "
          f"expected_runtime_id={expected_runtime_id}", file=sys.stderr)
    wanted = str(session_id or "").strip()
    dest = str(home or "").strip()
    if not wanted or not dest:
        print(None, file=sys.stderr)
        return None
    with locked_registry(root) as data:
        entry = data.get("sessions", {}).get(wanted)
        if not entry or not isinstance(entry, dict):
            print(None, file=sys.stderr)
            return None
        env = dict(entry.get("launch_env") or {})
        source_home = Path(env.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
        destination_home = Path(dest)
        startup = expected_runtime_id is not None
        if startup and entry.get("kind") != "codex":
            print(None, file=sys.stderr)
            return None
        changing_account = source_home.resolve() != destination_home.resolve()
        if not startup or changing_account:
            if startup and (not expected_runtime_id or entry.get("runtime_session_id") != expected_runtime_id):
                raise ValueError("no exact recorded Codex conversation to preserve")
            runtime_id, source, destination = _require_retarget_rollout(entry, destination_home)
            if not (destination.exists() and destination.samefile(source)):
                destination.parent.mkdir(parents=True, exist_ok=True)
                # A hard link stays discoverable and shares appended history across logins.
                os.link(source.resolve(), destination)
            _copy_codex_thread_goal(source_home, destination_home, runtime_id)
            entry["runtime_session_id"] = runtime_id
        # Taskbar schedules belong to the source account. Carrying these
        # fields into a new account would change its published arrow.
        if changing_account:
            from codex_failover import ACCOUNT_ROUTE_FIELDS

            for field in ACCOUNT_ROUTE_FIELDS:
                entry.pop(field, None)
        env["CODEX_HOME"] = dest
        env["ACC_CODEX_INSTANCE"] = str(instance_id)
        entry["launch_env"] = env
        data["sessions"][wanted] = entry
        result = dict(entry)
        print(object.__repr__(result), file=sys.stderr)
        return result


@log_call(logger)
def current_tmux_session_name() -> str:
    """Return the active tmux session name when running inside tmux."""
    if not os.environ.get("TMUX") or not shutil.which("tmux"):
        return ""
    try:
        result = subprocess.run(
            ["tmux", "display-message", "-p", "#{session_name}"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        logger.warning("tmux display-message failed: %s", exc)
        return ""
    if result.returncode != 0:
        return ""
    return (result.stdout or "").strip()


@log_call(logger)
def resolve_current_session_entry(root: Path | None = None) -> dict[str, Any] | None:
    """Return the registry row for the caller's current tmux session, if any."""
    tmux_name = current_tmux_session_name()
    if not tmux_name:
        return None
    return get_session_by_tmux_name(tmux_name, root=root)


@log_call(logger)
def kill_tmux_session(name: str) -> None:
    """Kill one tmux session by name."""
    if not name or not shutil.which("tmux"):
        return
    try:
        subprocess.run(
            ["tmux", "kill-session", "-t", name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except OSError as exc:
        logger.warning("tmux kill-session failed name=%s: %s", name, exc)


@log_call(logger)
def delete_session(session_id: str, root: Path | None = None) -> bool:
    """Remove one registry row without touching its tmux pane."""
    with locked_registry(root) as data:
        if session_id not in data.get("sessions", {}):
            return False
        del data["sessions"][session_id]
        return True


@log_call(logger)
def close_transfer_source(
    root: Path | None = None,
    *,
    before_close: Callable[[dict[str, Any], bool], bool] | None = None,
) -> tuple[bool, str]:
    """Close the source authorized by the caller's transfer metadata.

    The command intentionally accepts no target argument. It resolves the
    current ACC tmux session, reads the source tmux name stored on that
    receiver at launch, refuses self-closure, then kills and unregisters only
    the matching source row.

    Args:
        root: Optional registry root used by tests and isolated installations.
        before_close: Optional tracker callback to mark the source's process
            exit as a transfer handoff. Called with ``True`` before killing
            the source and ``False`` to undo the mark if the kill fails.

    Returns:
        ``(True, "closed")`` on success, otherwise ``(False, reason)``.
    """
    current = resolve_current_session_entry(root=root)
    if current is None:
        return False, "current_session_not_registered"
    current_tmux = str(current.get("tmux_name") or "").strip()
    launch_env = current.get("launch_env") or {}
    if not isinstance(launch_env, dict):
        return False, "not_a_transfer_receiver"
    source_tmux = str(launch_env.get(ACC_TRANSFER_SOURCE_TMUX_ENV) or "").strip()
    if not source_tmux:
        return False, "not_a_transfer_receiver"
    if source_tmux == current_tmux:
        return False, "refusing_to_close_current_session"
    source = get_session_by_tmux_name(source_tmux, root=root)
    if source is None:
        return False, "source_session_not_registered"
    if tmux_has_session(source_tmux):
        if before_close is not None and not before_close(source, True):
            logger.warning("transfer source close refused; finish suppression failed tmux=%s", source_tmux)
            return False, "source_finish_suppression_failed"
        kill_tmux_session(source_tmux)
        if tmux_has_session(source_tmux):
            if before_close is not None:
                before_close(source, False)
            logger.warning("transfer source remained live tmux=%s", source_tmux)
            return False, "source_session_close_failed"
    delete_session(str(source.get("id") or ""), root=root)
    logger.info(
        "transfer source closed receiver=%s source=%s",
        str(current.get("id") or current_tmux),
        str(source.get("id") or source_tmux),
    )
    return True, "closed"


@log_call(logger)
def prune_sessions(
    *,
    keep_tmux_name: str | None = None,
    keep_acc_id: str | None = None,
    root: Path | None = None,
) -> list[str]:
    """Kill and unregister every wrapped session except the kept one."""
    keep_id = (keep_acc_id or "").strip()
    keep_tmux = (keep_tmux_name or "").strip()
    if not keep_id and not keep_tmux:
        current = resolve_current_session_entry(root=root)
        if current:
            keep_id = str(current.get("id") or "")
            keep_tmux = str(current.get("tmux_name") or "")
    if not keep_id and not keep_tmux:
        logger.warning("prune aborted: no current wrapped acc tmux session identified")
        raise PruneNoCurrentSession("no current wrapped acc tmux session to keep")
    with locked_registry(root) as data:
        keep_found = any(
            acc_id == keep_id or str(entry.get("tmux_name") or "") == keep_tmux
            for acc_id, entry in data.get("sessions", {}).items()
        )
    if not keep_found:
        logger.warning("prune aborted: keep target missing from registry keep=%s", keep_id or keep_tmux)
        raise PruneNoCurrentSession("keep target not found in session registry")
    pruned: list[str] = []
    with locked_registry(root) as data:
        for acc_id, entry in list(data.get("sessions", {}).items()):
            tmux_name = str(entry.get("tmux_name") or "")
            if acc_id == keep_id or (keep_tmux and tmux_name == keep_tmux):
                continue
            if tmux_name:
                kill_tmux_session(tmux_name)
            del data["sessions"][acc_id]
            pruned.append(acc_id)
    logger.info(
        "sessions pruned count=%s kept=%s",
        len(pruned),
        keep_id or keep_tmux,
    )
    return pruned


@log_call(logger)
def prune_greeting_harness_sessions(
    *,
    project_path: str = "/home/mk/projects/installation_scripts",
    summary: str = "Greeting user",
    root: Path | None = None,
) -> list[str]:
    """Kill and unregister greeting-harness rows for one project path."""
    wanted = _normalize_project_path(project_path)
    label = str(summary or "").strip()
    pruned: list[str] = []
    with locked_registry(root) as data:
        for acc_id, entry in list(data.get("sessions", {}).items()):
            if str(entry.get("summary") or "").strip() != label:
                continue
            if _normalize_project_path(str(entry.get("project_path") or "")) != wanted:
                continue
            tmux_name = str(entry.get("tmux_name") or "")
            if tmux_name:
                kill_tmux_session(tmux_name)
            del data["sessions"][acc_id]
            pruned.append(acc_id)
    logger.info(
        "pruned greeting harness sessions count=%s project=%s summary=%s",
        len(pruned),
        wanted,
        label,
    )
    return pruned


def format_last_opened(value: str) -> str:
    """Render an ISO timestamp for terminal display."""
    text = (value or "").strip()
    if not text:
        return "unknown"
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return text[:16]


def format_plain_row(entry: dict[str, Any]) -> str:
    """Format one session row for ``sessions list --plain`` output."""
    summary = str(entry.get("summary") or "")
    project = str(entry.get("project_path") or "")
    opened = str(entry.get("last_opened_at") or "")
    kind = str(entry.get("kind") or "")
    tmux_name = str(entry.get("tmux_name") or "")
    return "\t".join([summary, project, opened, kind, tmux_name, str(entry.get("id") or "")])


def format_display_row(entry: dict[str, Any]) -> str:
    """Format one session row for interactive browsing."""
    summary = str(entry.get("summary") or "(no summary)")
    project = str(entry.get("project_name") or entry.get("project_path") or "")
    opened = format_last_opened(str(entry.get("last_opened_at") or ""))
    kind = str(entry.get("kind") or "")
    status = session_status(entry)
    raw_tags = entry.get("session_tags")
    tags = (
        [str(tag).strip() for tag in raw_tags if str(tag).strip()]
        if isinstance(raw_tags, list)
        else []
    )
    tag_badges = "".join(f" [#{tag}]" for tag in tags)
    return f"{opened}  [{kind}/{status}]{tag_badges}  {project}  —  {summary}"


def session_window_title(entry: dict[str, Any], *, max_length: int = 255) -> str:
    """Build the terminal title from the current editing turn when available.

    Parameters: entry - saved ACC session row; max_length - maximum terminal title length.
    Returns: the terminal title with description and linked checkout context.
    """
    print(f"entry={object.__repr__(entry)} max_length={max_length}", file=sys.stderr)
    summary = " ".join(str(entry.get("summary") or "(no summary)").split())
    project_path = str(entry.get("project_path") or "").strip()
    if not project_path:
        project_path = str(entry.get("project_name") or "").strip()
    declared = workflow_review_worktrees(entry)
    worktree_path = declared[0] if declared else _session_worktree_path(entry)
    title = build_window_title(
        summary,
        project_path,
        worktree_path=worktree_path,
    )
    runtime_id = str(entry.get("runtime_session_id") or "").strip()
    kind = str(entry.get("kind") or "").strip()
    if declared:
        title = with_worktree_count_mark(title, len(declared))
    elif runtime_id and kind in CODEX_STYLE_RESUME_KINDS | TRANSCRIPT_WORKTREE_KINDS:
        launch_env = dict(entry.get("launch_env") or {})
        roots = set(
            linked_worktrees_for_kind(
                kind, runtime_id, project_path, str(launch_env.get("CODEX_HOME") or "")
            )
        )
        active_root = linked_worktree_root(worktree_path)
        if active_root:
            roots.add(active_root)
        title = with_worktree_count_mark(title, len(roots))
    result = _sanitize_window_title(title, max_length=max_length)
    print(result, file=sys.stderr)
    return result


def _session_worktree_path(entry: dict[str, Any]) -> str:
    """Return the directory used for a session title's worktree label.

    Priority:
    1. A live pane that is itself rooted in a linked worktree. This is the
       strongest signal for agents launched directly inside their worktree.
    2. Structured transcript evidence (Codex tool ``workdir``, exec ``cmd``,
       and apply-patch paths; Claude/Grok tool targets). ACC harness
       processes normally remain at their launch checkout while tools work
       elsewhere, so a live *main-checkout* pane must not mask this evidence.
       A resolver result equal to the launch path also counts when that path
       is itself a linked worktree, as with context-transfer receivers.
    3. Live pane cwd or launch ``project_path`` fallback.
    """
    project_path = str(entry.get("project_path") or "").strip()
    tmux_name = str(entry.get("tmux_name") or "").strip()
    pane_cwd = ""
    if tmux_name and tmux_has_session(tmux_name):
        pane_cwd = tmux_pane_cwd(tmux_name)
        if pane_cwd:
            try:
                resolved = str(Path(pane_cwd).expanduser().resolve())
            except OSError:
                resolved = pane_cwd
            pane_cwd = resolved
            pane_worktree = linked_worktree_root(pane_cwd)
            if pane_worktree:
                logger.debug(
                    "title worktree from linked live pane session=%s cwd=%s root=%s",
                    tmux_name,
                    pane_cwd,
                    pane_worktree,
                )
                return pane_worktree
    kind = str(entry.get("kind") or "").strip()
    runtime_id = str(entry.get("runtime_session_id") or "").strip()
    supported = kind in CODEX_STYLE_RESUME_KINDS or kind in TRANSCRIPT_WORKTREE_KINDS
    if project_path and runtime_id and supported:
        launch_env = dict(entry.get("launch_env") or {})
        try:
            transcript_path = latest_worktree_for_kind(
                kind,
                runtime_id,
                project_path,
                str(launch_env.get("CODEX_HOME") or ""),
            )
            try:
                transcript_resolved = str(Path(transcript_path).expanduser().resolve())
                project_resolved = str(Path(project_path).expanduser().resolve())
            except OSError:
                transcript_resolved = transcript_path
                project_resolved = project_path
            # A different result is a validated linked tree. Equality can be
            # a main-checkout fallback OR a launch inside a linked worktree;
            # validate the latter instead of discarding transferred sessions.
            if transcript_resolved and (
                transcript_resolved != project_resolved
                or linked_worktree_root(transcript_resolved)
            ):
                logger.debug(
                    "title worktree from transcript or linked launch session=%s root=%s",
                    tmux_name or runtime_id,
                    transcript_resolved,
                )
                return transcript_resolved
        except Exception as exc:  # pragma: no cover - defensive title fallback
            logger.debug("worktree title lookup failed for %s: %s", runtime_id, exc)
    return pane_cwd or project_path


def _sanitize_window_title(title: str, *, max_length: int = 255) -> str:
    """Normalize a composed title without clipping its description at 120 chars.

    Parameters: title - composed window title; max_length - full title size limit.
    Returns: printable single-line title within the requested limit.
    """
    print(f"title={title} max_length={max_length}", file=sys.stderr)
    clean = " ".join((title or "").split())
    clean = "".join(char for char in clean if char.isprintable() and char not in "\r\n")
    if len(clean) > max_length:
        clean = f"{clean[: max_length - 3].rstrip()}..."
    print(clean, file=sys.stderr)
    return clean


@log_call(logger)
def set_tmux_window_title(tmux_name: str, title: str) -> None:
    """Rename the target tmux window and disable automatic renames."""
    clean = _sanitize_window_title(title)
    if not clean or not shutil.which("tmux"):
        return
    try:
        subprocess.run(
            ["tmux", "set-option", "-t", tmux_name, "automatic-rename", "off"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            ["tmux", "rename-window", "-t", tmux_name, clean],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        logger.warning("tmux rename-window failed session=%s: %s", tmux_name, exc)


def current_tmux_window_name(tmux_name: str) -> str:
    """Return the current tmux window name for ``tmux_name``, or empty."""
    name = (tmux_name or "").strip()
    if not name or not shutil.which("tmux"):
        return ""
    try:
        result = subprocess.run(
            ["tmux", "display-message", "-p", "-t", name, "#{window_name}"],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        logger.debug("tmux window name probe failed session=%s: %s", name, exc)
        return ""
    if result.returncode != 0:
        return ""
    return " ".join((result.stdout or "").split())


def _parse_tmux_client_sessions(payload: str) -> dict[str, list[tuple[int, str]]]:
    """Convert tmux's client rows into typed sessions and client identities.

    Parameters: payload - tab-separated session, client pid and tty output.
    Returns: attached clients grouped by their exact tmux session name.
    """
    print(f"payload={payload}", file=sys.stderr)
    result = {}
    for line in payload.splitlines():
        fields = line.split("\t")
        if len(fields) != 3 or not fields[0].strip():
            continue
        try:
            pid = int(fields[1].strip())
        except ValueError:
            continue
        result.setdefault(fields[0].strip(), []).append((pid, fields[2].strip()))
    print(result, file=sys.stderr)
    return result


def _tmux_client_sessions() -> dict[str, list[tuple[int, str]]]:
    """Read all attached tmux clients in one bounded subprocess.

    Parameters: none.
    Returns: attached clients grouped by session, empty when tmux is unavailable.
    """
    print("parameters=none", file=sys.stderr)
    result = {}
    if shutil.which("tmux"):
        try:
            response = subprocess.run(
                ["tmux", "list-clients", "-F", "#{client_session}\t#{client_pid}\t#{client_tty}"],
                check=False, capture_output=True, text=True, timeout=2,
            )
            if response.returncode == 0:
                result = _parse_tmux_client_sessions(response.stdout or "")
        except (OSError, subprocess.SubprocessError):
            pass
    print(result, file=sys.stderr)
    return result


def _tmux_clients_for_session(tmux_name: str) -> list[tuple[int, str]]:
    """Return attached client identities for one exact session.

    Parameters: tmux_name - the requested tmux session name.
    Returns: client pid and tty pairs, empty when the session is unattached.
    """
    print(f"tmux_name={tmux_name}", file=sys.stderr)
    name = (tmux_name or "").strip()
    result = _tmux_client_sessions().get(name, []) if name else []
    print(result, file=sys.stderr)
    return result


def transfer_receiver_console_open(source_tmux: str) -> bool:
    """Check whether a receiver linked to this source still has a console attached.

    Parameters: source_tmux - exact tmux name of the transfer source.
    Returns: whether one of its receivers has an attached tmux client.
    """
    print(f"source_tmux={source_tmux}", file=sys.stderr)
    if not source_tmux:
        print(False, file=sys.stderr)
        return False
    names = {
        str(row.get("tmux_name") or "")
        for row in list_sessions()
        if (row.get("launch_env") or {}).get(ACC_TRANSFER_SOURCE_TMUX_ENV) == source_tmux
    }
    attached = bool(names and names.intersection(_tmux_client_sessions()))
    print(attached, file=sys.stderr)
    return attached


def _environ_from_pid(pid: int) -> dict[str, str]:
    """Read ``/proc/<pid>/environ`` as a string map (best effort)."""
    try:
        raw = Path(f"/proc/{pid}/environ").read_bytes()
    except OSError:
        return {}
    env: dict[str, str] = {}
    for item in raw.split(b"\0"):
        if not item or b"=" not in item:
            continue
        key, _sep, value = item.partition(b"=")
        try:
            env[key.decode("utf-8", "replace")] = value.decode("utf-8", "replace")
        except Exception:  # pragma: no cover - defensive decode
            continue
    return env


def _set_kitty_title_for_client(
    pid: int,
    tty: str,
    title: str,
    *,
    run_kitty: Callable[..., Any] | None = None,
) -> bool:
    """Push ``title`` to the outer Kitty window that owns tmux client ``pid``.

    Kitty does not pick up bare tmux window renames when ``set-titles`` is off
    (the desktop default). Attached clients expose ``KITTY_WINDOW_ID`` and
    ``KITTY_LISTEN_ON`` in their environment; remote-control those to update the
    user-visible Mutter/taskbar title using a silent kitten that also updates
    the OS title locked by older ``--title`` launches. Falls back to an OSC-2
    write on the client tty when remote control is unavailable.

    Args:
        pid: tmux client process id.
        tty: Client tty path (``/dev/pts/N``).
        title: Already-sanitized window title.
        run_kitty: Injectable subprocess runner (tests).

    Returns:
        ``True`` when at least one outer-title path reported success.
    """
    clean = " ".join((title or "").split())
    if not clean:
        return False
    runner = run_kitty or subprocess.run
    env = _environ_from_pid(pid)
    window_id = (env.get("KITTY_WINDOW_ID") or "").strip()
    listen_on = (env.get("KITTY_LISTEN_ON") or "").strip()
    if window_id and shutil.which("kitty"):
        base = ["kitty"]
        if listen_on:
            base.extend(["@", "--to", listen_on])
        else:
            base.append("@")
        # --title locks Kitty's OS title independently of terminal/tab titles.
        # The no-UI kitten repairs already-open windows through Kitty itself.
        command = base + [
            "kitten", "--match", f"id:{window_id}",
            str(Path(__file__).with_name("kitty_session_title.py")), clean,
        ]
        try:
            result = runner(
                command, check=False, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=1,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            logger.debug("kitty title command failed pid=%s: %s", pid, exc)
        else:
            if getattr(result, "returncode", 1) == 0:
                return True
            logger.debug("kitty title command rejected pid=%s status=%s", pid, result.returncode)
    if tty:
        try:
            with Path(tty).open("w", encoding="utf-8") as stream:
                stream.write(f"\033]2;{clean}\007")
                stream.flush()
            return True
        except OSError as exc:
            logger.debug("client tty title write failed tty=%s: %s", tty, exc)
    return False


@log_call(logger)
def apply_session_window_title(tmux_name: str, title: str) -> None:
    """Set the tmux window name and every attached outer Kitty/desktop title.

    Tmux ``rename-window`` alone is not enough: with ``set-titles`` off the
    Kitty/Mutter title stays on whatever ``summarized_prompt_title`` or the
    agent TUI last painted (often the legacy ``AI · Project`` form). This is
    the single write path continuous rescan and Super+S reopen share.
    """
    clean = _sanitize_window_title(title)
    if not clean:
        return
    set_tmux_window_title(tmux_name, clean)
    clients = _tmux_clients_for_session(tmux_name)
    outer_ok = 0
    for pid, tty in clients:
        if _set_kitty_title_for_client(pid, tty, clean):
            outer_ok += 1
    if clients:
        # Debug by default: continuous rescan re-asserts every few seconds.
        logger.debug(
            "outer title apply session=%s clients=%s updated=%s title=%r",
            tmux_name,
            len(clients),
            outer_ok,
            clean,
        )


def _place_discovered_session_project(entry: dict[str, Any]) -> None:
    """Place attached windows when an unassigned launch first gains a worktree.

    Use only each tmux client's WINDOWID: the monitor's focused window belongs
    to an unrelated task. Keep the recorded launch directory unchanged.
    """
    launch_path = str(entry.get("project_path") or "").strip()
    launch_env = dict(entry.get("launch_env") or {})
    if not launch_path or resolve_project_placement(launch_path, launch_env=launch_env):
        return
    worktree = _session_worktree_path(entry)
    if not worktree or worktree == launch_path:
        return
    placement = resolve_project_placement(worktree, launch_env=launch_env)
    if not placement:
        return
    for pid, _tty in _tmux_clients_for_session(str(entry.get("tmux_name") or "")):
        window_id = _environ_from_pid(pid).get("WINDOWID", "").strip()
        if not window_id:
            continue
        try:
            schedule_window_placement(
                window_id, workspace=placement.workspace,
                monitor=placement.monitor, tile=placement.tile,
            )
        except OSError as exc:
            logger.warning(
                "discovered project placement failed session=%s: %s", entry.get("id"), exc
            )
            continue
        logger.info(
            "discovered project placement session=%s project=%s window=%s workspace=%s",
            entry.get("id"), worktree, window_id, placement.workspace,
        )


def _summary_is_fallback(entry: dict[str, Any]) -> bool:
    """Identify generated placeholders and launch-prompt fallback summaries.

    Parameters: entry - session metadata containing the summary and original prompt.
    Returns: whether a cached AI label may replace the existing summary.
    """
    print(f"entry={entry}", file=sys.stderr)
    summary = str(entry.get("summary") or "").strip()
    prompt = clean_title_prompt(str(entry.get("copy_prompt") or ""))
    result = summary in {"", TITLE_PENDING_SUMMARY, f"({entry.get('kind')})"} or bool(
        prompt and summary == prompt[:120]
    )
    print(result, file=sys.stderr)
    return result


def _recover_cached_session_summary(entry: dict[str, Any], root: Path | None) -> dict[str, Any]:
    """Promote a late session-scoped AI label while preserving concurrent edits.

    Parameters: entry - live registry row; root - optional isolated state directory.
    Returns: current registry metadata with any recovered summary persisted.
    """
    print(f"entry={entry} root={root}", file=sys.stderr)
    result = entry
    feature_key = str((entry.get("launch_env") or {}).get("CODEX_AGENT_FEATURE_KEY") or "").strip()
    if feature_key and _summary_is_fallback(entry):
        label = read_feature_label(str(entry.get("project_path") or ""), feature_key, root=root)
        if label and label != entry.get("summary"):
            with locked_registry(root) as document:
                current = document["sessions"].get(str(entry.get("id") or ""))
                if current is not None:
                    if current == entry and _summary_is_fallback(current):
                        current["summary"] = label
                    result = dict(current)
    print(result, file=sys.stderr)
    return result


def rescan_live_session_titles(
    root: Path | None = None,
    *,
    list_entries: Callable[[], list[dict[str, Any]]] | None = None,
    is_live: Callable[[str], bool] | None = None,
    read_title: Callable[[str], str] | None = None,
    write_title: Callable[[str, str], None] | None = None,
    compose_title: Callable[[dict[str, Any]], str] | None = None,
) -> int:
    """Reassert full terminal titles and save attached terminals’ current monitors.

    The monitor calls this every five seconds, recovering session-scoped cached
    AI labels that arrived after a launch fallback. Monitor observations never
    move running windows; saved displays are used only when a session is reopened.

    Parameters: root - optional registry root; list_entries - injectable session list;
        is_live - live predicate; read_title - title reader; write_title - title writer;
        compose_title - desired title builder.
    Returns: count of changed titles; monitor updates are saved independently.
    """
    print(f"root={root} list_entries={list_entries} is_live={is_live} read_title={read_title} write_title={write_title} compose_title={compose_title}", file=sys.stderr)
    entries = list_entries() if list_entries is not None else list_sessions(root=root)
    try:
        remember_session_monitors(entries, root=root)
    except (OSError, ValueError) as error:
        print(f"monitor observation unavailable: {error}", file=sys.stderr)
    live_check = is_live or tmux_has_session
    read = read_title or current_tmux_window_name
    write = write_title or apply_session_window_title
    compose = compose_title or session_window_title
    updated = 0
    for entry in entries:
        tmux_name = str(entry.get("tmux_name") or "").strip()
        if not tmux_name or not live_check(tmux_name):
            continue
        entry = _recover_cached_session_summary(entry, root)
        # Match set_tmux_window_title sanitization so a long title is not
        # rewritten every tick solely because compose uses a higher max length.
        desired = _sanitize_window_title(compose(entry))
        if not desired:
            continue
        current = read(tmux_name)
        # Always re-assert the full write path (tmux + outer Kitty). After the
        # first tmux-only fix, window names can already match while Mutter still
        # shows the legacy "AI · Project" title from launch; skipping would leave
        # the desktop stuck forever.
        write(tmux_name, desired)
        if current == desired:
            continue
        if current.endswith(" - no worktree") and not desired.endswith(" - no worktree"):
            _place_discovered_session_project(entry)
        updated += 1
        print("title rescan updated session=%s kind=%s from=%r to=%r" % (entry.get("id"), entry.get("kind"), current, desired,), file=sys.stderr)
    if updated:
        print("title rescan complete updated=%s live_checked=%s" % (updated, len(entries),), file=sys.stderr)
    print(updated, file=sys.stderr)
    return updated


@log_call(logger)
def attach_tmux_session(
    tmux_name: str,
    window_title: str = "",
    terminal_title_setter: Callable[[str], None] | None = None,
) -> int:
    """Replace the current process with ``tmux attach``.

    Args:
        tmux_name: Existing ACC tmux session to attach.
        window_title: Restored description/Git title for the tmux window.
        terminal_title_setter: Optional outer-terminal title callback used by
            CLI callers that opened a fresh Kitty window for this attach.
    """
    if not shutil.which("tmux"):
        print("tmux is not installed.", file=sys.stderr)
        return 1
    if not tmux_has_session(tmux_name):
        print(f"tmux session '{tmux_name}' no longer exists.", file=sys.stderr)
        return 1
    if window_title:
        set_tmux_window_title(tmux_name, window_title)
        if terminal_title_setter is not None:
            try:
                terminal_title_setter(window_title)
            except Exception as error:  # pragma: no cover - defensive CLI boundary
                logger.warning(
                    "terminal title restore failed session=%s error=%s",
                    tmux_name,
                    error,
                )
    logger.info("attaching tmux session=%s", tmux_name)
    os.execvp("tmux", ["tmux", "attach", "-t", tmux_name])
    return 127


def gui_overlay_available() -> bool:
    """Return whether a graphical session picker (zenity) can run."""
    display = (os.environ.get("DISPLAY") or "").strip()
    return bool(display) and shutil.which("zenity") is not None


def _runtime_user_id() -> str:
    """Return the numeric uid for the current desktop user."""
    return str(os.getuid())


def ensure_gui_session_env() -> None:
    """Populate DISPLAY/DBUS/PATH so hotkey-launched pickers can open."""
    home = Path.home()
    local_bin = home / ".local" / "bin"
    path_parts = [str(local_bin), "/usr/local/bin", "/usr/bin", "/bin"]
    existing = os.environ.get("PATH", "")
    for part in path_parts:
        if part not in existing.split(":"):
            existing = f"{part}:{existing}" if existing else part
    os.environ["PATH"] = existing
    os.environ.setdefault("DISPLAY", ":0")
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{_runtime_user_id()}"
    os.environ["XDG_RUNTIME_DIR"] = runtime
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        bus = Path(runtime) / "bus"
        if bus.exists():
            os.environ["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"


@log_call(logger)
def notify_message(message: str, *, error: bool = False) -> None:
    """Best-effort desktop notification when zenity/overlay feedback is unavailable."""
    if not shutil.which("notify-send"):
        return
    ensure_gui_session_env()
    level = "critical" if error else "info"
    try:
        subprocess.run(
            ["notify-send", f"--urgency={level}", "ACC Agent Sessions", message],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


@log_call(logger)
def show_worktree_list_overlay(text: str) -> None:
    """Show linked worktrees in a zenity text dialog, else print them.

    Args:
        text: Already-formatted repo/worktree rows for the overlay body.
    """
    body = (text or "").strip() or "No linked worktrees."
    if not gui_overlay_available():
        print(body)
        return
    ensure_gui_session_env()
    try:
        subprocess.run(
            [
                "zenity",
                "--text-info",
                "--title=ACC Linked Worktrees",
                "--width=720",
                "--height=360",
            ],
            input=body,
            text=True,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        logger.warning("worktree list overlay failed: %s", exc)
        print(body)


@log_call(logger)
def zenity_info(message: str) -> None:
    """Show a zenity info dialog (hotkey-friendly feedback)."""
    ensure_gui_session_env()
    try:
        subprocess.run(
            ["zenity", "--info", "--title=ACC Agent Sessions", f"--text={message}", "--width=420"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        logger.warning("zenity info failed: %s", exc)
        notify_message(message, error=False)


@log_call(logger)
def zenity_error(message: str) -> None:
    """Show a zenity error dialog."""
    ensure_gui_session_env()
    try:
        subprocess.run(
            ["zenity", "--error", "--title=ACC Agent Sessions", f"--text={message}", "--width=420"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        logger.warning("zenity error failed: %s", exc)
        notify_message(message, error=True)


@log_call(logger)
def pick_session_zenity(rows: list[dict[str, Any]]) -> str:
    """Return the selected session id from a zenity list dialog, or ``""``."""
    ensure_gui_session_env()
    argv = [
        "zenity",
        "--list",
        "--title=ACC Agent Sessions",
        "--text=Select a session to re-open",
        "--width=900",
        "--height=420",
        "--column=id",
        "--hide-column=1",
        "--column=Last opened",
        "--column=Kind",
        "--column=Project",
        "--column=Summary",
        "--column=Status",
    ]
    for entry in rows:
        tmux_name = str(entry.get("tmux_name") or "")
        status = session_status(entry)
        argv.extend(
            [
                str(entry.get("id") or ""),
                format_last_opened(str(entry.get("last_opened_at") or "")),
                str(entry.get("kind") or ""),
                str(entry.get("project_name") or entry.get("project_path") or ""),
                str(entry.get("summary") or ""),
                status,
            ]
        )
    try:
        result = subprocess.run(argv, check=False, capture_output=True, text=True)
    except OSError as exc:
        logger.warning("zenity list failed: %s", exc)
        return ""
    if result.returncode != 0:
        return ""
    return (result.stdout or "").strip().splitlines()[0].strip()


def place_current_window_for_project(
    project_path: str,
    *,
    launch_env: dict[str, str] | None = None,
    saved_monitor: int | None = None,
) -> None:
    """Route an in-place attach to the project's workspace, monitor and tile.

    A command-line launch (``cca``, ``cx``, …) that finds no reason to open a
    new terminal execs ``tmux attach`` inside the window the user typed in.
    Apply the project assignment to that window independently of the desktop
    where the command was issued. An unassigned monitor uses GNOME's primary
    display when it can be read. A saved session monitor takes precedence when
    reopening; running windows are only observed by the tracker.

    Placement is best effort: any failure is logged and the attach continues,
    because landing on the wrong workspace must never cost the user the agent.

    Parameters: project_path - project or worktree used for monitor lookup;
        launch_env - persisted Phrase Automation linkage for exact lookup;
        saved_monitor - remembered connected display for a reopened session.

    Returns: None.
    """
    print(f"project_path={project_path} launch_env={launch_env} saved_monitor={saved_monitor}")
    if not project_path:
        print("in-place placement skipped: launch has no project path", file=sys.stderr)
        print(None)
        return
    try:
        placement = resolve_project_placement(project_path, launch_env=launch_env)
        if not placement and saved_monitor is None:
            print(None)
            return
        schedule_window_placement(
            current_window_id(),
            workspace=placement.workspace,
            monitor=saved_monitor if saved_monitor is not None else default_placement_monitor(placement.monitor),
            tile=placement.tile,
        )
    except OSError as exc:
        print("in-place placement failed project=%s: %s" % (project_path, exc,), file=sys.stderr)
    print(None)


def _transfer_source_workspace(launch_env: Mapping[str, str] | None) -> int | None:
    """Use the source window's X11 desktop when a transferred project has no assignment."""
    source_tmux = str((launch_env or {}).get(ACC_TRANSFER_SOURCE_TMUX_ENV) or "").strip()
    xdotool = shutil.which("xdotool")
    if not source_tmux or not xdotool:
        return None
    for pid, _tty in _tmux_clients_for_session(source_tmux):
        window_id = _environ_from_pid(pid).get("WINDOWID", "").strip()
        if not window_id.isdigit():
            continue
        try:
            result = subprocess.run(
                [xdotool, "get_desktop_for_window", window_id],
                capture_output=True, text=True, check=False, timeout=2,
            )
            if result.returncode == 0:
                desktop = int(result.stdout.strip())
                if desktop >= 0:
                    workspace = desktop + 1
                    logger.info("transfer source workspace tmux=%s workspace=%s", source_tmux, workspace)
                    return workspace
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            logger.warning("transfer source workspace unavailable tmux=%s window=%s error=%s", source_tmux, window_id, exc)
    return None


# Terminals whose process remains the OS window. GNOME Terminal's client
# exits after handing the command to its server, so an early exit there is
# not proof that the window failed to map.
_FOREGROUND_TERMINAL_NAMES = frozenset({"kitty", "konsole", "xterm"})
_TERMINAL_STARTUP_GRACE_SECONDS = 1.0


def _foreground_terminal_exited(process: object, grace_seconds: float) -> bool:
    """Return whether a foreground terminal quit during startup.

    Parameters: process - spawned terminal process; grace_seconds - how long a
        still-running process is watched before it counts as staying up.

    Returns: True when the process reports an exit code within the grace period.
    """
    print(f"process={process} grace_seconds={grace_seconds}")
    poll = getattr(process, "poll", None)
    if not callable(poll):
        print(False)
        return False
    if poll() is not None:
        print(True)
        return True
    if grace_seconds <= 0:
        print(False)
        return False
    time.sleep(grace_seconds)
    exited = poll() is not None
    print(exited)
    return exited


def _terminal_stderr_text(process: object) -> str:
    """Read stderr from a terminal process that has already exited.

    Parameters: process - spawned terminal process.

    Returns: decoded stderr text, or an empty string when none is available.
    """
    print(f"process={process}")
    pipe = getattr(process, "stderr", None)
    read = getattr(pipe, "read", None)
    if not callable(read):
        print("")
        return ""
    try:
        payload = read()
    except OSError:
        print("")
        return ""
    if isinstance(payload, bytes):
        text = payload.decode("utf-8", "replace").strip()
    else:
        text = str(payload or "").strip()
    print(text)
    return text


def _notes_startup_restore_requested() -> bool:
    """Identify a background session attach requested by Notes at login.

    Parameters: none.
    Returns: whether the current attach is part of Notes login recovery.
    """
    print("parameters=none", file=sys.stderr)
    requested = os.environ.get("PHRASE_AUTOMATION_STARTUP_RESTORE") == "1"
    print(requested, file=sys.stderr)
    return requested


def _startup_session_is_hidden(session_id: str, root: Path | None) -> bool:
    """Check whether the taskbar saved this exact ACC session as hidden.

    Parameters: session_id - stable ACC registry identity; root - optional state directory.
    Returns: whether the persisted taskbar visibility list contains this session.
    """
    print(f"session_id={session_id} root={root}", file=sys.stderr)
    ledger = (root if root is not None else state_dir()) / "model-status-hidden-instances.json"
    try:
        keys = json.loads(ledger.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        keys = []
    result = isinstance(keys, list) and session_id in keys
    print(result, file=sys.stderr)
    return result


def startup_restore_monitor(monitor: int | None) -> int | None:
    """Select a connected startup display other than monitor one.

    Parameters: monitor - preferred saved or workspace display.
    Returns: a connected non-first monitor, or None if none can be verified.
    """
    print(f"monitor={monitor}")
    available = {row['monitor'] for row in read_monitor_layout() if row['monitor'] != 1}
    primary = default_placement_monitor(None)
    result = monitor if monitor in available else primary if primary in available else min(available, default=None)
    print(result)
    return result


@log_call(logger)
def spawn_terminal_with_command(
    shell_command: str,
    *,
    title: str = "ACC Agent Session",
    kind: str = "",
    project_path: str = "",
    launch_env: dict[str, str] | None = None,
    close_on_child_exit: bool = False,
    saved_monitor: int | None = None,
    hidden_startup_session_id: str = "",
) -> int:
    """Open a provider terminal on its assigned project workspace.

    A Kitty process that exits before its window maps, including the GLX
    failure that leaves only a detached tmux session, is not treated as
    success. The next emulator is tried, and the source console stays open
    unless some emulator stays up. Workspace, monitor and tile follow the
    project assignment independently of the issuing desktop. An unassigned
    monitor uses GNOME's primary display when available. A connected saved
    session monitor takes precedence on reopen. Automatic Notes startup
    avoids monitor 1 and reports the mapped, placed XIDs for a shared grid.
    An unassigned transfer uses its source window's workspace when available.

    Parameters: shell_command - command executed by the terminal's login
        shell; title - initial desktop window title; kind - agent kind used
        to select the provider window class; project_path - project or
        worktree used for workspace lookup; launch_env - persisted Phrase
        Automation linkage; close_on_child_exit - close a temporary Kitty
        window when its command returns; saved_monitor - remembered connected
        display for a reopened session; hidden_startup_session_id - saved
        hidden taskbar identity for a login launch.

    Returns: 0 when a terminal process stayed up, otherwise 1.
    """
    print(
        f"shell_command={shell_command} title={title} kind={kind} "
        f"project_path={project_path} launch_env={launch_env} "
        f"close_on_child_exit={close_on_child_exit} saved_monitor={saved_monitor} "
        f"hidden_startup_session_id={hidden_startup_session_id}"
    )
    ensure_gui_session_env()
    window_title = _sanitize_window_title(title, max_length=200) if title else "ACC Agent Session"
    script = f"export PATH=\"$HOME/.local/bin:/usr/bin:/bin\"; {shell_command}"
    placement = (
        resolve_project_placement(project_path, launch_env=launch_env)
        if project_path
        else None
    )
    workspace = placement.workspace if placement else None
    if workspace is None:
        workspace = _transfer_source_workspace(launch_env)
    monitor = saved_monitor if saved_monitor is not None else default_placement_monitor(placement.monitor if placement else None)
    startup_restore = _notes_startup_restore_requested()
    if startup_restore:
        monitor = startup_restore_monitor(monitor)
        if monitor is None:
            print("startup restore skipped: no connected monitor other than monitor 1", file=sys.stderr)
            print(1)
            return 1
    launchers: list[list[str]] = []
    if shutil.which("kitty"):
        wm_class = ensure_provider_window_icon(kind)
        class_args = ["--class", wm_class] if wm_class else []
        hidden_args = (
            ["--start-as=minimized", "--name", f"acc-hidden-startup:{hidden_startup_session_id}"]
            if hidden_startup_session_id
            else []
        )
        close_args = (
            ["--override", "close_on_child_death=yes"]
            if close_on_child_exit
            else []
        )
        launchers.append(
            [
                "kitty",
                *class_args,
                *hidden_args,
                *close_args,
                "bash",
                "-lc",
                # Initialize without --title, which freezes the OS title.
                f"printf '\\033]2;%s\\007' {shlex.quote(window_title)}; {script}",
            ]
        )
    if hidden_startup_session_id and not launchers:
        print("startup restore skipped: Kitty is unavailable for a hidden session", file=sys.stderr)
        print(1)
        return 1
    if not hidden_startup_session_id and shutil.which("gnome-terminal"):
        launchers.append(["gnome-terminal", f"--title={window_title}", "--", "bash", "-lc", script])
    if not hidden_startup_session_id and shutil.which("konsole"):
        launchers.append(["konsole", "-p", f"tabtitle={window_title}", "-e", "bash", "-lc", script])
    if not hidden_startup_session_id and shutil.which("xterm"):
        launchers.append(["xterm", "-title", window_title, "-e", "bash", "-lc", script])
    for command in launchers:
        try:
            name = Path(command[0]).name
            capture_stderr = name in _FOREGROUND_TERMINAL_NAMES
            process = subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE if capture_stderr else subprocess.DEVNULL,
                start_new_session=True,
                env={key: value for key, value in os.environ.items() if key != "PHRASE_AUTOMATION_STARTUP_RESTORE"},
            )
            if capture_stderr and _foreground_terminal_exited(
                process, _TERMINAL_STARTUP_GRACE_SECONDS
            ):
                detail = _terminal_stderr_text(process)
                print("terminal exited before mapping a window cmd=%s detail=%s" % (command[0], detail,), file=sys.stderr)
                continue
            held_stderr = getattr(process, "stderr", None)
            close_stderr = getattr(held_stderr, "close", None)
            if callable(close_stderr):
                try:
                    close_stderr()
                except OSError:
                    pass
            pid = int(getattr(process, "pid", 0) or 0)
            if startup_restore:
                ready_windows: list[str] = []
                hidden_options = {"include_minimized": True} if hidden_startup_session_id else {}
                place_terminal_process(
                    pid, workspace=workspace, monitor=monitor,
                    tile=placement.tile if placement and not hidden_startup_session_id else None,
                    ready_windows=ready_windows, **hidden_options,
                )
                print("ACC_STARTUP_READY_WINDOWS=" + " ".join(ready_windows))
            elif pid:
                schedule_terminal_placement(
                    pid,
                    workspace=workspace,
                    monitor=monitor,
                    tile=placement.tile if placement else None,
                )
            print(0)
            return 0
        except OSError as exc:
            print("terminal launch failed cmd=%s error=%s" % (command[0], exc,), file=sys.stderr)
    if startup_restore:
        print("No terminal emulator could open the selected login session.", file=sys.stderr)
    else:
        zenity_error("No terminal emulator found to attach the selected session.")
    print(1)
    return 1


def close_launching_kitty_window() -> bool:
    """Close the source Kitty pane after a raw CLI session moved to a new one.

    The remote-control process is detached because closing the source pane may
    terminate this wrapper and its shell.  Missing Kitty metadata or disabled
    remote control simply leaves the original terminal open.
    """
    window_id = (os.environ.get("KITTY_WINDOW_ID") or "").strip()
    kitty = shutil.which("kitty")
    if not window_id or not kitty:
        return False
    command = [kitty, "@"]
    listen_on = (os.environ.get("KITTY_LISTEN_ON") or "").strip()
    if listen_on:
        command.extend(["--to", listen_on])
    command.extend(["close-window", "--match", f"id:{window_id}"])
    try:
        subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        logger.warning("source Kitty close failed window_id=%s: %s", window_id, exc)
        return False
    logger.info("scheduled source Kitty close window_id=%s", window_id)
    return True


def _submit_boot_prompt(
    tmux_name: str, prompt: str, *, vibe_interrupted: Callable[[], bool] | None = None,
) -> bool:
    """Submit a continuation after the newly restored detached editor is empty.

    Parameters: tmux_name - exact restored session name; prompt - continuation text;
        vibe_interrupted - optional native interruption check for a Vibe composer.
    Returns: whether tmux delivered the input to the pane.
    """
    print(f"tmux_name={tmux_name} prompt={prompt} vibe_interrupted={vibe_interrupted}", file=sys.stderr)
    target = f"={tmux_name}:0.0"
    deadline = time.monotonic() + (15 if vibe_interrupted is not None else 10)
    submitted = False
    first_pane = None
    try:
        while time.monotonic() < deadline:
            snapshot = subprocess.run(
                ["tmux", "display-message", "-p", "-t", target,
                 "#{pane_id} #{pane_pid} #{session_attached} #{alternate_on}", ";",
                 "capture-pane", "-p", "-t", target],
                capture_output=True, text=True, errors="replace", timeout=2, check=False,
            )
            metadata, _, screen = snapshot.stdout.partition("\n")
            pane = re.fullmatch(r"(%[0-9]+) ([0-9]+) 0 ([01])", metadata)
            if snapshot.returncode or pane is None:
                break
            pane_id, pane_pid, alternate_screen = pane.groups()
            if first_pane is None:
                first_pane = (pane_id, pane_pid)
            elif (pane_id, pane_pid) != first_pane:
                break
            lines = [line.strip() for line in screen.splitlines()[-8:]]
            if vibe_interrupted is None:
                ready = "Ask anything..." in lines or "Plan something..." in lines
            else:
                borders = [index for index, line in enumerate(lines) if line.startswith("─")]
                editor = lines[borders[-2] + 1:borders[-1]] if len(borders) >= 2 else []
                empty_composer = editor[:1] == [">"] and not any(editor[1:])
                ready = alternate_screen == "1" and empty_composer and vibe_interrupted()
            if ready:
                send = " ; ".join((
                    shlex.join(["send-keys", "-t", pane_id, "-l", prompt]),
                    shlex.join(["send-keys", "-t", pane_id, "Enter"]),
                    shlex.join(["display-message", "-p", "submitted"]),
                ))
                guard = (
                    "#{&&:#{==:#{session_attached},0},"
                    f"#{{&&:#{{==:#{{pane_pid}},{pane_pid}}},"
                    "#{&&:#{==:#{pane_dead},0},#{==:#{pane_in_mode},0}}}}"
                )
                if vibe_interrupted is not None:
                    guard = f"#{{&&:{guard},#{{alternate_on}}}}"
                result = subprocess.run(
                    ["tmux", "if-shell", "-F", "-t", pane_id, guard, send],
                    capture_output=True, text=True, timeout=2, check=False,
                )
                submitted = result.returncode == 0 and result.stdout.strip() == "submitted"
                break
            time.sleep(0.5 if vibe_interrupted is not None else 0.2)
    except (OSError, subprocess.TimeoutExpired):
        pass
    print(submitted, file=sys.stderr)
    return submitted


def _prepare_codex_startup_account(
    entry: dict[str, Any], runtime_id: str, root: Path | None,
) -> dict[str, Any] | None:
    """Prepare a restored ChatGPT Codex pane to start on the preferred login.

    Parameters: entry - saved session; runtime_id - resolved native conversation;
        root - optional tracker state directory.
    Returns: launch metadata ready for restore, or None when a switch is unsafe.
    """
    print(f"entry={object.__repr__(entry)} runtime_id={runtime_id} root={root}", file=sys.stderr)
    from codex_account_instances import preferred_codex_instance, resolve_instance

    preferred = preferred_codex_instance(root)
    if not preferred:
        print(object.__repr__(entry), file=sys.stderr)
        return entry

    session_id = str(entry["id"])
    try:
        selected = resolve_instance(preferred)
        home = str(selected["home"])
        saved_env = entry.get("launch_env") or {}
        if saved_env.get("CODEX_HOME") == home and saved_env.get("ACC_CODEX_INSTANCE") == str(preferred):
            result = entry
        else:
            result = update_session_codex_home(
                session_id, home=home, instance_id=preferred, root=root, expected_runtime_id=runtime_id,
            )
    except (OSError, ValueError) as exc:
        logger.warning("session login restore could not switch id=%s to CX%s: %s", session_id, preferred, exc)
        print(f"Could not restore Codex session {session_id} on CX{preferred}: {exc}", file=sys.stderr)
        result = None
    print(object.__repr__(result), file=sys.stderr)
    return result


def _can_retry_queued_turn(
    live: bool, replace_live: bool, kind: str, override_id: str, stored_id: str,
) -> bool:
    """Require a live Codex pane and its exact recorded thread for an automatic retry.

    Parameters: live - pane exists; replace_live - respawn requested; kind - provider;
        override_id - validated retarget thread; stored_id - current registry thread.
    Returns: whether this restore can safely continue a pending turn.
    """
    print(f"live={live} replace_live={replace_live} kind={kind} override_id={override_id} "
          f"stored_id={stored_id}", file=sys.stderr)
    result = bool(live and replace_live and kind == "codex" and override_id and override_id == stored_id)
    print(result, file=sys.stderr)
    return result


@log_call(logger)
def restore_session(
    session_id: str,
    root: Path | None = None,
    *,
    runtime_session_id: str = "",
    runtime_id_resolver: Callable[[dict[str, Any]], str] | None = None,
    runtime_id_validator: Callable[[dict[str, Any], str], bool] | None = None,
    replace_live: bool = False,
    boot_restore: bool = False,
    retry_queued_turn: bool = False,
) -> bool:
    """Resume a conversation or confirm a manual retry of an unbound Vibe transfer.

    Parameters: session_id - ACC registry id; root - optional state directory;
        runtime_session_id - explicit native id; runtime_id_resolver - fallback
        lookup; runtime_id_validator - exact native session check;
        replace_live - whether to respawn a live pane;
        boot_restore - whether this request is a bulk login recovery. Login recovery
            applies the saved CX priority when creating a native Codex pane;
        retry_queued_turn - re-arm the interrupted Codex wait after account retargeting.
    Returns: whether the requested session is available or was restored.
    """
    print(f"session_id={session_id} root={root} runtime_session_id={runtime_session_id} "
          f"runtime_id_resolver={runtime_id_resolver} runtime_id_validator={runtime_id_validator} "
          f"replace_live={replace_live} boot_restore={boot_restore} retry_queued_turn={retry_queued_turn}", file=sys.stderr)
    entry = get_session(session_id, root=root)
    if not entry:
        print(False)
        return False
    tmux_name = str(entry.get("tmux_name") or "")
    live = tmux_has_session(tmux_name)
    if live and not replace_live and not retry_queued_turn:
        print(True)
        return True
    if not session_has_launch_metadata(entry):
        logger.warning("session restore missing launch metadata id=%s", session_id)
        print(False)
        return False
    kind = str(entry.get("kind") or "")
    automatic_restore = not replace_live and (boot_restore or _notes_startup_restore_requested())
    login_recovery = automatic_restore and kind != "codex"
    stored_id = str(entry.get("runtime_session_id") or "").strip()
    override_id = str(runtime_session_id or "").strip()
    if retry_queued_turn and not _can_retry_queued_turn(live, replace_live, kind, override_id, stored_id):
        print(False, file=sys.stderr)
        return False
    runtime_id = override_id
    validated_stored_id = False
    if not override_id and (kind in {"cline", "claude"} or kind in {"antigravity", "opencode"} and not stored_id):
        explicit_id = _explicit_resume_id(kind, list(entry.get("launch_command") or []))
        if explicit_id:
            validated_stored_id = runtime_id_validator is not None and runtime_id_validator(entry, explicit_id)
            if not validated_stored_id and (login_recovery or runtime_id_validator is not None):
                logger.warning("session restore could not validate explicit session id=%s kind=%s", session_id, kind)
                print(False, file=sys.stderr)
                return False
            runtime_id = explicit_id
            if runtime_id != stored_id:
                entry = update_runtime_session_id(
                    session_id, runtime_id, root=root, require_unclaimed=kind in {"antigravity", "opencode"},
                    preserve_existing=kind == "opencode",
                )
                if entry is None:
                    print(False, file=sys.stderr)
                    return False
    if not runtime_id and stored_id:
        assigned_id = assigned_runtime_session_id(entry)
        validated_stored_id = runtime_id_validator is not None and runtime_id_validator(entry, stored_id)
        if assigned_id == stored_id:
            runtime_id = stored_id
            if runtime_id_validator is not None and not validated_stored_id:
                logger.info(
                    "session restore retaining assigned runtime id=%s acc=%s",
                    stored_id,
                    session_id,
                )
        elif validated_stored_id or (runtime_id_validator is None and not login_recovery):
            runtime_id = stored_id
        else:
            logger.info(
                "session restore ignoring stale runtime id=%s acc=%s",
                stored_id,
                session_id,
            )
    if not runtime_id and kind == "opencode" and (stored_id or entry.get("opencode_hook_session_id")):
        logger.warning("session restore could not validate the native OpenCode session id=%s", session_id)
        print(False)
        return False
    # Login can recover an uncaptured provider rollout when the dispatcher can
    # match its original prompt. Project-wide "latest" is only for manual use.
    original_prompt = str(entry.get("copy_prompt") or "")
    launch_command = entry.get("launch_command") or []
    matchable_provider_launch = (
        kind in LAUNCHER_MODEL_KINDS and bool(original_prompt) and bool(launch_command)
        and str(launch_command[-1]).startswith(original_prompt)
    )
    if not runtime_id and runtime_id_resolver and (not login_recovery or matchable_provider_launch):
        candidate = str(runtime_id_resolver(entry) or "").strip()
        if candidate:
            if (runtime_id_validator is None and not login_recovery
                    or runtime_id_validator is not None and runtime_id_validator(entry, candidate)):
                updated_entry = update_runtime_session_id(
                    session_id, candidate, root=root, require_unclaimed=automatic_restore,
                )
                if updated_entry is not None or not automatic_restore:
                    runtime_id = candidate
                if automatic_restore and updated_entry is not None:
                    entry = updated_entry
            else:
                logger.info(
                    "session restore ignoring resolver runtime id=%s acc=%s",
                    candidate,
                    session_id,
                )
    if automatic_restore and kind == "codex":
        entry = _prepare_codex_startup_account(entry, runtime_id, root)
        if entry is None:
            print(False, file=sys.stderr)
            return False
    restore_path, restore_env = session_restore_context(entry, runtime_id)
    if kind == "antigravity":
        restore_env["CODEX_AGENT_TRACKER_STATE_DIR"] = str(root or state_dir())
        restore_env["ACC_ANTIGRAVITY_SESSION_ID"] = session_id if runtime_id else ""
    if kind == "vibe":
        vibe_home = vibe_home_at_project(
            restore_env.get("VIBE_HOME") or restore_env.get("CODEX_HOME") or "", restore_path,
        )
        restore_env["VIBE_HOME"] = restore_env["CODEX_HOME"] = vibe_home
    continuation = ""
    vibe_turn_to_watch = ""
    boot_at = 0
    if login_recovery:
        unique = False
        if runtime_id:
            if kind in {"cline", "claude"}:
                unique = _explicit_resume_owns_login_restore(entry, runtime_id, root)
            else:
                unique = runtime_id not in claimed_runtime_session_ids(
                    str(entry.get("project_path") or ""), kind, exclude_session_id=session_id, root=root,
                )
        if not unique:
            logger.warning("session login restore has no unique validated conversation id=%s kind=%s", session_id, kind)
            print(False, file=sys.stderr)
            return False
        if kind == "vibe":
            saved = vibe_projection_checkpoint(
                runtime_id, restore_env.get("VIBE_HOME") or restore_env.get("CODEX_HOME") or "",
                transcript_path=entry.get("vibe_transcript_path") or "",
                storage_root=restore_env.get("VIBE_SESSION_LOGGING__SAVE_DIR") or "",
            )
            if saved is not None:
                native_root, _ = saved
                if native_root.parent.name == "unified":
                    restore_env["VIBE_SESSION_LOGGING__SAVE_DIR"] = str(native_root.parent.parent)
        if validated_stored_id or runtime_id != stored_id:
            boot_at = time.time_ns() - time.clock_gettime_ns(time.CLOCK_BOOTTIME)
            continuation, vibe_turn_to_watch = _boot_continuation(entry, runtime_id, boot_at, root or state_dir())
    retry_command = []
    if kind == "vibe" and not runtime_id and not login_recovery and not replace_live:
        retry_command = _saved_vibe_transfer_command(entry)
        if retry_command:
            if not _confirm_vibe_transfer_retry():
                print(False, file=sys.stderr)
                return False
            if tmux_has_session(tmux_name):
                print(True, file=sys.stderr)
                return True
            if get_session(session_id, root=root) != entry:
                print(f"Vibe transfer changed during retry confirmation id={session_id}", file=sys.stderr)
                print(False, file=sys.stderr)
                return False
    if kind == "vibe":
        if runtime_id or retry_command:
            restore_env["ACC_VIBE_SESSION_ID"] = session_id
        else:
            # A native picker may open any Vibe conversation. Its selection
            # cannot establish the identity of this ACC bookmark.
            restore_env["ACC_VIBE_SESSION_ID"] = ""
    restore_command = retry_command or build_restore_command(
        entry,
        runtime_session_id=runtime_id,
        resume_path=(
            restore_path
            if str(entry.get("kind") or "") in CODEX_STYLE_RESUME_KINDS
            else ""
        ),
        continuation_prompt=(
            "Continue the interrupted turn from where it stopped." if retry_queued_turn else continuation
        ),
    )
    if not restore_command:
        logger.warning("session restore could not build resume command id=%s", session_id)
        print(False)
        return False
    tracker_executable = str(entry.get("tracker_executable") or "").strip() or "agent-command-center"
    inner = session_exec_argv(
        tracker_executable,
        str(entry.get("kind") or ""),
        restore_path,
        restore_env,
        restore_command,
    )
    reopened_at_ns = time.time_ns() if vibe_turn_to_watch else 0
    if live:
        try:
            result = subprocess.run(
                ["tmux", "respawn-pane", "-k", "-t", f"={tmux_name}:0.0",
                 "-c", restore_path, "bash", "-lc", build_persistent_shell_command(inner)],
                check=False, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                text=True,
            )
            rc = result.returncode
            if rc:
                logger.warning("session respawn failed id=%s: %s", session_id, result.stderr)
        except OSError as exc:
            logger.warning("session respawn failed id=%s: %s", session_id, exc)
            print(False)
            return False
    else:
        rc = create_tmux_agent_session(tmux_name, restore_path, inner)
        if rc and automatic_restore and kind == "codex" and tmux_has_session(tmux_name):
            # The other login entrypoint may have created the pane first.
            print(True, file=sys.stderr)
            return True
    if rc == 0:
        logger.info(
            "session restored id=%s tmux=%s runtime=%s",
            session_id,
            tmux_name,
            runtime_id or "(latest)",
        )
        if kind == "cline" and continuation:
            from agent_workflow_status import update_workflow_recovery, workflow_request_source

            # Cline 3 discards positional prompts on --id resume. Deliver the
            # prompt after its chat composer opens and retain the same workflow.
            submitted_at = time.time_ns()
            if _submit_boot_prompt(tmux_name, continuation):
                plan = workflow_request_source(entry)
                if plan is not None:
                    update_workflow_recovery(plan, boot_continuation_ns=submitted_at)
                logger.info("session boot continuation requested id=%s", session_id)
            else:
                logger.warning("Cline boot continuation did not reach a detached chat pane id=%s", session_id)
        elif vibe_turn_to_watch:
            from session_worktree import vibe_turn_recovery_state

            submitted = _submit_boot_prompt(
                tmux_name, BOOT_CONTINUATION_PROMPT,
                vibe_interrupted=lambda: vibe_turn_recovery_state(
                    runtime_id, vibe_turn_to_watch, restore_env.get("VIBE_HOME") or restore_env.get("CODEX_HOME") or "",
                    boot_ns=boot_at, transcript_path=entry.get("vibe_transcript_path") or "",
                    reopened_at_ns=reopened_at_ns,
                    storage_root=restore_env.get("VIBE_SESSION_LOGGING__SAVE_DIR") or "",
                )[0] == "prompt",
            )
            if submitted:
                print(f"session boot continuation requested id={session_id} after Vibe ended its recovered turn",
                      file=sys.stderr)
        elif continuation:
            logger.info("session boot continuation requested id=%s", session_id)
    print(rc == 0, file=sys.stderr)
    return rc == 0


@log_call(logger)
def reload_session(
    session_id: str,
    root: Path | None = None,
    *,
    runtime_session_id: str = "",
    runtime_id_resolver: Callable[[dict[str, Any]], str] | None = None,
    runtime_id_validator: Callable[[dict[str, Any], str], bool] | None = None,
) -> bool:
    """Recreate a session pane in its default project checkout.

    This is an explicit user-requested interruption of the existing pane. It
    preserves the registry row and resumes Codex-style conversations with an
    explicit ``--cd`` option so saved task-worktree cwd data cannot reopen the
    chooser or repin the pane.
    """
    return restore_session(
        session_id,
        root=root,
        runtime_session_id=runtime_session_id,
        runtime_id_resolver=runtime_id_resolver,
        runtime_id_validator=runtime_id_validator,
        replace_live=True,
    )


@log_call(logger)
def restore_all_sessions(
    root: Path | None = None,
    *,
    runtime_id_resolver: Callable[[dict[str, Any]], str] | None = None,
    runtime_id_validator: Callable[[dict[str, Any], str], bool] | None = None,
    kinds: frozenset[str] | None = None,
) -> int:
    """Recreate missing tmux panes and continue eligible pre-boot turns.

    Parameters: root - optional state directory; runtime_id_resolver - native
        conversation lookup; runtime_id_validator - exact native session check;
        kinds - selected harnesses, or None for every kind.
    Returns: count of available sessions restored from the registry.
    """
    print(f"root={root} runtime_id_resolver={runtime_id_resolver} "
          f"runtime_id_validator={runtime_id_validator} kinds={kinds}", file=sys.stderr)
    restored = 0
    for entry in list_sessions(root=root):
        if kinds is not None and entry.get("kind") not in kinds:
            continue
        session_id = str(entry.get("id") or "")
        if not session_id or session_status(entry) == "live":
            continue
        if restore_session(
            session_id,
            root=root,
            runtime_id_resolver=runtime_id_resolver,
            runtime_id_validator=runtime_id_validator,
            boot_restore=True,
        ):
            restored += 1
    logger.info("session restore complete count=%s", restored)
    print(restored, file=sys.stderr)
    return restored


def _normalize_project_path(project_path: str) -> str:
    """Return a resolved project path string for registry comparisons."""
    try:
        return str(Path(project_path).resolve())
    except OSError:
        return str(project_path or "").strip()


@log_call(logger)
def claimed_runtime_session_ids(
    project_path: str,
    kind: str,
    *,
    exclude_session_id: str = "",
    root: Path | None = None,
) -> set[str]:
    """Collect native conversations bound to other bookmarks in the project.

    Parameters: project_path - original directory; kind - harness; exclude_session_id -
        current ACC bookmark; root - optional registry directory.
    Returns: native IDs claimed by other bookmarks.
    """
    print(f"project_path={project_path} kind={kind} exclude_session_id={exclude_session_id} root={root}",
          file=sys.stderr)
    wanted = _normalize_project_path(project_path)
    claimed: set[str] = set()
    for row in list_sessions(root=root):
        if str(row.get("kind") or "") != kind:
            continue
        if str(row.get("id") or "") == str(exclude_session_id or "").strip():
            continue
        if _normalize_project_path(str(row.get("project_path") or "")) != wanted:
            continue
        if kind == "opencode":
            from opencode_status import session_id

            runtime_id = session_id(row)
        else:
            runtime_id = str(row.get("runtime_session_id") or "").strip()
        if runtime_id:
            claimed.add(runtime_id)
    print(claimed, file=sys.stderr)
    return claimed


def _explicit_resume_id(kind: str, command: list[str]) -> str:
    """Read the exact conversation selected by a Cline, Claude, Antigravity or OpenCode launch.

    Parameters: kind - provider; command - saved native argv.
    Returns: explicit conversation ID or an empty string.
    """
    print(f"kind={kind} command={object.__repr__(command)}", file=sys.stderr)
    if kind == "cline":
        _, options = cline_storage_options(command)
        result = options.get("--id", "")
    elif kind == "antigravity":
        _, result = antigravity_restore_options(command)
    elif kind == "opencode":
        from opencode_status import restore_options

        _, result = restore_options(command)
    else:
        _, result = claude_resume_options(command)
    print(result, file=sys.stderr)
    return result


def _explicit_resume_owns_login_restore(entry: dict[str, Any], runtime_id: str, root: Path | None) -> bool:
    """Choose one Cline or Claude bookmark for an exact conversation at login.

    Parameters: entry - bookmark being restored; runtime_id - validated session ID;
        root - optional ACC state directory.
    Returns: whether this bookmark owns the missing pane.
    """
    print(f"entry={object.__repr__(entry)} runtime_id={runtime_id} root={root}", file=sys.stderr)
    project = _normalize_project_path(str(entry.get("project_path") or ""))
    explicit = []
    competing = False
    for row in list_sessions(root=root):
        if row.get("kind") != entry.get("kind") or _normalize_project_path(str(row.get("project_path") or "")) != project:
            continue
        selected = _explicit_resume_id(str(row["kind"]), list(row.get("launch_command") or []))
        if runtime_id != (selected or row.get("runtime_session_id")):
            continue
        if row.get("id") != entry.get("id"):
            if tmux_has_session(str(row.get("tmux_name") or "")):
                print(False, file=sys.stderr)
                return False
            competing = True
        if selected:
            explicit.append(row)
    owner = max(explicit, key=lambda row: (row.get("created_at") or "", row.get("id") or ""), default=None)
    result = owner.get("id") == entry.get("id") if owner else not competing
    print(result, file=sys.stderr)
    return result


def should_accept_runtime_session_id(
    entry: dict[str, Any],
    candidate_id: str,
    *,
    root: Path | None = None,
) -> bool:
    """Return whether ``candidate_id`` is a new upstream session, not a pre-launch snapshot."""
    runtime_id = str(candidate_id or "").strip()
    if not runtime_id:
        return False
    pre_launch = str(entry.get("pre_launch_runtime_session_id") or "").strip()
    if runtime_id == pre_launch:
        return False
    existing = str(entry.get("runtime_session_id") or "").strip()
    if existing and existing != runtime_id:
        return False
    kind = str(entry.get("kind") or "")
    project_path = str(entry.get("project_path") or "")
    if runtime_id in claimed_runtime_session_ids(
        project_path,
        kind,
        exclude_session_id=str(entry.get("id") or ""),
        root=root,
    ):
        return False
    return True


@log_call(logger)
def persist_runtime_session_id_for_entry(
    entry: dict[str, Any],
    candidate_id: str,
    *,
    validator: Callable[[dict[str, Any], str], bool] | None = None,
    root: Path | None = None,
) -> dict[str, Any] | None:
    """Claim a native conversation ID without replacing a concurrent binding.

    Parameters: entry - saved launch; candidate_id - proposed conversation ID;
        validator - optional on-disk check; root - optional ACC state directory.
    Returns: the updated session or None if the capture was rejected.
    """
    print(f"entry={object.__repr__(entry)} candidate_id={candidate_id} validator={validator} root={root}", file=sys.stderr)
    runtime_id = str(candidate_id or "").strip()
    if not should_accept_runtime_session_id(entry, runtime_id, root=root):
        print(None, file=sys.stderr)
        return None
    if validator and not validator(entry, runtime_id):
        print(None, file=sys.stderr)
        return None
    result = update_runtime_session_id(
        str(entry.get("id") or ""), runtime_id, root=root, require_unclaimed=True, preserve_existing=True,
    )
    print(object.__repr__(result) if result is not None else None, file=sys.stderr)
    return result


def spawn_detached_runtime_session_id_capture(
    *,
    tracker_executable: str,
    kind: str,
    project_path: str,
    tmux_name: str,
    attempts: int = 12,
    interval_seconds: float = 5.0,
) -> None:
    """Spawn a detached tracker poll loop that survives short ``start`` subprocesses."""
    if not tracker_executable or not tmux_name:
        return
    argv = [
        tracker_executable,
        "capture-runtime-session-id",
        "--kind",
        kind,
        "--project",
        project_path,
        "--tmux-name",
        tmux_name,
        "--attempts",
        str(attempts),
        "--interval",
        str(interval_seconds),
    ]
    try:
        subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        logger.warning("detached runtime id capture spawn failed: %s", exc)


def boot_restore_selection() -> frozenset[str]:
    """Parse the login preference into harnesses eligible for detached pane recovery.

    Parameters: none.
    Returns: all registered kinds for a true toggle, the requested kinds for a
        valid list, or an empty set for disabled and unsupported settings.
    """
    print("parameters=none", file=sys.stderr)
    raw = os.environ.get("AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT", "0").strip().lower()
    if raw in TRUTHY:
        result = SESSION_KINDS
    else:
        kinds = frozenset(part.strip() for part in raw.split(","))
        # Reject the entire list, including legacy window pins, before reading history.
        result = kinds if kinds <= SESSION_KINDS else frozenset()
    print(result, file=sys.stderr)
    return result


def restore_on_boot_enabled() -> bool:
    """Report whether login recovery selects any harness.

    Parameters: none.
    Returns: True when at least one harness is selected.
    """
    print("parameters=none", file=sys.stderr)
    result = bool(boot_restore_selection())
    print(result, file=sys.stderr)
    return result


@log_call(logger)
def ensure_session_live(
    session_id: str,
    root: Path | None = None,
    *,
    runtime_id_resolver: Callable[[dict[str, Any]], str] | None = None,
    runtime_id_validator: Callable[[dict[str, Any], str], bool] | None = None,
) -> dict[str, Any] | None:
    """Return the registry row, recreating its tmux pane first when possible."""
    entry = get_session(session_id, root=root)
    if not entry:
        return None
    if session_status(entry) != "live":
        if not restore_session(
            session_id,
            root=root,
            runtime_id_resolver=runtime_id_resolver,
            runtime_id_validator=runtime_id_validator,
        ):
            return None
        entry = get_session(session_id, root=root)
    return entry


def attach_session(
    session_id: str,
    root: Path | None = None,
    *,
    runtime_id_resolver: Callable[[dict[str, Any]], str] | None = None,
    runtime_id_validator: Callable[[dict[str, Any], str], bool] | None = None,
    terminal_title_setter: Callable[[str], None] | None = None,
) -> int:
    """Attach in the current terminal and restore a saved connected monitor.

    Parameters: session_id - recorded session identity; root - optional state root;
        runtime_id_resolver - validated runtime lookup; runtime_id_validator - runtime validator;
        terminal_title_setter - optional outer terminal title callback.
    Returns: terminal attach exit status.
    """
    print(f"session_id={session_id} root={root} runtime_id_resolver={runtime_id_resolver} runtime_id_validator={runtime_id_validator} terminal_title_setter={terminal_title_setter}", file=sys.stderr)
    entry = ensure_session_live(
        session_id,
        root=root,
        runtime_id_resolver=runtime_id_resolver,
        runtime_id_validator=runtime_id_validator,
    )
    if not entry:
        print(f"Could not restore session: {session_id}", file=sys.stderr)
        print(1, file=sys.stderr)
        return 1
    touch_last_opened(session_id, root=root)
    tmux_name = str(entry.get("tmux_name") or "")
    window_title = session_window_title(entry)
    if entry.get('terminal_monitor'):
        ensure_gui_session_env()
        place_current_window_for_project(str(entry.get('project_path') or ''),
            launch_env=dict(entry.get('launch_env') or {}),
            saved_monitor=saved_monitor_target(entry.get('terminal_monitor')))
    if terminal_title_setter is None:
        result = attach_tmux_session(tmux_name, window_title=window_title)
        print(result, file=sys.stderr)
        return result
    result = attach_tmux_session(
        tmux_name,
        window_title=window_title,
        terminal_title_setter=terminal_title_setter,
    )

    print(result, file=sys.stderr)
    return result


def spawn_detached_title_reassert(
    session_id: str,
    *,
    delays_seconds: tuple[float, ...] = (0.4, 1.5, 4.0),
    tracker_executable: str | None = None,
) -> None:
    """Re-apply the full title after a new Kitty window attaches.

    Fresh launches initialize the title with OSC, then the agent TUI can
    overwrite it within the first second. Reopen/reboot work
    because Super+S / monitor rescan reassert later; brand-new windows need an
    early reassert once the tmux client (and KITTY_WINDOW_ID) exist.
    """
    sid = str(session_id or "").strip()
    if not sid:
        return
    exe = (
        (tracker_executable or "").strip()
        or shutil.which("agent-command-center")
        or shutil.which("codex-agent-tracker")
        or ""
    )
    if not exe:
        return
    # One detached process sleeps then reasserts so the launching process can
    # exit immediately after spawning Kitty.
    delay_args = " ".join(str(d) for d in delays_seconds)
    script = (
        "import time, subprocess, sys\n"
        f"exe={exe!r}; sid={sid!r}; delays=[{', '.join(repr(float(d)) for d in delays_seconds)}]\n"
        "for delay in delays:\n"
        "    time.sleep(delay)\n"
        "    subprocess.run([exe, 'reassert-session-title', sid], check=False,\n"
        "                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
    )
    try:
        subprocess.Popen(
            [sys.executable, "-c", script],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        logger.info(
            "spawned detached title reassert session=%s delays=%s",
            sid,
            delay_args,
        )
    except OSError as exc:
        logger.warning("detached title reassert spawn failed session=%s: %s", sid, exc)


@log_call(logger)
def reassert_session_title(session_id: str, root: Path | None = None) -> int:
    """Re-apply tmux + outer Kitty title for one registry session.

    Args:
        session_id: ACC registry session id.
        root: Optional registry root.

    Returns:
        0 when the session was found and titled; 1 when missing.
    """
    entry = get_session(session_id, root=root)
    if not entry:
        return 1
    tmux_name = str(entry.get("tmux_name") or "").strip()
    if not tmux_name or not tmux_has_session(tmux_name):
        return 1
    title = session_window_title(entry)
    apply_session_window_title(tmux_name, title)
    logger.info(
        "reasserted session title id=%s tmux=%s title=%r",
        session_id,
        tmux_name,
        title,
    )
    return 0


def attach_session_in_new_terminal(
    session_id: str,
    root: Path | None = None,
    *,
    runtime_id_resolver: Callable[[dict[str, Any]], str] | None = None,
    runtime_id_validator: Callable[[dict[str, Any], str], bool] | None = None,
    route_monitor: bool = False,
) -> int:
    """Reopen a recorded session on its remembered display, with saved login visibility.

    Parameters: session_id - recorded session identity; root - optional state root;
        runtime_id_resolver - validated runtime lookup; runtime_id_validator - runtime validator;
        route_monitor - apply project placement even without a saved display.
    Returns: terminal launch exit status.
    """
    print(f"session_id={session_id} root={root} runtime_id_resolver={runtime_id_resolver} runtime_id_validator={runtime_id_validator} route_monitor={route_monitor}", file=sys.stderr)
    entry = ensure_session_live(
        session_id,
        root=root,
        runtime_id_resolver=runtime_id_resolver,
        runtime_id_validator=runtime_id_validator,
    )
    if not entry:
        if _notes_startup_restore_requested():
            print(f"Could not restore session at login: {session_id}", file=sys.stderr)
        else:
            zenity_error(f"Could not restore session '{session_id}'.")
        print(1, file=sys.stderr)
        return 1
    touch_last_opened(session_id, root=root)
    tmux_name = str(entry.get("tmux_name") or "")
    title = session_window_title(entry)
    print("spawning terminal attach session=%s tmux=%s title=%s" % (session_id, tmux_name, title,), file=sys.stderr)
    # OSC-2 in the new Kitty *before* attach so the OS title matches even if
    # tmux set-titles is off; rename keeps the tmux window name in sync.
    attach_cmd = (
        f"tmux set-option -t {shlex.quote(tmux_name)} automatic-rename off 2>/dev/null || true; "
        f"tmux rename-window -t {shlex.quote(tmux_name)} {shlex.quote(title)} 2>/dev/null || true; "
        f"printf '\\033]2;%s\\007' {shlex.quote(title)}; "
        f"exec tmux attach -t {shlex.quote(tmux_name)}"
    )
    spawn_kwargs: dict[str, Any] = {
        "title": title,
        "kind": str(entry.get("kind") or ""),
    }
    if _notes_startup_restore_requested() and _startup_session_is_hidden(session_id, root):
        spawn_kwargs["hidden_startup_session_id"] = session_id
    if entry.get('terminal_monitor'):
        ensure_gui_session_env()
        saved_monitor = saved_monitor_target(entry.get('terminal_monitor'))
        if saved_monitor is not None:
            spawn_kwargs['saved_monitor'] = saved_monitor
    if route_monitor or entry.get('terminal_monitor'):
        spawn_kwargs.update(
            {
                "project_path": str(entry.get("project_path") or ""),
                "launch_env": dict(entry.get("launch_env") or {}),
            }
        )
    rc = spawn_terminal_with_command(attach_cmd, **spawn_kwargs)
    if rc == 0:
        spawn_detached_title_reassert(str(entry.get("id") or session_id))
    print(rc, file=sys.stderr)
    return rc


@log_call(logger)
def focus_attached_session_window(session_id: str, root: Path | None = None) -> bool:
    """Raise the terminal attached to a newly transferred ACC session.

    The batch picker launches receivers on their project workspaces. Read the
    attached tmux client's own WINDOWID so focus cannot land on the picker or
    on another agent's terminal. A short wait covers asynchronous Kitty attach.

    Args:
        session_id: Registry id of the receiving ACC session.
        root: Optional registry root for isolated tests.

    Returns:
        Whether a receiving terminal was found and activated.
    """
    entry = get_session(session_id, root=root)
    tmux_name = str((entry or {}).get("tmux_name") or "").strip()
    xdotool = shutil.which("xdotool")
    if not tmux_name or not xdotool:
        logger.warning("receiver focus unavailable session=%s tmux=%s", session_id, tmux_name)
        return False
    for attempt in range(20):
        for pid, _tty in _tmux_clients_for_session(tmux_name):
            window_id = _environ_from_pid(pid).get("WINDOWID", "").strip()
            if not window_id.isdigit():
                continue
            try:
                result = subprocess.run(
                    [xdotool, "windowactivate", "--sync", window_id],
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=5,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                logger.warning("receiver focus failed session=%s window=%s error=%s", session_id, window_id, exc)
                return False
            if result.returncode == 0:
                logger.info("receiver focused session=%s tmux=%s window=%s", session_id, tmux_name, window_id)
                return True
        if attempt < 19:
            time.sleep(0.1)
    logger.warning("receiver focus timed out session=%s tmux=%s", session_id, tmux_name)
    return False


def focused_transfer_quota_markup(limits: Sequence[tuple[str, int]]) -> str:
    """Render the poller's remaining-window percentages as colored quota chips.

    Parameters: limits - display label and remaining percentage per window.
    Returns: Pango markup for the row's usage column.
    """
    print(f"limits={limits}", file=sys.stderr)
    chips = []
    for label, left in limits:
        red, green, blue = gradient_rgb(left)
        color = f"#{red:02x}{green:02x}{blue:02x}"
        chips.append(
            f'<span foreground="#000000" background="{color}"> {escape(label)} {left}% </span>'
        )
    markup = "  ".join(chips) or "Usage unavailable"
    print(markup, file=sys.stderr)
    return markup


# Match the palette and type of Phrase Automation's Codex account overlay.
_FOCUSED_TRANSFER_OVERLAY_CSS = b"""
#acc-transfer-overlay {
    background: transparent;
    box-shadow: none;
}
#acc-transfer-overlay .transfer-panel {
    background-color: #455ba2;
    color: #f5f5f5;
    border: 1px solid rgba(255, 255, 255, 0.18);
    border-radius: 8px;
    padding: 14px 16px;
    font: 12pt monospace;
}
#acc-transfer-overlay .transfer-field {
    color: #e2e8ff;
    font: bold 10pt sans-serif;
}
#acc-transfer-overlay .transfer-title {
    font-size: 14pt;
    font-weight: bold;
}
#acc-transfer-overlay treeview.view {
    background-color: transparent;
    color: #f5f5f5;
}
#acc-transfer-overlay treeview.view:selected {
    background-color: rgba(24, 39, 93, 0.65);
}
#acc-transfer-overlay entry,
#acc-transfer-overlay button {
    background: rgba(24, 39, 93, 0.62);
    color: #f5f5f5;
    border: 1px solid rgba(255, 255, 255, 0.26);
    border-radius: 4px;
    box-shadow: none;
    text-shadow: none;
    caret-color: #f5f5f5;
}
#acc-transfer-overlay entry:focus,
#acc-transfer-overlay button:focus,
#acc-transfer-overlay button:hover {
    border-color: #ffffff;
}
#acc-transfer-overlay entry placeholder,
#acc-transfer-overlay entry:disabled {
    color: #e2e8ff;
}
"""


def pick_focused_transfer_destination(
    title: str, destinations: Sequence[tuple[str, str, int | None, list[tuple[str, int]]]],
    models_by_harness: Mapping[str, Sequence[tuple[str, str, bool]]],
    efforts_for_selection: Callable[[str, str | None], Sequence[tuple[str, str, bool]]],
) -> tuple[str, int | None, str, str | None, str | None] | None:
    """Choose one transfer destination in a centered blue desktop overlay.

    Parameters: title - menu title; destinations - label, harness, optional CX account and quota windows per row.
        models_by_harness - receiver catalogs; efforts_for_selection - supported tiers for a model.
    Returns: harness, optional CX account, instructions, model and effort, or None when closed.
    """
    print(f"title=<redacted> destinations={destinations} "
          f"models_by_harness={models_by_harness} efforts_for_selection={efforts_for_selection}", file=sys.stderr)
    if not destinations:
        notify_message("No transfer destinations available.")
        print(None, file=sys.stderr)
        return None
    ensure_gui_session_env()
    try:
        import gi

        gi.require_version("Gdk", "3.0")
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gdk, Gtk, Pango
    except (ImportError, ValueError):
        notify_message("The transfer menu requires GTK 3.", error=True)
        print(None, file=sys.stderr)
        return None
    if not Gtk.init_check()[0]:
        print("No graphical display available for the transfer menu.", file=sys.stderr)
        print(None, file=sys.stderr)
        return None

    dialog = Gtk.Dialog(title=title)
    dialog.set_name("acc-transfer-overlay")
    dialog.set_decorated(False)
    dialog.set_position(Gtk.WindowPosition.CENTER)
    dialog.set_keep_above(True)
    dialog.set_skip_taskbar_hint(True)
    dialog.set_skip_pager_hint(True)
    screen = dialog.get_screen()
    visual = screen.get_rgba_visual()
    if visual is not None:
        dialog.set_visual(visual)
    rows = Gtk.ListStore(str, str)
    for label, _harness, _account, limits in destinations:
        rows.append([label, focused_transfer_quota_markup(limits)])
    view = Gtk.TreeView(model=rows)
    view.set_headers_visible(False)
    name = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END, ypad=6)
    column = Gtk.TreeViewColumn("Destination", name, text=0)
    column.set_min_width(200)
    column.set_expand(True)
    view.append_column(column)
    view.set_enable_search(False)
    view.append_column(Gtk.TreeViewColumn("Remaining", Gtk.CellRendererText(), markup=1))
    view.connect("row-activated", lambda *_args: dialog.response(Gtk.ResponseType.OK))
    fields = Gtk.Grid(column_spacing=12, row_spacing=5)
    models = Gtk.ComboBoxText(hexpand=True)
    efforts = Gtk.ComboBoxText()
    selectors = (
        (models, "Model   Alt+K / Alt+L"),
        (efforts, "Reasoning effort   Alt+, / Alt+."),
    )
    for pos, (combo, caption) in enumerate(selectors):
        label = Gtk.Label(label=caption, xalign=0)
        label.get_style_context().add_class("transfer-field")
        label.set_mnemonic_widget(combo)
        fields.attach(label, pos, 0, 1, 1)
        fields.attach(combo, pos, 1, 1, 1)
    models.get_cells()[0].set_property("ellipsize", Pango.EllipsizeMode.END)
    models.get_cells()[0].set_property("max-width-chars", 35)
    harness = None

    def populate(combo, options, fallback, preferred=None):
        """Install valid catalog choices and select a compatible default.
        Parameters: combo - selector; options - labeled IDs and defaults; fallback - empty label; preferred - prior ID.
        Returns: None.
        """
        print(f"combo={combo} options={options} fallback={fallback} preferred={preferred}", file=sys.stderr)
        combo.remove_all()
        selected = 0
        for index, (label, value, default) in enumerate(options):
            if combo is models and not label.startswith("Configured — "):
                label = label.partition(" — ")[0]
            combo.append(value, label)
            if default:
                selected = index
        if not options:
            combo.append_text(fallback)
        combo.set_sensitive(len(options) > 1)
        if not preferred or not combo.set_active_id(preferred):
            combo.set_active(selected)
        print(None, file=sys.stderr)

    def update_efforts(combo):
        """Reconcile reasoning with the current model.
        Parameters: combo - model selector.
        Returns: None.
        """
        print(f"combo={combo}", file=sys.stderr)
        if combo.get_active() >= 0:
            tiers = efforts_for_selection(harness, combo.get_active_id() or None)
            if tiers and not any(default for _, _, default in tiers):
                tiers = [("Default", "", True), *tiers]
            populate(efforts, tiers, "Not applicable", efforts.get_active_id())
        print(None, file=sys.stderr)

    def update_receiver(selection):
        """Refresh selectors only when the receiving harness changes.
        Parameters: selection - destination tree selection.
        Returns: None.
        """
        print(f"selection={selection}", file=sys.stderr)
        nonlocal harness
        store, row = selection.get_selected()
        if row is not None:
            receiver = destinations[store.get_path(row).get_indices()[0]][1]
            if receiver != harness:
                harness = receiver
                efforts.remove_all()
                populate(models, models_by_harness.get(harness, ()), "Provider default")
        print(None, file=sys.stderr)

    def move_destination(direction):
        """Move the highlighted row without taking focus from the editor.
        Parameters: direction - negative for up, positive for down.
        Returns: None.
        """
        print(f"direction={direction}", file=sys.stderr)
        store, row = view.get_selection().get_selected()
        if row is not None:
            adjacent = store.iter_previous(row) if direction < 0 else store.iter_next(row)
            if adjacent is not None:
                view.set_cursor(store.get_path(adjacent))
        print(None, file=sys.stderr)

    # Notes steps effort within the supported range. Legacy Alt+E cycles.
    shortcuts = {
        Gdk.KEY_k: (models, -1, True),
        Gdk.KEY_l: (models, 1, True),
        Gdk.KEY_m: (models, 1, True),
        Gdk.KEY_comma: (efforts, -1, False),
        Gdk.KEY_period: (efforts, 1, False),
        Gdk.KEY_e: (efforts, 1, True),
    }

    def step_selector(combo, direction, wrap):
        """Move within the current receiver's available options.
        Parameters: combo - selector; direction - signed step; wrap - cycle past the endpoints.
        Returns: None.
        """
        print(f"combo={combo} direction={direction} wrap={wrap}", file=sys.stderr)
        if combo.get_sensitive():
            count = len(combo.get_model())
            target = combo.get_active() + direction
            combo.set_active(target % count if wrap else max(0, min(target, count - 1)))
        print(None, file=sys.stderr)

    def handle_key(window, event):
        """Route confirmation, destination and selector keys within the picker.
        Parameters: window - transfer dialog; event - GTK key press.
        Returns: whether the picker consumed the key.
        """
        print(f"window={window} event={event}", file=sys.stderr)
        handled = True
        modifiers = event.state & Gtk.accelerator_get_default_mod_mask()
        if modifiers == Gdk.ModifierType.MOD1_MASK and event.keyval in shortcuts:
            step_selector(*shortcuts[event.keyval])
        elif modifiers:
            handled = False
        elif event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            window.response(Gtk.ResponseType.OK)
        elif event.keyval == Gdk.KEY_Escape:
            window.response(Gtk.ResponseType.CANCEL)
        elif window.get_focus() == instructions and event.keyval in (Gdk.KEY_Up, Gdk.KEY_Down):
            move_destination(-1 if event.keyval == Gdk.KEY_Up else 1)
        else:
            handled = False
        print(handled, file=sys.stderr)
        return handled

    models.connect("changed", update_efforts)
    view.get_selection().connect("changed", update_receiver)
    dialog.connect("key-press-event", handle_key)
    view.set_cursor(0)
    scroll = Gtk.ScrolledWindow()
    scroll.set_propagate_natural_height(True)
    scroll.set_propagate_natural_width(True)
    scroll.set_min_content_width(560)
    scroll.set_max_content_width(880)
    scroll.set_max_content_height(260)
    scroll.add(view)
    instructions = Gtk.Entry()
    guide = Gtk.Box(spacing=12)
    caption = Gtk.Label(label="Instructions (optional)", xalign=0)
    caption.set_mnemonic_widget(instructions)
    hint = Gtk.Label(label="↑ / ↓  Destination     Enter  Transfer     Esc  Cancel", xalign=1)
    guide.get_style_context().add_class("transfer-field")
    guide.pack_start(caption, False, False, 0)
    guide.pack_end(hint, False, False, 0)
    content = dialog.get_content_area()
    content.get_style_context().add_class("transfer-panel")
    content.set_spacing(8)
    heading = Gtk.Label(label=title, xalign=0, ellipsize=Pango.EllipsizeMode.END)
    heading.set_tooltip_text(title)
    heading.get_style_context().add_class("transfer-title")
    for index, widget in enumerate((heading, guide, instructions, scroll, fields)):
        content.pack_start(widget, widget is scroll, True, 0)
        content.reorder_child(widget, index)

    destination = None
    style = Gtk.CssProvider()
    style.load_from_data(_FOCUSED_TRANSFER_OVERLAY_CSS)
    Gtk.StyleContext.add_provider_for_screen(screen, style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    try:
        dialog.show_all()
        instructions.grab_focus()
        if dialog.run() == Gtk.ResponseType.OK:
            model, row = view.get_selection().get_selected()
            if row is not None:
                index = model.get_path(row).get_indices()[0]
                _label, harness, account, _limits = destinations[index]
                destination = (harness, account, instructions.get_text(),
                               models.get_active_id() or None, efforts.get_active_id() or None)
    finally:
        dialog.destroy()
        # Receiver startup can block for seconds without another GTK iteration.
        screen.get_display().sync()
        Gtk.StyleContext.remove_provider_for_screen(screen, style)
    print(None if destination is None else (*destination[:2], "<redacted>", *destination[3:]), file=sys.stderr)
    return destination


def _prepare_terminal_menu() -> None:
    """Stop mouse reporting inherited from a prior TUI before reading keys."""
    if sys.stdout.isatty():
        sys.stdout.write("\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1006l\x1b[?25h")
        sys.stdout.flush()


def _read_key() -> str:
    """Read one complete key, CSI/SS3 sequence, or mouse report from the TTY."""
    if not sys.stdin.isatty():
        return ""
    fd = sys.stdin.fileno()
    try:
        old = termios.tcgetattr(fd)
    except termios.error:
        return ""
    try:
        tty.setraw(fd)
        ch = os.read(fd, 1)
        if not ch:
            return ""
        if ch == b"\x1b":
            readable, _, _ = select.select([fd], [], [], 0.05)
            if not readable:
                return "\x1b"
            second = os.read(fd, 1)
            if second not in {b"[", b"O"}:
                return (ch + second).decode("utf-8", "replace")
            sequence = bytearray(ch + second)
            # CSI mouse reports contain coordinates and can be much longer
            # than arrow keys. Consume through the final byte so their tail
            # never becomes prompt text or masks a following Escape press.
            for _ in range(64):
                readable, _, _ = select.select([fd], [], [], 0.05)
                if not readable:
                    break
                part = os.read(fd, 1)
                if not part:
                    break
                sequence.extend(part)
                if 0x40 <= part[0] <= 0x7e:
                    break
            return sequence.decode("utf-8", "replace")
        if ch in {b"\r", b"\n"}:
            return "\n"
        if ch == b"\x03":
            raise KeyboardInterrupt
        return ch.decode("utf-8", "replace")
    finally:
        try:
            termios.tcsetattr(fd, termios.TCSANOW, old)
        except termios.error as exc:
            logger.warning("terminal input settings could not be restored: %s", exc)


def _render_transfer_picker(
    instruction: str,
    rows: Sequence[tuple[str, Any]],
    selected: int,
    *,
    heading: str = "",
    extra_text: str | None = None,
    caret: int = 0,
) -> None:
    """Draw the shared selection list for individual and STOPPED batch transfers."""
    sys.stdout.write("\033[2J\033[H")
    if heading:
        print(heading)
    print(instruction)
    if extra_text is not None:
        print("Type extra instructions; Left/Right edit text")
    print()
    for index, (label, _value) in enumerate(rows):
        print(f"{'>' if index == selected else ' '} {label}")
    if extra_text is not None:
        print()
        print(f"Extra instructions: {extra_text[:caret]}█{extra_text[caret:]}")
    sys.stdout.flush()


@log_call(logger)
def select_codex_transfer_destination(
    options: Sequence[tuple[str, int, bool]], source_count: int
) -> int | None:
    """Pick one registered destination account for a STOPPED Codex batch.

    Args:
        options: Transfer-picker account rows (label, id, selected).
        source_count: Number of eligible source terminals shown for confirmation.

    Returns:
        The selected account id, or ``None`` when cancelled or unavailable.
    """
    if not sys.stdin.isatty() or not options:
        logger.warning("batch transfer picker unavailable tty=%s options=%s", sys.stdin.isatty(), len(options))
        return None
    _prepare_terminal_menu()
    selected = next((index for index, row in enumerate(options) if row[2]), 0)
    while True:
        _render_transfer_picker(
            "Choose Codex account (Up/Down CX, Enter transfer, Esc cancel)",
            [(label, instance_id) for label, instance_id, _current in options],
            selected,
            heading=f"Transfer {source_count} STOPPED Codex window(s) to account",
        )
        try:
            key = _read_key()
        except KeyboardInterrupt:
            return None
        if not key:
            logger.warning("batch transfer picker input closed")
            return None
        if key == "\x1b":
            return None
        if key == "\x1b[A":
            selected = (selected - 1) % len(options)
        elif key == "\x1b[B":
            selected = (selected + 1) % len(options)
        elif key in {"\n", "\r"}:
            destination = options[selected][1]
            logger.info("batch transfer destination selected instance=%s sources=%s", destination, source_count)
            return destination


@log_call(logger)
def select_transfer_agent_interactive(
    source_session: str,
    options: Sequence[tuple[str, str]],
    transfer_fn: Callable[
        [str, str, str, int | None, str | None, str | None], int
    ],
    *,
    codex_instances: Sequence[tuple[str, int, bool]] = (),
    models_by_harness: Mapping[
        str, Sequence[tuple[str, str, bool]]
    ] | None = None,
    efforts_for_selection: Callable[
        [str, str | None], Sequence[tuple[str, str, bool]]
    ] | None = None,
) -> int:
    """Pick a receiver/account/model/effort and edit guidance in one menu.

    Up/Down are the only selection keys. Left/Right move the text caret,
    printable input (including digits) edits the prompt, and Enter confirms the
    active stage. Codex adds a registered-CX stage, and providers with shared
    model catalogs add a model stage. Providers with reasoning controls then
    add a model-aware effort stage. Escape walks back one stage or cancels from
    the agent stage. Keeping navigation vertical prevents provider, account,
    model, or effort shortcuts from stealing receiver-prompt characters.

    Args:
        source_session: Stable registry id or tmux name of the source.
        options: ``(label, harness)`` rows from ACC's shared harness catalog.
        transfer_fn: Callback receiving source, harness, edited prompt, the
            selected Codex instance id, model id, and reasoning effort.
        codex_instances: ``(label, id, selected)`` registered account rows.
        models_by_harness: Harness-keyed ``(label, model, selected)`` rows from
            ACC's shared provider model catalogs.
        efforts_for_selection: Callback returning valid ``(label, effort,
            selected)`` rows for the active provider/model pair.

    Returns:
        Callback status, or zero when cancelled / unavailable.
    """
    if not sys.stdin.isatty() or not options:
        logger.warning(
            "transfer agent menu unavailable tty=%s options=%s",
            sys.stdin.isatty(),
            len(options),
        )
        return 0
    _prepare_terminal_menu()
    model_rows_by_harness = models_by_harness or {}
    stage = "agent"
    selected = 0
    instance_selected = next(
        (index for index, row in enumerate(codex_instances) if row[2]), 0
    )
    model_selected = {
        harness: next((index for index, row in enumerate(rows) if row[2]), 0)
        for harness, rows in model_rows_by_harness.items()
    }
    effort_selected: dict[tuple[str, str], int] = {}
    text = ""
    caret = 0
    while True:
        harness = options[selected][1]
        model_rows = model_rows_by_harness.get(harness, ())
        model = (
            model_rows[model_selected.get(harness, 0)][1]
            if model_rows
            else None
        )
        effort_rows = tuple(
            efforts_for_selection(harness, model)
            if efforts_for_selection is not None
            else ()
        )
        effort_key = (harness, model or "")
        if effort_key not in effort_selected:
            effort_selected[effort_key] = next(
                (index for index, row in enumerate(effort_rows) if row[2]), 0
            )
        if stage == "effort":
            instruction = "Choose reasoning effort (Up/Down effort, Enter launch, Esc back)"
            active_rows = [
                (label, effort) for label, effort, _ in effort_rows
            ]
            active_selected = effort_selected[effort_key]
        elif stage == "model":
            instruction = "Choose receiver model (Up/Down model, Enter select, Esc back)"
            active_rows = [(label, model) for label, model, _ in model_rows]
            active_selected = model_selected.get(harness, 0)
        elif stage == "instance":
            instruction = "Choose Codex account (Up/Down CX, Enter select, Esc back)"
            active_rows = [
                (label, instance_id)
                for label, instance_id, _ in codex_instances
            ]
            active_selected = instance_selected
        else:
            instruction = "Transfer session to agent (Up/Down agent, Enter select, Esc cancel)"
            active_rows = list(options)
            active_selected = selected
        _render_transfer_picker(
            instruction, active_rows, active_selected,
            extra_text=text, caret=caret,
        )
        try:
            key = _read_key()
        except KeyboardInterrupt:
            print()
            return 0
        if not key:
            logger.warning("transfer agent picker input closed source=%s", source_session)
            return 0
        if key == "\x1b":
            if stage == "effort":
                if model_rows:
                    stage = "model"
                elif harness == "ca" and codex_instances:
                    stage = "instance"
                else:
                    stage = "agent"
                continue
            if stage == "model":
                stage = (
                    "instance"
                    if harness == "ca" and codex_instances
                    else "agent"
                )
                continue
            if stage == "instance":
                stage = "agent"
                continue
            print()
            return 0
        if key in {"\x1b[A"}:
            if stage == "effort":
                effort_selected[effort_key] = (
                    effort_selected[effort_key] - 1
                ) % len(effort_rows)
            elif stage == "model":
                model_selected[harness] = (
                    model_selected.get(harness, 0) - 1
                ) % len(model_rows)
            elif stage == "instance":
                instance_selected = (instance_selected - 1) % len(codex_instances)
            else:
                selected = (selected - 1) % len(options)
        elif key in {"\x1b[B"}:
            if stage == "effort":
                effort_selected[effort_key] = (
                    effort_selected[effort_key] + 1
                ) % len(effort_rows)
            elif stage == "model":
                model_selected[harness] = (
                    model_selected.get(harness, 0) + 1
                ) % len(model_rows)
            elif stage == "instance":
                instance_selected = (instance_selected + 1) % len(codex_instances)
            else:
                selected = (selected + 1) % len(options)
        elif key == "\x1b[D":
            caret = max(0, caret - 1)
        elif key == "\x1b[C":
            caret = min(len(text), caret + 1)
        elif key in {"\x7f", "\b"}:
            if caret:
                text = text[: caret - 1] + text[caret:]
                caret -= 1
        elif key in {"\n", "\r"}:
            if stage == "agent" and harness == "ca" and codex_instances:
                stage = "instance"
                continue
            if stage in {"agent", "instance"} and model_rows:
                stage = "model"
                continue
            if stage in {"agent", "instance", "model"} and effort_rows:
                stage = "effort"
                continue
            instance_id = (
                codex_instances[instance_selected][1]
                if harness == "ca" and codex_instances
                else None
            )
            selected_model = (
                model
                if model_rows and stage in {"model", "effort"}
                else None
            )
            effort = (
                effort_rows[effort_selected[effort_key]][1]
                if stage == "effort"
                else None
            )
            print()
            logger.info(
                "transfer agent selected source=%s harness=%s instance=%s "
                "model=%s effort=%s extra_chars=%s",
                source_session,
                harness,
                instance_id or "",
                selected_model or "",
                effort or "",
                len(text),
            )
            return transfer_fn(
                source_session,
                harness,
                text,
                instance_id,
                selected_model,
                effort,
            )
        elif key and key.isprintable():
            text = text[:caret] + key + text[caret:]
            caret += len(key)


@log_call(logger)
def browse_sessions_interactive(
    rows: list[dict[str, Any]],
    attach_fn: Callable[[str], int] | None = None,
    overlay_attach_fn: Callable[[str], int] | None = None,
    transfer_fn: Callable[[str], int] | None = None,
) -> int:
    """Browse recorded sessions and attach or transfer the selected session.

    Uses a zenity overlay when launched without a TTY (Super+S hotkey path),
    and falls back to an in-terminal arrow-key browser on interactive shells.

    Args:
        rows: Registry entries to display.
        attach_fn: Interactive attach callback.
        overlay_attach_fn: Non-TTY/GUI attach callback.
        transfer_fn: Optional callback invoked by ``t`` for the selected row.

    Returns:
        The selected callback's status, or zero when the browser is cancelled.
    """
    ensure_gui_session_env()
    if not rows:
        if gui_overlay_available():
            zenity_info("No agent sessions recorded yet.\n\nLaunch an agent with ca/cca/qa/ga/oa/na first.")
        else:
            print("No agent sessions recorded yet.")
        return 0
    if not sys.stdin.isatty():
        if gui_overlay_available():
            session_id = pick_session_zenity(rows)
            if not session_id:
                return 0
            attach = overlay_attach_fn or attach_session_in_new_terminal
            return attach(session_id)
        for entry in rows:
            print(format_plain_row(entry))
        return 0
    _prepare_terminal_menu()
    attach = attach_fn or attach_session
    index = 0
    while True:
        sys.stdout.write("\033[2J\033[H")
        print("Agent sessions (↑/↓, Enter attach, t transfer, q quit)")
        print()
        for offset, entry in enumerate(rows):
            marker = ">" if offset == index else " "
            print(f"{marker} {format_display_row(entry)}")
        sys.stdout.flush()
        try:
            key = _read_key()
        except KeyboardInterrupt:
            print()
            return 0
        if not key:
            logger.warning("session browser input closed")
            return 0
        if key in {"q", "Q", "\x1b"}:
            print()
            return 0
        if key in {"\n", "\r"}:
            print()
            return attach(str(rows[index].get("id") or ""))
        if key in {"t", "T"} and transfer_fn is not None:
            print()
            return transfer_fn(str(rows[index].get("id") or ""))
        if key in {"\x1b[A", "k"}:
            index = (index - 1) % len(rows)
        elif key in {"\x1b[B", "j"}:
            index = (index + 1) % len(rows)


@log_call(logger)
def wrap_launch_in_tmux(
    *,
    kind: str,
    project_path: str,
    project_name: str,
    env: dict[str, str],
    command: list[str],
    summary: str,
    tracker_executable: str,
    copy_prompt: str = "",
    pre_launch_runtime_session_id: str = "",
    log_fn: Callable[[str], None] | None = None,
    root: Path | None = None,
) -> int:
    """Create a detached tmux session for an agent launch and attach to it.

    Parameters: kind - runtime; project_path - working directory; project_name - display name; env - launch environment; command - native arguments; summary - session title; tracker_executable - dispatcher path; copy_prompt - original prompt; pre_launch_runtime_session_id - previous native id; log_fn - optional logger; root - optional registry root.
    Returns: attach or launch status; successful in-place attachment replaces the process.
    """
    print(f"kind={kind} project_path={project_path} project_name={project_name} "
          f"env={object.__repr__(env)} command={object.__repr__(command)} summary=<redacted> "
          f"tracker_executable={tracker_executable} copy_prompt=<redacted> "
          f"pre_launch_runtime_session_id={pre_launch_runtime_session_id} log_fn={log_fn} root={root}",
          file=sys.stderr)
    _log = log_fn or (lambda _message: None)
    if not shutil.which("tmux"):
        _log("sessions enabled but tmux missing; falling back to direct exec")
        print(2, file=sys.stderr)
        return 2
    session_id = uuid.uuid4().hex
    tmux_name = build_tmux_session_name(kind, session_id)
    while tmux_has_session(tmux_name):
        session_id = uuid.uuid4().hex
        tmux_name = build_tmux_session_name(kind, session_id)
    env = dict(env)
    if kind == "antigravity":
        env["CODEX_AGENT_TRACKER_STATE_DIR"] = str(root or state_dir())
        env["ACC_ANTIGRAVITY_SESSION_ID"] = session_id
    if kind == "vibe":
        env["ACC_VIBE_SESSION_ID"] = session_id
    elif kind == "opencode":
        env["ACC_OPENCODE_SESSION_ID"] = session_id
        if os.environ.get("XDG_DATA_HOME"):
            env.setdefault("XDG_DATA_HOME", os.environ["XDG_DATA_HOME"])
    from agent_workflow_status import session_workflow_path

    env["ACC_WORKFLOW_FILE"] = str(session_workflow_path(session_id, Path(project_path), root))
    logger.info("workflow file assigned session=%s project=%s", session_id, project_path)
    runtime_session_id = _explicit_resume_id(kind, command) if kind in {"cline", "claude", "opencode"} else ""
    if runtime_session_id:
        wrapped_command = command
    else:
        wrapped_command, runtime_session_id = prepare_wrapped_launch_command(kind, command)
    inner = session_exec_argv(
        tracker_executable, kind, project_path, env, wrapped_command
    )
    record_session(
        kind=kind,
        project_path=project_path,
        project_name=project_name,
        summary=summary,
        tmux_name=tmux_name,
        session_id=session_id,
        launch_env=env,
        launch_command=wrapped_command,
        copy_prompt=copy_prompt,
        tracker_executable=tracker_executable,
        runtime_session_id=runtime_session_id,
        pre_launch_runtime_session_id=pre_launch_runtime_session_id,
        root=root,
    )
    _log(f"tmux new-session -d -s {tmux_name} -c {project_path} kind={kind}")
    rc = create_tmux_agent_session(tmux_name, project_path, inner)
    if rc == 0 and not runtime_session_id and kind != "antigravity":
        spawn_detached_runtime_session_id_capture(
            tracker_executable=tracker_executable,
            kind=kind,
            project_path=project_path,
            tmux_name=tmux_name,
        )
    if rc != 0:
        _log(f"tmux new-session failed rc={rc}")
        print(
            f"Failed to create tmux session '{tmux_name}' (exit {rc}).",
            file=sys.stderr,
        )
        print(rc, file=sys.stderr)
        return rc
    transfer_source_tmux = str(env.get(ACC_TRANSFER_SOURCE_TMUX_ENV) or "").strip()
    if transfer_source_tmux:
        mark_transfer_source_session(transfer_source_tmux, root=root)
    touch_last_opened(session_id, root=root)
    # Same composer as Super+S reopen (pane cwd when live → no worktree on main).
    entry = get_session(session_id, root=root) or {
        "id": session_id,
        "tmux_name": tmux_name,
        "summary": summary,
        "project_path": project_path,
        "kind": kind,
        "runtime_session_id": pre_launch_runtime_session_id,
        "launch_env": env,
    }
    launch_title = session_window_title(entry)
    apply_session_window_title(tmux_name, launch_title)
    if not tmux_has_session(tmux_name):
        print(f"tmux session '{tmux_name}' no longer exists.", file=sys.stderr)
        print(1, file=sys.stderr)
        return 1
    if should_attach_in_new_terminal(
        launch_env=env,
        root=root,
        exclude_tmux_name=tmux_name,
        kind=kind,
    ):
        logger.info(
            "routing attach to new terminal session=%s nested_tmux=%s",
            session_id,
            bool(os.environ.get("TMUX")),
        )
        rc = attach_session_in_new_terminal(
            session_id,
            root=root,
            route_monitor=True,
        )
        if rc != 0:
            logger.warning(
                "new-terminal attach failed session=%s tmux=%s; leaving detached",
                session_id,
                tmux_name,
            )
            print(0, file=sys.stderr)
            return 0
        if not os.environ.get("TMUX"):
            close_launching_kitty_window()
        print(rc, file=sys.stderr)
        return rc
    logger.info("routing in-place attach session=%s tmux=%s", session_id, tmux_name)
    # attach_tmux_session execs; placement and reassert both run in detached
    # children that must be scheduled before this process is replaced.
    place_current_window_for_project(project_path, launch_env=env)
    spawn_detached_title_reassert(session_id, tracker_executable=tracker_executable)
    result = attach_tmux_session(tmux_name, window_title=launch_title)
    print(result, file=sys.stderr)
    return result


def install_interrupt_guard() -> None:
    """Route physical Ctrl+C in wrapped panes through the turn check.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    # Root bindings are server-wide. Preserve any user binding outside ACC.
    existing = subprocess.run(
        ["tmux", "list-keys", "-T", "root", "C-c"],
        capture_output=True, text=True, check=False,
    ).stdout.strip()
    if "tracker_sessions.py" not in existing:
        fallback = existing.split(maxsplit=4)[4] if existing else "send-keys C-c"
        wrapped = "#{&&:#{m:acc-*,#{session_name}},#{m:*session-exec --kind *,#{pane_start_command}}}"
        helper = shlex.join([sys.executable, str(Path(__file__).resolve())])
        check = f"{helper} #{{pane_id}} #{{pane_pid}} #{{q:session_name}} >/dev/null 2>&1"
        subprocess.run(
            ["tmux", "bind-key", "-n", "C-c", "if-shell", "-F", wrapped,
             f"if-shell {shlex.quote(check)} 'send-keys C-c'", fallback],
            check=False,
        )
    print(None, file=sys.stderr)


def published_turn_active(session: str) -> bool:
    """Check recent tracker evidence for a turn without a visible spinner.
    Parameters: session - ACC tmux name.
    Returns: whether the session has an active turn.
    """
    print(f"session={session}")
    snapshot = state_dir() / "agent_status_snapshot.json"
    active = False
    try:
        if time.time() - snapshot.stat().st_mtime < 5:
            row = json.loads(snapshot.read_text())["by_tmux"][session]
            active = row.get("phase") in {"RUNNING", "ATTN"} and (
                row.get("active_turn") is True or row.get("run_active") is True
            )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    print(active)
    return active


def interrupt_allowed(pane: str, pid: int, session: str) -> bool:
    """Allow one interrupt during a live turn and normal input after agent exit.
    Parameters: pane - tmux pane ID, pid - persistent shell PID, session - ACC tmux name.
    Returns: whether tmux should deliver Ctrl+C.
    """
    print(f"pane={pane} pid={pid} session={session}")
    from agent_phase_resolve import pane_turn_in_progress

    # The persistent wrapper execs bash -l after the CLI exits. tmux retains
    # pane_start_command across exec, so check the current argv as well.
    argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    if len(argv) < 3 or argv[1] != b"-lc" or b"session-exec --kind " not in argv[2]:
        print(True)
        return True
    last = subprocess.check_output(
        ["tmux", "show-options", "-pqv", "-t", pane, "@acc_interrupt_ns"], text=True
    ).strip()
    now = time.monotonic_ns()
    # Spinners and the published turn can both lag the first interrupt.
    if last.isdecimal() and now - int(last) < 1_500_000_000:
        print(False)
        return False
    screen = subprocess.check_output(["tmux", "capture-pane", "-pJ", "-t", pane], text=True)
    active = pane_turn_in_progress(screen) or published_turn_active(session)
    if active:
        subprocess.run(
            ["tmux", "set-option", "-p", "-t", pane, "@acc_interrupt_ns", str(now)],
            check=True,
        )
    print(active)
    return active


if __name__ == "__main__":
    _, pane_id, pane_pid, session_name = sys.argv
    sys.exit(0 if interrupt_allowed(pane_id, int(pane_pid), session_name) else 1)
