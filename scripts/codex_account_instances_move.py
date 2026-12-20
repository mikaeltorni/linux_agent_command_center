"""scripts/codex_account_instances.py — move slice.
"""
from __future__ import annotations

import sqlite3
import sys
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator, Literal

try:
    from acc_logging_utils import get_logger, log_call
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger, log_call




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
