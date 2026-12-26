"""Public checks for the reader of the Mistral web console, with a fake Chrome."""

from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import unquote

import pytest

from rust_tools import tool_path
from usage_scan import collect_usage

NOW = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
TODAY = NOW.date().isoformat()
YESTERDAY = (NOW - timedelta(days=1)).date().isoformat()
CHROME = """#!/bin/bash
echo "$*" >> "$HOME/calls"
number=$(wc -l < "$HOME/calls")
[[ -f "$HOME/response$number" ]] || number=
cat "$HOME/response$number"
exit "$(cat "$HOME/status" 2>/dev/null || echo 0)"
"""


def save_state(state_dir: Path, state: dict) -> None:
    """Write the saved totals.

    Parameters: state_dir - tracker state directory; state - fields to save.
    Returns: None.
    """
    print(f"state_dir={state_dir} state={state}")
    (state_dir / "vibe_admin_usage.json").write_text(json.dumps(state), encoding="utf-8")
    print(None)


def page(answer: object) -> str:
    """Wrap an API answer the way Chrome prints it.

    Parameters: answer - JSON answer.
    Returns: the HTML page.
    """
    print(f"answer={answer}")
    text = json.dumps(answer).replace("&", "&amp;").replace("<", "&lt;")
    result = f"<html><body><pre>{text}</pre></body></html>"
    print(result)
    return result


def usage(day: str, value: int) -> str:
    """Build the page for one day with tokens.

    Parameters: day - local date; value - tokens at noon.
    Returns: the HTML page.
    """
    print(f"day={day} value={value}")
    bucket = datetime.fromisoformat(f"{day}T12:00:00").astimezone().isoformat()
    group = {"usageType": "vibe", "billingGroup": "input", "value": value, "timeBucket": bucket}
    result = page({"result": {"data": {"json": {"groups": [group]}}}})
    print(result)
    return result


def run_reader(home: Path, *arguments: str, response: str = "", **settings: str) -> subprocess.CompletedProcess:
    """Run the reader with a signed-in fake Chrome.

    Parameters: home - isolated home and state directory; arguments - options;
        response - page that Chrome prints; settings - environment changes.
    Returns: the completed process.
    """
    print(f"home={home} arguments={arguments} response={response} settings={settings}")
    (home / ".local/share/agent-command-center/vibe-chrome/Default").mkdir(parents=True, exist_ok=True)
    chrome = home / "google-chrome"
    chrome.write_text(CHROME)
    chrome.chmod(0o700)
    (home / "response").write_text(response)
    env = {**os.environ, "HOME": str(home), "PATH": f"{home}:{os.environ['PATH']}",
           "ACC_VIBE_ADMIN_WORKSPACE_ID": "ws-test", "ACC_VIBE_ADMIN_USAGE": "1"}
    env.pop("PYTEST_CURRENT_TEST", None)
    env.update(settings)
    command = [tool_path("acc-vibe-usage"), "--state-dir", str(home), *arguments]
    result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
    print(result)
    return result


def calls(home: Path) -> list[str]:
    """Read the addresses that Chrome opened.

    Parameters: home - isolated home.
    Returns: one decoded command line per start.
    """
    print(f"home={home}")
    log = home / "calls"
    result = [unquote(line) for line in log.read_text().splitlines()] if log.exists() else []
    print(result)
    return result


def test_refresh_merges_days_and_waits(tmp_path):
    """Replace a partial day, keep older days and wait between reads.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    save_state(tmp_path, {"daily": {YESTERDAY: 1000, TODAY: 500}, "last_attempt_at": time.time() - 301})
    first = run_reader(tmp_path, "--refresh", response=usage(TODAY, 900))
    state = json.loads(first.stdout)
    assert first.returncode == 0 and state["daily"] == {YESTERDAY: 1000, TODAY: 900}
    assert state["fetched_day"] == TODAY and state["error"] is None and state["login_required"] is False
    assert state["updated_at"].endswith("+00:00")
    assert json.loads((tmp_path / "vibe_admin_usage.json").read_text()) == state
    second = run_reader(tmp_path, "--refresh", response=usage(TODAY, 950))
    assert json.loads(second.stdout) == state and len(calls(tmp_path)) == 1
    forced = run_reader(tmp_path, "--refresh", "--force", "--daily", response=usage(TODAY, 950))
    assert json.loads(forced.stdout) == {YESTERDAY: 1000, TODAY: 950}
    assert "--headless" in calls(tmp_path)[0] and "--dump-dom" in calls(tmp_path)[0]
    print(None)


@pytest.mark.parametrize(("age", "reads"), [(899, 0), (901, 1)])
def test_failed_read_keeps_days_and_waits_longer(tmp_path, age, reads):
    """Keep the saved days when a read fails, and wait 15 minutes before the next one.

    Parameters: tmp_path - isolated home; age - seconds since the failed read; reads - expected starts.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} age={age} reads={reads}")
    save_state(tmp_path, {"daily": {YESTERDAY: 1000}, "fetched_day": YESTERDAY, "error": "old",
                          "last_attempt_at": time.time() - age})
    done = run_reader(tmp_path, "--refresh", response="<html>Sign in</html>")
    state = json.loads(done.stdout)
    assert done.returncode == 1 and state["daily"] == {YESTERDAY: 1000}
    assert state["fetched_day"] == YESTERDAY and len(calls(tmp_path)) == reads
    assert state["login_required"] is bool(reads)
    assert state["error"] == ("login page returned instead of API JSON" if reads else "old")
    print(None)


