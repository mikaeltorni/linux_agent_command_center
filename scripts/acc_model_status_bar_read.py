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
    result = acc_native.call(logger, "model_read", path=str(path or payload_path()), now=_model_clock(None))
    print("result=<redacted publication>", file=sys.stderr)
    return result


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
    print(f"entries={object.__repr__(entries)} registry_rows={object.__repr__(registry_rows)} now={now} state_dir={state_dir} worktree_for={worktree_for} home={home} harness_rates=<private>")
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
    print("result=<private publication>")
    return payload


def render_plain(payload: dict[str, Any], *, now: datetime | None = None) -> str:
    """Render a published payload as human-readable console text.

    Live rows with a known run start show the compact ACC clock instead of the
    word ``RUNNING``. Footer counts still say ``N running / M live``.

    Parameters: payload - published document; now - optional UTC clock.
    Returns: the multiline console view.
    """
    print(f"payload=<redacted> now={now}", file=sys.stderr)
    result = acc_native.call(logger, "model_text", payload=payload, now=_model_clock(now))
    print("result=<redacted status>", file=sys.stderr)
    return result
