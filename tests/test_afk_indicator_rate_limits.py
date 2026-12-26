"""test_afk_indicator checks: rate_limits scenarios (split from tests/test_afk_indicator.py)."""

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


def test_afk_watcher_displays_codex_rate_status(monkeypatch, tmp_path):
    """Show each Codex account's observed 5-hour and weekly remaining limits.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_rate_status", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1100
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path / "tracker"))
    (tmp_path / "tracker").mkdir()
    (tmp_path / "tracker/agent_status_snapshot.json").write_text(json.dumps({"entries":[{"phase":"RUNNING", "tmux_name":"active"}]}))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    status = tmp_path / "agentic-cli-status/status.json"
    status.parent.mkdir()
    status.write_text(json.dumps({"clis":{"codex":{"instances":[{"id":1,"windows":[{"label":"5h","used_percent":20},{"label":"week","used_percent":60}]}]}}}))
    module.watch()
    texts = " ".join(str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    for expected in ("Codex", "5h", "80%", "week", "40%"):
        assert expected.lower() in texts.lower(), (expected, texts)
    print(None)


def test_afk_shows_observed_rate_for_each_running_codex_account(monkeypatch, tmp_path):
    """Render projected depletion or the measured zero-rate outcome for running accounts.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - isolated tracker and poller state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock

    spec = importlib.util.spec_from_file_location("afk_active_rate", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1200
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "2000x1333+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    now = 1795600987
    monkeypatch.setattr(module.time, "time", lambda: now)

    running = {"kind": "codex", "phase": "RUNNING", "run_active": True}
    entries = [
        {**running, "codex_instance": "1", "title": "Waiting for background terminal"},
        {"kind": "codex", "phase": "DONE", "codex_instance": "1"},
        {**running, "codex_instance": "2"},
        {"kind": "codex", "phase": "RATE", "codex_instance": "3",
         "queued_reset_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()},
        {**running, "kind": "grok", "codex_instance": "3"},
        {**running, "codex_instance": "4"},
        {**running, "codex_instance": "5"},
    ]
    tracker = tmp_path / "agent_status_snapshot.json"
    tracker.write_text(json.dumps({"entries": entries}))
    usage = {"label": "5h", "used_percent": 82, "resets_at": now + 14400}
    flat = {"exhaustion_state": "flat", "exhaustion_valid_until": now + 30}
    projected = {"exhaustion_state": "active", "exhaustion_at": now + 1800,
                 "exhaustion_valid_until": now + 30}
    poller = tmp_path / "agentic-cli-status/status.json"
    poller.parent.mkdir()
    poller.write_text(json.dumps({"clis": {"codex": {"instances": [
        {"id": 1, "windows": [{**usage, **flat}]},
        {"id": 2, "windows": [{**usage, **projected}]},
        {"id": 3, "windows": [{**usage, **flat}]},
        {"id": 4, "windows": [{**usage, **flat, "exhaustion_valid_until": now}]},
        {"id": 5, "stale": True, "windows": [{**usage, **flat}]},
    ]}}}))

    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--watch"])
    module.main()
    calls = canvas.create_text.call_args_list
    expected = {
        "CX1": "Observed rate · 0%/h · no depletion",
        "CX2": "Projected limit",
        "CX3": None,
        "CX4": "Observed rate · 0%/h · no depletion",
        "CX5": "Observed rate · 0%/h · no depletion",
    }
    for account, rate in expected.items():
        account_label = next(call for call in calls if call.kwargs.get("text") == account)
        row_text = [str(call.kwargs.get("text", "")) for call in calls
                    if call.args[1] == account_label.args[1]
                    and call.kwargs.get("text") != account
                    and not str(call.kwargs.get("text", "")).startswith("5h ")]
        if rate is None:
            assert not row_text, (account, row_text)
        else:
            assert any(text.startswith(rate) for text in row_text), (account, row_text)
        if account == "CX2":
            assert any("30:00" in text for text in row_text), (account, row_text)

    entries[0]["phase"] = "DONE"
    tracker.write_text(json.dumps({"entries": entries}))
    canvas.create_text.reset_mock()
    window.after.call_args.args[1]()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    # CX1 finished; only the late CX4 and stale CX5 sessions still show their flat rate.
    assert sum(text.startswith("Observed rate · 0%/h") for text in texts) == 2, texts
    assert any(text.startswith("Projected limit") for text in texts)
    print(None)


def test_afk_estimated_rate_time_shares_each_instance_row(monkeypatch, tmp_path):
    """Draw each account's projected rate time on the same row as its quota windows.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_same_row_rate", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1200
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "2000x1333+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING", "kind": "codex", "codex_instance": str(index)} for index in (1, 2, 3)]}))
    now = 1795600987
    monkeypatch.setattr(module.time, "time", lambda: now)
    five_hour = {"label": "5h", "used_percent": 40, "resets_at": now + 10800,
                 "exhaustion_state": "active", "exhaustion_at": now + 3600, "exhaustion_valid_until": now + 30}
    weekly = {"label": "week", "used_percent": 60, "resets_at": now + 86400}
    status = {"clis": {"codex": {"instances": [
        {"id": index, "windows": [dict(five_hour), dict(weekly)]} for index in (1, 2, 3)
    ]}}}
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    path.write_text(json.dumps(status))
    module.watch()
    calls = canvas.create_text.call_args_list
    scale = 1800 / 1600
    labels = [next(call for call in calls if call.kwargs.get("text") == f"CX{index}") for index in (1, 2, 3)]
    for index, label in enumerate(labels, 1):
        row_calls = [call for call in calls if call.args[1] == label.args[1]]
        summaries = [call for call in row_calls if str(call.kwargs.get("text", "")).startswith("5h ")]
        rates = [call for call in row_calls if str(call.kwargs.get("text", "")).startswith("Projected limit")]
        assert len(summaries) == 1 and len(rates) == 1, (index, [call.kwargs.get("text") for call in row_calls])
        assert rates[0].args[0] > summaries[0].args[0], (index, rates[0].args, summaries[0].args)
        assert datetime.fromtimestamp(now + 3600).strftime("%H:%M") in rates[0].kwargs["text"], rates[0]
        assert not any(call.args[1] == label.args[1] + 21 * scale for call in calls), index
    assert abs(labels[1].args[1] - labels[0].args[1] - 26 * scale) < 1e-9, labels
    assert abs(labels[2].args[1] - labels[1].args[1] - 26 * scale) < 1e-9, labels
    panel = next(call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") == "#101f2d")
    assert abs(panel.args[3] - (134 + 26 * 3) * scale) < 1e-9, panel
    print(None)


def test_afk_forecasts_are_visible_without_hover(monkeypatch, tmp_path):
    """Display measured before-reset and after-reset projections without interaction.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_forecast", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1100
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path / "tracker"))
    (tmp_path / "tracker").mkdir()
    (tmp_path / "tracker/agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING", "kind": "codex", "codex_instance": str(index)} for index in (1,)]}))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    status = tmp_path / "agentic-cli-status/status.json"
    status.parent.mkdir()
    now = 1794480000
    monkeypatch.setattr(module.time, "time", lambda: now)
    status.write_text(json.dumps({"clis": {"codex": {"instances": [
        {"id": 1, "plan": "pro", "windows": [
            {"label": "5h", "used_percent": 20, "resets_at": now + 7200, "exhaustion_state": "active",
             "exhaustion_at": now + 480, "exhaustion_valid_until": now + 30},
            {"label": "week", "used_percent": 60, "resets_at": now + 10800, "exhaustion_state": "after_reset",
             "exhaustion_at": now + 14400, "exhaustion_valid_until": now + 30},
        ]},
    ]}}}))
    module.watch()
    texts = " ".join(str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    assert texts.count("Projected limit") == 2 and "before reset" in texts and "after reset" in texts, texts
    print(None)


def test_afk_explains_missing_codex_limits(monkeypatch, tmp_path):
    """Keep a visible unavailable state when the rate-limit poller has no data.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_missing_limits", SCRIPT)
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
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries":[{"phase":"RUNNING", "tmux_name":"active"}]}))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    module.watch()
    texts = " ".join(str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    assert "Codex limits unavailable" in texts
    print(None)


def test_limit_forecasts_show_local_time_color_and_reset_difference(monkeypatch, tmp_path):
    """Compare each forecast with its own reset and color the result.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_forecast_compare", SCRIPT)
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
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING", "kind": "codex", "codex_instance": str(index)} for index in (1,)]}))
    now = 1794480000
    monkeypatch.setattr(module.time, "time", lambda: now)
    status = {"generated_at": now, "clis": {"codex": {"instances": [{"id": 1, "plan": "pro", "observed_at": now, "windows": [
        {"label": "5h", "used_percent": 50, "resets_at": now + 10800, "exhaustion_at": now + 3600, "exhaustion_valid_until": now + 30, "exhaustion_state": "active"},
        {"label": "week", "used_percent": 50, "resets_at": now + 7200, "exhaustion_state": "after_reset", "exhaustion_at": now + 10800, "exhaustion_valid_until": now + 30}
    ]}]}}}
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    path.write_text(json.dumps(status))
    module.watch()
    calls = canvas.create_text.call_args_list
    before = next(call for call in calls if "Projected limit" in str(call.kwargs.get("text", "")) and datetime.fromtimestamp(now + 3600).strftime("%H:%M") in str(call.kwargs.get("text", "")))
    after = next(call for call in calls if "Projected limit" in str(call.kwargs.get("text", "")) and datetime.fromtimestamp(now + 10800).strftime("%H:%M") in str(call.kwargs.get("text", "")))
    assert " · 2h0m before reset" in before.kwargs["text"] and before.kwargs["fill"] == "#ff7185", before
    assert " · 1h0m after reset" in after.kwargs["text"] and after.kwargs["fill"] == "#42e68b", after
    print(None)


def test_projected_limit_line_shows_countdown_timer_in_panel_format():
    """Format the projected-limit countdown like the panel's other timers.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    spec = importlib.util.spec_from_file_location("afk_projected_timer", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = 1794480000
    print(f"now={now}")
    cases = [
        (now + 3599, "59:59"),
        (now + 1800, "30:00"),
        (now + 3600, "1h0m"),
        (now + 16920, "4h42m"),
        (now + 37 * 3600, "1d13h"),
    ]
    for deadline, timer in cases:
        print(f"deadline={deadline} timer={timer}")
        window = {"exhaustion_state": "active", "exhaustion_at": deadline,
                  "exhaustion_valid_until": now + 30, "resets_at": now + 10800}
        text, color = module.quota_rate_text(window, now, False, True)
        assert text.startswith("Projected limit") and f"  ·  {timer}" in text, (deadline, text)
    window = {"exhaustion_state": "active", "exhaustion_at": now + 16920,
              "exhaustion_valid_until": now + 30}
    text, color = module.quota_rate_text(window, now, False, True)
    assert "  ·  4h42m" in text and "reset" not in text, text
    text, color = module.quota_rate_text({"exhaustion_state": "flat", "exhaustion_valid_until": now + 30}, now, False, True)
    assert text == "Observed rate · 0%/h · no depletion", text
    print(None)


def test_afk_retains_late_and_hides_unmeasured_limit_projections(monkeypatch, tmp_path):
    """Keep measured forecasts through late or stale polls and hide unmeasured ones.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_forecast_edges", SCRIPT)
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
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING", "kind": "codex", "codex_instance": str(index)} for index in (1, 2, 3, 4)]}))
    now = 1794480000
    monkeypatch.setattr(module.time, "time", lambda: now)
    measured = {"exhaustion_state": "active", "exhaustion_at": now + 3600,
                "exhaustion_valid_until": now + 30, "exhaustion_seconds": 3600}
    status = {"generated_at": now, "clis": {"codex": {"instances": [
        {"id": 1, "plan": "pro", "windows": [
            {"label": "5h", "used_percent": 40, "resets_at": now + 3600, **measured},
            {"label": "week", "used_percent": 90, "resets_at": now + 7200,
             "exhaustion_state": "idle"},
        ]},
        {"id": 2, "plan": "pro", "windows": [
            {"label": "5h", "used_percent": 80, "resets_at": now + 3600,
             **measured, "exhaustion_valid_until": now},
            {"label": "week", "used_percent": 70, "resets_at": now + 7200,
             "exhaustion_state": "estimating"},
        ]},
        {"id": 3, "plan": "pro", "windows": [
            {"label": "5h", "used_percent": 60, "resets_at": now + 3600, "exhaustion_seconds": 480},
        ]},
        {"id": 4, "stale": True, "windows": [
            {"label": "5h", "used_percent": 50, "resets_at": now + 3600, **measured},
        ]},
    ]}}}
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    path.write_text(json.dumps(status))
    module.watch()
    calls = canvas.create_text.call_args_list
    texts = [str(call.kwargs.get("text", "")) for call in calls]
    projections = [call for call in calls if "Projected limit" in str(call.kwargs.get("text", ""))]
    # Accounts 1, 2 (late poll) and 4 (stale) were measured; the other windows never were.
    assert len(projections) == 3, texts
    assert all("00:00 at reset" in call.kwargs["text"] for call in projections)
    assert all(call.kwargs["fill"] == "#42e68b" for call in projections)
    for remaining in (60, 10, 20, 30, 40, 50):
        assert any(f"{remaining}% left" in text and "reset" in text for text in texts), texts
    assert not any("estimating rate" in text or "rate unavailable" in text for text in texts), texts
    print(None)


def test_afk_shows_both_reset_times_and_missing_values(monkeypatch, tmp_path):
    """Show distance-aware local 5h and weekly reset times without fabricating missing values.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_reset_times", SCRIPT)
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
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    now = 1794480000
    monkeypatch.setattr(module.time, "time", lambda: now)
    status = {"generated_at": now, "clis": {"codex": {"instances": [{"id": 1, "windows": [
        {"label": "5h", "used_percent": 40, "resets_at": now + 3600},
        {"label": "week", "used_percent": 80, "resets_at": now + 345600},
        {"label": "other", "used_percent": 20, "resets_at": None}
    ]}]}}}
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    path.write_text(json.dumps(status))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    for label, stamp, fmt in (("5h", now + 3600, "%H:%M"), ("week", now + 345600, "%a %H:%M")):
        expected = datetime.fromtimestamp(stamp).astimezone().strftime(fmt)
        assert any(label in text and f"reset {expected}" in text for text in texts), (label, expected, texts)
    assert any("other" in text and "reset unavailable" in text for text in texts), texts
    print(None)


def test_reset_label_format_follows_remaining_distance(monkeypatch, tmp_path):
    """Render reset labels by distance: clock time under a day, weekday within a week, date beyond.

    Parameters: monkeypatch - isolated clock; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime
    spec = importlib.util.spec_from_file_location("afk_reset_distance", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = 1794480000
    monkeypatch.setattr(module.time, "time", lambda: now)
    codex_windows = [
        {"label": "5h", "used_percent": 40, "resets_at": now + 3600},
        {"label": "day", "used_percent": 40, "resets_at": now + 86400},
        {"label": "week", "used_percent": 80, "resets_at": now + 345600},
        {"label": "edge", "used_percent": 10, "resets_at": now + 7 * 86400},
        {"label": "month", "used_percent": 4, "resets_at": now + 28 * 86400},
        {"label": "other", "used_percent": 20, "resets_at": None},
    ]
    status = {"clis": {
        "codex": {"instances": [{"id": 1, "windows": codex_windows}]},
        "vibe": {"available": True, "windows": [{"label": "month", "used_percent": 4, "resets_at": now + 28 * 86400}]},
    }}

    def local(stamp, fmt):
        """Format an epoch in the local timezone.

        Parameters: stamp - epoch seconds; fmt - strftime pattern.
        Returns: the formatted local time.
        """
        print(f"stamp={stamp} fmt={fmt}")
        result = datetime.fromtimestamp(stamp).astimezone().strftime(fmt)
        print(result)
        return result

    rows = module.codex_limit_lines(status, 1, set())
    summaries = {piece[0].split()[0]: piece[0] for piece in rows[0][2]}
    assert summaries["5h"].endswith(f"reset {local(now + 3600, '%H:%M')}"), summaries["5h"]
    assert local(now + 3600, "%a") not in summaries["5h"], summaries["5h"]
    assert summaries["day"].endswith(f"reset {local(now + 86400, '%a %H:%M')}"), summaries["day"]
    assert summaries["week"].endswith(f"reset {local(now + 345600, '%a %H:%M')}"), summaries["week"]
    assert local(now + 345600, "%d %b") not in summaries["week"], summaries["week"]
    assert summaries["edge"].endswith(f"reset {local(now + 7 * 86400, '%a %H:%M')}"), summaries["edge"]
    assert summaries["month"].endswith(f"reset {local(now + 28 * 86400, '%a %d %b %H:%M')}"), summaries["month"]
    assert "reset unavailable" in summaries["other"], summaries["other"]
    vibe = module.vibe_limit_line(status, now)
    assert vibe[0] == "Mistral Vibe", vibe
    assert vibe[2][0][0].endswith(f"reset {local(now + 28 * 86400, '%a %d %b %H:%M')}"), vibe
    print(None)


def test_limit_windows_share_each_account_row(monkeypatch, tmp_path):
    """Place 5h and weekly details side by side under one account label.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_limit_rows", SCRIPT)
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
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    windows = [{"label": "5h", "used_percent": 10, "resets_at": 1794483600}, {"label": "week", "used_percent": 20, "resets_at": 1794825600}]
    status = {"clis": {"codex": {"instances": [{"id": 1, "windows": windows}, {"id": 2, "windows": windows}]}}}
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    path.write_text(json.dumps(status))
    module.watch()
    calls = canvas.create_text.call_args_list
    labels = [call for call in calls if call.kwargs.get("text") in ("CX1", "CX2")]
    five = [call for call in calls if str(call.kwargs.get("text", "")).startswith("5h ")]
    weekly = [call for call in calls if str(call.kwargs.get("text", "")).startswith("week ")]
    assert len(labels) == len(five) == len(weekly) == 2
    for index in range(2):
        assert labels[index].args[1] == five[index].args[1] == weekly[index].args[1]
        assert labels[index].args[0] < five[index].args[0] < weekly[index].args[0]
    assert labels[0].args[1] < labels[1].args[1]
    print(None)


def test_multiple_codex_instances_use_bottom_bar_labels_and_colors(monkeypatch, tmp_path):
    """Match CX account labels in usage rows and bare numbers left of card logos.

    The usage header keeps the ``CXn`` labels; each card shows only the bare
    account number left of the provider logo, in the same gradient color.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_codex_accounts", SCRIPT)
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
    rows = [{"tmux_name": f"agent-{i}", "phase": "RUNNING", "kind": "codex"} for i in (1, 2)]
    bar = {"codex_instance_count": 2, "providers": [{"agents": [{"tmux_name": f"agent-{i}", "codex_instance": i} for i in (1, 2)]}]}
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": rows}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps(bar))
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"clis": {"codex": {"instances": [{"id": i, "windows": [{"label": "5h", "used_percent": 10}]} for i in (1, 2)]}}}))
    module.watch()
    calls = canvas.create_text.call_args_list
    images = canvas.create_image.call_args_list
    for label, color in (("CX1", "#7ec8ff"), ("CX2", "#a856e8")):
        matches = [call for call in calls if call.kwargs.get("text") == label]
        assert len(matches) == 1 and all(call.kwargs.get("fill") == color for call in matches), matches
    for number, color in (("1", "#7ec8ff"), ("2", "#a856e8")):
        badges = [call for call in calls if call.kwargs.get("text") == number]
        assert len(badges) == 1 and badges[0].kwargs.get("fill") == color, badges
        # The bare number sits left of the provider logo on the card's title row.
        assert badges[0].kwargs.get("anchor") == "center", badges[0].kwargs
        assert any(img.args[1] == badges[0].args[1] and img.args[0] > badges[0].args[0] for img in images), badges[0].args
    print(None)


