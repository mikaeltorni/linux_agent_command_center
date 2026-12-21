"""kitty_outline_helper.py — outline specs: banner parsing, age/index/tags/workflow progress specs and workflow colors.
"""
from __future__ import annotations

import re
import textwrap
import time
from collections import Counter
from dataclasses import dataclass, replace
from functools import cached_property
from agent_workflow_status import (  # type: ignore
    AWAITING_WORKFLOW_LABEL,
    WorkflowTask,
    WorkflowMicrostep,
    WorkflowProgress,
    read_workflow_progress,
    workflow_file_signature,
    workflow_current_code_step,
    workflow_feature_numbers,
    workflow_phase_order,
    STAGE_LABELS,
)
from workflow_stage_segments import (  # type: ignore
    PHASE_RGB,
    workflow_stage_segments,
    workflow_stage_text_lines,
)

try:
    from rate_limit_timer import cli_banner_identity, timer_text  # type: ignore
except ImportError:  # pragma: no cover - banner disabled without the module
    cli_banner_identity = lambda identity, _target, _forever: identity

    def timer_text(prefix: str, deadline: int, now: float | None = None) -> str:
        """Fallback banner text when the rate-limit module is unavailable."""
        del deadline, now
        return prefix


try:
    from agent_activity_age import (  # type: ignore
        ACTIVITY_AGE_RGB,
        activity_age_text,
        format_age_with_commit_counts,
        format_run_timer,
        run_timer_text,
        task_estimate_label,
    )
except ImportError:  # pragma: no cover - age label disabled without the module
    ACTIVITY_AGE_RGB = (0x7D, 0x82, 0x8C)
    format_age_with_commit_counts = lambda token, *_counts: token

    def task_estimate_label(row: dict) -> str:
        """Hide forecasts when the shared numeric-label formatter is unavailable.

        Parameters: row - published metadata unavailable to the optional formatter.
        Returns: empty display text.
        """
        print(f"row={row}")
        print("")
        return ""

    def activity_age_text(since: int, now: float | None = None) -> str:
        """Fallback age text when the shared activity module is unavailable."""
        del since, now
        return ""

    def run_timer_text(since: int, now: float | None = None) -> str:
        """Fallback run timer when the shared activity module is unavailable."""
        del since, now
        return ""

    def format_run_timer(seconds: int) -> str:
        """Fallback queued-reset timer when the shared module is unavailable."""
        return "" if seconds < 0 else str(int(seconds))




@dataclass(frozen=True)
class BannerSpec:
    """Identity/status text shown at the top-left corner of one terminal.

    The driver sends the static prefix and the absolute reset moment once; the
    helper re-renders the remaining time locally so the countdown ticks in real
    time instead of only on monitor ticks.

    Attributes:
        prefix: Static text before the countdown (``reset``).
        deadline: Reset moment in epoch seconds.
        rgb: Text color (taskbar-bar gradient for the remaining budget).
        preferred: Whether to paint the CX account's priority underline.
        fallback: Default CX destination when the console has no explicit target.
    """

    prefix: str
    deadline: int
    rgb: tuple[int, int, int]
    preferred: bool = False
    fallback: str = ""

    def text(self, now: float | None = None) -> str:
        """Render the banner and its live countdown.

        Parameters: self - banner spec; now - optional current epoch.
        Returns: the banner text.
        """
        print(f"self={self} now={now}")
        result = timer_text(self.display_prefix, self.deadline, now)
        print(result)
        return result

    @cached_property
    def display_prefix(self) -> str:
        """Show the automatic destination when there is no explicit target.

        Parameters: self - banner spec carrying its saved and automatic destinations.
        Returns: the identity and status prefix used for rendering.
        """
        print(f"self={self}")
        result = self.prefix
        account = parse_cli_banner(self.prefix) if self.fallback else None
        if account is not None and not account[1]:
            identity, _, forever, status = account
            result = cli_banner_identity(identity, self.fallback, forever) + status
        print(result)
        return result

    @cached_property
    def background_rgb(self) -> tuple[int, int, int]:
        """Select the background for the account target shown on this badge.

        Parameters: self - banner spec with its published label.
        Returns: a destination color for cross-provider transfer, teal for native
            CX retargeting, or charcoal when no transfer is set.
        """
        print(f"self={self}")
        account = parse_cli_banner(self.display_prefix)
        background = BANNER_BG_RGB
        if account is not None:
            instance, target, _, _ = account
            if isinstance(target, str) and target != instance:
                background = CLI_FAILOVER_BG_RGB.get(target[:2], BANNER_BG_RGB)
            elif isinstance(target, int) and target and f"CX{target}" != instance:
                background = CODEX_FAILOVER_BG_RGB
        print(background)
        return background

    @cached_property
    def cycle_forever(self) -> bool:
        """Whether this badge marks forever-cycling failover.

        Parameters: self - banner spec with its published label.
        Returns: True when the prefix carries the trailing ∞ forever marker.
        """
        print(f"self={self}")
        account = parse_cli_banner(self.prefix)
        result = bool(account is not None and account[2])
        print(result)
        return result


