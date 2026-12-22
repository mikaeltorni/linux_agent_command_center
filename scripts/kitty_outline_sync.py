"""Focused sibling module of kitty_outline.py (kitty_outline_sync).
"""
from __future__ import annotations
import sys

import shutil
import subprocess
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any, TextIO




def _log(logger: Any, level: str, source: str, **params: Any) -> None:
    """Best-effort log through the centralized logger facade."""
    if logger is None:
        return
    sink = getattr(logger, level, None)
    if callable(sink):
        try:
            sink(source, **params)
        except Exception:  # pragma: no cover - logging must never raise
            return


def sync_kitty_outlines(
    *,
    notes: Sequence[OutlineNoteInput],
    phases: Mapping[str, str],
    applied: Mapping[str, str] | None = None,
    targets: Sequence[KittyOutlineTarget] | None = None,
    rate_limited: Collection[str] | None = None,
    focused_note_ids: Collection[str] | None = None,
    border_hidden_ids: Collection[str] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    which: Callable[[str], str | None] | None = None,
    listen_on: str | None = DEFAULT_KITTY_LISTEN_ON,
    logger: Any = None,
) -> dict[str, str]:
    """Apply/update/clear edge outlines for the current In Progress set.

    Thin wrapper delegating to _sync_kitty_outlines_impl.
    Parameters: notes, phases, applied, targets, rate_limited, focused_note_ids, border_hidden_ids, run, which, listen_on, logger.
    Returns: the _sync_kitty_outlines_impl result.
    """
    print(f"notes={notes}, phases={phases}, applied={applied}, targets={targets}, rate_limited={rate_limited}, focused_note_ids={focused_note_ids}, border_hidden_ids={border_hidden_ids}, run={run}, which={which}, listen_on={listen_on}, logger={logger}", file=sys.stderr)
    _result = _sync_kitty_outlines_impl(notes=notes, phases=phases, applied=applied, targets=targets, rate_limited=rate_limited, focused_note_ids=focused_note_ids, border_hidden_ids=border_hidden_ids, run=run, which=which, listen_on=listen_on, logger=logger)
    print(_result, file=sys.stderr)
    return _result

