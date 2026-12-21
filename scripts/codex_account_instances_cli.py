"""scripts/codex_account_instances.py — cli slice.
"""
from __future__ import annotations


import argparse
import json
import sys
from typing import Any, Callable, Iterator, Literal

try:
    from acc_logging_utils import get_logger, log_call
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger, log_call




def _instance_id_operand(raw: str) -> int:
    """Convert an instance id operand for argparse.

    Parameters: raw - operand text from the command line.
    Returns: the integer instance id.

    Raises:
        argparse.ArgumentTypeError: When ``raw`` is not an integer.
    """
    print(f"raw={raw!r}", file=sys.stderr)
    try:
        instance_id = int(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"instance id must be an integer, not {raw!r}"
        ) from exc
    print(instance_id, file=sys.stderr)
    return instance_id


def _priority_operand(raw: str) -> int | Literal["clear"]:
    """Parse a priority account number or the clear command.

    Parameters: raw - optional account operand from argparse.
    Returns: the converted instance id or the clear selector.
    """
    print(f"raw={raw!r}", file=sys.stderr)
    result = "clear" if raw == "clear" else _instance_id_operand(raw)
    print(result, file=sys.stderr)
    return result


def _instance_parser() -> argparse.ArgumentParser:
    """Return the parser for words after ``ca instance``.

    Parameters: none.
    Returns: the ``acc ca instance`` argument parser.
    """
    print("parameters=none", file=sys.stderr)
    parser = argparse.ArgumentParser(
        prog="acc ca instance",
        add_help=True,
        description="Manage extra ChatGPT Codex logins (isolated CODEX_HOME).",
    )
    sub = parser.add_subparsers(dest="action", required=True)
    create = sub.add_parser(
        "create", help="provision a new Codex home and open its login console"
    )
    create.add_argument("--label", default="", help="optional display name (for example trial)")
    create.add_argument(
        "--no-login",
        action="store_true",
        help="create the home without opening a login console",
    )
    login = sub.add_parser(
        "login",
        help="open instance N's login console; press Enter there to sign in",
    )
    login.add_argument(
        "instance_id",
        type=_instance_id_operand,
        help="numeric instance id from the list",
    )
    listing = sub.add_parser("list", help="show registered Codex account instances")
    listing.add_argument("--json", action="store_true", help="print machine-readable JSON")
    priority = sub.add_parser("priority", help="query, set or clear the preferred CX account")
    priority.add_argument("instance_id", metavar="N|clear", nargs="?", type=_priority_operand)
    remove = sub.add_parser("remove", help="delete extra instance N completely")
    remove.add_argument("instance_id", help="numeric instance id from the list")
    remove.add_argument(
        "--keep-home",
        action="store_true",
        help="unregister without deleting the Codex home directory",
    )
    move = sub.add_parser(
        "move",
        help="renumber instance FROM onto free id TO, preserving conversations in the moved home",
    )
    move.add_argument("from_id", metavar="FROM", type=_instance_id_operand, help="existing instance id")
    move.add_argument("to_id", metavar="TO", type=_instance_id_operand, help="free target instance id (not 1)")
    retarget = sub.add_parser(
        "retarget",
        help="select instance N and reload one wrapped session onto that login",
    )
    retarget.add_argument("instance_id", help="numeric instance id from the list")
    retarget.add_argument(
        "--session",
        default="",
        help="ACC session registry id to reload on the new login",
    )
    retarget.add_argument(
        "--tmux",
        default="",
        help="tmux session name (acc-*) of the focused agent window",
    )
    retarget.add_argument(
        "--no-reload",
        action="store_true",
        help="update registry and launch_env only; do not kill/resume the pane",
    )
    print(parser, file=sys.stderr)
    return parser


def _open_login_console_action(
    instance_id: int,
    spawn_terminal: Callable[..., int] | None,
) -> int:
    """Open one account's login console and report the outcome.

    Parameters: instance_id - registered Codex instance id; spawn_terminal -
        optional injected terminal launcher.
    Returns: 0 when a console is open for the account.

    Raises:
        CodexInstanceError: When the id is unknown or no terminal opened.
    """
    print(f"instance_id={instance_id} spawn_terminal={spawn_terminal}", file=sys.stderr)
    if open_login_console(instance_id, spawn_terminal=spawn_terminal):
        print(
            f"opened Codex login console for instance {instance_id}; "
            "press Enter there to sign in"
        )
    else:
        print(f"Codex login console for instance {instance_id} is already open")
    print(0, file=sys.stderr)
    return 0


@log_call(logger)
def run_instance_command(
    argv: list[str],
    *,
    spawn_terminal: Callable[..., int] | None = None,
    reload_session_fn: Callable[[str], bool] | None = None,
) -> int:
    """Execute the Codex account management command, including priority changes.

    Thin wrapper delegating to _run_instance_command_impl.
    Parameters: argv, spawn_terminal, reload_session_fn.
    Returns: the _run_instance_command_impl result.
    """
    print(f"argv={argv}, spawn_terminal={spawn_terminal}, reload_session_fn={reload_session_fn}", file=sys.stderr)
    _result = _run_instance_command_impl(argv, spawn_terminal=spawn_terminal, reload_session_fn=reload_session_fn)
    print(_result, file=sys.stderr)
    return _result

