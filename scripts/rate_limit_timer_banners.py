"""scripts/rate_limit_timer.py — banners slice.
"""
from __future__ import annotations
import sys

import time
from datetime import datetime
from typing import Any, Mapping




def timer_text(prefix: str, deadline: int, now: float | None = None) -> str:
    """Render a banner's full text for the current moment.

    Kept separate from :func:`timer_for_kind` so the X11 helper can re-render
    the countdown locally, in real time, from a deadline it was told once.

    Args:
        prefix: Static text from :attr:`RateLimitTimer.prefix`.
        deadline: Reset moment in epoch seconds, or 0 for a block that no
            reset will lift (a depleted credit balance).
        now: Optional epoch seconds override.

    Returns:
        Text such as ``reset 42m``, or the bare prefix when there is no
        deadline to count down to.
    """
    if not deadline:
        return prefix.strip()
    moment = time.time() if now is None else float(now)
    return f"{prefix} {format_countdown(deadline - moment)}".strip()


def uses_session_quota(kind, document):
    """Keep estimated free usage out of per-window quota decisions.
    Parameters: kind - ACC runtime; document - current poller snapshot.
    Returns: whether only a native session result can block this window.
    """
    print(f"kind={kind} document={object.__repr__(document)}")
    result = kind == "opencode" and opencode_free_entry(document.get("clis")) is not None
    print(result)
    return result


def timers_for_entries(
    entries: Any,
    *,
    status: Mapping[str, Any] | None = None,
    now: float | None = None,
    include_healthy_codex: bool = False,
) -> dict[str, RateLimitTimer]:
    """Build per-terminal timers from native retry times and the poller snapshot.

    Parameters: entries - published agent rows (an Antigravity row's ``model``
        scopes its quota pool); status - optional pre-read poller snapshot; now - optional epoch time; include_healthy_codex - include upcoming resets for unblocked Codex accounts.

    Returns: outline ids mapped to usable block timers or requested reset countdowns.
    """
    print(f"entries={object.__repr__(entries)} status={object.__repr__(status)} now={now} include_healthy_codex={include_healthy_codex}")
    document = status if status is not None else read_status()
    moment = time.time() if now is None else float(now)
    # Keyed by (kind, account) — keying by kind alone gave every Codex
    # terminal the selected account's banner, so a limit on one ChatGPT login
    # painted a red strip across terminals running on the other. Antigravity
    # quota is scoped per model pool, so its model joins the key there.
    by_account: dict[tuple[str, str, str], RateLimitTimer | None] = {}
    timers: dict[str, RateLimitTimer] = {}
    for entry in entries or ():
        if not isinstance(entry, Mapping):
            continue
        outline_id = str(
            entry.get("note_id") or entry.get("tmux_name") or ""
        ).strip()
        if not outline_id:
            continue
        kind = str(entry.get("kind") or "").strip().lower()
        if kind == "opencode" and entry.get("phase_reason") == "opencode-free-limit":
            try:
                deadline = datetime.fromisoformat(entry.get("queued_reset_at") or "").timestamp()
            except (ValueError, TypeError, OverflowError, OSError):
                deadline = 0
            timers[outline_id] = RateLimitTimer(
                "opencode_free", "24h", "retry" if deadline > moment else "limit",
                math.ceil(deadline) if deadline > moment else 0, gradient_rgb(0), True, 0,
            )
            continue
        if kind == "antigravity" and entry.get("phase_reason") == "auto-continue-reset":
            try:
                deadline = datetime.fromisoformat(entry.get("queued_reset_at") or "").timestamp()
            except (ValueError, TypeError, OverflowError, OSError):
                deadline = 0
            if deadline > moment:
                timers[outline_id] = RateLimitTimer(
                    "antigravity", "5h", "retry", math.ceil(deadline), gradient_rgb(0), True, 0,
                )
                continue
        if not document or uses_session_quota(kind, document):
            continue
        instance = str(entry.get("codex_instance") or "").strip()
        model = str(entry.get("model") or "").strip()
        cache_key = (kind, instance, model if kind == "antigravity" else "")
        if cache_key not in by_account:
            by_account[cache_key] = timer_for_kind(
                kind,
                instance=instance,
                status=document,
                now=moment,
                include_healthy=include_healthy_codex and kind == "codex",
                model=model,
            )
        timer = by_account[cache_key]
        if timer is not None:
            timers[outline_id] = timer
    print(timers)
    return timers


def _identity_instance_id(kind: str, entry: Mapping[str, Any]) -> int:
    """Return the numbered identity for one published agent row.

    Parameters: kind - normalized agent kind; entry - published status row.

    Returns: positive instance id, or 0 when this kind has no identity.
    """
    raw = str(entry.get("codex_instance") or "").strip()
    try:
        instance_id = int(raw) if raw else 0
    except (TypeError, ValueError):
        instance_id = 0
    if instance_id > 0:
        return instance_id
    if kind != "codex" and kind in KIND_IDENTITY_TAGS:
        return 1
    return 0


