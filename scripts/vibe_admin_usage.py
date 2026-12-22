#!/usr/bin/env python3
"""Read Mistral workspace Vibe token totals using ACC's dedicated Chrome profile.

Run acc vibe-login to authenticate. Background scrapes reuse the same profile
and merge partial days into vibe_admin_usage.json for acc_token_usage.
"""

from __future__ import annotations

import fcntl
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse
from contextlib import contextmanager, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Sequence


STATE_FILENAME = "vibe_admin_usage.json"
ADMIN_ORIGIN = "https://admin.mistral.ai"
TIMESERIES_PROC = "usage.costTimeseries"
DEFAULT_WORKSPACE_ID = "6b685734-9baf-462e-b0d0-4136b5dc5c63"
VIBE_SOURCE_PREFIX = "vibe-admin://"
# API-key logins are billed as "vibe"; subscription (OIDC) logins as "usage".
VIBE_USAGE_TYPES = frozenset({"vibe", "usage"})
TOKEN_BILLING_GROUPS = frozenset({"input", "output", "cached"})
HISTORY_DAYS = 120
REFRESH_INTERVAL_SECONDS = 300.0
FAILURE_RETRY_SECONDS = 900.0
SCRAPE_TIMEOUT_SECONDS = 45.0
CHROME_CANDIDATES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
CHROME_PROFILE = Path(".local/share/agent-command-center/vibe-chrome")


def workspace_id() -> str:
    """Return the configured Mistral admin workspace id.
    Parameters: none.
    Returns: ``ACC_VIBE_ADMIN_WORKSPACE_ID`` when set, else the default workspace id.
    """
    print("parameters=none")
    result = os.environ.get("ACC_VIBE_ADMIN_WORKSPACE_ID", DEFAULT_WORKSPACE_ID).strip()
    print(result)
    return result


def scraping_enabled() -> bool:
    """Return whether the Vibe admin scrape is turned on.
    Parameters: none.
    Returns: False when ``ACC_VIBE_ADMIN_USAGE`` is 0/false/no or the workspace id is empty.
    """
    print("parameters=none")
    flag = os.environ.get("ACC_VIBE_ADMIN_USAGE", "1").strip().lower()
    result = workspace_id() != "" and flag not in {"0", "false", "no"}
    print(result)
    return result


def _local_today(now: float) -> str:
    """Return the local calendar day for a Unix epoch timestamp.
    Parameters: now - Unix epoch seconds.
    Returns: ISO date string in the local timezone.
    """
    print(f"now={now}")
    result = datetime.fromtimestamp(now).date().isoformat()
    print(result)
    return result


def day_bounds_utc(day: str, *, days: int = 1) -> tuple[str, str]:
    """Return UTC ISO bounds ``[start, end)`` covering ``days`` local days from ``day``.
    Parameters: day - ISO local calendar day; days - number of local days to cover.
    Returns: ``(start_utc, end_utc)`` ISO strings with a ``Z`` suffix.
    """
    print(f"day={day} days={days}")
    start_local = datetime.fromisoformat(f"{day}T00:00:00").astimezone()
    end_local = start_local + timedelta(days=max(1, days))
    result = (
        start_local.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        end_local.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
    )
    print(result)
    return result


def build_timeseries_url(workspace: str, start_utc: str, end_utc: str, granularity: str = "day") -> str:
    """Build the admin tRPC GET URL for the usage cost timeseries.
    Parameters: workspace - workspace id; start_utc - range start ISO UTC; end_utc - range end ISO UTC; granularity - timeseries granularity.
    Returns: the full ``usage.costTimeseries`` request URL with encoded input.
    """
    print(f"workspace={workspace} start_utc={start_utc} end_utc={end_utc} granularity={granularity}")
    payload = {
        "json": {
            "start": start_utc,
            "end": end_utc,
            "workspaceIds": [workspace],
            "untracked": False,
            "granularity": granularity,
        },
        "meta": {"values": {"start": ["Date"], "end": ["Date"]}},
    }
    result = f"{ADMIN_ORIGIN}/api/local-trpc/{TIMESERIES_PROC}?input=" + urllib.parse.quote(
        json.dumps(payload, separators=(",", ":"))
    )
    print(result)
    return result


