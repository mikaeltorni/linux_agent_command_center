"""test_afk_indicator checks: activity scenarios (split from tests/test_afk_indicator.py)."""

import json
import os
import subprocess
import sys
from pathlib import Path
import pytest

from test_afk_indicator_common import (
    SCRIPT,
    _ManualCanvas,
    _ManualWindow,
    _bg_canvas_spy,
    _load_afk_module,
    _load_indicator_with_stubbed_tk,
    _status_launcher,
    isolate_display_session,
)


def test_afk_shows_shared_daily_activity_at_bottom(monkeypatch, tmp_path):
    """Render the published commits, stars, and tokens below the agent cards.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import date, datetime, timezone
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_daily_activity", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING", "title": "Sample session"}]}))
    day = date.today().isoformat()
    (tmp_path / "daily_activity.json").write_text(json.dumps({"updated_at": datetime.now(timezone.utc).isoformat(), "commits_24h": 9, "daily": {"commits": {day: 7}, "stars": {day: 2}, "tokens": {day: 12000}}}))
    module.watch()
    calls = canvas.create_text.call_args_list
    heading = next(call for call in calls if call.kwargs.get("text") == "STARS GAINED  /  STARS LOST  /  COMMITS  /  TOKENS")
    agent = next(call for call in calls if call.kwargs.get("text") == "Sample session")
    assert heading.args[1] > agent.args[1]
    texts = [str(call.kwargs.get("text", "")) for call in calls]
    assert "DAILY ACTIVITY" not in texts, texts
    assert "STARS GAINED  /  STARS LOST  /  COMMITS  /  TOKENS" in texts, texts
    assert "★2" in texts and "7  12K" in texts, texts
    presence = next(call for call in calls if call.kwargs.get("tags") == "activity-presence")
    assert presence.kwargs["text"] == "0 running | 9 commits | 12K tokens | 0s total runtime | Unavailable as favourite model", texts
    assert "9 COMMITS (24H)" not in texts, texts
    assert any(text.startswith("W") and "12K" in text for text in texts), texts
    assert any(call.kwargs.get("tags") == "activity-token-meter" for call in canvas.create_rectangle.call_args_list)
    print(None)


def test_afk_presence_line_matches_discord_overlay_format(monkeypatch, tmp_path):
    """Aggregate the Discord rich presence overlay's trailing-24h stats into the same pipe-separated line.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import time
    from datetime import date, datetime, timedelta, timezone
    spec = importlib.util.spec_from_file_location("afk_presence", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = time.time()
    today = date.today()
    yesterday = today - timedelta(days=1)
    old = today - timedelta(days=10)
    stamp = datetime.fromtimestamp(now, timezone.utc).isoformat()
    (tmp_path / "daily_token_usage.json").write_text(json.dumps({"daily": {
        today.isoformat(): 400_000_000, yesterday.isoformat(): 270_000_000, old.isoformat(): 9_000_000_000,
    }}))
    (tmp_path / "daily_activity.json").write_text(json.dumps({
        "updated_at": stamp, "commits_24h": 4,
        "daily": {"commits": {today.isoformat(): 4}, "runtime": {today.isoformat(): {"seconds": 9000, "label": "2h30m", "color": "#78ff67"}}},
    }))
    status = {"by_note_id": {
        "a": {"phase": "RUNNING", "task_time_estimate": {"status": "estimated", "remaining_seconds": 120}},
        "b": {"phase": "RUNNING", "task_time_estimate": {"status": "estimated", "remaining_seconds": 0}},
        "c": {"phase": "RUNNING", "task_time_estimate": {"status": "estimating"}},
        "d": {"phase": "DONE"},
        "turn": {"phase": "RUNNING", "active_turn": True, "task_time_estimate": {"status": "learning"}},
        "clock": {"phase": "RUNNING", "run_active": True},
        "queued": {"phase": "RATE", "active_turn": True, "run_active": True},
    }}
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps(status))
    bar = {"total_running": 9, "providers": [{"agents": [
        {"model": "GPT-6.2 Sol", "kind": "codex", "reasoning_effort": "high", "last_activity_at": stamp},
        {"model": "GPT-6.2 Sol", "kind": "codex", "reasoning_effort": "high", "last_worked_at": stamp},
        {"model": "Other Model", "kind": "codex", "reasoning_effort": "low", "last_activity_at": stamp},
        {"model": "Stale Model", "kind": "codex", "last_activity_at": datetime.fromtimestamp(now - 90_000, timezone.utc).isoformat()},
    ]}]}
    (tmp_path / "model_status_bar.json").write_text(json.dumps(bar))
    activity = json.loads((tmp_path / "daily_activity.json").read_text())
    line = module.activity_presence_line(tmp_path, status, bar, activity, now)
    assert line == "4 running | 4 commits | 670M tokens | 2h30m total runtime | GPT-6.2 Sol (high) as favourite model", line
    print(None)


