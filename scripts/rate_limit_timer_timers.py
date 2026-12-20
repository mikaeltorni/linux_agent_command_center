"""scripts/rate_limit_timer.py — timers slice.
"""
from __future__ import annotations

import time
from typing import Any, Mapping




def timer_for_kind(
    kind: str,
    *,
    instance: object = None,
    status: Mapping[str, Any] | None = None,
    now: float | None = None,
    include_healthy: bool = False,
    model: str = "",
) -> RateLimitTimer | None:
    """Return a block timer or a requested healthy reset countdown.

    Parameters: kind - ACC runtime kind; instance - launched Codex account id or None; status - optional poller snapshot; now - optional epoch time; include_healthy - include a future reset for an unblocked account;
        model - optional source model id or label for provider-specific quota pools.

    Returns: the selected account's timer, or None when no usable timer exists.
    """
    print(f"kind={kind} instance={instance} status={object.__repr__(status)} now={now} include_healthy={include_healthy} model={model}")
    kind = (kind or "").strip().lower()
    cli = KIND_TO_CLI.get(kind)
    if not cli:
        print(None)
        return None
    document = status if status is not None else read_status()
    clis = (document.get("clis") or {}) if document else {}
    entry = clis.get(cli)
    if kind == "opencode":
        # Free tier detected: the custom local reading wins over the
        # subscription-era opencode_go segment.
        entry = opencode_free_entry(clis) or entry
    if not isinstance(entry, Mapping) or entry.get("enabled") is False:
        print(None)
        return None
    # Read this terminal's own login, not whichever account the bar selected.
    scoped = instance_entry(entry, instance)
    moment = time.time() if now is None else float(now)
    result = _account_timer(cli, scoped, moment, model, include_healthy)
    print(result)
    return result


def _account_timer(
    cli: str, scoped: Mapping[str, Any], moment: float, model: str, include_healthy: bool,
) -> RateLimitTimer | None:
    """Resolve one exact poller account without falling back to the selected login.

    Parameters: cli - poller provider id; scoped - account data; moment - tick epoch;
        model - quota pool selector; include_healthy - include nonblocking reset times.
    Returns: applicable credit or usage timer, or None without a matching window.
    """
    print(f"cli={cli} scoped={object.__repr__(scoped)} moment={moment} "
          f"model={model} include_healthy={include_healthy}")
    windows = scoped.get("windows")
    if cli == "antigravity" and model:
        windows = _quota_windows_for_model(model, windows)
    chosen = select_window(windows, moment)
    window: Mapping[str, Any] | None = None
    left = 0
    if chosen is not None:
        window, left = chosen
    blocked_on_credits = credit_blocked(scoped.get("credits"))
    exhausted = chosen is not None and left == 0
    if not exhausted and not blocked_on_credits:
        if not include_healthy or window is None:
            print(None)
            return None
    label = str(window.get("label") or "") if window is not None else ""
    if blocked_on_credits:
        # A credit block outlives every window reset, so counting down to one
        # would promise the terminal will unblock when it will not.
        result = RateLimitTimer(
            cli=cli,
            label=label,
            prefix=credit_prefix(scoped.get("credits")),
            deadline=0,
            rgb=gradient_rgb(0),
            exhausted=True,
            percent_left=0,
        )
        print(result)
        return result
    assert window is not None
    result = RateLimitTimer(
        cli=cli,
        label=label,
        prefix=timer_prefix(label, exhausted),
        deadline=int(float(window.get("resets_at"))),
        rgb=gradient_rgb(left),
        exhausted=exhausted,
        percent_left=left,
    )
    print(result)
    return result


def provider_quota_exhausted(
    kind: str, status: Mapping[str, Any], now: float, *,
    registered_codex: frozenset[int] = frozenset(), model: str = "",
) -> bool:
    """Require a current quota or credit block on every provider login.

    Parameters: kind - runtime kind; status - poller document; now - tick epoch;
        registered_codex - expected Codex ids; model - selected provider quota pool.
    Returns: whether the provider has confirmed exhaustion for this window.
    """
    print(f"kind={kind} status={object.__repr__(status)} now={now} "
          f"registered_codex={registered_codex} model={model}")
    cli = KIND_TO_CLI.get(kind)
    clis = status.get("clis")
    entry = clis.get(cli) if cli and isinstance(clis, Mapping) else None
    if kind == "opencode" and isinstance(clis, Mapping):
        entry = opencode_free_entry(clis) or entry
    if not isinstance(entry, Mapping) or entry.get("enabled") is False or entry.get("stale"):
        print(False)
        return False
    accounts = entry.get("instances", [entry])
    if not isinstance(accounts, (list, tuple)) or not accounts:
        print(False)
        return False
    seen = set()
    for account in accounts:
        # Legacy pollers omit availability on otherwise complete quota rows.
        if not isinstance(account, Mapping) or not usable_cli_account({"available": True, **account}):
            print(False)
            return False
        if kind == "codex":
            ident = codex_quota_account_id(entry, account)
            if ident <= 0 or ident in seen:
                print(False)
                return False
            seen.add(ident)
        if _account_timer(cli, account, now, model, include_healthy=False) is None:
            print(False)
            return False
    result = kind != "codex" or registered_codex.issubset(seen)
    print(result)
    return result


def window_phase(phase: str, provider_exhausted: bool | None, idle_phase: str) -> str:
    """Reserve pink RATE styling for verified provider exhaustion.

    Parameters: phase - tracked lifecycle; provider_exhausted - current provider-wide block;
        idle_phase - ordinary phase of an idle pane affected only by an account poll.
    Returns: phase for Kitty and taskbar presentation, preserving account waits.
    """
    print(f"phase={phase} provider_exhausted={provider_exhausted} idle_phase={idle_phase}")
    result = phase
    if phase == "RATE" and provider_exhausted is not True:
        result = idle_phase or "WAITING"
    print(result)
    return result
