"""Account actions that need the Python tracker, on top of the native account list.

The native library owns the account list, the account homes and the `acc ca instance`
command. This module opens its login terminals and reloads sessions onto another account.
"""
from __future__ import annotations

import shlex
import sys
from pathlib import Path
from typing import Any, Callable

import acc_native

try:
    from scripts.acc_logging_utils import get_logger
except ModuleNotFoundError:  # Imported as part of the installed scripts.
    from acc_logging_utils import get_logger

logger = get_logger(__name__)

# Pins the account of one launch.
INSTANCE_ENV = "ACC_CODEX_INSTANCE"
REGISTRY_NAME = "codex-instances.json"


class CodexInstanceError(ValueError):
    """An account action was refused."""


def _ask(action: str, **fields: Any) -> Any:
    """Run one native account operation.

    Parameters: action - operation name; fields - its arguments.
    Returns: its result; raises CodexInstanceError when it is refused.
    """
    print(f"action={action} fields={sorted(fields)}", file=sys.stderr)
    answer = acc_native.call(logger, "codex_accounts", action=action, **fields)
    if "refused" in answer:
        raise CodexInstanceError(answer["refused"])
    result = answer["done"]
    print(f"result={type(result).__name__}", file=sys.stderr)
    return result


def load_registry() -> dict[str, Any]:
    """Read the saved account list.

    Parameters: none.
    Returns: the list; only account 1 when none is saved.
    """
    print("parameters=none", file=sys.stderr)
    result = _ask("registry")
    print(result, file=sys.stderr)
    return result


def list_instances() -> list[dict[str, Any]]:
    """List the accounts with their login state.

    Parameters: none.
    Returns: public account rows in number order.
    """
    print("parameters=none", file=sys.stderr)
    result = _ask("list")
    print(result, file=sys.stderr)
    return result


def selected_instance_id() -> int:
    """Read the account of later plain launches.

    Parameters: none.
    Returns: its number.
    """
    print("parameters=none", file=sys.stderr)
    result = _ask("selected")
    print(result, file=sys.stderr)
    return result


def preferred_codex_instance(root: Path | None = None) -> int:
    """Read the preferred account.

    Parameters: root - optional tracker state directory.
    Returns: its number, or 0 without a preference.
    """
    print(f"root={root}", file=sys.stderr)
    result = _ask("preferred", root=None if root is None else str(root))
    print(result, file=sys.stderr)
    return result


def resolve_instance(instance_id: int) -> dict[str, Any]:
    """Read one account.

    Parameters: instance_id - account number.
    Returns: its public row; raises CodexInstanceError when it is unknown.
    """
    print(f"instance_id={instance_id}", file=sys.stderr)
    result = _ask("resolve", id=instance_id)
    print(result, file=sys.stderr)
    return result


def resolve_selected_instance() -> dict[str, Any]:
    """Find the account of this launch; ``ACC_CODEX_INSTANCE`` wins.

    Parameters: none.
    Returns: its public row; raises CodexInstanceError when it cannot be used.
    """
    print("parameters=none", file=sys.stderr)
    result = _ask("resolve_selected")
    print(result, file=sys.stderr)
    return result


def require_selectable_codex_instance(instance_id: int) -> None:
    """Refuse an account that is kept in reserve.

    Parameters: instance_id - account number.
    Returns: None; raises CodexInstanceError until its weekly quota resets.
    """
    print(f"instance_id={instance_id}", file=sys.stderr)
    result = _ask("require_selectable", id=instance_id)
    print(result, file=sys.stderr)
    return result


def select_instance(instance_id: int) -> dict[str, Any]:
    """Save the account of later plain launches.

    Parameters: instance_id - account number.
    Returns: its public row; raises CodexInstanceError when it cannot be used.
    """
    print(f"instance_id={instance_id}", file=sys.stderr)
    result = _ask("select", id=instance_id)
    print(result, file=sys.stderr)
    return result

def _open_login(instance_id: int, spawn_terminal: Callable[..., int] | None) -> None:
    """Open the reserved login terminal of one account.

    Parameters: instance_id - account number; spawn_terminal - opens it, the tracker's launcher by default.
    Returns: None; raises CodexInstanceError when no terminal opened.
    """
    print(f"instance_id={instance_id} spawn_terminal={spawn_terminal}", file=sys.stderr)
    if spawn_terminal is None:
        from tracker_sessions import spawn_terminal_with_command as spawn_terminal
    command = f"exec {shlex.quote(str(acc_native.native_path('acc-codex-login')))} {instance_id}"
    status = spawn_terminal(command, title=f"Codex login [{instance_id}]", kind="codex", close_on_child_exit=True)
    if status != 0:
        _ask("login_failed", id=instance_id)
        raise CodexInstanceError(f"could not open a login console for instance {instance_id}")
    print(None, file=sys.stderr)


