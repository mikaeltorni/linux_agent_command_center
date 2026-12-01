#!/usr/bin/env python3
"""Schedule console failover against the taskbar poller's verified CLI logins.

The top-left identity badge advances the session's saved destination on a
left-click, advances it on every console with the same live CLI state on an
Alt+left-click, and toggles recurring failover on a right-click. On quota exhaustion,
CX-to-CX transfers retain the exact native conversation and pane via account
retargeting. Provider changes use the regular ACC transfer command, which
captures the source transcript and starts a provider-branded receiver in the
same worktree. Recurring mode is copied onto the receiver after a successful
handoff. The outline helper also imports this module using system Python.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from subprocess import DEVNULL, TimeoutExpired, run as run_transfer_command
from typing import Any, Callable, Mapping, TypeVar

from rate_limit_timer import (
    KIND_IDENTITY_TAGS, KIND_TO_CLI, available_cli_instances, instance_entry,
    read_status, target_cli_tag, timer_for_kind,
)

CLICKS_FILENAME = "outline_clicks.jsonl"

#: Registry row field holding the failover target instance id. Absent or 0
#: means failover is off for that session.
FAILOVER_FIELD = "codex_failover_target"
CLI_FAILOVER_FIELD = "cli_failover_target"
_FAILED_TRANSFER_RETRY_SECONDS = 60
_failed_transfers: dict[tuple[Path, str, str, str], float] = {}

#: Registry row field marking forever-cycling failover. Present and truthy
#: means every rate-limit hit advances the target instead of clearing it.
FAILOVER_FOREVER_FIELD = "codex_failover_forever"


def state_root(state_dir: Path | None = None) -> Path:
    """Return the tracker state root, honoring the shared env precedence.

    Parameters: state_dir - optional explicit root override (tests).
    Returns: ``AGENT_COMMAND_CENTER_STATE_DIR``, else
        ``CODEX_AGENT_TRACKER_STATE_DIR``, else
        ``~/.local/state/codex-agent-tracker``.
    """
    print(f"state_dir={state_dir}")
    if state_dir is not None:
        result = Path(state_dir)
        print(result)
        return result
    root = (
        os.environ.get("AGENT_COMMAND_CENTER_STATE_DIR")
        or os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR")
        or ""
    ).strip()
    result = Path(root) if root else Path.home() / ".local/state/codex-agent-tracker"
    print(result)
    return result


def clicks_path(state_dir: Path | None = None) -> Path:
    """Return the banner-click journal path inside the tracker state dir.

    Parameters: state_dir - optional explicit state root override.
    Returns: ``<state root>/outline_clicks.jsonl``.
    """
    result = state_root(state_dir) / CLICKS_FILENAME
    print(f"state_dir={state_dir}")
    print(result)
    return result


def record_outline_click(note_id: str, state_dir: Path | None = None) -> bool:
    """Append one banner-click record for the X11 outline helper.

    Parameters: note_id - outline id (note id or tmux name) whose CX banner
        was clicked; state_dir - optional state root override.
    Returns: True when the line was appended, False on any I/O failure (a
        lost click must never crash the helper's event loop).
    """
    print(f"note_id={note_id} state_dir={state_dir}")
    outline_id = str(note_id or "").strip()
    if not outline_id:
        print(False)
        return False
    try:
        path = clicks_path(state_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {"note_id": outline_id, "at": time.time()}
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
    except OSError:
        print(False)
        return False
    print(True)
    return True


def read_pending_clicks(state_dir: Path | None = None) -> list[dict[str, Any]]:
    """Read every pending click record without removing them.

    Parameters: state_dir - optional state root override.
    Returns: list of ``{"note_id": str, "at": float}`` records; a missing or
        corrupt file yields an empty list.
    """
    print(f"state_dir={state_dir}")
    result: list[dict[str, Any]] = []
    try:
        text = clicks_path(state_dir).read_text(encoding="utf-8")
    except OSError:
        print(result)
        return result
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and str(record.get("note_id") or "").strip():
            record["note_id"] = str(record["note_id"]).strip()
            result.append(record)
    print(result)
    return result


def consume_outline_clicks(state_dir: Path | None = None) -> list[dict[str, Any]]:
    """Read and clear the click journal in one step.

    Parameters: state_dir - optional state root override.
    Returns: the click records that were pending; the file is truncated
        afterwards so the next tick only sees new clicks.
    """
    print(f"state_dir={state_dir}")
    records = read_pending_clicks(state_dir)
    if records:
        try:
            clicks_path(state_dir).write_text("", encoding="utf-8")
        except OSError:
            pass
    print(records)
    return records


def session_failover_target(row: Mapping[str, Any]) -> int | str:
    """Return the failover target instance id stored on one registry row.

    Parameters: row - one ACC session registry entry.
    Returns: the target badge tag or legacy Codex id, or 0 when failover is off.
    """
    print(f"row={object.__repr__(row)}")
    tag = row.get(CLI_FAILOVER_FIELD)
    if isinstance(tag, str) and tag:
        print(tag)
        return tag
    try:
        result = int(str(row.get(FAILOVER_FIELD) or "0").strip() or "0")
    except (TypeError, ValueError):
        result = 0
    if result < 0:
        result = 0
    print(result)
    return result


def session_failover_forever(row: Mapping[str, Any]) -> bool:
    """Return whether one registry row has forever-cycling failover on.

    Parameters: row - one ACC session registry entry.
    Returns: True when the forever flag is present and truthy.
    """
    print(f"row={row}")
    result = bool(row.get(FAILOVER_FOREVER_FIELD))
    print(result)
    return result


def _store_failover_forever(row: dict[str, Any], on: bool) -> None:
    """Write the forever flag into a session row under the registry lock.

    Parameters: row - mutable session row; on - True to enable forever mode.
    Returns: None.
    """
    print(f"row={object.__repr__(row)} on={on}")
    if on:
        row[FAILOVER_FOREVER_FIELD] = True
    else:
        row.pop(FAILOVER_FOREVER_FIELD, None)
    print(None)


def set_session_failover_forever(
    session_id: str,
    on: bool,
    root: Path | None = None,
) -> dict[str, Any] | None:
    """Persist one session's forever-cycling flag in the on-disk registry.

    Parameters: session_id - ACC registry id; on - True to enable forever
        cycling; root - optional tracker state root.
    Returns: the updated registry row, or None when the id is unknown.
    """
    print(f"session_id={session_id} on={on} root={root}")
    from tracker_sessions import locked_registry

    wanted = str(session_id or "").strip()
    if not wanted:
        print(None)
        return None
    with locked_registry(root) as data:
        entry = data.get("sessions", {}).get(wanted)
        if not entry or not isinstance(entry, dict):
            print(None)
            return None
        _store_failover_forever(entry, bool(on))
        result = dict(entry)
    print(result)
    return result


def _store_failover_target(row: dict[str, Any], target: int | str) -> None:
    """Write the selected target into a session row under the registry lock.

    Parameters: row - mutable session row; target - badge tag, Codex id, or zero for off.
    Returns: None.
    """
    print(f"row={object.__repr__(row)} target={target}")
    row.pop(FAILOVER_FIELD, None)
    row.pop(CLI_FAILOVER_FIELD, None)
    if isinstance(target, str) and target:
        row[CLI_FAILOVER_FIELD] = target
    elif target:
        row[FAILOVER_FIELD] = target
    print(None)


def set_session_failover_target(
    session_id: str,
    target: int,
    root: Path | None = None,
) -> dict[str, Any] | None:
    """Persist one session's failover target in the on-disk registry.

    Parameters: session_id - ACC registry id; target - instance id to fail
        over to (0 disables); root - optional tracker state root.
    Returns: the updated registry row, or None when the id is unknown.
    """
    print(f"session_id={session_id} target={target} root={root}")
    from tracker_sessions import locked_registry

    wanted = str(session_id or "").strip()
    try:
        value = max(0, int(target))
    except (TypeError, ValueError):
        value = 0
    if not wanted:
        print(None)
        return None
    with locked_registry(root) as data:
        entry = data.get("sessions", {}).get(wanted)
        if not entry or not isinstance(entry, dict):
            print(None)
            return None
        _store_failover_target(entry, value)
        result = dict(entry)
    print(result)
    return result


def current_instance_of_row(row: Mapping[str, Any]) -> int:
    """Return the Codex instance a registry row is actually running on.

    Parameters: row - one ACC session registry entry.
    Returns: the ``ACC_CODEX_INSTANCE`` launch pin, else the persisted
        selection; 0 for non-Codex rows or unresolvable selections.
    """
    print(f"row={row}")
    if str(row.get("kind") or "").strip().lower() != "codex":
        print(0)
        return 0
    launch_env = row.get("launch_env") or {}
    if isinstance(launch_env, dict):
        explicit = str(launch_env.get("ACC_CODEX_INSTANCE") or "").strip()
        if explicit.isdigit():
            result = int(explicit)
            print(result)
            return result
    try:
        from codex_account_instances import selected_instance_id

        result = int(selected_instance_id())
    except (OSError, TypeError, ValueError):
        result = 0
    print(result)
    return result


def next_failover_target(
    current_target: int,
    current_instance: int,
    instance_ids: list[int] | tuple[int, ...] | set[int],
    *,
    wrap: bool = False,
) -> int:
    """Compute the next failover target when the banner is clicked.

    Parameters: current_target - the session's current target (0 = off);
        current_instance - the instance the session runs on; instance_ids -
        every registered instance id; wrap - True to restart at the first
        other instance instead of switching off after the last one.
    Returns: the next target: the first other instance when off, the
        following other instance when set, and 0 (off) after the last one,
        or the first other instance again when ``wrap`` is set.
    """
    print(
        f"current_target={current_target} current_instance={current_instance} "
        f"instance_ids={instance_ids} wrap={wrap}"
    )
    others = sorted({int(i) for i in instance_ids if int(i) != int(current_instance)})
    try:
        target = int(current_target)
    except (TypeError, ValueError):
        target = 0
    result = _next_choice(target, others, wrap=wrap) or 0
    print(result)
    return result


Choice = TypeVar("Choice", int, str)


def _next_choice(target: Choice, choices: list[Choice], *, wrap: bool = False) -> Choice | None:
    """Advance through ordered destinations, optionally cycling past the end.

    Parameters: target - current selection; choices - ordered alternatives;
        wrap - restart from the first choice after the last.
    Returns: the next choice, or None for off.
    """
    print(f"target={target} choices={choices} wrap={wrap}")
    result = None
    if choices:
        position = choices.index(target) + 1 if target in choices else 0
        if position < len(choices) or wrap:
            result = choices[position % len(choices)]
    print(result)
    return result


def outline_id_for_row(row: Mapping[str, Any]) -> str:
    """Return the outline identity (note id or tmux name) of one registry row.

    Parameters: row - one ACC session registry entry.
    Returns: the launch env's in-progress note id, else the tmux session
        name, else an empty string.
    """
    print(f"row={object.__repr__(row)}")
    launch_env = row.get("launch_env") or {}
    note_id = ""
    if isinstance(launch_env, dict):
        note_id = str(
            launch_env.get("PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID") or ""
        ).strip()
    result = note_id or str(row.get("tmux_name") or "").strip()
    print(result)
    return result


def session_for_outline_id(
    outline_id: str,
    registry_rows: list[Mapping[str, Any]],
) -> dict[str, Any] | None:
    """Find the registry row whose banner was clicked.

    Parameters: outline_id - clicked outline identity; registry_rows -
        current session registry rows.
    Returns: the matching row as a dict, or None.
    """
    print(f"outline_id={outline_id} registry_rows={registry_rows}")
    wanted = str(outline_id or "").strip()
    result = None
    if wanted:
        for row in registry_rows:
            if not isinstance(row, Mapping):
                continue
            if outline_id_for_row(row) == wanted:
                result = dict(row)
                break
    print(result)
    return result


def current_cli_tag(row: Mapping[str, Any]) -> str:
    """Resolve the live identity used for the row's quota and banner.

    Parameters: row - one ACC registry entry.
    Returns: the current account badge, or an empty string for unsupported kinds.
    """
    print(f"row={object.__repr__(row)}")
    kind = str(row.get("kind") or "").strip().lower()
    tag = ""
    if kind == "codex":
        instance = current_instance_of_row(row)
        if instance > 0:
            tag = f"CX{instance}"
    elif kind in KIND_TO_CLI:
        tag = f"{KIND_IDENTITY_TAGS[kind]}1"
    print(tag)
    return tag


def _store_cli_target(row: dict[str, Any], current: str, tag: str) -> int | str:
    """Persist a destination, retaining the integer format for native CX retargets.

    Parameters: row - locked session row; current - source badge; tag - target badge.
    Returns: the persisted tag, Codex id, or zero for off.
    """
    print(f"row={object.__repr__(row)} current={current} tag={tag}")
    target = int(tag[2:]) if current.startswith("CX") and tag.startswith("CX") else tag or 0
    _store_failover_target(row, target)
    print(target)
    return target


def cycle_session_failover(
    session_id: str,
    *,
    instance_ids: list[int] | None = None,
    root: Path | None = None,
) -> int | str:
    """Advance a session's selected destination under the registry lock.

    Parameters: session_id - ACC registry id; instance_ids - optional Codex-only
        destination list for legacy callers; root - optional tracker state root.
    Returns: the persisted target, or zero for off or an unknown session.
    """
    print(f"session_id={session_id} instance_ids={instance_ids} root={root}")
    from tracker_sessions import locked_registry

    choices = list(available_cli_instances()) if instance_ids is None else [
        f"CX{value}" for value in sorted(set(instance_ids))
    ]
    with locked_registry(root) as data:
        row = data["sessions"].get(session_id.strip())
        current = current_cli_tag(row) if isinstance(row, dict) else ""
        if not current:
            print(0)
            return 0
        alternatives = [tag for tag in choices if tag != current]
        tag = _next_choice(target_cli_tag(session_failover_target(row)), alternatives) or ""
        result = _store_cli_target(row, current, tag)
    print(result)
    return result


def _row_for_outline_id(data: Mapping[str, Any], outline_id: str) -> dict[str, Any] | None:
    """Pick the live registry row whose console badge was clicked.

    Parameters: data - locked registry document; outline_id - console identity.
    Returns: the newest matching row, or None when no live console matches.
    """
    print(f"outline_id={outline_id}")
    from tracker_sessions import TRANSFERRED_SOURCE_SESSION_TAG

    result = max(
        (item for item in data["sessions"].values()
         if isinstance(item, dict) and item.get("tmux_name")
         and TRANSFERRED_SOURCE_SESSION_TAG not in (item.get("session_tags") or ())
         and outline_id_for_row(item) == outline_id),
        key=lambda item: item.get("last_opened_at") or "",
        default=None,
    )
    print(object.__repr__(result))
    return result


def _update_outline_failover(
    outline_id: str, displayed_instance: int | str, *, toggle_forever: bool,
) -> tuple[int | str, bool] | None:
    """Update a clicked console's destination or forever mode atomically.

    Parameters: outline_id - console identity; displayed_instance - current badge
        or legacy Codex id; toggle_forever - whether this is a mode change.
    Returns: the persisted target and mode, or None for a stale or ineligible click.
    """
    print(f"outline_id={outline_id} displayed_instance={displayed_instance} toggle_forever={toggle_forever}")
    from tracker_sessions import locked_registry

    displayed = target_cli_tag(displayed_instance)
    choices = [tag for tag in available_cli_instances() if tag != displayed]
    with locked_registry(state_root()) as data:
        row = _row_for_outline_id(data, outline_id)
        if row is None or not displayed or current_cli_tag(row) != displayed:
            print(None)
            return None
        forever = session_failover_forever(row)
        previous = target_cli_tag(session_failover_target(row))
        if not choices and not (forever or previous):
            print(None)
            return None
        if toggle_forever:
            forever = not forever if choices else False
            _store_failover_forever(row, forever)
            tag = previous if previous in choices else choices[0] if forever else ""
        else:
            tag = _next_choice(previous, choices) or ""
        result = (_store_cli_target(row, displayed, tag), forever)
    print(result)
    return result


def cycle_outline_failover(outline_id: str, displayed_instance: int | str) -> int | str | None:
    """Cycle the failover destination for the clicked console badge.

    Parameters: outline_id - console identity; displayed_instance - current badge
        or legacy Codex id.
    Returns: the new target, zero for off, or None for a rejected click.
    """
    print(f"outline_id={outline_id} displayed_instance={displayed_instance}")
    update = _update_outline_failover(outline_id, displayed_instance, toggle_forever=False)
    result = update[0] if update is not None else None
    print(result)
    return result


def toggle_outline_failover_forever(
    outline_id: str, displayed_instance: int | str,
) -> tuple[int | str, bool] | None:
    """Toggle recurring automatic failover for the clicked console.

    Parameters: outline_id - console identity; displayed_instance - current badge
        or legacy Codex id.
    Returns: the selected target and new mode, or None for a rejected click.
    """
    print(f"outline_id={outline_id} displayed_instance={displayed_instance}")
    result = _update_outline_failover(outline_id, displayed_instance, toggle_forever=True)
    print(result)
    return result


def _update_outline_failover_group(
    outline_id: str, displayed_instance: int | str,
) -> tuple[int | str, list[str]] | None:
    """Cycle the clicked console's destination and sync every same-state console.

    The clicked row's next target is computed exactly like a plain click, then
    stored on every live console whose current CLI tag equals the clicked
    badge, so all instances in the same state follow together. Consoles in a
    different state keep their own schedule.

    Parameters: outline_id - console identity; displayed_instance - current badge
        or legacy Codex id.
    Returns: the persisted target and the outline ids synced to it (clicked row
        first), or None for a stale or ineligible click.
    """
    print(f"outline_id={outline_id} displayed_instance={displayed_instance}")
    from tracker_sessions import TRANSFERRED_SOURCE_SESSION_TAG, locked_registry

    displayed = target_cli_tag(displayed_instance)
    choices = [tag for tag in available_cli_instances() if tag != displayed]
    with locked_registry(state_root()) as data:
        row = _row_for_outline_id(data, outline_id)
        if row is None or not displayed or current_cli_tag(row) != displayed:
            print(None)
            return None
        previous = target_cli_tag(session_failover_target(row))
        if not choices and not previous:
            print(None)
            return None
        tag = _next_choice(previous, choices) or ""
        target = _store_cli_target(row, displayed, tag)
        synced = [outline_id_for_row(row)]
        for other in data["sessions"].values():
            if not isinstance(other, dict) or other is row:
                continue
            if (not other.get("tmux_name")
                    or TRANSFERRED_SOURCE_SESSION_TAG in (other.get("session_tags") or ())):
                continue
            if current_cli_tag(other) != displayed:
                continue
            _store_cli_target(other, displayed, tag)
            follower = outline_id_for_row(other)
            if follower:
                synced.append(follower)
        result = (target, synced)
    print(result)
    return result


def cycle_outline_failover_group(
    outline_id: str, displayed_instance: int | str,
) -> tuple[int | str, list[str]] | None:
    """Cycle the failover destination for the clicked badge and all same-state consoles.

    Parameters: outline_id - console identity; displayed_instance - current badge
        or legacy Codex id.
    Returns: the new target and the synced outline ids, zero for off, or None
        for a rejected click.
    """
    print(f"outline_id={outline_id} displayed_instance={displayed_instance}")
    result = _update_outline_failover_group(outline_id, displayed_instance)
    print(result)
    return result


def process_outline_clicks(
    state_dir: Path | None,
    registry_rows: list[Mapping[str, Any]],
    *,
    root: Path | None = None,
    instance_ids: list[int] | None = None,
) -> list[dict[str, Any]]:
    """Consume pending banner clicks and cycle each session's failover.

    Map each pending record from an older helper to its session and persist the
    next failover target in journal order.

    Parameters: state_dir - tracker state root holding the clicks file;
        registry_rows - current session registry rows; root - optional
        registry state root; instance_ids - optional legacy Codex-only choices.
    Returns: one record per applied click with ``session_id``, ``outline_id``
        and the new ``target``.
    """
    print(
        f"state_dir={state_dir} registry_rows={registry_rows} root={root} "
        f"instance_ids={instance_ids}"
    )
    changes: list[dict[str, Any]] = []
    for click in consume_outline_clicks(state_dir):
        outline_id = str(click.get("note_id") or "").strip()
        row = session_for_outline_id(outline_id, registry_rows)
        if row is None:
            continue
        session_id = str(row.get("id") or "").strip()
        if not session_id:
            continue
        target = cycle_session_failover(
            session_id,
            instance_ids=instance_ids,
            root=root,
        )
        changes.append(
            {"session_id": session_id, "outline_id": outline_id, "target": target}
        )
    print(changes)
    return changes


def failover_targets_by_outline_id(
    registry_rows: list[Mapping[str, Any]],
) -> dict[str, int | str]:
    """Map console badges to any selected alternative account.

    Parameters: registry_rows - current session registry rows.
    Returns: outline ids mapped to targets, excluding off and self targets.
    """
    print(f"registry_rows={object.__repr__(registry_rows)}")
    result: dict[str, int | str] = {}
    for row in registry_rows:
        if not isinstance(row, Mapping):
            continue
        target = session_failover_target(row)
        current = current_cli_tag(row)
        if target and current and target_cli_tag(target) != current:
            outline_id = outline_id_for_row(row)
            if outline_id:
                result[outline_id] = target
    print(result)
    return result


def failover_forever_by_outline_id(
    registry_rows: list[Mapping[str, Any]],
) -> dict[str, bool]:
    """Map console badges to their enabled repeat mode.

    Parameters: registry_rows - current session registry rows.
    Returns: outline ids mapped to True when forever mode is enabled.
    """
    print(f"registry_rows={object.__repr__(registry_rows)}")
    result = {
        outline_id: True for row in registry_rows
        if isinstance(row, Mapping) and current_cli_tag(row) and session_failover_forever(row)
        and (outline_id := outline_id_for_row(row))
    }
    print(result)
    return result


def clickable_outline_ids(
    registry_rows: list[Mapping[str, Any]],
    *,
    instance_ids: list[int] | None = None,
    status: Mapping[str, Any] | None = None,
) -> set[str]:
    """Make console badges clickable when an alternative can be selected or cleared.

    Parameters: registry_rows - current session registry rows; instance_ids -
        optional Codex-only destination list for legacy callers; status - optional poller snapshot.
    Returns: the outline ids of consoles with failover controls.
    """
    print(f"registry_rows={object.__repr__(registry_rows)} instance_ids={instance_ids} status={object.__repr__(status)}")
    from tracker_sessions import TRANSFERRED_SOURCE_SESSION_TAG

    choices = set(available_cli_instances(status)) if instance_ids is None else {
        f"CX{instance_id}" for instance_id in instance_ids
    }
    result: set[str] = set()
    for row in registry_rows:
        if (not isinstance(row, Mapping) or not row.get("tmux_name")
                or TRANSFERRED_SOURCE_SESSION_TAG in (row.get("session_tags") or ())):
            continue
        current = current_cli_tag(row)
        if not current or (instance_ids is not None and not current.startswith("CX")):
            continue
        can_clear = instance_ids is None and (
            session_failover_target(row) or session_failover_forever(row)
        )
        if choices.difference({current}) or can_clear:
            result.add(outline_id_for_row(row))
    print(result)
    return result


def instance_blocked(
    instance: int,
    status: Mapping[str, Any] | None,
    *,
    now: float | None = None,
    kind: str = "codex",
) -> bool:
    """Check the account's own poller row for an active quota or credit block.

    Parameters: instance - account id; status - optional poller snapshot;
        now - reference epoch; kind - ACC runtime kind.
    Returns: whether the account is confirmed to be blocked.
    """
    print(f"instance={instance} status={object.__repr__(status)} now={now} kind={kind}")
    document = read_status() if status is None else status
    clis = document.get("clis")
    cli = clis.get(KIND_TO_CLI.get(kind)) if isinstance(clis, Mapping) else None
    blocked = False
    if isinstance(cli, Mapping) and cli.get("enabled") is not False:
        scoped = instance_entry(cli, instance)
        exact = kind != "codex" or not cli.get("instances") or scoped.get("id") == instance
        if exact and not scoped.get("stale") and scoped.get("authenticated") is not False:
            timer = timer_for_kind(kind, instance=instance, status=document, now=now)
            blocked = timer is not None and timer.exhausted
    print(blocked)
    return blocked


def _default_retarget(session_id: str, target: int) -> int:
    """Run the existing manual ``ca instance retarget`` path for one session.

    Parameters: session_id - ACC registry id; target - destination instance.
    Returns: the retarget command's exit status.
    """
    print(f"session_id={session_id} target={target}")
    from codex_account_instances import run_instance_command

    result = run_instance_command(["retarget", str(target), "--session", session_id])
    print(result)
    return result


def _transfer_to_cli(session_id: str, kind: str, instance: int, root: Path) -> int:
    """Launch the existing transcript-based transfer against the chosen CLI.

    Parameters: session_id - source ACC id; kind - receiver runtime kind;
        instance - destination account number; root - tracker state root.
    Returns: the existing ACC transfer command's process status.
    """
    print(f"session_id={session_id} kind={kind} instance={instance} root={root}")
    from worktree_transfer import HARNESS_TO_KIND

    harness = next(name for name, runtime in HARNESS_TO_KIND.items() if runtime == kind)
    command = [
        sys.executable, str(Path(__file__).with_name("codex-agent-tracker")),
        "transfer", "--source-session", session_id, "--harness", harness,
    ]
    if kind == "codex":
        command.extend(["--codex-instance", str(instance)])
    try:
        # Empty prompt and no compaction require captured context without an
        # additional provider call. The transfer command owns source cleanup.
        result = run_transfer_command(
            command, stdin=DEVNULL, check=False, timeout=45,
            env={
                **os.environ,
                "AGENT_COMMAND_CENTER_STATE_DIR": str(root),
                "CODEX_AGENT_TRACKER_STATE_DIR": str(root),
            },
        ).returncode
    except (OSError, TimeoutExpired):
        result = 1
    print(result)
    return result


def _scheduled_destination(
    current: str, target: str, forever: bool, candidates: list[str], blocked: set[str],
) -> str:
    """Choose one runnable destination in the configured rotation.

    Parameters: current - source tag; target - scheduled tag; forever - whether
        to look past an unavailable target; candidates - verified provider tags;
        blocked - tags currently out of quota.
    Returns: the destination badge or an empty string while waiting.
    """
    print(f"current={current} target={target} forever={forever} candidates={candidates} blocked={blocked}")
    if not forever:
        result = target if target in candidates and target != current and target not in blocked else ""
        print(result)
        return result
    start = candidates.index(target) if target in candidates else (
        (candidates.index(current) + 1) % len(candidates) if current in candidates else 0
    )
    ordered = candidates[start:] + candidates[:start]
    result = next((tag for tag in ordered if tag != current and tag not in blocked), "")
    print(result)
    return result


def _apply_rotation(
    source: Mapping[str, Any],
    destination: str,
    choices: list[str],
    *,
    native: bool,
    root: Path,
) -> None:
    """Continue recurring failover on the successfully switched session.

    Parameters: source - pre-switch registry row; destination - receiver badge;
        choices - verified ordered badges; native - whether the pane was retargeted;
        root - tracker registry root.
    Returns: None.
    """
    print(f"source={object.__repr__(source)} destination={destination} choices={choices} native={native} root={root}")
    from tracker_sessions import ACC_TRANSFER_SOURCE_TMUX_ENV, locked_registry

    next_tag = _next_choice(destination, choices, wrap=True) if len(choices) > 1 else ""
    with locked_registry(root) as registry:
        rows = registry["sessions"]
        live_source = rows.get(source["id"])
        if live_source is not None and (
            session_failover_target(live_source) != session_failover_target(source)
            or not session_failover_forever(live_source)
        ):
            print(None)
            return
        receiver = live_source if native else max(
            (row for row in rows.values()
             if (row.get("launch_env") or {}).get(ACC_TRANSFER_SOURCE_TMUX_ENV) == source["tmux_name"]
             and current_cli_tag(row) == destination),
            key=lambda row: row.get("last_opened_at") or "",
            default=None,
        )
        if receiver:
            _store_failover_forever(receiver, True)
            _store_cli_target(receiver, destination, next_tag or "")
    print(None)


def auto_failover_once(
    registry_rows: list[Mapping[str, Any]],
    *,
    quota: Mapping[str, Any] | None = None,
    now: float | None = None,
    root: Path | None = None,
    tmux_has_session: Callable[[str], bool] | None = None,
    retarget_fn: Callable[[str, int], int] | None = None,
) -> list[dict[str, Any]]:
    """Run scheduled transfers for currently quota-blocked, live consoles.

    Parameters: registry_rows - current session registry rows; quota - optional
        status document; now - reference epoch; root - optional state root;
        tmux_has_session - injectable liveness probe; retarget_fn - injectable
        native CX retarget runner.
    Returns: attempted switch records with session id, source, destination and status.
    """
    print(
        f"registry_rows={object.__repr__(registry_rows)} quota={object.__repr__(quota)} now={now} "
        f"root={root} tmux_has_session={tmux_has_session} retarget_fn={retarget_fn}"
    )
    from tracker_sessions import TRANSFERRED_SOURCE_SESSION_TAG, get_session, tmux_has_session as default_probe

    probe = tmux_has_session or default_probe
    retarget = retarget_fn or _default_retarget
    document = read_status() if quota is None else quota
    candidates = available_cli_instances(document)
    moment = time.time() if now is None else now
    registry_root = state_root(root)
    performed: list[dict[str, Any]] = []
    pending = [
        row for row in registry_rows if isinstance(row, Mapping)
        and session_failover_target(row)
        and TRANSFERRED_SOURCE_SESSION_TAG not in (row.get("session_tags") or ())
    ]
    for key, failed_at in list(_failed_transfers.items()):
        if moment - failed_at >= _FAILED_TRANSFER_RETRY_SECONDS:
            del _failed_transfers[key]
    if not candidates or not pending:
        print(performed)
        return performed
    blocked = {
        tag for tag, (kind, instance) in candidates.items()
        if instance_blocked(instance, document, now=moment, kind=kind)
    }
    for row in pending:
        session_id = str(row.get("id") or "")
        tmux_name = str(row.get("tmux_name") or "")
        current = current_cli_tag(row)
        if not session_id or not tmux_name or not current:
            continue
        if current not in blocked:
            if current in candidates:
                continue
            kind = str(row["kind"])
            account = current_instance_of_row(row) if kind == "codex" else 1
            if not instance_blocked(account, document, now=moment, kind=kind):
                continue
        target = session_failover_target(row)
        forever = session_failover_forever(row)
        destination = _scheduled_destination(current, target_cli_tag(target), forever, list(candidates), blocked)
        if not destination or not probe(tmux_name):
            continue
        retry_key = (registry_root, session_id, current, destination)
        if retry_key in _failed_transfers:
            continue
        if root is not None:
            latest = get_session(session_id, root=registry_root)
            if (not latest or current_cli_tag(latest) != current
                    or session_failover_target(latest) != target
                    or session_failover_forever(latest) != forever
                    or TRANSFERRED_SOURCE_SESSION_TAG in (latest.get("session_tags") or ())):
                continue
        kind, instance = candidates[destination]
        native = current.startswith("CX") and kind == "codex"
        status = retarget(session_id, instance) if native else _transfer_to_cli(
            session_id, kind, instance, registry_root,
        )
        if status != 0:
            _failed_transfers[retry_key] = moment
        elif forever:
            _apply_rotation(row, destination, list(candidates), native=native, root=registry_root)
        performed.append({
            "session_id": session_id,
            "from_instance": int(current[2:]) if native else current,
            "to_instance": instance if native else destination,
            "status": status,
        })
    print(performed)
    return performed
