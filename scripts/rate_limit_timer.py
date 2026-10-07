"""Top-left Codex identity and rate-limit banners for ACC agent terminals.

The taskbar indicator project (``linux_taskbar_agentic_coding_cli_status_bar``)
already polls every agentic CLI's rate limits without consuming plan quota and
atomically publishes them to ``~/.local/state/agentic-cli-status/status.json``.
This module is the terminal-side consumer of that **same** document: it reads
the poller's windows and reproduces the bar's presentation rules (percent
*left*, "a reset that has already passed means the window rolled over", the
green→yellow→orange gradient, red at zero) so the banner painted at the top of
each agent console agrees with the top bar instead of re-deriving usage.

A rate-limit message appears only while the harness is actually blocked. Codex
terminals also keep a compact ``CXn`` identity in that same top-left banner so
the ChatGPT subscription bound to the running terminal is always visible. A
Grok terminal keeps ``GK1`` on that same strip even when it is the only Grok,
and a Claude Code terminal keeps ``CC1``. Other live ACC kinds keep a numbered
two-letter tag the same way (``QA1``, ``OA1``, ``NA1``, ``OC1``, ``CL1``,
``AP1``). When a limit is hit the single strip becomes ``CXn · reset …`` or
``GK1 · reset …``; no second window is layered over it.

Components:
Codex is the one harness with several *independent* logins: ACC registers extra
ChatGPT accounts as isolated ``CODEX_HOME`` directories (``ca1``, ``ca2``, …)
and the poller publishes one entry per login under ``clis.codex.instances``.
Every banner therefore resolves the instance the terminal was launched with
before reading any window, so a limit hit on one account never paints a red
strip across a terminal running on the other.

Components:
  - status_file_path / read_status: locate and mtime-cache the poller document.
  - percent_left / gradient_rgb: the bar's remaining-budget and color rules.
  - instance_entry: narrow a CLI entry to one Codex login's own limits.
  - select_window / timer_for_kind: pick the window a terminal should display.
  - format_countdown / timer_text: render the live countdown string.
  - terminal_banners_for_entries: compose CX identity and limits into one strip.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

# Poller state document shared with the taskbar indicator. Both the Rust poller
# and the GNOME extension resolve it through XDG_STATE_HOME, so ACC must too.
STATUS_DIR_NAME = "agentic-cli-status"
STATUS_FILE_NAME = "status.json"

# ACC agent kind → poller CLI id. Kinds intentionally absent have no
# rate-limit surface (local models, direct API keys, Cline) and therefore get
# no countdown: a timer there would be meaningless noise.
KIND_TO_CLI: dict[str, str] = {
    "claude": "claude_code",
    "codex": "codex",
    "grok": "grok",
    "opencode": "opencode_go",
    "openrouter": "openrouter",
}

# Two-letter identity prefixes painted on the top-left banner. Codex uses the
# registered ChatGPT account id; other live ACC kinds have no extra homes and
# default to 1.
KIND_IDENTITY_TAGS: dict[str, str] = {
    "api": "AP",
    "claude": "CC",
    "cline": "CL",
    "codex": "CX",
    "grok": "GK",
    "nvidia": "NA",
    "opencode": "OC",
    "openrouter": "OA",
    "qwen": "QA",
}

# Window labels the terminal banner may show, most meaningful first. The user
# contract is "only the next 5h/weekly timer"; ``day``/``month`` are a fallback
# for CLIs (OpenRouter) that publish no rolling/weekly window at all.
PRIMARY_LABELS: tuple[str, ...] = ("5h", "rolling", "week")
FALLBACK_LABELS: tuple[str, ...] = ("day", "month")

# Short display tag per poller window label.
WINDOW_TAGS: dict[str, str] = {
    "5h": "5h",
    "rolling": "5h",
    "week": "weekly",
    "day": "daily",
    "month": "monthly",
}

# Percent-LEFT gradient, byte-identical to the taskbar extension's stops so a
# terminal banner and its bar segment read the same color for the same budget.
GRADIENT_FULL_RGB = (0x8F, 0xF0, 0xA4)
GRADIENT_MID_RGB = (0xF8, 0xE4, 0x5C)
GRADIENT_LOW_RGB = (0xFF, 0x7B, 0x63)
EMPTY_RGB = (0xFF, 0x00, 0x00)
# Matches the purple ``CXn`` badge in Phrase Automation's Notes list.
CODEX_INSTANCE_RGB = (0xC0, 0x84, 0xFC)

# mtime-keyed parse cache: the poller rewrites status.json every few seconds
# while the monitor tick reads it far more often.
_STATUS_CACHE: dict[str, tuple[float, float, dict[str, Any]]] = {}


@dataclass(frozen=True)
class RateLimitTimer:
    """One terminal banner's countdown state.

    Attributes:
        cli: Poller CLI id the countdown came from.
        label: Poller window label (``5h``, ``week``, …).
        prefix: Static text rendered before the live countdown.
        deadline: Reset moment in epoch seconds.
        rgb: Text color for the banner (bar gradient).
        exhausted: True when the window has no budget left.
        percent_left: Whole percent of the window still available.
    """

    cli: str
    label: str
    prefix: str
    deadline: int
    rgb: tuple[int, int, int]
    exhausted: bool
    percent_left: int

    def fingerprint(self) -> str:
        """Return a stable string identifying this banner's rendered state."""
        r, g, b = self.rgb
        return f"{self.prefix}|{self.deadline}|{r:02x}{g:02x}{b:02x}"


