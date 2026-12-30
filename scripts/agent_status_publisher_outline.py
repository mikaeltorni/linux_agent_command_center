"""agent_status_publisher.py — outline sync adapter and applying outlines from entries.
"""
from __future__ import annotations
import json
import os
import sys

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from acc_logging_utils import get_logger, log_call
from agent_activity_age import (
    TASK_COLORS,
    ActivityAgeBanner,
    activity_age_text,
    activity_ages_for_entries,
)
from agent_note_tags import note_tags_for_entries
from agent_workflow_status import assigned_workflow_path
from agent_phase_resolve import (
    PHASE_DONE,
    PHASE_DRAFT,
    PHASE_ATTN,
    DEFAULT_IDLE_DONE_THRESHOLD_SECONDS,
    DEFAULT_INACTIVE_DONE_SECONDS,
    LifecycleDecision,
    PHASE_INTERRUPTED,
    PHASE_RUNNING,
    PHASE_STOPPED,
    POSITIVE_RUN_EVIDENCE_REASONS,
    REASON_RECENT_PANE_ACTIVITY,
    codex_footer_elapsed_seconds,
    codex_footer_reasoning_effort,
    live_text_box_present,
    live_text_box_has_draft,
    pane_has_active_goal,
    pane_completed_footer,
    resolve_last_activity_at,
    require_task_start,
    strip_live_text_box_draft,
)
from kitty_background_logo import BackgroundLogoStyle, KittyBackgroundLogoSync
from kitty_outline import (
    KittyOutlineSync,
    OutlineNoteInput,
    outline_notes_from_status_entries,
    resolve_kitty_targets_for_tmux,
)
from rate_limit_timer import (
    codex_weekly_restrictions,
    is_rate_limit_error,
    provider_quota_exhausted,
    read_status as read_rate_limit_status,
    terminal_banners_for_entries,
    timer_for_kind,
    window_phase,
)
from codex_accounts import preferred_codex_instance, selected_instance_id
import codex_failover




