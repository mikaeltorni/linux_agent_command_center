"""Public ACC status checks for OpenCode v2."""

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from agent_status_publisher import build_agent_status_entries


START = datetime(2026, 12, 19, 11, 0, tzinfo=timezone.utc)
BUSY = int(START.timestamp() * 1000)


@pytest.fixture
def native(tmp_path):
    """Provide an isolated native session and its ACC launch record.
    Parameters: tmp_path - disposable data home.
    Returns: database and registered launch.
    """
    print(f"tmp_path={tmp_path}")
    directory = tmp_path / "opencode"
    directory.mkdir()
    db = sqlite3.connect(directory / "opencode.db")
    db.execute("CREATE TABLE session_v2(id TEXT PRIMARY KEY, time_busy INTEGER, time_idle INTEGER)")
    db.executemany("INSERT INTO session_v2 VALUES (?, ?, ?)", [
        ("ses_main", BUSY, None), ("ses_peer", BUSY + 3000, BUSY - 5000),
    ])
    db.commit()
    reg = {
        "kind": "opencode", "id": "test", "tmux_name": "acc-opencode-test",
        "launch_env": {"XDG_DATA_HOME": str(tmp_path)}, "runtime_session_id": "",
        "launch_command": ["opencode", "--session", "ses_main"],
    }
    print(db, reg)
    yield db, reg
    db.close()
    print(None)


def sample(reg, seconds, pane, activity):
    """Poll the public publisher as a live pane changes.
    Parameters: reg - launch row; seconds - offset from start; pane - text; activity - monitor state.
    Returns: one status entry.
    """
    print(f"reg={reg} seconds={seconds} pane={pane} activity={activity}")
    row = build_agent_status_entries(
        {"agents": {}}, [reg], now=START + timedelta(seconds=seconds),
        capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
        tmux_session_starts=lambda: {}, activity_state=activity, rate_limit_status={},
    )[0]
    print(row)
    return row


def test_native_clock_survives_redraw_restart_and_stops_at_idle(native):
    """Use exact native intervals through missing hooks, idle, resume and a peer.
    Parameters: native - isolated OpenCode database and launch.
    Returns: None.
    """
    print(f"native={native}")
    db, reg = native
    activity = {}
    for second, pane, store in [(900, "esc interrupt", activity), (950, "", activity), (970, "", {})]:
        row = sample(reg, second, pane, store)
        assert row.phase == "RUNNING", second
        assert row.run_started_at == row.task_started_at == START, second
    db.execute("UPDATE session_v2 SET time_idle=? WHERE id='ses_main'", (BUSY + 980000,))
    db.commit()
    done = sample(reg, 990, "esc interrupt", activity)
    assert done.phase == "DONE" and done.run_started_at is None
    peer = sample(dict(reg, runtime_session_id="ses_peer"), 991, "", {})
    assert peer.run_started_at == START + timedelta(seconds=3)
    db.execute("UPDATE session_v2 SET time_busy=? WHERE id='ses_main'", (BUSY + 1000000,))
    db.commit()
    assert sample(reg, 1010, "", activity).run_started_at == START + timedelta(seconds=1000)
    print(None)
