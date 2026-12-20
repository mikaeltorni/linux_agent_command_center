"""scripts/rate_limit_timer.py — errors slice.
"""
from __future__ import annotations


import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping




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