def _run_instance_command_impl(
    argv: list[str],
    *,
    spawn_terminal: Callable[..., int] | None = None,
    reload_session_fn: Callable[[str], bool] | None = None,
) -> int:
    """Execute the Codex account management command, including priority changes.

    Parameters: argv - tokens after ``ca instance``; spawn_terminal -
        optional injected login-console launcher for tests;
        reload_session_fn - optional pane reload (tests inject a no-op).
    Returns: process exit status (0 on success, 2 on usage/state errors).
    """
    print(
        f"argv={argv} spawn_terminal={spawn_terminal} reload_session_fn={reload_session_fn}",
        file=sys.stderr,
    )
    if not argv:
        print(
            "usage: acc ca instance {create,login,list,priority,remove,move,retarget} ...",
            file=sys.stderr,
        )
        print(2, file=sys.stderr)
        return 2
    parser = _instance_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        status = 0 if code in (0, None) else 2
        print(status, file=sys.stderr)
        return status
    try:
        if args.action == "priority":
            print(configure_codex_priority(args.instance_id))
            print(0, file=sys.stderr)
            return 0
        if args.action == "list":
            from rate_limit_timer import codex_weekly_restrictions

            restricted = codex_weekly_restrictions(state_dir=_state_dir())
            rows = [row for row in list_instances() if row["id"] not in restricted]
            if args.json:
                print(json.dumps({"instances": rows}, indent=2))
            else:
                print(format_instance_list(rows))
            print(0, file=sys.stderr)
            return 0
        if args.action == "create":
            row = create_instance(
                label=args.label,
                open_login=not args.no_login,
                spawn_terminal=spawn_terminal,
            )
            print(
                f"created Codex instance {row['id']} "
                f"home={row['home']}"
                + (f" label={row['label']}" if row.get("label") else "")
            )
            print(f"launch with: {INSTANCE_ENV}={row['id']} ca \"your prompt\"")
            if not args.no_login:
                print("press Enter in the new console to sign in, then run the command above.")
            print(0, file=sys.stderr)
            return 0
        if args.action == "login":
            status = _open_login_console_action(args.instance_id, spawn_terminal)
            print(status, file=sys.stderr)
            return status
        if args.action == "remove":
            try:
                instance_id = int(args.instance_id)
            except ValueError as exc:
                raise CodexInstanceError(
                    f"instance id must be an integer, not {args.instance_id!r}"
                ) from exc
            row = remove_instance(instance_id, keep_home=args.keep_home)
            print(f"removed Codex instance {row['id']} home={row['home']}")
            print(0, file=sys.stderr)
            return 0
        if args.action == "move":
            row = move_instance(args.from_id, args.to_id)
            print(f"moved Codex instance {args.from_id} to {row['id']} home={row['home']}")
            print(0, file=sys.stderr)
            return 0
        if args.action == "retarget":
            try:
                instance_id = int(args.instance_id)
            except ValueError as exc:
                raise CodexInstanceError(
                    f"instance id must be an integer, not {args.instance_id!r}"
                ) from exc
            require_selectable_codex_instance(instance_id)
            session_id = str(args.session or "").strip()
            tmux_name = str(args.tmux or "").strip()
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
                if not args.no_reload:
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
            print(
                f"retargeted Codex instance {row['id']} home={row['home']}"
                + (f" session={session_id}" if session_id else "")
            )
            print(0, file=sys.stderr)
            return 0
    except CodexInstanceError as exc:
        logger.warning("codex instance command failed action=%s error=%s", args.action, exc)
        print(f"acc ca instance: {exc}", file=sys.stderr)
        print(2, file=sys.stderr)
        return 2
    print(
        "usage: acc ca instance {create,login,list,priority,remove,move,retarget} ...",
        file=sys.stderr,
    )
    print(2, file=sys.stderr)
    return 2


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


def _parse_console_argv(argv: list[str]) -> int:
    """Parse ``login-console N`` for the terminal entrypoint.

    Parameters: argv - arguments after the script path.
    Returns: the instance id; argparse exits with status 2 on bad input.
    """
    print(f"argv={argv}", file=sys.stderr)
    parser = argparse.ArgumentParser(
        prog="codex_account_instances.py",
        description="Run one Codex account's press-Enter login console.",
    )
    sub = parser.add_subparsers(dest="action", required=True)
    console = sub.add_parser(LOGIN_CONSOLE_ACTION, help="wait for Enter, then run codex login")
    console.add_argument("instance_id", type=_instance_id_operand)
    instance_id = parser.parse_args(argv).instance_id
    print(instance_id, file=sys.stderr)
    return instance_id


def main(argv: list[str] | None = None) -> int:
    """Run the login console that :func:`open_login_console` starts.

    Parameters: argv - arguments after the script path (defaults to
        ``sys.argv[1:]``).
    Returns: the console exit status (2 for usage errors).
    """
    print(f"argv={argv}", file=sys.stderr)
    try:
        instance_id = _parse_console_argv(sys.argv[1:] if argv is None else argv)
    except SystemExit as exc:
        status = exc.code if isinstance(exc.code, int) else 2
        print(status, file=sys.stderr)
        return status
    status = run_login_console(instance_id)
    print(status, file=sys.stderr)
    return status