class _OutlineLoggerAdapter:
    """Adapt stdlib logger to the ``info/warn/error(source, **params)`` facade."""

    def info(self, source: str, **params: Any) -> None:
        """Forward an informational outline event to the module logger.

        Parameters: source - event source label; params - structured log metadata.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} source={source} params={params}")
        logger.info("%s %s", source, params)
        print(None)

    def warn(self, source: str, **params: Any) -> None:
        """Forward an outline warning to the module logger.

        Parameters: source - event source label; params - structured log metadata.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} source={source} params={params}")
        logger.warning("%s %s", source, params)
        print(None)

    def error(self, source: str, **params: Any) -> None:
        """Forward an outline error to the module logger.

        Parameters: source - event source label; params - structured log metadata.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} source={source} params={params}")
        logger.error("%s %s", source, params)
        print(None)


_background_logo_sync: KittyBackgroundLogoSync | None = None


def get_default_background_logo_sync() -> KittyBackgroundLogoSync:
    """Return the process-wide Kitty background logo sync, creating it on first use.

    Parameters: none.
    Returns: the process-wide KittyBackgroundLogoSync instance.
    """
    print("parameters=none")
    global _background_logo_sync
    if _background_logo_sync is None:
        _background_logo_sync = KittyBackgroundLogoSync()
    result = _background_logo_sync
    print(object.__repr__(result))
    return result


def _outline_metadata_for_entries(
    live: list[AgentStatusEntry],
    workflow_by_tmux: Mapping[str, dict[str, Any]],
) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """Build phase, tmux and workflow metadata for live outline sessions.

    Parameters: live - entries with live tmux sessions; workflow_by_tmux - registry rows by tmux name.
    Returns: phases, note_tmux and workflow_projects mappings keyed by outline id.
    """
    print(f"live={object.__repr__(live)} workflow_by_tmux={object.__repr__(workflow_by_tmux)}")
    phases: dict[str, str] = {}
    note_tmux: dict[str, str] = {}
    workflow_projects: dict[str, str] = {}
    for entry in live:
        outline_id = (entry.note_id or entry.tmux_name or entry.key).strip()
        if not outline_id:
            continue
        phases[outline_id] = window_phase(entry.phase, entry.provider_exhausted, entry.idle_phase)
        if entry.tmux_name:
            note_tmux[outline_id] = entry.tmux_name
        if entry.project_path:
            row = workflow_by_tmux.get(entry.tmux_name, {})
            plan = assigned_workflow_path(row) if row.get("project_path") == entry.project_path else None
            workflow_projects[outline_id] = str(plan) if plan else entry.project_path
    result = (phases, note_tmux, workflow_projects)
    print(result)
    return result


def _resolve_kitty_targets(note_tmux: Mapping[str, str]) -> list[Any] | None:
    """Resolve Kitty remote-control targets for live outline sessions.

    Parameters: note_tmux - outline id to live tmux session name.
    Returns: resolved target list, or None when resolution failed.
    """
    print(f"note_tmux={note_tmux}")
    try:
        result: list[Any] | None = resolve_kitty_targets_for_tmux(note_tmux)
    except Exception as exc:
        logger.warning("kitty targets unavailable: %s", exc)
        print(None)
        return None
    print(object.__repr__(result))
    return result


def _sync_background_logos(
    entries: list[AgentStatusEntry],
    targets: list[Any] | None,
) -> None:
    """Sync task-category-tinted faint harness logos for live status entries.

    Parameters: entries - live status entries with tmux sessions; targets - resolved Kitty targets or None.
    Returns: None.
    """
    print(f"entries={object.__repr__(entries)} targets={object.__repr__(targets)}")
    styles: dict[str, BackgroundLogoStyle] = {}
    for entry in entries:
        outline_id = (entry.note_id or entry.tmux_name or entry.key).strip()
        if not outline_id:
            continue
        kind = (entry.kind or "").strip() or "generic"
        category = str(entry.category or "").strip()
        styles[outline_id] = BackgroundLogoStyle(kind=kind, category=category)
    print(f"styles={styles}")
    try:
        syncer = get_default_background_logo_sync()
        syncer.sync(styles=styles, targets=targets or [])
    except Exception as exc:
        logger.warning("background logo sync failed: %s", exc)
    print(None)


def _acknowledged_completions(state_dir: Path | None) -> dict[str, str]:
    """Read completions already marked read in model-status-unread.json.

    Parameters: state_dir - tracker state directory, or None to use the default state path.
    Returns: mapping of session/tmux key to acknowledged completion ISO timestamp.
    """
    print(f"state_dir={state_dir}", file=sys.stderr)
    base = state_dir
    if base is None:
        env_dir = os.environ.get("ACC_TRACKER_STATE_DIR", "").strip()
        base = Path(env_dir) if env_dir else Path.home() / ".local" / "state" / "codex-agent-tracker"
    unread_file = base / "model-status-unread.json"
    result: dict[str, str] = {}
    try:
        raw = json.loads(unread_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print(result, file=sys.stderr)
        return result
    if isinstance(raw, list):
        for item in raw:
            if not (isinstance(item, list) and len(item) == 2 and isinstance(item[1], dict)):
                continue
            key = str(item[0] or "").strip()
            meta = item[1]
            completed_at = str(meta.get("completedAt") or "").strip()
            if key and completed_at and meta.get("unread") is False:
                result[key] = completed_at
    print(result, file=sys.stderr)
    return result


def _completion_marked_read(entry: AgentStatusEntry, acknowledged: Mapping[str, str]) -> bool:
    """Return whether an entry's current completion has already been marked read.

    Parameters: entry - finished status entry; acknowledged - read completion timestamps by key.
    Returns: True when the entry's ready_completed_at matches a read acknowledgement.
    """
    print(f"entry={entry.key} acknowledged={len(acknowledged)}", file=sys.stderr)
    if entry.ready_completed_at is None or not acknowledged:
        print(False, file=sys.stderr)
        return False
    completed_iso = entry.ready_completed_at.isoformat()
    for ident in (entry.key, entry.tmux_name, entry.note_id):
        cleaned = str(ident or "").strip()
        if cleaned and acknowledged.get(cleaned) == completed_iso:
            print(True, file=sys.stderr)
            return True
    print(False, file=sys.stderr)
    return False


@log_call(logger)
def apply_outlines_from_entries(
    entries: list[AgentStatusEntry],
    *,
    outline_sync: KittyOutlineSync | None = None,
    registry_rows: list[dict[str, Any]] | None = None,
    quota: Mapping[str, Any] | None = None,
    state_dir: Path | None = None,
) -> dict[str, str]:
    """Apply Kitty edge outlines for published status entries.

    Parameters: entries - latest live status rows; outline_sync - optional test syncer;
        registry_rows - rows for notes and session-specific workflow plans; quota - optional status-poller snapshot;
        state_dir - optional tracker state directory for reading model-status-unread.json.
    Returns: outline fingerprints keyed by outline identity.
    """
    print(
        f"entries={object.__repr__(entries)} outline_sync={outline_sync} "
        f"registry_rows={object.__repr__(registry_rows)} quota={object.__repr__(quota)} state_dir={state_dir}",
        file=sys.stderr,
    )
    _result = _apply_outlines_from_entries_impl(
        entries, outline_sync=outline_sync, registry_rows=registry_rows, quota=quota, state_dir=state_dir,
    )
    print(_result, file=sys.stderr)
    return _result

def _apply_outlines_from_entries_impl(
    entries: list[AgentStatusEntry],
    *,
    outline_sync: KittyOutlineSync | None = None,
    registry_rows: list[dict[str, Any]] | None = None,
    quota: Mapping[str, Any] | None = None,
    state_dir: Path | None = None,
) -> dict[str, str]:
    """Apply Kitty edge outlines for published status entries.

    Parameters: entries - latest live status rows; outline_sync - optional test syncer;
        registry_rows - rows for notes and session-specific workflow plans; quota - optional status-poller snapshot;
        state_dir - optional tracker state directory for reading model-status-unread.json.
    Returns: outline fingerprints keyed by outline identity.
    """
    print(f"entries={object.__repr__(entries)} outline_sync={outline_sync} registry_rows={object.__repr__(registry_rows)} quota={object.__repr__(quota)} state_dir={state_dir}")
    syncer = outline_sync or _get_outline_sync()
    live = [e for e in entries if (e.tmux_name or "").strip()]
    rows = worktree_annotated_rows(live)
    notes = outline_notes_from_status_entries(rows)
    workflow_by_tmux = {
        str(row.get("tmux_name") or "").strip(): row for row in registry_rows or ()
    }
    # Antigravity quota windows are scoped per model pool, so the terminal
    # banner needs the same session model the status bar displays.
    for row in rows:
        reg_row = workflow_by_tmux.get(str(row.get("tmux_name") or "").strip())
        if reg_row is not None and not str(row.get("model") or "").strip():
            row["model"] = _session_model_for_quota(None, reg_row)
    phases, note_tmux, workflow_projects = _outline_metadata_for_entries(live, workflow_by_tmux)
    targets = _resolve_kitty_targets(note_tmux)
    try:
        failover_targets = codex_failover.failover_targets_by_outline_id(
            [workflow_by_tmux[name] for name in note_tmux.values() if name in workflow_by_tmux],
            status=quota,
        )
        banners = terminal_banners_for_entries(
            rows, status=quota, failover_targets=failover_targets,
            preferred_codex=preferred_codex_instance(),
        )
    except Exception as exc:  # pragma: no cover - defensive boundary
        logger.warning("terminal banners unavailable: %s", exc)
        banners = {}
    try:
        ages = activity_ages_for_entries(rows)
    except Exception as exc:  # pragma: no cover - defensive boundary
        logger.warning("activity ages unavailable: %s", exc)
        ages = {}
    try:
        tags = note_tags_for_entries(rows, registry_rows=registry_rows)
    except Exception as exc:  # pragma: no cover - defensive boundary
        logger.warning("note tags unavailable: %s", exc)
        tags = {}
    acknowledged = _acknowledged_completions(state_dir)
    try:
        result = syncer.sync(
            notes=notes,
            phases=phases,
            note_tmux=note_tmux,
            targets=targets,
            rate_limit_timers=banners,
            activity_ages=ages,
            note_tags=tags,
            workflow_projects=workflow_projects,
            completion_ids={
                (e.note_id or e.tmux_name or e.key).strip(): e.ready_completed_at.isoformat()
                for e in live
                if e.phase == PHASE_DONE
                and e.ready_completed_at is not None
                and not _completion_marked_read(e, acknowledged)
            },
            drafts={
                (e.note_id or e.tmux_name or e.key).strip(): bool(
                    getattr(e, "has_draft", False) or e.phase == PHASE_DRAFT
                )
                for e in live if (e.note_id or e.tmux_name or e.key).strip()
            },
        )
    except Exception as exc:  # pragma: no cover - defensive boundary
        logger.warning("outline apply failed: %s", exc)
        result = {}
    _sync_background_logos(live, targets)
    print(result)
    return result


_last_model_status_payload: dict[str, Any] | None = None


@log_call(logger)
def publish_model_status_bar(
    entries: list[AgentStatusEntry],
    registry_rows: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    state_dir: Path | None = None,
    harness_rates: list[dict[str, object]] | None = None,
) -> dict[str, Any] | None:
    """Publish the provider-grouped dock indicator payload (best effort).

    The optional model status bar extension reads this document; a failure here
    must never break lifecycle publishing or outlines, so every error is logged
    and swallowed.

    Parameters: entries - status rows for this tick;
        registry_rows - ACC session registry rows;
        now - Reference clock;
        state_dir - Tracker state directory owning the payload file;
        harness_rates - Optional rates already collected outside lifecycle publication.
    Returns: the published payload dict, or None when publication failed.
    """
    print(f"entries={object.__repr__(entries)} registry_rows={object.__repr__(registry_rows)} now={now} state_dir={state_dir} harness_rates={harness_rates}")
    global _last_model_status_payload
    result: dict[str, Any] | None = None
    try:
        from acc_model_status_bar import publish_model_status

        result = publish_model_status(entries, registry_rows, now=now, state_dir=state_dir,
                                      harness_rates=harness_rates)
        _last_model_status_payload = result
    except Exception as exc:  # noqa: BLE001 - indicator payload is best effort
        logger.warning("model status bar publish failed: %s", exc)
    print(object.__repr__(result))
    return result