def _sync_kitty_outlines_impl(
    *,
    notes: Sequence[OutlineNoteInput],
    phases: Mapping[str, str],
    applied: Mapping[str, str] | None = None,
    targets: Sequence[KittyOutlineTarget] | None = None,
    rate_limited: Collection[str] | None = None,
    focused_note_ids: Collection[str] | None = None,
    border_hidden_ids: Collection[str] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    which: Callable[[str], str | None] | None = None,
    listen_on: str | None = DEFAULT_KITTY_LISTEN_ON,
    logger: Any = None,
) -> dict[str, str]:
    """Apply/update/clear edge outlines for the current In Progress set.

    Safe for the agent-monitor background thread: subprocess failures are
    logged and never re-raised to the caller.

    Parameters: notes - monitored notes; phases - lifecycle phase by note id;
        applied - successful fingerprints; targets - resolved windows or None for environment matching;
        rate_limited - ids for quota borders; focused_note_ids - ids with focus cues;
        border_hidden_ids - ids with hidden native borders; run - process runner;
        which - executable lookup; listen_on - fallback Kitty address; logger - diagnostic sink.
    Returns: successful fingerprints for the next poll, leaving failures eligible for retry.
    """
    print(f"notes={object.__repr__(notes)} phases={phases} applied={applied} targets={object.__repr__(targets)} "
          f"rate_limited={rate_limited} focused_note_ids={focused_note_ids} border_hidden_ids={border_hidden_ids} "
          f"run={run} which={which} listen_on={listen_on} logger={object.__repr__(logger)}")
    previous = dict(applied or {})
    executable_lookup = which or shutil.which
    kitty = executable_lookup("kitty")
    if not kitty:
        _log(logger, "warn", "kitty_outline.py:sync_no_kitty")
        print(previous)
        return previous

    # Only outline In Progress notes that the monitor has linked to a live
    # agent (present in ``phases``). Unlinked rows clear on the next plan.
    desired: dict[str, OutlineColor] = {}
    limited_ids = set(rate_limited or ())
    focused_ids = set(focused_note_ids or ())
    hidden_ids = set(border_hidden_ids or ())
    for note in notes:
        note_id = (note.note_id or "").strip()
        if not note_id or note_id not in phases:
            continue
        desired[note_id] = resolve_outline_color(
            note.project_color,
            phases.get(note_id),
            rate_limited=note_id in limited_ids,
            focused=note_id in focused_ids,
        )

    targets_by_note: dict[str, list[KittyOutlineTarget]] = {}
    for target in targets or ():
        targets_by_note.setdefault(target.note_id, []).append(target)

    plan = plan_outline_sync(
        desired=desired, applied=previous, border_hidden_ids=hidden_ids
    )
    next_applied = dict(previous)
    # Live callers pass ``targets`` (possibly empty). Only use the env-match
    # fallback when targets was omitted entirely (unit tests / direct harness).
    allow_env_fallback = targets is None

    for note_id in plan.to_clear:
        note_targets = list(targets_by_note.get(note_id) or [])
        if not note_targets:
            if allow_env_fallback:
                note_targets = previous_targets_fallback(note_id, listen_on)
            else:
                # No real socket to hit — drop applied state without spam.
                next_applied.pop(note_id, None)
                _log(
                    logger,
                    "info",
                    "kitty_outline.py:outline_cleared",
                    note_id=note_id,
                    reason="no_target",
                )
                continue
        # Skip known-dead shared default when a real listen was never resolved.
        note_targets = [
            t
            for t in note_targets
            if (t.listen_on or "").strip()
            and not (
                (t.listen_on or "").strip() == DEFAULT_KITTY_LISTEN_ON
                and not (t.window_id or "").strip()
                and not t.platform_window_id
            )
        ]
        if not note_targets:
            next_applied.pop(note_id, None)
            continue
        spec = build_outline_spec(note_id, None)
        ok = _run_outline_for_note(
            spec,
            kitty=kitty,
            note_targets=note_targets,
            fallback_listen_on=None if not allow_env_fallback else listen_on,
            run=run,
            logger=logger,
        )
        if ok:
            next_applied.pop(note_id, None)
            _log(
                logger,
                "info",
                "kitty_outline.py:outline_cleared",
                note_id=note_id,
            )

    for note_id, color in plan.to_apply.items():
        hidden = note_id in hidden_ids
        spec = (
            build_outline_spec(note_id, None, preserve_spacing=True)
            if hidden else build_outline_spec(note_id, color)
        )
        note_targets = list(targets_by_note.get(note_id) or [])
        if not note_targets:
            if allow_env_fallback:
                note_targets = previous_targets_fallback(note_id, listen_on)
            else:
                # Frames are the primary outline; missing kitty remote is idle.
                _log(
                    logger,
                    "info",
                    "kitty_outline.py:outline_no_target",
                    note_id=note_id,
                )
                continue
        # Prefer targets that look like real per-process listen sockets.
        real_targets = [
            t
            for t in note_targets
            if (t.listen_on or "").strip()
            and (t.listen_on or "").strip() != DEFAULT_KITTY_LISTEN_ON
        ]
        if real_targets:
            note_targets = real_targets
        elif not allow_env_fallback:
            # Live path: refuse the shared dead default that always connection-refuses.
            _log(
                logger,
                "info",
                "kitty_outline.py:outline_skip_dead_default_listen",
                note_id=note_id,
            )
            continue
        ok = _run_outline_for_note(
            spec,
            kitty=kitty,
            note_targets=note_targets,
            fallback_listen_on=None if not allow_env_fallback else listen_on,
            run=run,
            logger=logger,
        )
        if ok:
            fingerprint = color.fingerprint()
            if hidden:
                fingerprint = f"{fingerprint}:native-hidden"
            next_applied[note_id] = fingerprint
            _log(
                logger,
                "info",
                "kitty_outline.py:outline_applied",
                note_id=note_id,
                color_source=color.source,
                hex_rgb=color.hex_rgb,
                css_hex=color.css_hex,
                opacity=color.opacity,
                native_border_hidden=hidden,
                target_count=len(note_targets),
                platform_window_ids=[
                    t.platform_window_id for t in note_targets if t.platform_window_id
                ],
            )

    print(next_applied)
    return next_applied


def previous_targets_fallback(
    note_id: str, listen_on: str | None
) -> list[KittyOutlineTarget]:
    """Env-match fallback target when no tmux/Kitty window id is known."""
    return [
        KittyOutlineTarget(
            note_id=note_id,
            listen_on=(listen_on or DEFAULT_KITTY_LISTEN_ON),
            window_id="",  # triggers env: match
            platform_window_id=0,
            kitty_pid=0,
        )
    ]