def _instance_tag(entry: Mapping[str, Any]) -> str:
    """Return a validated two-letter identity tag for one published terminal.

    Parameters: entry - published agent status row carrying ``kind`` and
        optional ``codex_instance``.

    Returns: a numbered tag such as ``CXn``, ``GK1``, or ``QA1``, otherwise ``""``.
    """
    kind = str(entry.get("kind") or "").strip().lower()
    prefix = KIND_IDENTITY_TAGS.get(kind)
    if not prefix:
        return ""
    instance_id = _identity_instance_id(kind, entry)
    return f"{prefix}{instance_id}" if instance_id > 0 else ""


def terminal_banners_for_entries(
    entries: Any,
    *,
    status: Mapping[str, Any] | None = None,
    now: float | None = None,
    failover_targets: Mapping[str, int | str] | None = None,
    failover_forever: Mapping[str, bool] | None = None,
    preferred_codex: int = 0,
) -> dict[str, TerminalBanner]:
    """Compose identity tags with applicable reset timing and limit state.

    Thin wrapper delegating to _terminal_banners_for_entries_impl.
    Parameters: entries, status, now, failover_targets, failover_forever, preferred_codex.
    Returns: the _terminal_banners_for_entries_impl result.
    """
    print(f"entries={entries}, status={status}, now={now}, failover_targets={failover_targets}, failover_forever={failover_forever}, preferred_codex={preferred_codex}", file=sys.stderr)
    return _terminal_banners_for_entries_impl(entries, status=status, now=now, failover_targets=failover_targets, failover_forever=failover_forever, preferred_codex=preferred_codex)

def _terminal_banners_for_entries_impl(
    entries: Any,
    *,
    status: Mapping[str, Any] | None = None,
    now: float | None = None,
    failover_targets: Mapping[str, int | str] | None = None,
    failover_forever: Mapping[str, bool] | None = None,
    preferred_codex: int = 0,
) -> dict[str, TerminalBanner]:
    """Compose identity tags with applicable reset timing and limit state.

    This is the sole producer for the existing top-left rate-limit label host.
    Codex reset countdowns are omitted while limit colors and credit notices
    remain visible. Other blocked harnesses retain their countdowns. Running
    consoles keep their own ``CXn`` identity tag even when that account is
    restricted by the weekly quota floor, while restricted accounts are still
    excluded from failover targets, automatic fallbacks, and preferred
    highlighting. A session with an eligible failover target shows it on the
    identity tag (``CX1→VB1``); a reached one-time Codex target can show its
    priority fallback, and a session with forever-cycling failover adds the
    ``∞`` marker (``CX1→2∞``), which the outline helper paints as a purple
    square outline.

    Parameters: entries - published status rows keyed by note_id or tmux_name;
        status - optional poller snapshot; now - optional epoch time;
        failover_targets - explicit destination by outline identity;
        failover_forever - repeat flag by outline identity;
        preferred_codex - globally preferred CX account number, or zero when unset.

    Returns: outline ids mapped to one identity/countdown banner for the terminal display.
    """
    print(f"entries={object.__repr__(entries)} status={object.__repr__(status)} now={now} failover_targets={failover_targets} failover_forever={failover_forever} preferred_codex={preferred_codex}")
    rows = list(entries or ())
    moment = time.time() if now is None else now
    document = status if status is not None else read_status()
    timers = timers_for_entries(rows, status=document, now=moment)
    restricted = {f"CX{instance}" for instance in codex_weekly_restrictions(document, now=moment)}
    preferred = target_cli_tag(preferred_codex)
    available = available_cli_instances(document) if preferred else {}
    banners: dict[str, TerminalBanner] = {}
    for entry in rows:
        if not isinstance(entry, Mapping):
            continue
        outline_id = str(
            entry.get("note_id") or entry.get("tmux_name") or ""
        ).strip()
        if not outline_id:
            continue
        timer = timers.get(outline_id)
        instance_tag = _instance_tag(entry)
        is_preferred = bool(preferred and instance_tag == preferred and instance_tag not in restricted)
        fallback = ""
        if instance_tag:
            target = (failover_targets or {}).get(outline_id, 0)
            target_tag = target_cli_tag(target)
            forever = bool((failover_forever or {}).get(outline_id))
            if target_tag == instance_tag and target_tag not in restricted and not forever:
                fallback = cx_priority_fallback(instance_tag, preferred, available)
            instance_tag = cli_banner_identity(
                instance_tag, 0 if target_tag in restricted else target, forever,
            )
        if timer is None and not instance_tag:
            continue
        hide_reset = timer is not None and timer.cli == "codex" and timer.deadline > 0
        prefix = " · ".join(
            part for part in (instance_tag, timer.prefix if timer and not hide_reset else "") if part
        )
        limited = entry.get("provider_exhausted")
        if limited is None:
            limited = timer is not None and provider_quota_exhausted(
                str(entry.get("kind") or "").strip().lower(), document, moment,
                model=str(entry.get("model") or ""),
            )
        banner = TerminalBanner(
            prefix=prefix,
            deadline=int(timer.deadline) if timer and not hide_reset else 0,
            rgb=timer.rgb if timer is not None else CODEX_INSTANCE_RGB,
            limited=limited,
            preferred=is_preferred,
            fallback=fallback,
        )
        banners[outline_id] = banner
    print(banners)
    return banners
