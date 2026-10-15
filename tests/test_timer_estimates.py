from datetime import datetime, timezone
import pytest
from agent_activity_age import activity_ages_for_entries
from acc_model_status_bar import format_agent_phase_label
from kitty_outline import build_frame_age_line
from kitty_outline_helper import OutlineHelperApp

NOW = datetime(2026, 10, 7, 12, 2, 5, tzinfo=timezone.utc)

@pytest.mark.parametrize("label,visible", [("~9m left", "~9m left"), ("~9m left · recalibrating", "~9m left"), ("learning time estimates", ""), ("past estimate", "")])
def test_terminal_estimate_round_trip_and_console_label(label, visible):
    """Filter diagnostic chatter while preserving timer/estimate protocol refresh.

    Parameters: label - published numeric or legacy diagnostic label; visible - required forecast suffix.
    Returns: None.
    """
    print(f"label={label} visible={visible}")
    row = {"note_id": "note", "phase": "RUNNING", "run_active": True,
        "run_started_at": "2026-10-07T12:00:00Z",
        "task_time_estimate": {"status": "estimated", "label": label}, "worktree_behind": 3}
    suffix = f" · {visible}" if visible else ""
    banner = activity_ages_for_entries([row])["note"]
    assert banner.text(NOW.timestamp()) == f"↓3 · 2:05{suffix}"
    assert format_agent_phase_label(row, now=NOW) == f"2:05{suffix}"
    app = object.__new__(OutlineHelperApp)
    app.frames, app._ages = {}, {}
    app._handle_age(build_frame_age_line("note", banner).split())
    assert app._ages["note"].text(NOW.timestamp()) == f"↓3 · 2:05{suffix}"
    old = banner.fingerprint()
    row["task_time_estimate"] = {"status": "estimated", "label": "~4m left"}
    newer = activity_ages_for_entries([row])["note"]
    assert newer.fingerprint() != old
    app._handle_age(build_frame_age_line("note", newer).split())
    assert app._ages["note"].text(NOW.timestamp()) == "↓3 · 2:05 · ~4m left"
    app._handle_age("AGE note 1 2 3 1791374400 run".split())
    assert app._ages["note"].text(NOW.timestamp()) == "2:05"
    print(None)

@pytest.mark.parametrize("estimate", [None, [], {"label": 123}, {"status": [], "label": "bad"}, {"status": "complete", "label": "~9m left"}])
def test_bad_or_completed_estimate_preserves_existing_clock(estimate):
    row = {"note_id": "note", "phase": "RUNNING", "run_active": True,
        "run_started_at": "2026-10-07T12:00:00Z", "task_time_estimate": estimate}
    assert format_agent_phase_label(row, now=NOW) == "2:05"
    assert activity_ages_for_entries([row])["note"].text(NOW.timestamp()) == "2:05"


def test_reset_forecast_and_malformed_protocol_leave_rendered_state(monkeypatch):
    monkeypatch.setattr("agent_activity_age.time.time", lambda: NOW.timestamp())
    row = {"note_id": "note", "phase": "STOPPED", "queued_reset_at": "2026-10-07T12:03:05Z",
        "task_time_estimate": {"status": "estimated", "label": "~9m left"}}
    banner = activity_ages_for_entries([row])["note"]
    assert banner.text(NOW.timestamp()) == "-1:00 · ~9m left"
    assert format_agent_phase_label(row, now=NOW) == "-1:00 · ~9m left"
    app = object.__new__(OutlineHelperApp)
    app.frames, app._ages = {}, {}
    app._handle_age(build_frame_age_line("note", banner).split())
    assert app._ages["note"].text(NOW.timestamp()) == "-1:00 · ~9m left"
    for invalid in ("AGE note 1 2 3 1791374585 wait 0 !!!", "AGE note 1 2 3 1791374585 wait 0 /w=="):
        app._handle_age(invalid.split())
        assert app._ages["note"].text(NOW.timestamp()) == "-1:00 · ~9m left"