def parse_cli_banner(prefix: str) -> tuple[str, int | str, bool, str] | None:
    """Parse a console badge and its optional failover arrow and mode.

    Parameters: prefix - banner text including any trailing quota status.
    Returns: source badge, target tag or Codex number, repeat flag and status,
        or None when there is no account identity.
    """
    print(f"prefix={prefix}")
    match = re.fullmatch(
        r"([A-Z]{2}[1-9][0-9]*)(?:→([A-Z]{2})?([1-9][0-9]*))?(∞)?( · .*)?",
        prefix,
    )
    result = None
    if match:
        identity, family, number, marker, status = match.groups()
        if not number or family or identity.startswith("CX"):
            target = f"{family}{number}" if family else int(number or 0)
            result = (identity, target, bool(marker), status or "")
    print(result)
    return result


@dataclass(frozen=True)
class AgeSpec:
    """Activity age or live run timer shown at the top-right of one terminal.

    The driver sends only the absolute instant; the helper re-renders the text
    locally so the label ticks in place between tracker ticks.

    Attributes:
        since: The instant the label counts from, in epoch seconds — the run's
            start while ``running``, else the last file change.
        rgb: Text color (the notes app's metadata grey, or RUNNING yellow).
        running: True renders the ``12:34`` run timer instead of ``5m ago``.
        behind: Optional main checkout lag count, displayed left of the time.
        unpushed: Optional local-only commit count, displayed before the lag count.
        estimate_label: ACC local remaining-work forecast shown beside timed tasks.
        waiting_reset: True renders a negative countdown to ``since``.
        paused: True treats ``since`` as a fixed elapsed duration.
        antigravity_token: Exact launch to follow between status updates, if eligible.
        native_start: Unadjusted start of the published turn, in epoch seconds.
    """

    since: int
    rgb: tuple[int, int, int] = ACTIVITY_AGE_RGB
    running: bool = False
    waiting_reset: bool = False
    behind: int | None = None
    estimate_label: str = ""
    unpushed: int | None = None
    paused: bool = False
    antigravity_token: str = ""
    native_start: int = 0

    def text(self, now: float | None = None) -> str:
        """Render a timer or age with a numeric forecast and no diagnostic chatter.

        Parameters: self - received timer metadata; now - display time or None for the current clock.
        Returns: the rendered timer/age with optional Git counts and numeric forecast.
        """
        print(f"self={object.__repr__(self)} now={now}")
        if self.paused:
            token = format_run_timer(self.since)
        elif self.waiting_reset:
            moment = time.time() if now is None else float(now)
            token = f"-{format_run_timer(max(self.since - moment, 0))}"
        elif self.running:
            token = run_timer_text(self.since, now)
        else:
            token = activity_age_text(self.since, now)
        estimate = task_estimate_label({'task_time_estimate': {'status': 'estimated', 'label': self.estimate_label}})
        if token and estimate and (self.running or self.waiting_reset):
            token = f"{token} · {estimate}"
        result = format_age_with_commit_counts(token, self.unpushed, self.behind)
        print(result)
        return result


