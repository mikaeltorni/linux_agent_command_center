"""Persist and format local-calendar active agent time."""
from __future__ import annotations

import json
import math
import os
import tempfile
from datetime import date, datetime, time, timedelta
from pathlib import Path

RUNTIME_FILENAME = "daily_agent_runtime.json"
MAX_SAMPLE_GAP_SECONDS = 15
CHECKPOINT_SECONDS = 30
FULL_COLOR_SECONDS = 8 * 3600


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
    print(f"path={path} data={data}")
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
        daily = stored.get("daily")
        self.daily = daily if isinstance(daily, dict) else {}
        self.previous_at = None
        self.previous_counts = {}
        self.saved_at = None
        self.dirty = False
        print(None)

    def observe(self, at: float, active_counts: dict[str, int]) -> None:
        """Record elapsed active time and checkpoint on stops or periodically.

        Parameters: self - tracker ledger; at - sample Unix timestamp;
            active_counts - count of running agents by harness at this sample.
        Returns: None.
        """
        print(f"self={self} at={at} active_counts={active_counts}")
        previous = self.previous_at
        if self.first_observed_at is None:
            self.first_observed_at = at
            self.dirty = True
        if previous is None or at > previous:
            if previous is not None and at - previous <= MAX_SAMPLE_GAP_SECONDS and self.previous_counts:
                for day, seconds in local_day_slices(previous, at):
                    totals = self.daily.setdefault(day, {})
                    for kind, count in self.previous_counts.items():
                        totals[kind] = totals.get(kind, 0) + count * seconds
                self.dirty = True
            stopped = any(active_counts.get(kind, 0) < count for kind, count in self.previous_counts.items())
            self.previous_at = at
            self.previous_counts = dict(active_counts)
            if self.dirty and (stopped or self.saved_at is None or at - self.saved_at >= CHECKPOINT_SECONDS):
                write_activity_json(self.path, {"first_observed_at": self.first_observed_at, "daily": self.daily})
                self.saved_at = at
                self.dirty = False
        print(None)


def runtime_cell(seconds: float) -> dict:
    """Calculate the shared duration label and active-time color.

    Parameters: seconds - positive active agent-seconds for a local date.
    Returns: JSON-friendly duration, display label, color, and estimate flag.
    """
    print(f"seconds={seconds}")
    rounded = max(1, round(seconds))
    hours, remainder = divmod(rounded, 3600)
    label = f"{hours}:{remainder // 60:02d}" if rounded >= 60 else f"{rounded}s"
    fraction = min(seconds / FULL_COLOR_SECONDS, 1.0)
    low, high = (255, 190, 133), (120, 255, 103)
    color = "#" + "".join(f"{round(a + (b - a) * fraction):02x}" for a, b in zip(low, high))
    result = {"seconds": rounded, "label": label, "color": color, "estimated": False}
    print(result)
    return result


def validated_runtime_days(daily: object) -> dict[str, dict[str, float]]:
    """Normalize stored positive finite harness durations for real calendar days.

    Parameters: daily - decoded daily ledger value.
    Returns: valid dates and their positive harness durations.
    """
    print(f"daily={daily}")
    result = {}
    for day, kinds in daily.items() if isinstance(daily, dict) else ():
        try:
            parsed = date.fromisoformat(day)
        except (TypeError, ValueError):
            continue
        if day != parsed.isoformat() or not isinstance(kinds, dict):
            continue
        valid = {kind: amount for kind, amount in kinds.items()
                 if type(amount) in (int, float) and 0 < amount <= 1e12 and math.isfinite(amount)}
        if valid:
            result[day] = valid
    print(result)
    return result


def daily_runtime_cells(state_dir: Path) -> dict[str, dict]:
    """Read the ledger and format all recorded local days for both displays.

    Parameters: state_dir - tracker state directory.
    Returns: date-to-display-cell mapping.
    """
    print(f"state_dir={state_dir}")
    days = validated_runtime_days(read_runtime(state_dir).get("daily"))
    result = {day: runtime_cell(sum(kinds.values())) for day, kinds in days.items()}
    print(result)
    return result
