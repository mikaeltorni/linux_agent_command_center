"""scripts/rate_limit_timer.py — quota_model slice.
"""
from __future__ import annotations

import math
from typing import Any, Mapping




def _quota_windows_for_model(model: str, windows: Any) -> Any:
    """Scope Antigravity quota to the source console's model pool.

    Parameters: model - registry model name or id;
        windows - provider quota windows from the poller.
    Returns: the selected pool in the shared timer window format.
    """
    print(f"model={model} windows={object.__repr__(windows)}")
    if model.strip().lower().startswith(("claude", "gpt")) and isinstance(windows, (list, tuple)):
        windows = [
            {**window, "label": window["label"].removeprefix("Claude/GPT ")}
            for window in windows if isinstance(window, Mapping)
            and str(window.get("label") or "").startswith("Claude/GPT ")
        ]
    print(windows)
    return windows


def provider_handoff_quota_exhausted(
    status: Mapping[str, Any], kind: str, account: int, model: str, now: float, allow_5h: bool,
) -> bool:
    """Check exact exhaustion of a verified source's configured handoff windows.

    Parameters: status - poller snapshot; kind - source CLI; account - source instance number;
        model - source model used to find the Antigravity quota pool; now - epoch time;
        allow_5h - whether five-hour exhaustion can also trigger the handoff.
    Returns: whether a qualifying quota window has been exhausted and has yet to reset.
    """
    print(f"status={object.__repr__(status)} kind={kind} account={account} model={model} "
          f"now={now} allow_5h={allow_5h}")
    clis = status.get("clis")
    entry = clis.get(KIND_TO_CLI.get(kind)) if isinstance(clis, Mapping) else None
    result = False
    if isinstance(entry, Mapping) and entry.get("enabled") is True:
        scoped = instance_entry(entry, account)
        exact = kind != "codex" or codex_quota_account_id(entry, scoped) == account
        if exact and usable_cli_account(scoped):
            windows = scoped.get("windows") or ()
            if kind == "antigravity":
                windows = _quota_windows_for_model(model, windows)
            labels = ("week", "weekly", "7d", "7-day")
            if allow_5h:
                labels += ("5h",)
            result = isinstance(windows, (list, tuple)) and any(
                isinstance(window, Mapping)
                and window.get("label") in labels
                and window.get("used_percent") == 100
                and (window.get("resets_at") is None or (
                    type(window["resets_at"]) in (int, float)
                    and math.isfinite(window["resets_at"]) and window["resets_at"] > now
                ))
                for window in windows
            )
    print(result)
    return result


def opencode_free_entry(clis: Any) -> Mapping[str, Any] | None:
    """Return the verified free-tier OpenCode entry when free tier is active.

    When the subscription-era opencode_go segment is superseded because the
    account is on the free tier, terminal banners must read the local
    opencode_free reading instead of the stale workspace-page scrape.

    Parameters: clis - the poller document's ``clis`` object.
    Returns: the opencode_free entry when it is available and free-tier, else None.
    """
    print(f"clis={object.__repr__(clis)}")
    free = clis.get("opencode_free") if isinstance(clis, Mapping) else None
    if (isinstance(free, Mapping) and free.get("available") is True
            and free.get("free_tier") is True and not free.get("stale")
            and isinstance(free.get("windows"), (list, tuple)) and len(free["windows"]) > 0):
        print(free.get("source"))
        return free
    print(None)
    return None
