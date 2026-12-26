"""scripts/acc_model_status_bar.py — read slice.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from acc_logging_utils import get_logger, log_call
from acc_token_usage import (
    active_harness_rates,
    build_published_harness_rates,
    format_compact_tokens,
)
from codex_accounts import REGISTRY_NAME




def read_model_status_payload(path: Path | None = None) -> dict[str, Any]:
    """Load the published payload, returning an empty document when missing.
    Parameters: path - optional publication path.
    Returns: the published document with default fields.
    """
    print(f"path={path}", file=sys.stderr)
    target = path or payload_path()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.debug("model status payload unreadable path=%s: %s", target, exc)
        result = empty_payload()
        print("result=<empty publication>", file=sys.stderr)
        return result
    if not isinstance(raw, dict):
        result = empty_payload()
        print("result=<empty publication>", file=sys.stderr)
        return result
    raw.setdefault("providers", [])
    raw.setdefault("harness_rates", [])
    raw.setdefault("codex_instance_count", 1)
    raw.setdefault("total_live", 0)
    raw.setdefault("total_running", 0)
    print("result=<redacted publication>", file=sys.stderr)
    return raw


def registered_codex_instance_ids(state_dir: Path | None = None) -> frozenset[int]:
    """Read the Codex accounts without creating or changing the registry.

    Parameters: state_dir - optional tracker directory containing the registry.
    Returns: registered login ids, empty when the registry is unavailable.
    """
    print(f"state_dir={state_dir}")
    path = (state_dir or payload_path().parent) / REGISTRY_NAME
    try:
        rows = json.loads(path.read_text(encoding="utf-8")).get("instances")
    except (OSError, ValueError, AttributeError):
        rows = None
    result = frozenset(
        int(row["id"]) for row in rows
        if isinstance(row, dict) and str(row.get("id") or "").isdecimal()
    ) if isinstance(rows, list) else frozenset()
    print(result)
    return result


def registered_codex_instance_count(state_dir: Path | None = None) -> int:
    """Count registered accounts for the taskbar CX color gradient.

    Parameters: state_dir - optional tracker directory containing the registry.
    Returns: the number of registered Codex logins, at least one.
    """
    print(f"state_dir={state_dir}")
    result = max(1, len(registered_codex_instance_ids(state_dir)))
    print(result)
    return result


def announcements_muted(state_dir: Path | None = None) -> bool:
    """Read the engine's effective mute setting for ACC's taskbar projection.

    Parameters: state_dir - shared ACC directory supplied to speech delegation.
    Returns: whether the TTS environment or persisted settings mute announcements.
    """
    print(f"state_dir={state_dir}")
    truthy = {"1", "true", "yes", "y", "on", "shutdown", "poweroff"}
    for name in ("ATTS_SILENT", "ACC_SILENT"):
        value = os.environ.get(name, "").strip()
        if value:
            result = value.lower() in truthy
            print(result)
            return result
    configured = os.environ.get("ATTS_STATE_DIR", "").strip()
    primary = Path(configured) if configured else (state_dir or payload_path().parent)
    legacy = Path.home() / ".local/state/codex-agent-tracker"
    for directory in (primary, legacy):
        try:
            value = (directory / "silent").read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if value:
            result = value.lower() in truthy
            print(result)
            return result
    print(False)
    return False


@log_call(logger)
def publish_model_status(
    entries: Iterable[Any],
    registry_rows: Iterable[dict[str, Any]],
    *,
    now: datetime | None = None,
    state_dir: Path | None = None,
    worktree_for: Callable[[str], str] | None = None,
    home: Path | None = None,
    harness_rates: list[dict[str, object]] | None = None,
) -> dict[str, Any]:
    """Build and write the dock indicator payload for one monitor tick.

    Parameters: entries - status rows for live agent terminals.
        registry_rows: ACC session registry rows.
        now: Reference clock.
        state_dir: Tracker state directory owning the payload file.
        worktree_for: Optional live pane-cwd probe (unused by the monitor tick).
        home: CLI history root for per-harness tok/s; defaults via
            :func:`acc_token_usage.resolve_usage_home`.
        harness_rates: Latest background rates; None retains synchronous collection.

    Returns: The payload document that was written.
    """
    print(f"entries={object.__repr__(entries)} registry_rows={object.__repr__(registry_rows)} now={now} state_dir={state_dir} worktree_for={worktree_for} home={home} harness_rates={harness_rates}")
    registry_rows = list(registry_rows)
    reference = now or datetime.now(timezone.utc)
    rates = (build_published_harness_rates(home=home, now=reference, state_dir=state_dir)
             if harness_rates is None else harness_rates)
    payload = build_model_status_payload(
        entries,
        registry_rows,
        now=reference,
        worktree_for=worktree_for,
        harness_rates=rates,
        codex_instance_count=registered_codex_instance_count(state_dir),
    )
    payload["announcements_muted"] = announcements_muted(state_dir)
    write_model_status_payload(payload, path=payload_path(state_dir), registry_rows=registry_rows)
    print(payload)
    return payload


def render_plain(payload: dict[str, Any], *, now: datetime | None = None) -> str:
    """Render a published payload as human-readable console text.

    Live rows with a known run start show the compact ACC clock instead of the
    word ``RUNNING``. Footer counts still say ``N running / M live``.

    Parameters: payload - published document; now - optional UTC clock.
    Returns: the multiline console view.
    """
    print(f"payload=<redacted> now={now}", file=sys.stderr)
    providers = payload.get("providers") or []
    lines: list[str] = []
    rate_bits: list[str] = []
    for row in active_harness_rates(payload.get("harness_rates") or []):
        value = row.get("tokens_per_second")
        label = str(row.get("label") or row.get("kind") or "?")
        per_min = row.get("tokens_per_minute")
        per_hour = row.get("tokens_per_hour")
        minute = "n/a" if per_min is None else format_compact_tokens(per_min)
        hour = "n/a" if per_hour is None else format_compact_tokens(per_hour)
        rate_bits.append(
            f"{label} {format_compact_tokens(value or 0)}/s {minute}/min {hour}/h"
        )
    if rate_bits:
        lines.append("Rates: " + "  ".join(rate_bits))
    if not providers:
        lines.append("No agent terminals are running.")
    for provider in providers:
        lines.append(
            f"{provider.get('label', '?')}: {provider.get('running', 0)} running "
            f"/ {provider.get('live', 0)} live"
        )
        for agent in provider.get("agents") or []:
            branch = agent.get("branch") or ""
            where = agent.get("worktree") or ""
            suffix = f" [{branch}]" if branch else ""
            project_tag = str(agent.get("project_tag") or "").strip()
            tag = f"{project_tag} " if project_tag else ""
            label = format_agent_phase_label(agent, now=now)
            lines.append(f"  {tag}{label:<12} {agent.get('title', '')}")
            if where:
                lines.append(f"               {where}{suffix}")
    result = "\n".join(lines)
    print("result=<redacted status>", file=sys.stderr)
    return result