@pytest.mark.parametrize(("days", "steps"), [("7", ["day", "week"]), ("120", ["week"])])
def test_refused_daily_step_retries_by_week(tmp_path, days, steps):
    """Ask again by week when the console refuses days, and by week at once for a long range.

    Parameters: tmp_path - isolated home; days - range; steps - expected requests.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} days={days} steps={steps}")
    refusal = page({"error": {"json": {"message": "Granularity day is not available for this period"}}})
    if len(steps) == 2:
        run_reader(tmp_path)
        (tmp_path / "response1").write_text(refusal)
    done = run_reader(tmp_path, "--refresh", f"--days-back={days}", response=usage(TODAY, 9))
    assert done.returncode == 0 and json.loads(done.stdout)["daily"] == {TODAY: 9}
    opened = calls(tmp_path)
    assert len(opened) == len(steps)
    assert all(f'"granularity":"{step}"' in line for step, line in zip(steps, opened))
    print(None)


def test_chrome_failure_and_test_guard(tmp_path):
    """Report the exit status of Chrome, and never start it inside a test run.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    (tmp_path / "status").write_text("21")
    failed = run_reader(tmp_path, "--refresh")
    state = json.loads(failed.stdout)
    assert failed.returncode == 1 and "21" in state["error"] and state["login_required"] is False
    guarded = run_reader(tmp_path, "--refresh", "--force", PYTEST_CURRENT_TEST="yes")
    assert "pytest" in json.loads(guarded.stdout)["error"] and len(calls(tmp_path)) == 1
    print(None)


def test_damaged_days_are_dropped(tmp_path):
    """Keep only dates with a positive whole number.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    save_state(tmp_path, {"daily": {"2026-11-24": 10, "bad-day": 5, "2026-11-25": -3, "2026-11-26": "x"},
                          "fetched_day": "2026-11-26", "login_required": 1})
    done = run_reader(tmp_path)
    state = json.loads(done.stdout)
    assert done.returncode == 0 and state["daily"] == {"2026-11-24": 10}
    assert state["fetched_day"] == "2026-11-26" and state["login_required"] is True
    assert json.loads(run_reader(tmp_path, "--daily").stdout) == {"2026-11-24": 10}
    assert run_reader(tmp_path, "--daily", "--refresh", ACC_VIBE_ADMIN_USAGE="no").stdout == "{}\n"
    assert calls(tmp_path) == []
    print(None)


@pytest.mark.parametrize("arguments", [["--days-back", "x"], ["--days-back"], ["--unknown"], ["extra"]])
def test_wrong_arguments_exit_2(tmp_path, arguments):
    """Reject arguments the program does not know.

    Parameters: tmp_path - isolated home; arguments - invalid command line.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} arguments={arguments}")
    done = run_reader(tmp_path, *arguments)
    assert (done.returncode, done.stdout) == (2, "") and "usage: acc-vibe-usage" in done.stderr
    print(None)


def test_cached_vibe_days_are_daily_totals_and_no_rate(tmp_path):
    """The console days count once in the graph; the rates come from the local journals.

    Parameters: tmp_path - isolated home and tracker state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    save_state(tmp_path, {"daily": {YESTERDAY: 1000, TODAY: 2500}, "fetched_day": TODAY, "login_required": False, "error": None})
    settings = {"ACC_VIBE_ADMIN_USAGE": "1", "ACC_VIBE_ADMIN_WORKSPACE_ID": "ws-test"}
    for _ in range(2):
        result = collect_usage(tmp_path, state_dir=tmp_path, **settings)
        assert result.daily == result.by_project[""] == result.by_harness["vibe"] == {YESTERDAY: 1000, TODAY: 2500}
        assert result.rates["vibe"]["tokens_per_second"] is None
        assert result.payload["vibe_admin"] == {"enabled": True, "login_required": False, "fetched_day": TODAY, "error": None}
    assert "vibe-admin://ws-test" in (tmp_path / "token_usage_sources.json").read_text(encoding="utf-8")
    result = collect_usage(tmp_path, state_dir=tmp_path, **settings | {"ACC_VIBE_ADMIN_USAGE": " No "})
    assert result.daily == {} and result.payload["vibe_admin"]["enabled"] is False
    assert "vibe-admin://" not in (tmp_path / "token_usage_sources.json").read_text(encoding="utf-8")
    print(None)
