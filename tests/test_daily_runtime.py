"""Regression checks for the shared daily runtime and AFK calendar."""

import importlib.util
import json
import sqlite3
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
        today: {"seconds": 28800, "label": "8h00m", "color": "#78ff67", "estimated": False},
    }}}, 0, 1920, 1)
    labels = [call.kwargs for call in canvas.create_text.call_args_list]
    assert any(label["text"] == "8h00m" and label["fill"] == "#78ff67" for label in labels)
    assert any(label["text"] == "1K" for label in labels)
    print(None)


def test_daily_snapshot_recovers_retained_native_turns_without_counting_idle_or_copies(tmp_path):
    """Recover intervals from each native format with trustworthy turn boundaries.

    Parameters: tmp_path - isolated tracker and transcript files.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home, state = tmp_path / "home", tmp_path / "state"
    start = datetime(2026, 9, 24, 12)
    finish = start + timedelta(minutes=2)
    stamp = start.isoformat()
    end = finish.isoformat()
    codex = [
        {"type": "event_msg", "timestamp": stamp, "payload": {"type": "task_started", "turn_id": "turn-1"}},
        {"type": "response_item", "timestamp": (start + timedelta(seconds=20)).isoformat(),
         "payload": {"type": "function_call", "name": "request_user_input", "call_id": "ask"}},
        {"type": "response_item", "timestamp": (start + timedelta(seconds=80)).isoformat(),
         "payload": {"type": "function_call_output", "call_id": "ask"}},
        {"type": "event_msg", "timestamp": end, "payload": {"type": "task_complete", "turn_id": "turn-1", "duration_ms": 120000}},
        {"type": "event_msg", "timestamp": end, "payload": {"type": "task_started", "turn_id": "unfinished"}},
    ]
    records = {
        ".codex/sessions/rollout-1.jsonl": codex,
        ".codex-account-2/archived_sessions/rollout-1.jsonl": codex,
        ".codex-qwen/sessions/rollout-2.jsonl": [
            {"type": "event_msg", "timestamp": stamp, "payload": {"type": "task_started", "turn_id": "local-1"}},
            {"type": "event_msg", "timestamp": end, "payload": {"type": "turn_aborted", "turn_id": "local-1"}},
        ],
        ".claude/projects/app/chat.jsonl": [
            {"type": "system", "subtype": "turn_duration", "timestamp": end, "durationMs": 30000, "uuid": "claude-turn"},
        ],
        ".grok/sessions/example/conversation/events.jsonl": [
            {"type": "turn_started", "ts": stamp, "session_id": "grok-session", "turn_number": 4},
            {"type": "phase_changed", "ts": (start + timedelta(seconds=30)).isoformat(), "phase": "permission_prompt"},
            {"type": "phase_changed", "ts": (start + timedelta(seconds=90)).isoformat(), "phase": "waiting_for_model"},
            {"type": "turn_ended", "ts": end},
        ],
    }
    for filename, rows in records.items():
        path = home / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    projection = home / ".vibe/logs/session/a/runtime/generations/1/projection-state.json"
    projection.parent.mkdir(parents=True)
    projection.write_text(json.dumps({"session_api": {"turn_outcomes": {
        "vibe-turn": {"startedAt": start.timestamp() * 1000, "completedAt": start.timestamp() * 1000 + 10000}
    }}}))
    database = home / ".local/share/opencode/opencode.db"
    database.parent.mkdir(parents=True)
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE message (id TEXT, session_id TEXT, data TEXT)")
        conn.execute("INSERT INTO message VALUES (?, ?, ?)", ("open-1", "open-session", json.dumps({
            "role": "assistant", "time": {"created": start.timestamp() * 1000, "completed": start.timestamp() * 1000 + 20000},
        })))
    output = state / "daily_activity.json"
    args = (state / "projects.json", state / "notes.conf", state / "daily_token_usage.json", output)
    for _ in range(2):
        result = publish_activity_snapshot(*args, history_home=home)
        assert result["daily"]["runtime"]["2026-09-24"]["seconds"] == 300
        assert result["daily"]["runtime"]["2026-09-24"]["estimated"] is False
    # Reopening the cache should notice a finished turn appended after the first scan.
    with (home / ".codex/sessions/rollout-1.jsonl").open("a") as stream:
        stream.write(json.dumps({
            "type": "event_msg", "timestamp": (finish + timedelta(seconds=15)).isoformat(),
            "payload": {"type": "task_complete", "turn_id": "unfinished"},
        }) + "\n")
    refreshed = publish_activity_snapshot(*args, history_home=home)["daily"]["runtime"]
    assert refreshed["2026-09-24"]["seconds"] == 315
    print(None)


def test_older_token_only_days_are_gray_and_recalibrate_from_observed_runs(tmp_path):
    """Update older estimates as matched measured time and tokens accumulate.

    Parameters: tmp_path - isolated tracker and empty native history home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    past, measured = "2026-09-21", "2026-09-22"
    output = tmp_path / "daily_activity.json"
    tokens = tmp_path / "daily_token_usage.json"
    tokens.write_text(json.dumps({
        "daily": {past: 30000, measured: 30000},
        "daily_by_harness": {"codex": {past: 30000, measured: 30000}},
    }))
    args = (tmp_path / "projects.json", tmp_path / "notes.conf", tokens, output)
    before = publish_activity_snapshot(*args, history_home=tmp_path)["daily"]["runtime"]
    assert before[past]["estimated"] is True
    (tmp_path / "daily_agent_runtime.json").write_text(json.dumps({"daily": {measured: {"codex": 600}}}))
    after = publish_activity_snapshot(*args, history_home=tmp_path)["daily"]["runtime"]
    assert after[past] == {"seconds": 600, "label": "~10:00", "color": "#b1b6bc", "estimated": True}
    assert after[measured]["seconds"] == 600
    assert after[measured]["estimated"] is False
    assert before[past]["seconds"] != after[past]["seconds"]
    print(None)


