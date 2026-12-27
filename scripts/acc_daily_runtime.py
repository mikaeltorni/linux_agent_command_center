"""Persist and format local-calendar active agent time."""
from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import subprocess
import tempfile
from bisect import bisect_right
from datetime import date, datetime, time, timedelta
from pathlib import Path
import acc_native

from acc_runtime_history import collect_runtime_spans

RUNTIME_FILENAME = "daily_agent_runtime.json"
MAX_SAMPLE_GAP_SECONDS = 15
CHECKPOINT_SECONDS = 30



def git_output(repo, args, runner, timeout=1.0):
    """Run one bounded, read-only Git query.

    Parameters: repo - checkout directory; args - Git operands; runner - subprocess runner; timeout - seconds allowed.
    Returns: stripped command output, or an empty string on failure.
    """
    print(f"repo={repo} args={args} runner={runner} timeout={timeout}")
    result = ""
    try:
        completed = runner(["git", *args], cwd=str(repo), text=True, capture_output=True, check=False, timeout=timeout)
        if completed.returncode == 0:
            result = (completed.stdout or "").strip()
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    print("result=<git output>")
    return result


def github_slug(repo, runner):
    """Resolve a GitHub origin slug without network access.

    Parameters: repo - checkout path; runner - subprocess runner.
    Returns: normalized owner/repository slug, or an empty string.
    """
    print(f"repo={repo} runner={runner}")
    remote = git_output(repo, ["remote", "get-url", "origin"], runner)
    match = re.search(r"(?:github\.com[:/])([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", remote, re.IGNORECASE)
    result = f"{match.group(1)}/{match.group(2)}".casefold() if match else ""
    print("result=<repository>")
    return result


