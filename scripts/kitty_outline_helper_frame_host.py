"""kitty_outline_helper.py — OutlineFrameHost: per-window outline frame state machine.
"""
from __future__ import annotations
import sys

import time
from session_skills import workflow_skill_reads
from kitty_outline_antigravity import refresh_antigravity_age
from dataclasses import dataclass, replace
from kitty_outline import (  # type: ignore
    OUTLINE_OPACITY,
    OUTLINE_THICKNESS,
    draft_typing_dots,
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
from acc_cli_windows import (  # type: ignore
    assign_present_cli_window_ids,
    publish_cli_window_ids,
)
from acc_cli_windows_paint import cx_indicator_token, paint_cli_window_id  # type: ignore
from agent_task_estimation import read_plan_estimate
from workflow_code_summaries import read_workflow_code_summaries
from agent_workflow_status import (  # type: ignore
    AWAITING_WORKFLOW_LABEL,
    INVESTIGATE_PHASE,
    WorkflowTask,
    WorkflowMicrostep,
    WorkflowProgress,
    read_workflow_progress,
    workflow_file_signature,
    workflow_current_code_step,
    workflow_feature_numbers,
    workflow_phase_order,
    is_code_stage,
)



# A changed plan is read at once. Estimates, summaries and skills may follow later.
WORKFLOW_RECHECK_SECONDS = 2.0


class OutlineFrameHost:
    """Four solid X11 strips for one note."""

    EDGES = ("top", "bottom", "left", "right")

    def __init__(
        self, display: X11Display, spec: FrameSpec,
        *, ready_journal: ReadyGlowJournal | None = None,
    ) -> None:
        """Create the four edge strip windows for one note's frame.

        Parameters: self - the frame host; display - shared X11 display;
            spec - initial color, opacity, and thickness; ready_journal -
            durable completion store, or None.

        Returns: None.
        """
        print(
            f"self={object.__repr__(self)} display={display} spec={spec} "
            f"ready_journal={ready_journal}"
        )
        self.display = display
        self.spec = spec
        self.ready_journal = ready_journal
        self.ready_glow = ready_journal.restore(spec.note_id) if ready_journal else ReadyGlow()
        self.ready_glow.offer(spec.completion_id, wall_time=time.time())
        self._remember_ready_glow()
        self.wins: dict[str, int] = {
            name: display.create_strip(spec.rgb, spec.opacity) for name in self.EDGES
        }
        self.last_frame: tuple[int, int, int, int] | None = None
        # Full last-applied appearance (geometry + color + parent). Used to
        # skip X11 re-clear/raise on stable poll ticks (green DONE flash).
        self.last_place_key: OutlinePlaceKey | None = None
        # Focus hides only these colored edge strips; status labels remain.
        self._outline_visible = True
        self._warned_no_sibling = False
        self.index = TerminalBannerHost(display, spec.note_id, align="left")
        self.banner = TerminalBannerHost(display, spec.note_id, align="left")
        self.age = TerminalBannerHost(
            display,
            spec.note_id,
            align="right",
            reserve=titlebar_button_zone_px(),
        )
        self.tags = TerminalBannerHost(
            display,
            spec.note_id,
            align="right",
            reserve=titlebar_button_zone_px(),
        )
        self.workflow = TerminalBannerHost(
            display, spec.note_id, align="right", y_offset=WORKFLOW_PANEL_TOP
        )
        self.workflow_project = ""
        self._workflow_checked_at = 0.0
        self.display_id: int | None = None
        self.window_id = WindowIdGlyphHost(display, spec.note_id)
        self.draft = DraftTypingHost(display, spec.note_id)
        print(None)

    def update_spec(self, spec: FrameSpec) -> None:
        """Replace the frame's appearance spec; applied on the next ``place`` call."""
        self.spec = spec
        self.ready_glow.offer(spec.completion_id, wall_time=time.time())
        self._remember_ready_glow()

    def _remember_ready_glow(self) -> None:
        """Save transition state only; the journal skips unchanged poll samples."""
        journal = getattr(self, "ready_journal", None)
        if journal is not None:
            journal.remember(self.spec.note_id, self.ready_glow)

    def set_banner(self, banner: BannerSpec | None) -> None:
        """Set (or clear) the countdown shown at the frame's top-left corner."""
        self.banner.update_spec(banner)

    def set_index(self, index: IndexSpec | None) -> None:
        """Set (or clear) the workspace number badge left of the CX banner."""
        self.index.update_spec(index)

    def set_draft(self, active: bool) -> None:
        """Enable or clear the animated typing indicator right of the window id.

        Parameters: self - frame host; active - True while drafting.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} active={active}")
        draft_host = getattr(self, "draft", None)
        if draft_host is not None:
            draft_host.set_active(active)
        print(None)

    def set_age(self, age: AgeSpec | None) -> None:
        """Set the top-right activity metadata and its outgoing commit review action.

        Parameters: self - terminal frame; age - clock and Git counts or None.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} age={age}")
        self._published_age = age
        self.age.update_spec(age)
        print(None)

    def set_tags(self, tags: TagsSpec | None) -> None:
        """Set (or clear) the tags box immediately left of the age label.

        An empty spec hides the box on the next place so it takes no width.
        Tag names are never logged — only the note id and count.
        """
        previous = self.tags.spec
        self.tags.update_spec(tags)
        count = len(tags.names) if tags is not None else 0
        shown = bool(tags is not None and tags.text())
        was_shown = bool(previous is not None and previous.text())
        if shown and not was_shown:
            LOGGER.info("tags set note=%s count=%s", self.spec.note_id, count)
        elif not shown and was_shown:
            LOGGER.info("tags cleared note=%s", self.spec.note_id)
        elif shown and previous != tags:
            LOGGER.info("tags refreshed note=%s count=%s", self.spec.note_id, count)

    def set_workflow_project(self, project_path: str) -> None:
        """Select a workflow source and show its initial state immediately.

        Parameters: self - terminal frame; project_path - launch repo or plan path.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} project_path={project_path}")
        if project_path == self.workflow_project:
            print(None)
            return
        if self.workflow._workflow_click_window:
            self.workflow._set_workflow_clickable(False)
        self.workflow_project = project_path
        self._workflow_checked_at = float("-inf")
        self._refresh_workflow()
        print(None)

    def _refresh_workflow(self) -> None:
        """Refresh measured progress and this session's saved skill-read list.

        Parameters: self - terminal frame owning the assigned workflow source.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        now = time.monotonic()
        signature = workflow_file_signature(self.workflow_project) if self.workflow_project else None
        if (now - self._workflow_checked_at < WORKFLOW_RECHECK_SECONDS
                and signature == getattr(self, "_workflow_signature", None)):
            print(None)
            return
        self._workflow_checked_at = now
        self._workflow_signature = signature
        progress = read_workflow_progress(self.workflow_project) if self.workflow_project else WorkflowProgress()
        tasks = progress.tasks
        estimate = read_plan_estimate(self.workflow_project) if tasks else {}
        estimate_label = str(estimate.get("label") or "") if progress.stage not in {"Complete", "Interrupted"} else ""
        summaries = read_workflow_code_summaries(self.workflow_project) if tasks else ()
        skills = tuple(workflow_skill_reads(self.workflow_project))
        next_spec = (WorkflowProgressSpec(tasks, progress.microsteps, estimate_label=estimate_label, code_summaries=summaries,
                                         ended=progress.ended, unreported=progress.unreported,
                                         skip_reason=progress.skip_reason, feature_estimates=estimate.get('feature_estimates'),
                                         loaded_skills=skills, interaction_mode=progress.interaction_mode,
                                         interaction_state=progress.interaction_state, task_pending=progress.task_pending,
                                         checkpoint_due=progress.checkpoint_due)
                     if tasks else WorkflowProgressSpec((), awaiting_plan=True, awaiting_update=progress.awaiting_update,
                                                        loaded_skills=skills, interaction_mode=progress.interaction_mode,
                                                        interaction_state=progress.interaction_state)
                     if self.workflow_project else None)
        if next_spec != self.workflow.spec:
            self.workflow.update_spec(next_spec)
        print(None)

    def _recover_missing_strips(self) -> bool:
        """Recreate strip windows discarded with an off-workspace WM frame.

        Returns:
            True when at least one stale or missing strip was recreated.
        """
        missing = [
            name
            for name in self.EDGES
            if not self.display.window_exists(self.wins.get(name, 0))
        ]
        if not missing:
            return False
        for name in missing:
            self.wins[name] = self.display.create_strip(
                self.spec.rgb, self.spec.opacity
            )
        self.last_frame = None
        self.last_place_key = None
        LOGGER.warning(
            "recreated missing outline strips note=%s x11_id=%#x edges=%s",
            self.spec.note_id,
            self.spec.x11_id,
            ",".join(missing),
        )
        return True

    def _set_outline_visible(self, visible: bool) -> None:
        """Change colored-edge visibility without hiding the status labels."""
        previous = getattr(self, "_outline_visible", True)
        if previous == visible:
            return
        if not visible:
            for win in self.wins.values():
                _X11.XUnmapWindow(self.display.dpy, win)
            _X11.XFlush(self.display.dpy)
        self._outline_visible = visible
        LOGGER.debug(
            "outline border visibility changed note=%s visible=%s",
            self.spec.note_id,
            visible,
        )

    def place(
        self,
        x: int,
        y: int,
        width: int,
        height: int,
        *,
        focused_toplevel: int | None = None,
    ) -> None:
        """Place status strips, retaining a red inner lane on focused blockers.

        Thin wrapper delegating to _place_impl.
        Parameters: self, x, y, width, height, focused_toplevel.
        Returns: the _place_impl result.
        """
        print(f"self={self}, x={x}, y={y}, width={width}, height={height}, focused_toplevel={focused_toplevel}", file=sys.stderr)
        _result = self._place_impl(x, y, width, height, focused_toplevel=focused_toplevel)
        print(_result, file=sys.stderr)
        return _result

    def _place_impl(
        self,
        x: int,
        y: int,
        width: int,
        height: int,
        *,
        focused_toplevel: int | None = None,
    ) -> None:
        """Place status strips, retaining a red inner lane on focused blockers.

        Parameters: self - frame host; x - left edge; y - top edge; width - frame width;
            height - frame height; focused_toplevel - selected X11 frame or None.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} x={x} y={y} width={width} height={height} focused_toplevel={focused_toplevel}")
        # Inside the frame: Super+T packs windows edge-to-edge; outside strips
        # spill into neighbors and look like a broken double border.
        rects = edge_strip_rects(
            x, y, width, height, self.spec.thickness, outside=False
        )
        if not rects:
            self.hide()
            print(None)
            return
        # Reparented X11 children can disappear when Mutter unmaps the frame
        # on a workspace switch. Probe before the cached-place early return so
        # a terminal never remains permanently outline-less after coming back.
        parent = self.display.toplevel_ancestor(self.spec.x11_id)
        self.display.load_children(parent)
        self._recover_missing_strips()
        # Adopt every strip into the terminal's frame window. Children move,
        # clip and stack with their parent, so windows/UI covering the
        # terminal always cover the outline (no bleed-through), and the WM
        # can never restack a strip independently.
        offset = (
            self.display.window_geometry(parent) if parent is not None else None
        )
        place_parent = parent if offset is not None else None
        pulse = getattr(self, "ready_glow", None)
        if pulse is None:
            pulse = self.ready_glow = ReadyGlow()
        previous_mode = (
            "focused" if pulse.focus_started is not None
            else "unread" if pulse.started is not None else "off"
        )
        glow_opacity = pulse.sample(
            self.spec.completion_id,
            focused=focused_toplevel is not None and parent == focused_toplevel,
            now=time.monotonic(), wall_time=time.time(),
        )
        self._remember_ready_glow()
        current_mode = (
            "focused" if pulse.focus_started is not None
            else "unread" if pulse.started is not None else "off"
        )
        if current_mode != previous_mode:
            print(f"ready glow changed note={self.spec.note_id} mode={current_mode}")
        focused = focused_toplevel is not None and parent == focused_toplevel
        focused_red = focused and tuple(self.spec.rgb) == (239, 68, 68)
        lane_changed = focused_red != getattr(self, "_focused_red", False)
        self._focused_red = focused_red
        if focused and (glow_opacity is not None or focused_red):
            # The separate GNOME focus indicator is a compositor actor above
            # the client. Its four-pixel teal border covers ACC's outer strip;
            # this inner lane keeps the white completion pulse visible.
            inset = max(4, int(self.spec.thickness))
            inner = edge_strip_rects(
                x + inset, y + inset, width - 2 * inset,
                height - 2 * inset, self.spec.thickness, outside=False,
            )
            if inner:
                rects = inner
        desired = OutlinePlaceKey(
            frame=(int(x), int(y), int(width), int(height)),
            rgb=ready_glow_profile(tuple(self.spec.rgb), glow_opacity, self.spec.thickness)[0]
                if glow_opacity is not None else tuple(self.spec.rgb),
            opacity=float(self.spec.opacity),
            thickness=int(self.spec.thickness),
            parent=int(place_parent) if place_parent is not None else None,
        )
        # The focus selector owns the normal teal outline. A just-acknowledged
        # completion briefly keeps ACC's white pulse visible inside that frame.
        outline_visible = not focused or glow_opacity is not None or focused_red
        if not outline_visible:
            self._set_outline_visible(False)
            self.last_frame = desired.frame
            self.last_place_key = desired
            self._place_labels(x, y, width, height, parent, offset)
            print(None)
            return
        was_outline_visible = getattr(self, "_outline_visible", True)
        if was_outline_visible and not lane_changed and current_mode == previous_mode and not outline_place_needed(
            self.last_place_key, desired
        ):
            # Stable DONE (etc.) poll tick: leave strips alone so the bottom
            # edge does not flash against the tmux status bar. The countdown
            # still ticks — it changes on its own clock, not the frame's.
            self._place_labels(x, y, width, height, parent, offset)
            print(None)
            return
        if (
            was_outline_visible and not lane_changed and self.last_place_key is not None
            and current_mode == previous_mode
            and (glow_opacity is not None or previous_mode != "off")
            and not outline_place_needed(
                replace(self.last_place_key, rgb=desired.rgb, opacity=desired.opacity), desired
            )
        ):
            # Paint the white alpha blend directly; child opacity properties
            # are ignored by Mutter. Keep geometry, mapping, and stacking stable.
            if glow_opacity is not None:
                self._paint_ready_glow(rects, glow_opacity)
            else:
                for win in self.wins.values():
                    self.display.repaint_strip(win, desired.rgb, desired.opacity)
            _X11.XFlush(self.display.dpy)
            self.last_place_key = desired
            self._place_labels(x, y, width, height, parent, offset)
            print(None)
            return
        if parent is None and not self._warned_no_sibling:
            self._warned_no_sibling = True
            print(f"no frame ancestor note={self.spec.note_id} x11_id={self.spec.x11_id}")
        print(f"outline place note={self.spec.note_id} desired={desired}")
        for name, (sx, sy, sw, sh) in rects.items():
            if parent is not None and offset is not None:
                sx, sy = sx - offset[0], sy - offset[1]
            self.display.place(
                self.wins[name],
                sx,
                sy,
                sw,
                sh,
                desired.rgb,
                desired.opacity,
                parent=place_parent,
            )
        self.last_frame = desired.frame
        self.last_place_key = desired
        self._set_outline_visible(True)
        if glow_opacity is not None:
            self._paint_ready_glow(rects, glow_opacity)
            _X11.XFlush(self.display.dpy)
        self._place_labels(x, y, width, height, parent, offset)
        print(None)

    def _paint_ready_glow(
        self, rects: dict[str, tuple[int, int, int, int]], intensity: float,
    ) -> None:
        """Apply the same pulse and inward falloff to all four existing strips."""
        for edge, (_, _, width, height) in rects.items():
            self.display.paint_ready_glow(
                self.wins[edge], edge, width, height, self.spec.rgb, intensity,
            )

    def _place_labels(
        self,
        x: int,
        y: int,
        width: int,
        height: int,
        parent: int | None,
        offset: tuple[int, int, int, int] | None,
    ) -> None:
        """Place the corner labels and fit the workflow panel to the console.

        The number badge is placed first because its rendered width decides how
        far the CX/rate-limit banner is indented; the gap between them keeps the
        two boxes visually separate. The window id is then drawn just outside
        that banner. Age is placed next so its width can reserve the tags box
        immediately to its left; a zero-width tags place leaves the age x
        unchanged.

        Parameters: self - the frame host; x - frame left edge; y - frame top
            edge; width - frame width; height - frame height; parent - frame window, or None;
            offset - parent geometry for parent-relative coordinates.

        Returns: None.
        """
        print(
            f"self={object.__repr__(self)} x={x} y={y} width={width} height={height} "
            f"parent={parent} offset={offset}"
        )
        thickness = self.spec.thickness
        badge_width = self.index.place(x, y, width, thickness, parent, offset)
        self.banner.indent = badge_width + INDEX_BADGE_GAP_X if badge_width else 0
        self.banner.place(x, y, width, thickness, parent, offset)
        self._place_window_id(parent, offset)
        self._place_draft_indicator(parent, offset)
        published = getattr(self, "_published_age", None)
        if published and published.antigravity_token:
            self.age.update_spec(refresh_antigravity_age(published))
        age_width = self.age.place(x, y, width, thickness, parent, offset)
        self.tags.reserve = self.age.reserve + age_width + (TAGS_GAP_X if age_width else 0)
        self.tags.place(x, y, width, thickness, parent, offset)
        self._refresh_workflow()
        if self.workflow.spec is not None:
            # The frame height includes the title bar. The client size measures
            # the console itself, and the frame still controls the panel anchor.
            client = offset if parent == self.spec.x11_id else self.display.window_geometry(self.spec.x11_id)
            if client is None:
                self.workflow.hide()
            else:
                max_width = client[2] * 3 // 4
                max_height = min(client[3] * 3 // 4, height - self.workflow.y_offset - 2 * thickness)
                self.workflow.place(x, y, width, thickness, parent, offset, max_size=(max_width, max_height))
        print(None)

    def _cx_token_width(self) -> tuple[str, int]:
        """Measure the leading CXn token on this frame's banner.

        Parameters: self - the frame host.

        Returns: the token and its pixel width, or an empty token and zero.
        """
        print(f"self={object.__repr__(self)}")
        spec = self.banner.spec
        if spec is None:
            print(("", 0))
            return "", 0
        try:
            text = str(spec.text(time.time()) or "")
        except Exception:
            text = ""
        first = text.splitlines()[0] if text else ""
        token = cx_indicator_token(first)
        if not token:
            print(("", 0))
            return "", 0
        extents = self.display.text_extents(token)
        width = int(extents[0]) if extents else 0
        print((token, width))
        return token, width

    def _window_id_box(self) -> tuple[int, int, int, int] | None:
        """Choose the box whose right edge anchors the window id.

        Parameters: self - the frame host.

        Returns: the banner box, or a zero-width box at the badge's right edge.
        """
        print(f"self={object.__repr__(self)}")
        banner_box = self.banner._last_box if self.banner._visible else None
        if banner_box is not None:
            print(banner_box)
            return banner_box
        index_box = self.index._last_box if self.index._visible else None
        if index_box is None:
            print(None)
            return None
        box_x, box_y, box_width, box_height = index_box
        box = (box_x + box_width, box_y, 0, box_height)
        print(box)
        return box

    def _place_window_id(
        self,
        parent: int | None,
        offset: tuple[int, int, int, int] | None,
    ) -> None:
        """Paint this frame's display id as white digits beside its identity tag.

        Parameters: self - the frame host; parent - frame window, or None;
            offset - parent geometry for parent-relative coordinates.

        Returns: None.
        """
        print(f"self={object.__repr__(self)} parent={parent} offset={offset}")
        glyph = getattr(self, "window_id", None)
        if glyph is None:
            print(None)
            return None
        token, token_width = self._cx_token_width()
        paint = plan_window_id_paint(
            getattr(self, "display_id", None),
            banner_box=self._window_id_box(),
            cx_text=token,
            cx_text_width=token_width,
            pad_x=BANNER_PAD_X,
            pad_y=BANNER_PAD_Y,
        )
        glyph.place(paint, parent, offset)
        print(None)

    def _place_draft_indicator(
        self,
        parent: int | None,
        offset: tuple[int, int, int, int] | None,
    ) -> None:
        """Place the animated typing indicator to the right of the window id.

        Parameters: self - the frame host; parent - frame window, or None;
            offset - parent geometry for parent-relative coordinates.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} parent={parent} offset={offset}")
        draft_host = getattr(self, "draft", None)
        if draft_host is None:
            print(None)
            return
        glyph = getattr(self, "window_id", None)
        window_id_box = (
            getattr(glyph, "_last_box", None)
            if glyph is not None and getattr(glyph, "_visible", False)
            else None
        )
        box = plan_draft_indicator_box(
            draft_host.active,
            window_id_box=window_id_box,
            banner_box=self._window_id_box(),
        )
        draft_host.place(box, parent, offset)
        print(None)

    def hide(self) -> None:
        """Unmap all four strips, the corner labels, and the window id.

        Parameters: self - the frame host.

        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        self._set_outline_visible(False)
        self.index.hide()
        self.banner.hide()
        self.age.hide()
        self.tags.hide()
        self.workflow.hide()
        glyph = getattr(self, "window_id", None)
        if glyph is not None:
            glyph.hide()
        draft_host = getattr(self, "draft", None)
        if draft_host is not None:
            draft_host.hide()
        self.last_frame = None
        self.last_place_key = None
        print(None)

    def destroy(self) -> None:
        """Destroy the strips, the corner labels, and the window id.

        Parameters: self - the frame host.

        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        for win in self.wins.values():
            self.display.destroy(win)
        self.wins.clear()
        self.index.destroy()
        self.banner.destroy()
        self.age.destroy()
        self.tags.destroy()
        self.workflow.destroy()
        glyph = getattr(self, "window_id", None)
        if glyph is not None:
            glyph.destroy()
        draft_host = getattr(self, "draft", None)
        if draft_host is not None:
            draft_host.destroy()
        self.last_frame = None
        self.last_place_key = None
        print(None)