def test_usage_publication_keeps_cline_and_api_calibration_cohorts(tmp_path):
    """Publish dated Cline processed tokens without mixing API with Codex.

    Parameters: tmp_path - isolated CLI homes and tracker state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from usage_scan import calendar_day, collect_usage

    start = datetime(2026, 10, 4, 12)
    native = tmp_path / ".cline/data/sessions/app/turn.messages.json"
    native.parent.mkdir(parents=True)
    native.write_text(json.dumps({"messages": [{
        "role": "assistant", "ts": start.timestamp() * 1000,
        "metrics": {"inputTokens": 3200, "outputTokens": 100, "cacheReadTokens": 500, "cacheWriteTokens": 200},
    }]}))
    rollout = tmp_path / ".codex-api/sessions/rollout-api.jsonl"
    rollout.parent.mkdir(parents=True)
    rollout.write_text(json.dumps({
        "timestamp": start.isoformat(), "type": "event_msg",
        "payload": {"type": "token_count", "info": {"total_token_usage": {"total_tokens": 9000}}},
    }) + "\n")
    state = tmp_path / "state"
    result = collect_usage(tmp_path, state_dir=state)
    day = calendar_day(start.timestamp())
    assert result.daily == {day: 13000}
    assert result.by_harness == {
        "api": {day: 9000}, "cline": {day: 4000},
    }
    print(None)


def test_native_turn_fills_monitor_gap_without_counting_the_same_time_twice(tmp_path):
    """Combine durable observations with the uncovered portions of a native turn.

    Parameters: tmp_path - isolated CLI home, ledger and activity snapshot.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from acc_daily_runtime import RuntimeLedger
    home, state = tmp_path / "home", tmp_path / "state"
    log = home / ".codex/sessions/rollout-gap.jsonl"
    log.parent.mkdir(parents=True)
    begin = datetime(2026, 10, 4, 12)
    log.write_text("".join(json.dumps({
        "timestamp": (begin + timedelta(seconds=elapsed)).isoformat(), "type": "event_msg",
        "payload": {"type": kind, "turn_id": "turn"},
    }) + "\n" for elapsed, kind in [(0, "task_started"), (120, "task_complete")]))
    ledger = RuntimeLedger(state)
    at = begin.timestamp()
    ledger.observe(at, {"codex": 2})
    ledger.observe(at + 10, {})
    after_gap = RuntimeLedger(state)
    after_gap.observe(at + 110, {"codex": 1})
    after_gap.observe(at + 120, {})
    data = publish_activity_snapshot(state / "projects.json", state / "notes.conf",
                                     state / "daily_token_usage.json", state / "daily_activity.json",
                                     history_home=home)
    assert data["daily"]["runtime"]["2026-10-04"]["seconds"] == 130
    print(None)


