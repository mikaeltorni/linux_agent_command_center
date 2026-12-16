#!/usr/bin/env python3
"""Isolated ChatGPT Codex account instances for Agent Command Center.

ChatGPT Codex stores auth, config, and session rollouts under ``CODEX_HOME``
(default ``~/.codex``). This module keeps extra ChatGPT logins in sibling
homes (``~/.codex-account-2``, ``~/.codex-account-3``, …) so several
subscriptions or a trial plus a paid plan can run at the same time.

The registry lives at ``$CODEX_AGENT_TRACKER_STATE_DIR/codex-instances.json``
so the status-bar poller can discover every instance without shelling out to
ACC. Instance 1 is always the existing ``~/.codex`` home and cannot be
removed.

Commands (reserved first word of ``ca``):

    acc ca instance create [--label NAME] [--no-login]
    acc ca instance login N
    acc ca instance list [--json]
    acc ca instance remove N [--keep-home]
    acc ca instance move FROM TO
    acc ca instance retarget N [--session ID | --tmux NAME] [--no-reload]

Launch selector:

    ca2 "prompt"          # launch on instance 2 and remember it
    ca "prompt"           # reuse the last caN account
    ACC_CODEX_INSTANCE=2 ca "prompt"

The registry ``selected`` field is what later ``ca``/``cr``/``cac`` launches
read when ``ACC_CODEX_INSTANCE`` is unset.

Components:
  - ``list_instances`` / ``create_instance`` / ``remove_instance``: registry
    mutations used by the dispatcher and by tests.
  - ``resolve_selected_instance``: map ``ACC_CODEX_INSTANCE`` onto a home.
  - ``open_login_console`` / ``run_login_console``: one terminal per account
    that waits for Enter before running ``codex login``, so no browser opens
    on its own and the localhost callback stays alive until sign-in finishes.

Usage:
    from codex_account_instances import create_instance, resolve_selected_instance
    python3 codex_account_instances.py login-console N   # the console itself
"""

from __future__ import annotations

import argparse
import base64
import fcntl
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Literal

try:
    from acc_logging_utils import get_logger, log_call
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger, log_call

logger = get_logger(__name__)

# Selector consumed by ``ca``/``cr``/``cac`` and bare ``codex`` launches.
INSTANCE_ENV = "ACC_CODEX_INSTANCE"
REGISTRY_NAME = "codex-instances.json"
PRIORITY_NAME = "codex-priority"
REGISTRY_VERSION = 1
ACCOUNT_HOME_PREFIX = ".codex-account-"
# Codex's per-home SQLite store indexes threads by absolute rollout path.
CODEX_STATE_DB = "state_5.sqlite"
PRIMARY_ID = 1
# Files copied into a fresh home so the new login inherits model/config,
# lifecycle hooks, and instructions without inheriting credentials or history.
_SEED_FILES = ("config.toml", "AGENTS.md", "hooks.json")
LOGIN_CONSOLE_ACTION = "login-console"
# A freshly spawned console needs a moment before it holds its account lock.
LOGIN_CONSOLE_OPENING_SECONDS = 30.0
# Keep ``codex login`` a plain OAuth flow instead of a wrapped, tracked agent.
_LOGIN_ENV = {
    "AGENT_COMMAND_CENTER_RAW_LAUNCH": "1",
    "CODEX_AGENT_SKIP_TRACKER": "1",
    "ATTS_SUPPRESS_ANNOUNCEMENTS": "1",
}


class CodexInstanceError(ValueError):
    """Raised when an instance command or selector cannot be applied."""