def read_runtime(state_dir: Path) -> dict:
    """Read a tracker runtime ledger with legacy and damaged files tolerated.

    Parameters: state_dir - directory containing tracker state.
    Returns: decoded ledger or an empty mapping.
    """
    print(f"state_dir={state_dir}")
    try:
        raw = json.loads((state_dir / RUNTIME_FILENAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = None
    result = raw if isinstance(raw, dict) else {}
    print(result)
    return result


def write_activity_json(path: Path, data: dict) -> None:
    """Replace a shared state document atomically with a private file.

    Parameters: path - destination path; data - serializable activity data.
    Returns: None.
    """
    print(f"path={path} data=<activity>")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=f".{path.stem}-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, separators=(",", ":"))
            stream.write("\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    print(None)


def local_day_slices(start: float, end: float):
    """Divide an epoch interval at local midnights, including DST changes.

    Parameters: start - inclusive Unix timestamp; end - exclusive Unix timestamp.
    Returns: list of local dates paired with interval seconds.
    """
    print(f"start={start} end={end}")
    result = []
    while start < end:
        day = datetime.fromtimestamp(start).date()
        midnight = datetime.combine(day + timedelta(days=1), time.min).timestamp()
        stop = min(midnight, end)
        result.append((day.isoformat(), stop - start))
        start = stop
    print(result)
    return result


def _observed_windows(ledger: dict, path: Path) -> list[tuple[float, float]]:
    """Read coverage checkpoints, with a migration for the original ledger.

    Parameters: ledger - decoded monitor state; path - ledger file location.
    Returns: ordered, non-overlapping coverage intervals.
    """
    print(f"ledger={ledger} path={path}")
    coverage = ledger.get("coverage")
    if not isinstance(coverage, list):
        first = ledger.get("first_observed_at")
        try:
            saved = path.stat().st_mtime
        except OSError:
            saved = 0
        coverage = [[first, saved]]
    candidates = [
        tuple(row) for row in coverage
        if isinstance(row, list) and len(row) == 2
        and all(type(value) in (int, float) for value in row)
        and 0 < row[0] < row[1] < 32_503_680_000
    ]
    result: list[tuple[float, float]] = []
    for start, end in sorted(candidates):
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(end, result[-1][1]))
        else:
            result.append((start, end))
    print(result)
    return result


class RuntimeLedger:
    """Accumulate independent agent-seconds from consecutive tracker samples."""

    def __init__(self, state_dir: Path) -> None:
        """Load recorded durations without bridging any tracker downtime.

        Parameters: self - ledger being constructed; state_dir - tracker state directory.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} state_dir={state_dir}")
        self.path = state_dir / RUNTIME_FILENAME
        stored = read_runtime(state_dir)
        self.first_observed_at = stored.get("first_observed_at")
        self.daily = validated_runtime_days(stored.get("daily"))
        self.daily_models = validated_runtime_models(stored.get("daily_models"))
        self.coverage = _observed_windows(stored, self.path)
        self.previous_at = None
        self.previous_counts = {}
        self.previous_models: dict[tuple[str, str, str], int] = {}
        self.saved_at = None
        self.dirty = False
        print(None)

    def observe(
        self,
        at: float,
        active_counts: dict[str, int],
        active_models: dict[tuple[str, str, str], int] | None = None,
    ) -> None:
        """Record elapsed active time and checkpoint on stops or periodically.

        Parameters: self - tracker ledger; at - sample Unix timestamp;
            active_counts - count of running agents by harness at this sample;
            active_models - optional count of running agents by (model, kind, effort).
        Returns: None.
        """
        print(f"self={self} at={at} active_counts={active_counts} active_models={active_models}")
        previous = self.previous_at
        normalized_models = dict(active_models) if active_models else {}
        if self.first_observed_at is None:
            self.first_observed_at = at
            self.dirty = True
        if previous is None or at > previous:
            if previous is not None and at - previous <= MAX_SAMPLE_GAP_SECONDS:
                if self.coverage and self.coverage[-1][1] >= previous:
                    self.coverage[-1] = (self.coverage[-1][0], max(self.coverage[-1][1], at))
                else:
                    self.coverage.append((previous, at))
                slices = local_day_slices(previous, at) if (self.previous_counts or self.previous_models) else ()
                for day, seconds in slices:
                    totals = self.daily.setdefault(day, {})
                    for kind, count in self.previous_counts.items():
                        totals[kind] = totals.get(kind, 0) + count * seconds
                    day_models = self.daily_models.setdefault(day, {})
                    for (model_name, kind, effort), count in self.previous_models.items():
                        if not model_name or count <= 0:
                            continue
                        entry = day_models.get(model_name)
                        if entry is None:
                            entry = {"seconds": 0.0, "kind": kind, "efforts": {}}
                            day_models[model_name] = entry
                        entry["seconds"] = entry.get("seconds", 0.0) + count * seconds
                        if kind and not entry.get("kind"):
                            entry["kind"] = kind
                        if effort:
                            efforts = entry.setdefault("efforts", {})
                            efforts[effort] = efforts.get(effort, 0.0) + count * seconds
                    if not day_models:
                        self.daily_models.pop(day, None)
                self.dirty = True
            stopped = any(active_counts.get(kind, 0) < count for kind, count in self.previous_counts.items()) or any(
                normalized_models.get(key, 0) < count for key, count in self.previous_models.items()
            )
            self.previous_at = at
            self.previous_counts = dict(active_counts)
            self.previous_models = normalized_models
            if self.dirty and (stopped or self.saved_at is None or at - self.saved_at >= CHECKPOINT_SECONDS):
                payload = {
                    "first_observed_at": self.first_observed_at,
                    "coverage": self.coverage,
                    "daily": self.daily,
                }
                if self.daily_models:
                    payload["daily_models"] = self.daily_models
                write_activity_json(self.path, payload)
                self.saved_at = at
                self.dirty = False
        print(None)


def _calendar_input(raw: object) -> object:
    """Map non-JSON observations to missing values before native decoding.
    Parameters: raw - untrusted calendar field or nested observation.
    Returns: JSON-compatible measurement data.
    """
    print("raw=<calendar>")
    if isinstance(raw, dict):
        result = {key: _calendar_input(value) for key, value in raw.items() if isinstance(key, str)}
    elif type(raw) in (str, int, bool) or (type(raw) is float and math.isfinite(raw)):
        result = raw
    else:
        result = None
    print("result=<observation>")
    return result


def runtime_cell(seconds: float, *, estimated: bool = False) -> dict:
    """Calculate the shared duration label and active-time color.

    Parameters: seconds - positive active agent-seconds for a local date;
        estimated - whether any of that total came from token counts.
    Returns: JSON-friendly duration, color, estimate flag, and elapsed label
        in seconds, minutes:seconds, or total hours and minutes.
    """
    print(f"seconds={seconds} estimated={estimated}")
    result = acc_native.call(None, "daily_runtime", action="cell", seconds=seconds, estimated=estimated)
    print(result)
    return result


def validated_runtime_days(daily: object) -> dict[str, dict[str, float]]:
    """Normalize stored positive finite harness durations for real calendar days.

    Parameters: daily - decoded daily ledger value.
    Returns: valid dates and their positive harness durations.
    """
    print("daily=<observations>")
    result = acc_native.call(None, "daily_runtime", action="days", raw=_calendar_input(daily))
    print("result=<observations>")
    return result


def validated_runtime_models(daily_models: object) -> dict[str, dict[str, dict]]:
    """Normalize stored positive finite per-model durations for real calendar days.

    Parameters: daily_models - decoded daily_models ledger value.
    Returns: valid dates mapped to model entries with seconds, kind, and efforts.
    """
    print("daily_models=<observations>")
    result = acc_native.call(None, "daily_runtime", action="models", raw=_calendar_input(daily_models))
    print("result=<observations>")
    return result


def _token_day_counts(raw: object) -> dict[str, int]:
    """Accept positive integer token totals only on ISO local calendar days.

    Parameters: raw - decoded token day map from ACC.
    Returns: validated token totals.
    """
    print("raw=<observations>")
    result = acc_native.call(None, "daily_runtime", action="tokens", raw=_calendar_input(raw))
    print("result=<observations>")
    return result


def _measured_days(state_dir: Path, history_home: Path | None) -> dict[str, dict[str, float]]:
    """Fill gaps in sampled coverage from retained native sessions.
    Parameters: state_dir - tracker state, history_home - optional native history root.
    Returns: measured day durations by harness before any token estimates.
    """
    print(f"state_dir={state_dir} history_home={history_home}")
    ledger = read_runtime(state_dir)
    days = validated_runtime_days(ledger.get("daily"))
    coverage = _observed_windows(ledger, state_dir / RUNTIME_FILENAME)
    coverage_ends = [end for _, end in coverage]
    now = datetime.now().timestamp()
    try:
        for kind, (_, start, end) in collect_runtime_spans(history_home, state_dir):
            end = min(end, now)
            cursor = start
            # Skip covered prefixes quickly. A retained turn can straddle a
            # tracker restart, so preserve only the spans outside its samples.
            index = bisect_right(coverage_ends, cursor)
            while cursor < end:
                covered_start, covered_end = coverage[index] if index < len(coverage) else (end, end)
                uncovered_end = min(end, covered_start)
                if cursor < uncovered_end:
                    day = datetime.fromtimestamp(cursor).date()
                    slices = ((day.isoformat(), uncovered_end - cursor),) if day == datetime.fromtimestamp(uncovered_end).date() else local_day_slices(cursor, uncovered_end)
                    for day_key, elapsed in slices:
                        measured = days.setdefault(day_key, {})
                        measured[kind] = measured.get(kind, 0) + elapsed
                cursor = covered_end
                index += 1
    except (OSError, ValueError, TypeError, sqlite3.Error) as exc:
        print(f"runtime history unavailable: {exc}")

    print("result=<measured days>")
    return days


def daily_runtime_cells(
    state_dir: Path, *, tokens: dict | None = None, tokens_by_harness: dict | None = None,
    history_home: Path | None = None,
) -> tuple[dict[str, dict], dict[str, dict[str, dict]]]:
    """Combine sampled activity, native measurements and gray token estimates.

    Parameters: state_dir - tracker state directory; tokens - workspace
        processed tokens by day; tokens_by_harness - processed tokens by
        harness and day; history_home - optional isolated native log root.
    Returns: display cells by day, and by day and harness.
    """
    print(f"state_dir={state_dir} tokens=<usage> tokens_by_harness=<usage> history_home={history_home}")
    totals, by_harness = acc_native.call(
        None, "daily_runtime", action="cells", measured=_measured_days(state_dir, history_home),
        tokens=_calendar_input(tokens), harnesses=_calendar_input(tokens_by_harness),
        today=date.today().isoformat())
    print("result=<calendar>")
    return totals, by_harness