def test_afk_presence_falls_back_to_activity_and_sampled_runtime(monkeypatch, tmp_path):
    """Use the activity document's daily tokens and the sampled harness ledger when the primary files are missing, and prorate stale commits.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import time
    from datetime import date, datetime, timedelta, timezone
    spec = importlib.util.spec_from_file_location("afk_presence_fallback", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = time.time()
    today = date.today()
    yesterday = today - timedelta(days=1)
    stale = datetime.fromtimestamp(now - 3600, timezone.utc).isoformat()
    activity = {"updated_at": stale, "commits_24h": 99, "daily": {"commits": {today.isoformat(): 3}, "tokens": {today.isoformat(): 5_000, yesterday.isoformat(): 7_000}}}
    (tmp_path / "daily_activity.json").write_text(json.dumps(activity))
    (tmp_path / "daily_agent_runtime.json").write_text(json.dumps({"daily": {today.isoformat(): {"codex": 1800.0, "vibe": 1800.0}}}))
    line = module.activity_presence_line(tmp_path, {}, {}, activity, now)
    assert line == "0 running | 3 commits | 12K tokens | 1h00m total runtime | Unavailable as favourite model", line
    empty = tmp_path / "empty"
    empty.mkdir()
    assert module.activity_presence_line(empty, {}, {}, {}, now) is None
    print(None)


def test_draw_daily_activity_renders_presence_line_or_commits_heading(monkeypatch):
    """Draw the overlay-format presence line when provided, else the rolling commit heading.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from datetime import date
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_presence_draw", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    day = date.today().isoformat()
    activity = {"commits_24h": 9, "daily": {"commits": {day: 3}, "tokens": {day: 1000}}}
    monkeypatch.setattr(module, "measure_card_text", lambda _canvas, text, size, _bold: len(str(text)) * size)
    monkeypatch.setattr(module, "fit_card_text", lambda _canvas, text, _width, _size, bold=False: text)
    module.draw_daily_activity(canvas, activity, 600, 3000, 1.0, presence="1 running | 9 commits | 1K tokens | 5m total runtime | Model (low) as favourite model")
    calls = canvas.create_text.call_args_list
    presence = next(call for call in calls if call.kwargs.get("tags") == "activity-presence")
    assert presence.kwargs["text"] == "1 running | 9 commits | 1K tokens | 5m total runtime | Model (low) as favourite model"
    assert presence.args[0] == 48 and presence.args[1] == 600
    assert all(call.kwargs.get("text") != "9 COMMITS (24H)" for call in calls)
    canvas.reset_mock()
    module.draw_daily_activity(canvas, activity, 600, 3000, 1.0)
    calls = canvas.create_text.call_args_list
    assert any(call.kwargs.get("text") == "9 COMMITS (24H)" for call in calls), calls
    assert all(call.kwargs.get("tags") != "activity-presence" for call in calls)
    print(None)


