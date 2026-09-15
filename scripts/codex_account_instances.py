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
    acc ca instance list [--json]
    acc ca instance remove N [--keep-home]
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
  - ``login_shell_command``: isolated ``codex login`` that skips ACC wrapping.

Usage:
    from codex_account_instances import create_instance, resolve_selected_instance
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

try:
    from acc_logging_utils import get_logger, log_call
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger, log_call

logger = get_logger(__name__)

# Selector consumed by ``ca``/``cr``/``cac`` and bare ``codex`` launches.
INSTANCE_ENV = "ACC_CODEX_INSTANCE"
REGISTRY_NAME = "codex-instances.json"
REGISTRY_VERSION = 1
ACCOUNT_HOME_PREFIX = ".codex-account-"
PRIMARY_ID = 1
# Files copied into a fresh home so the new login inherits model/config,
# lifecycle hooks, and instructions without inheriting credentials or history.
_SEED_FILES = ("config.toml", "AGENTS.md", "hooks.json")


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


def login_shell_command(codex_home: str) -> str:
    """Return a shell command that runs ``codex login`` in ``codex_home``.

    The ACC wrapper would otherwise intercept ``codex`` and wrap it in a
    tracked tmux session. The raw-launch and skip-tracker markers keep login
    as a plain interactive ChatGPT OAuth flow.

    Args:
        codex_home: Absolute isolated Codex home.

    Returns:
        A ``bash -lc``-ready command string.
    """
    home = shlex_quote(codex_home)
    return (
        f"export CODEX_HOME={home} "
        "AGENT_COMMAND_CENTER_RAW_LAUNCH=1 "
        "CODEX_AGENT_SKIP_TRACKER=1 "
        "ATTS_SUPPRESS_ANNOUNCEMENTS=1; "
        "exec ${HOME}/.local/bin/codex login"
    )


def shlex_quote(value: str) -> str:
    """Quote ``value`` for POSIX shells without importing shlex at call sites.

    Args:
        value: Path or token to embed in a shell command.

    Returns:
        A single-quoted string safe for ``bash -lc``.
    """
    return "'" + value.replace("'", "'\"'\"'") + "'"


@log_call(logger)
def create_instance(
    *,
    label: str = "",
    open_login: bool = True,
    spawn_terminal: Callable[..., int] | None = None,
) -> dict[str, Any]:
    """Provision the next Codex account instance and optionally open login.

    Args:
        label: Optional human name (for example ``trial``).
        open_login: When True, open a terminal running ``codex login``.
        spawn_terminal: Injected launcher used by tests so no window opens.
            Defaults to :func:`tracker_sessions.spawn_terminal_with_command`.

    Returns:
        The new public registry row.

    Raises:
        CodexInstanceError: When the isolated home cannot be created.
    """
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
    logger.info("created Codex instance id=%s home=%s label=%s", instance_id, home, row["label"])
    if open_login:
        launcher = spawn_terminal
        if launcher is None:
            from tracker_sessions import spawn_terminal_with_command

            launcher = spawn_terminal_with_command
        command = login_shell_command(str(home))
        title = f"Codex login [{instance_id}]"
        status = launcher(command, title=title, kind="codex")
        if status != 0:
            logger.warning("Codex login terminal failed id=%s status=%s", instance_id, status)
            raise CodexInstanceError(
                f"created instance {instance_id} at {home} but could not open a login terminal"
            )
        logger.info("opened Codex login terminal id=%s", instance_id)
    return _row_public(row)


@log_call(logger)
def remove_instance(instance_id: int, *, keep_home: bool = False) -> dict[str, Any]:
    """Remove an extra Codex instance from the registry and optionally its home.

    Args:
        instance_id: Numeric id from :func:`list_instances`.
        keep_home: When True, leave ``~/.codex-account-N`` on disk.

    Returns:
        The removed public row.

    Raises:
        CodexInstanceError: When the id is the primary or is unknown.
    """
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
    save_registry(registry)
    home = Path(str(match.get("home") or _account_home(instance_id)))
    if not keep_home and home.exists():
        shutil.rmtree(home)
        logger.info("removed Codex instance home id=%s path=%s", instance_id, home)
    else:
        logger.info("removed Codex instance registry row id=%s keep_home=%s", instance_id, keep_home)
    return _row_public(match)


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


