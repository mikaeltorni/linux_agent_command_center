"""Checks of the token totals and rates that the native scanner reads from CLI histories."""

import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from acc_token_usage import active_harness_rates, build_published_harness_rates, format_compact_tokens, harness_kind_for_root  # noqa: E402
from rust_tools import tool_path  # noqa: E402
from test_standalone_install_common import installed_tracker_modules  # noqa: E402
from usage_scan import calendar_day, collect_usage  # noqa: E402

NOW = datetime(2026, 9, 24, 12, 0, 0, tzinfo=timezone.utc)
NOW_TS = NOW.timestamp()
STAMP = "2026-09-24T12:00:00Z"
DAY = calendar_day(NOW_TS)


def _jsonl(path: Path, rows: list[dict]) -> Path:
    """Write a line history.

    Parameters: path - file; rows - records.
    Returns: the file.
    """
    print(f"path={path} rows={len(rows)}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    print(path)
    return path


def _codex(total: int, output: int | None = None, last: dict | None = None, stamp: str = STAMP) -> dict:
    """Build a Codex token event.

    Parameters: total, output - running counters; last - counters of the last reply; stamp - time.
    Returns: the event.
    """
    print(f"total={total} output={output} last={last} stamp={stamp}")
    usage = {"total_tokens": total} | ({} if output is None else {"output_tokens": output})
    info = {"total_token_usage": usage} | ({} if last is None else {"last_token_usage": last})
    result = {"type": "event_msg", "timestamp": stamp, "payload": {"type": "token_count", "info": info}}
    print(result)
    return result


def _directory(path: str) -> dict:
    """Build the first event of a Codex session.

    Parameters: path - working directory.
    Returns: the event.
    """
    print(f"path={path}")
    result = {"type": "session_meta", "payload": {"cwd": path}}
    print(result)
    return result


def _scan(home: Path, now: float = NOW_TS, **environment: str):
    """Scan a home that also holds the tracker state.

    Parameters: home - home; now - end of the rate windows; environment - extra variables.
    Returns: the scan result.
    """
    print(f"home={home} now={now} environment={environment}")
    result = collect_usage(home, state_dir=home, now=now, **environment)
    print(result)
    return result


def test_harness_kind_maps_account_homes_to_codex_not_instance_numbers():
    """Numbered accounts share a kind, compatible providers do not.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    kinds = {".codex": "codex", ".codex-account-9": "codex", ".codex-qwen": "qwen", ".codex-openrouter": "openrouter",
             ".codex-nvidia": "nvidia", ".codex-api": "api", ".claude": "claude", ".claude-work": "claude", "other": ""}
    assert {name: harness_kind_for_root(name) for name in kinds} == kinds
    print(None)


def test_scan_aggregates_numbered_codex_accounts_into_one_harness(tmp_path):
    """The rates of all accounts of a CLI are added.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    for account, name, tokens in ((".codex", "a", 100), (".codex-account-2", "b", 40), (".codex-qwen", "c", 70)):
        _jsonl(tmp_path / account / f"sessions/rollout-{name}.jsonl", [_codex(tokens)])
    result = _scan(tmp_path)
    assert result.rates["codex"]["tokens_per_hour"] == 140 and result.rates["qwen"]["tokens_per_hour"] == 70
    assert result.by_harness == {"codex": {DAY: 140}, "qwen": {DAY: 70}}
    print(None)


@pytest.mark.parametrize(("count", "text"), [(12, "12"), (130681, "131k"), (945695, "946k"), (6758015, "6.8M"), (None, "n/a")])
def test_format_compact_tokens_uses_k_and_m(count, text):
    """Long counts are shortened.

    Parameters: count - tokens; text - shown text.
    Returns: None.
    """
    print(f"count={count} text={text}")
    assert format_compact_tokens(count) == text
    print(None)


@pytest.mark.parametrize(("events", "generated"), [
    ([_codex(139527, last={"input_tokens": 139281, "output_tokens": 246, "reasoning_output_tokens": 44})], 246),
    ([_codex(9162935, 66985, {"output_tokens": 246}), _codex(9162935, 66985, {"output_tokens": 0, "reasoning_output_tokens": 0}),
      _codex(9193196, 67138, {"input_tokens": 30108})], 246 + 153),
    ([_codex(100), _codex(180)], 180),
    ([_codex(100, 50), _codex(30, 20)], 70),
    ([_codex(100, 50), _codex(900)], 50),
])
def test_codex_rates_count_generated_tokens(tmp_path, events, generated):
    """The last reply counts first, then the change of the output, then of the total.

    Parameters: tmp_path - isolated home; events - token events; generated - expected tokens.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} events={events} generated={generated}")
    _jsonl(tmp_path / ".codex/sessions/rollout.jsonl", events)
    assert _scan(tmp_path).rates["codex"]["tokens_per_hour"] == generated
    print(None)


def test_records_without_counters_are_not_estimated(tmp_path):
    """Text is never turned into tokens, and damaged lines are skipped.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    path = _jsonl(tmp_path / ".codex/sessions/rollout.jsonl", [_directory("/tmp/p"), {"type": "event_msg", "timestamp": STAMP,
                  "payload": {"type": "agent_message", "message": "token_count hello " * 50}}, _codex(5, stamp="soon")])
    path.write_bytes(path.read_bytes() + b'{"token_count": \n\xff token_count\n[]\n')
    result = _scan(tmp_path)
    assert result.daily == {} and all(row["tokens_per_hour"] is None for row in result.rates.values())
    print(None)


def test_damaged_characters_do_not_hide_a_report(tmp_path):
    """Half an emoji or an invalid byte in unrelated text is no reason to skip a line.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    row = {"timestamp": STAMP, "sessionId": "s", "cwd": "/tmp/p", "message": {"id": "m", "content": "cut \ud83d", "usage": {"input_tokens": 5}}}
    path = _jsonl(tmp_path / ".claude/projects/a/s.jsonl", [row])
    path.write_bytes(path.read_bytes() + json.dumps(row | {"sessionId": "t"}).replace("cut", "c@t").encode().replace(b"@", b"\xff"))
    assert _scan(tmp_path).daily == {DAY: 10}
    print(None)


def test_rate_windows_end_now_and_keep_silent_harnesses_apart(tmp_path):
    """Rates are averages over a minute; a harness without history has no numbers.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    _jsonl(tmp_path / ".codex/sessions/rollout.jsonl", [_codex(900, last={"output_tokens": 900})])
    rows = {offset: _scan(tmp_path, NOW_TS + offset).rates for offset in (0, 59, 60, 3599, 3600, -1)}
    seen = {offset: tuple(row["codex"][f"tokens_per_{unit}"] for unit in ("second", "minute", "hour")) for offset, row in rows.items()}
    assert seen == {0: (15.0, 900, 900), 59: (15.0, 900, 900), 60: (0.0, 0, 900), 3599: (0.0, 0, 900), 3600: (0.0, 0, 0), -1: (0.0, 0, 0)}
    assert rows[0]["grok"] == {"kind": "grok", "label": "Grok", "tokens_per_second": None, "tokens_per_minute": None, "tokens_per_hour": None}
    assert [row["kind"] for row in active_harness_rates(list(rows[0].values()))] == ["codex"]
    assert active_harness_rates(list(rows[60].values())) == []
    print(None)


def test_claude_counts_the_largest_report_of_a_message(tmp_path):
    """A message is logged several times while it grows.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")

    def row(session: str, usage: dict) -> dict:
        """Build a transcript line.

        Parameters: session - session name; usage - counters.
        Returns: the line.
        """
        print(f"session={session} usage={usage}")
        result = {"timestamp": STAMP, "sessionId": session, "cwd": "/tmp/p", "message": {"id": "m1", "usage": usage}}
        print(result)
        return result

    full = {"input_tokens": 10, "cache_creation_input_tokens": 20, "cache_read_input_tokens": 30, "output_tokens": 40}
    _jsonl(tmp_path / ".claude/projects/a/s.jsonl", [row("a", {"input_tokens": 10}), row("a", full), row("a", {"output_tokens": 1}), row("b", {"output_tokens": 7})])
    result = _scan(tmp_path)
    assert result.by_harness == {"claude": {DAY: 107}} and result.by_project == {"/tmp/p": {DAY: 107}}
    assert result.rates["claude"]["tokens_per_hour"] == 107
    print(None)


@pytest.mark.parametrize("legacy", [False, True])
def test_opencode_reads_both_message_tables_once(tmp_path, legacy):
    """A migrated message counts once, by its own total or its parts.

    Parameters: tmp_path - isolated home; legacy - whether the older table is there too.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} legacy={legacy}")
    path = tmp_path / ".local/share/opencode/opencode.db"
    path.parent.mkdir(parents=True)
    stamp = int(NOW_TS * 1000)
    parts = json.dumps({"tokens": {"input": 584, "output": 35, "reasoning": 1, "cache": {"read": 31744, "write": 10}}})
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE session_v2 (id TEXT, directory TEXT)")
        db.execute("INSERT INTO session_v2 VALUES ('s', '/project')")
        db.execute("CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, time_created INTEGER, data TEXT)")
        db.executemany("INSERT INTO session_message VALUES (?, 's', ?, ?, ?)", [
            ("new", "assistant", stamp, parts), ("user", "user", stamp, parts), ("bad", "assistant", stamp, "{"),
            ("empty", "assistant", stamp, '{"tokens": null}'), ("old", "assistant", stamp, '{"tokens": {"input": 60, "output": 10}}')])
        if legacy:
            db.execute("CREATE TABLE session (id TEXT, directory TEXT)")
            db.execute("INSERT INTO session VALUES ('s', '/project')")
            db.execute("CREATE TABLE message (id TEXT, session_id TEXT, time_created INTEGER, data TEXT)")
            db.executemany("INSERT INTO message VALUES (?, 's', ?, ?)", [
                ("old", stamp, '{"role": "assistant", "tokens": {"total": 70}}'), ("ask", stamp, '{"role": "user", "tokens": {"total": 9}}')])
    db.close()
    result = _scan(tmp_path)
    assert result.by_harness == {"opencode": {DAY: 32444}} and result.by_project == {"/project": {DAY: 32444}}
    assert result.rates["opencode"]["tokens_per_minute"] == 32444
    print(None)


