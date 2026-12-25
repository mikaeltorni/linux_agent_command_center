"""agent_status_publisher.py - live question watch independent of status passes."""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from pane_ghost_text import plain_text_without_suggestion

# Pause between batched question checks.
QUESTION_CHECK_SECONDS = 0.04
# Longest wait for one tmux read of all panes.
PANE_READ_TIMEOUT_SECONDS = 2.0


def capture_visible_panes(names: list[str], history: dict[str, int] | None = None) -> dict[str, str]:
    """Read the screens of several terminals with one tmux command.

    Parameters: names - live tmux session names; history - scrollback lines by name for
        styled lifecycle reads, or None for a plain question-only capture.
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
            command += ["capture-pane", "-p", "-t", name]
            if history is not None:
                command.append("-e")
                if history.get(name):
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
            panes[name] = styled if history is None else plain_text_without_suggestion(styled)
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


def watch_taskbar_questions(stop: threading.Event, wake: threading.Event) -> None:
    """Update picker visibility independently and wake lifecycle work for clocks and speech.
    Parameters: stop - monitor shutdown signal; wake - end the lifecycle worker's rest.
    Returns: None.
    """
    print(f"stop={stop} wake={wake}", file=sys.stderr)
    from acc_model_status_bar import (
        payload_path, publish_question_updates, read_model_status_payload, taskbar_question,
    )

    target = payload_path(default_state_dir())
    revision = None
    seen: dict[str, bool] = {}
    while not stop.is_set():
        try:
            current = target.stat().st_mtime_ns
            if current != revision:
                payload = read_model_status_payload(target)
                rows = [row for provider in payload["providers"] for row in provider["agents"]
                        if row.get("tmux_name")]
                # These providers can also wait on requests outside the visible pane.
                # Wake their lifecycle checks without overriding the native decision.
                displayed = {
                    row["tmux_name"]: taskbar_question(row) for row in rows
                    if row.get("kind") not in {"opencode", "antigravity"}
                }
                seen.update(displayed)
                revision = current
            if not rest_until_question_change(stop, QUESTION_CHECK_SECONDS, rows, seen):
                continue
            if not stop.is_set():
                observed = datetime.now(timezone.utc).isoformat()
                updates = {
                    (row["session_id"], name): (seen[name], observed)
                    for row in rows if (name := row["tmux_name"]) in displayed and seen[name] != displayed[name]
                }
                if updates:
                    publish_question_updates(target, updates)
                wake.set()
        except FileNotFoundError:
            revision = None
            stop.wait(QUESTION_CHECK_SECONDS)
        except (OSError, KeyError, TypeError, ValueError) as exc:
            print(f"question watch unavailable: {type(exc).__name__}", file=sys.stderr)
            revision = None
            stop.wait(QUESTION_CHECK_SECONDS)
    print(None, file=sys.stderr)