@log_call(logger)
def select_instance(instance_id: int) -> dict[str, Any]:
    """Persist ``instance_id`` as the account later plain ``ca`` launches use.

    Only an explicit numbered fresh-launch command (``caN``) calls this
    mutator. Resume/commit launch overrides, environment overrides, and
    session retargeting use :func:`resolve_instance` instead.

    Args:
        instance_id: Numeric id from :func:`list_instances`.

    Returns:
        The public registry row that is now selected.

    Raises:
        CodexInstanceError: When the id is unknown.
    """
    selected = resolve_instance(instance_id)
    registry = load_registry()
    registry["selected"] = instance_id
    save_registry(registry)
    logger.info("selected Codex instance id=%s home=%s", instance_id, selected.get("home"))
    return selected


@log_call(logger)
def resolve_selected_instance() -> dict[str, Any]:
    """Return the instance for this launch.

    ``ACC_CODEX_INSTANCE`` wins when set (``ca2`` exports it). Otherwise the
    persisted registry selection is used so a following ``ca`` keeps the last
    ``caN`` account.

    Returns:
        The public registry row for the selected instance.

    Raises:
        CodexInstanceError: When the env var is not a known id.
    """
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
    return resolve_instance(instance_id)


def selected_codex_home() -> str:
    """Return the ``CODEX_HOME`` for the currently selected instance.

    Returns:
        Absolute Codex home path.
    """
    return str(resolve_selected_instance()["home"])


def _instance_parser() -> argparse.ArgumentParser:
    """Return the parser for words after ``ca instance``."""
    parser = argparse.ArgumentParser(
        prog="acc ca instance",
        add_help=True,
        description="Manage extra ChatGPT Codex logins (isolated CODEX_HOME).",
    )
    sub = parser.add_subparsers(dest="action", required=True)
    create = sub.add_parser("create", help="provision a new Codex home and open login")
    create.add_argument("--label", default="", help="optional display name (for example trial)")
    create.add_argument(
        "--no-login",
        action="store_true",
        help="create the home without opening a login terminal",
    )
    listing = sub.add_parser("list", help="show registered Codex account instances")
    listing.add_argument("--json", action="store_true", help="print machine-readable JSON")
    remove = sub.add_parser("remove", help="delete extra instance N")
    remove.add_argument("instance_id", help="numeric instance id from the list")
    remove.add_argument(
        "--keep-home",
        action="store_true",
        help="unregister without deleting the Codex home directory",
    )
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
    return parser


@log_call(logger)
def run_instance_command(
    argv: list[str],
    *,
    spawn_terminal: Callable[..., int] | None = None,
    reload_session_fn: Callable[[str], bool] | None = None,
) -> int:
    """Execute ``create`` / ``list`` / ``remove`` / ``retarget``.

    Args:
        argv: Tokens after ``ca instance``.
        spawn_terminal: Optional injected login launcher for tests.
        reload_session_fn: Optional pane reload (tests inject a no-op).

    Returns:
        Process exit status (0 on success, 2 on usage/state errors).
    """
    if not argv:
        print(
            "usage: acc ca instance {create,list,remove,retarget} ...",
            file=sys.stderr,
        )
        return 2
    parser = _instance_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return 0 if code in (0, None) else 2
    try:
        if args.action == "list":
            rows = list_instances()
            if args.json:
                print(json.dumps({"instances": rows}, indent=2))
            else:
                print(format_instance_list(rows))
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
                print("complete ChatGPT login in the new terminal, then run the command above.")
            return 0
        if args.action == "remove":
            try:
                instance_id = int(args.instance_id)
            except ValueError as exc:
                raise CodexInstanceError(
                    f"instance id must be an integer, not {args.instance_id!r}"
                ) from exc
            row = remove_instance(instance_id, keep_home=args.keep_home)
            print(f"removed Codex instance {row['id']} home={row['home']}")
            return 0
        if args.action == "retarget":
            try:
                instance_id = int(args.instance_id)
            except ValueError as exc:
                raise CodexInstanceError(
                    f"instance id must be an integer, not {args.instance_id!r}"
                ) from exc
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
                        with locked_registry() as registry:
                            current = registry.get("sessions", {}).get(session_id)
                            if current is not None and original is not None:
                                for key in ("launch_env", "runtime_session_id"):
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
            return 0
    except CodexInstanceError as exc:
        logger.warning("codex instance command failed action=%s error=%s", args.action, exc)
        print(f"acc ca instance: {exc}", file=sys.stderr)
        return 2
    print(
        "usage: acc ca instance {create,list,remove,retarget} ...",
        file=sys.stderr,
    )
    return 2


def _reload_retargeted_session(session_id: str) -> bool:
    """Resume the preserved conversation inside the same attached pane."""
    from tracker_sessions import get_session, reload_session

    entry = get_session(session_id) or {}
    runtime_id = str(entry.get("runtime_session_id") or "")
    return bool(runtime_id) and reload_session(session_id, runtime_session_id=runtime_id)