def test_opencode_reads_the_oldest_table_layout(tmp_path):
    """The first releases had no session table and no identifiers.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    path = tmp_path / ".local/share/opencode/opencode.db"
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE message (time_created INTEGER, data TEXT)")
        db.executemany("INSERT INTO message VALUES (?, ?)", [(int(NOW_TS * 1000), '{"role": "assistant", "tokens": {"total": 70}}')] * 2)
    db.close()
    assert _scan(tmp_path).by_project == {"": {DAY: 140}}
    print(None)


def test_grok_generated_and_prompt_tokens(tmp_path):
    """Rates count the reply; daily totals add the prompt once, with its cached part.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    _jsonl(tmp_path / ".grok/logs/unified.jsonl", [
        {"ts": STAMP, "msg": "shell.turn.inference_done", "ctx": {"prompt_tokens": 1000, "cached_prompt_tokens": 900, "completion_tokens": 40, "reasoning_tokens": 20}},
        {"ts": STAMP, "msg": "billing: fetched credits config", "ctx": {}},
        {"ts": "2026-09-24T11:59:00Z", "msg": "shell.turn.inference_done", "ctx": {"completion_tokens": 20, "reasoning_tokens": 5}}])
    result = _scan(tmp_path)
    assert (result.rates["grok"]["tokens_per_minute"], result.rates["grok"]["tokens_per_hour"]) == (60, 85)
    assert result.daily == {DAY: 1085}
    print(None)


