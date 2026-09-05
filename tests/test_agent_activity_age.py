"""Tests for the grey last-activity age shared by instance data and terminals."""

from __future__ import annotations

from datetime import datetime, timezone

import agent_activity_age as A

NOW = 1_000_000.0


def test_compact_ladder_matches_the_notes_app_units():
    """Seconds/minutes/hours/days round exactly like the notes UI token."""
    assert A.format_duration_compact(5) == "5s"
    assert A.format_duration_compact(59) == "59s"
    assert A.format_duration_compact(60) == "1m"
    assert A.format_duration_compact(3599) == "59m"
    assert A.format_duration_compact(3600) == "1h"
    assert A.format_duration_compact(86_399) == "23h"
    assert A.format_duration_compact(86_400) == "1d"
    assert A.format_duration_compact(-5) == "0s"


def test_activity_age_text_ticks_from_an_absolute_instant():
    """The helper renders the token locally from the pushed instant."""
    since = int(NOW) - 125
    assert A.activity_age_text(since, NOW) == "2m ago"
    assert A.activity_age_text(since, NOW + 3600) == "1h ago"


def test_activity_age_text_is_empty_without_a_known_instant():
    """An unknown instant yields no token so no empty label is drawn."""
    assert A.activity_age_text(0, NOW) == ""
    assert A.activity_age_text(-1, NOW) == ""


def test_future_activity_never_renders_a_negative_age():
    """Clock skew must not paint ``-3s ago`` on a terminal."""
    assert A.activity_age_text(int(NOW) + 30, NOW) == "0s ago"


def test_parse_activity_epoch_accepts_published_and_native_values():
    """ISO snapshot text, datetimes, and epoch numbers all resolve."""
    moment = datetime(2026, 9, 5, 12, 0, tzinfo=timezone.utc)
    epoch = int(moment.timestamp())
    assert A.parse_activity_epoch(moment.isoformat()) == epoch
    assert A.parse_activity_epoch(moment.isoformat().replace("+00:00", "Z")) == epoch
    assert A.parse_activity_epoch(moment.replace(tzinfo=None)) == epoch
    assert A.parse_activity_epoch(epoch) == epoch
    assert A.parse_activity_epoch(None) == 0
    assert A.parse_activity_epoch("") == 0
    assert A.parse_activity_epoch("not-a-time") == 0


def test_activity_ages_key_rows_by_outline_id():
    """Rows map to the same outline id the rate-limit banners already use."""
    rows = [
        {"note_id": "n1", "last_activity_at": "2026-09-05T12:00:00+00:00"},
        {"tmux_name": "acc-2", "last_activity_at": "2026-09-05T11:00:00+00:00"},
        {"note_id": "n3"},
        {"note_id": "", "tmux_name": "", "last_activity_at": "2026-09-05T12:00:00+00:00"},
        "not-a-row",
    ]

    ages = A.activity_ages_for_entries(rows)

    assert set(ages) == {"n1", "acc-2"}
    assert ages["n1"].rgb == A.ACTIVITY_AGE_RGB
    now = datetime(2026, 9, 5, 12, 0, 30, tzinfo=timezone.utc).timestamp()
    assert ages["n1"].text(now) == "30s ago"


def test_age_banner_fingerprint_changes_only_with_instant_or_color():
    """An unchanged label is never re-sent down the helper pipe."""
    first = A.ActivityAgeBanner(since=123)
    same = A.ActivityAgeBanner(since=123)
    later = A.ActivityAgeBanner(since=456)

    assert first.fingerprint() == same.fingerprint()
    assert first.fingerprint() != later.fingerprint()
    assert first.fingerprint() != A.ActivityAgeBanner(since=123, rgb=(1, 2, 3)).fingerprint()


def test_file_change_instant_wins_over_terminal_activity():
    """"Last edited" means the worktree's files, not when the terminal woke up."""
    rows = [
        {
            "note_id": "n1",
            "last_activity_at": "2026-09-05T12:00:00+00:00",
            "last_change_at": "2026-09-05T09:00:00+00:00",
        }
    ]

    ages = A.activity_ages_for_entries(rows)

    now = datetime(2026, 9, 5, 12, 0, tzinfo=timezone.utc).timestamp()
    assert ages["n1"].text(now) == "3h ago"


def test_terminal_activity_is_the_fallback_without_a_readable_worktree():
    """A session whose files cannot be probed still ages by its activity."""
    rows = [
        {
            "note_id": "n1",
            "last_activity_at": "2026-09-05T11:30:00+00:00",
            "last_change_at": "",
        }
    ]

    ages = A.activity_ages_for_entries(rows)

    now = datetime(2026, 9, 5, 12, 0, tzinfo=timezone.utc).timestamp()
    assert ages["n1"].text(now) == "30m ago"
