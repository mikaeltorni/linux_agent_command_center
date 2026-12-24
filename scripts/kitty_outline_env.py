"""Focused sibling module of kitty_outline.py (kitty_outline_env).
"""
from __future__ import annotations
import sys

import json
import shutil
import subprocess
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path




def _assert_no_geometry(commands: list[OutlineCommand]) -> list[OutlineCommand]:
    """Raise if any command argv contains a geometry-changing verb."""
    for command in commands:
        for verb in _GEOMETRY_VERBS:
            if verb in command.argv:
                raise ValueError(f"outline command must not change geometry: {verb}")
    return commands


def environ_from_pid(pid: int) -> dict[str, str]:
    """Read ``/proc/<pid>/environ`` into a string map (best-effort).

    Args:
        pid: Process id to inspect.

    Returns:
        Decoded environment mapping, or empty on failure.
    """
    if not pid:
        return {}
    try:
        raw = Path(f"/proc/{int(pid)}/environ").read_bytes()
    except (OSError, ValueError):
        return {}
    env: dict[str, str] = {}
    for item in raw.split(b"\0"):
        if not item or b"=" not in item:
            continue
        key, value = item.split(b"=", 1)
        try:
            env[key.decode()] = value.decode(errors="replace")
        except Exception:
            continue
    return env


def tmux_client_pids_by_session(
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    which: Callable[[str], str | None] | None = None,
) -> dict[str, list[int]]:
    """List the attached tmux clients of every session with one tmux call.

    Parameters: run - subprocess runner; which - executable lookup.
    Returns: client process IDs by session name, empty when tmux is unavailable.
    """
    print(f"run={run} which={which}", file=sys.stderr)
    clients: dict[str, list[int]] = {}
    tmux = (which or shutil.which)("tmux")
    if not tmux:
        print(clients, file=sys.stderr)
        return clients
    try:
        listed = run(
            [tmux, "list-clients", "-F", "#{client_session}\t#{client_pid}"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        print(clients, file=sys.stderr)
        return clients
    if listed.returncode == 0:
        for line in (listed.stdout or "").splitlines():
            session, _, pid = line.rpartition("\t")
            if session and pid.strip().isdigit():
                clients.setdefault(session, []).append(int(pid))
    print(clients, file=sys.stderr)
    return clients


def resolve_platform_window_id(
    *,
    kitty: str,
    listen_on: str,
    window_id: str,
    kitty_pid: int = 0,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    which: Callable[[str], str | None] | None = None,
) -> int:
    """Resolve the X11 ``platform_window_id`` for one Kitty window.

    Thin wrapper delegating to _resolve_platform_window_id_impl.
    Parameters: kitty, listen_on, window_id, kitty_pid, run, which.
    Returns: the _resolve_platform_window_id_impl result.
    """
    print(f"kitty={kitty}, listen_on={listen_on}, window_id={window_id}, kitty_pid={kitty_pid}, run={run}, which={which}", file=sys.stderr)
    _result = _resolve_platform_window_id_impl(kitty=kitty, listen_on=listen_on, window_id=window_id, kitty_pid=kitty_pid, run=run, which=which)
    print(_result, file=sys.stderr)
    return _result

def _resolve_platform_window_id_impl(
    *,
    kitty: str,
    listen_on: str,
    window_id: str,
    kitty_pid: int = 0,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    which: Callable[[str], str | None] | None = None,
) -> int:
    """Resolve the X11 ``platform_window_id`` for one Kitty window.

    Prefers ``kitty @ ls`` JSON (authoritative). Falls back to
    ``xdotool search --pid`` when remote control fails.

    Args:
        kitty: Path to the kitty binary.
        listen_on: Kitty remote-control listen address.
        window_id: Kitty internal window id (string digits).
        kitty_pid: Outer Kitty process id for xdotool fallback.
        run: Injectable subprocess runner.
        which: Injectable executable lookup.

    Returns:
        Decimal X11 window id, or ``0`` when unknown.
    """
    if kitty and listen_on:
        try:
            result = run(
                [*_kitty_base(kitty, listen_on), "ls"],
                check=False,
                capture_output=True,
                text=True,
                timeout=2,
            )
        except (OSError, subprocess.TimeoutExpired):
            result = None
        if result is not None and getattr(result, "returncode", 1) == 0:
            try:
                payload = json.loads(result.stdout or "[]")
            except json.JSONDecodeError:
                payload = None
            if isinstance(payload, list):
                wanted = str(window_id).strip()
                for os_window in payload:
                    if not isinstance(os_window, dict):
                        continue
                    platform_id = int(os_window.get("platform_window_id") or 0)
                    if not platform_id:
                        continue
                    # Match any tab/window id inside this OS window.
                    for tab in os_window.get("tabs") or []:
                        if not isinstance(tab, dict):
                            continue
                        for win in tab.get("windows") or []:
                            if not isinstance(win, dict):
                                continue
                            if str(win.get("id", "")).strip() == wanted or not wanted:
                                return platform_id
                    # Single-window OS frames: use platform id even if id match
                    # failed (common when only one window exists).
                    if platform_id and not wanted:
                        return platform_id
                # Fallback: first OS window on this listen socket.
                for os_window in payload:
                    if isinstance(os_window, dict):
                        platform_id = int(os_window.get("platform_window_id") or 0)
                        if platform_id:
                            return platform_id

    if kitty_pid:
        executable_lookup = which or shutil.which
        xdotool = executable_lookup("xdotool")
        if xdotool:
            try:
                result = run(
                    [xdotool, "search", "--pid", str(int(kitty_pid))],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=2,
                )
            except (OSError, subprocess.TimeoutExpired):
                return 0
            if getattr(result, "returncode", 1) == 0:
                for line in (result.stdout or "").splitlines():
                    text = line.strip()
                    if text.isdigit():
                        return int(text)
    return 0