def test_afk_daily_activity_shows_red_redstar_beside_star(monkeypatch):
    """Draw unsigned red losses and yellow gains together inside the same day.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from datetime import date, timedelta
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_redstar", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    today = date.today()
    day = today.isoformat()
    previous = (today - timedelta(days=1)).isoformat()
    future = (today + timedelta(days=1)).isoformat()
    activity = {"daily": {
        "commits": {day: 37}, "stars": {day: 2},
        "minus_stars": {day: 1, previous: 3, future: 99}, "tokens": {day: 5000},
        "runtime": {day: {"seconds": 63, "label": "1:03", "color": "#78ff67"}},
    }}
    monkeypatch.setattr(module, "measure_card_text", lambda _canvas, text, size, _bold: len(text) * size)
    module.draw_daily_activity(canvas, activity, 600, 800, 1.0)
    calls = canvas.create_text.call_args_list
    texts = [call.kwargs.get("text") for call in calls]
    red = next(call for call in calls if call.kwargs.get("text") == "★1")
    yellow = next(call for call in calls if call.kwargs.get("text") == "★2")
    other = next(call for call in calls if call.kwargs.get("text") == "37  5K")
    losses = [call.kwargs["text"] for call in calls if call.kwargs.get("tags") == "activity-redstar"]
    assert sorted(losses) == ["★1", "★3"]
    assert "-★1" not in texts and "★99" not in texts
    assert red.kwargs.get("fill") == "#ff6b6b" and yellow.kwargs.get("fill") == "#f6cf53"
    timer = next(call for call in calls if call.kwargs.get("tags") == "activity-runtime")
    weekday = (today.weekday() + 1) % 7
    row_top = 652 + weekday * 32
    cell_width = (800 - 2 * 48 - 46) / 12 - 3
    center = 94 + cell_width / 2
    assert red.args[1] == yellow.args[1] == row_top + 14.5
    assert other.args[1] < red.args[1] < timer.args[1]
    assert other.args[0] == timer.args[0] == center
    assert other.kwargs["anchor"] == timer.kwargs["anchor"] == "center"
    assert 94 <= red.args[0] < yellow.args[0] < center
    assert yellow.args[0] + len("★2") * yellow.kwargs["font"][1] <= center - len("37  5K") * other.kwargs["font"][1] / 2

    for gained, lost in ((0, 0), (1, 0), (0, 1)):
        canvas.reset_mock()
        activity["daily"]["stars"] = {day: gained}
        activity["daily"]["minus_stars"] = {day: lost}
        module.draw_daily_activity(canvas, activity, 600, 3000, 1.0)
        calls = canvas.create_text.call_args_list
        left = 94
        painted_width = (3000 - 2 * 48 - 46) / 12 - 3
        for label in ("37  5K", "1:03"):
            metric = next(call for call in calls if call.kwargs.get("text") == label)
            assert metric.args[0] == left + painted_width / 2
            assert metric.kwargs["anchor"] == "center"
        star_calls = [call for call in calls if call.kwargs.get("tags") in ("activity-star", "activity-redstar")]
        assert len(star_calls) == gained + lost
        if star_calls:
            single = star_calls[0]
            drawn_width = len("★1") * single.kwargs["font"][1]
            assert abs(single.args[0] + drawn_width / 2 - (left + painted_width / 4)) < 0.001
            assert single.args[1] == row_top + 14.5
    print(None)


def test_afk_week_headers_show_smaller_centered_day_month_date(monkeypatch):
    """Draw each column's Sunday as day.month without a year, smaller and centered below the weekly header.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    import re
    from datetime import date, timedelta
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_week_date", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    today = date.today()
    day = today.isoformat()
    activity = {"daily": {
        "commits": {day: 3}, "stars": {day: 1}, "tokens": {day: 12000},
        "runtime": {day: {"seconds": 63, "label": "1:03", "color": "#78ff67"}},
    }}
    monkeypatch.setattr(module, "measure_card_text", lambda _canvas, text, size, _bold: len(text) * size)
    top, width, scale = 600, 3000, 1.0
    module.draw_daily_activity(canvas, activity, top, width, scale)
    calls = canvas.create_text.call_args_list
    date_calls = [call for call in calls if call.kwargs.get("tags") == "activity-week-date"]
    assert len(date_calls) == 12
    header_y = top + 32 * scale
    start_y = header_y + 20 * scale
    cell_width = (width - 2 * 48 * scale - 46 * scale) / 12
    sunday = today - timedelta(days=(today.weekday() + 1) % 7)
    header_fonts = {call.args[0]: call.kwargs["font"][1] for call in calls
                    if re.fullmatch(r"W\d{2}  .+", str(call.kwargs.get("text", "")))}
    assert len(header_fonts) == 12
    for week, call in enumerate(date_calls):
        column_sunday = sunday - timedelta(weeks=week)
        expected = f"{column_sunday.day}.{column_sunday.month}"
        text = str(call.kwargs["text"])
        assert text == expected
        assert re.fullmatch(r"\d{1,2}\.\d{1,2}", text), text
        assert not re.search(r"\d{4}", text), text
        x = 48 * scale + 46 * scale + week * cell_width
        assert call.args[0] == x + cell_width / 2
        assert call.kwargs["anchor"] == "center"
        assert header_y < call.args[1] < start_y
        assert call.kwargs["font"][1] < header_fonts[call.args[0]]
    print(None)


