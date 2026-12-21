"""Tests for the Vibe admin usage scraper and its acc_token_usage integration."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import vibe_admin_usage as vibe  # noqa: E402

NOW = datetime(2026, 11, 25, 12, 0, 0).timestamp()  # naive local noon
TODAY = datetime.fromtimestamp(NOW).date().isoformat()
YESTERDAY = "2026-11-24"


def _group(usage_type="vibe", billing_group="input", value=100, bucket="2026-11-25T10:00:00.000Z"):
    """Build one timeseries group row.
    Parameters: usage_type - group usageType; billing_group - group billingGroup; value - token value; bucket - ISO timeBucket.
    Returns: the group dict.
    """
    print(f"usage_type={usage_type} billing_group={billing_group} value={value} bucket={bucket}")
    result = {
        "usageType": usage_type,
        "billingGroup": billing_group,
        "value": value,
        "timeBucket": bucket,
    }
    print(result)
    return result


def _ok_payload(groups):
    """Wrap groups in a successful tRPC envelope.
    Parameters: groups - list of group dicts.
    Returns: the encoded response dict.
    """
    print(f"groups={groups}")
    result = {"result": {"data": {"json": {"groups": groups, "aggregates": None, "metadata": {"hasMore": False}}}}}
    print(result)
    return result


def _dom(payload) -> str:
    """Render a payload the way headless Chrome renders API JSON.
    Parameters: payload - object to JSON-encode inside a <pre> block.
    Returns: the dump-dom HTML fragment.
    """
    print(f"payload={payload}")
    result = f'<html><head></head><body><pre>{json.dumps(payload)}</pre></body></html>'
    print(result)
    return result


def test_build_timeseries_url_encodes_trpc_input_with_date_meta():
    """Build the costTimeseries URL.
    Parameters: none.
    Returns: None; asserts the encoded input carries workspace, range, granularity, Date meta.
    """
    print("parameters=none")
    import urllib.parse

    url = vibe.build_timeseries_url("ws-1", "2026-10-26T22:00:00.000Z", "2026-11-26T22:00:00.000Z")
    assert url.startswith("https://admin.mistral.ai/api/local-trpc/usage.costTimeseries?input=")
    raw = urllib.parse.unquote(url.split("input=", 1)[1])
    payload = json.loads(raw)
    assert payload["json"]["workspaceIds"] == ["ws-1"]
    assert payload["json"]["granularity"] == "day"
    assert payload["json"]["untracked"] is False
    assert payload["json"]["start"] == "2026-10-26T22:00:00.000Z"
    assert payload["meta"]["values"] == {"start": ["Date"], "end": ["Date"]}
    print(None)
    return None


def test_parse_bucket_day_maps_utc_bucket_to_local_day():
    """Convert timeBucket values to local calendar days.
    Parameters: none.
    Returns: None; asserts local-day mapping and rejection of junk.
    """
    print("parameters=none")
    bucket = "2026-11-25T10:00:00.000Z"
    expected = datetime.fromisoformat(bucket.replace("Z", "+00:00")).astimezone().date().isoformat()
    assert vibe.parse_bucket_day(bucket) == expected
    assert vibe.parse_bucket_day("not-a-date") is None
    assert vibe.parse_bucket_day(None) is None
    print(None)
    return None


def test_sum_vibe_daily_filters_and_sums_token_groups_per_local_day():
    """Sum only vibe input/output/cached groups into local days.
    Parameters: none.
    Returns: None; asserts filtering and per-day sums.
    """
    print("parameters=none")
    groups = [
        _group(value=100, bucket="2026-11-25T10:00:00.000Z"),
        _group(billing_group="output", value=40, bucket="2026-11-25T11:00:00.000Z"),
        _group(billing_group="cached", value=7, bucket="2026-11-25T11:30:00.000Z"),
        _group(value=1000, bucket="2026-11-24T21:00:00.000Z"),
        _group(usage_type="other", value=999, bucket="2026-11-25T10:00:00.000Z"),
        _group(billing_group="calls", value=5, bucket="2026-11-25T10:00:00.000Z"),
        _group(value=-3, bucket="2026-11-25T10:00:00.000Z"),
        _group(value=9, bucket=None),
        "junk",
    ]
    day25 = datetime.fromisoformat("2026-11-25T10:00:00+00:00").astimezone().date().isoformat()
    day24 = datetime.fromisoformat("2026-11-24T21:00:00+00:00").astimezone().date().isoformat()
    totals = vibe.sum_vibe_daily(groups)
    assert totals == {day25: 147, day24: 1000}
    assert vibe.sum_vibe_daily(None) == {}
    print(None)
    return None


def test_sum_vibe_daily_counts_subscription_login_rows():
    """Count Vibe calls billed as ``usage`` after a subscription login, beside older ``vibe`` rows.
    Parameters: none.
    Returns: None; asserts both login types add up on the switch day and after it.
    """
    print("parameters=none")
    groups = [
        _group(usage_type="vibe", billing_group="cached", value=700, bucket="2026-11-24T10:00:00.000Z"),
        _group(usage_type="usage", billing_group="cached", value=40, bucket="2026-11-24T10:00:00.000Z"),
        _group(usage_type="usage", billing_group="input", value=20, bucket="2026-11-25T10:00:00.000Z"),
        _group(usage_type="usage", billing_group="output", value=3, bucket="2026-11-25T10:00:00.000Z"),
        _group(usage_type="usage", billing_group="calls", value=999, bucket="2026-11-25T10:00:00.000Z"),
    ]
    totals = vibe.sum_vibe_daily(groups)
    assert totals == {YESTERDAY: 740, TODAY: 23}
    print(None)
    return None


def test_classify_response_handles_ok_error_and_login_page():
    """Classify scraped responses.
    Parameters: none.
    Returns: None; asserts ok/error/login_required classification.
    """
    print("parameters=none")
    ok = vibe.classify_response(_dom(_ok_payload([_group(value=55)])))
    assert ok["ok"] is True and sum(ok["daily"].values()) == 55
    api_error = vibe.classify_response(_dom({"error": {"json": {"message": "Unauthorized", "code": -32600}}}))
    assert api_error["ok"] is False and api_error["login_required"] is True
    bad_request = vibe.classify_response(_dom({"error": {"json": {"message": "Granularity day is not available for this period"}}}))
    assert bad_request["ok"] is False and bad_request["login_required"] is False
    login_html = vibe.classify_response("<html><body>Sign in</body></html>")
    assert login_html["ok"] is False and login_html["login_required"] is True
    empty = vibe.classify_response("")
    assert empty["ok"] is False and empty["login_required"] is False
    assert not vibe.classify_response(_dom({"result": {"data": {}}}))["ok"]
    print(None)
    return None


def test_extract_pre_json_unescapes_dump_dom():
    """Extract the <pre> JSON from dump-dom output.
    Parameters: none.
    Returns: None; asserts unescaping and None when absent.
    """
    print("parameters=none")
    dom = '<html><body><pre>{"a": "x&amp;y"}</pre></body></html>'
    assert json.loads(vibe.extract_pre_json(dom)) == {"a": "x&y"}
    assert vibe.extract_pre_json("<html><body>login</body></html>") is None
    print(None)
    return None


def _fake_profile(tmp_path: Path) -> Path:
    """Create a minimal fake Chrome profile with cookie store.
    Parameters: tmp_path - pytest temp dir.
    Returns: the fake profile root.
    """
    print(f"tmp_path={tmp_path}")
    root = tmp_path / "chrome"
    (root / "Default").mkdir(parents=True)
    (root / "Local State").write_text("{}", encoding="utf-8")
    (root / "Default" / "Cookies").write_bytes(b"fake")
    print(root)
    return root


def test_fetch_daily_tokens_runs_headless_chrome_and_classifies(monkeypatch, tmp_path):
    """Run the full fetch path offline with a fake runner.
    Parameters: monkeypatch - pytest fixture; tmp_path - pytest temp dir.
    Returns: None; asserts the runner receives --dump-dom with the API URL and the response is classified.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setenv("ACC_VIBE_ADMIN_WORKSPACE_ID", "ws-test")
    seen = {}

    def runner(cmd, **kwargs):
        print(f"cmd={cmd} kwargs={kwargs}")
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, stdout=_dom(_ok_payload([_group(value=42)])), stderr="")

    result = vibe.fetch_daily_tokens(workspace="ws-test", now=NOW, runner=runner, chrome="/bin/echo", profile_source=_fake_profile(tmp_path), timeout=5)
    assert result["ok"] is True and sum(result["daily"].values()) == 42
    assert "--dump-dom" in seen["cmd"]
    assert any("usage.costTimeseries" in part for part in seen["cmd"])
    assert any(part.startswith("--user-data-dir=") for part in seen["cmd"])
    print(None)
    return None