def test_pro_account_displays_weekly_forecast_without_five_hour_window(monkeypatch, tmp_path):
    """Keep Pro's weekly projection visible when no five-hour window exists.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_pro_weekly", SCRIPT)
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
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING", "kind": "codex", "codex_instance": str(index)} for index in (1,)]}))
    now = 1794480000
    monkeypatch.setattr(module.time, "time", lambda: now)
    status = {"generated_at": now, "clis": {"codex": {"instances": [{"id": 1, "plan": "pro", "windows": [
        {"label": "week", "used_percent": 45, "resets_at": now + 10800, "exhaustion_at": now + 3600, "exhaustion_valid_until": now + 30, "exhaustion_state": "active"}
    ]}]}}}
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    path.write_text(json.dumps(status))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert any("week 55% left" in text for text in texts), texts
    assert any("Projected limit" in text and datetime.fromtimestamp(now + 3600).strftime("%H:%M") in text for text in texts), texts
    print(None)


def test_weekly_forecast_is_only_shown_for_pro_per_account(monkeypatch, tmp_path):
    """Keep weekly usage and reset while restricting projections by account plan.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_plan_forecasts", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 1600
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING", "kind": "codex", "codex_instance": str(index)} for index in range(1, 6)]}))
    now = 1794480000
    monkeypatch.setattr(module.time, "time", lambda: now)
    accounts = []
    for index, plan in enumerate(("pro", "plus", "team", "enterprise", None), 1):
        weekly = {"label": "week", "used_percent": 20, "resets_at": now + 86400, "exhaustion_at": now + (index + 4) * 3600, "exhaustion_valid_until": now + 30, "exhaustion_state": "active"}
        five = {"label": "5h", "used_percent": 10, "resets_at": now + 10800, "exhaustion_at": now + 60, "exhaustion_valid_until": now + 30, "exhaustion_state": "active"}
        accounts.append({"id": index, "plan": plan, "windows": [weekly] if plan == "pro" else [five, weekly]})
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"generated_at": now, "clis": {"codex": {"instances": accounts}}}))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    forecasts = [text for text in texts if "Projected limit" in text]
    pro_time = datetime.fromtimestamp(now + 5 * 3600).strftime("%H:%M")
    assert len(forecasts) == 5 and any(pro_time in text for text in forecasts), forecasts
    assert sum(text.startswith("week 80% left") and "reset" in text for text in texts) == 5, texts
    for index in range(2, 6):
        omitted = datetime.fromtimestamp(now + (index + 4) * 3600).strftime("%H:%M")
        assert not any(omitted in text for text in forecasts), (index, forecasts)
    print(None)


