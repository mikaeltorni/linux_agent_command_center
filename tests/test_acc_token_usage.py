"""Fixture-driven tests for independent ACC CLI token counting and tok/s rates."""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from acc_token_usage import (  # noqa: E402
    harness_kind_for_root,
    harness_rates,
    scan_token_increments,
    tokens_in_window,
)
from test_standalone_install_common import installed_tracker_modules

NOW = datetime(2026, 9, 24, 12, 0, 0, tzinfo=timezone.utc)
NOW_TS = NOW.timestamp()
STAMP = "2026-09-24T12:00:00Z"


def _jsonl(path: Path, rows: list[dict]) -> None:
    """Write fixture rows as JSON lines into a history file.

    Parameters: path - target file path; rows - JSON-serializable record dicts.
    Returns: None.
    """
    print(f"path={path} rows={rows}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
    print(None)
    return None


def _codex_token_count(total_tokens: int, timestamp: str = STAMP) -> dict:
    """Build one Codex token_count event with a cumulative total.

    Parameters: total_tokens - cumulative total_tokens value; timestamp - event ISO timestamp.
    Returns: the event record dict.
    """
    print(f"total_tokens={total_tokens} timestamp={timestamp}")
    result = {
        "type": "event_msg",
        "timestamp": timestamp,
        "payload": {
            "type": "token_count",
            "info": {"total_token_usage": {"total_tokens": total_tokens}},
        },
    }
    print(result)
    return result


def test_harness_kind_maps_account_homes_to_codex_not_instance_numbers():
    assert harness_kind_for_root(".codex") == "codex"
    assert harness_kind_for_root(".codex-account-2") == "codex"
    assert harness_kind_for_root(".codex-account-9") == "codex"
    assert harness_kind_for_root(".codex-qwen") == "qwen"
    assert harness_kind_for_root(".codex-openrouter") == "openrouter"
    assert harness_kind_for_root(".codex-nvidia") == "nvidia"
    assert harness_kind_for_root(".claude") == "claude"
    assert harness_kind_for_root(".claude-work") == "claude"


def test_scan_aggregates_numbered_codex_accounts_into_one_harness(tmp_path):
    _jsonl(
        tmp_path / ".codex/sessions/rollout.jsonl",
        [_codex_token_count(100)],
    )
    _jsonl(
        tmp_path / ".codex-account-2/sessions/rollout-b.jsonl",
        [_codex_token_count(40)],
    )
    _jsonl(
        tmp_path / ".codex-qwen/sessions/rollout.jsonl",
        [_codex_token_count(70)],
    )

    increments = scan_token_increments(tmp_path, state_dir=tmp_path)
    codex_tokens = sum(item.tokens for item in increments if item.harness == "codex")
    qwen_tokens = sum(item.tokens for item in increments if item.harness == "qwen")

    assert codex_tokens == 100 + 40
    assert qwen_tokens == 70
    assert all(item.harness != ".codex-account-2" for item in increments)


def test_format_compact_tokens_uses_k_and_m():
    from acc_token_usage import format_compact_tokens

    assert format_compact_tokens(12) == "12"
    assert format_compact_tokens(130681) == "131k"
    assert format_compact_tokens(945695) == "946k"
    assert format_compact_tokens(6758015) == "6.8M"
    assert format_compact_tokens(None) == "n/a"


def test_codex_prefers_last_token_usage_generated_tokens(tmp_path):
    _jsonl(
        tmp_path / ".codex/sessions/rollout.jsonl",
        [
            {
                "type": "event_msg",
                "timestamp": STAMP,
                "payload": {
                    "type": "token_count",
                    "info": {
                        "total_token_usage": {"total_tokens": 139527},
                        "last_token_usage": {
                            "input_tokens": 139281,
                            "cached_input_tokens": 134272,
                            "output_tokens": 246,
                            "reasoning_output_tokens": 44,
                            "total_tokens": 139527,
                        },
                    },
                },
            }
        ],
    )
    increments = scan_token_increments(tmp_path, state_dir=tmp_path)
    amounts = [item.tokens for item in increments if item.harness == "codex"]

    assert amounts == [246]
    assert 139527 not in amounts


def test_codex_zero_last_output_does_not_fall_back_to_cumulative_context(tmp_path):
    session = tmp_path / ".codex/sessions/rollout.jsonl"
    _jsonl(session, [
        {
            "type": "event_msg", "timestamp": STAMP,
            "payload": {"type": "token_count", "info": {
                "total_token_usage": {"total_tokens": 9162935, "output_tokens": 66985},
                "last_token_usage": {"output_tokens": 246, "reasoning_output_tokens": 44},
            }},
        },
        {
            "type": "event_msg", "timestamp": STAMP,
            "payload": {"type": "token_count", "info": {
                "total_token_usage": {"total_tokens": 9162935, "output_tokens": 66985},
                "last_token_usage": {"output_tokens": 0, "reasoning_output_tokens": 0},
            }},
        },
        {
            "type": "event_msg", "timestamp": STAMP,
            "payload": {"type": "token_count", "info": {
                "total_token_usage": {"total_tokens": 9193196, "output_tokens": 67138},
                "last_token_usage": {"input_tokens": 30108},
            }},
        },
    ])

    increments = scan_token_increments(tmp_path, state_dir=tmp_path)
    amounts = [item.tokens for item in increments if item.harness == "codex"]

    assert amounts == [246, 153]
    assert 9162935 not in amounts


def test_codex_cumulative_counters_contribute_deltas_not_raw_totals(tmp_path):
    _jsonl(
        tmp_path / ".codex/sessions/rollout.jsonl",
        [_codex_token_count(100), _codex_token_count(180)],
    )

    increments = scan_token_increments(tmp_path, state_dir=tmp_path)
    amounts = [item.tokens for item in increments if item.harness == "codex"]

    assert amounts == [100, 80]
    assert sum(amounts) == 180
    assert 180 not in amounts


def test_records_without_counters_are_not_estimated(tmp_path):
    _jsonl(
        tmp_path / ".codex/sessions/rollout.jsonl",
        [
            {"type": "session_meta", "timestamp": STAMP, "payload": {"cwd": "/tmp/p"}},
            {
                "type": "event_msg",
                "timestamp": STAMP,
                "payload": {"type": "agent_message", "message": "hello " * 50},
            },
        ],
    )

    increments = scan_token_increments(tmp_path, state_dir=tmp_path)

    assert increments == []


def test_one_second_window_equals_tokens_that_fall_inside_it(tmp_path):
    inside = "2026-09-24T12:00:00Z"
    outside = "2026-09-24T11:59:58Z"
    _jsonl(
        tmp_path / ".codex/sessions/rollout.jsonl",
        [_codex_token_count(50, timestamp=outside), _codex_token_count(90, timestamp=inside)],
    )
    increments = scan_token_increments(tmp_path, state_dir=tmp_path)
    in_window = tokens_in_window(
        increments, now=NOW_TS, window_seconds=1.0, harness="codex"
    )
    expected = sum(
        item.tokens
        for item in increments
        if item.harness == "codex" and NOW_TS - 1.0 < item.timestamp <= NOW_TS
    )

    assert in_window == expected
    assert in_window == 40
    assert in_window != 90


def test_harness_rates_report_tok_s_and_na_when_no_counters():
    from acc_token_usage import TokenIncrement

    increments = (
        TokenIncrement(timestamp=NOW_TS, tokens=25, harness="codex", project="", source="a"),
        TokenIncrement(timestamp=NOW_TS - 5, tokens=10, harness="claude", project="", source="b"),
    )

    rows = {row["kind"]: row for row in harness_rates(increments, now=NOW)}

    assert rows["codex"]["tokens_per_second"] == pytest.approx(25 / 60)
    assert rows["codex"]["tokens_per_minute"] == 25
    assert rows["codex"]["tokens_per_hour"] == 25
    assert rows["claude"]["tokens_per_second"] == pytest.approx(10 / 60)
    assert rows["claude"]["tokens_per_minute"] == 10
    assert rows["grok"]["tokens_per_second"] is None
    assert rows["grok"]["tokens_per_minute"] is None
    assert rows["grok"]["tokens_per_hour"] is None
    assert "instance" not in rows["codex"]
    from acc_token_usage import active_harness_rates

    visible = [row["kind"] for row in active_harness_rates(list(rows.values()))]
    assert visible == ["claude", "codex"]
    assert "grok" not in visible


def test_scan_does_not_import_phrase_automation():
    import acc_token_usage
    import sys as sys_mod

    assert not any(name.startswith("phrase_automation") or name.startswith("src.notes") for name in sys_mod.modules)
    assert "phrase_automation" not in acc_token_usage.__file__
    source = Path(acc_token_usage.__file__).read_text(encoding="utf-8")
    assert "phrase_automation" not in source
    assert "from src.notes" not in source


def test_claude_and_opencode_reported_counters(tmp_path):
    claude = {
        "timestamp": STAMP,
        "sessionId": "a",
        "cwd": str(tmp_path / "proj"),
        "message": {
            "id": "m1",
            "usage": {
                "input_tokens": 10,
                "cache_creation_input_tokens": 20,
                "cache_read_input_tokens": 30,
                "output_tokens": 40,
            },
        },
    }
    _jsonl(tmp_path / ".claude/projects/a/s.jsonl", [claude, claude])
    db_path = tmp_path / ".local/share/opencode/opencode.db"
    db_path.parent.mkdir(parents=True)
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE message (time_created INTEGER, data TEXT)")
        db.execute(
            "INSERT INTO message VALUES (?, ?)",
            (int(NOW_TS * 1000), json.dumps({"role": "assistant", "tokens": {"total": 70}})),
        )

    increments = scan_token_increments(tmp_path, state_dir=tmp_path)
    claude_total = sum(item.tokens for item in increments if item.harness == "claude")
    opencode_total = sum(item.tokens for item in increments if item.harness == "opencode")

    assert claude_total == 100
    assert opencode_total == 70


def test_grok_inference_done_counts_completion_and_reasoning(tmp_path):
    log = tmp_path / ".grok/logs/unified.jsonl"
    log.parent.mkdir(parents=True)
    _jsonl(log, [
        {
            "ts": STAMP,
            "msg": "shell.turn.inference_done",
            "ctx": {
                "prompt_tokens": 1000,
                "cached_prompt_tokens": 800,
                "completion_tokens": 50,
                "reasoning_tokens": 10,
            },
        },
        {"ts": STAMP, "msg": "billing: fetched credits config", "ctx": {}},
        {
            "ts": "2026-09-24T11:59:00Z",
            "msg": "shell.turn.inference_done",
            "ctx": {"completion_tokens": 20, "reasoning_tokens": 5},
        },
    ])

    increments = scan_token_increments(tmp_path, state_dir=tmp_path)
    grok = [item for item in increments if item.harness == "grok"]
    rows = {row["kind"]: row for row in harness_rates(increments, now=NOW)}

    assert sorted(item.tokens for item in grok) == [25, 60]
    assert rows["grok"]["tokens_per_second"] == 1
    assert rows["grok"]["tokens_per_minute"] == 60
    assert rows["grok"]["tokens_per_hour"] == 85


def test_publish_payload_includes_independent_tokens_per_second(tmp_path):
    from acc_model_status_bar import publish_model_status

    _jsonl(tmp_path / ".codex/sessions/rollout.jsonl", [_codex_token_count(100)])
    payload = publish_model_status([], [], now=NOW, state_dir=tmp_path, home=tmp_path)
    rates = {row["kind"]: row for row in payload["harness_rates"]}

    assert rates["codex"]["tokens_per_second"] == pytest.approx(100 / 60)
    assert rates["codex"]["tokens_per_minute"] == 100
    assert rates["codex"]["tokens_per_hour"] == 100
    assert rates["qwen"]["tokens_per_second"] is None
    assert payload["harness_rates"][0]["kind"] == "claude"


def test_rates_are_independent_of_usage_report_batching():
    from acc_token_usage import TokenIncrement

    # Six 900-token reports over a minute must not flash 900 tok/s at each
    # completion. A stream reporting the same work more often has the same rate.
    batched = tuple(
        TokenIncrement(NOW_TS - offset, 900, "codex", "", "batch")
        for offset in (0, 10, 20, 30, 40, 50)
    )
    frequent = tuple(
        TokenIncrement(NOW_TS - offset, 90, "codex", "", "stream")
        for offset in range(60)
    )
    for increments in (batched, frequent):
        rows = harness_rates(increments, now=NOW)
        row = next(row for row in rows if row["kind"] == "codex")
        assert row["tokens_per_second"] == 90
        assert row["tokens_per_minute"] == 5400
        assert row["tokens_per_hour"] == 5400

    # Counts stay visible between usage reports, rather than switching from a
    # one-second completion burst to a different denominator on the next poll.
    later = datetime.fromtimestamp(NOW_TS + 1, tz=timezone.utc)
    row = next(row for row in harness_rates(batched, now=later) if row["kind"] == "codex")
    assert row["tokens_per_second"] == 90
    idle = datetime.fromtimestamp(NOW_TS + 61, tz=timezone.utc)
    row = next(row for row in harness_rates(batched, now=idle) if row["kind"] == "codex")
    assert row["tokens_per_second"] == 0
    assert row["tokens_per_minute"] == 0
    assert row["tokens_per_hour"] == 5400


def test_custom_rate_window_divides_count_by_elapsed_seconds():
    from acc_token_usage import TokenIncrement

    increments = (TokenIncrement(NOW_TS, 900, "codex", "", "batch"),)
    rows = harness_rates(increments, now=NOW, window_seconds=10)
    row = next(row for row in rows if row["kind"] == "codex")
    assert row["tokens_per_second"] == 90
    assert row["tokens_per_minute"] == 900
    assert row["tokens_per_hour"] == 900


@pytest.mark.parametrize("window", [0, -1, float("nan"), float("inf")])
def test_rate_window_requires_finite_positive_duration(window):
    with pytest.raises(ValueError, match="positive finite"):
        harness_rates([], now=NOW, window_seconds=window)


def test_daily_totals_map_worktrees_to_live_checkout(tmp_path):
    from acc_token_usage import calendar_day, collect_usage

    project = tmp_path / "widget"
    worktree = tmp_path / ".worktrees/widget/widget_feat-work"
    _jsonl(
        tmp_path / ".codex/sessions/rollout.jsonl",
        [
            {"type": "session_meta", "payload": {"cwd": str(worktree)}},
            _codex_token_count(100),
        ],
    )
    snapshot = collect_usage(tmp_path, state_dir=tmp_path)
    day = calendar_day(NOW_TS)

    assert snapshot.by_project[str(project)] == {day: 100}
    assert snapshot.daily == {day: 100}


def test_removed_source_stays_in_published_daily_totals(tmp_path):
    from acc_token_usage import calendar_day, collect_usage, daily_payload_path

    session = tmp_path / ".codex-account-9/sessions/rollout.jsonl"
    _jsonl(session, [_codex_token_count(100)])
    collect_usage(tmp_path, state_dir=tmp_path)
    session.unlink()
    snapshot = collect_usage(tmp_path, state_dir=tmp_path)
    day = calendar_day(NOW_TS)
    published = json.loads(daily_payload_path(tmp_path).read_text(encoding="utf-8"))

    assert snapshot.daily == {day: 100}
    assert published["daily"] == {day: 100}


def test_rescanning_replaces_source_snapshot_without_double_count(tmp_path):
    from acc_token_usage import calendar_day, collect_usage

    session = tmp_path / ".codex/sessions/rollout.jsonl"
    _jsonl(session, [_codex_token_count(100)])
    collect_usage(tmp_path, state_dir=tmp_path)
    _jsonl(session, [_codex_token_count(150)])
    snapshot = collect_usage(tmp_path, state_dir=tmp_path)
    day = calendar_day(NOW_TS)

    assert snapshot.daily == {day: 150}


def test_copied_codex_rollout_counts_only_most_complete_session(tmp_path):
    from acc_token_usage import calendar_day, collect_usage

    name = "rollout-2026-09-24T12-00-00-session-123.jsonl"
    _jsonl(tmp_path / ".codex/sessions" / name, [_codex_token_count(100)])
    _jsonl(tmp_path / ".codex-account-2/sessions" / name, [_codex_token_count(150)])
    snapshot = collect_usage(tmp_path, state_dir=tmp_path)
    day = calendar_day(NOW_TS)
    (tmp_path / ".codex-account-2/sessions" / name).unlink()
    retained = collect_usage(tmp_path, state_dir=tmp_path)

    assert snapshot.daily == {day: 150}
    assert retained.daily == {day: 150}


def test_gemini_contributes_to_daily_totals_not_harness_rates(tmp_path):
    from acc_token_usage import calendar_day, collect_usage, harness_rates

    gemini = tmp_path / ".gemini/tmp/chat.json"
    gemini.parent.mkdir(parents=True)
    gemini.write_text(json.dumps({"messages": [{
        "timestamp": STAMP, "usageMetadata": {"totalTokenCount": 50},
    }]}), encoding="utf-8")
    snapshot = collect_usage(tmp_path, state_dir=tmp_path)
    rates = {row["kind"]: row for row in harness_rates(snapshot.increments, now=NOW)}
    day = calendar_day(NOW_TS)

    assert snapshot.daily == {day: 50}
    assert "gemini" not in rates


def test_model_status_json_cli_twice_agrees_on_fixture_rates(tmp_path):
    import os
    import subprocess

    from acc_model_status_bar import publish_model_status

    _jsonl(tmp_path / ".codex/sessions/rollout.jsonl", [_codex_token_count(100)])
    publish_model_status([], [], now=NOW, state_dir=tmp_path, home=tmp_path)
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    env = os.environ.copy()
    env["ACC_TRACKER_STATE_DIR"] = str(tmp_path)
    env["HOME"] = str(tmp_path)
    env["PYTHONPATH"] = str(scripts)
    cmd = [sys.executable, str(scripts / "codex-agent-tracker"), "model-status", "--json"]
    first = subprocess.run(cmd, cwd=str(scripts), env=env, capture_output=True, text=True, check=True)
    second = subprocess.run(cmd, cwd=str(scripts), env=env, capture_output=True, text=True, check=True)
    payload1 = json.loads(first.stdout)
    payload2 = json.loads(second.stdout)
    rates = {row["kind"]: row for row in payload1["harness_rates"]}

    assert payload1["harness_rates"] == payload2["harness_rates"]
    assert rates["codex"]["tokens_per_second"] == pytest.approx(100 / 60)
    assert rates["codex"]["tokens_per_minute"] == 100
    assert rates["codex"]["tokens_per_hour"] == 100
    assert "used_percent" not in first.stdout


def test_installers_copy_the_token_usage_module() -> None:
    """The shared installer deploys the token usage module.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert {"acc_token_usage.py"} <= installed_tracker_modules()
    print(None)


def _reported_codex_usage(total, output, stamp=STAMP):
    return {"type": "event_msg", "timestamp": stamp,
            "payload": {"type": "token_count", "info": {
                "total_token_usage": {"total_tokens": total},
                "last_token_usage": {"output_tokens": output, "reasoning_output_tokens": output // 2},
            }}}


def test_daily_codex_counts_processed_context_without_changing_generated_rates(tmp_path):
    from acc_token_usage import collect_usage, calendar_day, daily_payload_path
    project = tmp_path / "widget"
    rows = [{"type": "session_meta", "payload": {"cwd": str(project)}},
            _reported_codex_usage(10_000, 100),
            _reported_codex_usage(10_000, 0),
            _reported_codex_usage(13_000, 0)]
    _jsonl(tmp_path / ".codex/sessions/rollout.jsonl", rows)
    snapshot = collect_usage(tmp_path, state_dir=tmp_path)
    day = calendar_day(NOW_TS)
    assert snapshot.daily == {day: 13_000}
    assert snapshot.by_project[str(project)] == {day: 13_000}
    assert [item.tokens for item in snapshot.increments] == [100]
    codex = next(row for row in harness_rates(snapshot.increments, now=NOW) if row["kind"] == "codex")
    assert codex["tokens_per_minute"] == 100
    published = json.loads(daily_payload_path(tmp_path).read_text())
    assert published["daily"] == {day: 13_000}


def test_processed_codex_totals_are_deltas_per_day_and_copied_once(tmp_path):
    from acc_token_usage import collect_usage, calendar_day
    name = "rollout-2026-09-24T12-00-00-total-test.jsonl"
    first = _reported_codex_usage(10_000, 100)
    second = _reported_codex_usage(18_000, 80, "2026-09-25T12:00:00Z")
    _jsonl(tmp_path / ".codex/sessions" / name, [first])
    copy = tmp_path / ".codex-account-2/sessions" / name
    _jsonl(copy, [first, second])
    snapshot = collect_usage(tmp_path, state_dir=tmp_path)
    day1 = calendar_day(NOW_TS)
    day2 = calendar_day(NOW_TS + 86400)
    assert snapshot.daily == {day1: 10_000, day2: 8_000}
    assert sum(item.tokens for item in snapshot.increments) == 180
    copy.unlink()
    assert collect_usage(tmp_path, state_dir=tmp_path).daily == snapshot.daily


def test_processed_rescan_replaces_old_output_snapshot_and_keeps_missing_sources(tmp_path):
    from acc_token_usage import collect_usage, calendar_day, SOURCE_STATE_FILENAME, SOURCE_IDS_FILENAME
    day = calendar_day(NOW_TS)
    session = tmp_path / ".codex/sessions/rollout.jsonl"
    _jsonl(session, [_reported_codex_usage(10_000, 100)])
    missing = tmp_path / ".claude/projects/p/removed.jsonl"
    (tmp_path / SOURCE_STATE_FILENAME).write_text(json.dumps({
        str(session): {"": {day: 100}}, str(missing): {"": {day: 5000}},
    }))
    (tmp_path / SOURCE_IDS_FILENAME).write_text(json.dumps({str(session): ".codex", str(missing): ".claude"}))
    assert collect_usage(tmp_path, state_dir=tmp_path).daily == {day: 15_000}
    assert collect_usage(tmp_path, state_dir=tmp_path).daily == {day: 15_000}


def test_daily_grok_counts_prompt_once_and_preserves_generated_throughput(tmp_path):
    from acc_token_usage import collect_usage, calendar_day
    _jsonl(tmp_path / ".grok/logs/unified.jsonl", [{
        "ts": STAMP, "msg": "shell.turn.inference_done",
        "ctx": {"prompt_tokens": 1000, "cached_prompt_tokens": 900,
                "completion_tokens": 40, "reasoning_tokens": 20},
    }])
    snapshot = collect_usage(tmp_path, state_dir=tmp_path)
    assert snapshot.daily == {calendar_day(NOW_TS): 1060}
    assert [item.tokens for item in snapshot.increments] == [60]
    grok = next(row for row in harness_rates(snapshot.increments, now=NOW) if row["kind"] == "grok")
    assert grok["tokens_per_minute"] == 60


def _vibe_session_delta(sequence: int, updated_at_ms: int, output: int, total: int) -> dict:
    """Build one Vibe journal projection_delta carrying cumulative tokenUsage.

    Parameters: sequence - journal record sequence number; updated_at_ms - session updatedAt in milliseconds; output - cumulative outputTokens; total - cumulative totalTokens.
    Returns: the journal record dict.
    """
    print(f"sequence={sequence} updated_at_ms={updated_at_ms} output={output} total={total}")
    result = {
        "type": "projection_delta",
        "sequence": sequence,
        "payload": {"delta": [{"op": "set_envelope", "state": {"session": {
            "id": "s1",
            "updatedAt": updated_at_ms,
            "tokenUsage": {
                "cachedInputTokens": 0,
                "inputTokens": max(total - output, 0),
                "outputTokens": output,
                "totalTokens": total,
            },
        }}}]},
    }
    print(result)
    return result


def test_vibe_journal_cumulative_counters_become_live_rate_rows(tmp_path):
    """Scan a local Vibe session journal into live vibe rate increments.

    Parameters: tmp_path - isolated CLI history root and tracker state.
    Returns: None; asserts deltas, project mapping, the vibe rate row, and that
        journal rows stay out of the admin-owned daily graph.
    """
    from acc_token_usage import DEFAULT_RATE_HARNESSES, collect_usage

    session = tmp_path / ".vibe/logs/session/unified/s1"
    _jsonl(session / "journal/0000000000000001.jsonl", [
        _vibe_session_delta(1, int((NOW_TS - 120) * 1000), output=100, total=1000),
        # Repeated cumulative counter: no new increment.
        _vibe_session_delta(2, int((NOW_TS - 90) * 1000), output=100, total=1000),
        _vibe_session_delta(3, int((NOW_TS - 30) * 1000), output=160, total=1600),
    ])
    (session / "meta.json").write_text(
        json.dumps({"environment": {"working_directory": "/repo"}}), encoding="utf-8"
    )

    snapshot = collect_usage(tmp_path, state_dir=tmp_path)
    vibe_rows = [item for item in snapshot.increments if item.harness == "vibe"]
    assert [(item.tokens, item.processed_tokens) for item in vibe_rows] == [(100, 1000), (60, 600)]
    assert all(item.project == "/repo" for item in vibe_rows)
    rows = {row["kind"]: row for row in harness_rates(snapshot.increments, now=NOW)}

    assert ("vibe", "Vibe") in DEFAULT_RATE_HARNESSES
    assert rows["vibe"]["tokens_per_second"] == pytest.approx(60 / 60)
    assert rows["vibe"]["tokens_per_minute"] == 60
    assert rows["vibe"]["tokens_per_hour"] == 160
    # The admin console owns the daily graph; journal rows must not enter it.
    assert snapshot.daily == {}
    print(None)
    return None


def test_vibe_journals_count_each_session_once_and_skip_child_agents(tmp_path):
    """Keep per-session cumulative counters separate and skip child-* sessions.

    Parameters: tmp_path - isolated CLI history root and tracker state.
    Returns: None; asserts one increment stream per root session and no child rows.
    """
    from acc_token_usage import collect_usage

    for name, samples in (
        ("s1", [(1, 500, 50), (2, 900, 90)]),
        ("s2", [(1, 200, 20), (2, 300, 30)]),
        ("child-x", [(1, 999, 99)]),
    ):
        session = tmp_path / ".vibe/logs/session/unified" / name
        _jsonl(session / "journal/0000000000000001.jsonl", [
            _vibe_session_delta(sequence, int((NOW_TS - 10) * 1000), output=output, total=total)
            for sequence, total, output in samples
        ])

    snapshot = collect_usage(tmp_path, state_dir=tmp_path)
    vibe_rows = [item for item in snapshot.increments if item.harness == "vibe"]

    assert sorted(item.tokens for item in vibe_rows) == [10, 20, 40, 50]
    assert len({item.source for item in vibe_rows}) == 2
    assert all("child-" not in item.source for item in vibe_rows)
    print(None)
    return None


def test_vibe_journal_rates_and_admin_daily_stay_separate(monkeypatch, tmp_path):
    """Prove the live vibe row and the admin daily total never double count.

    Parameters: monkeypatch - pytest fixture; tmp_path - isolated home and state.
    Returns: None; asserts journal increments feed rates while admin days feed daily only.
    """
    import acc_token_usage
    import vibe_admin_usage as vibe
    from acc_token_usage import collect_usage

    monkeypatch.setattr(vibe, "scraping_enabled", lambda: True)
    monkeypatch.setattr(vibe, "workspace_id", lambda: "ws-test")
    today = datetime.fromtimestamp(NOW_TS).date().isoformat()
    monkeypatch.setattr(
        vibe, "load_state",
        lambda base: {"daily": {today: 5000}, "fetched_day": today, "login_required": False, "error": None},
    )
    session = tmp_path / ".vibe/logs/session/unified/s1"
    _jsonl(session / "journal/0000000000000001.jsonl", [
        _vibe_session_delta(1, int(NOW_TS * 1000), output=70, total=700),
    ])

    snapshot = collect_usage(tmp_path, state_dir=tmp_path)
    vibe_increments = [item for item in snapshot.increments if item.harness == "vibe"]

    assert [item.tokens for item in vibe_increments] == [70]
    assert snapshot.daily == {today: 5000}
    rows = {row["kind"]: row for row in harness_rates(snapshot.increments, now=NOW)}
    assert rows["vibe"]["tokens_per_minute"] == 70
    assert rows["vibe"]["tokens_per_hour"] == 70
    print(None)
    return None


@pytest.mark.parametrize("legacy", [False, True])
def test_opencode_v2_daily_usage(tmp_path, legacy):
    """Count DeepSeek components once alongside any migrated legacy total.

    Parameters: tmp_path - isolated home and state; legacy - include the old tables.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} legacy={legacy}")
    path = tmp_path / ".local/share/opencode/opencode.db"
    path.parent.mkdir(parents=True)
    stamp = int(NOW_TS * 1000)
    day = datetime.fromtimestamp(NOW_TS).date().isoformat()
    deepseek = json.dumps({
        "model": {"id": "deepseek-v4.1-flash-free", "providerID": "opencode"},
        "tokens": {"input": 584, "output": 35, "reasoning": 1,
                   "cache": {"read": 31744, "write": 10}},
    })
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE session_v2 (id TEXT, directory TEXT)")
        db.execute("INSERT INTO session_v2 VALUES ('s', '/project')")
        db.execute("CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, time_created INTEGER, data TEXT)")
        db.executemany("INSERT INTO session_message VALUES (?, 's', ?, ?, ?)", [
            ("new", "assistant", stamp, deepseek),
            ("user", "user", stamp, deepseek),
            ("bad", "assistant", stamp, "{"),
            ("empty", "assistant", stamp, '{"tokens":null}'),
            ("old", "assistant", stamp, '{"tokens":{"input":60,"output":10}}'),
        ])
        if legacy:
            db.execute("CREATE TABLE session (id TEXT, directory TEXT)")
            db.execute("INSERT INTO session VALUES ('s', '/project')")
            db.execute("CREATE TABLE message (id TEXT, session_id TEXT, time_created INTEGER, data TEXT)")
            db.execute("INSERT INTO message VALUES ('old', 's', ?, ?)",
                       (stamp, '{"role":"assistant","tokens":{"total":70}}'))

    rows = scan_token_increments(tmp_path, state_dir=tmp_path)
    assert sorted(row.tokens for row in rows) == [70, 32374]
    payload = json.loads((tmp_path / "daily_token_usage.json").read_text())
    assert payload["daily_by_harness"]["opencode"] == {day: 32444}
    assert payload["by_project"]["/project"] == {day: 32444}
    print(None)


def test_collect_usage_diagnostics_stay_bounded(tmp_path, capsys):
    """Summarize the snapshot on stderr instead of printing every token increment.

    Parameters: tmp_path - isolated home; capsys - captured diagnostics.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} capsys={capsys}")
    from acc_token_usage import collect_usage

    rows = [_codex_token_count(100 * step) for step in range(1, 301)]
    _jsonl(tmp_path / ".codex/sessions/2026/09/24/rollout-many.jsonl", rows)
    capsys.readouterr()
    snapshot = collect_usage(tmp_path, state_dir=tmp_path / "state")
    diagnostics = capsys.readouterr().err
    assert len(snapshot.increments) >= 299
    assert "TokenIncrement(" not in diagnostics
    assert f"increments={len(snapshot.increments)}" in diagnostics
    print(None)
