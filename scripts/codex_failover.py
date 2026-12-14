#!/usr/bin/env python3
"""Schedule console failover against the taskbar poller's verified CLI logins.

The top-left identity badge advances the session's saved destination on a
left-click — plain or Alt-modified, always only the clicked console, since
Alt-group syncing moved to the taskbar's Alt+click-all — and toggles recurring
failover on a right-click. On quota exhaustion,
CX-to-CX transfers retain the exact native conversation and pane via account
retargeting. Provider changes use the regular ACC transfer command, which
captures the source transcript and starts a provider-branded receiver in the
same worktree. Recurring mode is copied onto the receiver after a successful
handoff. The outline helper also imports this module using system Python.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from subprocess import DEVNULL, TimeoutExpired, run as run_transfer_command
from typing import Any, Callable, Mapping, TypeVar

from codex_account_instances import preferred_codex_instance, selected_instance_id
from rate_limit_timer import (
    KIND_IDENTITY_TAGS, KIND_TO_CLI, available_cli_instances, instance_entry,
    codex_quota_account_id, codex_weekly_quota, codex_weekly_restrictions, credit_blocked, cx_priority_fallback, read_status, select_window,
    provider_handoff_quota_exhausted, target_cli_tag, timer_for_kind,
)

CLICKS_FILENAME = "outline_clicks.jsonl"

#: Registry row field holding the failover target instance id. An unset target
#: follows the native account schedule unless the console explicitly opted out.
FAILOVER_FIELD = "codex_failover_target"
FAILOVER_OFF_FIELD = "codex_failover_off"
CLI_FAILOVER_FIELD = "cli_failover_target"
FAILOVER_ON_5H_FIELD = "cli_failover_on_5h"
_FAILED_TRANSFER_RETRY_SECONDS = 60
CX_PRIORITY_RESET_SECONDS = 300
# Keep an observed reset pair across a poller refresh that replaces the earlier
# quota window before the preferred account's own deadline.
_priority_waits: dict[tuple[Path, str, str], int] = {}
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
    Returns: the target badge tag or legacy Codex id, or 0 when no target is stored.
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
    row.pop(FAILOVER_OFF_FIELD, None)
    row.pop(FAILOVER_FIELD, None)
    row.pop(CLI_FAILOVER_FIELD, None)
    row.pop(FAILOVER_ON_5H_FIELD, None)
    if isinstance(target, str) and target:
        row[CLI_FAILOVER_FIELD] = target
    elif target:
        row[FAILOVER_FIELD] = target
    elif row.get("kind") == "codex":
        row[FAILOVER_OFF_FIELD] = True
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
    """Resolve the Codex account recorded for a launch.

    Parameters: row - one ACC session registry entry.
    Returns: the pinned account or account matching a legacy launch home,
        or 0 when there is no recorded binding.
    """
    print(f"row={object.__repr__(row)}")
    if str(row.get("kind") or "").strip().lower() != "codex":
        print(0)
        return 0
    launch_env = row.get("launch_env") or {}
    if not isinstance(launch_env, Mapping):
        print(0)
        return 0
    explicit = str(launch_env.get("ACC_CODEX_INSTANCE") or "").strip()
    if explicit.isascii() and explicit.isdecimal():
        result = int(explicit)
        print(result)
        return result
    home = str(launch_env.get("CODEX_HOME") or "").strip()
    result = 0
    if home:
        from codex_account_instances import load_registry

        result = next(
            (int(account["id"]) for account in load_registry()["instances"] if account.get("home") == home),
            0,
        )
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

    restricted = codex_weekly_restrictions(state_dir=root)
    choices = list(available_cli_instances()) if instance_ids is None else [
        f"CX{value}" for value in sorted(set(instance_ids)) if value not in restricted
    ]
    with locked_registry(root) as data:
        row = data["sessions"].get(session_id.strip())
        current = current_cli_tag(row) if isinstance(row, dict) else ""
        if not current or any(current == f"CX{instance}" for instance in restricted):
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
    restricted = codex_weekly_restrictions()
    if any(displayed == f"CX{instance}" for instance in restricted):
        print(None)
        return None
    document = read_status()
    choices = [tag for tag in available_cli_instances(document) if tag != displayed]
    with locked_registry(state_root()) as data:
        row = _row_for_outline_id(data, outline_id)
        if row is None or not displayed or current_cli_tag(row) != displayed:
            print(None)
            return None
        forever = session_failover_forever(row)
        previous = target_cli_tag(_effective_target(
            row, displayed, session_failover_target(row), forever, document, set(choices),
        ))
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


def _effective_target(
    row: Mapping[str, Any], current: str, target: int | str, forever: bool,
    status: Mapping[str, Any], eligible: set[str],
) -> int | str:
    """Resolve native toolbar defaults and reached one-time Codex routes.

    Parameters: row - registry entry; current - console account tag; target - stored destination;
        forever - repeat mode; status - taskbar poller snapshot;
        eligible - verified tags allowed as destinations.
    Returns: the effective destination, or zero when unscheduled.
    """
    print(f"row={object.__repr__(row)} current={current} target={target} forever={forever} status={object.__repr__(status)} eligible={eligible}")
    result = target
    unset = (
        not target and not row.get(FAILOVER_OFF_FIELD)
        and FAILOVER_FIELD not in row and CLI_FAILOVER_FIELD not in row
    )
    if current.startswith("CX") and not forever and (unset or target_cli_tag(target) == current):
        clis = status.get("clis")
        codex = clis.get("codex") if isinstance(clis, Mapping) else None
        if isinstance(codex, Mapping) and codex.get("enabled") is True:
            instance = int(current[2:])
            account = instance_entry(codex, instance)
            # A missing account must never inherit the selected account's route.
            if account.get("id") == instance:
                raw = account.get("failover_target")
                if isinstance(raw, (int, str)):
                    destination = target_cli_tag(raw)
                    # An unconfigured window may change accounts, never providers.
                    if destination in eligible and destination != current and (target or destination.startswith("CX")):
                        result = raw
    print(result)
    return result


def failover_targets_by_outline_id(
    registry_rows: list[Mapping[str, Any]],
    *,
    status: Mapping[str, Any] | None = None,
) -> dict[str, int | str]:
    """Map console badges to their selected or inherited destination.

    Parameters: registry_rows - current session registry rows; status - optional poller snapshot.
    Returns: outline ids mapped to enabled targets, including a reached destination.
    """
    print(f"registry_rows={object.__repr__(registry_rows)} status={object.__repr__(status)}")
    document = read_status() if status is None else status
    eligible = set(available_cli_instances(document))
    result: dict[str, int | str] = {}
    for row in registry_rows:
        if not isinstance(row, Mapping):
            continue
        current = current_cli_tag(row)
        target = _effective_target(
            row, current, session_failover_target(row), session_failover_forever(row), document, eligible,
        )
        if target and current:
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

    restricted = {f"CX{instance}" for instance in codex_weekly_restrictions(status)}
    choices = set(available_cli_instances(status)) if instance_ids is None else {
        f"CX{instance_id}" for instance_id in instance_ids
    } - restricted
    result: set[str] = set()
    for row in registry_rows:
        if (not isinstance(row, Mapping) or not row.get("tmux_name")
                or TRANSFERRED_SOURCE_SESSION_TAG in (row.get("session_tags") or ())):
            continue
        current = current_cli_tag(row)
        if not current or current in restricted or (instance_ids is not None and not current.startswith("CX")):
            continue
        can_clear = instance_ids is None and (
            session_failover_target(row) or session_failover_forever(row)
        )
        if choices.difference({current}) or can_clear:
            result.add(outline_id_for_row(row))
    print(result)
    return result


def low_five_hour(account: Mapping[str, Any], now: float) -> bool:
    """Check a verified account for an active five-hour window below 5%.
    Parameters: account - exact poller snapshot; now - epoch seconds.
    Returns: whether the remaining quota is below the threshold.
    """
    print(f"account={account} now={now}")
    result = any(
        isinstance(window, Mapping) and window.get("label") in ("5h", "rolling")
        and type(window.get("used_percent")) in (float, int)
        and 95 < window["used_percent"] <= 100
        and type(window.get("resets_at")) in (float, int) and window["resets_at"] > now
        for window in account.get("windows") or ()
    )
    print(result)
    return result


def instance_blocked(
    instance: int,
    status: Mapping[str, Any] | None,
    *,
    now: float | None = None,
    kind: str = "codex",
    model: str = "",
) -> bool:
    """Check the account's own poller row for an active quota or credit block.

    Parameters: instance - account id; status - optional poller snapshot;
        now - reference epoch; kind - ACC runtime kind; model - source model id or label.
    Returns: whether the account is confirmed to be blocked.
    """
    print(f"instance={instance} status={object.__repr__(status)} now={now} kind={kind} model={model}")
    document = read_status() if status is None else status
    clis = document.get("clis")
    cli = clis.get(KIND_TO_CLI.get(kind)) if isinstance(clis, Mapping) else None
    blocked = False
    if isinstance(cli, Mapping) and cli.get("enabled") is not False:
        scoped = instance_entry(cli, instance)
        exact = kind != "codex" or codex_quota_account_id(cli, scoped) == instance
        if exact and not scoped.get("stale") and scoped.get("authenticated") is not False:
            timer = timer_for_kind(kind, instance=instance, status=document, now=now, model=model)
            blocked = timer is not None and timer.exhausted
    print(blocked)
    return blocked


def _cx_reset_at(
    tag: str, candidates: Mapping[str, tuple[str, int]], quota: Mapping[str, Any], now: float
) -> int:
    """Get the account's effective reset from its verified quota windows.

    Parameters: tag - candidate badge; candidates - verified accounts; quota - poller snapshot;
        now - reference epoch, optionally before a just-completed rollover.
    Returns: the last blocking reset or the next healthy reset, or zero if unknown.
    """
    print(f"tag={tag} candidates={candidates} quota={object.__repr__(quota)} now={now}", file=sys.stderr)
    instance = candidates[tag][1]
    account = instance_entry(quota.get("clis", {}).get("codex", {}), instance)
    if credit_blocked(account.get("credits")):
        print(0, file=sys.stderr)
        return 0
    windows = account.get("windows")
    if not isinstance(windows, list):
        print(0, file=sys.stderr)
        return 0
    readings = [selected for window in windows if (selected := select_window([window], now))]
    blocked = [int(float(window["resets_at"])) for window, left in readings if left == 0]
    healthy = [int(float(window["resets_at"])) for window, _ in readings]
    result = max(blocked) if blocked else min(healthy, default=0)
    print(result, file=sys.stderr)
    return result


def _weekly_floor_candidates(
    candidates: Mapping[str, tuple[str, int]], quota: Mapping[str, Any], now: float,
) -> dict[str, float]:
    """Collect measured weekly balances for permitted floor fallback accounts.

    Parameters: candidates - verified logins; quota - poller snapshot; now - tick epoch.
    Returns: fallback badges mapped to remaining weekly percentages.
    """
    print(f"candidates={candidates} quota={object.__repr__(quota)} now={now}", file=sys.stderr)
    weekly = codex_weekly_quota(quota, now)
    result = {tag: weekly[instance][0] for tag, (kind, instance) in candidates.items()
              if kind == "codex" and instance in {1, 3} and instance in weekly}
    print(result, file=sys.stderr)
    return result


def _weekly_floor_destination(
    candidates: Mapping[str, tuple[str, int]],
    blocked: set[str],
    quota: Mapping[str, Any],
    now: float,
) -> str:
    """Choose the runnable CX1 or CX3 account with the most weekly quota left.

    Parameters: candidates - verified destination accounts; blocked - ineligible badge tags;
        quota - poller snapshot; now - reference epoch.
    Returns: the fullest account's badge tag, or empty when no measured account can run.
    """
    print(f"candidates={candidates} blocked={blocked} quota={object.__repr__(quota)} now={now}", file=sys.stderr)
    balances = _weekly_floor_candidates(candidates, quota, now)
    ranked = [(left, -candidates[tag][1], tag) for tag, left in balances.items() if tag not in blocked]
    result = max(ranked, default=(0.0, 0, ""))[2]
    print(result, file=sys.stderr)
    return result


def preferred_cx_launch() -> int:
    """Choose a launch-only override for a bare CX command.

    Parameters: none.
    Returns: preferred CX id when appropriate, or zero to keep the launch default.
    """
    print("parameters=none", file=sys.stderr)
    preferred = preferred_codex_instance()
    quota = read_status()
    now = time.time()
    restricted = codex_weekly_restrictions(quota, now=now)
    if not preferred and not restricted:
        print(0, file=sys.stderr)
        return 0
    candidates = available_cli_instances(quota)
    current = selected_instance_id()
    current_tag = f"CX{current}"
    if current in restricted:
        blocked = {tag for tag, (kind, instance) in candidates.items()
                   if kind == "codex" and instance_blocked(instance, quota, now=now)}
        blocked.update(f"CX{instance}" for instance in restricted)
        destination = _weekly_floor_destination(candidates, blocked, quota, now)
        result = candidates[destination][1] if destination else 0
        print(result, file=sys.stderr)
        return result
    priority_tag = f"CX{preferred}"
    result = 0
    if priority_tag in candidates:
        resets = {
            tag: _cx_reset_at(tag, candidates, quota, now)
            for tag in candidates if tag.startswith("CX")
        }
        ready = [
            tag for tag in resets
            if not instance_blocked(candidates[tag][1], quota, now=now)
        ]
        if ready:
            destination = current_tag if current_tag in ready else ready[0]
            if priority_tag in ready and (current_tag not in ready or (
                resets[priority_tag] and resets[current_tag]
                and abs(resets[priority_tag] - resets[current_tag]) <= CX_PRIORITY_RESET_SECONDS
            )):
                destination = priority_tag
        else:
            timed = [tag for tag in resets if resets[tag]]
            destination = min(timed, key=resets.__getitem__, default=current_tag)
            if (resets[priority_tag] and destination in resets
                    and resets[priority_tag] - resets[destination] <= CX_PRIORITY_RESET_SECONDS):
                destination = priority_tag
        if destination != current_tag:
            result = candidates[destination][1]
    print(result, file=sys.stderr)
    return result


def _cx_priority_destination(
    current: str, destination: str, preferred: str, candidates: Mapping[str, tuple[str, int]],
    blocked: set[str], quota: Mapping[str, Any], now: float, root: Path,
) -> str:
    """Resolve competing CX destinations and hold briefly for a nearby preferred reset.

    Parameters: current - blocked source badge; destination - runnable alternate;
        preferred - verified preferred badge; candidates - verified accounts; blocked - blocked badges;
        quota - poller snapshot; now - reference epoch; root - tracker state root.
    Returns: the selected destination, or empty to wait for the preferred reset.
    """
    print(f"current={current} destination={destination} preferred={preferred} candidates={candidates} "
          f"blocked={blocked} quota={object.__repr__(quota)} now={now} root={root}", file=sys.stderr)
    if not preferred or not current.startswith("CX") or not destination.startswith("CX") or destination == preferred:
        print(destination, file=sys.stderr)
        return destination
    priority_reset = _cx_reset_at(preferred, candidates, quota, now)
    other_reset = _cx_reset_at(destination, candidates, quota, now - CX_PRIORITY_RESET_SECONDS)
    near = bool(priority_reset and other_reset and abs(priority_reset - other_reset) <= CX_PRIORITY_RESET_SECONDS)
    result = destination
    if preferred not in blocked and near:
        result = preferred
    elif preferred in blocked and priority_reset > now:
        key = (root, preferred, destination)
        # A healthy account with a reset in the future already has quota.
        # Only wait on its behalf when its exhausted window just rolled over.
        if (near and other_reset <= now) or _priority_waits.get(key) == priority_reset:
            result = ""
    print(result, file=sys.stderr)
    return result


def _observe_cx_resets(
    preferred: str, candidates: Mapping[str, tuple[str, int]], blocked: set[str],
    quota: Mapping[str, Any], now: float, root: Path,
) -> None:
    """Remember nearby exhausted-account resets before their windows roll over.

    Parameters: preferred - verified preference; candidates - verified accounts; blocked - blocked badges;
        quota - poller snapshot; now - reference epoch; root - tracker state root.
    Returns: None.
    """
    print(f"preferred={preferred} candidates={candidates} blocked={blocked} "
          f"quota={object.__repr__(quota)} now={now} root={root}", file=sys.stderr)
    for key, deadline in list(_priority_waits.items()):
        if deadline <= now or (key[0] == root and key[1] != preferred):
            del _priority_waits[key]
    if preferred in blocked:
        reset_at = _cx_reset_at(preferred, candidates, quota, now)
        for tag in blocked:
            if tag != preferred and tag.startswith("CX"):
                other_reset = _cx_reset_at(tag, candidates, quota, now)
                if other_reset and 0 <= reset_at - other_reset <= CX_PRIORITY_RESET_SECONDS:
                    _priority_waits[(root, preferred, tag)] = reset_at
    print(None, file=sys.stderr)


def _reload_queued_turn(session_id: str) -> bool:
    """Re-arm a pending quota retry on the exact thread validated by retarget.

    Parameters: session_id - ACC registry id of the waiting console.
    Returns: whether the attached pane resumed with an automatic retry.
    """
    print(f"session_id={session_id}")
    from tracker_sessions import get_session, restore_session

    runtime_id = (get_session(session_id) or {}).get("runtime_session_id")
    result = bool(runtime_id) and restore_session(
        session_id, runtime_session_id=runtime_id, replace_live=True, retry_queued_turn=True,
    )
    print(result)
    return result


def _default_retarget(session_id: str, target: int, *, queued: bool = False) -> int:
    """Run the existing manual ``ca instance retarget`` path for one session.

    Parameters: session_id - ACC registry id; target - destination instance;
        queued - whether to continue an interrupted rate-limit wait.
    Returns: the retarget command's exit status.
    """
    print(f"session_id={session_id} target={target} queued={queued}")
    from codex_account_instances import run_instance_command

    result = run_instance_command(
        ["retarget", str(target), "--session", session_id],
        reload_session_fn=_reload_queued_turn if queued else None,
    )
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


def _advance_handoff_target(
    source: Mapping[str, Any],
    destination: str,
    choices: list[str],
    *,
    native: bool,
    root: Path,
    low_route: bool = False,
) -> None:
    """Continue the session rotation or the receiving account's taskbar schedule.

    Parameters: source - pre-switch registry row; destination - receiver badge;
        choices - verified ordered badges; native - whether the pane was retargeted;
        root - tracker registry root; low_route - end this native route at CX1.
    Returns: None.
    """
    print(f"low_route={low_route} source={object.__repr__(source)} destination={destination} choices={choices} native={native} root={root}")
    from tracker_sessions import ACC_TRANSFER_SOURCE_TMUX_ENV, locked_registry

    forever = session_failover_forever(source)
    allow_5h = source.get(FAILOVER_ON_5H_FIELD) is True
    if low_route:
        next_tag = "" if destination == "CX1" else "CX1"
    elif forever:
        next_tag = _next_choice(destination, choices, wrap=True) if len(choices) > 1 else ""
    else:
        # A self-target marks the one-time handoff as reached. Resolve future
        # switches against the new account's current schedule.
        next_tag = destination
    with locked_registry(root) as registry:
        rows = registry["sessions"]
        live_source = rows.get(source["id"])
        if live_source is not None and (
            session_failover_target(live_source) != session_failover_target(source)
            or session_failover_forever(live_source) != forever
            or (live_source.get(FAILOVER_ON_5H_FIELD) is True) != allow_5h
            or (not forever and current_cli_tag(live_source) != destination)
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
            _store_failover_forever(receiver, forever and not low_route)
            _store_cli_target(receiver, destination, next_tag or "")
            if next_tag and (low_route or (forever and allow_5h)):
                receiver[FAILOVER_ON_5H_FIELD] = True
    print(None)


def _live_failover_source(tmux_name: str, current: str) -> bool:
    """Verify the exact source pane and its live Codex account before handoff.

    Parameters: tmux_name - registered tmux session name; current - expected source CLI tag.
    Returns: whether the pane is live and, for Codex, runs on the expected account.
    """
    print(f"tmux_name={tmux_name} current={current}")
    from tracker_sessions import _environ_from_pid

    try:
        pane = subprocess.run(
            ["tmux", "display-message", "-p", "-t", f"={tmux_name}:",
             "#{session_name} #{pane_dead} #{pane_pid}"],
            capture_output=True, text=True, timeout=1, check=False,
        )
    except (OSError, TimeoutExpired):
        print(False)
        return False
    fields = pane.stdout.split()
    if pane.returncode or len(fields) != 3 or fields[:2] != [tmux_name, "0"]:
        print(False)
        return False
    if not current.startswith("CX"):
        print(True)
        return True
    # A registry-only retarget can leave an older account running in the pane.
    # Check the native process binding, which is inherited from the real launch.
    pids = [fields[2]]
    while pids:
        pid = pids.pop()
        proc = Path("/proc") / pid
        try:
            executable = (proc / "exe").readlink().name
            if executable in {"codex", "codex-native"} or executable.startswith("codex-"):
                env = _environ_from_pid(int(pid))
                instance = current_instance_of_row({"kind": "codex", "launch_env": env})
                if instance:
                    result = f"CX{instance}" == current
                    print(result)
                    return result
            pids.extend((proc / "task" / pid / "children").read_text().split())
        except OSError:
            continue
    print(False)
    return False


def _earlier_reset_destination(
    current: str, scheduled: str, rotate: bool, candidates: Mapping[str, tuple[str, int]],
    blocked: set[str], eligible: set[str], quota: Mapping[str, Any], now: float, queued_until: float,
) -> str:
    """Find a permitted Codex reset strictly before both source wait deadlines.

    Parameters: current - source badge; scheduled - authorized target; rotate - allow other accounts;
        candidates - verified logins; blocked - exhausted badges; eligible - unrestricted badges;
        quota - poller snapshot; now - tick epoch; queued_until - pending pane deadline or zero.
    Returns: earliest eligible badge or an empty string to keep waiting.
    """
    print(f"current={current} scheduled={scheduled} rotate={rotate} candidates={candidates} "
          f"blocked={blocked} eligible={eligible} quota={object.__repr__(quota)} now={now} queued_until={queued_until}")
    result = ""
    if current.startswith("CX") and current in blocked:
        best = min(queued_until, _cx_reset_at(current, candidates, quota, now))
        for tag in candidates:
            if (tag == current or tag not in eligible or tag not in blocked
                    or not tag.startswith("CX") or (not rotate and tag != scheduled)):
                continue
            reset = _cx_reset_at(tag, candidates, quota, now)
            if now < reset < best or (result and reset == best and tag == scheduled):
                result, best = tag, reset
    print(result)
    return result


def auto_failover_once(
    registry_rows: list[Mapping[str, Any]],
    *,
    quota: Mapping[str, Any] | None = None,
    now: float | None = None,
    root: Path | None = None,
    tmux_has_session: Callable[[str], bool] | None = None,
    retarget_fn: Callable[[str, int], int] | None = None,
    queued_resets: Mapping[str, float] | None = None,
    still_queued: Callable[[str], bool] | None = None,
) -> list[dict[str, Any]]:
    """Run failover for live consoles with a saved or inherited destination.

    A reached one-time target follows the new account's taskbar schedule
    when available, with priority fallback when there is no such schedule.

    Parameters: registry_rows - current session registry rows; quota - optional
        status document; now - reference epoch; root - optional state root;
        tmux_has_session - injectable liveness probe; retarget_fn - injectable
        native CX retarget runner; queued_resets - confirmed pending deadlines by tmux name;
        still_queued - optional fresh pane check before switching.
    Returns: attempted switch records with session id, source, destination and status.
    """
    print(
        f"registry_rows={object.__repr__(registry_rows)} quota={object.__repr__(quota)} now={now} "
        f"root={root} tmux_has_session={tmux_has_session} retarget_fn={retarget_fn} "
        f"queued_resets={queued_resets} still_queued={still_queued}"
    )
    from tracker_sessions import TRANSFERRED_SOURCE_SESSION_TAG, get_session

    document = read_status() if quota is None else quota
    candidates = available_cli_instances(document)
    moment = time.time() if now is None else now
    registry_root = state_root(root)
    preference_root = registry_root if root is not None else None
    restricted = {f"CX{instance}" for instance in
                  codex_weekly_restrictions(document, now=moment, state_dir=registry_root)}
    eligible = set(candidates) - restricted
    preferred = target_cli_tag(preferred_codex_instance(preference_root))
    preferred = preferred if preferred in candidates and preferred not in restricted else ""
    performed: list[dict[str, Any]] = []
    pending = [
        row for row in registry_rows if isinstance(row, Mapping)
        and (row.get("kind") == "codex" or session_failover_target(row))
        and TRANSFERRED_SOURCE_SESSION_TAG not in (row.get("session_tags") or ())
    ]
    for key, failed_at in list(_failed_transfers.items()):
        if moment - failed_at >= _FAILED_TRANSFER_RETRY_SECONDS:
            del _failed_transfers[key]
    if not candidates or (not pending and not preferred):
        print(performed)
        return performed
    blocked = {
        tag for tag, (kind, instance) in candidates.items()
        if instance_blocked(instance, document, now=moment, kind=kind)
    }
    _observe_cx_resets(preferred, candidates, blocked, document, moment, registry_root)
    floor_destination = (
        _weekly_floor_destination(candidates, blocked | restricted, document, moment)
        if restricted else ""
    )
    if tmux_has_session is None:
        # Skip closed bookmarks in bulk before checking the exact process binding.
        from stale_pane_monitor import list_live_acc_tmux_names

        live_names = set(list_live_acc_tmux_names(pending))
        pending = [row for row in pending if row.get("tmux_name") in live_names]
    for row in pending:
        session_id = str(row.get("id") or "")
        tmux_name = str(row.get("tmux_name") or "")
        current = current_cli_tag(row)
        if not session_id or not tmux_name or not current:
            continue
        source_kind = str(row["kind"])
        source_account = int(current[2:])
        target = session_failover_target(row)
        target_tag = target_cli_tag(target)
        forever = session_failover_forever(row)
        scheduled = _effective_target(row, current, target, forever, document, eligible)
        if not scheduled:
            continue
        inherited = scheduled != target
        priority_fallback = bool(preferred and not inherited and target_tag == current and not forever)
        saved_allow_5h = row.get(FAILOVER_ON_5H_FIELD) is True
        account = instance_entry(document.get("clis", {}).get("codex", {}), source_account)
        low_route = (
            current.startswith("CX") and target_cli_tag(scheduled).startswith("CX")
            and (account.get("id") == source_account and account.get("failover_on_5h") is True
                 if inherited else saved_allow_5h)
        )
        if low_route:
            # Priority and recurring schedules must never divert the final hop.
            destination = _scheduled_destination(
                current, target_cli_tag(scheduled), False, list(candidates), blocked | restricted,
            )
            if destination and destination != "CX1" and low_five_hour(
                instance_entry(document["clis"]["codex"], candidates[destination][1]), moment
            ):
                destination = ""
            if not destination:
                destination = _scheduled_destination(
                    current, "CX1", False, list(candidates), blocked | restricted,
                )
        elif current in restricted:
            destination = floor_destination
        else:
            destination = _scheduled_destination(
                current, target_cli_tag(scheduled), forever, list(candidates), blocked | restricted,
            )
            if not inherited:
                if priority_fallback:
                    destination = cx_priority_fallback(current, preferred, candidates, blocked | restricted)
                destination = _cx_priority_destination(
                    current, destination, preferred, candidates, blocked | restricted, document, moment, registry_root
                )
        queued_until = (queued_resets or {}).get(tmux_name, 0)
        if not low_route and not destination and queued_until > moment:
            sources = candidates
            exhausted = blocked
            allowed = eligible
            if current in restricted:
                # The weekly floor removes even the source from the destination catalog.
                if not instance_blocked(source_account, document, now=moment):
                    continue
                sources = {**candidates, current: (source_kind, source_account)}
                exhausted = blocked | {current}
                allowed = eligible.intersection(_weekly_floor_candidates(candidates, document, moment))
            destination = _earlier_reset_destination(
                current, target_cli_tag(scheduled), forever or priority_fallback,
                sources, exhausted, allowed, document, moment, queued_until,
            )
        if not destination:
            continue
        kind, instance = candidates[destination]
        native = current.startswith("CX") and kind == "codex"
        if native:
            early = low_route and current in candidates and low_five_hour(account, moment)
            if not early and current not in blocked and current not in restricted and (
                current in candidates or not instance_blocked(source_account, document, now=moment)
            ):
                continue
        else:
            allow_5h = saved_allow_5h
            if inherited:
                account_quota = instance_entry(document.get("clis", {}).get("codex", {}), source_account)
                allow_5h = account_quota.get("failover_on_5h") is True
            env = row.get("launch_env") or {}
            model = str(row.get("observed_model") or env.get("CODEX_AGENT_MODEL_NAME") or "")
            if not provider_handoff_quota_exhausted(
                document, source_kind, source_account, model, moment, allow_5h,
            ):
                continue
        retry_key = (registry_root, session_id, current, destination)
        if retry_key in _failed_transfers:
            continue
        live = (tmux_has_session(tmux_name) if tmux_has_session is not None
                else _live_failover_source(tmux_name, current))
        if not live:
            continue
        if root is not None:
            latest = get_session(session_id, root=registry_root)
            if (not latest or latest.get("tmux_name") != tmux_name
                    or current_cli_tag(latest) != current
                    or latest.get(FAILOVER_OFF_FIELD) != row.get(FAILOVER_OFF_FIELD)
                    or session_failover_target(latest) != target
                    or session_failover_forever(latest) != forever
                    or (latest.get(FAILOVER_ON_5H_FIELD) is True) != saved_allow_5h
                    or TRANSFERRED_SOURCE_SESSION_TAG in (latest.get("session_tags") or ())):
                continue
        if native:
            queued = queued_until > moment
            if queued and still_queued is not None and not still_queued(tmux_name):
                continue
            if retarget_fn:
                status = retarget_fn(session_id, instance)
            elif queued:
                status = _default_retarget(session_id, instance, queued=True)
            else:
                status = _default_retarget(session_id, instance)
        else:
            status = _transfer_to_cli(session_id, kind, instance, registry_root)
        if status != 0:
            _failed_transfers[retry_key] = moment
        elif low_route or (forever and target) or (native and target_tag == current):
            choices = [tag for tag in candidates if tag not in restricted]
            _advance_handoff_target(row, destination, choices, native=native, root=registry_root, low_route=low_route)
        performed.append({
            "session_id": session_id,
            "from_instance": int(current[2:]) if native else current,
            "to_instance": instance if native else destination,
            "status": status,
        })
    print(performed)
    return performed
