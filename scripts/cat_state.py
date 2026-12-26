"""codex-agent-tracker — tracker state/settings load, lock and goal-default helpers.
"""
import fcntl
import json
import os
from contextlib import contextmanager, nullcontext, redirect_stdout




def load_state() -> dict:
    """Load and normalize tracker state from disk.

    Parameters: none.
    Returns: the agent table for this boot.
    """
    print("parameters=none", file=sys.stderr)
    try:
        old_state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        old_state = {}

    current_boot = boot_id()
    if old_state.get("boot_id") != current_boot:
        # Boot changed; reset volatile runtime state.
        state = default_state()
    else:
        state = old_state

    state.setdefault("agents", {})
    state.setdefault("retired_end_hook_agents", {})
    state.setdefault("lmstudio", {})
    state.setdefault("usage", {})
    state.setdefault("qwen_queue", [])
    state.setdefault("pending_qwen_interrupts", {})
    settings = state.setdefault("settings", {})
    settings.setdefault("qwen_parallelism", DEFAULT_QWEN_PARALLELISM)
    state.setdefault("shutdown_requested", False)
    state.setdefault("shutdown_requested_at", None)
    state.setdefault("session_watch_initialized", False)
    state.setdefault("session_offsets", {})
    state.setdefault("session_context", {})
    print("state=<private agent table>", file=sys.stderr)
    return state


@contextmanager
def locked_state():
    """Persist lifecycle changes and observe running-to-zero transitions under the process lock.

    Parameters: none.
    Returns: context yielding mutable tracker state.
    """
    print("parameters=none", file=sys.stderr)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with LOCK_FILE.open("a+", encoding="utf-8") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        state = load_state()
        yield state
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(STATE_FILE)
        snapshot = hook_running_snapshot(state, state_dir=STATE_DIR)
        announce_finished_transition(state, snapshot, STATE_DIR, agent_completion_text)
        fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
    print(None, file=sys.stderr)


# Persistent (boot-surviving) user settings. The tracker's ``state.json`` is
# intentionally reset on each boot, so operator preferences that must outlast a
# reboot live in this separate file instead.
SETTINGS_FILE = STATE_DIR / "settings.json"


def load_settings() -> dict:
    """Load persistent user settings, tolerating a missing/corrupt file."""
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_settings(settings: dict) -> None:
    """Atomically persist user settings to disk."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(SETTINGS_FILE)


def goal_default_enabled() -> bool:
    """Return whether launches auto-prefix ``/goal`` without an explicit ``-g``.

    Defaults to on so the goal skill is applied by default; the operator can
    turn it off in settings (``agent-command-center goal-default off``) or
    suppress it for a single run with ``-ng``.
    """
    return bool(load_settings().get("goal_default", True))


def set_goal_default(enabled: bool) -> None:
    """Persist the default goal-prefixing preference, applied on the next run."""
    settings = load_settings()
    settings["goal_default"] = bool(enabled)
    save_settings(settings)


def prefix_goal(prompt: str) -> str:
    """Prefix ``prompt`` with ``/goal`` unless it already starts with it.

    With auto-``/goal`` on by default, a prompt the user already wrote as
    ``/goal ...`` (or a resumed turn) must not be double-prefixed.
    """
    return prompt if prompt.lstrip().startswith("/goal") else f"/goal {prompt}"


def should_prefix_goal(args, supergoal_requested: bool = False) -> bool:
    """Decide whether a launch prompt should be prefixed with ``/goal``.

    Precedence: an explicit ``-g``/``-sg`` forces goal on; ``-ng`` forces it off
    for this invocation; commit-mode flows only opt in explicitly; otherwise the
    persistent ``goal_default`` setting (on unless disabled) decides.
    """
    if supergoal_requested or getattr(args, "goal", False):
        return True
    if getattr(args, "no_goal", False):
        return False
    if getattr(args, "commit_mode", False):
        return False
    return goal_default_enabled()


def pid_alive(pid: int) -> bool:
    """Return whether a process ID is currently alive."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return False