def test_afk_daily_and_weekly_token_totals_use_billions(monkeypatch, tmp_path):
    """Show billion-token daily cells and weekly headers while retaining millions.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import date
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_billion_tokens", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    activity = tmp_path / "daily_activity.json"
    for amount, expected in ((999000000, "999M"), (1000000000, "1B"), (1500000000, "1.5B")):
        canvas.reset_mock()
        activity.write_text(json.dumps({"daily": {"tokens": {date.today().isoformat(): amount}}}))
        module.watch()
        texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
        assert expected in texts, (amount, texts)
        assert any(text.startswith("W") and expected in text for text in texts), (amount, texts)
    print(None)


def test_activity_token_labels_at_magnitude_boundaries():
    """Render compact token counts in both weekly and daily activity labels.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    from datetime import date
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_token_labels", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for count, expected in [(2500000, "2.5M"), (99900000, "99.9M"), (100000000, "100M"), (999000000, "999M"), (1650000000, "1.65B"), (10000000000, "10B")]:
        canvas = MagicMock()
        module.draw_daily_activity(canvas, {"daily": {"tokens": {date.today().isoformat(): count}}}, 0, 1920, 1)
        texts = [call.kwargs.get("text", "") for call in canvas.create_text.call_args_list]
        assert expected in texts, (count, texts)
        assert any(text.startswith("W") and text.endswith("  " + expected) for text in texts), (count, texts)
    print(None)


def test_draw_daily_activity_records_hoverable_day_cells(monkeypatch):
    """Record one hit box per past or current day cell for the hover popup.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from datetime import date, timedelta
    from unittest.mock import MagicMock
    module = _load_indicator_with_stubbed_tk("afk_day_cells")
    canvas = MagicMock()
    today = date.today()
    day = today.isoformat()
    future = (today + timedelta(days=1)).isoformat()
    monkeypatch.setattr(module, "measure_card_text", lambda _canvas, text, size, _bold: len(str(text)) * size)
    module.draw_daily_activity(canvas, {"daily": {"commits": {day: 3}, "tokens": {day: 1000}, "stars": {day: 1}, "minus_stars": {future: 9}}}, 600, 800, 1.0)
    cells = canvas._afk_day_cells
    keys = [box[4] for box in cells]
    assert day in keys and future not in keys
    assert all(box[4] <= day for box in cells)
    assert len(cells) == len({box[4] for box in cells}) <= 84
    weekday = (today.weekday() + 1) % 7
    cell_width = (800 - 2 * 48 - 46) / 12
    today_box = next(box for box in cells if box[4] == day)
    assert today_box[0] == 48 + 46
    assert today_box[1] == 600 + 32 + 20 + weekday * 22
    assert today_box[2] == today_box[0] + cell_width - 3
    assert today_box[3] == today_box[1] + 22 - 3
    print(None)


def test_day_cell_at_hit_tests_cell_boxes():
    """Return the hovered day cell box, or None outside every cell.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    module = _load_indicator_with_stubbed_tk("afk_day_cell_at")
    cells = [(10, 20, 50, 40, "2026-01-01"), (60, 20, 100, 40, "2026-01-02")]
    assert module.day_cell_at(cells, 30, 30)[4] == "2026-01-01"
    assert module.day_cell_at(cells, 100, 40)[4] == "2026-01-02"
    assert module.day_cell_at(cells, 55, 30) is None
    assert module.day_cell_at(cells, 5, 5) is None
    assert module.day_cell_at(None, 0, 0) is None
    print(None)


