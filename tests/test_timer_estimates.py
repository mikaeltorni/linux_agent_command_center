from datetime import datetime, timezone
import pytest
from agent_activity_age import activity_ages_for_entries
from acc_model_status_bar import format_agent_phase_label

NOW = datetime(2026, 10, 7, 12, 2, 5, tzinfo=timezone.utc)


@pytest.mark.parametrize("estimate", [None, [], {"label": 123}, {"status": [], "label": "bad"}, {"status": "complete", "label": "~9m left"}])
def test_bad_or_completed_estimate_preserves_existing_clock(estimate):
    row = {"note_id": "note", "phase": "RUNNING", "run_active": True,
        "run_started_at": "2026-10-07T12:00:00Z", "task_time_estimate": estimate}
    assert format_agent_phase_label(row, now=NOW) == "2:05"
    assert activity_ages_for_entries([row])["note"].text(NOW.timestamp()) == "2:05"
