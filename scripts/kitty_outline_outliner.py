"""Focused sibling module of kitty_outline.py (kitty_outline_outliner).
"""
from __future__ import annotations
import sys

import subprocess
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, TextIO




class KittyOutlineSync:
    """Stateful continuous outline sync for the agent-monitor poll path.

    Holds the last successful fingerprint map so each poll only applies
    changes. All I/O stays on the caller thread (monitor daemon). Visible
    edge frames are drawn by :class:`OutlineFrameController` (system GTK);
    kitty border colors remain a secondary remote-control hint.

    Args:
        run: Injectable subprocess runner.
        which: Injectable executable lookup.
        listen_on: Kitty remote-control listen address.
        logger: Centralized project logger.
        read_notes: Optional callback returning current
            :class:`OutlineNoteInput` rows (In Progress + project colors).
        frame_controller: Optional prebuilt frame controller (tests).
    """

    def __init__(
        self,
        *,
        run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
        which: Callable[[str], str | None] | None = None,
        listen_on: str | None = DEFAULT_KITTY_LISTEN_ON,
        logger: Any = None,
        read_notes: Callable[[], Sequence[OutlineNoteInput]] | None = None,
        environ_for: Callable[[int], dict[str, str]] | None = None,
        frame_controller: OutlineFrameController | None = None,
    ) -> None:
        """Store injected collaborators; see the class docstring for each argument."""
        self._run = run
        self._which = which
        self._listen_on = listen_on
        self._logger = logger
        self._read_notes = read_notes
        self._environ_for = environ_for
        self._applied: dict[str, str] = {}
        self._frames = frame_controller or OutlineFrameController(logger=logger)

    @property
    def applied(self) -> dict[str, str]:
        """Return a copy of the last successful note_id → fingerprint map."""
        return dict(self._applied)

    def sync(
        self,
        *,
        notes: Sequence[OutlineNoteInput] | None = None,
        phases: Mapping[str, str],
        note_tmux: Mapping[str, str] | None = None,
        targets: Sequence[KittyOutlineTarget] | None = None,
        rate_limit_timers: Mapping[str, Any] | None = None,
        activity_ages: Mapping[str, Any] | None = None,
        note_tags: Mapping[str, Any] | None = None,
        workflow_projects: Mapping[str, str] | None = None,
        focused_window_id: int | None = None,
        completion_ids: Mapping[str, str] | None = None,
        drafts: Mapping[str, bool] | None = None,
    ) -> dict[str, str]:
        """Sync outlines to match the current In Progress notes and phases.

        Thin wrapper delegating to _sync_impl.
        Parameters: self, notes, phases, note_tmux, targets, rate_limit_timers, activity_ages, note_tags, workflow_projects, focused_window_id, completion_ids, drafts.
        Returns: the _sync_impl result.
        """
        print(f"self={self}, notes={notes}, phases={phases}, note_tmux={note_tmux}, targets={targets}, rate_limit_timers={rate_limit_timers}, activity_ages={activity_ages}, note_tags={note_tags}, workflow_projects={workflow_projects}, focused_window_id={focused_window_id}, completion_ids={completion_ids}, drafts={drafts}", file=sys.stderr)
        _result = self._sync_impl(notes=notes, phases=phases, note_tmux=note_tmux, targets=targets, rate_limit_timers=rate_limit_timers, activity_ages=activity_ages, note_tags=note_tags, workflow_projects=workflow_projects, focused_window_id=focused_window_id, completion_ids=completion_ids, drafts=drafts)
        print(_result, file=sys.stderr)
        return _result

    def _sync_impl(
        self,
        *,
        notes: Sequence[OutlineNoteInput] | None = None,
        phases: Mapping[str, str],
        note_tmux: Mapping[str, str] | None = None,
        targets: Sequence[KittyOutlineTarget] | None = None,
        rate_limit_timers: Mapping[str, Any] | None = None,
        activity_ages: Mapping[str, Any] | None = None,
        note_tags: Mapping[str, Any] | None = None,
        workflow_projects: Mapping[str, str] | None = None,
        focused_window_id: int | None = None,
        completion_ids: Mapping[str, str] | None = None,
        drafts: Mapping[str, bool] | None = None,
    ) -> dict[str, str]:
        """Sync outlines to match the current In Progress notes and phases.

        Args:
            notes: Current In Progress notes with optional project colors. When
                ``None``, uses the ``read_notes`` callback if configured.
            phases: note_id → phase string from the latest monitor snapshot.
            note_tmux: Optional note_id → live tmux session name used to resolve
                outer Kitty window ids via attached clients.
            targets: Optional pre-resolved Kitty targets (tests); when omitted,
                derived from ``note_tmux`` when provided.
            rate_limit_timers: Optional note_id → composed identity/rate-limit
                banner rendered at the top-left corner of the agent terminal.
            activity_ages: Optional note_id → grey ``N ago`` last-activity
                label rendered at the top-right corner, left of the window's
                minimize/maximize/close buttons.
            note_tags: Optional note_id → catalog display-name box drawn
                immediately left of the age label. Missing ids hide the box.
            workflow_projects: Optional note_id → launch project directory or
                explicit session plan file shown beneath the window controls.
            completion_ids: Durable DONE timestamps for the once-only glow.
            focused_window_id: Optional X11 focus id override for tests or
                callers that already sampled the active window. When omitted,
                this monitor worker probes the active X11 window itself.

        Returns:
            Updated applied fingerprint map (also stored on ``self``).

        Parameters: self - the outline syncer; notes - in-progress notes;
            phases - note id to phase; note_tmux - note id to tmux name;
            targets - resolved kitty windows; rate_limit_timers - CX banners;
            activity_ages - age labels; note_tags - tag boxes;
            workflow_projects - plan paths; focused_window_id - focused X11
            window; completion_ids - done timestamps.

        Returns: the applied fingerprint map.
        """
        print(
            f"self={object.__repr__(self)} notes={notes} phases={phases} "
            f"note_tmux={note_tmux} targets={targets} "
            f"rate_limit_timers={rate_limit_timers} activity_ages={activity_ages} "
            f"note_tags={note_tags} workflow_projects={workflow_projects} "
            f"focused_window_id={focused_window_id} completion_ids={completion_ids}"
        )
        resolved_notes: Sequence[OutlineNoteInput]
        if notes is not None:
            resolved_notes = notes
        elif self._read_notes is not None:
            try:
                resolved_notes = list(self._read_notes())
            except Exception as error:  # pragma: no cover - defensive boundary
                _log(
                    self._logger,
                    "warn",
                    "kitty_outline.py:read_notes_failed",
                    error=str(error),
                )
                resolved_notes = []
        else:
            resolved_notes = []

        resolved_targets: Sequence[KittyOutlineTarget] | None = targets
        if resolved_targets is None and note_tmux:
            try:
                resolved_targets = resolve_kitty_targets_for_tmux(
                    note_tmux,
                    run=self._run,
                    which=self._which,
                    environ_for=self._environ_for,
                )
            except Exception as error:  # pragma: no cover - defensive boundary
                _log(
                    self._logger,
                    "warn",
                    "kitty_outline.py:resolve_targets_failed",
                    error=str(error),
                )
                resolved_targets = []

        # Resolve account-limit banners once, then mark whichever live Kitty
        # platform window currently owns X11 focus.
        limited_ids = rate_limited_outline_ids(rate_limit_timers)
        if focused_window_id is None and resolved_targets:
            focused_window_id = active_x11_window_id(run=self._run)
        focused_note_ids = {
            (target.note_id or "").strip()
            for target in resolved_targets or ()
            if focused_window_id
            and int(target.platform_window_id or 0) == focused_window_id
            and (target.note_id or "").strip()
        }

        # Visible edge frames (true RGBA) — primary user-facing outline.
        frame_desired: dict[str, tuple[int, OutlineColor]] = {}
        notes_by_id = {
            (note.note_id or "").strip(): note for note in resolved_notes
        }
        for target in resolved_targets or ():
            note_id = (target.note_id or "").strip()
            if not note_id or note_id not in phases:
                continue
            if not target.platform_window_id:
                continue
            note = notes_by_id.get(note_id)
            project_color = note.project_color if note is not None else None
            color = resolve_outline_color(
                project_color,
                phases.get(note_id),
                rate_limited=note_id in limited_ids,
                focused=note_id in focused_note_ids,
            )
            if note_id not in limited_ids:
                color = replace(color, completion_id=(completion_ids or {}).get(note_id, ""))
            frame_desired[note_id] = (int(target.platform_window_id), color)
        try:
            previous_frames = getattr(self, "_frame_fingerprint", None)
            fingerprint = tuple(
                sorted(
                    (note_id, x11, color.fingerprint())
                    for note_id, (x11, color) in frame_desired.items()
                )
            )
            progress_flags = {
                note_id: str(phases.get(note_id) or "").strip().upper() != "DONE"
                for note_id in frame_desired
            }
            draft_flags = {
                note_id: bool((drafts or {}).get(note_id))
                or str(phases.get(note_id) or "").strip().upper() == "DRAFT"
                for note_id in frame_desired
            }
            self._frames.sync_desired(
                frame_desired, rate_limit_timers, activity_ages, note_tags,
                workflow_projects,
                progress=progress_flags,
                drafts=draft_flags,
            )
            if fingerprint != previous_frames:
                self._frame_fingerprint = fingerprint
                _log(
                    self._logger,
                    "info",
                    "kitty_outline.py:frames_synced",
                    count=len(frame_desired),
                    note_ids=sorted(frame_desired),
                    rate_limited=sorted(limited_ids),
                    focused_note_ids=sorted(focused_note_ids),
                    focused_window_id=focused_window_id,
                    thickness=OUTLINE_THICKNESS,
                    opacity=OUTLINE_OPACITY,
                    platform_window_ids=[
                        frame_desired[n][0] for n in sorted(frame_desired)
                    ],
                )
        except Exception as error:  # pragma: no cover - defensive boundary
            _log(
                self._logger,
                "warn",
                "kitty_outline.py:frames_sync_failed",
                error=str(error),
            )

        # Secondary: kitty border colors only when real per-process listen
        # targets exist (never spam the shared dead default socket). For DONE,
        # the helper owns the visible edge so Kitty's native green line cannot
        # remain alongside its green completion pulse.
        hidden_border_ids = {
            note_id
            for note_id, (_, color) in frame_desired.items()
            if color.source == "phase"
            and (phases.get(note_id) or "").strip().upper() == "DONE"
        }
        self._applied = sync_kitty_outlines(
            notes=resolved_notes,
            phases=phases,
            applied=self._applied,
            targets=resolved_targets if resolved_targets is not None else None,
            rate_limited=limited_ids,
            focused_note_ids=focused_note_ids,
            border_hidden_ids=hidden_border_ids,
            run=self._run,
            which=self._which,
            listen_on=self._listen_on,
            logger=self._logger,
        )
        result = self.applied
        print(result)
        return result
