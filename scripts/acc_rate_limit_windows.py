#!/usr/bin/env python3
"""Hide and restore ACC agent terminals whose harness is rate limited.

An agent terminal that hits its plan limit stops working but keeps occupying
the desktop until the window resets. This module gives that state a single
console entry point: ``hide`` minimizes every agent window whose harness is
currently blocked and records the reset each one is waiting for, and ``show``
brings those terminals back and tiles them across the screen. ``hide`` also
leaves a detached ``watch`` process behind, so the windows reappear tiled on
their own once the limit window is over even if nobody presses a key.

Nothing here re-derives usage. The taskbar poller document consumed by
:mod:`rate_limit_timer` is the one source of "this login is blocked and resets
at T", exactly as the terminal banners use it, so a hidden window and its red
banner always agree.

Windows are matched to agents through the process tree rather than titles: an
ACC terminal always has a ``tmux attach -t acc-<kind>-<id>`` descendant, which
names both the session and the harness kind. The Codex account pin
(``ACC_CODEX_INSTANCE``) comes from that session's registry row, so a limit on
one ChatGPT login never hides terminals running on the other.

Components:
  - process_table / discover_agent_windows: map X11 windows to ACC sessions.
  - rate_limited_windows: narrow those windows to blocked harnesses.
  - hide_rate_limited: minimize them and record what was hidden.
  - hidden_state_path / read_hidden_state / write_hidden_state: the ledger of
    what is hidden and when each window's limit resets.
  - restorable_windows: split the ledger into "limit is over" and "still
    waiting" using the poller, not just the recorded deadline.
  - show_hidden / tile_windows: unminimize the terminals and lay them out
    through the shared MonitorWindowHotkeys extension.
  - watch_until_restored: the detached loop that restores on reset.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call
from acc_workspace_placement import call_window_hotkey_method, tile_half_method
from rate_limit_timer import RateLimitTimer, read_status, timer_for_kind
from tracker_sessions import list_sessions, state_dir

LOGGER_NAME = "acc_rate_limit_windows"
logger = get_logger(LOGGER_NAME)

# Restore ledger: which windows this tool minimized, and the reset moment each
# one is waiting for. Kept beside the session registry in the tracker state
# directory so it survives the hotkey process that wrote it.
HIDDEN_STATE_NAME = "rate-limit-hidden.json"

# ACC tmux sessions are always ``acc-<kind>-<hex id>``; the kind segment is the
# harness the terminal runs, which is all :mod:`rate_limit_timer` needs.
TMUX_SESSION_RE = re.compile(r"acc-([a-z0-9_]+)-([0-9a-f]{6,})")

# Window class of every terminal ACC launches. ``xdotool search --class`` takes
# a regular expression, so this also matches ``kitty-acc-agent-<kind>`` and
# ``kitty-agent-<command>``; non-agent kitty windows are dropped later because
# they own no ACC tmux session.
AGENT_WINDOW_CLASS = "kitty"

# Registry key pinning a Codex terminal to one ChatGPT login.
CODEX_INSTANCE_ENV = "ACC_CODEX_INSTANCE"

# Pid file of the detached watcher, so repeated hides never stack watchers.
WATCH_PID_NAME = "rate-limit-watch.pid"

# Half-screen slots restored terminals are laid out over, in assignment order.
# The shared MonitorWindowHotkeys extension exposes half tiles only, so more
# than four restored terminals reuse these slots in the same order.
TILE_CYCLE = ("left", "right", "top", "bottom")

# Seconds the detached watcher waits between reset checks. Deliberately coarse:
# it only has to notice a reset that is minutes away, and a tight loop would
# re-read the poller document for nothing.
DEFAULT_WATCH_INTERVAL = 30.0
WATCH_INTERVAL_ENV = "ACC_RATE_LIMIT_WATCH_INTERVAL"


@dataclass(frozen=True)
class AgentWindow:
    """One on-screen ACC agent terminal.

    Attributes:
        window_id: Decimal X11 window id as reported by ``xdotool search``.
        pid: Process id owning the window.
        tmux_name: ACC tmux session the terminal is attached to.
        kind: ACC agent runtime kind parsed from ``tmux_name``.
        codex_instance: ``ACC_CODEX_INSTANCE`` pin, or "" for other harnesses.
    """

    window_id: str
    pid: int
    tmux_name: str
    kind: str
    codex_instance: str = ""


@dataclass(frozen=True)
class HiddenWindow:
    """One minimized terminal awaiting its rate-limit reset.

    Attributes:
        window_id: Decimal X11 window id that was minimized.
        tmux_name: ACC tmux session the window is attached to.
        kind: ACC agent runtime kind.
        codex_instance: Codex account pin, or "" for other harnesses.
        deadline: Reset moment in epoch seconds; ``0`` when the block is a
            credit exhaustion that no window reset will clear.
        hidden_at: Epoch seconds the window was minimized.
    """

    window_id: str
    tmux_name: str
    kind: str
    codex_instance: str = ""
    deadline: int = 0
    hidden_at: float = 0.0

    def as_payload(self) -> dict[str, Any]:
        """Return the JSON-serializable ledger form of this record."""
        return {
            "window_id": self.window_id,
            "tmux_name": self.tmux_name,
            "kind": self.kind,
            "codex_instance": self.codex_instance,
            "deadline": int(self.deadline),
            "hidden_at": float(self.hidden_at),
        }

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> "HiddenWindow | None":
        """Rebuild one record from the ledger, or None when it is unusable."""
        window_id = str(payload.get("window_id") or "").strip()
        tmux_name = str(payload.get("tmux_name") or "").strip()
        if not window_id or not tmux_name:
            return None
        try:
            deadline = int(float(payload.get("deadline") or 0))
        except (TypeError, ValueError):
            deadline = 0
        try:
            hidden_at = float(payload.get("hidden_at") or 0.0)
        except (TypeError, ValueError):
            hidden_at = 0.0
        return cls(
            window_id=window_id,
            tmux_name=tmux_name,
            kind=str(payload.get("kind") or "").strip().lower(),
            codex_instance=str(payload.get("codex_instance") or "").strip(),
            deadline=deadline,
            hidden_at=hidden_at,
        )


def hidden_state_path(root: Path | None = None) -> Path:
    """Return the restore ledger path.

    Args:
        root: Optional tracker state directory override (tests).

    Returns:
        Path to the JSON document listing currently hidden agent windows.
    """
    return (root or state_dir()) / HIDDEN_STATE_NAME


def read_hidden_state(root: Path | None = None) -> list[HiddenWindow]:
    """Return the windows this tool has hidden and not yet restored.

    A missing or corrupt ledger is treated as "nothing hidden" so a damaged
    file can never block the hotkey; the parse failure is logged instead.

    Args:
        root: Optional tracker state directory override (tests).

    Returns:
        Ledger records in the order they were written.
    """
    path = hidden_state_path(root)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError as exc:
        logger.warning("hidden window ledger unreadable path=%s: %s", path, exc)
        return []
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        logger.warning("hidden window ledger corrupt path=%s: %s", path, exc)
        return []
    rows = document.get("hidden") if isinstance(document, Mapping) else None
    records: list[HiddenWindow] = []
    for row in rows or ():
        if not isinstance(row, Mapping):
            continue
        record = HiddenWindow.from_payload(row)
        if record is not None:
            records.append(record)
    return records


@log_call(logger)
def write_hidden_state(
    records: Sequence[HiddenWindow], root: Path | None = None
) -> Path:
    """Replace the restore ledger with ``records``.

    The document is written to a sibling temporary file and renamed so a
    concurrent reader never observes a half-written ledger.

    Args:
        records: Windows currently hidden by this tool.
        root: Optional tracker state directory override (tests).

    Returns:
        The ledger path that was written.
    """
    path = hidden_state_path(root)
    payload = {"hidden": [record.as_payload() for record in records]}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
    logger.info("hidden window ledger updated path=%s count=%d", path, len(records))
    return path


def process_table(proc_root: Path | None = None) -> dict[int, tuple[int, str]]:
    """Return ``pid -> (ppid, command line)`` for every readable process.

    Read once per invocation so mapping many windows to their tmux sessions
    costs one ``/proc`` sweep instead of a subprocess per window.

    Args:
        proc_root: Optional ``/proc`` override (tests).

    Returns:
        Mapping of process id to its parent id and space-joined command line.
        Processes that exited mid-sweep are simply absent.
    """
    root = proc_root or Path("/proc")
    table: dict[int, tuple[int, str]] = {}
    try:
        entries = list(root.iterdir())
    except OSError as exc:
        logger.warning("process table unreadable root=%s: %s", root, exc)
        return table
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            status = (entry / "status").read_text(encoding="utf-8", errors="replace")
            cmdline = (entry / "cmdline").read_bytes()
        except (OSError, ValueError):
            continue
        ppid = 0
        for line in status.splitlines():
            if line.startswith("PPid:"):
                try:
                    ppid = int(line.split(":", 1)[1].strip())
                except ValueError:
                    ppid = 0
                break
        command = cmdline.replace(b"\0", b" ").decode("utf-8", "replace").strip()
        table[int(entry.name)] = (ppid, command)
    return table


def _children_by_parent(table: Mapping[int, tuple[int, str]]) -> dict[int, list[int]]:
    """Return ``ppid -> child pids`` for one process table snapshot."""
    children: dict[int, list[int]] = {}
    for pid, (ppid, _command) in table.items():
        children.setdefault(ppid, []).append(pid)
    return children


def tmux_session_for_pid(
    pid: int,
    *,
    table: Mapping[int, tuple[int, str]],
    children: Mapping[int, list[int]] | None = None,
) -> str:
    """Return the ACC tmux session a window's process tree is attached to.

    Args:
        pid: Process id owning the X11 window.
        table: Process table from :func:`process_table`.
        children: Optional precomputed parent → children index.

    Returns:
        The ``acc-<kind>-<id>`` session name, or "" when this tree runs no ACC
        agent (an ordinary terminal window).
    """
    index = children if children is not None else _children_by_parent(table)
    seen: set[int] = set()
    pending = [pid]
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        entry = table.get(current)
        if entry is not None:
            command = entry[1]
            # Require a real tmux client: prompt text quoted into a launcher
            # command line must never be mistaken for a session attachment.
            if "tmux" in command:
                match = TMUX_SESSION_RE.search(command)
                if match is not None:
                    return match.group(0)
        pending.extend(index.get(current, ()))
    return ""


def _codex_instances_by_session(rows: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """Return ``tmux session -> ACC_CODEX_INSTANCE`` for registry rows."""
    pins: dict[str, str] = {}
    for row in rows or ():
        if not isinstance(row, Mapping):
            continue
        tmux_name = str(row.get("tmux_name") or "").strip()
        if not tmux_name or tmux_name in pins:
            continue
        launch_env = row.get("launch_env")
        if not isinstance(launch_env, Mapping):
            continue
        pin = str(launch_env.get(CODEX_INSTANCE_ENV) or "").strip()
        if pin:
            pins[tmux_name] = pin
    return pins


def _window_ids(
    *,
    xdotool: str,
    run: Callable[..., subprocess.CompletedProcess[str]],
) -> list[str]:
    """Return every agent-class X11 window id, minimized ones included.

    ``--onlyvisible`` is deliberately omitted: the restore side must find the
    windows this tool minimized, and they are no longer visible.
    """
    try:
        result = run(
            [xdotool, "search", "--class", AGENT_WINDOW_CLASS],
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("agent window search failed: %s", exc)
        return []
    if result.returncode != 0:
        # xdotool exits non-zero when nothing matched, which is not an error.
        return []
    return [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]


def _window_pid(
    window_id: str,
    *,
    xdotool: str,
    run: Callable[..., subprocess.CompletedProcess[str]],
) -> int:
    """Return the process id owning one X11 window, or ``0`` when unknown."""
    try:
        result = run(
            [xdotool, "getwindowpid", window_id],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("window pid lookup failed window=%s: %s", window_id, exc)
        return 0
    if result.returncode != 0:
        return 0
    try:
        return int((result.stdout or "").strip())
    except ValueError:
        return 0


@log_call(logger)
def discover_agent_windows(
    *,
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    table: Mapping[int, tuple[int, str]] | None = None,
    registry_rows: Iterable[Mapping[str, Any]] | None = None,
) -> list[AgentWindow]:
    """Return the ACC agent terminals currently on this X11 display.

    Args:
        which: Injectable executable lookup.
        run: Injectable subprocess runner.
        table: Optional process table override (tests).
        registry_rows: Optional session registry rows override (tests).

    Returns:
        One :class:`AgentWindow` per window that owns an ACC tmux session,
        ordered as ``xdotool`` reported them. Empty when ``xdotool`` is
        unavailable, which is logged rather than raised: the hotkey must not
        crash on a machine without it.
    """
    xdotool = which("xdotool")
    if not xdotool:
        logger.warning("xdotool unavailable; cannot enumerate agent windows")
        return []
    snapshot = table if table is not None else process_table()
    children = _children_by_parent(snapshot)
    rows = registry_rows if registry_rows is not None else list_sessions()
    pins = _codex_instances_by_session(rows)
    windows: list[AgentWindow] = []
    seen_sessions: set[str] = set()
    for window_id in _window_ids(xdotool=xdotool, run=run):
        pid = _window_pid(window_id, xdotool=xdotool, run=run)
        if not pid:
            continue
        tmux_name = tmux_session_for_pid(pid, table=snapshot, children=children)
        if not tmux_name or tmux_name in seen_sessions:
            # One tmux session is attached from exactly one terminal window;
            # a duplicate means xdotool reported a child frame of the same
            # window, which must not be hidden twice.
            continue
        match = TMUX_SESSION_RE.fullmatch(tmux_name)
        kind = match.group(1) if match else ""
        seen_sessions.add(tmux_name)
        windows.append(
            AgentWindow(
                window_id=window_id,
                pid=pid,
                tmux_name=tmux_name,
                kind=kind,
                codex_instance=pins.get(tmux_name, ""),
            )
        )
    logger.info("discovered agent windows count=%d", len(windows))
    return windows


def rate_limited_windows(
    windows: Sequence[AgentWindow],
    *,
    status: Mapping[str, Any] | None = None,
    now: float | None = None,
) -> list[tuple[AgentWindow, RateLimitTimer]]:
    """Pair each blocked agent window with the limit that stopped it.

    Args:
        windows: Candidate terminals from :func:`discover_agent_windows`.
        status: Optional pre-read poller document (tests / one read per call).
        now: Optional epoch seconds override.

    Returns:
        ``(window, timer)`` for every terminal whose harness is out of budget.
        Terminals with budget left, and kinds with no rate-limit surface, are
        absent.
    """
    document = status if status is not None else read_status()
    if not document:
        return []
    moment = time.time() if now is None else float(now)
    # One poller lookup per account, not per window: several terminals commonly
    # share a login.
    by_account: dict[tuple[str, str], RateLimitTimer | None] = {}
    blocked: list[tuple[AgentWindow, RateLimitTimer]] = []
    for window in windows:
        key = (window.kind, window.codex_instance)
        if key not in by_account:
            by_account[key] = timer_for_kind(
                window.kind,
                instance=window.codex_instance,
                status=document,
                now=moment,
            )
        timer = by_account[key]
        if timer is not None and timer.exhausted:
            blocked.append((window, timer))
    return blocked


def _minimize_window(
    window_id: str,
    *,
    xdotool: str,
    run: Callable[..., subprocess.CompletedProcess[str]],
) -> bool:
    """Minimize one X11 window, returning whether ``xdotool`` accepted it."""
    try:
        result = run(
            [xdotool, "windowminimize", window_id],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("window minimize failed window=%s: %s", window_id, exc)
        return False
    if result.returncode != 0:
        logger.warning(
            "window minimize rejected window=%s status=%s",
            window_id,
            result.returncode,
        )
        return False
    return True


@log_call(logger)
def hide_rate_limited(
    *,
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    status: Mapping[str, Any] | None = None,
    now: float | None = None,
    root: Path | None = None,
    windows: Sequence[AgentWindow] | None = None,
) -> list[HiddenWindow]:
    """Minimize every rate-limited agent terminal and record the restore ledger.

    Already-hidden windows stay in the ledger with their original deadline, so
    pressing the hotkey twice never loses a pending restore. Windows that have
    since closed are dropped.

    Args:
        which: Injectable executable lookup.
        run: Injectable subprocess runner.
        status: Optional pre-read poller document (tests).
        now: Optional epoch seconds override.
        root: Optional tracker state directory override (tests).
        windows: Optional pre-discovered terminals (tests).

    Returns:
        The full ledger after this call: newly hidden windows plus the ones
        still waiting from an earlier press.
    """
    moment = time.time() if now is None else float(now)
    candidates = (
        list(windows)
        if windows is not None
        else discover_agent_windows(which=which, run=run)
    )
    blocked = rate_limited_windows(candidates, status=status, now=moment)
    if not blocked:
        logger.info("no rate-limited agent windows to hide")
        return read_hidden_state(root)
    xdotool = which("xdotool")
    if not xdotool:
        logger.warning("xdotool unavailable; cannot hide rate-limited windows")
        return read_hidden_state(root)
    existing = {record.tmux_name: record for record in read_hidden_state(root)}
    live_sessions = {window.tmux_name for window in candidates}
    ledger: dict[str, HiddenWindow] = {
        name: record for name, record in existing.items() if name in live_sessions
    }
    for window, timer in blocked:
        if window.tmux_name in ledger:
            continue
        if not _minimize_window(window.window_id, xdotool=xdotool, run=run):
            continue
        ledger[window.tmux_name] = HiddenWindow(
            window_id=window.window_id,
            tmux_name=window.tmux_name,
            kind=window.kind,
            codex_instance=window.codex_instance,
            deadline=int(timer.deadline),
            hidden_at=moment,
        )
        logger.info(
            "hid rate-limited terminal session=%s kind=%s window=%s deadline=%d",
            window.tmux_name,
            window.kind,
            window.window_id,
            int(timer.deadline),
        )
    records = list(ledger.values())
    write_hidden_state(records, root)
    return records


@log_call(logger)
def restorable_windows(
    records: Sequence[HiddenWindow],
    *,
    status: Mapping[str, Any] | None = None,
    now: float | None = None,
) -> tuple[list[HiddenWindow], list[HiddenWindow]]:
    """Split the ledger into windows whose limit is over and ones still waiting.

    The recorded deadline alone is not trusted: a harness can regain budget
    early, and a poller can extend the reset while the window is hidden. So the
    live poller document decides, and the recorded deadline only acts as a
    backstop that releases a window when the poller has gone stale.

    Args:
        records: Ledger entries to classify.
        status: Optional pre-read poller document (tests).
        now: Optional epoch seconds override (tests).

    Returns:
        ``(ready, waiting)`` ledger entries, preserving the ledger order.
    """
    moment = time.time() if now is None else float(now)
    document = read_status() if status is None else status
    ready: list[HiddenWindow] = []
    waiting: list[HiddenWindow] = []
    # One poller lookup per account, matching :func:`rate_limited_windows`.
    by_account: dict[tuple[str, str], RateLimitTimer | None] = {}
    for record in records:
        key = (record.kind, record.codex_instance)
        if key not in by_account:
            by_account[key] = (
                timer_for_kind(
                    record.kind,
                    instance=record.codex_instance,
                    status=document,
                    now=moment,
                )
                if document
                else None
            )
        timer = by_account[key]
        if timer is None or not timer.exhausted:
            # No live block for this harness: the limit window is over.
            ready.append(record)
            continue
        live_deadline = float(timer.deadline or 0.0)
        if live_deadline and moment >= live_deadline:
            # The poller still reports a block but its own reset has passed;
            # release the window rather than stranding it behind a stale read.
            ready.append(record)
            continue
        waiting.append(record)
    logger.info(
        "rate-limited restore check ready=%s waiting=%s",
        len(ready),
        len(waiting),
    )
    return ready, waiting


def _restore_window(
    window_id: str,
    *,
    xdotool: str,
    run: Callable[..., subprocess.CompletedProcess[str]],
) -> bool:
    """Unminimize one window and give it focus.

    ``windowmap`` deiconifies the window and ``windowactivate --sync`` waits
    until the Shell has actually raised it, so the tile hotkey that follows
    acts on a mapped window instead of an icon.

    Args:
        window_id: X11 window id to restore.
        xdotool: Resolved ``xdotool`` executable path.
        run: Injectable subprocess runner.

    Returns:
        ``True`` when the window was restored.
    """
    try:
        run([xdotool, "windowmap", window_id], check=False, capture_output=True, text=True)
        result = run(
            [xdotool, "windowactivate", "--sync", window_id],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("window restore failed window=%s error=%s", window_id, exc)
        return False
    if result.returncode != 0:
        logger.warning(
            "window restore rejected window=%s status=%s",
            window_id,
            result.returncode,
        )
        return False
    return True


@log_call(logger)
def tile_windows(
    window_ids: Sequence[str],
    *,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> int:
    """Lay restored terminals out over the half-screen tile slots.

    Routes through the same MonitorWindowHotkeys extension call ACC's launcher
    placement uses, so a restored terminal tiles exactly like a freshly placed
    one. Windows are assigned :data:`TILE_CYCLE` slots in order.

    Args:
        window_ids: Restored window ids, in the order they should be tiled.
        which: Injectable executable lookup.
        run: Injectable subprocess runner.

    Returns:
        The number of windows that accepted a tile request.
    """
    if not window_ids:
        return 0
    executable_lookup = which or shutil.which
    xdotool = executable_lookup("xdotool")
    gdbus = executable_lookup("gdbus")
    if not xdotool or not gdbus:
        logger.warning(
            "window tiling unavailable xdotool=%s gdbus=%s",
            bool(xdotool),
            bool(gdbus),
        )
        return 0
    tiled = 0
    for index, window_id in enumerate(window_ids):
        method = tile_half_method(TILE_CYCLE[index % len(TILE_CYCLE)])
        if not method:
            continue
        if call_window_hotkey_method(
            window_id, method, xdotool=xdotool, gdbus=gdbus, run=run
        ):
            tiled += 1
    logger.info("restored windows tiled tiled=%s of=%s", tiled, len(window_ids))
    return tiled


@log_call(logger)
def show_hidden(
    *,
    when_ready: bool = False,
    root: Path | None = None,
    status: Mapping[str, Any] | None = None,
    now: float | None = None,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> list[HiddenWindow]:
    """Bring hidden agent terminals back and tile them.

    Restored entries leave the ledger even when their window has since been
    closed, so a dead window is never retried forever. Entries that stay hidden
    keep their recorded reset.

    Args:
        when_ready: Restore only windows whose limit is over (the watcher's
            mode). ``False`` restores everything the ledger holds, which is
            what a human pressing the hotkey asks for.
        root: Optional tracker state directory override.
        status: Optional pre-read poller document (tests).
        now: Optional epoch seconds override (tests).
        which: Injectable executable lookup.
        run: Injectable subprocess runner.

    Returns:
        The ledger entries that were taken out of hiding.
    """
    records = read_hidden_state(root)
    if not records:
        return []
    if when_ready:
        selected, remaining = restorable_windows(records, status=status, now=now)
    else:
        selected, remaining = list(records), []
    if not selected:
        return []
    executable_lookup = which or shutil.which
    xdotool = executable_lookup("xdotool")
    restored: list[str] = []
    if xdotool:
        for record in selected:
            if _restore_window(record.window_id, xdotool=xdotool, run=run):
                restored.append(record.window_id)
    else:
        logger.warning("window restore unavailable xdotool=%s", bool(xdotool))
    tile_windows(restored, which=which, run=run)
    write_hidden_state(remaining, root)
    logger.info(
        "rate-limited windows restored restored=%s selected=%s still_hidden=%s",
        len(restored),
        len(selected),
        len(remaining),
    )
    return selected


def watch_interval() -> float:
    """Return the watcher poll interval, honoring its environment override."""
    raw = os.environ.get(WATCH_INTERVAL_ENV, "").strip()
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_WATCH_INTERVAL
    return value if value > 0 else DEFAULT_WATCH_INTERVAL


@log_call(logger)
def watch_until_restored(
    *,
    root: Path | None = None,
    interval: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    max_rounds: int | None = None,
) -> int:
    """Restore hidden terminals as their limits expire, then exit.

    Runs detached after a ``hide`` so the windows come back tiled on their own
    when the reset lands. The loop ends as soon as the ledger is empty, which
    also means a manual ``show`` retires the watcher.

    Args:
        root: Optional tracker state directory override.
        interval: Seconds between checks (defaults to :func:`watch_interval`).
        sleep: Injectable sleep (tests).
        which: Injectable executable lookup.
        run: Injectable subprocess runner.
        max_rounds: Optional round cap (tests); ``None`` waits indefinitely.

    Returns:
        The number of windows the watcher restored.
    """
    wait = watch_interval() if interval is None else interval
    restored = 0
    rounds = 0
    while max_rounds is None or rounds < max_rounds:
        rounds += 1
        if not read_hidden_state(root):
            break
        released = show_hidden(when_ready=True, root=root, which=which, run=run)
        restored += len(released)
        if not read_hidden_state(root):
            break
        sleep(wait)
    logger.info("rate-limit watcher finished restored=%s rounds=%s", restored, rounds)
    return restored


def watch_pid_path(root: Path | None = None) -> Path:
    """Return the pid file guarding against duplicate detached watchers."""
    return (root or state_dir()) / WATCH_PID_NAME


def watcher_running(root: Path | None = None) -> bool:
    """Report whether a detached watcher recorded in the pid file is alive."""
    path = watch_pid_path(root)
    try:
        pid = int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    try:
        os.kill(pid, 0)
    except (OSError, ProcessLookupError):
        return False
    return True


@log_call(logger)
def spawn_watcher(
    *,
    root: Path | None = None,
    popen: Callable[..., Any] = subprocess.Popen,
) -> bool:
    """Start the detached watcher unless one is already running.

    Args:
        root: Optional tracker state directory override.
        popen: Injectable process spawner (tests).

    Returns:
        ``True`` when a new watcher was started.
    """
    if watcher_running(root):
        logger.info("rate-limit watcher already running")
        return False
    command = [sys.executable, str(Path(__file__).resolve())]
    if root is not None:
        command += ["--state-root", str(root)]
    command.append("watch")
    try:
        child = popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("rate-limit watcher spawn failed error=%s", exc)
        return False
    path = watch_pid_path(root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{child.pid}\n", encoding="utf-8")
    except OSError as exc:
        logger.warning("rate-limit watcher pid file unwritable error=%s", exc)
    logger.info("rate-limit watcher started pid=%s", child.pid)
    return True


def _command_hide(args: argparse.Namespace) -> int:
    """Run the ``hide`` subcommand and report how many terminals were hidden."""
    before = {record.tmux_name for record in read_hidden_state(args.state_root)}
    records = hide_rate_limited(root=args.state_root)
    added = [record for record in records if record.tmux_name not in before]
    if records:
        spawn_watcher(root=args.state_root)
    print(f"hidden={len(added)}")
    print(f"waiting={len(records)}")
    return 0


def _command_show(args: argparse.Namespace) -> int:
    """Run the ``show`` subcommand and report how many terminals came back."""
    restored = show_hidden(when_ready=args.when_ready, root=args.state_root)
    remaining = read_hidden_state(args.state_root)
    print(f"restored={len(restored)}")
    print(f"waiting={len(remaining)}")
    return 0


def _command_watch(args: argparse.Namespace) -> int:
    """Run the ``watch`` subcommand until every hidden terminal is restored."""
    restored = watch_until_restored(root=args.state_root)
    print(f"restored={restored}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Return the console argument parser for this module."""
    parser = argparse.ArgumentParser(
        prog="acc-rate-limit-windows",
        description=(
            "Hide ACC agent terminals whose harness is rate limited and bring "
            "them back tiled when the limit window is over."
        ),
    )
    parser.add_argument(
        "--state-root",
        type=Path,
        default=None,
        help="Tracker state directory override (defaults to the ACC state dir).",
    )
    sub = parser.add_subparsers(dest="command")
    hide = sub.add_parser("hide", help="Minimize every rate-limited agent terminal.")
    hide.set_defaults(handler=_command_hide)
    show = sub.add_parser(
        "show", help="Restore hidden agent terminals and tile them."
    )
    show.add_argument(
        "--when-ready",
        action="store_true",
        help="Restore only terminals whose rate limit window is already over.",
    )
    show.set_defaults(handler=_command_show)
    watch = sub.add_parser(
        "watch", help="Restore hidden terminals as their rate limits expire."
    )
    watch.set_defaults(handler=_command_watch)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point.

    Args:
        argv: Optional argument vector override (tests).

    Returns:
        Process exit status.
    """
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return 2
    return handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
