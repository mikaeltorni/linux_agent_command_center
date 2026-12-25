"""Runs the native token scanner for the tests."""

import json
import os
import subprocess
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from rust_tools import tool_path


def calendar_day(timestamp: float) -> str:
    """Name the local day of a time.

    Parameters: timestamp - epoch seconds.
    Returns: the ISO date.
    """
    print(f"timestamp={timestamp}")
    result = datetime.fromtimestamp(timestamp).date().isoformat()
    print(result)
    return result


def collect_usage(home: Path, *, state_dir: Path, now: float | None = None, **environment: str) -> SimpleNamespace:
    """Scan a home once.

    Parameters: home - CLI history root; state_dir - tracker state; now - end of the rate windows; environment - extra variables.
    Returns: rates by harness, the published document and its totals.
    """
    print(f"home={home} state_dir={state_dir} now={now} environment={environment}")
    command = [tool_path("acc-harness-rates"), "--once", *([str(now)] if now is not None else [])]
    env = os.environ | {"HOME": str(home), "ACC_TRACKER_STATE_DIR": str(state_dir)} | environment
    reply = subprocess.run(command, env=env, capture_output=True, text=True, check=True, timeout=60)
    payload = json.loads((Path(state_dir) / "daily_token_usage.json").read_text(encoding="utf-8"))
    result = SimpleNamespace(rates={row["kind"]: row for row in json.loads(reply.stdout)}, payload=payload, daily=payload["daily"],
                             by_harness=payload["daily_by_harness"], by_project=payload["by_project"], diagnostics=reply.stderr)
    print(result)
    return result