@dataclass(frozen=True)
class IndexSpec:
    """The workspace number shown in its own box at the top-left corner.

    The number is recomputed from live geometry on the helper's own poll (see
    :meth:`OutlineHelperApp._apply_indexes`), so it follows retiling and moves
    between workspaces without the tracker pushing anything.

    Attributes:
        number: 1-based row-major position of this terminal on its workspace.
        rgb: Text color.
    """

    number: int
    rgb: tuple[int, int, int] = INDEX_BADGE_RGB

    def text(self, now: float | None = None) -> str:
        """Return the badge text; static, so ``now`` is ignored."""
        del now
        return str(self.number) if self.number > 0 else ""


@dataclass(frozen=True)
class TagsSpec:
    """Catalog display names shown in their own box left of the age label.

    The tracker sends the joined names once; the helper paints them as a
    static string. An empty name list hides the box so it occupies no width.

    Attributes:
        names: Display names in the note's assignment order.
        rgb: Text color on the shared dark banner fill.
    """

    names: tuple[str, ...] = ()
    rgb: tuple[int, int, int] = INDEX_BADGE_RGB

    def text(self, now: float | None = None) -> str:
        """Return the joined tag label; static, so ``now`` is ignored."""
        del now
        return " · ".join(str(name).strip() for name in self.names if str(name).strip())