def test_harness_day_breakdown_splits_commits_by_runtime_share():
    """Attribute a day's commits to harnesses by runtime share with largest remainder.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    module = _load_indicator_with_stubbed_tk("afk_harness_breakdown")
    day = "2026-12-08"
    activity = {"daily": {
        "commits": {day: 5},
        "tokens": {day: 3000},
        "runtime_by_harness": {day: {
            "codex": {"seconds": 300, "label": "5:00", "color": "#ffbe85", "estimated": False},
            "vibe": {"seconds": 100, "label": "1:40", "color": "#ffd9a0", "estimated": True},
        }},
        "tokens_by_harness": {"codex": {day: 2000}, "vibe": {day: 1000}},
    }}
    rows = module.harness_day_breakdown(activity, day)
    assert [row["kind"] for row in rows] == ["codex", "vibe"]
    assert rows[0]["seconds"] == 300 and rows[0]["label"] == "5:00" and rows[0]["tokens"] == 2000
    assert rows[0]["estimated"] is False and rows[1]["estimated"] is True
    # 5 commits over a 300:100 runtime split give 4:1 by largest remainder.
    assert rows[0]["commits"] == 4 and rows[1]["commits"] == 1
    assert rows[0]["commits_estimated"] is True
    # Without any runtime the token share carries the attribution instead.
    token_only = {"daily": {"commits": {day: 2}, "tokens_by_harness": {"codex": {day: 3000}, "vibe": {day: 1000}}}}
    token_rows = module.harness_day_breakdown(token_only, day)
    assert token_rows[0]["commits"] == 2 and token_rows[1]["commits"] == 0
    # With neither runtime nor tokens, commits stay unattributed.
    empty = module.harness_day_breakdown({"daily": {"commits": {day: 2}}}, day)
    assert empty == []
    print(None)


def test_star_day_details_names_actors_per_repo():
    """List who starred and unstarred each repository on the hovered day.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    module = _load_indicator_with_stubbed_tk("afk_star_details")
    activity = {"projects": {
        "/home/x/other": {"slug": "", "star_actors": {"2026-12-08": {"added": [], "removed": ["d"]}}},
        "/home/x/proj": {"slug": "owner/proj", "star_actors": {"2026-12-08": {"added": ["b", "a"], "removed": ["c"]}}},
        "/home/x/quiet": {"slug": "owner/quiet", "star_actors": {"2026-12-08": {"added": [], "removed": []}}},
    }}
    rows = module.star_day_details(activity, "2026-12-08")
    assert rows == [
        {"repo": "other", "added": [], "removed": ["d"]},
        {"repo": "owner/proj", "added": ["a", "b"], "removed": ["c"]},
    ]
    assert module.star_day_details(activity, "2026-12-09") == []
    print(None)


def test_day_detail_lines_compose_popup_content():
    """Compose the popup header, totals, star actors and per-harness rows for one day.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from datetime import date
    module = _load_indicator_with_stubbed_tk("afk_day_lines")
    day = "2026-12-08"
    activity = {
        "daily": {
            "commits": {day: 5}, "tokens": {day: 3000},
            "runtime": {day: {"seconds": 400, "label": "6:40", "color": "#ffce8f", "estimated": False}},
            "runtime_by_harness": {day: {"codex": {"seconds": 300, "label": "5:00", "color": "#ffbe85", "estimated": False}}},
            "tokens_by_harness": {"codex": {day: 2000}},
        },
        "projects": {"/home/x/proj": {"slug": "owner/proj", "star_actors": {day: {"added": ["a", "b"], "removed": ["c"]}}}},
    }
    lines = module.day_detail_lines(activity, day)
    texts = [text for text, _color, _bold in lines]
    assert texts[0] == date(2026, 12, 8).strftime("%a %Y-%m-%d")
    assert texts[1] == "commits 5  ·  tokens 3K  ·  time 6:40"
    assert "★ owner/proj  +a, +b" in texts
    assert "✖ owner/proj  -c" in texts
    header = next(text for text in texts if "HARNESS" in text)
    assert header is not None
    row = next(text for text in texts if text.startswith("CODEX"))
    assert "5:00" in row and "2K" in row and "~5" in row
    colors = {text: color for text, color, _bold in lines}
    assert colors["★ owner/proj  +a, +b"] == "#f6cf53"
    assert colors["✖ owner/proj  -c"] == "#ff6b6b"
    empty = module.day_detail_lines({}, "2026-12-08")
    assert empty[-1][0] == "no activity recorded"
    print(None)


def test_day_motion_handler_shows_instant_half_opacity_popup(monkeypatch):
    """Show a 50%-opacity popup instantly on cell hover and hide it off the cells.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from datetime import date
    from unittest.mock import MagicMock
    module = _load_indicator_with_stubbed_tk("afk_day_popup")
    canvas = MagicMock()
    window = MagicMock()
    popup = MagicMock()
    popup.winfo_reqwidth.return_value = 260
    popup.winfo_reqheight.return_value = 120
    tk_mock = MagicMock()
    tk_mock.Toplevel.return_value = popup
    monkeypatch.setattr(module, "tk", tk_mock)
    monkeypatch.setattr(module, "measure_card_text", lambda _canvas, text, size, _bold: len(str(text)) * size)
    canvas.winfo_screenwidth.return_value = 1920
    canvas.winfo_screenheight.return_value = 1080
    canvas.winfo_rootx.return_value = 0
    canvas.winfo_rooty.return_value = 0
    day = date.today().isoformat()
    cell = (94.0, 700.0, 150.0, 719.0, day)
    canvas._afk_day_cells = [cell]
    canvas._afk_activity = {"daily": {"commits": {day: 2}}}
    handler = module.make_day_motion_handler(window, canvas)
    event = MagicMock()
    event.x, event.y = 100.0, 710.0
    handler(event)
    tk_mock.Toplevel.assert_called_once_with(window)
    popup.overrideredirect.assert_called_once_with(True)
    popup.attributes.assert_any_call("-topmost", True)
    popup.attributes.assert_any_call("-alpha", 0.5)
    assert module.DAY_POPUP_ALPHA == 0.5
    assert canvas._afk_day_popup is popup
    assert canvas._afk_popup_day == day
    # Above the cell, horizontally clamped to the screen: 122-130 -> 4, 700-120-8.
    assert popup.geometry.call_args.args[0] == "260x120+4+572"
    handler(event)
    assert tk_mock.Toplevel.call_count == 1
    event.x, event.y = 500.0, 710.0
    handler(event)
    popup.destroy.assert_called_once()
    assert canvas._afk_day_popup is None
    assert canvas._afk_popup_day is None
    print(None)