@dataclass(frozen=True)
class TerminalBanner:
    """One top-left label consumed by the existing rate-limit banner host.

    Attributes:
        prefix: Static identity/status text before an optional countdown.
        deadline: Countdown deadline, or 0 for a static ``CXn`` indicator.
        rgb: Text color. Healthy CX indicators are purple; an active limit
            retains the rate-limit gradient color.
        limited: True while the terminal's account is actually blocked (an
            exhausted window or a credit block), as opposed to a healthy
            ``CXn`` identity label. The outline reads this to paint the
            terminal's border red, so the banner stays the single place that
            decides whether an account is blocked.
    """

    prefix: str
    deadline: int
    rgb: tuple[int, int, int]
    limited: bool = False

    def fingerprint(self) -> str:
        """Return the stable render identity used to skip redundant writes."""
        r, g, b = self.rgb
        return f"{self.prefix}|{self.deadline}|{r:02x}{g:02x}{b:02x}"


def status_file_path() -> Path:
    """Return the poller's status document path, honoring ``XDG_STATE_HOME``.

    Returns:
        Absolute path to ``agentic-cli-status/status.json``.
    """
    state_home = os.environ.get("XDG_STATE_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "state"
    )
    return Path(state_home) / STATUS_DIR_NAME / STATUS_FILE_NAME


def read_status(path: Path | None = None) -> dict[str, Any]:
    """Read the poller status document, cached by path and mtime.

    Args:
        path: Optional explicit document path (tests); defaults to
            :func:`status_file_path`.

    Returns:
        Parsed document, or an empty dict when it is missing or unreadable.
        A missing bar install is normal, never an error here.
    """
    target = Path(path) if path is not None else status_file_path()
    key = str(target)
    try:
        mtime = target.stat().st_mtime
        size = float(target.stat().st_size)
    except OSError:
        _STATUS_CACHE.pop(key, None)
        return {}
    cached = _STATUS_CACHE.get(key)
    if cached is not None and cached[0] == mtime and cached[1] == size:
        return cached[2]
    try:
        document = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(document, Mapping):
        return {}
    parsed = dict(document)
    _STATUS_CACHE[key] = (mtime, size, parsed)
    return parsed


def reset_passed(window: Mapping[str, Any], now: float) -> bool:
    """Return True when a window's reset moment is in the past.

    Mirrors the taskbar extension: a rolled-over window has replenished even
    when the newest reading still records the pre-reset exhaustion.

    Args:
        window: One poller window entry.
        now: Current epoch seconds.

    Returns:
        True when ``resets_at`` exists and is no longer in the future.
    """
    resets_at = window.get("resets_at")
    try:
        return resets_at is not None and float(resets_at) <= now
    except (TypeError, ValueError):
        return False