def _state_dir() -> Path:
    """Return the tracker state directory that owns the instance registry."""
    override = (os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR") or "").strip()
    if override:
        return Path(override)
    preferred = (os.environ.get("AGENT_COMMAND_CENTER_STATE_DIR") or "").strip()
    if preferred:
        return Path(preferred)
    return Path.home() / ".local" / "state" / "codex-agent-tracker"


def registry_path() -> Path:
    """Return the JSON registry path consumed by ACC and the status bar."""
    return _state_dir() / REGISTRY_NAME


def _primary_home() -> Path:
    """Return the built-in ChatGPT Codex home (``~/.codex``)."""
    return Path.home() / ".codex"


def _account_home(instance_id: int) -> Path:
    """Return the isolated home for extra instance ``instance_id``."""
    return Path.home() / f"{ACCOUNT_HOME_PREFIX}{instance_id}"


def _now() -> str:
    """Return an ISO-8601 UTC timestamp for registry rows."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _empty_registry() -> dict[str, Any]:
    """Return a registry that only contains the built-in primary instance."""
    home = str(_primary_home())
    return {
        "version": REGISTRY_VERSION,
        "selected": PRIMARY_ID,
        "instances": [
            {
                "id": PRIMARY_ID,
                "home": home,
                "label": "",
                "builtin": True,
                "created_at": _now(),
            }
        ],
    }


@log_call(logger)
def load_registry() -> dict[str, Any]:
    """Load the registry, seeding instance 1 when the file is missing.

    Returns:
        The registry object. A missing or unreadable file is replaced with
        a primary-only registry and written so the status bar can find it.
    """
    path = registry_path()
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("codex instance registry unreadable path=%s error=%s", path, exc)
            raw = None
        if isinstance(raw, dict) and isinstance(raw.get("instances"), list):
            instances = [row for row in raw["instances"] if isinstance(row, dict) and row.get("id")]
            if instances:
                raw["instances"] = instances
                raw["version"] = REGISTRY_VERSION
                raw["selected"] = selected_instance_id(raw)
                return raw
            logger.warning("codex instance registry missing rows path=%s", path)
    seeded = _empty_registry()
    save_registry(seeded)
    logger.info("seeded primary Codex instance home=%s", seeded["instances"][0]["home"])
    return seeded


@log_call(logger)
def save_registry(registry: dict[str, Any]) -> None:
    """Atomically write ``registry`` to the tracker state directory.

    Args:
        registry: Object produced by :func:`load_registry` or a mutation.
    """
    path = registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(registry, indent=2, sort_keys=True) + "\n"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(path)


def _decode_jwt_payload(token: str) -> dict[str, Any]:
    """Decode a JWT payload without verifying the signature.

    Args:
        token: Compact JWT (header.payload.signature).

    Returns:
        The payload object, or ``{}`` when the token is not a JWT.
    """
    parts = token.split(".")
    if len(parts) < 2:
        return {}
    padded = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
        payload = json.loads(decoded)
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _account_from_auth(home: Path) -> str:
    """Return a non-secret account hint from ``auth.json`` if present.

    Args:
        home: One Codex home directory.

    Returns:
        Email or subject from the ChatGPT id_token, else empty. The token
        itself is never returned or logged.
    """
    auth_path = home / "auth.json"
    if not auth_path.is_file():
        return ""
    try:
        raw = json.loads(auth_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(raw, dict):
        return ""
    tokens = raw.get("tokens")
    token = ""
    if isinstance(tokens, dict):
        token = str(tokens.get("id_token") or "")
    if not token:
        token = str(raw.get("id_token") or "")
    payload = _decode_jwt_payload(token) if token else {}
    for key in ("email", "preferred_username", "upn", "sub"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _row_public(row: dict[str, Any]) -> dict[str, Any]:
    """Attach login status to a registry row without exposing tokens.

    Args:
        row: One registry instance object.

    Returns:
        A copy with ``logged_in`` and ``account`` fields for list/JSON output.
    """
    home = Path(str(row.get("home") or ""))
    account = _account_from_auth(home) if home else ""
    public = dict(row)
    public["logged_in"] = bool(account) or (home / "auth.json").is_file()
    public["account"] = account
    return public


@log_call(logger)
def list_instances() -> list[dict[str, Any]]:
    """Return every registered Codex account instance, seeding if needed.

    Returns:
        Registry rows sorted by id, each annotated with login status.
    """
    registry = load_registry()
    current = selected_instance_id(registry)
    rows = sorted(registry["instances"], key=lambda row: int(row.get("id") or 0))
    public_rows = []
    for row in rows:
        public = _row_public(row)
        public["selected"] = int(row.get("id") or 0) == current
        public_rows.append(public)
    return public_rows


def format_instance_list(rows: list[dict[str, Any]]) -> str:
    """Render a human-readable table of Codex account instances.

    Args:
        rows: Output of :func:`list_instances`.

    Returns:
        Multi-line text listing id, selected marker, label, login, and home.
    """
    if not rows:
        return "No Codex instances registered."
    lines = ["ID  SEL LABEL     LOGIN              HOME"]
    for row in rows:
        label = str(row.get("label") or ("primary" if row.get("builtin") else "-"))
        account = str(row.get("account") or ("logged in" if row.get("logged_in") else "not logged in"))
        marker = "*" if row.get("selected") else " "
        lines.append(
            f"{int(row['id']):<3} {marker:<3} {label:<9} {account:<17} {row.get('home', '')}"
        )
    return "\n".join(lines)


def _next_instance_id(rows: list[dict[str, Any]]) -> int:
    """Return the lowest unused id greater than the primary."""
    used = {int(row["id"]) for row in rows if str(row.get("id", "")).isdigit()}
    candidate = PRIMARY_ID + 1
    while candidate in used:
        candidate += 1
    return candidate


def _seed_instance_home(destination: Path, source: Path) -> None:
    """Copy non-secret config and user skills into ``destination``.

    Args:
        destination: New isolated Codex home.
        source: Existing primary ``~/.codex`` directory.
    """
    destination.mkdir(parents=True, exist_ok=True)
    if not source.is_dir():
        logger.info("primary Codex home absent; skipping seed source=%s", source)
        return
    for name in _SEED_FILES:
        src = source / name
        if src.is_file():
            shutil.copy2(src, destination / name)
            logger.info("seeded Codex instance file name=%s dest=%s", name, destination)
    _seed_instance_skills(destination / "skills", source / "skills")


def _seed_instance_skills(destination: Path, source: Path) -> None:
    """Seed user-installed native skills without replacing account overrides.

    Codex owns the hidden ``.system`` catalog independently in every
    ``CODEX_HOME``. Visible skill symlinks are recreated with their original
    targets, while standalone skill directories are copied with their assets.

    Args:
        destination: Native skill directory in the new account home.
        source: Native skill directory in the primary account home.
    """
    if not source.is_dir():
        return
    destination.mkdir(parents=True, exist_ok=True)
    for skill in sorted(source.iterdir(), key=lambda path: path.name):
        if skill.name.startswith("."):
            continue
        target = destination / skill.name
        if target.exists() or target.is_symlink():
            logger.info("preserved existing Codex instance skill path=%s", target)
            continue
        if skill.is_symlink():
            try:
                resolved = skill.resolve(strict=True)
            except OSError as exc:
                logger.warning("skipped unreadable Codex skill path=%s error=%s", skill, exc)
                continue
            if not resolved.joinpath("SKILL.md").is_file():
                logger.warning("skipped invalid Codex skill path=%s", skill)
                continue
            target.symlink_to(resolved, target_is_directory=True)
        elif skill.is_dir() and skill.joinpath("SKILL.md").is_file():
            shutil.copytree(skill, target, symlinks=True)
        else:
            logger.warning("skipped invalid Codex skill path=%s", skill)
            continue
        logger.info("seeded Codex instance skill name=%s dest=%s", skill.name, destination)


def _login_lock_dir() -> Path:
    """Return the directory holding login-console locks and markers.

    Parameters: none.
    Returns: the ``codex-login`` directory under the tracker state directory.
    """
    print("parameters=none", file=sys.stderr)
    directory = _state_dir() / "codex-login"
    print(directory, file=sys.stderr)
    return directory


def _console_lock_path(instance_id: int) -> Path:
    """Return the lock a login console holds for one account.

    Parameters: instance_id - registered Codex instance id.
    Returns: the per-account lock file path.
    """
    print(f"instance_id={instance_id}", file=sys.stderr)
    path = _login_lock_dir() / f"instance-{instance_id}.lock"
    print(path, file=sys.stderr)
    return path


def _console_opening_marker(instance_id: int) -> Path:
    """Return the marker written while a console window is starting.

    Parameters: instance_id - registered Codex instance id.
    Returns: the per-account opening marker path.
    """
    print(f"instance_id={instance_id}", file=sys.stderr)
    path = _login_lock_dir() / f"instance-{instance_id}.opening"
    print(path, file=sys.stderr)
    return path


@contextmanager
def _exclusive_lock(path: Path, *, blocking: bool) -> Iterator[bool]:
    """Hold an exclusive ``flock`` on ``path`` for the ``with`` body.

    Parameters: path - lock file; blocking - wait for the lock when True.
    Returns: a context yielding True when the lock is held, False when a
        non-blocking attempt found it taken.
    """
    print(f"path={path} blocking={blocking}", file=sys.stderr)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except BlockingIOError:
            print(False, file=sys.stderr)
            yield False
            return
        try:
            print(True, file=sys.stderr)
            yield True
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
    print(None, file=sys.stderr)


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


def shlex_quote(value: str) -> str:
    """Quote ``value`` for POSIX shells without importing shlex at call sites.

    Args:
        value: Path or token to embed in a shell command.

    Returns:
        A single-quoted string safe for ``bash -lc``.
    """
    return "'" + value.replace("'", "'\"'\"'") + "'"


def reconcile_tts_hooks():
    """Refresh enabled TTS integration through its installed owner.

    Parameters: none.
    Returns: zero when unavailable/disabled or successfully reconciled, otherwise the failure status.
    """
    print('parameters=none', file=sys.stderr)
    command = Path.home() / '.local/bin/tts-reconcile'
    status = 0
    if command.is_file() and os.access(command, os.X_OK):
        try:
            completed = subprocess.run([str(command)], check=False, timeout=30,
                                       stdout=subprocess.DEVNULL)
            status = completed.returncode
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f'TTS hook reconciliation failed: {exc}', file=sys.stderr)
            status = 1
        if status:
            print('TTS hooks could not be refreshed; run tts-reconcile to retry.', file=sys.stderr)
    print(status, file=sys.stderr)
    return status


@log_call(logger)
def create_instance(
    *,
    label: str = "",
    open_login: bool = True,
    spawn_terminal: Callable[..., int] | None = None,
) -> dict[str, Any]:
    """Provision the next Codex account instance and optionally open login.

    Parameters: label - optional human name (for example ``trial``);
        open_login - when True, open the account's press-Enter login console;
        spawn_terminal - injected launcher used by tests so no window opens,
        defaulting to :func:`tracker_sessions.spawn_terminal_with_command`.
    Returns: the new public registry row.

    Raises:
        CodexInstanceError: When the isolated home cannot be created.
    """
    print(f"label={label} open_login={open_login} spawn_terminal={spawn_terminal}", file=sys.stderr)
    registry = load_registry()
    instance_id = _next_instance_id(registry["instances"])
    home = _account_home(instance_id)
    if home.exists() and any(home.iterdir()) and not (home / "auth.json").exists():
        logger.info("reusing empty Codex instance home path=%s", home)
    try:
        _seed_instance_home(home, _primary_home())
    except OSError as exc:
        raise CodexInstanceError(f"cannot create Codex home {home}: {exc}") from exc
    row = {
        "id": instance_id,
        "home": str(home),
        "label": str(label or "").strip(),
        "builtin": False,
        "created_at": _now(),
    }
    registry["instances"].append(row)
    save_registry(registry)
    reconcile_tts_hooks()
    logger.info("created Codex instance id=%s home=%s label=%s", instance_id, home, row["label"])
    if open_login:
        try:
            open_login_console(instance_id, spawn_terminal=spawn_terminal)
        except CodexInstanceError as exc:
            raise CodexInstanceError(
                f"created instance {instance_id} at {home} but could not open a login console"
            ) from exc
    public = _row_public(row)
    print(public, file=sys.stderr)
    return public


def preferred_codex_instance(root: Path | None = None) -> int:
    """Read the independent priority preference shared with the status bar.

    Parameters: root - optional tracker state root.
    Returns: the preferred account id, or zero when no priority is set.
    """
    print(f"root={root}", file=sys.stderr)
    try:
        result = max(0, int(((root or _state_dir()) / PRIORITY_NAME).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        result = 0
    print(result, file=sys.stderr)
    return result


def _write_codex_priority(path: Path, instance_id: int) -> None:
    """Atomically publish a priority change while the caller owns its lock.

    Parameters: path - preference file path; instance_id - registered id or zero to clear.
    Returns: None.
    """
    print(f"path={path} instance_id={instance_id}", file=sys.stderr)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(f"{instance_id}\n", encoding="utf-8")
    temporary.replace(path)
    print(None, file=sys.stderr)


def configure_codex_priority(instance_id: int | Literal["clear"] | None) -> int:
    """Query, set or clear the CX account priority.

    Parameters: instance_id - registered id to prefer, "clear" to reset, or None to query.
    Returns: the resulting preferred account id or zero.
    """
    print(f"instance_id={instance_id}", file=sys.stderr)
    path = _state_dir() / PRIORITY_NAME
    if instance_id is None:
        result = preferred_codex_instance(path.parent)
        print(result, file=sys.stderr)
        return result
    try:
        with _exclusive_lock(path.with_suffix(".lock"), blocking=True):
            if instance_id != "clear":
                require_selectable_codex_instance(instance_id)
            result = 0 if instance_id == "clear" else resolve_instance(instance_id)["id"]
            _write_codex_priority(path, result)
    except OSError as exc:
        raise CodexInstanceError(f"cannot save CX priority: {exc}") from exc
    print(result, file=sys.stderr)
    return result


def _clear_instance_session_bindings(instance_id: int, home: Path) -> int:
    """Drop one removed instance's bindings from wrapped session rows.

    Session rows keep their history but lose the ``CODEX_HOME`` /
    ``ACC_CODEX_INSTANCE`` launch-env pair and any failover target pointing
    at the removed account, so a later resume falls back to the then-selected
    instance instead of the deleted home.

    Parameters: instance_id - removed instance id; home - its account home path.
    Returns: the number of session rows updated.
    """
    print(f"instance_id={instance_id} home={home}", file=sys.stderr)
    from tracker_sessions import locked_registry

    old_home = str(home)
    tag = f"CX{instance_id}"
    updated = 0
    with locked_registry(_state_dir()) as data:
        sessions = data.get("sessions")
        if isinstance(sessions, dict):
            for entry in sessions.values():
                if not isinstance(entry, dict):
                    continue
                env = entry.get("launch_env")
                env = env if isinstance(env, dict) else {}
                bound = (
                    str(env.get(INSTANCE_ENV) or "") == str(instance_id)
                    or str(env.get("CODEX_HOME") or "") == old_home
                )
                failover = str(entry.get("codex_failover_target") or "") == str(instance_id)
                cli_tag = str(entry.get("cli_failover_target") or "") == tag
                if not (bound or failover or cli_tag):
                    continue
                if bound:
                    entry["launch_env"] = {
                        key: value
                        for key, value in env.items()
                        if key not in ("CODEX_HOME", INSTANCE_ENV)
                    }
                if failover:
                    entry.pop("codex_failover_target", None)
                if cli_tag:
                    entry.pop("cli_failover_target", None)
                updated += 1
    logger.info("cleared Codex instance bindings id=%s sessions=%s", instance_id, updated)
    print(updated, file=sys.stderr)
    return updated


def _clear_instance_login_files(instance_id: int) -> None:
    """Unlink a removed instance's login lock and opening marker files.

    Parameters: instance_id - removed instance id.
    Returns: None.
    """
    print(f"instance_id={instance_id}", file=sys.stderr)
    for suffix in (".lock", ".opening"):
        (_login_lock_dir() / f"instance-{instance_id}{suffix}").unlink(missing_ok=True)
    print(None, file=sys.stderr)


def _rewrite_state_agent_bindings(
    instance_id: int,
    home: Path,
    new_id: int | None,
    new_home: Path | None,
) -> int:
    """Rewrite or clear one instance's account binding in the tracker's volatile state.json agent records.

    Only ``codex_home`` and ``codex_instance`` carry the account binding;
    ``instance_number`` is the project-local window number and is left alone.

    Parameters: instance_id - instance being removed or renumbered; home - its
        home path; new_id - target id for a move, or None to clear bindings on
        remove; new_home - target home for a move, or None on remove.
    Returns: the number of agent records updated.
    """
    print(
        f"instance_id={instance_id} home={home} new_id={new_id} new_home={new_home}",
        file=sys.stderr,
    )
    state_path = _state_dir() / "state.json"
    lock_path = _state_dir() / "state.lock"
    if not state_path.is_file():
        print(0, file=sys.stderr)
        return 0
    updated = 0
    with lock_path.open("a+", encoding="utf-8") as lock_handle:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = None
        if isinstance(state, dict):
            for group in ("agents", "retired_end_hook_agents"):
                records = state.get(group)
                if not isinstance(records, dict):
                    continue
                for record in records.values():
                    if not isinstance(record, dict):
                        continue
                    home_match = str(record.get("codex_home") or "") == str(home)
                    id_match = str(record.get("codex_instance") or "") == str(instance_id)
                    if not (home_match or id_match):
                        continue
                    if new_id is None:
                        if home_match:
                            record.pop("codex_home", None)
                        if id_match:
                            record.pop("codex_instance", None)
                    else:
                        if home_match and new_home is not None:
                            record["codex_home"] = str(new_home)
                        if id_match:
                            record["codex_instance"] = (
                                new_id if isinstance(record.get("codex_instance"), int) else str(new_id)
                            )
                    updated += 1
            if updated:
                tmp = state_path.with_suffix(".tmp")
                tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                tmp.replace(state_path)
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
    print(updated, file=sys.stderr)
    return updated


@log_call(logger)
def remove_instance(instance_id: int, *, keep_home: bool = False) -> dict[str, Any]:
    """Remove an extra Codex instance completely: registry row, home, selection, priority, session bindings, and login files.

    Parameters: instance_id - registered account id; keep_home - preserve its account directory.
    Returns: the removed public registry row.
    """
    print(f"instance_id={instance_id} keep_home={keep_home}", file=sys.stderr)
    if instance_id == PRIMARY_ID:
        raise CodexInstanceError("cannot remove the primary Codex instance (id 1)")
    registry = load_registry()
    match = None
    remaining = []
    for row in registry["instances"]:
        if int(row.get("id") or 0) == instance_id:
            match = row
        else:
            remaining.append(row)
    if match is None:
        raise CodexInstanceError(f"unknown Codex instance {instance_id}")
    registry["instances"] = remaining
    if int(registry.get("selected") or PRIMARY_ID) == instance_id:
        registry["selected"] = PRIMARY_ID
        logger.info("selected Codex instance fell back to %s after remove id=%s", PRIMARY_ID, instance_id)
    home = Path(str(match.get("home") or _account_home(instance_id)))
    priority_path = _state_dir() / PRIORITY_NAME
    with _exclusive_lock(priority_path.with_suffix(".lock"), blocking=True):
        if preferred_codex_instance(priority_path.parent) == instance_id:
            _write_codex_priority(priority_path, 0)
        save_registry(registry)
        _clear_instance_session_bindings(instance_id, home)
        _rewrite_state_agent_bindings(instance_id, home, None, None)
    _clear_instance_login_files(instance_id)
    if not keep_home and home.exists():
        shutil.rmtree(home)
        logger.info("removed Codex instance home id=%s path=%s", instance_id, home)
    else:
        logger.info("removed Codex instance registry row id=%s keep_home=%s", instance_id, keep_home)
    result = _row_public(match)
    print(result, file=sys.stderr)
    return result


def _rewrite_instance_session_bindings(
    from_id: int,
    to_id: int,
    old_home: Path,
    new_home: Path,
) -> int:
    """Point sessions bound to one instance at its renumbered identity.

    Rewrites the ``CODEX_HOME`` / ``ACC_CODEX_INSTANCE`` launch-env pair and
    the ``codex_failover_target`` / ``cli_failover_target`` fields of every
    wrapped session that referenced the old id, home, or CX tag.

    Parameters: from_id - source instance id; to_id - target instance id;
        old_home - source account home path; new_home - target account home path.
    Returns: the number of session rows updated.
    """
    print(
        f"from_id={from_id} to_id={to_id} old_home={old_home} new_home={new_home}",
        file=sys.stderr,
    )
    from tracker_sessions import locked_registry

    updated = 0
    with locked_registry(_state_dir()) as data:
        sessions = data.get("sessions")
        if isinstance(sessions, dict):
            for entry in sessions.values():
                if not isinstance(entry, dict):
                    continue
                env = entry.get("launch_env")
                env = env if isinstance(env, dict) else {}
                bound = (
                    str(env.get(INSTANCE_ENV) or "") == str(from_id)
                    or str(env.get("CODEX_HOME") or "") == str(old_home)
                )
                failover = str(entry.get("codex_failover_target") or "") == str(from_id)
                cli_tag = str(entry.get("cli_failover_target") or "") == f"CX{from_id}"
                if not (bound or failover or cli_tag):
                    continue
                if bound:
                    env = dict(env)
                    if str(env.get(INSTANCE_ENV) or "") == str(from_id):
                        env[INSTANCE_ENV] = str(to_id)
                    if str(env.get("CODEX_HOME") or "") == str(old_home):
                        env["CODEX_HOME"] = str(new_home)
                    entry["launch_env"] = env
                if failover:
                    entry["codex_failover_target"] = str(to_id)
                if cli_tag:
                    entry["cli_failover_target"] = f"CX{to_id}"
                updated += 1
    logger.info("rewrote Codex instance bindings from=%s to=%s sessions=%s", from_id, to_id, updated)
    print(updated, file=sys.stderr)
    return updated


def _rename_instance_login_files(from_id: int, to_id: int) -> None:
    """Move a renumbered instance's login lock and opening marker files.

    Parameters: from_id - source instance id; to_id - target instance id.
    Returns: None.
    """
    print(f"from_id={from_id} to_id={to_id}", file=sys.stderr)
    for suffix in (".lock", ".opening"):
        source = _login_lock_dir() / f"instance-{from_id}{suffix}"
        if source.exists():
            source.rename(_login_lock_dir() / f"instance-{to_id}{suffix}")
    print(None, file=sys.stderr)


def _require_instance_move(
    registry: dict[str, Any], from_id: int, to_id: int,
) -> tuple[dict[str, Any], Path, Path]:
    """Validate a Codex account move against the current registry and homes.

    Parameters: registry - current account registry; from_id - source id; to_id - target id.
    Returns: the source registry row and the original and destination homes.
    """
    print(f"registry={registry} from_id={from_id} to_id={to_id}", file=sys.stderr)
    if from_id == PRIMARY_ID:
        raise CodexInstanceError("cannot move the primary Codex instance (id 1)")
    if to_id == PRIMARY_ID:
        raise CodexInstanceError("cannot move onto the primary Codex instance (id 1)")
    if to_id < PRIMARY_ID + 1:
        raise CodexInstanceError(f"target instance id must be >= {PRIMARY_ID + 1}, not {to_id}")
    rows = {int(row.get("id") or 0): row for row in registry["instances"]}
    match = rows.get(from_id)
    if match is None:
        known = ", ".join(str(i) for i in sorted(rows))
        raise CodexInstanceError(
            f"unknown Codex instance {from_id} (known: {known or 'none'})"
        )
    if to_id in rows:
        raise CodexInstanceError(f"instance {to_id} already exists")
    old_home = Path(str(match.get("home") or _account_home(from_id)))
    new_home = _account_home(to_id) if old_home == _account_home(from_id) else old_home
    if new_home != old_home and (new_home.exists() or new_home.is_symlink()):
        raise CodexInstanceError(f"destination home already exists: {new_home}")
    result = match, old_home, new_home
    print(result, file=sys.stderr)
    return result


def _relocate_codex_rollout_index(old_home: Path, new_home: Path) -> None:
    """Rebase absolute rollout paths after the account directory has moved.

    Parameters: old_home - former account home; new_home - current account home.
    Returns: None.
    """
    print(f"old_home={old_home} new_home={new_home}", file=sys.stderr)
    database = new_home / CODEX_STATE_DB
    if database.exists():
        with closing(sqlite3.connect(database.as_uri() + "?mode=rw", uri=True)) as db, db:
            has_threads = db.execute(
                "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'threads'"
            ).fetchone()
            if has_threads:
                db.execute(
                    """
                    UPDATE threads
                    SET rollout_path = ? || substr(rollout_path, length(?) + 1)
                    WHERE instr(rollout_path, ?) = 1 OR instr(rollout_path, ?) = 1
                    """,
                    (str(new_home), str(old_home),
                     f"{old_home}/sessions/", f"{old_home}/archived_sessions/"),
                )
    print(None, file=sys.stderr)


@log_call(logger)
def move_instance(from_id: int, to_id: int) -> dict[str, Any]:
    """Renumber an account, preserving its local Codex conversations and ACC bindings.

    Running panes keep their environment until the session is resumed or retargeted.

    Parameters: from_id - registered instance id to renumber; to_id - free target id (not 1).
    Returns: the public registry row under its new id.
    """
    print(f"from_id={from_id} to_id={to_id}", file=sys.stderr)
    priority_path = _state_dir() / PRIORITY_NAME
    with _exclusive_lock(priority_path.with_suffix(".lock"), blocking=True):
        registry = load_registry()
        match, old_home, new_home = _require_instance_move(registry, from_id, to_id)
        if new_home != old_home and old_home.exists():
            try:
                new_home.parent.mkdir(parents=True, exist_ok=True)
                old_home.rename(new_home)
            except OSError as exc:
                raise CodexInstanceError(f"could not move Codex home to {new_home}: {exc}") from exc
            try:
                _relocate_codex_rollout_index(old_home, new_home)
            except (OSError, sqlite3.Error) as exc:
                try:
                    new_home.rename(old_home)
                except OSError as rollback_error:
                    raise CodexInstanceError(
                        f"could not update the Codex thread index: {exc}; "
                        f"could not return {new_home} to {old_home}: {rollback_error}"
                    ) from rollback_error
                raise CodexInstanceError(f"could not update the Codex thread index: {exc}") from exc
            logger.info("moved Codex instance home from=%s to=%s", old_home, new_home)
        if int(registry.get("selected") or PRIMARY_ID) == from_id:
            registry["selected"] = to_id
            logger.info("selected Codex instance moved from=%s to=%s", from_id, to_id)
        match["id"] = to_id
        match["home"] = str(new_home)
        save_registry(registry)
        if preferred_codex_instance(priority_path.parent) == from_id:
            _write_codex_priority(priority_path, to_id)
        _rewrite_instance_session_bindings(from_id, to_id, old_home, new_home)
        _rewrite_state_agent_bindings(from_id, old_home, to_id, new_home)
        _rename_instance_login_files(from_id, to_id)
    result = _row_public(match)
    logger.info("moved Codex instance from=%s to=%s home=%s", from_id, to_id, new_home)
    print(result, file=sys.stderr)
    return result


@log_call(logger)
def selected_instance_id(registry: dict[str, Any] | None = None) -> int:
    """Return the persisted ChatGPT instance id later ``ca`` launches should use.

    Args:
        registry: Optional already-loaded registry. Loaded from disk when omitted.

    Returns:
        A registered instance id, defaulting to the primary when unset or stale.
    """
    data = registry if registry is not None else load_registry()
    raw = data.get("selected", PRIMARY_ID)
    try:
        instance_id = int(raw)
    except (TypeError, ValueError):
        instance_id = PRIMARY_ID
    known = {
        int(row["id"])
        for row in data.get("instances") or []
        if str(row.get("id", "")).isdigit()
    }
    if instance_id not in known:
        return PRIMARY_ID
    return instance_id


@log_call(logger)
def resolve_instance(instance_id: int) -> dict[str, Any]:
    """Return one registered account without changing the persistent default.

    Args:
        instance_id: Numeric id from :func:`list_instances`.

    Returns:
        The matching public registry row.

    Raises:
        CodexInstanceError: When the id is unknown.
    """
    rows = {int(row["id"]): row for row in list_instances()}
    selected = rows.get(instance_id)
    if selected is None:
        known = ", ".join(str(i) for i in sorted(rows))
        raise CodexInstanceError(
            f"unknown Codex instance {instance_id} (known: {known or 'none'})"
        )
    return selected


def require_selectable_codex_instance(instance_id: int) -> None:
    """Reject a Codex account under the configured weekly quota restriction.

    Parameters: instance_id - registered account selected for launch or switch.
    Returns: None.
    """
    print(f"instance_id={instance_id}", file=sys.stderr)
    from rate_limit_timer import codex_weekly_restrictions

    if instance_id in codex_weekly_restrictions(state_dir=_state_dir()):
        raise CodexInstanceError(
            f"CX{instance_id} is unavailable until its weekly quota resets."
        )
    print(None, file=sys.stderr)


@log_call(logger)
def select_instance(instance_id: int) -> dict[str, Any]:
    """Persist ``instance_id`` as the account later plain ``ca`` launches use.

    Only an explicit numbered fresh-launch command (``caN``) calls this
    mutator. Resume/commit launch overrides, environment overrides, and
    session retargeting use :func:`resolve_instance` instead.

    Parameters: instance_id - registered account ID to persist.
    Returns: the newly selected account registry row.
    """
    print(f"instance_id={instance_id}", file=sys.stderr)
    selected = resolve_instance(instance_id)
    require_selectable_codex_instance(instance_id)
    registry = load_registry()
    registry["selected"] = instance_id
    save_registry(registry)
    logger.info("selected Codex instance id=%s home=%s", instance_id, selected.get("home"))
    print(selected, file=sys.stderr)
    return selected


@log_call(logger)
def resolve_selected_instance() -> dict[str, Any]:
    """Return the instance for this launch.

    ``ACC_CODEX_INSTANCE`` wins when set (``ca2`` exports it). Otherwise the
    persisted registry selection is used so a following ``ca`` keeps the last
    ``caN`` account.

    Parameters: none.
    Returns: the eligible selected account registry row.
    """
    print("parameters=none", file=sys.stderr)
    raw = (os.environ.get(INSTANCE_ENV) or "").strip()
    if raw:
        try:
            instance_id = int(raw)
        except ValueError as exc:
            raise CodexInstanceError(
                f"{INSTANCE_ENV}={raw!r} is not a Codex instance id"
            ) from exc
    else:
        instance_id = selected_instance_id()
    result = resolve_instance(instance_id)
    require_selectable_codex_instance(instance_id)
    print(result, file=sys.stderr)
    return result


def selected_codex_home() -> str:
    """Return the ``CODEX_HOME`` for the currently selected instance.

    Returns:
        Absolute Codex home path.
    """
    return str(resolve_selected_instance()["home"])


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


def _reload_retargeted_session(session_id: str) -> bool:
    """Resume the preserved conversation inside the same attached pane."""
    from tracker_sessions import get_session, reload_session

    entry = get_session(session_id) or {}
    runtime_id = str(entry.get("runtime_session_id") or "")
    return bool(runtime_id) and reload_session(session_id, runtime_session_id=runtime_id)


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


if __name__ == "__main__":
    sys.exit(main())