def test_gemini_contributes_to_daily_totals_not_harness_rates(tmp_path):
    """Gemini has no rate row.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    chat = tmp_path / ".gemini/tmp/chat.json"
    chat.parent.mkdir(parents=True)
    chat.write_text(json.dumps({"projectPath": "/tmp/p", "messages": [{"timestamp": STAMP, "usageMetadata": {"totalTokenCount": 50}},
                    {"time": STAMP, "tokens": {"totalTokens": 7}}, {"timestamp": STAMP}]}), encoding="utf-8")
    result = _scan(tmp_path)
    assert result.by_project == {"/tmp/p": {DAY: 57}} and "gemini" not in result.rates
    print(None)


def test_worktrees_and_links_count_for_their_project(tmp_path):
    """Work in a linked worktree belongs to the checkout.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    (tmp_path / "widget").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "widget")
    for name, folder in (("a", ".worktrees/widget/widget_feat-work"), ("b", "link"), ("c", "widget")):
        _jsonl(tmp_path / f".codex/sessions/rollout-{name}.jsonl", [_directory(str(tmp_path / folder)), _codex(100)])
    assert _scan(tmp_path).by_project == {str(tmp_path / "widget"): {DAY: 300}}
    print(None)


def test_totals_outlive_their_files_and_follow_changes(tmp_path):
    """A changed file replaces its totals, a deleted one keeps them.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    session = _jsonl(tmp_path / ".codex-account-9/sessions/rollout.jsonl", [_codex(100)])
    assert _scan(tmp_path).daily == {DAY: 100}
    _jsonl(session, [_codex(100), _codex(150)])
    assert _scan(tmp_path).daily == {DAY: 150}
    session.unlink()
    result = _scan(tmp_path)
    assert result.daily == {DAY: 150} and result.by_harness == {"codex": {DAY: 150}}
    assert result.rates["codex"]["tokens_per_hour"] is None
    for name in ("daily_token_usage.json", "token_usage_sources.json", "token_usage_source_ids.json"):
        assert (tmp_path / name).stat().st_mode & 0o777 == 0o600
    print(None)


def test_damaged_saved_totals_are_left_out(tmp_path):
    """Only positive counts of named files survive.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    (tmp_path / "token_usage_sources.json").write_text(json.dumps({
        "/h/.claude/projects/p/removed.jsonl": {"": {DAY: 5000, "x": "y", "z": -1}, "/p": 3}, "/bad": 7}), encoding="utf-8")
    (tmp_path / "token_usage_source_ids.json").write_text(json.dumps({"/h/.claude/projects/p/removed.jsonl": ".claude", "/bad": 1}), encoding="utf-8")
    result = _scan(tmp_path)
    assert result.daily == {DAY: 5000} and result.by_harness == {"claude": {DAY: 5000}}
    print(None)