def test_fetch_daily_tokens_reports_chrome_failure(monkeypatch, tmp_path):
    """Report chrome failures as non-login errors.
    Parameters: monkeypatch - pytest fixture; tmp_path - pytest temp dir.
    Returns: None; asserts error result when chrome exits nonzero.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    def runner(cmd, **kwargs):
        print(f"cmd={cmd}")
        return subprocess.CompletedProcess(cmd, 21, stdout="", stderr="boom")

    result = vibe.fetch_daily_tokens(workspace="ws-test", now=NOW, runner=runner, chrome="/bin/false", profile_source=_fake_profile(tmp_path), timeout=5)
    assert result["ok"] is False and result["login_required"] is False and "21" in result["error"]
    print(None)
    return None


def test_pick_granularity_matches_range_length():
    """Choose day for short ranges and week for long ones.
    Parameters: none.
    Returns: None; asserts the granularity selection.
    """
    print("parameters=none")
    assert vibe.pick_granularity(7) == "day"
    assert vibe.pick_granularity(31) == "day"
    assert vibe.pick_granularity(120) == "week"
    print(None)
    return None


def test_fetch_daily_tokens_retries_with_week_when_day_rejected(monkeypatch, tmp_path):
    """Retry a rejected day granularity with week.
    Parameters: monkeypatch - pytest fixture; tmp_path - pytest temp dir.
    Returns: None; asserts the second attempt uses week granularity and succeeds.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    seen = []

    def runner(cmd, **kwargs):
        print(f"cmd={cmd}")
        seen.append(cmd[-1])
        if len(seen) == 1:
            return subprocess.CompletedProcess(cmd, 0, stdout=_dom({"error": {"json": {"message": "Granularity day is not available for this period"}}}), stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout=_dom(_ok_payload([_group(value=9)])), stderr="")

    import urllib.parse

    result = vibe.fetch_daily_tokens(workspace="ws-test", days_back=20, now=NOW, runner=runner, chrome="/bin/echo", profile_source=_fake_profile(tmp_path), timeout=5)
    assert result["ok"] is True and sum(result["daily"].values()) == 9
    assert len(seen) == 2
    assert '"granularity":"day"' in urllib.parse.unquote(seen[0])
    assert '"granularity":"week"' in urllib.parse.unquote(seen[1])
    print(None)
    return None


