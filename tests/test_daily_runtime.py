"""Regression checks for the shared daily runtime and AFK calendar."""

import importlib.util
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

from acc_activity_stats import publish_activity_snapshot


def test_daily_activity_publishes_parallel_runtime_across_local_midnight(tmp_path):
    """Persist summed active agent time by day without counting a tracker outage.

    Parameters: tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from acc_daily_runtime import RuntimeLedger

    ledger = RuntimeLedger(tmp_path)
    midnight = datetime(2026, 9, 24)
    start = midnight - timedelta(seconds=2)
    ledger.observe(start.timestamp(), {"codex": 2, "vibe": 1})
    ledger.observe((midnight + timedelta(seconds=3)).timestamp(), {})
    ledger.observe((midnight + timedelta(seconds=40)).timestamp(), {"codex": 1})
    ledger.observe((midnight + timedelta(seconds=42)).timestamp(), {})
    ledger = RuntimeLedger(tmp_path)
    ledger.observe((midnight + timedelta(seconds=100)).timestamp(), {})
    output = tmp_path / "daily_activity.json"
    snapshot = publish_activity_snapshot(
        tmp_path / "projects.json", tmp_path / "notes.conf",
        tmp_path / "daily_token_usage.json", output,
    )
    entries = snapshot["daily"]["runtime"]
    assert entries["2026-09-23"] == {"seconds": 6, "label": "6s", "color": "#ffbe85", "estimated": False}
    assert entries["2026-09-24"]["seconds"] == 11
    assert entries["2026-09-24"]["estimated"] is False
    print(None)


def test_afk_draws_runtime_with_published_color():
    """Render the shared duration beside the existing token data.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = Path(__file__).resolve().parents[1] / "scripts/acc_afk_indicator.py"
    spec = importlib.util.spec_from_file_location("afk_daily_runtime", source)
    indicator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(indicator)
    canvas = MagicMock()
    today = date.today().isoformat()
    indicator.draw_daily_activity(canvas, {"daily": {"tokens": {today: 1000}, "runtime": {
        today: {"seconds": 28800, "label": "8:00", "color": "#78ff67", "estimated": False},
    }}}, 0, 1920, 1)
    labels = [call.kwargs for call in canvas.create_text.call_args_list]
    assert any(label["text"] == "8:00" and label["fill"] == "#78ff67" for label in labels)
    assert any(label["text"] == "1K" for label in labels)
    print(None)
