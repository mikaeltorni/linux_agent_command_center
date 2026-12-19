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
``AP1``). Codex keeps its identity and limit color without a reset countdown;
other harnesses can show a reset countdown on the same strip.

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
import math
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

_RATE_LIMIT_ERROR = re.compile(
    r"\b429\b|too many requests|rate[ _-]?limit|usage[ _-]?limit|quota exceeded|"
    r"insufficient (?:quota|credits)|(?:you['’]ve|you have) hit your limit",
    re.IGNORECASE,
)


def is_rate_limit_error(message: str) -> bool:
    """Classify a known provider error as rate or quota exhaustion.

    Parameters: message - text from a trusted provider status or error field.
    Returns: True for quota, throttle, or standard HTTP 429 errors.
    """
    print(f"message={object.__repr__(message)}")
    result = bool(_RATE_LIMIT_ERROR.search(message))
    print(result)
    return result


# Poller state document shared with the taskbar indicator. Both the Rust poller
# and the GNOME extension resolve it through XDG_STATE_HOME, so ACC must too.
STATUS_DIR_NAME = "agentic-cli-status"
STATUS_FILE_NAME = "status.json"

# ACC agent kind → poller CLI id. Kinds intentionally absent have no
# rate-limit surface (local models, direct API keys, Cline) and therefore get
# no countdown: a timer there would be meaningless noise.
KIND_TO_CLI: dict[str, str] = {
    "codex": "codex",
    "vibe": "vibe",
    "claude": "claude_code",
    "grok": "grok",
    "opencode": "opencode_go",
    "openrouter": "openrouter",
    "antigravity": "antigravity",
}

# Two-letter identity prefixes painted on the top-left banner. Codex uses the
# registered ChatGPT account id; other live ACC kinds have no extra homes and
# default to 1.
KIND_IDENTITY_TAGS: dict[str, str] = {
    "api": "AP",
    "antigravity": "AG",
    "claude": "CC",
    "cline": "CL",
    "codex": "CX",
    "grok": "GK",
    "nvidia": "NA",
    "opencode": "OC",
    "openrouter": "OA",
    "qwen": "QA",
    "vibe": "VB",
}

# Window labels the terminal banner may show, most meaningful first. The user
# contract is "only the next 5h/weekly timer"; ``day``/``month`` are a fallback
# for CLIs (OpenRouter) that publish no rolling/weekly window at all. ``24h``
# is the OpenCode free tier's daily window (the 5h rolling window belongs to
# the paid OpenCode Go plan).
PRIMARY_LABELS: tuple[str, ...] = ("5h", "rolling", "week", "24h")
FALLBACK_LABELS: tuple[str, ...] = ("day", "month")