def test_afk_reset_countdown_ticks_in_real_time(monkeypatch, tmp_path):
    """Update both reset countdowns each second and handle missing or past resets.

    Parameters: monkeypatch - isolated desktop, clock and filesystem probes; tmp_path - temporary state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_reset_countdown", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas, window = MagicMock(), MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    now = 1794480000
    clock = [now]
    monkeypatch.setattr(module.time, "time", lambda: clock[0])
    callbacks = [True]
    def next_tick(delay, callback):
        """Run exactly one subsequent watcher tick.

        Parameters: delay - requested delay; callback - scheduled refresh.
        Returns: None.
        """
        print(f"delay={delay} callback={callback}")
        if callbacks:
            callbacks.pop()
            clock[0] += 1
            callback()
        print(None)
    window.after.side_effect = next_tick
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    status = {"generated_at": now, "clis": {"codex": {"instances": [{"id": 1, "windows": [{"label": "5h", "used_percent": 20, "resets_at": now + 3600}, {"label": "week", "used_percent": 40, "resets_at": now + 90061}, {"label": "long", "used_percent": 40, "resets_at": now + 129600}, {"label": "longer", "used_percent": 40, "resets_at": now + 133200}, {"label": "missing", "used_percent": 10}, {"label": "past", "used_percent": 10, "resets_at": now - 5}]}]}}}
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    path.write_text(json.dumps(status))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert any("5h" in text and " · 1h0m · " in text for text in texts), texts
    assert any("5h" in text and " · 59:59 · " in text for text in texts), texts
    assert any("week" in text and " · 25h1m · " in text for text in texts), texts
    assert any("longer" in text and " · 1d13h · " in text for text in texts), texts
    assert any("long" in text and " · 1d12h · " in text for text in texts), texts
    assert any("long" in text and " · 35h59m · " in text for text in texts), texts
    assert any("missing" in text and "reset unavailable" in text for text in texts), texts
    assert any("past" in text and "reset due" in text for text in texts), texts
    print(None)


def test_afk_hides_forecast_when_displayed_remaining_is_zero(monkeypatch, tmp_path):
    """Omit exhausted projections while keeping reset countdown and nonzero forecasts.

    Parameters: monkeypatch - isolated desktop, clock and state; tmp_path - temporary tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_exhausted_projection", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1000
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module.time, "time", lambda: 1794480000)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING", "kind": "codex", "codex_instance": str(index)} for index in (1, 2)]}))
    path = tmp_path / "agentic-cli-status/status.json"
    path.parent.mkdir()
    now = 1794480000
    path.write_text(json.dumps({"generated_at": now, "clis": {"codex": {"instances": [{"id": 1, "plan": "pro", "windows": [{"label": "5h", "used_percent": 100, "resets_at": now + 3600, "exhaustion_at": now + 120, "exhaustion_valid_until": now + 30, "exhaustion_state": "active"}, {"label": "week", "used_percent": 99.7, "resets_at": now + 7200, "exhaustion_at": now + 180, "exhaustion_valid_until": now + 30, "exhaustion_state": "active"}]}, {"id": 2, "windows": [{"label": "5h", "used_percent": 99, "resets_at": now + 3600, "exhaustion_at": now + 240, "exhaustion_valid_until": now + 30, "exhaustion_state": "active"}]}]}}}))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert sum("0% left" in text and "reset" in text for text in texts) == 2, texts
    assert any(" · 1h0m · " in text for text in texts), texts
    assert sum("Projected limit" in text for text in texts) == 1, texts
    assert any("1% left" in text for text in texts), texts
    print(None)


