"""kitty_outline_helper.py — OutlineHelperApp: the edge-outline helper application wiring display, hosts and placement.
"""
from __future__ import annotations


import base64
import binascii
import os
import re
import select
import sys
import time
from pathlib import Path
from typing import Any
from kitty_outline import (  # type: ignore
    OUTLINE_OPACITY,
    OUTLINE_THICKNESS,
    ready_glow_profile,
    ReadyGlow,
    OutlinePlaceKey,
    banner_box_x,
    edge_strip_rects,
    frame_geometry_from_client_and_extents,
    geometry_delta_large,
    outline_place_needed,
    outline_poll_seconds,
    outline_select_timeout,
    outline_visible_on_workspace,
    parse_xrandr_max_refresh_hz,
    resolve_toplevel_ancestor,
    titlebar_button_zone_px,
)

from acc_window_grid import (  # type: ignore
    MonitorRect,
    assign_monitor_ranks,
    assign_workspace_indexes,
    grid_windows_from_samples,
)

from acc_window_index import (  # type: ignore
    IndexedWindow,
    publish_window_index,
    window_index_path,
)
from acc_cli_windows import (  # type: ignore
    assign_present_cli_window_ids,
    cx_indicator_token,
    paint_cli_window_id,
    publish_cli_window_ids,
)
from kitty_outline_poll_pace import PollPace  # type: ignore
from kitty_outline_shell_pause import PAUSED_POLL_SECONDS, ShellRestartPause  # type: ignore




# A clock label may change this much late; nothing else waits.
SETTLED_SECONDS = 0.25