def percent_left(window: Mapping[str, Any], now: float) -> int:
    """Return the whole percent of a window still available, clamped 0-100.

    Args:
        window: One poller window entry with ``used_percent``.
        now: Current epoch seconds.

    Returns:
        Remaining budget as a whole percent; 100 once the reset has passed.
    """
    if reset_passed(window, now):
        return 100
    try:
        used = float(window.get("used_percent"))
    except (TypeError, ValueError):
        return 100
    return max(0, min(100, int(round(100.0 - used))))


def _lerp_channel(start: int, end: int, ratio: float) -> int:
    """Interpolate one 8-bit color channel."""
    return max(0, min(255, int(round(start + (end - start) * ratio))))


def gradient_rgb(left: int) -> tuple[int, int, int]:
    """Return the bar's gradient color for a percent-left value.

    100 left is green, ~50 is yellow, 1 is orange, and 0 snaps to red — the
    same two-segment interpolation through a yellow midpoint the taskbar
    extension performs, so both surfaces color a budget identically.

    Args:
        left: Remaining budget as a whole percent (0-100).

    Returns:
        RGB triple.
    """
    value = max(0, min(100, int(left)))
    if value <= 0:
        return EMPTY_RGB
    if value >= 50:
        ratio = (100 - value) / 50.0
        start, end = GRADIENT_FULL_RGB, GRADIENT_MID_RGB
    else:
        ratio = (50 - value) / 49.0
        start, end = GRADIENT_MID_RGB, GRADIENT_LOW_RGB
    return (
        _lerp_channel(start[0], end[0], ratio),
        _lerp_channel(start[1], end[1], ratio),
        _lerp_channel(start[2], end[2], ratio),
    )


