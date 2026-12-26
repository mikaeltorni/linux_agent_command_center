#!/usr/bin/env python3
"""Give Python callers the native terminal outlines of `src/outline/`.

The program `acc-outline-helper` draws borders, labels and workflow panels on X11.
The native library decides colors, finds Kitty windows and sends only changes.
"""
from __future__ import annotations

import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import acc_native
from acc_logging_utils import get_logger

logger = get_logger("kitty_outline")
PROGRAM = "acc-outline-helper"
DEFAULT_KITTY_LISTEN_ON = "unix:@agent-command-center-kitty"
KBW_IN_PROGRESS_NOTE_ID_ENV = "KBW_IN_PROGRESS_NOTE_ID"


@dataclass(frozen=True)
class OutlineNoteInput:
    """Terminal with the color of its project."""

    note_id: str
    project_color: tuple[int, int, int] | None = None


@dataclass(frozen=True)
class KittyOutlineTarget:
    """Kitty window that shows a terminal; an unknown X11 window is 0."""

    note_id: str
    listen_on: str
    window_id: str
    platform_window_id: int = 0
    kitty_pid: int = 0


def outline_notes_from_status_entries(entries: Iterable[Any]) -> list[OutlineNoteInput]:
    """Read terminals and project colors from status rows.

    Parameters: entries - published status rows; anything but a mapping is skipped.
    Returns: one note per row that names a terminal.
    """
    print("entries=<rows>", file=sys.stderr)
    result = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        name = str(entry.get("note_id") or "").strip() or str(entry.get("tmux_name") or "").strip()
        color = entry.get("project_color")
        usable = isinstance(color, (tuple, list)) and len(color) == 3 and all(isinstance(part, int) for part in color)
        if name:
            result.append(OutlineNoteInput(name, tuple(color) if usable else None))
    print(f"notes={len(result)}", file=sys.stderr)
    return result


def resolve_kitty_targets_for_tmux(note_tmux: Mapping[str, str]) -> list[KittyOutlineTarget]:
    """Find the Kitty windows that show tmux sessions.

    Parameters: note_tmux - tmux session by terminal.
    Returns: one target per window.
    """
    print(f"terminals={len(note_tmux)}", file=sys.stderr)
    rows = acc_native.call(logger, "outline_targets", sessions=dict(note_tmux))
    result = [KittyOutlineTarget(**row) for row in rows]
    print(f"targets={len(result)}", file=sys.stderr)
    return result


def _program() -> str:
    """Find the outline program beside the installed scripts or in the build folder.

    Parameters: none.
    Returns: its path, or its name when it is not built.
    """
    print("parameters=none", file=sys.stderr)
    folder = Path(__file__).resolve().parent
    paths = [folder / PROGRAM, folder.parent / "target/release" / PROGRAM]
    result = next((str(path) for path in paths if path.is_file()), PROGRAM)
    print(result, file=sys.stderr)
    return result


def _clock(age: Any) -> dict[str, Any]:
    """Describe a work clock.

    Parameters: age - ActivityAgeBanner.
    Returns: fields for the native library.
    """
    print("age=<clock>", file=sys.stderr)
    modes = (("pause", "paused"), ("run", "running"), ("wait", "waiting_reset"))
    result = {
        "rgb": age.rgb, "since": age.since,
        "mode": next((mode for mode, field in modes if getattr(age, field, False)), "ago"),
        "behind": getattr(age, "behind", 0) or 0, "unpushed": getattr(age, "unpushed", 0) or 0,
        "estimate": getattr(age, "estimate_label", "") or "",
        "launch": getattr(age, "antigravity_token", "") or "", "native_start": getattr(age, "native_start", 0) or 0,
    }
    print(result["mode"], file=sys.stderr)
    return result


def _timer(banner: Any) -> dict[str, Any]:
    """Describe an account banner.

    Parameters: banner - TerminalBanner.
    Returns: fields for the native library.
    """
    print("banner=<banner>", file=sys.stderr)
    result = {
        "prefix": banner.prefix, "deadline": banner.deadline or 0, "rgb": banner.rgb,
        "preferred": bool(getattr(banner, "preferred", False)), "fallback": getattr(banner, "fallback", "") or "",
        "limited": bool(getattr(banner, "limited", False)),
    }
    print(result["prefix"], file=sys.stderr)
    return result


class KittyOutlineSync:
    """Shows the outlines of this process; the native library keeps what is drawn."""

    def sync(
        self, *, notes: Sequence[OutlineNoteInput], phases: Mapping[str, str], note_tmux: Mapping[str, str] | None = None,
        targets: Sequence[KittyOutlineTarget] | None = None, rate_limit_timers: Mapping[str, Any] | None = None,
        activity_ages: Mapping[str, Any] | None = None, note_tags: Mapping[str, Any] | None = None,
        workflow_projects: Mapping[str, str] | None = None, completion_ids: Mapping[str, str] | None = None,
        drafts: Mapping[str, bool] | None = None,
    ) -> dict[str, str]:
        """Show the current state of all terminals.

        Parameters: notes - terminals with project colors; phases - phase by terminal, others are removed;
            note_tmux - tmux session by terminal; targets - Kitty windows, looked up when None;
            rate_limit_timers - account banners; activity_ages - work clocks; note_tags - skill tags;
            workflow_projects - plan files; completion_ids - time of the finished turn; drafts - the user types.
        Returns: the phases that were sent.
        """
        print(f"notes={len(notes)} phases={dict(phases)}", file=sys.stderr)
        colors = {note.note_id: note.project_color for note in notes}
        timers, ages, tags = rate_limit_timers or {}, activity_ages or {}, note_tags or {}
        agents = {
            note: {
                "tmux": (note_tmux or {}).get(note, ""), "phase": phase or "", "project_color": colors.get(note),
                "timer": _timer(timers[note]) if timers.get(note) else None,
                "clock": _clock(ages[note]) if ages.get(note) else None,
                "tags": list(tags[note].names) if tags.get(note) else [],
                "plan": str((workflow_projects or {}).get(note) or ""), "completion": (completion_ids or {}).get(note, ""),
                "draft": bool((drafts or {}).get(note)),
            }
            for note, phase in phases.items()
        }
        rows = None if targets is None else [asdict(target) for target in targets]
        acc_native.call(logger, "outline_sync", agents=agents, targets=rows, program=_program())
        result = dict(phases)
        print(f"sent={len(result)}", file=sys.stderr)
        return result

    def close(self) -> None:
        """Remove all outlines.

        Parameters: self - outlines.
        Returns: None.
        """
        print("self=<outlines>", file=sys.stderr)
        acc_native.call(logger, "outline_close")
        print(None, file=sys.stderr)