def run_instance_command(
    argv: list[str],
    *,
    spawn_terminal: Callable[..., int] | None = None,
    reload_session_fn: Callable[[str], bool] | None = None,
) -> int:
    """Run ``acc ca instance``.

    Parameters: argv - words after ``instance``; spawn_terminal - opens the login terminal;
        reload_session_fn - reloads a session after a retarget.
    Returns: 0 on success, 2 when the command was refused.
    """
    print(f"argv={argv} spawn_terminal={spawn_terminal} reload_session_fn={reload_session_fn}", file=sys.stderr)
    answer = _ask("command", arguments=argv)
    text, status = answer["out"], answer["code"]
    sys.stderr.write(answer["err"])
    try:
        if "login" in answer:
            _open_login(answer["login"], spawn_terminal)
        elif "retarget" in answer:
            text = _retarget(answer["retarget"], reload_session_fn)
    except CodexInstanceError as exc:
        logger.warning("codex instance command failed argv=%s error=%s", argv, exc)
        print(f"acc ca instance: {exc}", file=sys.stderr)
        text, status = "", 2
    sys.stdout.write(text)
    print(status, file=sys.stderr)
    return status


def _retarget(order: dict[str, Any], reload_session_fn: Callable[[str], bool] | None) -> str:
    """Move one saved session to another account and reload it.

    Parameters: order - account ``id``, ``session`` or ``tmux`` name, and whether to ``reload``;
        reload_session_fn - reloads the session, in place by default.
    Returns: the line to show; raises CodexInstanceError and restores the session when it cannot reload.
    """
    print(f"order={order} reload_session_fn={reload_session_fn}", file=sys.stderr)
    instance_id = order["id"]
    session_id = order["session"]
    tmux_name = order["tmux"]
    if tmux_name or session_id:
        from tracker_sessions import (
            get_session,
            get_session_by_tmux_name,
            locked_registry,
            update_session_codex_home,
        )

        if tmux_name and not session_id:
            entry = get_session_by_tmux_name(tmux_name)
            if not entry:
                raise CodexInstanceError(
                    f"no wrapped session uses tmux {tmux_name!r}"
                )
            session_id = str(entry.get("id") or "")
        elif session_id and get_session(session_id) is None:
            raise CodexInstanceError(f"unknown session {session_id!r}")
    if not (tmux_name or session_id):
        raise CodexInstanceError(
            "retarget requires --tmux or --session; use caN to change "
            "the default Codex instance"
        )
    row = resolve_instance(instance_id)
    if session_id:
        original = get_session(session_id)
        try:
            updated = update_session_codex_home(
                session_id,
                home=str(row["home"]),
                instance_id=instance_id,
            )
        except (ValueError, OSError) as exc:
            raise CodexInstanceError(str(exc)) from exc
        if not updated:
            raise CodexInstanceError(f"unknown session {session_id!r}")
        if order["reload"]:
            reloader = reload_session_fn or _reload_retargeted_session
            try:
                reloaded = reloader(session_id)
            except (OSError, ValueError) as exc:
                logger.warning("retarget reload failed session=%s: %s", session_id, exc)
                reloaded = False
            if not reloaded:
                # Restore only the fields this operation changed; keep
                # concurrent tracker updates to all other row fields.
                from codex_failover import ACCOUNT_ROUTE_FIELDS

                with locked_registry() as registry:
                    current = registry.get("sessions", {}).get(session_id)
                    if current is not None and original is not None:
                        restore = ["launch_env", "runtime_session_id"]
                        if not any(key in current for key in ACCOUNT_ROUTE_FIELDS):
                            restore.extend(ACCOUNT_ROUTE_FIELDS)
                        for key in restore:
                            if key in original:
                                current[key] = original[key]
                            else:
                                current.pop(key, None)
                raise CodexInstanceError(
                    f"could not reload session {session_id} on instance {instance_id}"
                )
    result = f"retargeted Codex instance {row['id']} home={row['home']}" + (f" session={session_id}" if session_id else "") + "\n"
    print(result, file=sys.stderr)
    return result


def _has_open_turn(entry: dict[str, Any]) -> bool:
    """Tell whether respawning this Codex pane would cut off unfinished work.

    Parameters: entry - registry row already pointing at the destination account.
    Returns: True for an open native turn that no active goal will resume by itself.
    """
    print(f"entry={entry.get('id')}", file=sys.stderr)
    from agent_status_publisher import codex_thread_has_active_goal
    from session_worktree import latest_provider_rollout_turn

    home = str((entry.get("launch_env") or {}).get("CODEX_HOME") or "")
    turn = latest_provider_rollout_turn(str(entry.get("runtime_session_id") or ""), home)
    result = bool(turn and turn[2] == "task_started" and not codex_thread_has_active_goal(entry))
    print(result, file=sys.stderr)
    return result


def _reload_retargeted_session(session_id: str) -> bool:
    """Resume the conversation in its pane, continuing a turn the switch cuts off.

    Parameters: session_id - ACC registry id of the switched session.
    Returns: whether the conversation was reopened on the destination account.
    """
    print(f"session_id={session_id}", file=sys.stderr)
    import tracker_sessions

    entry = tracker_sessions.get_session(session_id) or {}
    runtime_id = str(entry.get("runtime_session_id") or "")
    continue_turn = (
        entry.get("kind") == "codex"
        and tracker_sessions.tmux_has_session(str(entry.get("tmux_name") or ""))
        and _has_open_turn(entry)
    )
    result = bool(runtime_id) and tracker_sessions.restore_session(
        session_id, runtime_session_id=runtime_id, replace_live=True, retry_queued_turn=continue_turn,
    )
    print(result, file=sys.stderr)
    return result