class OutlineHelperApp:
    """Stdin protocol loop (no GTK)."""

    def __init__(self) -> None:
        """Open the X11 display and start with no frames and no cached desktop.

        Parameters: self - the outline helper.

        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        self.display = X11Display()
        from summary_inline_x11 import InlineSummaryController
        self.summary_editor = InlineSummaryController(self.display, _X11, TerminalBannerHost, BannerSpec)
        self.shell_pause = ShellRestartPause()
        self.ready_journal = ReadyGlowJournal()
        self.frames: dict[str, OutlineFrameHost] = {}
        self._current_desktop_cache: int | None = None
        self._focused_toplevel_cache: int | None = self.display.focused_toplevel()
        # Last per-workspace numbering, kept only to log real changes instead
        # of every poll.
        self._index_map: dict[str, int] = {}
        # Last numbering handed to the focus hotkeys, so the state file is
        # rewritten on real changes only (see :meth:`_publish_indexes`).
        self._published_index_signature: tuple[
            tuple[str, int, int, int | None, int | None], ...
        ] = ()
        # Banners can be pushed before (or after) the frame they belong to, so
        # the latest one per note is remembered and re-applied on UPSERT.
        self._banners: dict[str, BannerSpec] = {}
        # Same late/early arrival problem for the top-right activity age.
        self._ages: dict[str, AgeSpec] = {}
        # And for the tags box left of that age label.
        self._tags: dict[str, TagsSpec] = {}
        self._workflows: dict[str, str] = {}
        self._in_progress: dict[str, bool] = {}
        self._progress_seen: set[str] = set()
        self._drafts: dict[str, bool] = {}
        self._published_cli_signature: tuple[tuple[str, int], ...] = ()
        print(None)

    def run(self) -> int:
        """Block on stdin and poll terminal geometry and summary input.

        While GNOME Shell restarts, protocol lines are kept and applied afterwards.
        Parameters: self - the helper application.
        Returns: zero after clean shutdown.
        """
        print(f"self={object.__repr__(self)}")
        stdin_fd = sys.stdin.fileno()
        buffer = ""
        last_poll = 0.0
        pace = PollPace(POLL_SECONDS)
        interval = POLL_SECONDS
        while True:
            now = time.monotonic()
            poll_due = now - last_poll >= interval
            if self.shell_pause.active or poll_due:
                self._shell_restarting()
            if not self.shell_pause.active:
                stopped, buffer = self._apply_lines(buffer)
                if stopped:
                    print(0)
                    return 0
            if not self.shell_pause.active:
                self.summary_editor.poll(self.frames)
                if poll_due:
                    pace.seen(self._poll_geometries(), now)
                    last_poll = now
                interval = pace.interval(now, self.summary_editor.host is not None)
            # Wait only until the next poll is due — never a 50ms floor that
            # would cap a moving 120 Hz outline path at ~20 Hz.
            timeout = PAUSED_POLL_SECONDS if self.shell_pause.active else outline_select_timeout(
                interval, time.monotonic() - last_poll
            )
            ready, _, _ = select.select([stdin_fd], [], [], timeout)
            if ready:
                chunk = os.read(stdin_fd, 4096)
                if not chunk:
                    break
                buffer += chunk.decode("utf-8", errors="replace")
                # Quit at once even while other lines are held back.
                if any(line.strip().upper() == "QUIT" for line in buffer.split("\n")[:-1]):
                    break
        self.summary_editor.finish()
        self._shutdown()
        print(0)
        return 0

    def _shell_restarting(self) -> bool:
        """Sample the window manager and update the restart pause.

        Checked between terminals and lines because one pass can take many
        seconds while the Shell restarts.
        Parameters: self - the helper application.
        Returns: True while outline work must wait.
        """
        print(f"self={object.__repr__(self)}", file=sys.stderr)
        result = self.shell_pause.update(self.display.window_manager_ready(), time.monotonic())
        print(result, file=sys.stderr)
        return result

    def _apply_lines(self, buffer: str) -> tuple[bool, str]:
        """Apply complete buffered lines until a restart begins or QUIT arrives.

        Parameters: self - the helper application; buffer - received protocol text.
        Returns: whether a line stopped the helper, and the text not yet applied.
        """
        print(f"self={object.__repr__(self)} buffer={buffer!r}", file=sys.stderr)
        while "\n" in buffer and not self._shell_restarting():
            line, buffer = buffer.split("\n", 1)
            if self._handle_line(line.rstrip("\r")):
                self.summary_editor.finish()
                self._shutdown()
                print((True, buffer), file=sys.stderr)
                return True, buffer
        print((False, buffer), file=sys.stderr)
        return False, buffer

    def _handle_line(self, line: str) -> bool:
        """Handle one protocol line.

        Thin wrapper delegating to __handle_line_impl.
        Parameters: self, line.
        Returns: the __handle_line_impl result.
        """
        print(f"self={self}, line={line}", file=sys.stderr)
        _result = self.__handle_line_impl(line)
        print(_result, file=sys.stderr)
        return _result

    def __handle_line_impl(self, line: str) -> bool:
        """Handle one protocol line.

        Parameters: self - the outline helper; line - one stdin protocol line.

        Returns: True when the helper should quit.
        """
        print(f"self={object.__repr__(self)} line={line}")
        parts = line.strip().split()
        if not parts:
            print(False)
            return False
        cmd = parts[0].upper()
        if cmd == "QUIT":
            print(True)
            return True
        if cmd == "CLEAR":
            for host in list(self.frames.values()):
                host.destroy()
            self.frames.clear()
            self._banners.clear()
            self._ages.clear()
            self._tags.clear()
            self._workflows.clear()
            self._in_progress.clear()
            self._progress_seen.clear()
            self._drafts.clear()
            print(False)
            return False
        if cmd == "REMOVE" and len(parts) >= 2:
            host = self.frames.pop(parts[1], None)
            self._banners.pop(parts[1], None)
            self._ages.pop(parts[1], None)
            self._tags.pop(parts[1], None)
            self._workflows.pop(parts[1], None)
            self._in_progress.pop(parts[1], None)
            self._progress_seen.discard(parts[1])
            self._drafts.pop(parts[1], None)
            if host is not None:
                host.destroy()
            print(False)
            return False
        if cmd == "PROGRESS" and len(parts) >= 3:
            self._handle_progress(parts)
            print(False)
            return False
        if cmd == "DRAFT" and len(parts) >= 3:
            self._handle_draft(parts)
            print(False)
            return False
        if cmd == "LABEL" and len(parts) >= 3:
            self._handle_label(parts)
            print(False)
            return False
        if cmd == "AGE" and len(parts) >= 3:
            self._handle_age(parts)
            print(False)
            return False
        if cmd == "TAGS" and len(parts) >= 3:
            self._handle_tags(parts)
            print(False)
            return False
        if cmd == "WORKFLOW" and len(parts) >= 3:
            self._handle_workflow(parts)
            print(False)
            return False
        if cmd == "UPSERT" and len(parts) >= 8:
            note_id = parts[1]
            try:
                x11_id = int(parts[2], 0)
                r = max(0, min(255, int(parts[3])))
                g = max(0, min(255, int(parts[4])))
                b = max(0, min(255, int(parts[5])))
                opacity = max(0.2, min(1.0, float(parts[6])))
                thickness = max(1, min(24, int(parts[7])))
            except ValueError:
                print(False)
                return False
            spec = FrameSpec(
                note_id=note_id,
                x11_id=x11_id,
                rgb=(r, g, b),
                opacity=opacity,
                thickness=thickness,
                completion_id=parts[8] if len(parts) > 8 else "",
            )
            host = self.frames.get(note_id)
            if host is None:
                host = OutlineFrameHost(
                    self.display, spec, ready_journal=getattr(self, "ready_journal", None),
                )
                self.frames[note_id] = host
            else:
                host.update_spec(spec)
            host.set_banner(self._banners.get(note_id))
            host.set_age(self._ages.get(note_id))
            host.set_tags(self._tags.get(note_id))
            host.set_workflow_project(self._workflows.get(note_id, ""))
            host.set_draft(self._drafts.get(note_id, False))
            self._place_host(host)
        print(False)
        return False

    def _handle_progress(self, parts: list[str]) -> None:
        """Remember whether one outlined window is still in progress.

        Parameters: self - the outline helper; parts - whitespace-split
            PROGRESS line.

        Returns: None.
        """
        print(f"self={object.__repr__(self)} parts={parts}")
        note_id = parts[1]
        flag = parts[2] == "1"
        self._progress_seen.add(note_id)
        self._in_progress[note_id] = flag
        print(None)

    def _handle_draft(self, parts: list[str]) -> None:
        """Remember and apply whether one outlined window holds an unsent draft.

        Parameters: self - the outline helper; parts - whitespace-split DRAFT line.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} parts={parts}")
        note_id = parts[1]
        flag = parts[2] == "1"
        self._drafts[note_id] = flag
        host = self.frames.get(note_id)
        if host is not None:
            host.set_draft(flag)
            self._place_host(host)
        print(None)

    def _handle_workflow(self, parts: list[str]) -> None:
        """Remember the project path even when its frame has not arrived yet."""
        note_id = parts[1]
        project = ""
        if parts[2] != "-":
            try:
                project = base64.b64decode(parts[2], validate=True).decode("utf-8")
            except (ValueError, UnicodeError, binascii.Error):
                return
            if not Path(project).is_absolute():
                return
        if project:
            self._workflows[note_id] = project
        else:
            self._workflows.pop(note_id, None)
        host = self.frames.get(note_id)
        if host is not None:
            host.set_workflow_project(project)
            self._place_host(host)

    def _handle_label(self, parts: list[str]) -> None:
        """Apply one ``LABEL`` protocol line.

        ``LABEL <note_id> -`` clears the banner; otherwise the line carries
        ``<r> <g> <b> <deadline_epoch> <base64 prefix>`` and the helper renders
        the prefix plus a locally-recomputed countdown to that deadline.
        The optional pair carries the CX priority flag and automatic destination.

        Parameters: self - outline helper; parts - whitespace-split LABEL command.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} parts={parts}")
        note_id = parts[1]
        spec: BannerSpec | None = None
        if parts[2] != "-":
            if len(parts) not in (7, 9):
                print(None)
                return
            try:
                rgb = (
                    max(0, min(255, int(parts[2]))),
                    max(0, min(255, int(parts[3]))),
                    max(0, min(255, int(parts[4]))),
                )
                deadline = int(float(parts[5]))
                prefix = base64.b64decode(parts[6]).decode("utf-8", "replace")
            except (ValueError, binascii.Error):
                print(None)
                return
            preferred = False
            fallback = ""
            if len(parts) == 9:
                if parts[7] not in ("0", "1") or not re.fullmatch(r"-|CX[1-9][0-9]*", parts[8]):
                    print(None)
                    return
                preferred = parts[7] == "1"
                fallback = "" if parts[8] == "-" else parts[8]
            spec = BannerSpec(prefix.strip(), deadline, rgb, preferred=preferred, fallback=fallback)
        if spec is None:
            self._banners.pop(note_id, None)
        else:
            self._banners[note_id] = spec
        host = self.frames.get(note_id)
        if host is not None:
            host.set_banner(spec)
            self._place_host(host)
        print(None)

    def _handle_age(self, parts: list[str]) -> None:
        """Apply an AGE protocol line to the helper's titlebar state.

        Parameters: self - outline helper; parts - tokens from the AGE line,
            including optional mode, Git counts, forecast and native clock identity.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}, parts={parts}")
        note_id = parts[1]
        spec: AgeSpec | None = None
        if parts[2] != "-":
            if len(parts) < 6:
                print(None)
                return
            try:
                rgb = (
                    max(0, min(255, int(parts[2]))),
                    max(0, min(255, int(parts[3]))),
                    max(0, min(255, int(parts[4]))),
                )
                since = int(float(parts[5]))
            except ValueError:
                print(None)
                return
            mode = parts[6].strip().lower() if len(parts) > 6 else ""
            try:
                behind = max(int(parts[7]), 0) if len(parts) > 7 else None
            except ValueError:
                behind = None
            estimate_label = ""
            if len(parts) > 8 and parts[8] != "-":
                try:
                    estimate_label = base64.b64decode(parts[8], validate=True).decode("utf-8")
                except (ValueError, UnicodeError):
                    print(None)
                    return
            try:
                unpushed = max(int(parts[9]), 0) if len(parts) > 9 else None
            except ValueError:
                unpushed = None
            launch, native_start = "", 0
            if len(parts) >= 12:
                try:
                    launch = base64.b64decode(parts[10], validate=True).decode("utf-8")
                    native_start = int(parts[11])
                except (ValueError, UnicodeError):
                    print(None)
                    return
            spec = AgeSpec(
                antigravity_token=launch, native_start=native_start,
                unpushed=unpushed,
                estimate_label=estimate_label,
                behind=behind, since=since, rgb=rgb, running=mode == "run",
                waiting_reset=mode == "wait", paused=mode == "pause",
            )
        if spec is None:
            self._ages.pop(note_id, None)
        else:
            self._ages[note_id] = spec
        host = self.frames.get(note_id)
        if host is not None:
            host.set_age(spec)
            self._place_host(host)
        print(None)

    def _handle_tags(self, parts: list[str]) -> None:
        """Apply one ``TAGS`` protocol line.

        ``TAGS <note_id> -`` clears the box; otherwise the line carries
        ``<r> <g> <b> <base64 names>`` and the helper paints those names in
        their own box left of the age label.

        Args:
            parts: Whitespace-split protocol line.
        """
        note_id = parts[1]
        spec: TagsSpec | None = None
        if parts[2] != "-":
            if len(parts) < 6:
                return
            try:
                rgb = (
                    max(0, min(255, int(parts[2]))),
                    max(0, min(255, int(parts[3]))),
                    max(0, min(255, int(parts[4]))),
                )
                label = base64.b64decode(parts[5]).decode("utf-8", "replace").strip()
            except (ValueError, binascii.Error):
                return
            names = tuple(
                part.strip() for part in label.split(" · ") if part.strip()
            )
            if names:
                spec = TagsSpec(names=names, rgb=rgb)
        if spec is None:
            self._tags.pop(note_id, None)
        else:
            self._tags[note_id] = spec
        host = self.frames.get(note_id)
        if host is not None:
            host.set_tags(spec)
            self._place_host(host)

    def _sample_host(
        self, host: OutlineFrameHost
    ) -> tuple[int | None, tuple[int, int, int, int] | None]:
        """Read one frame's workspace and visible box from X11.

        Both reads cost a round trip, so a poll samples every frame once and
        hands the result to :meth:`_place_host` and :meth:`_apply_indexes`
        instead of asking X11 twice.

        Args:
            host: Frame host to sample.

        Returns:
            ``(desktop, (x, y, width, height))``; either element is ``None``
            when X11 could not answer (window gone or no workspace set).
        """
        geom = read_window_geometry(self.display, host.spec.x11_id)
        if geom is None:
            return (None, None)
        return (read_window_desktop(self.display, host.spec.x11_id), geom)

    def _apply_indexes(
        self,
        samples: dict[str, tuple[int | None, tuple[int, int, int, int] | None]],
    ) -> None:
        """Re-number every tracked frame ``1..N`` inside its own workspace.

        Recomputed from the same live samples that place the strips, so a
        retile, a drag, or a move to another workspace renumbers the badges on
        the very next poll with no extra X11 traffic. The monitor layout joins
        them so a head is numbered out completely before the next one starts.

        Args:
            samples: Per-note ``(desktop, geometry)`` from :meth:`_sample_host`.
        """
        windows = assign_monitor_ranks(
            grid_windows_from_samples(samples), self.display.monitor_layout()
        )
        indexes = assign_workspace_indexes(windows)
        monitors = {window.key: window.monitor for window in windows}
        if indexes != self._index_map:
            LOGGER.debug("outline window indexes changed: %s", indexes)
            self._index_map = indexes
        for note_id, host in self.frames.items():
            number = indexes.get(note_id)
            host.set_index(IndexSpec(number=number) if number else None)
        self._publish_indexes(indexes, samples, monitors)

    def _publish_indexes(
        self,
        indexes: dict[str, int],
        samples: dict[str, tuple[int | None, tuple[int, int, int, int] | None]],
        monitors: dict[str, int | None] | None = None,
    ) -> None:
        """Share the current numbering with the ``Ctrl+Super+N`` focus hotkeys.

        The hotkey process is short-lived and must resolve exactly the number
        the operator sees, so the helper publishes rather than letting a second
        enumeration guess. Only real changes are written: the poll runs at
        monitor refresh rate and must not rewrite a state file every frame.

        Args:
            indexes: Note id → 1-based workspace number.
            samples: Per-note ``(desktop, geometry)`` from :meth:`_sample_host`.
            monitors: Note id → monitor rank, so the arrow hotkeys walk the
                same per-head grid the numbers came from. None when the layout
                was not consulted.
        """
        ranks = monitors or {}
        published: list[IndexedWindow] = []
        for note_id, host in self.frames.items():
            number = indexes.get(note_id)
            desktop, geom = samples.get(note_id, (None, None))
            if not number or geom is None:
                continue
            x, y, width, height = geom
            published.append(
                IndexedWindow(
                    note_id=note_id,
                    number=number,
                    x11_id=host.spec.x11_id,
                    desktop=desktop,
                    x=x,
                    y=y,
                    width=width,
                    height=height,
                    monitor=ranks.get(note_id),
                )
            )
        signature = tuple(
            (
                window.note_id,
                window.number,
                window.x11_id,
                window.desktop,
                window.monitor,
            )
            for window in published
        )
        if signature == self._published_index_signature:
            return
        self._published_index_signature = signature
        if publish_window_index(published):
            LOGGER.debug("published window numbering count=%d", len(published))
        else:
            LOGGER.warning("window numbering publish failed count=%d", len(published))

    def _apply_cli_ids(
        self,
        samples: dict[str, tuple[int | None, tuple[int, int, int, int] | None]],
    ) -> tuple[tuple[str, int], ...]:
        """Number every outlined frame and store each display id on its host.

        Parameters: self - the outline helper; samples - per-note desktop and
            geometry from the current poll.

        Returns: the published (instance id, display id) pairs.
        """
        print(f"self={object.__repr__(self)} samples={samples}")
        rows = []
        for note_id, host in self.frames.items():
            desktop, geom = samples.get(note_id, (None, None))
            if geom is None:
                host.display_id = None
                continue
            seen = note_id in self._progress_seen
            in_progress = self._in_progress[note_id] if seen else True
            x, y, _width, _height = geom
            rows.append({
                "note_id": note_id,
                "desktop": desktop,
                "x": x,
                "y": y,
                "in_progress": in_progress,
            })
        numbered = assign_present_cli_window_ids(rows)
        by_id = {
            str(row["instance_id"]): int(row["display_id"])
            for row in numbered
        }
        for note_id, host in self.frames.items():
            host.display_id = by_id.get(note_id)
        signature = tuple(sorted(by_id.items()))
        if signature != self._published_cli_signature:
            self._published_cli_signature = signature
            publish_cli_window_ids(numbered)
        print(signature)
        return signature

    def _place_host(
        self,
        host: OutlineFrameHost,
        sample: tuple[int | None, tuple[int, int, int, int] | None] | None = None,
    ) -> bool:
        """Place overlays only for a visible terminal on the current workspace.

        Mutter can keep an iconic X11 client and its frame mapped for previews.
        Respect the client window's hidden state separately from its geometry.
        The focused terminal retains labels while its colored edges yield to the selector.

        Parameters: self - the outline helper; host - the frame to place;
            sample - optional pre-read desktop and frame geometry.
        Returns: True when the frame geometry jumped (Super+T-sized retile).
        """
        print(f"self={object.__repr__(self)} host={host} sample={sample}")
        window_desktop, geom = self._sample_host(host) if sample is None else sample
        if geom is None:
            host.hide()
            print(False)
            return False
        current_desktop = self._current_desktop_cache
        if current_desktop is None:
            current_desktop = read_current_desktop(self.display)
            self._current_desktop_cache = current_desktop
        on_workspace = outline_visible_on_workspace(window_desktop, current_desktop)
        hidden = on_workspace and self.display.window_is_hidden(host.spec.x11_id)
        if not on_workspace or hidden:
            if hidden and self.summary_editor.host is host:
                self.summary_editor.finish()
            host.hide()
            print(False)
            return False
        jumped = geometry_delta_large(host.last_frame, geom)
        host.place(*geom, focused_toplevel=self._focused_toplevel_cache)
        print(jumped)
        return jumped

    def _place_all(self) -> bool:
        """Sample every frame once, renumber the badges, and place the strips.

        Stops early when GNOME Shell starts restarting.
        Parameters: self - the outline helper.

        Returns: True when any frame's geometry jumped.
        """
        print(f"self={object.__repr__(self)}")
        self.display.load_windows([host.spec.x11_id for host in self.frames.values()])
        try:
            jumped = self._place_loaded()
        finally:
            self.display.forget_windows()
        print(jumped)
        return jumped

    def _settled(self, host: OutlineFrameHost) -> bool:
        """Check whether a frame looks the same as when it was last laid out.

        Clocks and saved progress still change by themselves, so a frame rests
        only briefly. A pulsing or edited frame is always laid out again.
        Parameters: self - the outline helper; host - the frame to check.
        Returns: True when this pass can leave the frame alone.
        """
        print(f"self={object.__repr__(self)} host={host}")
        state = self.display.loaded_window(host.spec.x11_id)
        pulse = getattr(host, "ready_glow", None)
        pulsing = pulse is not None and (pulse.started is not None or
                                         pulse.focus_started is not None)
        if not isinstance(state, dict) or pulsing or self.summary_editor.host is host:
            host.settled_key = None
            print(False)
            return False
        key = (state, self._current_desktop_cache, self._focused_toplevel_cache,
               host.display_id, self._index_map.get(host.spec.note_id),
               getattr(host.workflow, "_workflow_collapsed", False))
        now = time.monotonic()
        if key == getattr(host, "settled_key", None) and now < host.settled_until:
            print(True)
            return True
        host.settled_key, host.settled_until = key, now + SETTLED_SECONDS
        print(False)
        return False

    def _place_loaded(self) -> bool:
        """Place every frame from the window states read for this pass.

        Parameters: self - the outline helper.
        Returns: True when any frame's geometry jumped.
        """
        print(f"self={object.__repr__(self)}")
        samples = {}
        for note_id, host in list(self.frames.items()):
            if self._shell_restarting():
                print(False)
                return False
            samples[note_id] = self._sample_host(host)
        self._samples = samples
        self._apply_indexes(samples)
        self._apply_cli_ids(samples)
        jumped = False
        for note_id, host in list(self.frames.items()):
            if self._shell_restarting():
                print(False)
                return False
            if self._settled(host):
                continue
            if self._place_host(host, samples.get(note_id)):
                jumped = True
        print(jumped)
        return jumped

    def _poll_geometries(self) -> tuple[Any, ...]:
        """Re-sample every frame's window geometry and re-place strips that moved.

        Parameters: self - the outline helper.
        Returns: workspace, focused frame and window samples, to compare between polls.
        """
        print(f"self={object.__repr__(self)}")
        self._samples = {}
        # Refresh current desktop each poll so workspace switches hide strips.
        self._current_desktop_cache = read_current_desktop(self.display)
        # ACC colored outlines yield to the selector only for the focused
        # tracked terminal; an unresolved X11 focus fails open to ACC colors.
        self._focused_toplevel_cache = self.display.focused_toplevel()
        # Super+T move_resize_frame batches: immediately re-sample once so
        # strips catch the settled frame without waiting another full poll.
        if self._place_all():
            self._place_all()
        snapshot = (self._current_desktop_cache, self._focused_toplevel_cache, self._samples)
        print(snapshot)
        return snapshot

    def _shutdown(self) -> None:
        """Destroy every frame and close the X11 display before exit."""
        for host in list(self.frames.values()):
            host.destroy()
        self.frames.clear()
        self.display.close()