def test_historical_rate_limit_retries_subtract_retained_wait_intervals(tmp_path):
    """Subtract recorded backoff durations rather than counting them as work.

    Parameters: tmp_path - isolated native transcripts and ACC state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    root = tmp_path / "home"
    start = datetime(2026, 10, 4, 12)
    error_at = (start + timedelta(seconds=20)).isoformat()
    end_at = (start + timedelta(seconds=120)).isoformat()
    native = {
        ".codex/sessions/rollout-retry.jsonl": [
            {"type": "event_msg", "timestamp": start.isoformat(), "payload": {"type": "task_started", "turn_id": "cx"}},
            {"type": "event_msg", "timestamp": error_at, "payload": {"type": "stream_error", "status": 429, "retry_in_ms": 60000}},
            {"type": "event_msg", "timestamp": end_at, "payload": {"type": "task_complete", "turn_id": "cx"}},
        ],
        ".claude/projects/app/session.jsonl": [
            {"type": "system", "subtype": "api_error", "timestamp": error_at, "error": {"status": 429}, "retryInMs": 25000},
            {"type": "system", "subtype": "turn_duration", "timestamp": end_at, "durationMs": 120000},
        ],
    }
    for name, rows in native.items():
        path = root / name
        path.parent.mkdir(parents=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    result = publish_activity_snapshot(
        tmp_path / "projects.json", tmp_path / "notes.conf",
        tmp_path / "tokens.json", tmp_path / "daily_activity.json", history_home=root,
    )
    assert result["daily"]["runtime"]["2026-10-04"]["seconds"] == 155
    print(None)


def test_daily_snapshot_formats_elapsed_agent_time(tmp_path):
    """Publish compact labels for short and arbitrarily long calendar durations.

    Parameters: tmp_path - isolated tracker and native history directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    cases = {
        "2026-09-20": (18, "18s"),
        "2026-09-21": (60, "1:00"),
        "2026-09-22": (3599, "59:59"),
        "2026-09-23": (3600, "1h00m"),
        "2026-09-24": (5039, "1h23m"),
        "2026-09-25": (266460, "74h01m"),
    }
    ledger = {day: {"codex": seconds} for day, (seconds, _) in cases.items()}
    (tmp_path / "daily_agent_runtime.json").write_text(json.dumps({"daily": ledger}))
    snapshot = publish_activity_snapshot(
        tmp_path / "projects.json", tmp_path / "notes.conf",
        tmp_path / "daily_token_usage.json", tmp_path / "daily_activity.json",
        history_home=tmp_path,
    )
    runtime = snapshot["daily"]["runtime"]
    for day, (seconds, expected) in cases.items():
        assert runtime[day]["label"] == expected, f"{day}: {seconds} seconds"
    print(None)


