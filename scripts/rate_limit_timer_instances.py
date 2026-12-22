"""scripts/rate_limit_timer.py — instances slice.
"""
from __future__ import annotations

import math
import sys
import time
from pathlib import Path
from typing import Any, Mapping




def _instance_id(row: Mapping[str, Any]) -> int:
    """Return a row's numeric instance id, or 0 when it is unusable."""
    try:
        return int(str(row.get("id")).strip())
    except (TypeError, ValueError):
        return 0


def remaining_usage_windows(
    status: Mapping[str, Any], kind: str, account: int | None, now: float,
) -> list[tuple[str, int]]:
    """Return each measured quota for a single verified destination.

    Parameters: status - current poller snapshot; kind - target harness runtime;
        account - exact CX account or None for a single-login harness; now - epoch time.
    Returns: descriptive labels and percentages remaining.
    """
    print(f"status={object.__repr__(status)} kind={kind} account={account} now={now}", file=sys.stderr)
    provider = status.get("clis", {}).get(KIND_TO_CLI.get(kind), {})
    scoped = instance_entry(provider, account)
    windows = scoped.get("windows")
    result = []
    if credit_blocked(scoped.get("credits")):
        result.append((credit_prefix(scoped["credits"]), 0))
    for window in windows if isinstance(windows, (list, tuple)) else ():
        if not isinstance(window, Mapping):
            continue
        used = window.get("used_percent")
        if type(used) not in (int, float) or not math.isfinite(used):
            continue
        label = str(window.get("label") or "limit")
        result.append((WINDOW_TAGS.get(label, label), percent_left(window, now)))
    print(result, file=sys.stderr)
    return result


def codex_weekly_quota(
    status: Mapping[str, Any], now: float
) -> dict[int, tuple[float, float | None]]:
    """Read each exact Codex account's weekly balance and reset from the poller.

    Parameters: status - current poller snapshot; now - reference epoch.
    Returns: account IDs mapped to remaining percentage and optional reset epoch.
    """
    print(f"status={object.__repr__(status)} now={now}", file=sys.stderr)
    clis = status.get("clis")
    codex = clis.get("codex") if isinstance(clis, Mapping) else {}
    if not isinstance(codex, Mapping) or codex.get("enabled") is False:
        print({}, file=sys.stderr)
        return {}
    accounts = codex.get("instances") or [codex]
    result = {}
    for account in accounts:
        if not isinstance(account, Mapping) or account.get("authenticated") is False:
            continue
        instance = _instance_id(account if account is not codex else {"id": codex.get("selected", 1)})
        if not instance:
            continue
        for window in account.get("windows") or ():
            if not isinstance(window, Mapping) or str(window.get("label")).strip().lower() not in {
                "week", "weekly", "7d", "7-day",
            }:
                continue
            used = window.get("used_percent")
            if type(used) not in (int, float) or not math.isfinite(used) or not 0 <= used <= 100:
                continue
            raw_reset = window.get("resets_at")
            reset = float(raw_reset) if type(raw_reset) in (float, int) and math.isfinite(raw_reset) else None
            result[instance] = (100.0 if reset is not None and reset <= now else 100.0 - used, reset)
            break
    print(result, file=sys.stderr)
    return result


def codex_weekly_restrictions(
    status: Mapping[str, Any] | None = None,
    *,
    now: float | None = None,
    state_dir: Path | None = None,
) -> dict[int, float | None]:
    """Classify near-exhausted Codex instances until their weekly quota resets.

    Parameters: status - optional poller document; now - optional epoch; state_dir - optional ACC state root.
    Returns: blocked account IDs and their reset epochs, or None for unknown deadlines.
    """
    print(f"status={object.__repr__(status)} now={now} state_dir={state_dir}", file=sys.stderr)
    floor, instances = codex_weekly_floor(state_dir)
    result = {}
    if floor and instances:
        moment = time.time() if now is None else now
        readings = codex_weekly_quota(read_status() if status is None else status, moment)
        result = {instance: reset for instance, (left, reset) in readings.items()
                  if instance in instances and left <= floor and (reset is None or reset > moment)}
    print(result, file=sys.stderr)
    return result