def test_copied_codex_rollout_counts_only_most_complete_session(tmp_path):
    """A session that was copied to another account counts once, also after the copy is gone.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    name = "sessions/rollout-2026-09-24T12-00-00-session-123.jsonl"
    _jsonl(tmp_path / ".codex" / name, [_codex(100)])
    copy = _jsonl(tmp_path / ".codex-account-2" / name, [_codex(100), _codex(150)])
    result = _scan(tmp_path)
    assert result.daily == {DAY: 150} and result.rates["codex"]["tokens_per_hour"] == 150
    copy.unlink()
    assert _scan(tmp_path).daily == {DAY: 150}
    print(None)


def test_daily_totals_count_processed_context_per_day(tmp_path):
    """The daily graph includes the context, the rates do not.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    reply = {"output_tokens": 100, "reasoning_output_tokens": 50}
    _jsonl(tmp_path / ".codex/sessions/rollout.jsonl", [
        _directory(str(tmp_path / "widget")), _codex(10_000, 100, reply), _codex(10_000, 100, {"output_tokens": 0}), _codex(18_000, 180, {"output_tokens": 80}, "2026-09-25T12:00:00Z")])
    result = _scan(tmp_path)
    assert result.daily == {DAY: 10_000, calendar_day(NOW_TS + 86400): 8_000}
    assert result.by_project == {str(tmp_path / "widget"): result.daily}
    assert result.rates["codex"]["tokens_per_minute"] == 100 and result.payload["token_metric"] == "processed"
    print(None)


def _vibe(sequence: int, updated_at: float, output: int, total: int) -> dict:
    """Build a Vibe journal line with running counters.

    Parameters: sequence - line number; updated_at - epoch seconds; output, total - counters.
    Returns: the line.
    """
    print(f"sequence={sequence} updated_at={updated_at} output={output} total={total}")
    usage = {"cachedInputTokens": 0, "inputTokens": total - output, "outputTokens": output, "totalTokens": total}
    state = {"session": {"id": "s1", "updatedAt": int(updated_at * 1000), "tokenUsage": usage}}
    result = {"type": "projection_delta", "sequence": sequence, "payload": {"delta": [{"op": "set_envelope", "state": state}]}}
    print(result)
    return result