def test_afk_weekly_runtime_headers_and_meter_geometry(monkeypatch):
    """Draw each weekly runtime total and its left meter from the published daily seconds.

    Parameters: monkeypatch - isolated calendar date.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import acc_afk_indicator as indicator
    import pytest

    monkeypatch.setattr(indicator, "date", MagicMock(wraps=date))
    indicator.date.today.return_value = date(2026, 11, 25)
    canvas = MagicMock()
    indicator.draw_daily_activity(canvas, {"daily": {
        "tokens": {"2026-11-22": 1000, "2026-11-21": 2000},
        "runtime": {
            "2026-11-22": {"seconds": 86400},
            "2026-11-25": {"seconds": 7200, "estimated": True},
            "2026-11-21": {"seconds": 46800},
            "2026-11-15": {"seconds": float("nan")},
            "2026-11-16": {"seconds": -100},
            "2026-11-28": {"seconds": 86400},
        },
    }}, 0, 1600, 1)

    headers = {call.kwargs["text"]: call.args[0]
               for call in canvas.create_text.call_args_list
               if call.kwargs["text"].startswith("W")}
    assert {"W48  1K  ~26h00m", "W47  2K  13h00m", "W46  0K  0s"} <= headers.keys()

    rectangles = canvas.create_rectangle.call_args_list
    time_meters = [call for call in rectangles if call.kwargs.get("tags") == "activity-time-meter"]
    token_meters = [call for call in rectangles if call.kwargs.get("tags") == "activity-token-meter"]
    first_center = headers["W48  1K  ~26h00m"]
    second_center = headers["W47  2K  13h00m"]
    first_time = [call for call in time_meters if call.args[2] < first_center]
    second_time = [call for call in time_meters if first_center < call.args[0] < second_center]
    first_token = [call for call in token_meters if first_center < call.args[0] < second_center]
    second_token = [call for call in token_meters if call.args[0] > second_center]
    assert len(first_time) == len(second_token) == 7
    assert len(second_time) == len(first_token) == 4
    assert len(time_meters) == len(first_time) + len(second_time)
    assert first_time[0].args[1] == second_token[0].args[1] == 52
    assert second_time[0].args[1] == first_token[0].args[1] == 164
    assert first_time[0].kwargs["fill"] != first_token[0].kwargs["fill"]
    assert first_time[0].kwargs["fill"] == "#303756"
    for meter in first_time:
        x1, y1, x2, y2 = meter.args
        cell = next(call for call in rectangles if not call.kwargs.get("tags")
                    and call.args[0] == x1 and call.args[1] <= y1 < call.args[3])
        assert x2 < cell.args[2] and y2 == cell.args[3]
    daily_token = next(call for call in canvas.mock_calls if call.kwargs.get("text") == "1K")
    assert next(i for i, call in enumerate(canvas.mock_calls) if call.kwargs.get("tags") == "activity-time-meter") < canvas.mock_calls.index(daily_token)
    assert first_time[0].args[2] - first_time[0].args[0] == pytest.approx(
        first_token[0].args[2] - first_token[0].args[0]
    )
    print(None)


def test_token_meter_recedes_but_stays_visible(monkeypatch):
    """Keep the blended token meter tellable from the time meter and visible on its cell.

    Contract revised on 2026-12-25 at the user's request: the token meter now
    blends over its day cell like the time meter instead of standing out as a
    fixed amber, so the old "distance >= 70 from every commit shade" rule no
    longer applies. The new intent: the two meters stay distinguishable from
    each other on the same cell, and the token bar stays visible against its
    own cell by a documented margin (the chosen violet-blue tint's minimum
    across the commit ramp is ~30 on the brightest shade; the bound is 20).

    Parameters: monkeypatch - isolated calendar date.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import acc_afk_indicator as indicator

    monkeypatch.setattr(indicator, "date", MagicMock(wraps=date))
    indicator.date.today.return_value = date(2026, 11, 28)
    days = [f"2026-11-{day}" for day in range(22, 29)]
    canvas = MagicMock()
    indicator.draw_daily_activity(canvas, {"daily": {
        "tokens": dict.fromkeys(days, 1000),
        "commits": {day: index * 10 for index, day in enumerate(days)},
        "runtime": {day: {"seconds": 3600} for day in days},
    }}, 0, 1600, 1)
    cell = None
    pairs = []
    for call in canvas.create_rectangle.call_args_list:
        fill = bytes.fromhex(call.kwargs["fill"][1:])
        tags = call.kwargs.get("tags")
        if tags == "activity-time-meter":
            pairs.append({"cell": cell, "time": fill})
        elif tags == "activity-token-meter":
            pairs[-1]["token"] = fill
        elif not tags:
            cell = fill
    assert len(pairs) == 7
    for pair in pairs:
        assert pair["token"] != pair["time"], pair
        distance = sum((a - b) ** 2 for a, b in zip(pair["token"], pair["cell"])) ** .5
        assert distance >= 20, (pair, distance)
    print(None)