# Short display tag per poller window label.
WINDOW_TAGS: dict[str, str] = {
    "5h": "5h",
    "rolling": "5h",
    "week": "weekly",
    "24h": "24h",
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
        prefix: Identity/status text before an optional reset countdown.
        deadline: Countdown deadline, or 0 when reset timing is unavailable.
        rgb: Text color. Healthy CX indicators are purple; an active limit
            retains the rate-limit gradient color.
        limited: True when all logins for this provider are exhausted.
            Kitty uses this flag for the pink border independently of the
            account-specific label color and reset time.
        preferred: True when this console runs on the preferred CX account.
        fallback: Automatic destination when no explicit target is set.
    """

    prefix: str
    deadline: int
    rgb: tuple[int, int, int]
    limited: bool = False
    preferred: bool = False
    fallback: str = ""

    def fingerprint(self) -> str:
        """Identify the banner's rendered state for update deduplication.

        Parameters: self - published terminal banner.
        Returns: the render fingerprint.
        """
        print(f"self={self}")
        r, g, b = self.rgb
        result = f"{self.prefix}|{self.deadline}|{r:02x}{g:02x}{b:02x}"
        if self.preferred or self.fallback:
            result += f"|{int(self.preferred)}|{self.fallback}"
        print(result)
        return result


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


CODEX_WEEKLY_FLOOR_ENV = "ACC_CODEX_WEEKLY_FLOOR_PERCENT"
CODEX_WEEKLY_FLOOR_INSTANCES_ENV = "ACC_CODEX_WEEKLY_FLOOR_INSTANCES"
CODEX_WEEKLY_FLOOR_KEY = "codex_weekly_floor_percent"


def require_weekly_floor(percent: float) -> float:
    """Validate a converted weekly remaining percentage.

    Parameters: percent - floor requested by the operator.
    Returns: the accepted floor, where zero disables the policy.
    """
    print(f"percent={percent}", file=sys.stderr)
    if not 0 <= percent <= 100:
        raise ValueError("Weekly floor must be between 0 and 100 percent.")
    print(percent, file=sys.stderr)
    return percent


def codex_weekly_floor(state_dir: Path | None = None) -> tuple[float, frozenset[int]]:
    """Read the effective threshold and participating Codex account IDs.

    Parameters: state_dir - optional explicit tracker state directory.
    Returns: the configured floor and participating IDs; zero means disabled.
    """
    print(f"state_dir={state_dir}", file=sys.stderr)
    root = state_dir or Path(
        os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR")
        or os.environ.get("AGENT_COMMAND_CENTER_STATE_DIR")
        or Path.home() / ".local/state/codex-agent-tracker"
    )
    try:
        settings = json.loads((root / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        settings = {}
    saved = settings.get(CODEX_WEEKLY_FLOOR_KEY, 0) if isinstance(settings, dict) else 0
    try:
        percent = require_weekly_floor(float(os.environ.get(CODEX_WEEKLY_FLOOR_ENV, saved)))
    except (TypeError, ValueError):
        percent = 0.0
    selector = os.environ.get(CODEX_WEEKLY_FLOOR_INSTANCES_ENV, "2,3")
    instances = frozenset(int(part) for part in selector.split(",")
                          if re.fullmatch(r"[1-9]", part.strip()))
    result = percent, instances
    print(result, file=sys.stderr)
    return result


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
    """Round remaining quota while reserving zero for exhaustion.

    Parameters: window - provider usage reading; now - reference epoch seconds.
    Returns: whole percentage left, or 100 after reset or for missing data.
    """
    print(f"window={object.__repr__(window)} now={now}")
    if reset_passed(window, now):
        print(100)
        return 100
    try:
        used = float(window.get("used_percent"))
    except (TypeError, ValueError):
        print(100)
        return 100
    if not math.isfinite(used) or not 0 <= used <= 100:
        print(100)
        return 100
    result = 0 if used == 100 else max(1, round(100.0 - used))
    print(result)
    return result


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


def codex_quota_account_id(entry: Mapping[str, Any], account: Mapping[str, Any]) -> int:
    """Identify the account described by a scoped or legacy Codex quota reading.

    Parameters: entry - complete Codex quota record; account - scoped quota record.
    Returns: the reading's account id, or 0 for an unrecognized account.
    """
    print(f"entry={object.__repr__(entry)} account={object.__repr__(account)}")
    if entry.get("instances"):
        result = _instance_id(account) if account is not entry else 0
    else:
        selected = entry.get("selected")
        result = _instance_id(account) or (selected if type(selected) is int else 1)
    print(result)
    return result


def available_cli_instances(
    status: Mapping[str, Any] | None = None,
) -> dict[str, tuple[str, int]]:
    """Read verified login availability for CLIs with ACC console launchers.

    Parameters: status - optional poller snapshot, read locally when omitted.
    Returns: ordered eligible badge tags mapped to their runtime kind and account id.
    """
    print(f"status={object.__repr__(status)}")
    document = read_status() if status is None else status
    clis = document.get("clis")
    available: dict[str, tuple[str, int]] = {}
    restricted = codex_weekly_restrictions(document)
    if isinstance(clis, Mapping):
        for kind, cli in KIND_TO_CLI.items():
            snapshot = clis.get(cli)
            if kind == "opencode":
                snapshot = opencode_free_entry(clis) or snapshot
            if not isinstance(snapshot, Mapping) or snapshot.get("enabled") is not True:
                continue
            accounts = snapshot.get("instances") if kind == "codex" else None
            if isinstance(accounts, list) and accounts:
                eligible = sorted({
                    int(account["id"]) for account in accounts
                    if usable_cli_account(account)
                    and account.get("authenticated") is True
                    and type(account.get("id")) is int and account["id"] > 0
                })
            else:
                account_id = codex_quota_account_id(snapshot, snapshot) if kind == "codex" else 1
                eligible = [account_id] if account_id > 0 and usable_cli_account(snapshot) and (
                    kind != "codex" or snapshot.get("authenticated") is True
                ) else []
            for account_id in eligible:
                if kind == "codex" and account_id in restricted:
                    continue
                available[f"{KIND_IDENTITY_TAGS[kind]}{account_id}"] = (kind, account_id)
    print(available)
    return available


def usable_cli_account(account: object) -> bool:
    """Check that the poller currently verifies an account's availability.

    Parameters: account - one provider or account snapshot.
    Returns: whether the account published usable live readings.
    """
    print(f"account={object.__repr__(account)}")
    result = (
        isinstance(account, Mapping)
        and account.get("available") is True
        and account.get("enabled") is not False
        and account.get("authenticated") is not False
        and account.get("stale") is not True
        and not account.get("error")
    )
    print(result)
    return result


def cx_priority_fallback(
    current: str, preferred: str, available: Mapping[str, tuple[str, int]],
    blocked: frozenset[str] | set[str] = frozenset(),
) -> str:
    """Choose the default CX fallback for an account with no manual destination.

    Parameters: current - console account tag; preferred - selected priority tag;
        available - ordered verified account mapping; blocked - ineligible destinations.
    Returns: the preferred alternate or the first other available CX tag, or empty.
    """
    print(f"current={current} preferred={preferred} available={available} blocked={blocked}")
    result = ""
    if preferred in available and current.startswith("CX"):
        if preferred != current and preferred not in blocked:
            result = preferred
        else:
            result = next(
                (tag for tag in available if tag.startswith("CX") and tag != current and tag not in blocked),
                "",
            )
    print(result)
    return result


def target_cli_tag(target: int | str) -> str:
    """Resolve a saved target to its full account badge.

    Parameters: target - legacy Codex number, full badge tag or zero for off.
    Returns: full badge tag or the empty string.
    """
    print(f"target={target}")
    result = f"CX{target}" if isinstance(target, int) and target else str(target or "")
    print(result)
    return result


def cli_banner_identity(identity: str, target: int | str, forever: bool) -> str:
    """Format the identity, optional failover target, and cycling mode.

    Parameters: identity - current console tag; target - destination tag or legacy
        Codex number, with zero meaning off; forever - whether repeat mode is on.
    Returns: the complete badge identity before any status text.
    """
    print(f"identity={identity} target={target} forever={forever}")
    destination = target_cli_tag(target)
    if destination == identity:
        destination = ""
    if identity.startswith("CX") and destination.startswith("CX"):
        destination = destination[2:]
    result = identity
    if destination:
        result += f"→{destination}"
    if forever:
        result += "∞"
    print(result)
    return result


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
    include_healthy_codex: bool = False,
) -> dict[str, RateLimitTimer]:
    """Build per-terminal timers from the shared poller snapshot.

    Parameters: entries - published agent rows (an Antigravity row's ``model``
        scopes its quota pool); status - optional pre-read poller snapshot; now - optional epoch time; include_healthy_codex - include upcoming resets for unblocked Codex accounts.

    Returns: outline ids mapped to usable block timers or requested reset countdowns.
    """
    print(f"entries={object.__repr__(entries)} status={object.__repr__(status)} now={now} include_healthy_codex={include_healthy_codex}")
    document = status if status is not None else read_status()
    if not document:
        print({})
        return {}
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
    timers = (
        timers_for_entries(
            rows,
            status=document,
            now=moment,
        )
        if document
        else {}
    )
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
