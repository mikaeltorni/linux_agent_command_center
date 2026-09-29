"""Tests for the grey last-activity age shared by instance data and terminals."""

from __future__ import annotations

from datetime import datetime, timezone

import agent_activity_age as A

NOW = 1_000_000.0


def test_queued_reset_replaces_top_right_age_without_note(monkeypatch):
    """ACC's deadline drives the terminal's negative yellow-green countdown."""
    monkeypatch.setattr(A.time, "time", lambda: NOW)
    banners = A.activity_ages_for_entries([{
        "kind": "codex", "tmux_name": "acc-codex-queued", "note_id": "",
        "queued_reset_at": _iso(int(NOW) + 82),
        "last_activity_at": _iso(int(NOW) - 600),
    }])
    banner = banners["acc-codex-queued"]
    assert banner.rgb == A.QUEUED_RESET_RGB
    assert banner.waiting_reset
    assert banner.text(NOW) == "-1:22"
    assert banner.text(NOW + 2) == "-1:20"


def _iso(epoch: int) -> str:
    """Render an epoch second as the ISO text published in a snapshot row."""
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()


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


def test_a_live_run_shows_a_ticking_run_timer_not_a_checkout_age():
    """Regression: new terminals read "2d ago" — the age of the checkout."""
    now = 1_700_000_000
    rows = [
        {
            "note_id": "note-live",
            "run_active": True,
            "run_started_at": _iso(now - 754),
            # Two days of untouched files must not win over the live run.
            "last_change_at": _iso(now - 2 * 86_400),
        }
    ]

    ages = A.activity_ages_for_entries(rows)

    assert ages["note-live"].text(now) == "12:34"
    assert ages["note-live"].rgb == A.RUN_TIMER_RGB
    assert ages["note-live"].running is True


def test_a_goal_driven_run_paints_its_timer_the_notes_app_purple():
    """Pursuing a /goal recolors the timer, exactly as the notes menu does."""
    now = 1_700_000_000
    rows = [
        {
            "note_id": "note-goal",
            "run_active": True,
            "run_started_at": _iso(now - 754),
            "goal_active": True,
        }
    ]

    ages = A.activity_ages_for_entries(rows)

    assert ages["note-goal"].text(now) == "12:34"
    assert ages["note-goal"].rgb == A.GOAL_TIMER_RGB
    assert A.GOAL_TIMER_RGB == (0xA8, 0x55, 0xF7)


def test_arming_a_goal_mid_run_changes_the_render_identity():
    """The purple must actually reach the screen, not be skipped as unchanged."""
    plain = A.ActivityAgeBanner.for_run(1_700_000_000)
    goal = A.ActivityAgeBanner.for_run(1_700_000_000, goal=True)

    assert plain.rgb == A.RUN_TIMER_RGB
    assert plain.fingerprint() != goal.fingerprint()


def test_a_finished_goal_run_keeps_the_grey_age_not_the_purple():
    """The purple belongs to the running timer, never to the idle age token."""
    now = 1_700_000_000
    rows = [
        {
            "note_id": "note-goal-done",
            "run_active": False,
            "goal_active": True,
            "last_change_at": _iso(now - 300),
        }
    ]

    ages = A.activity_ages_for_entries(rows)

    assert ages["note-goal-done"].text(now) == "5m ago"
    assert ages["note-goal-done"].rgb == A.ACTIVITY_AGE_RGB


def test_a_finished_run_keeps_the_grey_file_change_age():
    """Once the run ends the label answers "when was this last edited"."""
    now = 1_700_000_000
    rows = [
        {
            "note_id": "note-done",
            "run_active": False,
            # A long-lived session: the file change is the newer instant.
            "run_started_at": _iso(now - 3 * 86_400),
            "last_change_at": _iso(now - 2 * 86_400),
        }
    ]

    ages = A.activity_ages_for_entries(rows)

    assert ages["note-done"].text(now) == "2d ago"
    assert ages["note-done"].rgb == A.ACTIVITY_AGE_RGB
    assert ages["note-done"].running is False