def test_reanchor_day_popup_hides_when_cell_disappears():
    """Hide an open popup after a redraw that no longer contains its day cell.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from unittest.mock import MagicMock
    module = _load_indicator_with_stubbed_tk("afk_reanchor")
    canvas = MagicMock()
    popup = MagicMock()
    canvas._afk_day_popup = popup
    canvas._afk_popup_day = "2026-12-08"
    canvas._afk_day_cells = []
    assert module.reanchor_day_popup(MagicMock(), canvas) is None
    popup.destroy.assert_called_once()
    assert canvas._afk_day_popup is None
    print(None)


def test_afk_presence_ranks_favorite_model_by_24h_usage_over_session_count(tmp_path):
    """Rank the favourite model by 24h usage instead of open session counts.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import importlib.util
    import time
    from datetime import date, datetime, timezone
    spec = importlib.util.spec_from_file_location("afk_presence_usage", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = time.time()
    today = date.today().isoformat()
    stamp = datetime.fromtimestamp(now, timezone.utc).isoformat()
    bar = {"providers": [
        {"kind": "antigravity", "agents": [
            {"model": "Gemini 4 Neon", "kind": "antigravity", "reasoning_effort": "high", "last_worked_at": stamp}
            for _ in range(5)
        ]},
        {"kind": "vibe", "agents": [
            {"model": "Mistral 5 Flash", "kind": "vibe", "last_worked_at": stamp},
        ]},
    ]}
    activity = {"daily": {
        "runtime": {today: {"seconds": 20100}},
        "runtime_by_harness": {today: {
            "antigravity": {"seconds": 4300},
            "vibe": {"seconds": 15800},
        }},
    }}
    line = module.activity_presence_line(tmp_path, {}, bar, activity, now)
    assert line.endswith("| Mistral 5 Flash as favourite model"), line
    print(None)


def test_show_day_popup_withdraws_before_positioning(monkeypatch):
    """Withdraw the popup Toplevel before update_idletasks so Tk never maps it on monitor 1.

    Parameters: monkeypatch - isolated Tk doubles.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from datetime import date
    from unittest.mock import MagicMock
    module = _load_indicator_with_stubbed_tk("afk_day_popup_order")
    canvas = MagicMock()
    window = MagicMock()
    order = []
    popup = MagicMock()
    popup.winfo_reqwidth.return_value = 260
    popup.winfo_reqheight.return_value = 120
    popup.withdraw.side_effect = lambda: order.append("withdraw")
    popup.update_idletasks.side_effect = lambda: order.append("update_idletasks")
    popup.geometry.side_effect = lambda value: order.append(("geometry", value))
    popup.deiconify.side_effect = lambda: order.append("deiconify")
    popup.lift.side_effect = lambda: order.append("lift")
    tk_mock = MagicMock()
    tk_mock.Toplevel.return_value = popup
    monkeypatch.setattr(module, "tk", tk_mock)
    monkeypatch.setattr(module, "measure_card_text", lambda _canvas, text, size, _bold: len(str(text)) * size)
    canvas.winfo_screenwidth.return_value = 6000
    canvas.winfo_screenheight.return_value = 5384
    canvas.winfo_rootx.return_value = 192
    canvas.winfo_rooty.return_value = 2268
    canvas._afk_monitor_geometry = "3840x2160+0+2160"
    day = date.today().isoformat()
    cell = (100.0, 1500.0, 180.0, 1530.0, day)
    module.show_day_popup(window, canvas, {"daily": {"commits": {day: 2}}}, cell)
    assert order.index("withdraw") < order.index("update_idletasks")
    geometry_index = next(index for index, item in enumerate(order) if isinstance(item, tuple) and item[0] == "geometry")
    assert order.index("update_idletasks") < geometry_index < order.index("deiconify") < order.index("lift")
    assert order[geometry_index] == ("geometry", "260x120+202+3640")
    print(None)


def test_day_cell_click_shows_popup_without_closing_dashboard(monkeypatch, tmp_path):
    """Clicking a day cell opens its breakdown popup on the dashboard monitor without dismissing.

    Parameters: monkeypatch - isolated desktop doubles; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from datetime import date
    from types import SimpleNamespace
    from test_afk_indicator_common import _ManualCanvas, _ManualWindow, _load_afk_module
    module = _load_afk_module("acc_afk_day_click")
    window = _ManualWindow()
    canvas = _ManualCanvas()
    day = date.today().isoformat()
    cell = (100.0, 1500.0, 180.0, 1530.0, day)
    shown = []

    def fake_draw(target_canvas, _snapshot, _viewport):
        """Populate day cells and empty card regions on the test canvas.

        Parameters: target_canvas - manual canvas; _snapshot - dashboard data; _viewport - dimensions.
        Returns: empty list.
        """
        print(f"target_canvas={target_canvas} _snapshot=<redacted> _viewport={_viewport}")
        target_canvas._afk_card_regions = []
        target_canvas._afk_day_cells = [cell]
        result = []
        print(result)
        return result

    def fake_show(win, target_canvas, activity, target_cell):
        """Record a day popup invocation from a day-cell click.

        Parameters: win - dashboard window; target_canvas - canvas; activity - daily activity; target_cell - clicked cell.
        Returns: marker object.
        """
        print(f"win={win} target_canvas={target_canvas} activity=<redacted> target_cell={target_cell}")
        shown.append((win, target_canvas, target_cell, getattr(target_canvas, "_afk_monitor_geometry", None)))
        result = object()
        print(result)
        return result

    monkeypatch.setattr(module, "tk", SimpleNamespace(Tk=lambda: window, Canvas=lambda *a, **k: canvas))
    monkeypatch.setattr(module, "primary_geometry", lambda: "3840x2160+0+2160")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 0)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "draw_dashboard", fake_draw)
    monkeypatch.setattr(module, "show_day_popup", fake_show)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text('{"entries": []}')
    module.watch(manual=True)
    canvas.handlers["<Button-1>"](SimpleNamespace(x=120.0, y=1510.0))
    assert not window.destroyed
    assert shown == [(window, canvas, cell, "3840x2160+0+2160")]
    print(None)


def test_afk_presence_counts_active_subagents_without_explicit_mention(tmp_path):
    """Count active subagents on running agents in the AFK presence running total without mentioning subagents.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import importlib.util
    import time
    spec = importlib.util.spec_from_file_location("afk_presence_subagents", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = time.time()
    status = {"by_note_id": {
        "a": {"phase": "RUNNING", "active_turn": True, "active_subagents": 2},
        "b": {"phase": "RUNNING", "run_active": True},
        "c": {"phase": "DONE", "active_subagents": 5},
    }}
    line = module.activity_presence_line(tmp_path, status, {}, {}, now)
    assert line.startswith("4 running | "), line
    assert "subagent" not in line.lower(), line
    print(None)
