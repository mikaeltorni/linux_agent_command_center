"""scripts/acc_token_usage.py — projects slice.
"""
from __future__ import annotations


import json
import os
import tempfile
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence




def _unique_codex_copies(
    by_source: dict[str, tuple[TokenIncrement, ...]],
) -> list[TokenIncrement]:
    """Keep the most complete snapshot of a copied Codex rollout session."""
    selected: dict[str, tuple[TokenIncrement, ...]] = {}
    for source, increments in by_source.items():
        name = Path(source).name
        harness = increments[0].harness if increments else ""
        key = f"{harness}:{name}" if harness == "codex" and name.startswith("rollout-") else source
        previous = selected.get(key)
        total = sum(item.tokens for item in increments)
        previous_total = sum(item.tokens for item in previous) if previous else -1
        if total > previous_total:
            selected[key] = increments
    merged: list[TokenIncrement] = []
    for increments in selected.values():
        merged.extend(item for item in increments if item.tokens > 0)
    return merged


def _increments_to_projects(increments: Sequence[TokenIncrement]) -> dict[str, dict[str, int]]:
    """Fold processed usage into per-project local-day totals."""
    totals: dict[str, dict[str, int]] = {}
    for item in increments:
        amount = item.processed_tokens if item.processed_tokens is not None else item.tokens
        if amount <= 0:
            continue
        day = calendar_day(item.timestamp)
        project = item.project
        days = totals.setdefault(project, {})
        days[day] = days.get(day, 0) + amount
    return totals


def _read_json_object(path: Path) -> dict[str, Any]:
    """Read a JSON object, returning empty on missing or malformed files."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        logger.warning("Cannot load token usage document %s: %s", path, error)
        return {}
    return raw if isinstance(raw, dict) else {}


def _write_json_object(path: Path, document: dict[str, Any]) -> None:
    """Atomically write a JSON object with user-only permissions on the file."""
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(prefix=".token-usage-", dir=path.parent)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(document, output, separators=(",", ":"))
            os.replace(name, path)
            os.chmod(path, 0o600)
        finally:
            if os.path.exists(name):
                os.unlink(name)
    except OSError as error:
        logger.warning("Cannot save token usage document %s: %s", path, error)


def _read_source_state(path: Path) -> dict[str, dict[str, dict[str, int]]]:
    """Read retained per-source daily aggregates."""
    raw = _read_json_object(path)
    sources: dict[str, dict[str, dict[str, int]]] = {}
    for identifier, projects in raw.items():
        if not isinstance(identifier, str) or not isinstance(projects, dict):
            continue
        valid = {
            cwd: {
                day: amount
                for day, amount in days.items()
                if isinstance(day, str) and isinstance(amount, int) and amount > 0
            }
            for cwd, days in projects.items()
            if isinstance(cwd, str) and isinstance(days, dict)
        }
        sources[identifier] = valid
    return sources