def parse_bucket_day(bucket: object) -> str | None:
    """Convert a timeseries ``timeBucket`` ISO string to a local calendar day.
    Parameters: bucket - raw ``timeBucket`` value from a usage group.
    Returns: ISO local date, or None when the bucket is not a valid timestamp.
    """
    print(f"bucket={bucket}")
    result: str | None = None
    if isinstance(bucket, str):
        try:
            instant = datetime.fromisoformat(bucket.replace("Z", "+00:00"))
        except ValueError:
            instant = None
        if instant is not None:
            if instant.tzinfo is None:
                instant = instant.replace(tzinfo=timezone.utc)
            result = instant.astimezone().date().isoformat()
    print(result)
    return result


def sum_vibe_daily(groups: object) -> dict[str, int]:
    """Sum Vibe token groups into local calendar days.
    Parameters: groups - raw ``groups`` list from the timeseries payload.
    Returns: mapping of local ISO day to summed input+output+cached Vibe tokens.
    """
    print(f"groups={object.__repr__(groups)[:200]}")
    totals: dict[str, int] = {}
    if isinstance(groups, list):
        for group in groups:
            if not isinstance(group, dict):
                continue
            if group.get("usageType") not in VIBE_USAGE_TYPES:
                continue
            if group.get("billingGroup") not in TOKEN_BILLING_GROUPS:
                continue
            value = group.get("value")
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                continue
            day = parse_bucket_day(group.get("timeBucket"))
            if day is None:
                continue
            totals[day] = totals.get(day, 0) + value
    print(totals)
    return totals


def extract_pre_json(dom_text: object) -> str | None:
    """Extract the JSON document headless Chrome wraps API responses in.
    Parameters: dom_text - raw ``--dump-dom`` stdout.
    Returns: the unescaped ``<pre>`` contents, or None when absent.
    """
    print(f"dom_text={object.__repr__(dom_text)[:200]}")
    result: str | None = None
    if isinstance(dom_text, str):
        match = re.search(r"<pre>(.*?)</pre>", dom_text, re.DOTALL)
        if match:
            result = html.unescape(match.group(1))
    print(None if result is None else result[:200])
    return result


def classify_response(dom_text: object) -> dict[str, Any]:
    """Classify one scraped response into a fetch result dict.
    Parameters: dom_text - raw ``--dump-dom`` stdout from the API request.
    Returns: ``{"ok": True, "daily": {day: tokens}}`` on success, else ``{"ok": False, "error": msg, "login_required": bool}``.
    """
    print(f"dom_text={object.__repr__(dom_text)[:200]}")
    pre = extract_pre_json(dom_text)
    result: dict[str, Any]
    if pre is None:
        if isinstance(dom_text, str) and "<html" in dom_text.lower():
            result = {"ok": False, "error": "login page returned instead of API JSON", "login_required": True}
        else:
            result = {"ok": False, "error": "empty or non-JSON response", "login_required": False}
    else:
        try:
            raw = json.loads(pre)
        except ValueError:
            raw = None
        if isinstance(raw, dict) and isinstance(raw.get("result"), dict):
            data = raw["result"].get("data")
            payload = data.get("json") if isinstance(data, dict) else None
            groups = payload.get("groups") if isinstance(payload, dict) else None
            if isinstance(groups, list):
                result = {"ok": True, "daily": sum_vibe_daily(groups)}
            else:
                result = {"ok": False, "error": "missing usage groups", "login_required": False}
        elif isinstance(raw, dict) and isinstance(raw.get("error"), dict):
            error_json = raw["error"].get("json")
            message = "api error"
            if isinstance(error_json, dict) and error_json.get("message"):
                message = str(error_json["message"])
            login = any(word in message.lower() for word in ("login", "auth", "session", "unauthorized", "401", "forbidden"))
            result = {"ok": False, "error": message, "login_required": login}
        else:
            result = {"ok": False, "error": "unexpected API response", "login_required": False}
    print(result)
    return result


def _chrome_binary() -> str | None:
    """Return the first available Chrome/Chromium binary path.
    Parameters: none.
    Returns: binary path or None.
    """
    print("parameters=none")
    result = None
    for candidate in CHROME_CANDIDATES:
        found = shutil.which(candidate)
        if found:
            result = found
            break
    print(result)
    return result