def test_an_active_run_without_a_published_start_falls_back_to_the_age():
    """A missing start must not blank the label or fake a 0:00 timer."""
    now = 1_700_000_000
    rows = [
        {
            "note_id": "note-live",
            "run_active": True,
            "run_started_at": "",
            "last_change_at": _iso(now - 300),
        }
    ]

    ages = A.activity_ages_for_entries(rows)

    assert ages["note-live"].text(now) == "5m ago"
    assert ages["note-live"].running is False


def test_the_run_timer_ladder_matches_the_notes_app():
    """Terminal and note must never disagree on one run's elapsed text."""
    assert A.format_run_timer(0) == "0:00"
    assert A.format_run_timer(7) == "0:07"
    assert A.format_run_timer(754) == "12:34"
    assert A.format_run_timer(7509) == "2:05:09"
    assert A.format_run_timer(-5) == "0:00"


def test_an_unknown_run_start_renders_no_timer():
    """No start means no token at all, never a timer counting from the epoch."""
    assert A.run_timer_text(0) == ""
    assert A.run_timer_text(-1) == ""


def test_switching_out_of_a_run_changes_the_render_identity():
    """A run ending swaps timer for age at the same instant; that must redraw."""
    running = A.ActivityAgeBanner.for_run(1_700_000_000)
    aged = A.ActivityAgeBanner(since=1_700_000_000)

    assert running.fingerprint() != aged.fingerprint()


def test_an_idle_new_terminal_is_never_older_than_its_own_run():
    """Regression: a fresh idle terminal inherited the checkout's "3d ago"."""
    now = 1_700_000_000
    rows = [
        {
            "note_id": "note-fresh",
            "run_active": False,
            "run_started_at": _iso(now - 660),
            "last_change_at": _iso(now - 3 * 86_400),
        }
    ]

    ages = A.activity_ages_for_entries(rows)

    assert ages["note-fresh"].text(now) == "11m ago"
    assert ages["note-fresh"].running is False


def test_a_restored_terminal_reports_when_its_agent_last_worked():
    """Regression: after a reboot the label read the restore, not the work.

    The tracker's agent record dies with the machine, so every restored
    terminal published a minutes-old ``run_started_at`` and the clamp reset the
    label to "11m ago". A published ``last_worked_at`` is the durable answer and
    wins even though it predates this session's start.
    """
    now = 1_700_000_000
    rows = [
        {
            "note_id": "note-restored",
            "run_active": False,
            "run_started_at": _iso(now - 660),
            "last_worked_at": _iso(now - 2 * 86_400),
            "last_change_at": _iso(now - 2 * 86_400),
        }
    ]

    ages = A.activity_ages_for_entries(rows)

    assert ages["note-restored"].text(now) == "2d ago"
    assert ages["note-restored"].running is False


def test_work_newer_than_the_checkout_wins():
    """An agent that just worked ages from the work, not the last commit."""
    now = 1_700_000_000
    rows = [
        {
            "note_id": "note-worked",
            "run_active": False,
            "last_worked_at": _iso(now - 300),
            "last_change_at": _iso(now - 8 * 3600),
        }
    ]

    ages = A.activity_ages_for_entries(rows)

    assert ages["note-worked"].text(now) == "5m ago"


def test_a_real_edit_still_ages_from_the_file_change():
    """Clamping must not freeze the age of a long-lived session's own edits."""
    now = 1_700_000_000
    rows = [
        {
            "note_id": "note-old",
            "run_active": False,
            "run_started_at": _iso(now - 3 * 86_400),
            "last_change_at": _iso(now - 300),
        }
    ]

    ages = A.activity_ages_for_entries(rows)

    assert ages["note-old"].text(now) == "5m ago"


def test_a_dead_session_without_a_start_keeps_its_file_age():
    """Rows with no run start are unaffected by the clamp."""
    now = 1_700_000_000
    rows = [{"note_id": "note-dead", "last_change_at": _iso(now - 3 * 86_400)}]

    ages = A.activity_ages_for_entries(rows)

    assert ages["note-dead"].text(now) == "3d ago"