def test_token_meter_blends_over_its_cell(monkeypatch):
    """Lock the per-cell violet-blue blend the token meter now paints.

    The token meter composites its tint (80, 100, 190) over each day cell at
    32% with the same formula as the time meter, so the bar recedes into the
    cell family instead of standing out as a fixed color (requested
    2026-12-25). The expectation is recomputed here independently from the
    cell fills the draw call produced.

    Parameters: monkeypatch - isolated calendar date.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import acc_afk_indicator as indicator

    monkeypatch.setattr(indicator, "date", MagicMock(wraps=date))
    indicator.date.today.return_value = date(2026, 11, 28)
    days = [f"2026-11-{day}" for day in range(22, 29)]
    canvas = MagicMock()
    indicator.draw_daily_activity(canvas, {"daily": {
        "tokens": dict.fromkeys(days, 1000),
        "commits": {day: index * 10 for index, day in enumerate(days)},
    }}, 0, 1600, 1)
    tint = (80, 100, 190)
    cell = None
    fills = []
    for call in canvas.create_rectangle.call_args_list:
        fill = call.kwargs["fill"]
        if call.kwargs.get("tags") == "activity-token-meter":
            rgb = bytes.fromhex(cell[1:])
            expected = "#%02x%02x%02x" % tuple(
                round(base * .68 + channel * .32) for base, channel in zip(rgb, tint)
            )
            assert fill == expected, (cell, fill, expected)
            fills.append(fill)
        elif not call.kwargs.get("tags"):
            cell = fill
    assert len(fills) == 7
    assert len(set(fills)) > 1, fills
    assert "#273b60" in fills
    print(None)


def test_daily_snapshot_includes_vibe_subagent_sessions(tmp_path):
    """Include Vibe subagent (child) turns in runtime spans alongside the root session.

    Subagents count towards overall concurrent agent runtime, so both ``child-*``
    directories and subagent projections with ``session.parentSessionId`` set
    contribute their active turn spans.

    Parameters: tmp_path - isolated tracker state and native history home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import pytest
    from acc_runtime_history import collect_runtime_spans

    home, state = tmp_path / "home", tmp_path / "state"
    start = datetime(2026, 9, 24, 12)
    finish = start + timedelta(minutes=10)
    root = home / ".vibe/logs/session/unified/root-session/generations/0000000000000001"
    root.mkdir(parents=True)
    root_projection = root / "projection-state.json"
    root_projection.write_text(json.dumps({
        "snapshot": {"session": {"id": "root-session", "parentSessionId": None}},
        "session_api": {"turn_outcomes": {
            "turn-1": {"startedAt": start.timestamp() * 1000, "completedAt": finish.timestamp() * 1000},
        }},
    }))
    child = home / ".vibe/logs/session/unified/child-0123456789abcdef/generations/0000000000000001"
    child.mkdir(parents=True)
    child_projection = child / "projection-state.json"
    child_projection.write_text(json.dumps({
        "snapshot": {"session": {"id": "child-0123456789abcdef", "parentSessionId": "root-session"}},
        "session_api": {"turn_outcomes": {
            "child-0123456789abcdef:turn:1": {
                "startedAt": (start + timedelta(minutes=1)).timestamp() * 1000,
                "completedAt": (start + timedelta(minutes=5)).timestamp() * 1000,
            },
        }},
    }))
    stealth = home / ".vibe/logs/session/unified/renamed-session/generations/0000000000000001"
    stealth.mkdir(parents=True)
    stealth_projection = stealth / "projection-state.json"
    stealth_projection.write_text(json.dumps({
        "snapshot": {"session": {"id": "renamed-session", "parentSessionId": "root-session"}},
        "session_api": {"turn_outcomes": {
            "renamed-session:turn:1": {
                "startedAt": (start + timedelta(minutes=2)).timestamp() * 1000,
                "completedAt": (start + timedelta(minutes=4)).timestamp() * 1000,
            },
        }},
    }))
    spans = {span[0]: (span[1], span[2]) for kind, span in collect_runtime_spans(home, state) if kind == "vibe"}
    assert set(spans) == {
        "vibe:turn-1",
        "vibe:child-0123456789abcdef:turn:1",
        "vibe:renamed-session:turn:1",
    }
    assert spans["vibe:turn-1"][0] == pytest.approx(start.timestamp(), abs=0.01)
    assert spans["vibe:turn-1"][1] == pytest.approx(finish.timestamp(), abs=0.01)
    assert spans["vibe:child-0123456789abcdef:turn:1"][1] - spans["vibe:child-0123456789abcdef:turn:1"][0] == pytest.approx(240.0, abs=0.01)
    assert spans["vibe:renamed-session:turn:1"][1] - spans["vibe:renamed-session:turn:1"][0] == pytest.approx(120.0, abs=0.01)
    print(None)