def require_browser(chrome: str | None, profile: Path, login: bool) -> str:
    """Check that the requested browser and profile are available.
    Parameters: chrome - executable override; profile - user data directory; login - allow first use.
    Returns: browser executable.
    """
    print(f"chrome={chrome} profile={profile} login={login}")
    binary = chrome or _chrome_binary()
    if not binary:
        raise OSError("Install Google Chrome or Chromium to read Vibe usage")
    if not login and not (profile / "Default").is_dir():
        raise FileNotFoundError("Run acc vibe-login to connect Mistral")
    print(binary)
    return binary


@contextmanager
def browser_session(chrome=None, profile_source=None, *, login=False):
    """Reserve the dedicated profile for one interactive login or headless read.
    Parameters: chrome - executable override; profile_source - profile override; login - interactive mode.
    Returns: context yielding shared browser arguments.
    """
    print(f"chrome={chrome} profile_source={profile_source} login={login}")
    profile = profile_source or Path.home() / CHROME_PROFILE
    binary = require_browser(chrome, profile, login)
    if login:
        profile.mkdir(mode=0o700, parents=True, exist_ok=True)
        profile.chmod(0o700)
    with (profile / ".acc-lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise BlockingIOError("Vibe Chrome is busy. Retry after the login or refresh finishes.") from error
        args = [binary, f"--user-data-dir={profile}", "--no-first-run",
                "--no-default-browser-check", "--disable-background-mode"]
        print(args)
        yield args
    print(None)


def login_and_refresh(state_dir: Path) -> int:
    """Wait for sign-in and verify the saved profile through the normal usage API.
    Parameters: state_dir - ACC state directory.
    Returns: zero after a successful refresh, one on failure.
    """
    print(f"state_dir={state_dir}")
    result = 1
    try:
        if scraping_enabled():
            with browser_session(login=True) as browser:
                workspace = urllib.parse.quote(workspace_id(), safe="")
                url = f"{ADMIN_ORIGIN}/organization/workspaces/{workspace}/usage?view=costs"
                print("Sign in to Mistral, wait for workspace usage to load, then close the Vibe Chrome window.", flush=True)
                subprocess.run([*browser, "--new-window", url], check=True)
            # Keep verbose scraper diagnostics out of the sign-in instructions.
            with open(os.devnull, "w") as sink, redirect_stdout(sink):
                state = refresh_state(state_dir, force=True)
            if state["login_required"]:
                print("Sign-in was not confirmed. Run acc vibe-login again.")
            if state["error"]:
                print(f"Vibe refresh failed: {state['error']}")
            else:
                today = state["fetched_day"]
                print(f"Vibe usage refreshed. Tokens reported today: {state['daily'].get(today, 0):,}")
                result = 0
        else:
            print("Enable ACC_VIBE_ADMIN_USAGE and set a Mistral workspace before signing in.")
    except (OSError, subprocess.SubprocessError) as error:
        print(f"Vibe login failed: {error}")
    print(result)
    return result


def pick_granularity(days_back: int) -> str:
    """Choose a timeseries granularity the API accepts for the range length.
    Parameters: days_back - local days of history requested.
    Returns: ``day`` for short ranges, ``week`` for longer ones.
    """
    print(f"days_back={days_back}")
    result = "day" if days_back <= 31 else "week"
    print(result)
    return result


def fetch_daily_tokens(
    *,
    workspace: str,
    days_back: int = HISTORY_DAYS,
    now: float | None = None,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    chrome: str | None = None,
    profile_source: Path | None = None,
    timeout: float = SCRAPE_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Scrape the admin usage API for the last ``days_back`` local days.
    Parameters: workspace - workspace id; days_back - local days of history; now - epoch seconds reference; runner - subprocess runner; chrome - browser binary override; profile_source - Chrome profile override; timeout - scrape timeout seconds.
    Returns: a classify_response result dict with ``ok``/``daily``/``error``/``login_required``.
    """
    print(f"workspace={workspace} days_back={days_back} now={now} runner={runner} chrome={chrome} profile_source={profile_source} timeout={timeout}")
    if os.environ.get("PYTEST_CURRENT_TEST"):
        result = {"ok": False, "error": "scraping disabled under pytest", "login_required": False}
        print(result)
        return result
    reference = time.time() if now is None else now
    today = _local_today(reference)
    start_day = (datetime.fromisoformat(today) - timedelta(days=max(1, days_back))).date().isoformat()
    start_utc, _ = day_bounds_utc(start_day)
    _, end_utc = day_bounds_utc(today, days=2)
    # The API rejects some granularities for long ranges; buckets come back
    # hourly either way, so retry once with a coarser granularity on that error.
    granularities = [pick_granularity(days_back)]
    if granularities[0] == "day":
        granularities.append("week")
    result: dict[str, Any] = {"ok": False, "error": "not attempted", "login_required": False}
    try:
        with browser_session(chrome, profile_source) as browser:
            for granularity in granularities:
                url = build_timeseries_url(workspace, start_utc, end_utc, granularity)
                completed = runner(
                    [*browser, "--headless=new", "--disable-gpu", "--dump-dom", url],
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
                if completed.returncode != 0:
                    result = {"ok": False, "error": f"chrome exited {completed.returncode}", "login_required": False}
                    print(result)
                    return result
                result = classify_response(completed.stdout)
                if result["ok"] or "granularity" not in str(result.get("error", "")).lower():
                    break
    except BlockingIOError as error:
        result = {"ok": False, "error": str(error), "busy": True}
    except FileNotFoundError as error:
        result = {"ok": False, "error": str(error), "login_required": True}
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        result = {"ok": False, "error": f"scrape failed: {error}", "login_required": False}
    print(result)
    return result


def state_path(state_dir: Path) -> Path:
    """Return the cached Vibe admin state document path.
    Parameters: state_dir - ACC tracker state directory.
    Returns: path of ``vibe_admin_usage.json`` inside it.
    """
    print(f"state_dir={state_dir}")
    result = Path(state_dir) / STATE_FILENAME
    print(result)
    return result


def _valid_daily(raw: object) -> dict[str, int]:
    """Keep only positive integer token amounts keyed by ISO day.
    Parameters: raw - raw ``daily`` value from the state document.
    Returns: cleaned ``{day: tokens}`` mapping.
    """
    print(f"raw={object.__repr__(raw)[:200]}")
    result: dict[str, int] = {}
    if isinstance(raw, dict):
        for day, amount in raw.items():
            if (
                isinstance(day, str)
                and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day)
                and isinstance(amount, int)
                and not isinstance(amount, bool)
                and amount > 0
            ):
                result[day] = amount
    print(result)
    return result


def load_state(state_dir: Path) -> dict[str, Any]:
    """Load and validate the cached Vibe admin state document.
    Parameters: state_dir - ACC tracker state directory.
    Returns: state dict with ``daily``, ``fetched_day``, ``updated_at``, ``last_attempt_at``, ``login_required``, ``error``.
    """
    print(f"state_dir={state_dir}")
    path = state_path(state_dir)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raw = {}
    except (OSError, ValueError) as error:
        print(f"Cannot load Vibe admin usage state {path}: {error}")
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    result = {
        "daily": _valid_daily(raw.get("daily")),
        "fetched_day": raw.get("fetched_day") if isinstance(raw.get("fetched_day"), str) else None,
        "updated_at": raw.get("updated_at") if isinstance(raw.get("updated_at"), str) else None,
        "last_attempt_at": raw.get("last_attempt_at") if isinstance(raw.get("last_attempt_at"), (int, float)) and not isinstance(raw.get("last_attempt_at"), bool) else None,  # noqa: E501
        "login_required": bool(raw.get("login_required")),
        "error": raw.get("error") if isinstance(raw.get("error"), str) else None,
    }
    print(result)
    return result


def save_state(state_dir: Path, state: dict[str, Any]) -> None:
    """Atomically write the Vibe admin state document with user-only permissions.
    Parameters: state_dir - ACC tracker state directory; state - state dict to persist.
    Returns: None.
    """
    print(f"state_dir={state_dir} state={state}")
    path = state_path(state_dir)
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(prefix=".vibe-admin-", dir=path.parent)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(state, output, separators=(",", ":"))
            os.replace(name, path)
            os.chmod(path, 0o600)
        finally:
            if os.path.exists(name):
                os.unlink(name)
    except OSError as error:
        print(f"Cannot save Vibe admin usage state {path}: {error}")
        raise
    print(None)
    return None


def daily_map(state: dict[str, Any]) -> dict[str, int]:
    """Return the validated daily Vibe token map from a state dict.
    Parameters: state - state dict from load_state/refresh_state.
    Returns: ``{local ISO day: tokens}`` mapping.
    """
    print(f"state={state}")
    result = _valid_daily(state.get("daily")) if isinstance(state, dict) else {}
    print(result)
    return result


def needs_login(state: dict[str, Any]) -> bool:
    """Return whether the cached state says the admin session must log in again.
    Parameters: state - state dict from load_state/refresh_state.
    Returns: True when ``login_required`` is set.
    """
    print(f"state={state}")
    result = bool(state.get("login_required")) if isinstance(state, dict) else False
    print(result)
    return result


def refresh_state(
    state_dir: Path,
    *,
    now: float | None = None,
    force: bool = False,
    fetcher: Callable[..., dict[str, Any]] | None = None,
    days_back: int = HISTORY_DAYS,
) -> dict[str, Any]:
    """Refresh the cached daily Vibe tokens, retrying failed scans after 15 minutes.
    Parameters: state_dir - ACC tracker state directory; now - epoch seconds reference; force - bypass the refresh interval; fetcher - scrape callable override (defaults to fetch_daily_tokens); days_back - local days of history per scrape.
    Returns: the updated state dict.
    """
    print(f"state_dir={state_dir} now={now} force={force} fetcher={fetcher} days_back={days_back}")
    reference = time.time() if now is None else now
    today = _local_today(reference)
    state = load_state(state_dir)
    last_attempt = state.get("last_attempt_at")
    interval = FAILURE_RETRY_SECONDS if state["error"] else REFRESH_INTERVAL_SECONDS
    if not force and last_attempt is not None and 0 <= reference - last_attempt < interval:
        print(state)
        return state
    scrape = fetcher or fetch_daily_tokens
    result = scrape(workspace=workspace_id(), days_back=days_back, now=reference)
    # A simultaneous sign-in owns the next cache write.
    if isinstance(result, dict) and result.get("busy"):
        pending = {**state, "error": result["error"]}
        print(pending)
        return pending
    state["last_attempt_at"] = reference
    if isinstance(result, dict) and result.get("ok"):
        merged = dict(state["daily"])
        for day, amount in _valid_daily(result.get("daily")).items():
            merged[day] = amount
        state["daily"] = merged
        state["fetched_day"] = today
        state["updated_at"] = datetime.now(timezone.utc).isoformat()
        state["login_required"] = False
        state["error"] = None
    else:
        state["error"] = str((result or {}).get("error") or "scrape failed") if isinstance(result, dict) else "scrape failed"
        state["login_required"] = bool(result.get("login_required")) if isinstance(result, dict) else False
        if state["login_required"]:
            print("Vibe needs a Mistral login. Run acc vibe-login.")
    save_state(state_dir, state)
    print(state)
    return state


def main(argv: Sequence[str] | None = None) -> int:
    """Refresh or print the cached Vibe admin daily token state.
    Parameters: argv - CLI arguments (--refresh, --force, --state-dir, --days-back).
    Returns: process exit code (0 on success, 1 on scrape error).
    """
    print(f"argv={argv}")
    import argparse

    parser = argparse.ArgumentParser(description="Scrape Vibe tokens from the Mistral admin usage page")
    parser.add_argument("--refresh", action="store_true", help="run the scrape now (every 5 minutes, 15 after failure, unless --force)")
    parser.add_argument("--force", action="store_true", help="bypass the refresh interval")
    parser.add_argument("--state-dir", default=os.environ.get("ACC_TRACKER_STATE_DIR") or str(Path.home() / ".local/state/codex-agent-tracker"))
    parser.add_argument("--days-back", type=int, default=HISTORY_DAYS)
    args = parser.parse_args(argv)
    state_dir = Path(args.state_dir)
    if args.refresh:
        state = refresh_state(state_dir, force=args.force, days_back=args.days_back)
    else:
        state = load_state(state_dir)
    print(json.dumps(state, indent=2, sort_keys=True))
    result = 0 if not state.get("error") else 1
    print(result)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