def test_a_restored_idle_window_never_ages_past_its_own_session():
    """Regression: reopened windows read "3am" from the checkout they sit in.

    A window restored after a reboot is idle, so it has no run start to clamp
    against and no work record yet. Before the session-start floor, the
    overnight file-change instant became its published age.
    """
    now = 1_700_000_000
    rows = [
        {
            "note_id": "note-restored",
            "run_active": False,
            "run_started_at": "",
            "last_worked_at": "",
            "last_change_at": _iso(now - 15 * 3600),
            "session_started_at": _iso(now - 240),
        }
    ]

    ages = A.activity_ages_for_entries(rows)

    assert ages["note-restored"].text(now) == "4m ago"


def test_work_seen_after_a_restore_still_outranks_the_session_start():
    """The floor must not hide a real work instant that predates the restore."""
    now = 1_700_000_000
    rows = [
        {
            "note_id": "note-worked-before-reboot",
            "run_active": False,
            "last_worked_at": _iso(now - 2 * 86_400),
            "session_started_at": _iso(now - 240),
        }
    ]

    ages = A.activity_ages_for_entries(rows)

    assert ages["note-worked-before-reboot"].text(now) == "2d ago"


def test_a_fresh_edit_still_wins_over_the_session_start():
    """The floor raises a stale age; it must never lower a newer one."""
    now = 1_700_000_000
    rows = [
        {
            "note_id": "note-edited",
            "run_active": False,
            "last_worked_at": "",
            "last_change_at": _iso(now - 30),
            "session_started_at": _iso(now - 3 * 3600),
        }
    ]

    ages = A.activity_ages_for_entries(rows)

    assert ages["note-edited"].text(now) == "30s ago"


def test_a_session_less_duplicate_never_hides_a_live_run():
    """Regression: a note's registry row clobbered its running terminal."""
    now = 1_700_000_000
    rows = [
        {
            "note_id": "note-dup",
            "tmux_name": "acc-codex-1",
            "run_active": True,
            "run_started_at": _iso(now - 90),
        },
        {"note_id": "note-dup", "last_change_at": _iso(now - 3 * 86_400)},
    ]

    ages = A.activity_ages_for_entries(rows)

    assert ages["note-dup"].running is True
    assert ages["note-dup"].text(now) == "1:30"


def test_the_session_bound_duplicate_wins_when_neither_runs():
    """A tmux-bound row beats a session-less row of the same note."""
    now = 1_700_000_000
    rows = [
        {"note_id": "note-dup", "last_change_at": _iso(now - 3 * 86_400)},
        {
            "note_id": "note-dup",
            "tmux_name": "acc-codex-1",
            "run_started_at": _iso(now - 600),
            "last_change_at": _iso(now - 3 * 86_400),
        },
    ]

    ages = A.activity_ages_for_entries(rows)

    assert ages["note-dup"].text(now) == "10m ago"


def test_behind_prefix_precedes_age_and_fingerprint_tracks_it():
    rows = [{"tmux_name": "acc-one", "last_change_at": _iso(int(NOW)-125), "worktree_behind": 3}]
    banner = A.activity_ages_for_entries(rows)["acc-one"]
    assert banner.text(NOW) == "↓3 · 2m ago"
    assert banner.fingerprint() != A.ActivityAgeBanner(since=int(NOW)-125).fingerprint()
    rows[0]["worktree_behind"] = 0
    assert A.activity_ages_for_entries(rows)["acc-one"].text(NOW) == "2m ago"


def test_behind_prefix_preserves_live_timer():
    banner = A.activity_ages_for_entries([{
        "tmux_name": "acc-one", "run_active": True,
        "run_started_at": _iso(int(NOW)-7), "worktree_behind": 4,
    }])["acc-one"]
    assert banner.text(NOW) == "↓4 · 0:07"