def test_fetch_daily_tokens_disabled_under_pytest():
    """Refuse to scrape under pytest without a runner override.
    Parameters: none.
    Returns: None; asserts the pytest guard returns an error result.
    """
    print("parameters=none")
    result = vibe.fetch_daily_tokens(workspace="ws-test", now=NOW, runner=lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not run")))
    assert result["ok"] is False and "pytest" in result["error"]
    print(None)
    return None


def test_refresh_state_rechecks_partial_days_and_merges_history(monkeypatch, tmp_path):
    """Cache partial totals briefly and refresh within the day.
    Parameters: monkeypatch - pytest fixture; tmp_path - pytest temp dir.
    Returns: None; asserts refresh interval, merge, and persistence.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    monkeypatch.setenv("ACC_VIBE_ADMIN_WORKSPACE_ID", "ws-test")
    calls = []

    def fetcher(workspace, days_back, now):
        """Supply a successful usage sample.
        Parameters: workspace - workspace id; days_back - history length; now - sample time.
        Returns: daily usage response.
        """
        print(f"workspace={workspace} days_back={days_back} now={now}")
        calls.append(now)
        result = {"ok": True, "daily": {YESTERDAY: 1000, TODAY: 500}}
        print(result)
        return result

    state = vibe.refresh_state(tmp_path, now=NOW, fetcher=fetcher)
    assert state["daily"] == {YESTERDAY: 1000, TODAY: 500}
    assert state["fetched_day"] == TODAY
    assert state["error"] is None
    # Avoid a second scrape inside the refresh interval.
    again = vibe.refresh_state(tmp_path, now=NOW + 60, fetcher=fetcher)
    assert len(calls) == 1 and again["daily"] == {YESTERDAY: 1000, TODAY: 500}
    # Next day: re-scrape, replace today's partial value, keep history.
    next_day = NOW + 86400
    def fetcher2(workspace, days_back, now):
        """Supply a successful usage sample.
        Parameters: workspace - workspace id; days_back - history length; now - sample time.
        Returns: daily usage response.
        """
        print(f"workspace={workspace} days_back={days_back} now={now}")
        calls.append(now)
        result = {"ok": True, "daily": {YESTERDAY: 1000, TODAY: 900}}
        print(result)
        return result

    partial = vibe.refresh_state(tmp_path, now=NOW + 300, fetcher=fetcher2)
    assert partial["daily"][TODAY] == 900
    later = vibe.refresh_state(tmp_path, now=next_day, fetcher=fetcher2)
    assert len(calls) == 3
    assert later["daily"][TODAY] == 900 and later["daily"][YESTERDAY] == 1000
    # Persisted to disk.
    on_disk = vibe.load_state(tmp_path)
    assert on_disk["daily"] == later["daily"] and on_disk["fetched_day"] == later["fetched_day"]
    print(None)
    return None


def test_refresh_state_backoff_and_login_required_keep_old_data(monkeypatch, tmp_path):
    """Keep cached days on failure and flag a required login once.
    Parameters: monkeypatch - pytest fixture; tmp_path - pytest temp dir.
    Returns: None; asserts backoff, error and login_required flags.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    monkeypatch.setenv("ACC_VIBE_ADMIN_WORKSPACE_ID", "ws-test")
    vibe.save_state(tmp_path, {"daily": {YESTERDAY: 1000}, "fetched_day": YESTERDAY, "last_attempt_at": None, "login_required": False, "error": None})
    calls = []

    def bad(workspace, days_back, now):
        """Simulate rejection of a workspace refresh.
        Parameters: workspace - workspace ID; days_back - requested days; now - attempt timestamp.
        Returns: an unauthorized response requiring login.
        """
        print(f"workspace={workspace} days_back={days_back} now={now}")
        calls.append(now)
        result = {"ok": False, "error": "Unauthorized", "login_required": True}
        print(result)
        return result

    state = vibe.refresh_state(tmp_path, now=NOW, fetcher=bad)
    assert state["daily"] == {YESTERDAY: 1000}
    assert state["login_required"] is True and vibe.needs_login(state) is True
    # Backoff: a second attempt within the window is skipped.
    state2 = vibe.refresh_state(tmp_path, now=NOW + 899, fetcher=bad)
    assert len(calls) == 1 and state2["login_required"] is True
    # Force retries immediately.
    state3 = vibe.refresh_state(tmp_path, now=NOW + 899, force=True, fetcher=bad)
    assert len(calls) == 2
    print(None)
    return None


def test_load_state_validates_junk(tmp_path):
    """Drop malformed entries from the cached state.
    Parameters: tmp_path - pytest temp dir.
    Returns: None; asserts only positive int day amounts survive.
    """
    print(f"tmp_path={tmp_path}")
    vibe.save_state(tmp_path, {"daily": {"2026-11-24": 10, "bad-day": 5, "2026-11-25": -3, "2026-11-26": "x"}, "fetched_day": "2026-11-26", "login_required": 1})
    state = vibe.load_state(tmp_path)
    assert state["daily"] == {"2026-11-24": 10}
    assert state["fetched_day"] == "2026-11-26"
    assert state["login_required"] is True
    print(None)
    return None


def test_collect_usage_merges_cached_vibe_days_into_totals(monkeypatch, tmp_path):
    """Integrate the cached Vibe admin days into daily totals, not the live rates.
    Parameters: monkeypatch - pytest fixture; tmp_path - pytest temp dir.
    Returns: None; asserts daily/by_project/payload include vibe days exactly once while the noon-anchored admin blobs stay out of the live increment stream (the local journal owns vibe rates).
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import acc_token_usage

    monkeypatch.setattr(vibe, "scraping_enabled", lambda: True)
    monkeypatch.setattr(vibe, "workspace_id", lambda: "ws-test")
    monkeypatch.setattr(
        vibe,
        "load_state",
        lambda base: {"daily": {YESTERDAY: 1000, TODAY: 2500}, "fetched_day": TODAY, "login_required": False, "error": None},
    )
    snapshot = acc_token_usage.collect_usage(tmp_path, state_dir=tmp_path)
    assert snapshot.daily == {YESTERDAY: 1000, TODAY: 2500}
    assert snapshot.by_project[""] == {YESTERDAY: 1000, TODAY: 2500}
    vibe_rows = [item for item in snapshot.increments if item.harness == "vibe"]
    assert vibe_rows == []
    rows = {row["kind"]: row for row in acc_token_usage.harness_rates(snapshot.increments, now=datetime(2026, 11, 25, 13, 0, 0))}
    assert rows["vibe"]["tokens_per_second"] is None
    published = json.loads(acc_token_usage.daily_payload_path(tmp_path).read_text(encoding="utf-8"))
    assert published["daily"] == {YESTERDAY: 1000, TODAY: 2500}
    assert published["daily_by_harness"]["vibe"] == {YESTERDAY: 1000, TODAY: 2500}
    assert published["vibe_admin"]["enabled"] is True and published["vibe_admin"]["login_required"] is False
    # Rescan does not double count.
    again = acc_token_usage.collect_usage(tmp_path, state_dir=tmp_path)
    assert again.daily == {YESTERDAY: 1000, TODAY: 2500}
    print(None)
    return None


def test_collect_usage_removes_stale_vibe_source_when_disabled(monkeypatch, tmp_path):
    """Drop the retained vibe-admin source when scraping is disabled.
    Parameters: monkeypatch - pytest fixture; tmp_path - pytest temp dir.
    Returns: None; asserts the vibe source disappears from the retained state.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import acc_token_usage

    sources = {"vibe-admin://ws-test": {"": {YESTERDAY: 1000}}}
    acc_token_usage._write_json_object(tmp_path / acc_token_usage.SOURCE_STATE_FILENAME, sources)
    monkeypatch.setattr(vibe, "scraping_enabled", lambda: False)
    snapshot = acc_token_usage.collect_usage(tmp_path, state_dir=tmp_path)
    assert snapshot.daily == {}
    on_disk = json.loads((tmp_path / acc_token_usage.SOURCE_STATE_FILENAME).read_text(encoding="utf-8"))
    assert "vibe-admin://ws-test" not in on_disk
    print(None)
    return None


def test_installers_copy_the_vibe_admin_module():
    """Installers must ship vibe_admin_usage.py beside acc_token_usage.py.
    Parameters: none.
    Returns: None; asserts both installer scripts copy the module.
    """
    print("parameters=none")
    root = Path(__file__).resolve().parent.parent
    for relative in ("lib/codex_agent_tracker.sh", "scripts/install_standalone.sh"):
        source = (root / relative).read_text(encoding="utf-8")
        assert '"$bin_dir/vibe_admin_usage.py"' in source, relative
    print(None)
    return None


def test_main_prints_cached_state(tmp_path, capsys):
    """Run the CLI entrypoint without a refresh.
    Parameters: tmp_path - pytest temp dir; capsys - pytest capture fixture.
    Returns: None; asserts exit code 0 and printed state.
    """
    print(f"tmp_path={tmp_path}")
    vibe.save_state(tmp_path, {"daily": {YESTERDAY: 5}, "fetched_day": YESTERDAY, "last_attempt_at": None, "login_required": False, "error": None})
    code = vibe.main(["--state-dir", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    document, _ = json.JSONDecoder().raw_decode(_last_json(out))
    assert document["daily"] == {YESTERDAY: 5}
    print(None)
    return None


def _last_json(text: str) -> str:
    """Return the last JSON object printed to the console.
    Parameters: text - captured stdout.
    Returns: the trailing JSON document as a string.
    """
    print(f"text={text[:200]}")
    start = text.index("{\n")
    result = text[start:]
    print(result[:200])
    return result