@dataclass(frozen=True)
class WorkflowProgressSpec:
    """A slim colored phase bar, anchored below the top-right titlebar."""

    tasks: tuple[WorkflowTask, ...]
    microsteps: tuple[WorkflowMicrostep, ...] = ()
    estimate_label: str = ""
    rgb: tuple[int, int, int] = (0xE8, 0xEC, 0xF4)
    awaiting_plan: bool = False
    awaiting_update: bool = False
    code_summaries: tuple[dict, ...] = ()
    ended: str = ""
    unreported: tuple[str, ...] = ()
    skip_reason: str = ""
    feature_estimates: dict | None = None
    loaded_skills: tuple[str, ...] = ()
    interaction_mode: str = ''
    interaction_state: str = ''
    task_pending: bool = False
    checkpoint_due: bool = False

    @property
    def progress(self) -> WorkflowProgress:
        """Build the measured workflow state used by both panel views.

        Parameters: self - workflow panel specification.
        Returns: measured phases, steps, and interaction state.
        """
        print(f"self={object.__repr__(self)}")
        result = WorkflowProgress(
            self.tasks, self.microsteps, ended=self.ended,
            unreported=self.unreported, skip_reason=self.skip_reason,
            interaction_mode=self.interaction_mode, interaction_state=self.interaction_state,
            task_pending=self.task_pending,
            checkpoint_due=self.checkpoint_due,
        )
        print(result)
        return result

    def text(self, now: float | None = None, *, details: bool = True) -> str:
        """Show measured progress with feature, stage and status descriptions.

        Parameters: self - progress specification; now - optional display time;
            details - whether to include stage copy, task descriptions, skips,
            and observed skills.
        Returns: the live headline alone or the expanded workflow text.
        """
        print(f"self={object.__repr__(self)} now={now} details={details}")
        if self.awaiting_plan and self.interaction_mode == 'question':
            result = 'Question answered' if self.interaction_state == 'complete' else 'Question'
        elif self.awaiting_plan:
            result = AWAITING_WORKFLOW_LABEL if self.awaiting_update else "Awaiting plan"
        else:
            progress = self.progress
            label = progress.label
            estimate_label = task_estimate_label({'task_time_estimate': {'status': 'estimated', 'label': self.estimate_label}})
            caption = f"{label} · {estimate_label}" if label and estimate_label else label
            result = caption
            if details:
                feature_lines = workflow_description_lines(progress, self.code_summaries, self.feature_estimates)
                if label == 'Complete' and feature_lines:
                    caption = ''
                skip_lines = [wrapped for line in progress.skipped_text.splitlines()
                              for wrapped in textwrap.wrap(line, width=64)]
                active_lines, rest = [], list(feature_lines)
                if rest and rest[0] and rest[0] not in ('Todo:', 'Completed:'):
                    active_lines = [rest.pop(0)]
                while rest and not rest[0]:
                    rest.pop(0)
                stage_lines = ['', 'Stages:',
                               *workflow_stage_text_lines(workflow_stage_segments(progress))]
                combined = [*active_lines, *stage_lines]
                if rest:
                    combined.extend(['', *rest])
                result = "\n".join([caption, *skip_lines, *combined]).strip('\n')
        if details and self.loaded_skills:
            result += '\n\n' + '\n'.join(textwrap.wrap(', '.join(self.loaded_skills), width=64))
        print(result)
        return result

    def rectangles(self, width: int, now: float | None = None) -> tuple[tuple[int, int, tuple[int, int, int]], ...]:
        """Lay out consolidated equal-width stages or one neutral startup strip.

        Parameters: self - progress specification; width - available bar pixels;
            now - animation time in seconds, or None for steady phase colors.
        Returns: disjoint offsets, widths and colors within the bar; each stage
            keeps its phase hue and only active stages flash toward white.
        """
        print(f"self={object.__repr__(self)} width={width} now={now}")
        if self.awaiting_plan:
            color = (92, 168, 255) if self.interaction_mode == 'question' else workflow_indicator_rgb(now) if self.awaiting_update else (48, 52, 64)
            result = ((0, width, color),) if width > 0 else ()
            print(result)
            return result
        progress = self.progress
        question = self.interaction_mode == 'question'
        segments = []
        for stage in workflow_stage_segments(progress):
            base = PHASE_RGB.get(stage.phase, (48, 52, 64))
            # Every stage keeps its phase hue in every status; only the
            # active stage flashes toward white, never to another hue.
            color = base if stage.status == "complete" else (
                (92, 168, 255) if question and stage.status == "in_progress" else (
                    workflow_active_flash_rgb(base, now) if stage.status == "in_progress" else workflow_dim_rgb(base)))
            segments.append((stage.phase, stage.stage, color))
        count = len(segments)
        if not count or width <= 0:
            print(())
            return ()
        gaps = [7 if segments[i][0] != segments[i + 1][0] else 2 for i in range(count - 1)]
        # Collapse gaps before blocks become too narrow; every pixel remains
        # bounded even when a large plan is shown in a small terminal.
        if width < count * 3 + sum(gaps):
            gaps = [min(1, gap) for gap in gaps]
        if width < count + sum(gaps):
            gaps = [0 for gap in gaps]
        usable = width - sum(gaps)
        rects = []
        inset = 0
        for index, (_, _, color) in enumerate(segments):
            left = usable * index // count + inset
            right = usable * (index + 1) // count + inset
            if right > left:
                rects.append((left, right - left, color))
            if index < len(gaps):
                inset += gaps[index]
        result = tuple(rects)
        print(result)
        return result