def test_live_runtime_counts_and_models_include_active_subagents(tmp_path):
    """Weight live harness and model runtime samples by 1 + active_subagents.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from acc_daily_runtime import RuntimeLedger
    from agent_status_publisher_background import active_counts_from_snapshot, active_models_from_bar

    snapshot = {
        "entries": [
            {"kind": "antigravity", "run_active": True, "active_subagents": 2},
            {"kind": "codex", "run_active": True},
            {"kind": "codex", "run_active": True, "active_subagents": -3},
            {"kind": "codex", "run_active": True, "active_subagents": True},
            {"kind": "claude", "run_active": False, "active_subagents": 4},
        ],
    }
    bar = {
        "providers": [
            {
                "kind": "antigravity",
                "agents": [
                    {"kind": "antigravity", "run_active": True, "model": "Gemini Neon", "reasoning_effort": "medium", "active_subagents": 2},
                    {"kind": "antigravity", "run_active": False, "model": "Gemini Neon", "reasoning_effort": "medium", "active_subagents": 5},
                ],
            },
            {
                "kind": "codex",
                "agents": [
                    {"kind": "codex", "run_active": True, "model": "GPT-6.3 Astra", "reasoning_effort": "high"},
                    {"kind": "codex", "run_active": True, "model": "GPT-6.3 Astra", "reasoning_effort": "high", "active_subagents": True},
                ],
            },
        ],
    }
    counts = active_counts_from_snapshot(snapshot)
    models = active_models_from_bar(bar)
    assert counts == {"antigravity": 3, "codex": 3}
    assert models == {
        ("Gemini Neon", "antigravity", "medium"): 3,
        ("GPT-6.3 Astra", "codex", "high"): 2,
    }
    ledger = RuntimeLedger(tmp_path)
    t0 = datetime(2026, 9, 24, 12, 0, 0).timestamp()
    ledger.observe(t0, counts, models)
    ledger.observe(t0 + 10.0, {}, {})
    reloaded = RuntimeLedger(tmp_path)
    assert reloaded.daily["2026-09-24"]["antigravity"] == 30.0
    assert reloaded.daily["2026-09-24"]["codex"] == 30.0
    assert reloaded.daily_models["2026-09-24"]["Gemini Neon"]["seconds"] == 30.0
    assert reloaded.daily_models["2026-09-24"]["Gemini Neon"]["efforts"] == {"medium": 30.0}
    print(None)


def test_harness_runtime_cells_split_measured_and_estimated_per_kind(tmp_path):
    """Expose per-harness day cells with measured and token-estimated kinds separate.

    Parameters: tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from acc_daily_runtime import daily_runtime_cells

    day = (date.today() - timedelta(days=1)).isoformat()
    at = datetime.fromisoformat(day + "T12:00:00").timestamp()
    (tmp_path / "daily_agent_runtime.json").write_text(json.dumps({
        "first_observed_at": at, "coverage": [[at, at + 10]],
        "daily": {day: {"codex": 10.0}},
    }))
    tokens_by_harness = {"codex": {day: 400000}, "vibe": {day: 800000}}
    home = tmp_path / "home"
    aggregate, cells = daily_runtime_cells(tmp_path, tokens_by_harness=tokens_by_harness, history_home=home)
    assert set(cells) == {day}
    assert set(cells[day]) == {"codex", "vibe"}
    assert cells[day]["codex"]["seconds"] == 10
    assert cells[day]["codex"]["label"] == "10s"
    assert cells[day]["codex"]["estimated"] is False
    # vibe has tokens but no measured time: 800000 tokens at the default 2000/s.
    assert cells[day]["vibe"]["seconds"] == 400
    assert cells[day]["vibe"]["estimated"] is True
    assert aggregate[day]["seconds"] == 410
    assert aggregate[day]["estimated"] is True
    print(None)


