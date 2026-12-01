#!/usr/bin/env python3
"""Click-driven Codex instance failover for ACC agent terminals.

The top-left ``CXn`` banner painted by :mod:`kitty_outline_helper` is clickable
for Codex sessions when more than one ChatGPT login is registered. Each click
cycles that session's automatic failover target through the other registered
instances and finally off: with instances 1..3 and a session on CX1 the clicks
go ``CX1→2``, ``CX1→3``, off, ``CX1→2``, …

While a session has a target set and its *current* instance is rate limited
(the same poller evidence that paints the banner red), the tracker runs the
existing manual retarget — ``run_instance_command(["retarget", N, "--session",
ID])`` from :mod:`codex_account_instances`, i.e. what ``acc ca instance
retarget`` does by hand — so the conversation is linked into the other
account's home and the pane reloads with ``codex resume``.

Right-clicking the same banner toggles a per-session *forever* flag instead:
while it is on, every rate-limit hit retargets the session to the next
registered instance in round-robin order and the stored target is advanced
rather than cleared, so the automatic switch repeats for as long as the mode
stays on. The banner marks the mode with a trailing ``∞`` after the
``CXn→m`` badge, and the outline helper draws a purple square outline around
the teal badge while it is active.

The target lives in the session's own registry row
(``sessions/registry.json`` on disk), so it is remembered for that CLI session
across tracker restarts and machine reboots.

The X11 helper persists each click directly and can redraw the banner on its
next paint. The tracker still consumes pending ``outline_clicks.jsonl`` records
from older helpers.

Stdlib only: the system-Python outline helper imports this module too.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable, Mapping, TypeVar

from rate_limit_timer import KIND_IDENTITY_TAGS, KIND_TO_CLI, available_cli_instances

CLICKS_FILENAME = "outline_clicks.jsonl"

#: Registry row field holding the failover target instance id. Absent or 0
#: means failover is off for that session.
FAILOVER_FIELD = "codex_failover_target"
CLI_FAILOVER_FIELD = "cli_failover_target"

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


def registered_instance_ids() -> list[int]:
    """Return every registered Codex account instance id.

    Parameters: none.
    Returns: sorted instance ids; empty when the account registry is
        unreadable.
    """
    print("parameters=none")
    try:
        from codex_account_instances import load_registry

        result = sorted(int(row["id"]) for row in load_registry()["instances"])
    except (OSError, TypeError, ValueError, KeyError):
        result = []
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


def target_cli_tag(target: int | str) -> str:
    """Resolve a saved target to its full account badge.

    Parameters: target - legacy Codex number, full badge tag or zero for off.
    Returns: full badge tag or the empty string.
    """
    print(f"target={target}")
    result = f"CX{target}" if isinstance(target, int) and target else str(target or "")
    print(result)
    return result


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
        row = data["sessions"].get(session_id)
        current = current_cli_tag(row) if isinstance(row, dict) else ""
        if not current:
            print(0)
            return 0
        alternatives = [tag for tag in choices if tag != current]
        tag = _next_choice(target_cli_tag(session_failover_target(row)), alternatives) or ""
        result = _store_cli_target(row, current, tag)
    print(result)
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
        row = max(
            (item for item in data["sessions"].values()
             if isinstance(item, dict) and item.get("tmux_name")
             and outline_id_for_row(item) == outline_id),
            key=lambda item: item.get("last_opened_at") or "",
            default=None,
        )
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
) -> set[str]:
    """Make console badges clickable when an alternative can be selected or cleared.

    Parameters: registry_rows - current session registry rows; instance_ids -
        optional Codex-only destination list for legacy callers.
    Returns: the outline ids of consoles with failover controls.
    """
    print(f"registry_rows={object.__repr__(registry_rows)} instance_ids={instance_ids}")
    choices = set(available_cli_instances()) if instance_ids is None else {
        f"CX{instance_id}" for instance_id in instance_ids
    }
    result: set[str] = set()
    for row in registry_rows:
        if not isinstance(row, Mapping) or not row.get("tmux_name"):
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
) -> bool:
    """Return whether one Codex instance is rate limited in the poller document.

    Parameters: instance - account id; status - poller status document (read
        from disk when None); now - optional epoch seconds override.
    Returns: True when that instance's selected window is exhausted or its
        credits are blocked — the same evidence that paints the banner red.
    """
    print(f"instance={instance} status={status} now={now}")
    from rate_limit_timer import timer_for_kind

    timer = timer_for_kind("codex", instance=str(int(instance)), status=status, now=now)
    result = timer is not None and bool(timer.exhausted)
    print(result)
    return result


def _default_retarget(session_id: str, target: int) -> int:
    """Run the existing manual ``ca instance retarget`` path for one session.

    Parameters: session_id - ACC registry id; target - destination instance.
    Returns: the retarget command's exit status.
    """
    print(f"session_id={session_id} target={target}")
    from codex_account_instances import run_instance_command

    result = run_instance_command(["retarget", str(int(target)), "--session", session_id])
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
) -> list[dict[str, Any]]:
    """Fail over rate-limited Codex sessions to their configured target.

    For every live Codex session whose current instance is blocked and whose
    persisted failover target differs from that instance, run the existing
    retarget (rollout link + ``codex resume`` pane reload) once. A fixed
    target cannot ping-pong: after the switch the target equals the current
    instance and no further automatic switch fires. Sessions with the
    forever flag instead switch to the next other instance on every hit and
    advance the stored target round-robin, so the switch repeats and the
    target is never cleared while the mode stays on.

    Parameters: registry_rows - current session registry rows; quota - poller
        status document (read from disk when None); now - optional epoch
        seconds; root - optional registry root to recheck a target before
        retargeting; tmux_has_session -
        injectable liveness probe; retarget_fn - injectable retarget runner.
    Returns: one record per performed failover with ``session_id``,
        ``from_instance``, ``to_instance`` and the retarget ``status``.
    """
    print(
        f"registry_rows={registry_rows} quota={quota} now={now} root={root} "
        f"tmux_has_session={tmux_has_session} retarget_fn={retarget_fn}"
    )
    if tmux_has_session is None:
        from tracker_sessions import tmux_has_session as _probe

        probe = _probe
    else:
        probe = tmux_has_session
    runner = retarget_fn or _default_retarget
    moment = time.time() if now is None else float(now)
    performed: list[dict[str, Any]] = []
    for row in registry_rows:
        if not isinstance(row, Mapping):
            continue
        if str(row.get("kind") or "").strip().lower() != "codex":
            continue
        target = session_failover_target(row)
        if not isinstance(target, int) or target <= 0:
            continue
        session_id = str(row.get("id") or "").strip()
        tmux_name = str(row.get("tmux_name") or "").strip()
        if not session_id or not tmux_name:
            continue
        if not probe(tmux_name):
            continue
        current = current_instance_of_row(row)
        if current <= 0:
            continue
        forever = session_failover_forever(row)
        if not forever and current == target:
            continue
        if not instance_blocked(current, quota, now=moment):
            continue
        if forever:
            ids = registered_instance_ids()
            dest = target if 0 < target != current else next_failover_target(0, current, ids)
        else:
            dest = target
        if dest <= 0 or dest == current:
            continue
        if root is not None:
            from tracker_sessions import list_sessions

            latest = next((item for item in list_sessions(root=root) if item.get("id") == session_id), {})
            if session_failover_target(latest) != target or current_instance_of_row(latest) != current:
                continue
        status = runner(session_id, dest)
        if forever and root is not None:
            store = next_failover_target(dest, current, ids, wrap=True)
            if store == dest:
                store = current
            set_session_failover_target(session_id, store, root=root)
        performed.append(
            {
                "session_id": session_id,
                "from_instance": current,
                "to_instance": dest,
                "status": status,
            }
        )
    print(performed)
    return performed
