"""scripts/codex_account_instances.py — login slice.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Iterator, Literal

try:
    from acc_logging_utils import get_logger, log_call
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger, log_call




def _login_console_open(instance_id: int) -> bool:
    """Return whether a login console already owns ``instance_id``.

    Parameters: instance_id - registered Codex instance id.
    Returns: True while a console holds the account lock or was spawned
        within :data:`LOGIN_CONSOLE_OPENING_SECONDS`.
    """
    print(f"instance_id={instance_id}", file=sys.stderr)
    try:
        age = time.time() - _console_opening_marker(instance_id).stat().st_mtime
    except OSError:
        age = None
    if age is not None and 0 <= age < LOGIN_CONSOLE_OPENING_SECONDS:
        print(True, file=sys.stderr)
        return True
    with _exclusive_lock(_console_lock_path(instance_id), blocking=False) as free:
        is_open = not free
    print(is_open, file=sys.stderr)
    return is_open


def login_console_command(instance_id: int) -> str:
    """Return the terminal command that runs one account's login console.

    Parameters: instance_id - registered Codex instance id.
    Returns: a ``bash -lc``-ready command running this module's console.
    """
    print(f"instance_id={instance_id}", file=sys.stderr)
    script = shlex_quote(str(Path(__file__).resolve()))
    command = f"exec python3 {script} {LOGIN_CONSOLE_ACTION} {int(instance_id)}"
    print(command, file=sys.stderr)
    return command


@log_call(logger)
def open_login_console(
    instance_id: int,
    *,
    spawn_terminal: Callable[..., int] | None = None,
) -> bool:
    """Open the press-Enter login console for one account unless one is open.

    Parameters: instance_id - registered Codex instance id; spawn_terminal -
        injected terminal launcher (defaults to
        :func:`tracker_sessions.spawn_terminal_with_command`).
    Returns: True when a console was opened, False when one already owns
        the account.

    Raises:
        CodexInstanceError: When the id is unknown or no terminal opened.
    """
    print(f"instance_id={instance_id} spawn_terminal={spawn_terminal}", file=sys.stderr)
    resolve_instance(instance_id)
    if _login_console_open(instance_id):
        logger.info("Codex login console already open id=%s", instance_id)
        print(False, file=sys.stderr)
        return False
    launcher = spawn_terminal
    if launcher is None:
        from tracker_sessions import spawn_terminal_with_command

        launcher = spawn_terminal_with_command
    marker = _console_opening_marker(instance_id)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch()
    status = launcher(
        login_console_command(instance_id),
        title=f"Codex login [{instance_id}]",
        kind="codex",
        close_on_child_exit=True,
    )
    if status != 0:
        marker.unlink(missing_ok=True)
        logger.warning("Codex login console failed id=%s status=%s", instance_id, status)
        raise CodexInstanceError(f"could not open a login console for instance {instance_id}")
    logger.info("opened Codex login console id=%s", instance_id)
    print(True, file=sys.stderr)
    return True


def _login_env(row: dict[str, Any]) -> dict[str, str]:
    """Return the environment ``codex login`` runs with for one account.

    Parameters: row - public registry row of the account.
    Returns: the current environment pinned to the account's ``CODEX_HOME``.
    """
    print(f"row_id={row.get('id')} home={row.get('home')}", file=sys.stderr)
    env = dict(os.environ)
    env.update(_LOGIN_ENV)
    env["CODEX_HOME"] = str(row["home"])
    env[INSTANCE_ENV] = str(row["id"])
    print(sorted(env), file=sys.stderr)
    return env


def _run_codex_login(env: dict[str, str]) -> int:
    """Run ``codex login`` in the foreground of the console.

    It opens the ChatGPT page and serves the localhost callback, so it must
    keep running in this console until the browser sign-in returns.

    Parameters: env - environment from :func:`_login_env`.
    Returns: the ``codex login`` exit status (127 when it cannot start).
    """
    print(f"env_home={env.get('CODEX_HOME')}", file=sys.stderr)
    wrapper = Path.home() / ".local" / "bin" / "codex"
    binary = str(wrapper) if wrapper.is_file() else (shutil.which("codex") or "codex")
    try:
        status = subprocess.run([binary, "login"], env=env, check=False).returncode
    except OSError as exc:
        print(f"cannot start codex login: {exc}", file=sys.stderr)
        status = 127
    except KeyboardInterrupt:
        status = 130
    print(status, file=sys.stderr)
    return status


def _login_with_callback_turn(env: dict[str, str], run_login: Callable[[dict], int]) -> int:
    """Run one login while no other account is using the localhost callback.

    Every ``codex login`` serves the same localhost callback port, so two
    accounts signing in at once would cancel each other.

    Parameters: env - login environment; run_login - login runner.
    Returns: the login exit status.
    """
    print(f"env_home={env.get('CODEX_HOME')} run_login={run_login}", file=sys.stderr)
    callback_lock = _login_lock_dir() / "callback.lock"
    with _exclusive_lock(callback_lock, blocking=False) as free:
        if free:
            status = run_login(env)
            print(status, file=sys.stderr)
            return status
    print("Another Codex account is signing in; waiting for it to finish...", flush=True)
    with _exclusive_lock(callback_lock, blocking=True):
        status = run_login(env)
    print(status, file=sys.stderr)
    return status


def run_login_console(
    instance_id: int,
    *,
    read_line: Callable[[str], str] = input,
    run_login: Callable[[dict], int] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Wait for Enter, then sign one account in with ``codex login``.

    Nothing opens a browser until the user presses Enter here. A failed
    sign-in offers Enter again; a second console for the same account exits.

    Parameters: instance_id - registered Codex instance id; read_line -
        prompt reader (EOF means the console was closed); run_login - login
        runner taking the environment; sleep - pause before the window closes.
    Returns: 0 after sign-in or when another console owns the account, 1
        when closed before signing in, 2 for an unknown account.
    """
    print(f"instance_id={instance_id} read_line={read_line} run_login={run_login}", file=sys.stderr)
    try:
        row = resolve_instance(instance_id)
    except CodexInstanceError as exc:
        print(f"acc ca instance: {exc}", file=sys.stderr)
        print(2, file=sys.stderr)
        return 2
    runner = run_login or _run_codex_login
    label = str(row.get("label") or ("primary" if row.get("builtin") else ""))
    name = f"Codex account {instance_id}" + (f" ({label})" if label else "")
    with _exclusive_lock(_console_lock_path(instance_id), blocking=False) as owned:
        if not owned:
            print(f"A login console for {name} is already open.", flush=True)
            print(0, file=sys.stderr)
            return 0
        _console_opening_marker(instance_id).unlink(missing_ok=True)
        env = _login_env(row)
        print(f"{name} needs ChatGPT sign-in.\nHome: {row['home']}", flush=True)
        while True:
            try:
                read_line("Press Enter to open the ChatGPT sign-in page (close this window to skip): ")
            except (EOFError, KeyboardInterrupt):
                print("\nSign-in skipped; nothing was changed.", flush=True)
                print(1, file=sys.stderr)
                return 1
            status = _login_with_callback_turn(env, runner)
            if status == 0:
                print(f"{name} is signed in. This window closes in 3 seconds.", flush=True)
                sleep(3)
                print(0, file=sys.stderr)
                return 0
            print(f"Sign-in did not finish (codex login exited {status}).", flush=True)
