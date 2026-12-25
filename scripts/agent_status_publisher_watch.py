"""agent_status_publisher.py - question watch between two status passes."""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
import time
import uuid
from typing import Any

from pane_ghost_text import plain_text_without_suggestion

# Pause between pane checks while the publisher rests.
QUESTION_CHECK_SECONDS = 0.15
# Longest wait for one tmux read of all panes.
PANE_READ_TIMEOUT_SECONDS = 2.0


def capture_visible_panes(names: list[str], history: dict[str, int] | None = None) -> dict[str, str]:
    """Read the screens of several terminals with one tmux command.

    Parameters: names - live tmux session names; history - scrollback lines to add, by name.
    Returns: plain pane text by name; terminals that could not be read are absent.
    """
    print(f"names={names} history={history}", file=sys.stderr)
    panes: dict[str, str] = {}
    if names and shutil.which("tmux"):
        marker = f"@@{uuid.uuid4().hex}@@"
        command = ["tmux"]
        for index, name in enumerate(names):
            command += [";"] if index else []
            command += ["display-message", "-p", "-t", name, marker + name, ";"]
            command += ["capture-pane", "-e", "-p", "-t", name]
            if (history or {}).get(name):
                command += ["-S", str(-history[name])]
        try:
            # A closed terminal ends the command early; keep the panes before it.
            output = subprocess.run(
                command, check=False, capture_output=True, text=True, errors="replace",
                timeout=PANE_READ_TIMEOUT_SECONDS,
            ).stdout
        except (OSError, subprocess.TimeoutExpired) as exc:
            logger.warning("question watch could not read panes: %s", type(exc).__name__)
            output = ""
        for block in output.split(marker)[1:]:
            name, _, styled = block.partition("\n")
            panes[name] = plain_text_without_suggestion(styled)
    print(f"<{len(panes)} panes redacted>", file=sys.stderr)
    return panes


def question_changed(entries: list[dict[str, Any]], seen: dict[str, bool]) -> bool:
    """Check whether a terminal question opened or closed since the last check.

    Parameters: entries - published status rows; seen - last answer by terminal, updated here.
    Returns: whether a known terminal changed.
    """
    print(f"entries=<{len(entries)} rows> seen={seen}", file=sys.stderr)
    kinds = {str(entry.get("tmux_name") or ""): str(entry.get("kind") or "") for entry in entries}
    kinds.pop("", None)
    for name in set(seen) - set(kinds):
        del seen[name]
    changed = False
    for name, text in capture_visible_panes(list(kinds)).items():
        if name not in kinds:
            continue
        waiting = pane_awaits_answer(kinds[name], text, seen.get(name, False))
        changed = changed or seen.get(name, waiting) != waiting
        seen[name] = waiting
    print(changed, file=sys.stderr)
    return changed


def rest_until_question_change(
    stop: threading.Event, seconds: float, entries: list[dict[str, Any]], seen: dict[str, bool],
) -> bool:
    """Rest between passes, but end early when a question opens or closes.

    Parameters: stop - monitor shutdown event; seconds - longest rest;
        entries - published status rows; seen - last answer by terminal, kept between rests.
    Returns: whether a question change ended the rest.
    """
    print(f"stop={stop} seconds={seconds} entries=<{len(entries)} rows> seen={seen}", file=sys.stderr)
    deadline = time.perf_counter() + seconds
    changed = False
    while not stop.is_set():
        changed = question_changed(entries, seen)
        remaining = deadline - time.perf_counter()
        if changed or remaining <= 0:
            break
        stop.wait(min(QUESTION_CHECK_SECONDS, remaining))
        if time.perf_counter() >= deadline:
            break
    print(changed, file=sys.stderr)
    return changed


def watch_taskbar_questions(stop: threading.Event) -> None:
    """Check visible question tiles independently of slow lifecycle scans.
    Parameters: stop - monitor shutdown signal.
    Returns: None.
    """
    print(f"stop={stop}", file=sys.stderr)
    from acc_model_status_bar import (
        payload_path, publish_question_updates, read_model_status_payload, taskbar_question,
    )

    target = payload_path(default_state_dir())
    revision = None
    while not stop.is_set():
        try:
            current = target.stat().st_mtime_ns
            if current != revision:
                payload = read_model_status_payload(target)
                rows = [
                    row for provider in payload["providers"] for row in provider["agents"]
                    if row.get("tmux_name") and row.get("kind") not in {"opencode", "antigravity"}
                    and taskbar_question(row)
                ]
                revision = current
            if rows:
                seen = {row["tmux_name"]: True for row in rows}
                if question_changed(rows, seen) and not stop.is_set():
                    observed = datetime.now(timezone.utc).isoformat()
                    publish_question_updates(target, {
                        (row["session_id"], row["tmux_name"]): observed
                        for row in rows if not seen[row["tmux_name"]]
                    })
        except FileNotFoundError:
            revision = None
        except (OSError, KeyError, TypeError, ValueError) as exc:
            print(f"question watch unavailable: {type(exc).__name__}", file=sys.stderr)
        stop.wait(0.04)
    print(None, file=sys.stderr)