def workflow_description_lines(progress: WorkflowProgress, code_summaries: tuple[dict, ...],
                               feature_estimates: dict | None = None) -> list[str]:
    """Show the active feature, next actions and a compact completion history.

    Parameters: progress - measured phases and cycle rows; code_summaries - cached code descriptions;
        feature_estimates - current-feature local forecasts, or None.
    Returns: active feature text and bounded Todo/Completed previews with omitted counts.
    """
    print(f'progress={progress} code_summaries={code_summaries} feature_estimates={feature_estimates}')
    rows = [row for row in code_summaries if row.get('summary') and row.get('status') != 'skipped']
    docs = [(index, step) for index, step in enumerate(progress.microsteps, start=1)
            if step.phase == 'Write documentation']
    if len(docs) < 2 or dict(progress.tasks).get('Write documentation') == 'skipped':
        docs = []
    cycles = [s for s in progress.microsteps if s.phase == 'Write code' and s.stage in STAGE_LABELS]
    current = workflow_current_code_step(cycles) if progress.stage == 'Write code' else None
    numbers = workflow_feature_numbers(cycles, workflow_phase_order(progress.tasks))
    code_order = {f'{numbers[step.feature]}.2': index
                  for index, step in enumerate(progress.microsteps, start=1)
                  if step.phase == 'Write code' and step.stage == '3.2'}
    current_number = f'{numbers[current.feature]}.2' if current is not None else ''
    forecast = feature_estimates.get(current.feature) if isinstance(feature_estimates, dict) and current else None
    forecast_label = task_estimate_label({'task_time_estimate': forecast})
    suffix = f' · {forecast_label}' if forecast_label else ''
    active, todo, completed = [], [], []
    for row in rows:
        line = f"{row['number'].partition('.')[0]} · {row['summary']}"
        if row.get('status') == 'complete':
            completed.append((code_order.get(row['number'], 0), line))
        elif row['number'] == current_number:
            active.append(f"{numbers[current.feature]} · {row['summary']}{suffix}")
        else:
            todo.append(line)
    for index, step in docs:
        if step.status == 'complete':
            completed.append((index, step.action))
        elif step.status == 'pending':
            todo.append(step.action)
    result = [*active]
    if todo:
        result.extend(['', 'Todo:', *todo[:WORKFLOW_LIST_PREVIEW_LIMIT]])
        remaining = len(todo) - WORKFLOW_LIST_PREVIEW_LIMIT
        if remaining > 0:
            result.append(f'… {remaining} more pending')
    if completed:
        history = [line for _, line in reversed(sorted(completed, key=lambda entry: entry[0]))]
        counts = Counter(history)
        latest = list(dict.fromkeys(history))[:WORKFLOW_LIST_PREVIEW_LIMIT]
        result.extend(['', 'Completed:'])
        for line in reversed(latest):
            count = counts[line]
            result.append(f'{line} ×{count}' if count > 1 else line)
        earlier = len(completed) - sum(counts[line] for line in latest)
        if earlier:
            result.append(f'… {earlier} earlier completions')
    print(result)
    return result


def workflow_indicator_rgb(now: float | None) -> tuple[int, int, int]:
    """Blend active yellow from full opacity to 30% and back in three seconds.

    Parameters: now - animation time in seconds, or None for full opacity.
    Returns: yellow blended against the workflow panel's background.
    """
    print(f"now={now}")
    from math import cos, tau

    alpha = 1.0 if now is None else 0.3 + 0.7 * (1 + cos(tau * (now % 3.0) / 3.0)) / 2
    # X11 child-window opacity is ignored by Mutter. Blend the segment's
    # pixels directly so the caption and completed blocks remain steady.
    result = tuple(round(bg + (fg - bg) * alpha)
                   for bg, fg in zip(BANNER_BG_RGB, (255, 198, 79)))
    print(result)
    return result


def workflow_active_flash_rgb(base: tuple[int, int, int], now: float | None) -> tuple[int, int, int]:
    """Flash a phase color briefly toward white on the shared three-second wave.

    Parameters: base - the phase's steady RGB; now - animation time in seconds, or None for no flash.
    Returns: the phase RGB lightened toward white while its step is in progress.
    """
    print(f"base={base} now={now}")
    from math import cos, tau

    if now is None:
        result = base
    else:
        wave = (1 + cos(tau * (now % 3.0) / 3.0)) / 2
        result = tuple(round(channel + (255 - channel) * 0.85 * wave) for channel in base)
    print(result)
    return result


def workflow_dim_rgb(base: tuple[int, int, int], alpha: float = 0.35) -> tuple[int, int, int]:
    """Dim a phase color toward the banner background without changing its hue.

    Parameters: base - the phase's steady RGB; alpha - retained intensity from 0 to 1.
    Returns: the phase RGB blended toward the banner background for pending or skipped steps.
    """
    print(f"base={base} alpha={alpha}")
    result = tuple(round(bg + (channel - bg) * alpha) for bg, channel in zip(BANNER_BG_RGB, base))
    print(result)
    return result
