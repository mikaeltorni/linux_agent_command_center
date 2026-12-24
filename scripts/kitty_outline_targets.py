"""Focused sibling module of kitty_outline.py (kitty_outline_targets).
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Collection, Mapping, Sequence




# Asking Kitty for a window ID starts a process, and the ID only changes when a
# window moves to another OS window.
WINDOW_ID_TTL_SECONDS = 10.0
_WINDOW_IDS: dict[tuple[str, str, int], tuple[float, int]] = {}


def cached_platform_window_id(
    *,
    kitty: str,
    listen_on: str,
    window_id: str,
    kitty_pid: int,
    run: Callable[..., subprocess.CompletedProcess[str]],
    which: Callable[[str], str | None] | None,
) -> int:
    """Return an X11 window ID, asking Kitty again only after it expires.

    Parameters: kitty - Kitty path; listen_on - remote-control address; window_id - Kitty window;
        kitty_pid - Kitty process; run - subprocess runner; which - executable lookup.
    Returns: the X11 window ID, or 0 when unknown. Unknown IDs are never kept.
    """
    print(
        f"kitty={kitty} listen_on={listen_on} window_id={window_id} kitty_pid={kitty_pid} run={run} which={which}",
        file=sys.stderr,
    )
    now = time.monotonic()
    for key in [key for key, (expires, _) in _WINDOW_IDS.items() if expires <= now]:
        del _WINDOW_IDS[key]
    key = (listen_on, window_id, kitty_pid)
    if key in _WINDOW_IDS:
        result = _WINDOW_IDS[key][1]
    else:
        result = resolve_platform_window_id(
            kitty=kitty, listen_on=listen_on, window_id=window_id, kitty_pid=kitty_pid, run=run, which=which
        )
        if result:
            _WINDOW_IDS[key] = (now + WINDOW_ID_TTL_SECONDS, result)
    print(result, file=sys.stderr)
    return result


def resolve_kitty_targets_for_tmux(
    note_tmux: Mapping[str, str],
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    which: Callable[[str], str | None] | None = None,
    environ_for: Callable[[int], dict[str, str]] | None = None,
) -> list[KittyOutlineTarget]:
    """Resolve Kitty remote-control targets for note→tmux pairs.

    Mirrors Agent Command Center title updates: each attached tmux client
    exposes ``KITTY_WINDOW_ID`` and ``KITTY_LISTEN_ON`` on its process
    environment; those identify the outer OS window without env-matching the
    nested agent process.

    Args:
        note_tmux: note_id → live tmux session name.
        run: Injectable subprocess runner.
        which: Injectable executable lookup.
        environ_for: Injectable ``/proc`` environ reader (tests).

    Returns:
        One :class:`KittyOutlineTarget` per discoverable client window.
    """
    print(f"note_tmux={note_tmux} run={run} which={which} environ_for={environ_for}", file=sys.stderr)
    read_env = environ_for or environ_from_pid
    executable_lookup = which or shutil.which
    kitty = executable_lookup("kitty") or "kitty"
    targets: list[KittyOutlineTarget] = []
    seen: set[tuple[str, str, str]] = set()
    clients = tmux_client_pids_by_session(run=run, which=which) if note_tmux else {}
    for note_id, tmux_name in note_tmux.items():
        nid = (note_id or "").strip()
        if not nid:
            continue
        for pid in clients.get((tmux_name or "").strip(), []):
            env = read_env(pid)
            window_id = (env.get("KITTY_WINDOW_ID") or "").strip()
            listen_on = (env.get("KITTY_LISTEN_ON") or "").strip()
            kitty_pid_raw = (env.get("KITTY_PID") or "").strip()
            kitty_pid = int(kitty_pid_raw) if kitty_pid_raw.isdigit() else 0
            if not window_id:
                continue
            if not listen_on:
                listen_on = DEFAULT_KITTY_LISTEN_ON
            key = (nid, listen_on, window_id)
            if key in seen:
                continue
            seen.add(key)
            platform_id = cached_platform_window_id(
                kitty=kitty,
                listen_on=listen_on,
                window_id=window_id,
                kitty_pid=kitty_pid,
                run=run,
                which=which,
            )
            targets.append(
                KittyOutlineTarget(
                    note_id=nid,
                    listen_on=listen_on,
                    window_id=window_id,
                    platform_window_id=platform_id,
                    kitty_pid=kitty_pid,
                )
            )
    print(targets, file=sys.stderr)
    return targets


def plan_outline_sync(
    *,
    desired: Mapping[str, OutlineColor],
    applied: Mapping[str, str],
    border_hidden_ids: Collection[str] | None = None,
) -> OutlineSyncPlan:
    """Diff desired note→color map against applied fingerprints.

    Args:
        desired: note_id → resolved outline color for currently In Progress
            notes that should show an outline.
        applied: note_id → :meth:`OutlineColor.fingerprint` last successfully
            applied.
        border_hidden_ids: Note ids whose native Kitty border color is hidden
            while the helper paints the primary DONE outline.

    Returns:
        :class:`OutlineSyncPlan` with applies (new or changed) and clears
        (previously applied notes no longer desired).
    """
    to_apply: dict[str, OutlineColor] = {}
    hidden_ids = set(border_hidden_ids or ())
    for note_id, color in desired.items():
        key = (note_id or "").strip()
        if not key:
            continue
        fingerprint = color.fingerprint()
        if key in hidden_ids:
            fingerprint = f"{fingerprint}:native-hidden"
        if applied.get(key) != fingerprint:
            to_apply[key] = color
    # Clear anything previously applied that is no longer desired.
    to_clear = sorted(key for key in applied if key not in desired)
    return OutlineSyncPlan(to_apply=to_apply, to_clear=to_clear)