def format_countdown(seconds: float) -> str:
    """Format remaining seconds as a compact, live-reading countdown.

    Resolution tightens as the reset approaches so a nearly-free terminal
    visibly ticks: days/hours far out, ``4h59m`` within a day, ``55m`` above
    ten minutes, then ``9m12s`` and ``42s``.

    Args:
        seconds: Seconds until the reset (negative treated as zero).

    Returns:
        Human-readable countdown such as ``2d 3h``, ``4h59m``, or ``42s``.
    """
    total = max(0, int(seconds))
    days, rest = divmod(total, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h{minutes:02d}m"
    if minutes >= 10:
        return f"{minutes}m"
    if minutes:
        return f"{minutes}m{secs:02d}s"
    return f"{secs}s"


def timer_prefix(label: str, exhausted: bool) -> str:
    """Return the static banner text rendered before the countdown.

    Args:
        label: Poller window label.
        exhausted: True when the window has no budget left.

    Returns:
        Prefix such as ``5h reset`` or ``reset``. Exhausted windows use only
        the reset label because the red color and live countdown identify the
        blocked state.
    """
    tag = WINDOW_TAGS.get(label, label or "limit")
    return "reset" if exhausted else f"{tag} reset"


def select_window(
    windows: Any, now: float
) -> tuple[Mapping[str, Any], int] | None:
    """Pick the single window a terminal banner should count down to.

    An exhausted window always wins — that is the limit the operator is
    actually blocked on. Otherwise the soonest upcoming reset among the 5h and
    weekly windows is used, falling back to daily/monthly windows for CLIs that
    publish nothing else.

    Args:
        windows: Poller ``windows`` list for one CLI.
        now: Current epoch seconds.

    Returns:
        ``(window, percent_left)`` for the chosen window, or None when no
        window carries a usable future reset.
    """
    if not isinstance(windows, (list, tuple)):
        return None
    candidates: list[tuple[int, int, float, Mapping[str, Any], int]] = []
    for window in windows:
        if not isinstance(window, Mapping):
            continue
        label = str(window.get("label") or "")
        if label in PRIMARY_LABELS:
            rank = 0
        elif label in FALLBACK_LABELS:
            rank = 1
        else:
            continue
        try:
            resets_at = float(window.get("resets_at"))
        except (TypeError, ValueError):
            continue
        if resets_at <= now:
            # Rolled over: fully available again, and its old reset moment is
            # meaningless as a countdown.
            continue
        left = percent_left(window, now)
        candidates.append((rank, 0 if left == 0 else 1, resets_at, window, left))
    if not candidates:
        return None
    # Exhausted first, then the soonest reset, with primary labels preferred.
    best = min(candidates, key=lambda item: (item[1], item[0], item[2]))
    return best[3], best[4]


def credit_blocked(credits: object) -> bool:
    """Whether a snapshot's credit state is what is blocking the account.

    Args:
        credits: The poller's ``credits`` object for one login, or None.

    Returns:
        True while Codex is refusing turns for credit reasons.
    """
    return isinstance(credits, Mapping) and bool(credits.get("blocked"))


def credit_prefix(credits: object) -> str:
    """Return the banner text for a credit block (no countdown follows it).

    Args:
        credits: The poller's ``credits`` object for one login.

    Returns:
        Static banner text such as ``team credits out``.
    """
    reached = ""
    if isinstance(credits, Mapping):
        reached = str(credits.get("reached_type") or "").strip()
    phrase = (
        "team credits out"
        if reached == "workspace_member_credits_depleted"
        else "credits out"
    )
    return phrase


def instance_entry(entry: Mapping[str, Any], instance: object) -> Mapping[str, Any]:
    """Narrow a poller CLI entry to one account instance's own limits.

    Only Codex publishes ``instances``; every other CLI has a single login and
    is returned unchanged. An unknown or missing instance id falls back to the
    top-level entry, which the poller fills from the *selected* instance — the
    same thing a terminal without an explicit account pin actually runs on.

    Args:
        entry: One ``clis.<id>`` object from the poller document.
        instance: Account instance id from the terminal's launch env, or None.

    Returns:
        The matching instance row, or ``entry`` when there is no split to make.
    """
    rows = entry.get("instances")
    if not isinstance(rows, (list, tuple)) or not rows:
        return entry
    try:
        wanted = int(str(instance).strip())
    except (TypeError, ValueError):
        wanted = 0
    if wanted:
        for row in rows:
            if isinstance(row, Mapping) and _instance_id(row) == wanted:
                return row
    for row in rows:
        if isinstance(row, Mapping) and row.get("selected"):
            return row
    return entry


def _instance_id(row: Mapping[str, Any]) -> int:
    """Return a row's numeric instance id, or 0 when it is unusable."""
    try:
        return int(str(row.get("id")).strip())
    except (TypeError, ValueError):
        return 0


def timer_for_kind(
    kind: str,
    *,
    instance: object = None,
    status: Mapping[str, Any] | None = None,
    now: float | None = None,
) -> RateLimitTimer | None:
    """Return the banner countdown for one ACC agent terminal.

    Args:
        kind: ACC agent runtime kind (``claude``, ``codex``, …).
        instance: Codex account instance id the terminal was launched with
            (``ACC_CODEX_INSTANCE``). Ignored by single-login harnesses.
        status: Optional pre-read poller document (tests / one read per tick).
        now: Optional epoch seconds override.

    Returns:
        A :class:`RateLimitTimer` while that account is rate limited, or None
        when it still has budget, the kind has no rate-limit surface, the
        poller is not installed, or the CLI is disabled/errored.
    """
    cli = KIND_TO_CLI.get((kind or "").strip().lower())
    if not cli:
        return None
    document = status if status is not None else read_status()
    entry = (document.get("clis") or {}).get(cli) if document else None
    if not isinstance(entry, Mapping) or entry.get("enabled") is False:
        return None
    # Read this terminal's own login, not whichever account the bar selected.
    scoped = instance_entry(entry, instance)
    moment = time.time() if now is None else float(now)
    chosen = select_window(scoped.get("windows"), moment)
    window: Mapping[str, Any] | None = None
    left = 0
    if chosen is not None:
        window, left = chosen
    blocked_on_credits = credit_blocked(scoped.get("credits"))
    exhausted = chosen is not None and left == 0
    if not exhausted and not blocked_on_credits:
        # Not blocked: the operator asked for the banner only while a limit is
        # actually hit, so an unexhausted window shows nothing at all.
        return None
    label = str(window.get("label") or "") if window is not None else ""
    if blocked_on_credits:
        # A credit block outlives every window reset, so counting down to one
        # would promise the terminal will unblock when it will not.
        return RateLimitTimer(
            cli=cli,
            label=label,
            prefix=credit_prefix(scoped.get("credits")),
            deadline=0,
            rgb=gradient_rgb(0),
            exhausted=True,
            percent_left=0,
        )
    assert window is not None
    return RateLimitTimer(
        cli=cli,
        label=label,
        prefix=timer_prefix(label, exhausted),
        deadline=int(float(window.get("resets_at"))),
        rgb=gradient_rgb(left),
        exhausted=exhausted,
        percent_left=left,
    )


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


def timers_for_entries(
    entries: Any,
    *,
    status: Mapping[str, Any] | None = None,
    now: float | None = None,
) -> dict[str, RateLimitTimer]:
    """Build outline-id → countdown for published agent status rows.

    Args:
        entries: Sequence of status dicts with ``kind`` plus ``note_id`` or
            ``tmux_name`` (the outline id the frame helper keys banners by),
            and for Codex the ``codex_instance`` the terminal was launched on.
        status: Optional pre-read poller document; read once when omitted so a
            monitor tick never re-parses the file per agent.
        now: Optional epoch seconds override.

    Returns:
        Mapping of outline id to its banner countdown (kinds without a
        rate-limit surface are simply absent).
    """
    document = status if status is not None else read_status()
    if not document:
        return {}
    moment = time.time() if now is None else float(now)
    # Keyed by (kind, account) — keying by kind alone gave every Codex
    # terminal the selected account's banner, so a limit on one ChatGPT login
    # painted a red strip across terminals running on the other.
    by_account: dict[tuple[str, str], RateLimitTimer | None] = {}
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
        instance = str(entry.get("codex_instance") or "").strip()
        cache_key = (kind, instance)
        if cache_key not in by_account:
            by_account[cache_key] = timer_for_kind(
                kind, instance=instance, status=document, now=moment
            )
        timer = by_account[cache_key]
        if timer is not None:
            timers[outline_id] = timer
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
) -> dict[str, TerminalBanner]:
    """Compose permanent identity tags and transient limits into one banner.

    This is the sole producer for the existing top-left rate-limit label host.
    A healthy bound Codex terminal gets a static purple ``CXn`` label. Other
    live ACC kinds get a numbered two-letter tag such as ``GK1`` or ``CC1``.
    If the same account is blocked, its rate-limit text follows the tag in
    the same label and keeps the limit color.

    Args:
        entries: Published status rows keyed by ``note_id`` or ``tmux_name``.
        status: Optional pre-read poller snapshot.
        now: Optional epoch-seconds override.

    Returns:
        Mapping of outline id to the one banner the X11 frame helper should
        render at that terminal's top-left corner.
    """
    rows = list(entries or ())
    document = status if status is not None else read_status()
    timers = (
        timers_for_entries(rows, status=document, now=now) if document else {}
    )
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
        if timer is None and not instance_tag:
            continue
        prefix = " · ".join(
            part for part in (instance_tag, timer.prefix if timer else "") if part
        )
        banners[outline_id] = TerminalBanner(
            prefix=prefix,
            deadline=int(timer.deadline) if timer else 0,
            rgb=timer.rgb if timer else CODEX_INSTANCE_RGB,
            # A timer exists only while that account is blocked, so its
            # presence is exactly the "this terminal is rate limited" signal.
            limited=timer is not None,
        )
    return banners
