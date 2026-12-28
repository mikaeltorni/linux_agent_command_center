"""scripts/acc_model_status_bar.py — payload slice.
"""
from __future__ import annotations
import sys


import fcntl
import json
import os
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from acc_logging_utils import get_logger, log_call




@log_call(logger)
def build_model_status_payload(
    entries: Iterable[Any],
    registry_rows: Iterable[dict[str, Any]],
    *,
    now: datetime | None = None,
    worktree_for: Callable[[str], str] | None = None,
    harness_rates: list[dict[str, Any]] | None = None,
    codex_instance_count: int = 1,
) -> dict[str, Any]:
    """Group live agent status rows by provider for the dock indicator.

    Parameters: entries - lifecycle objects or published snapshot rows;
        registry_rows - ACC sessions owning display metadata; now - reference
        clock; worktree_for - optional live pane cwd probe (defaults to the
        registered project path); harness_rates - optional per-harness token
        rates; codex_instance_count - registered ChatGPT accounts for CX colors.
    Returns: A JSON-ready document with ``providers`` (each holding ``agents``),
        ``harness_rates``, ``total_live``, ``total_running``, and the lifecycle observation time.
    """
    print(
        f"entries={object.__repr__(entries)} registry_rows={object.__repr__(registry_rows)} now={now} "
        f"worktree_for=<callback> harness_rates={object.__repr__(harness_rates)} "
        f"codex_instance_count={codex_instance_count}",
        file=sys.stderr,
    )
    _result = _build_model_status_payload_impl(entries, registry_rows, now=now, worktree_for=worktree_for, harness_rates=harness_rates, codex_instance_count=codex_instance_count)
    print(object.__repr__(_result), file=sys.stderr)
    return _result

def _build_model_status_payload_impl(
    entries: Iterable[Any],
    registry_rows: Iterable[dict[str, Any]],
    *,
    now: datetime | None = None,
    worktree_for: Callable[[str], str] | None = None,
    harness_rates: list[dict[str, Any]] | None = None,
    codex_instance_count: int = 1,
) -> dict[str, Any]:
    """Group live agent status rows by provider for the dock indicator.

    Parameters: entries - lifecycle objects or published snapshot rows;
        registry_rows - ACC sessions owning display metadata; now - reference
        clock; worktree_for - optional live pane cwd probe (defaults to the
        registered project path); harness_rates - optional per-harness token
        rates; codex_instance_count - registered ChatGPT accounts for CX colors.
    Returns: A JSON-ready document with ``providers`` (each holding ``agents``),
        ``harness_rates``, ``total_live``, ``total_running``, and the lifecycle observation time.
    """
    print(f"entries={object.__repr__(entries)} registry_rows={object.__repr__(registry_rows)} now={now} worktree_for=<callback> harness_rates=<private> codex_instance_count={codex_instance_count}")
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    registry_list = list(registry_rows or [])
    registry = _registry_by_tmux(registry_list)
    workspaces, project_tags = project_maps_for_registry(registry_list)
    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for entry in entries or []:
        row = _row_as_dict(entry)
        if not row:
            continue
        tmux_name = str(row.get("tmux_name") or "").strip()
        registry_entry = registry.get(tmux_name, {})
        agent = _agent_row(
            row,
            registry_entry,
            worktree_for=worktree_for,
            workspaces=workspaces,
            project_tags=project_tags,
        )
        if agent["kind"]:
            pairs.append((agent, registry_entry))
    _present_rows(pairs, reference)
    grouped: dict[str, list[dict[str, Any]]] = {}
    for agent, _ in pairs:
        grouped.setdefault(agent["kind"], []).append(agent)

    providers: list[dict[str, Any]] = []
    total_live = 0
    total_running = 0
    for kind in sorted(grouped, key=lambda item: (_PROVIDER_ORDER.get(item, len(PROVIDERS)), item)):
        agents = sorted(
            grouped[kind],
            key=lambda agent: (agent["phase"] not in RUNNING_PHASES, agent["title"].lower()),
        )
        running = sum(1 for agent in agents if agent["phase"] in RUNNING_PHASES)
        attention = sum(1 for agent in agents if agent["phase"] in ATTENTION_PHASES)
        meta = provider_meta(kind)
        providers.append(
            {
                "kind": kind,
                "label": meta["label"],
                "icon": meta["icon"],
                "live": len(agents),
                "running": running,
                "attention": attention,
                "worktree_count": len({root for agent in agents for root in agent["worktrees"]}),
                "agents": agents,
            }
        )
        total_live += len(agents)
        total_running += running
    observed_at = reference.astimezone(timezone.utc).isoformat()
    payload = {
        "updated_at": observed_at,
        "lifecycle_observed_at": observed_at,
        "providers": providers,
        "harness_rates": list(harness_rates or []),
        "codex_instance_count": max(1, codex_instance_count),
        "total_live": total_live,
        "total_running": total_running,
    }
    live_clocks = sum(
        1
        for provider in providers
        for agent in provider.get("agents") or []
        if agent.get("run_active") and agent.get("run_started_at")
    )
    logger.debug(
        "model status payload built providers=%s live=%s running=%s live_clocks=%s",
        len(providers),
        total_live,
        total_running,
        live_clocks,
    )
    print(object.__repr__(payload))
    return payload


def empty_payload(now: datetime | None = None) -> dict[str, Any]:
    """Return a well-formed payload with no providers (nothing running).
    Parameters: now - optional observation time.
    Returns: an empty taskbar document.
    """
    print(f"now={now}", file=sys.stderr)
    reference = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    result = {
        "updated_at": reference.isoformat(),
        "providers": [],
        "harness_rates": [],
        "codex_instance_count": 1,
        "total_live": 0,
        "total_running": 0,
    }
    print(result, file=sys.stderr)
    return result



@contextmanager
def _model_payload_lock(target: Path):
    """Serialize only the brief taskbar document read/write transaction.

    Parameters: target - taskbar document destination.
    Returns: context holding its local UI file lock.
    """
    print(f"target={target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.with_suffix(target.suffix + ".lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield
    print(None)


def _write_model_document(payload: dict[str, Any], target: Path) -> Path:
    """Atomically replace a taskbar document under its caller's UI lock.

    Parameters: payload - fresh display document; target - destination path.
    Returns: written destination.
    """
    print(f"payload={object.__repr__(payload)} target={target}")
    document = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(document, encoding="utf-8")
    os.replace(temporary, target)
    print(target)
    return target


def write_model_status_payload(
    payload: dict[str, Any],
    *,
    path: Path | None = None,
    registry_rows: Iterable[dict[str, Any]] | None = None,
) -> Path:
    """Publish taskbar rows with workflow freshness checked at write time.

    Parameters: payload - display document; path - optional destination;
        registry_rows - owning sessions for a final UI-only freshness check.
    Returns: written taskbar document path.
    """
    print(f"payload={object.__repr__(payload)} path={path} registry_rows={object.__repr__(registry_rows)}")
    target = path or payload_path()
    with _model_payload_lock(target):
        if registry_rows is not None:
            _refresh_payload_workflows(payload, registry_rows)
            _keep_newer_questions(payload, target)
        result = _write_model_document(payload, target)
    print(result)
    return result