def test_runtime_ledger_persists_and_reloads_daily_models(tmp_path):
    """Persist per-model and per-effort active runtime across local midnight and reload it cleanly.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from acc_daily_runtime import RuntimeLedger

    ledger = RuntimeLedger(tmp_path)
    midnight = datetime(2026, 9, 24)
    start = midnight - timedelta(seconds=2)
    ledger.observe(
        start.timestamp(),
        {"codex": 2, "vibe": 1},
        {("GPT-6.3 Astra", "codex", "high"): 2, ("Mistral 5 Flash", "vibe", ""): 1},
    )
    ledger.observe((midnight + timedelta(seconds=3)).timestamp(), {}, {})
    reloaded = RuntimeLedger(tmp_path)
    assert reloaded.daily_models["2026-09-23"]["GPT-6.3 Astra"]["seconds"] == 4.0
    assert reloaded.daily_models["2026-09-23"]["GPT-6.3 Astra"]["kind"] == "codex"
    assert reloaded.daily_models["2026-09-23"]["GPT-6.3 Astra"]["efforts"] == {"high": 4.0}
    assert reloaded.daily_models["2026-09-23"]["Mistral 5 Flash"]["seconds"] == 2.0
    assert reloaded.daily_models["2026-09-23"]["Mistral 5 Flash"]["efforts"] == {}
    assert reloaded.daily_models["2026-09-24"]["GPT-6.3 Astra"]["seconds"] == 6.0
    assert reloaded.daily_models["2026-09-24"]["Mistral 5 Flash"]["seconds"] == 3.0
    print(None)


def test_runtime_validation_and_rounding():
    """Reject malformed calendar observations while retaining valid siblings.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from acc_daily_runtime import runtime_cell, validated_runtime_days, validated_runtime_models

    day = "2024-02-29"
    samples = {"codex": 60, "bad": True, "overflow": 1e13, "nan": float("nan"), "empty": 0}
    assert validated_runtime_days({day: samples, "2023-02-29": samples, "0000-01-01": samples}) == {
        day: {"codex": 60}
    }
    models = {" Example ": {"seconds": 2, "kind": " API ", "efforts": {" High ": 2, "Bad": -1}},
              "invalid": {"seconds": float("inf")}}
    assert validated_runtime_models({day: models}) == {
        day: {"Example": {"kind": "api", "seconds": 2.0, "efforts": {"high": 2.0}}}
    }
    for seconds, label in [(0.01, "1s"), (2.5, "2s"), (59.5, "1:00"), (3599.5, "1h00m")]:
        assert runtime_cell(seconds)["label"] == label, seconds
    print(None)


def test_grid_year_boundary_and_future_cells(monkeypatch):
    """Use Monday's ISO week and exclude future values and hit targets.
    Parameters: monkeypatch - calendar override.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import acc_afk_indicator as indicator

    monkeypatch.setattr(indicator, "date", MagicMock(wraps=date))
    indicator.date.today.return_value = date(2024, 12, 29)
    canvas = MagicMock()
    indicator.draw_daily_activity(canvas, {"daily": {
        "tokens": {"2024-12-29": 1000, "2024-12-30": 9000, "2024-12-22": float("nan")},
        "runtime": {"2024-12-29": {"label": "unsafe", "color": "invalid", "seconds": float("inf")}},
    }}, 0, 1600, 1)
    labels = [call.kwargs["text"] for call in canvas.create_text.call_args_list]
    assert "W01  1K  0s" in labels and "W52  0K  0s" in labels
    assert "unsafe" not in labels
    assert max(cell[-1] for cell in canvas._afk_day_cells) == "2024-12-29"
    assert len(canvas._afk_day_cells) == 78
    print(None)