def test_afk_dashboard_shows_vibe_monthly_line_like_codex(monkeypatch):
    """Render the Vibe monthly window in the same style as the Codex limit lines.

    Parameters: monkeypatch - isolated canvas fonts and fixed clock.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from datetime import datetime
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    spec = importlib.util.spec_from_file_location("afk_vibe_usage", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = 1794996464
    monkeypatch.setattr(module.time, "time", lambda: now)
    monkeypatch.setattr(module.tkfont, "Font", lambda **kwargs: SimpleNamespace(measure=lambda text: len(text) * 7))
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1920
    canvas.winfo_height.return_value = 1080
    reset = 1796083200
    reset_label = datetime.fromtimestamp(reset).astimezone().strftime("%a %d %b %H:%M")
    countdown = "12d13h"
    known = {"available": True, "windows": [{"label": "month", "used_percent": 17.5, "resets_at": reset}]}
    summary = f"month 82% left · {countdown} · reset {reset_label}"
    for vibe, expected in (
        (known, {"Mistral Vibe", summary}),
        ({**known, "windows": [{"label": "month", "used_percent": 100, "resets_at": reset}]},
         {"Mistral Vibe", f"month 0% left · {countdown} · reset {reset_label}"}),
        ({**known, "windows": [{"label": "month", "used_percent": 42}]},
         {"Mistral Vibe", "month 58% left · reset unavailable"}),
        ({**known, "stale": True}, set()),
        ({"available": False, "windows": []}, set()),
    ):
        canvas.reset_mock()
        module.draw_dashboard(canvas, {"codex_status": {"clis": {"vibe": vibe}}})
        texts = {call.kwargs.get("text") for call in canvas.create_text.call_args_list}
        assert expected <= texts, (vibe, texts)
        assert ("Mistral Vibe" in texts) == bool(expected), (vibe, texts)
    print(None)


@pytest.mark.parametrize("overrides, visible, status_message", [
    ({"enabled": True}, True, None),
    ({"stale": True}, False, None),
    ({"available": False}, False, None),
    ({"error": "quota request failed"}, False, None),
    ({"windows": [None, {"used_percent": "invalid"}]}, False, None),
    ({"windows": {"label": "5h"}}, False, None),
    ({"enabled": False}, False, None),
    ({"enabled": True, "stale": True}, True, "Waiting for quota refresh"),
    ({"enabled": True, "available": False, "windows": []}, True, "Waiting for quota refresh"),
    ({"enabled": True, "error": "Antigravity quota unavailable"}, True, "Quota unavailable · retrying"),
])
def test_afk_dashboard_shows_antigravity_quota_windows(monkeypatch, overrides, visible, status_message):
    """Render CC and Antigravity quotas or startup status alongside an active card.

    Parameters: monkeypatch - isolated fonts and clock; overrides - status fields for this case; visible - whether the quota row should be present; status_message - expected replacement for unavailable numbers.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} overrides={overrides} visible={visible} status_message={status_message}")
    import importlib.util
    from datetime import datetime
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    spec = importlib.util.spec_from_file_location("afk_antigravity_usage", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = 1794996464
    monkeypatch.setattr(module.time, "time", lambda: now)
    monkeypatch.setattr(module.tkfont, "Font", lambda **kwargs: SimpleNamespace(measure=lambda text: len(text) * 7))
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    canvas = MagicMock()
    hourly_reset = now + 3600
    weekly_reset = now + 4 * 86400
    hourly_label = datetime.fromtimestamp(hourly_reset).astimezone().strftime("%H:%M")
    weekly_label = datetime.fromtimestamp(weekly_reset).astimezone().strftime("%a %H:%M")
    antigravity = {
        "available": True,
        "windows": [
            {"label": "5h", "used_percent": 20, "resets_at": hourly_reset},
            {"label": "week", "used_percent": 40, "resets_at": weekly_reset},
            {"label": "Claude/GPT 5h", "used_percent": 100, "resets_at": hourly_reset},
            {"label": "Claude/GPT week", "used_percent": 50},
            None,
        ],
        **overrides,
    }
    module.draw_dashboard(canvas, {
        "entries": [{"kind": "antigravity", "phase": "RUNNING", "workspace": 1, "title": "Antigravity session"}],
        "codex_status": {"clis": {
            "antigravity": antigravity,
            "claude_code": {
                "available": True,
                "windows": [
                    {"label": "5h", "used_percent": 10, "resets_at": hourly_reset},
                    {"label": "week", "used_percent": 8, "resets_at": weekly_reset},
                ],
                **overrides,
            },
        }},
    }, (1920, 1080))
    positions = {call.kwargs["text"]: call.args[:2] for call in canvas.create_text.call_args_list}
    assert "Antigravity session" in positions
    assert ("CC" in positions) is visible, positions
    assert ("Antigravity" in positions) is visible, positions
    if visible:
        assert "AGENT USAGE  /  CODEX OBSERVED RATE" in positions
    if status_message:
        assert status_message in positions, positions
        assert not any("% left" in label for label in positions)
    elif visible:
        short = f"5h 90% left · 1h0m · reset {hourly_label}"
        week = f"week 92% left · 4d0h · reset {weekly_label}"
        assert positions["CC"][1] == positions[short][1] == positions[week][1] < positions["Antigravity"][1]
        assert positions[short][0] < positions[week][0]
        gemini_short = f"Gemini 5h 80% left · 1h0m · reset {hourly_label}"
        gemini_week = f"Gemini week 60% left · 4d0h · reset {weekly_label}"
        claude_short = f"Claude/GPT 5h 0% left · 1h0m · reset {hourly_label}"
        claude_week = "Claude/GPT week 50% left · reset unavailable"
        assert {gemini_short, gemini_week, claude_short, claude_week} <= positions.keys(), positions
        assert positions[gemini_short][0] == positions[claude_short][0]
        assert positions[gemini_week][0] == positions[claude_week][0]
        assert positions[gemini_short][1] == positions[gemini_week][1] < positions[claude_short][1]
        assert positions[claude_short][1] == positions[claude_week][1] < positions["Antigravity session"][1]
    print(None)


def test_afk_dashboard_vibe_line_shows_rate_estimation(monkeypatch):
    """Show the projected monthly limit and observed rate on the Vibe AFK line.

    Parameters: monkeypatch - isolated canvas fonts and fixed clock.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from datetime import datetime
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    spec = importlib.util.spec_from_file_location("afk_vibe_forecast", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = 1794996464
    monkeypatch.setattr(module.time, "time", lambda: now)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    monkeypatch.setattr(module.tkfont, "Font", lambda **kwargs: SimpleNamespace(measure=lambda text: len(text) * 7))
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1920
    canvas.winfo_height.return_value = 1080
    reset = 1796083200
    projected = {"label": "month", "used_percent": 50, "resets_at": reset,
                 "exhaustion_at": now + 3600, "exhaustion_valid_until": now + 30, "exhaustion_state": "active"}
    when = datetime.fromtimestamp(now + 3600).astimezone().strftime("%a %H:%M")
    canvas.reset_mock()
    running = {"entries": [{"kind": "vibe", "phase": "RUNNING", "workspace": 1, "title": "Vibe session"}]}
    module.draw_dashboard(canvas, {**running, "codex_status": {"clis": {"vibe": {"available": True, "windows": [projected]}}}})
    texts = {call.kwargs.get("text") for call in canvas.create_text.call_args_list}
    assert "Mistral Vibe" in texts and any(text.startswith("month 50% left") for text in texts), texts
    assert any(text.startswith("Projected limit") and when in text and " · 12d12h before reset" in text for text in texts), texts

    canvas.reset_mock()
    plain = {"available": True, "windows": [{"label": "month", "used_percent": 50, "resets_at": reset}]}
    module.draw_dashboard(canvas, {**running, "codex_status": {"clis": {"vibe": plain}}})
    texts = {call.kwargs.get("text") for call in canvas.create_text.call_args_list}
    assert "Observed rate · estimating" in texts, texts
    assert not any(text.startswith("Projected limit") for text in texts), texts

    canvas.reset_mock()
    module.draw_dashboard(canvas, {"codex_status": {"clis": {"vibe": plain}}})
    texts = {call.kwargs.get("text") for call in canvas.create_text.call_args_list}
    assert "Mistral Vibe" in texts and "Observed rate · estimating" not in texts, texts
    print(None)


def test_afk_antigravity_row_shows_estimated_rate_time_on_same_row(monkeypatch):
    """Show the projected limit and observed rate for Antigravity windows on the provider row.

    Parameters: monkeypatch - isolated canvas fonts and fixed clock.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from datetime import datetime
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    spec = importlib.util.spec_from_file_location("afk_antigravity_forecast", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = 1794996464
    monkeypatch.setattr(module.time, "time", lambda: now)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    monkeypatch.setattr(module.tkfont, "Font", lambda **kwargs: SimpleNamespace(measure=lambda text: len(text) * 7))
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1920
    canvas.winfo_height.return_value = 1080
    reset = now + 10800
    projected = {"label": "5h", "used_percent": 40, "resets_at": reset,
                 "exhaustion_at": now + 3600, "exhaustion_valid_until": now + 30, "exhaustion_state": "active"}
    exhausted = {"label": "Claude/GPT 5h", "used_percent": 100, "resets_at": reset}
    running = {"entries": [{"kind": "antigravity", "phase": "RUNNING", "workspace": 1, "title": "Antigravity session"}]}
    when = datetime.fromtimestamp(now + 3600).astimezone().strftime("%a %H:%M")

    canvas.reset_mock()
    module.draw_dashboard(canvas, {**running, "codex_status": {"clis": {"antigravity": {"available": True, "windows": [projected, exhausted]}}}})
    calls = canvas.create_text.call_args_list
    row_label = next(call for call in calls if call.kwargs.get("text") == "Antigravity")
    summary = next(call for call in calls if str(call.kwargs.get("text", "")).startswith("Gemini 5h "))
    projections = [call for call in calls if str(call.kwargs.get("text", "")).startswith("Projected limit")]
    assert len(projections) == 1, [call.kwargs.get("text") for call in calls]
    rate = projections[0]
    assert when in rate.kwargs["text"] and "1h0m" in rate.kwargs["text"] and "before reset" in rate.kwargs["text"], rate
    assert rate.args[1] == row_label.args[1] == summary.args[1], (rate.args, row_label.args, summary.args)
    assert rate.args[0] > summary.args[0], (rate.args, summary.args)

    canvas.reset_mock()
    plain = {"available": True, "windows": [{"label": "5h", "used_percent": 40, "resets_at": reset}]}
    module.draw_dashboard(canvas, {**running, "codex_status": {"clis": {"antigravity": plain}}})
    calls = canvas.create_text.call_args_list
    row_label = next(call for call in calls if call.kwargs.get("text") == "Antigravity")
    rates = [call for call in calls if str(call.kwargs.get("text", "")).startswith("Observed rate")]
    assert len(rates) == 1 and rates[0].kwargs["text"] == "Observed rate · estimating", rates
    assert rates[0].args[1] == row_label.args[1], (rates[0].args, row_label.args)
    assert not any(str(call.kwargs.get("text", "")).startswith("Projected limit") for call in calls), calls

    canvas.reset_mock()
    module.draw_dashboard(canvas, {"codex_status": {"clis": {"antigravity": plain}}})
    texts = {call.kwargs.get("text") for call in canvas.create_text.call_args_list}
    assert "Antigravity" in texts and "Observed rate · estimating" not in texts and not any(str(text).startswith("Projected limit") for text in texts), texts
    print(None)


def test_afk_antigravity_forecasts_are_scoped_to_active_model_pool(monkeypatch):
    """Show Antigravity rate forecasts only on the quota pool matching running sessions.

    Parameters: monkeypatch - isolated canvas fonts and fixed clock.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    spec = importlib.util.spec_from_file_location("afk_antigravity_pool_scope", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = 1794996464
    monkeypatch.setattr(module.time, "time", lambda: now)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    monkeypatch.setattr(module.tkfont, "Font", lambda **kwargs: SimpleNamespace(measure=lambda text: len(text) * 7))
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1920
    canvas.winfo_height.return_value = 1080
    reset = now + 10800
    antigravity = {
        "available": True,
        "windows": [
            {"label": "5h", "used_percent": 40, "resets_at": reset,
             "exhaustion_at": now + 3600, "exhaustion_state": "active"},
            {"label": "week", "used_percent": 20, "resets_at": now + 4 * 86400},
            {"label": "Claude/GPT 5h", "used_percent": 10, "resets_at": reset,
             "exhaustion_at": now + 5400, "exhaustion_state": "active"},
            {"label": "Claude/GPT week", "used_percent": 15, "resets_at": now + 4 * 86400},
        ],
    }

    gemini_only = {
        "entries": [{
            "kind": "antigravity",
            "phase": "RUNNING",
            "workspace": 1,
            "title": "Gemini task",
            "task_time_estimate": {"model": "gemini-4-neon-high"},
        }],
        "codex_status": {"clis": {"antigravity": antigravity}},
    }
    module.draw_dashboard(canvas, gemini_only)
    calls = canvas.create_text.call_args_list
    gemini_row = next(call for call in calls if str(call.kwargs.get("text", "")).startswith("Gemini 5h "))
    claude_row = next(call for call in calls if str(call.kwargs.get("text", "")).startswith("Claude/GPT 5h "))
    gemini_details = [
        str(call.kwargs.get("text", ""))
        for call in calls
        if call.args[1] == gemini_row.args[1]
        and (str(call.kwargs.get("text", "")).startswith("Projected limit")
             or str(call.kwargs.get("text", "")).startswith("Observed rate"))
    ]
    claude_details = [
        str(call.kwargs.get("text", ""))
        for call in calls
        if call.args[1] == claude_row.args[1]
        and (str(call.kwargs.get("text", "")).startswith("Projected limit")
             or str(call.kwargs.get("text", "")).startswith("Observed rate"))
    ]
    assert len(gemini_details) == 2, gemini_details
    assert not claude_details, claude_details

    canvas.reset_mock()
    claude_only = {
        "entries": [{
            "kind": "antigravity",
            "phase": "RUNNING",
            "workspace": 1,
            "title": "Claude task",
            "model": "claude-sonnet-5-5",
        }],
        "codex_status": {"clis": {"antigravity": antigravity}},
    }
    module.draw_dashboard(canvas, claude_only)
    calls = canvas.create_text.call_args_list
    gemini_row = next(call for call in calls if str(call.kwargs.get("text", "")).startswith("Gemini 5h "))
    claude_row = next(call for call in calls if str(call.kwargs.get("text", "")).startswith("Claude/GPT 5h "))
    gemini_details = [
        str(call.kwargs.get("text", ""))
        for call in calls
        if call.args[1] == gemini_row.args[1]
        and (str(call.kwargs.get("text", "")).startswith("Projected limit")
             or str(call.kwargs.get("text", "")).startswith("Observed rate"))
    ]
    claude_details = [
        str(call.kwargs.get("text", ""))
        for call in calls
        if call.args[1] == claude_row.args[1]
        and (str(call.kwargs.get("text", "")).startswith("Projected limit")
             or str(call.kwargs.get("text", "")).startswith("Observed rate"))
    ]
    assert not gemini_details, gemini_details
    assert len(claude_details) == 2, claude_details
    print(None)


def test_quota_rate_treats_over_horizon_projections_as_no_depletion():
    """Guard against century-scale exhaustion deadlines and near-zero usage rates.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util

    spec = importlib.util.spec_from_file_location("afk_over_horizon_rate", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = 1794996464

    far_deadline = {
        "label": "Claude/GPT 5h",
        "used_percent": 0,
        "resets_at": now + 1800,
        "exhaustion_state": "active",
        "exhaustion_at": now + 38005 * 86400,
    }
    assert module.retained_deadline(far_deadline, now) is None
    text, color = module.quota_rate_text(far_deadline, now, False, True)
    assert text == "Observed rate · 0%/h · no depletion", (text, color)
    assert color == "#b6c8d8", color

    tiny_rate = {
        "label": "Claude/GPT 5h",
        "used_percent": 0,
        "resets_at": now + 1800,
        "usage_rate": 3e-8,
    }
    assert module.retained_deadline(tiny_rate, now) is None
    text, color = module.quota_rate_text(tiny_rate, now, False, True)
    assert text == "Observed rate · 0%/h · no depletion", (text, color)
    assert color == "#b6c8d8", color

    normal = {
        "label": "5h",
        "used_percent": 40,
        "resets_at": now + 10800,
        "exhaustion_state": "active",
        "exhaustion_at": now + 3600,
    }
    assert module.retained_deadline(normal, now) == now + 3600
    text, color = module.quota_rate_text(normal, now, False, True)
    assert text.startswith("Projected limit") and "1h0m" in text, (text, color)
    print(None)
