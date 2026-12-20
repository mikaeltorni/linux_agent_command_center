"""scripts/codex_account_instances.py — remove slice.
"""
from __future__ import annotations

import fcntl
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Callable, Iterator, Literal

try:
    from acc_logging_utils import get_logger, log_call
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger, log_call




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