def test_vibe_journals_feed_the_rates_only(tmp_path):
    """Running counters become changes; child agents are part of their parent.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    sessions = tmp_path / ".vibe/logs/session/unified"
    _jsonl(sessions / "s1/journal/0000000000000001.jsonl", [_vibe(1, NOW_TS - 120, 100, 1000), _vibe(2, NOW_TS - 90, 100, 1000)])
    _jsonl(sessions / "s1/journal/0000000000000002.jsonl", [_vibe(3, NOW_TS - 30, 160, 1600)])
    _jsonl(sessions / "s2/journal/0000000000000001.jsonl", [_vibe(1, NOW_TS, 20, 200), _vibe(2, NOW_TS, 30, 300)])
    _jsonl(sessions / "child-x/journal/0000000000000001.jsonl", [_vibe(1, NOW_TS, 999, 999)])
    result = _scan(tmp_path)
    assert (result.rates["vibe"]["tokens_per_minute"], result.rates["vibe"]["tokens_per_hour"]) == (90, 190)
    assert result.daily == {}
    print(None)


def test_unfinished_worker_line_is_counted_when_it_is_complete(tmp_path):
    """The running worker reads only what was added, and reports it.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    stamp = datetime.now(timezone.utc).isoformat()
    session = _jsonl(tmp_path / ".codex/sessions/rollout.jsonl", [_codex(100, stamp=stamp)])
    env = os.environ | {"HOME": str(tmp_path), "ACC_TRACKER_STATE_DIR": str(tmp_path)}
    line = json.dumps(_codex(130, stamp=stamp))
    with subprocess.Popen([tool_path("acc-harness-rates")], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as worker:
        seen = []
        for addition in ("", line[:40], line[40:] + "\n"):
            with session.open("a", encoding="utf-8") as output:
                output.write(addition)
            rows = {row["kind"]: row for row in json.loads(worker.stdout.readline())}
            seen.append(rows["codex"]["tokens_per_hour"])
        worker.stdin.close()
        assert worker.wait(timeout=5) == 0
    assert seen[0] == 100 and seen[-1] == 130
    print(None)


@pytest.mark.parametrize("arguments", [["--twice"], ["--once", "soon"], ["--once", "nan"], ["--once", "1", "2"]])
def test_wrong_arguments_are_refused(tmp_path, arguments):
    """Nothing is written for a wrong command.

    Parameters: tmp_path - isolated home; arguments - wrong arguments.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} arguments={arguments}")
    env = os.environ | {"HOME": str(tmp_path), "ACC_TRACKER_STATE_DIR": str(tmp_path)}
    result = subprocess.run([tool_path("acc-harness-rates"), *arguments], env=env, capture_output=True, text=True, timeout=10)
    assert result.returncode == 2 and "usage:" in result.stderr and list(tmp_path.iterdir()) == []
    print(None)


def test_model_status_reports_the_same_rates(tmp_path, monkeypatch):
    """The published status, the command and the scanner agree.

    Parameters: tmp_path - isolated home; monkeypatch - program location.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import acc_token_usage
    from acc_model_status_bar import publish_model_status

    monkeypatch.setattr(acc_token_usage, "rates_program", lambda: Path(tool_path("acc-harness-rates")))
    _jsonl(tmp_path / ".codex/sessions/rollout.jsonl", [_codex(100)])
    rows = build_published_harness_rates(tmp_path, now=NOW, state_dir=tmp_path)
    assert {row["kind"]: row for row in rows} == _scan(tmp_path).rates
    assert publish_model_status([], [], now=NOW, state_dir=tmp_path, home=tmp_path)["harness_rates"] == rows
    env = os.environ | {"HOME": str(tmp_path), "ACC_TRACKER_STATE_DIR": str(tmp_path), "PYTHONPATH": str(SCRIPTS)}
    reply = subprocess.run([sys.executable, str(SCRIPTS / "codex-agent-tracker"), "model-status", "--json"], cwd=SCRIPTS, env=env, capture_output=True, text=True, check=True)
    assert json.loads(reply.stdout)["harness_rates"] == rows and "used_percent" not in reply.stdout
    monkeypatch.setattr(acc_token_usage, "rates_program", lambda: tmp_path / "missing")
    assert build_published_harness_rates(tmp_path, now=NOW, state_dir=tmp_path) == []
    print(None)


def test_installer_copies_the_module() -> None:
    """The shared installer deploys the readers.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert "acc_token_usage.py" in installed_tracker_modules()
    print(None)
