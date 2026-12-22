"""scripts/acc_token_usage.py — io slice.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Iterable, Sequence




def _unique_project_maps(
    sources: dict[str, dict[str, dict[str, int]]],
    identifiers: dict[str, str],
) -> list[tuple[str, dict[str, dict[str, int]]]]:
    """Select the most complete retained usage snapshot of each native source.

    Parameters: sources - source paths with project day counts; identifiers -
        source paths with provider home or registry label.
    Returns: harness and deduplicated project usage maps.
    """
    print(f"sources={object.__repr__(sources)} identifiers={object.__repr__(identifiers)}")
    selected = {}
    harnesses = {account: harness_kind_for_root(account) for account in set(identifiers.values())}
    for path, projects in sources.items():
        name = Path(path).name
        account = identifiers.get(path, "")
        harness = harnesses.get(account, "")
        key = f"{harness}:{name}" if harness == "codex" and name.startswith("rollout-") else path
        total = sum(sum(days.values()) for days in projects.values())
        previous = selected.get(key)
        if previous is None or total > previous[0]:
            selected[key] = (total, harness, projects)
    result = [(kind, projects) for _, kind, projects in selected.values()]
    print(f"result sources={len(result)}")
    return result


def _merge_project_maps(
    maps: Iterable[dict[str, dict[str, int]]],
) -> dict[str, dict[str, int]]:
    """Sum per-project daily totals from unique source snapshots."""
    totals: dict[str, dict[str, int]] = {}
    for projects in maps:
        for cwd, days in projects.items():
            bucket = totals.setdefault(cwd, {})
            for day, amount in days.items():
                if amount > 0:
                    bucket[day] = bucket.get(day, 0) + amount
    return totals
