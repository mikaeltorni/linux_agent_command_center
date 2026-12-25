"""Token rates and daily totals of the CLIs, read by the native `acc-harness-rates`.

The program scans the history files of every CLI, publishes
``daily_token_usage.json`` and prints one rate row per harness.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

from acc_logging_utils import get_logger

logger = get_logger(__name__)

RATES_PROGRAM = "acc-harness-rates"
SCAN_TIMEOUT_SECONDS = 300


def harness_kind_for_root(name: str) -> str:
    """Map provider homes and retained usage identifiers to ACC harnesses.

    Parameters: name - native home basename or retained source label.
    Returns: harness kind, or an empty string for an unknown source.
    """
    print(f"name={name}")
    known = {
        ".codex-qwen": "qwen",
        ".codex-openrouter": "openrouter",
        ".codex-nvidia": "nvidia",
        ".codex-api": "api",
        ".grok": "grok",
        ".gemini": "gemini",
        "opencode": "opencode",
        "antigravity": "antigravity",
        "vibe-admin": "vibe",
    }
    result = known.get(name, "")
    if not result:
        result = next((kind for kind in ("codex", "claude", "cline") if name.startswith("." + kind)), "")
    print(result)
    return result


def parse_timestamp(value: object) -> float | None:
    """Convert a CLI timestamp to Unix epoch seconds."""
    try:
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            timestamp = float(value)
            if timestamp > 1e12:
                timestamp /= 1000.0
            return timestamp
        if isinstance(value, str):
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (OverflowError, OSError, ValueError):
        return None
    return None


def resolve_usage_home(home: Path | None = None) -> Path:
    """Return the home directory whose CLI histories should be scanned.

    Pytest must not walk the developer's real ``~/.codex`` trees. Callers that
    need a fixture home pass it explicitly.

    Args:
        home: Explicit scan root. ``None`` uses ``Path.home()`` outside tests.

    Returns:
        Directory to glob for CLI history files.
    """
    if home is not None:
        return home
    if os.environ.get("PYTEST_CURRENT_TEST"):
        logger.debug("token scan using empty home under pytest")
        return Path("/nonexistent-acc-token-usage-home")
    return Path.home()


def format_compact_tokens(value: object) -> str:
    """Format a token count using whole thousands and compact larger units.

    Parameters: value - token count to format.
    Returns: compact label or n/a for invalid values.
    """
    print(f"value={value}")
    result = "n/a"
    if value is not None and not isinstance(value, bool):
        try:
            amount = int(value)
        except (TypeError, ValueError):
            pass
        else:
            if 0 <= amount < 1000:
                result = str(amount)
            elif amount >= 1000:
                scaled = float(amount)
                suffixes = ("k", "M", "B", "T")
                index = -1
                while scaled >= 1000 and index < len(suffixes) - 1:
                    scaled /= 1000
                    index += 1
                text = f"{scaled:.0f}" if index == 0 or scaled >= 10 else f"{scaled:.1f}".replace(".0", "")
                result = f"{text}{suffixes[index]}"
    print(result)
    return result


def harness_has_minute_activity(row: dict[str, object]) -> bool:
    """True when a published harness row reported tokens in the last minute."""
    value = row.get("tokens_per_minute")
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def active_harness_rates(rows: Sequence[dict[str, object]]) -> list[dict[str, object]]:
    """Keep harness rows that have tokens-per-minute activity.

    Idle 0 tok/s rows and missing counters are omitted from the status menu
    and ``model-status`` plain text. Hour-only totals stay in the JSON payload.
    """
    return [row for row in rows if harness_has_minute_activity(row)]


def rates_program() -> Path:
    """Locate the scanner beside the installed scripts, or in the build of a checkout.

    Parameters: none.
    Returns: its path, which may not exist.
    """
    print("parameters=none", file=sys.stderr)
    folder = Path(__file__).resolve().parent
    installed = folder / RATES_PROGRAM
    result = installed if installed.exists() else folder.parent / "target" / "release" / RATES_PROGRAM
    print(result, file=sys.stderr)
    return result


def build_published_harness_rates(
    home: Path | None = None, *, now: datetime | None = None, state_dir: Path | None = None
) -> list[dict[str, Any]]:
    """Scan the CLI histories once, publish the daily totals and return the rates.

    Parameters: home - CLI history root; now - end of the rate windows, defaults to the current time; state_dir - tracker state directory.
    Returns: one row per harness, or no rows when the scan fails.
    """
    print(f"home={home} now={now} state_dir={state_dir}", file=sys.stderr)
    command = [str(rates_program()), "--once"]
    if now is not None:
        command.append(str(now.timestamp()))
    environment = os.environ | {"HOME": str(resolve_usage_home(home))}
    if state_dir is not None:
        environment["ACC_TRACKER_STATE_DIR"] = str(state_dir)
    try:
        reply = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=SCAN_TIMEOUT_SECONDS, check=True)
        rows = json.loads(reply.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        logger.warning("Cannot read token rates: %s", error)
        rows = []
    print(rows, file=sys.stderr)
    return rows
