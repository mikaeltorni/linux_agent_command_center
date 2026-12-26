"""Public publisher regressions for provider blocks and expired waits."""
from datetime import datetime, timedelta, timezone

import pytest
from agent_status_publisher import build_agent_status_entries


@pytest.mark.parametrize("pane,agent,expected", [
    ("The selected model is at capacity\n› \n", {}, "RATE"),
    ("■ unexpected status 429 Too Many Requests\n› \n", {}, "RATE"),
    ("■ API Error: 503 service unavailable\n› \n", {}, "RATE"),
    ("API Error: 429 Too Many Requests\n› \n", {}, "RATE"),
    ("› \n", {"run_phase": "STOPPED"}, "STOPPED"),
    ("Conversation interrupted\n› \n", {}, "INTERRUPTED"),
    ("› investigate API error 503\n", {}, "DRAFT"),
    ("• Discussed an API error 503\n› \n", {}, "DONE"),
])
def test_provider_phase(pane, agent, expected):
    """Distinguish real provider blocks from ordinary terminal states.

    Parameters: pane - terminal capture; agent - tracker record; expected - required phase.
    Returns: None.
    """
    print(f"pane={pane} agent={agent} expected={expected}")
    now = datetime(2026, 10, 7, tzinfo=timezone.utc)
    # Seed a previously accepted task so prose rejection is not INIT startup.
    record = {"kind": "codex", "feature_key": "fk",
              "active_started_at": (now - timedelta(minutes=1)).isoformat(), **agent}
    rows = [{"id": "test", "kind": "codex", "tmux_name": "acc-test",
             "launch_env": {"ACC_FEATURE_KEY": "fk"}}]
    entry = build_agent_status_entries(
        {"agents": {"test": record}}, rows, now=now,
        capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
        tmux_session_starts=lambda: {}, rate_limit_status={}, activity_state={},
        inactive_done_seconds=0,
    )[0]
    assert entry.phase == expected
    print(None)


def test_frozen_reset_expires():
    """Expire the earliest countdown despite unchanged detached pane text.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = datetime(2026, 10, 7, tzinfo=timezone.utc)
    rows = [{"id": "test", "kind": "codex", "tmux_name": "acc-test"}]
    pane = "Personal usage limit reached (Auto-continue is enabled)\nResuming in 10s\n"
    activity = {}
    for seconds, expected in ((0, "RATE"), (9, "RATE"), (10, "DONE"), (60, "DONE")):
        entry = build_agent_status_entries(
            {"agents": {}}, rows, now=now + timedelta(seconds=seconds),
            capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
            tmux_session_starts=lambda: {}, rate_limit_status={}, activity_state=activity,
        )[0]
        assert entry.phase == expected
        if seconds >= 10:
            assert entry.queued_reset_at is None
    print(None)


def test_account_reset_clears_rate():
    """Release RATE when the account window reaches its reset deadline.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = datetime(2026, 10, 7, tzinfo=timezone.utc)
    rows = [{"id": "test", "kind": "codex", "tmux_name": "acc-test"}]
    status = {"clis": {"codex": {"windows": [{"label": "5h", "used_percent": 100,
                                               "resets_at": now.timestamp() + 10}]}}}
    activity = {}
    for seconds, expected in ((0, "RATE"), (10, "DONE"), (60, "DONE")):
        entry = build_agent_status_entries(
            {"agents": {}}, rows, now=now + timedelta(seconds=seconds),
            capture_pane=lambda _: "Selected model is at capacity\n› \n", tmux_has_session=lambda _: True,
            tmux_session_starts=lambda: {}, rate_limit_status=status, activity_state=activity,
            inactive_done_seconds=0,
        )[0]
        assert entry.phase == expected
    print(None)


def test_queued_session_shows_account_reset_countdown():
    """A session queued on a blocked account counts down to the window reset.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = datetime(2026, 10, 7, tzinfo=timezone.utc)
    reset = now + timedelta(minutes=42)
    rows = [{"id": "test", "kind": "codex", "tmux_name": "acc-test"}]
    status = {"clis": {"codex": {"windows": [{"label": "5h", "used_percent": 100,
                                               "resets_at": reset.timestamp()}]}}}
    activity = {}
    pane = "Selected model is at capacity\n› \n"
    entry = build_agent_status_entries(
        {"agents": {}}, rows, now=now,
        capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
        tmux_session_starts=lambda: {}, rate_limit_status=status, activity_state=activity,
        inactive_done_seconds=0,
    )[0]
    assert (entry.phase, entry.phase_reason) == ("RATE", "rate-limit-poller")
    assert entry.queued_reset_at == reset
    # The countdown expires with the account window instead of sticking.
    later = build_agent_status_entries(
        {"agents": {}}, rows, now=reset + timedelta(seconds=1),
        capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
        tmux_session_starts=lambda: {}, rate_limit_status=status, activity_state=activity,
        inactive_done_seconds=0,
    )[0]
    assert later.phase == "DONE"
    assert later.queued_reset_at is None
    print(None)


def test_queued_vibe_session_shows_account_reset_countdown():
    """A queued non-Codex session also publishes the poller reset deadline.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = datetime(2026, 10, 7, tzinfo=timezone.utc)
    reset = now + timedelta(minutes=10)
    rows = [{"id": "vb", "kind": "vibe", "tmux_name": "acc-vb"}]
    status = {"clis": {"vibe": {"windows": [{"label": "5h", "used_percent": 100,
                                              "resets_at": reset.timestamp()}]}}}
    entry = build_agent_status_entries(
        {"agents": {}}, rows, now=now,
        capture_pane=lambda _: "› \n", tmux_has_session=lambda _: True,
        tmux_session_starts=lambda: {}, rate_limit_status=status, activity_state={},
        inactive_done_seconds=0,
    )[0]
    assert (entry.phase, entry.phase_reason) == ("RATE", "rate-limit-poller")
    assert entry.queued_reset_at == reset
    print(None)


def test_credit_block_keeps_rate_without_countdown():
    """A credit block has no reset deadline, so RATE keeps no countdown.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = datetime(2026, 10, 7, tzinfo=timezone.utc)
    rows = [{"id": "test", "kind": "codex", "tmux_name": "acc-test"}]
    status = {"clis": {"codex": {
        "windows": [{"label": "5h", "used_percent": 40, "resets_at": now.timestamp() + 3600}],
        "credits": {"blocked": True, "reached_type": "workspace_member_credits_depleted"},
    }}}
    entry = build_agent_status_entries(
        {"agents": {}}, rows, now=now,
        capture_pane=lambda _: "› \n", tmux_has_session=lambda _: True,
        tmux_session_starts=lambda: {}, rate_limit_status=status, activity_state={},
        inactive_done_seconds=0,
    )[0]
    assert (entry.phase, entry.phase_reason) == ("RATE", "rate-limit-poller")
    assert entry.queued_reset_at is None
    print(None)


def test_rate_outline_color():
    """Give RATE a unique border even when account-level limits apply.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from kitty_outline import AGENT_PHASE_BADGE_COLORS, resolve_outline_color
    expected = (244, 114, 182)
    assert AGENT_PHASE_BADGE_COLORS["RATE"] == "f472b6"
    assert list(AGENT_PHASE_BADGE_COLORS.values()).count("f472b6") == 1
    for limited in (False, True):
        assert resolve_outline_color(None, "RATE", rate_limited=limited).rgb == expected
    print(None)


@pytest.fixture
def retry_session(kind):
    """Provide an isolated tracked turn and mutable pane history.

    Parameters: kind - harness under test.
    Returns: start time, tracker state, registry rows and pane history.
    """
    print(f"kind={kind}")
    start = datetime.now(timezone.utc).replace(microsecond=0)
    name = f"acc-{kind}-retry"
    agent = {"token": name, "kind": kind, "feature_key": name, "active_turn": True,
             "active_turn_id": "turn", "active_started_at": start.isoformat()}
    registry = [{"id": name, "kind": kind, "tmux_name": name,
                 "launch_env": {"ACC_FEATURE_KEY": name}}]
    result = start, {"agents": {name: agent}}, registry, {}
    print(result)
    return result


@pytest.mark.parametrize("kind", ["codex", "qwen", "api", "openrouter", "nvidia"])
def test_live_resume_footer_pauses_and_releases_native_turn(kind, retry_session):
    """Track a bannerless goal retry across displays, redraws and resumed work.

    Parameters: retry_session - tracked turn fixture; kind - ACC harness using the Codex terminal.
    Returns: None.
    """
    print(f"kind={kind} retry_session={retry_session}")
    from acc_afk_indicator import dashboard_entries
    from acc_model_status_bar import build_model_status_payload, format_agent_phase_label
    from agent_activity_age import activity_ages_for_entries

    start, state, registry, activity = retry_session
    name = registry[0]["tmux_name"]
    work = "• Working (2m • esc to interrupt)"
    wait = "◦ Resuming in 21m 38s • esc to interrupt"
    chrome = ("\n  └ Tip: Use /status to see the current model, approvals, token usage, and more."
              "\n\n› Ask Codex to do anything\n\n  GPT-6.3-Astra medium · Context 77% left"
              "\n  ← for agents · ? for shortcuts     Pursuing goal (10m) · ⚠ 5 warnings · f2 to view")
    for seconds, pane, remaining, label in [
        (110, work, None, "1:50"),
        (120, wait + chrome, 1298, "-21:38"),
        (121, "• Resuming in 21m 37s • esc to interrupt" + chrome + "\n" * 40, 1297, "-21:37"),
        (122, None, 1296, "-21:36"),
        (150, "Auto-continue is enabled\n" + wait + "\n" + work, None, "2:00"),
        (160, work, None, "2:10"),
    ]:
        now = start + timedelta(seconds=seconds)
        entry = build_agent_status_entries(
            state, registry, now=now, capture_pane=lambda _: pane,
            tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
            rate_limit_status={}, activity_state=activity,
        )[0]
        row = entry.as_dict(now=now)
        assert entry.phase == ("RUNNING" if remaining is None else "RATE"), seconds
        assert row["run_active"] is (remaining is None)
        assert dashboard_entries({"entries": [row]}, now) == [(row, remaining)]
        assert activity_ages_for_entries([row])[name].text(now.timestamp()) == label
        payload = build_model_status_payload([row], registry, now=now)
        assert format_agent_phase_label(payload["providers"][0]["agents"][0], now=now) == label
        if remaining is not None:
            assert entry.phase_reason == "auto-continue-reset"
            assert entry.run_started_at is None and row["paused_elapsed_seconds"] == 120
        else:
            assert entry.task_started_at == start and entry.queued_reset_at is None
    print(None)


@pytest.mark.parametrize("kind", ["codex"])
@pytest.mark.parametrize("panel", [
    "• Queued follow-up inputs\n  ? 1 question\n    shift+← to answer\n",
    "• Queued follow-up inputs\n  ↳ Hello\n    › quoted prompt\n    …\n    shift+← edit last queued message\n",
    "• Queued follow-up inputs\n" + "  ↳ Another message\n" * 40,
    "• Messages to be submitted after next tool call (press esc to\n  interrupt and send immediately)\n  ↳ Go\n\n"
    "• Messages to be submitted at end of turn\n  ↳ Retry\n\n• Queued follow-up inputs\n  ↳ Next\n",
    "  ! Approval needed in worker\n    /subagents to review requests\n",
])
def test_input_panel_below_countdown_leaves_running_count(kind, retry_session, panel):
    """Keep a limited session out of the running count while Codex shows pending input.

    Parameters: kind - ACC harness; retry_session - tracked turn fixture; panel - rows between countdown and composer.
    Returns: None.
    """
    print(f"kind={kind} retry_session={retry_session} panel={panel}")
    from acc_model_status_bar import build_model_status_payload

    start, state, registry, activity = retry_session
    footer = "\n\n› Ask Codex to do anything\n\n  GPT-6.3-Astra high · Context 10% left\n  ← for agents · ? for shortcuts"
    running = []
    for status in ("• Resuming in 3h 37m 16s • esc to interrupt", "• Working (2m • esc to interrupt)"):
        pane = f"{status}\n\n{panel}{footer}"
        entry = build_agent_status_entries(
            state, registry, now=start, capture_pane=lambda _: pane,
            tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
            rate_limit_status={}, activity_state=activity,
        )[0]
        row = entry.as_dict(now=start)
        payload = build_model_status_payload([row], registry, now=start)
        running.append((entry.phase, row["run_active"], payload["total_running"], bool(entry.queued_reset_at)))
    assert running == [("RATE", False, 0, True), ("RUNNING", True, 1, False)]
    print(None)


@pytest.mark.parametrize("pane", [
    "› ◦ Resuming in 20m • esc to interrupt",
    "◦ Resuming in 20m • esc to interrupt\n• New output\n› ",
    "◦ Resuming in 20m • esc to interrupt\n─ Worked for 1m ─\n› ",
    "◦ Resuming in 20m • esc to interrupt\n• New output\n\n• Queued follow-up inputs\n  ↳ Next\n› ",
    "◦ Resuming in 20m broken • esc to interrupt",
    "◦ Resuming in 9999999999d • esc to interrupt",
    "◦ Resuming in 0s • esc to interrupt",
    "Auto-continue is enabled\nResuming in 10s\n› earlier prompt\n› ",
])
def test_unconfirmed_resume_has_no_deadline(pane):
    """Reject draft, stale and malformed countdowns during failover rechecks.

    Parameters: pane - synthetic terminal capture.
    Returns: None.
    """
    print("pane=<redacted>")
    from agent_status_publisher import queued_reset_at

    assert queued_reset_at(pane, now=datetime(2026, 12, 19, tzinfo=timezone.utc)) is None
    print(None)


@pytest.mark.parametrize("kind", ["opencode", "antigravity", "vibe", "claude", "cline", "grok"])
def test_other_terminals_pause_only_for_their_own_provider_wait(kind, retry_session):
    """Keep foreign Codex text inert and exclude a real provider wait from the clock.

    Parameters: retry_session - tracked turn fixture; kind - ACC harness with its own terminal.
    Returns: None.
    """
    print(f"kind={kind} retry_session={retry_session}")
    start, state, registry, activity = retry_session
    for seconds, pane, elapsed in [
        (0, "Processing", 0),
        (10, "Processing\n◦ Resuming in 10m • esc to interrupt", 10),
        (20, "■ API Error: 429 Too Many Requests", None),
        (35, "Processing\nResumed work", 20),
        (45, "Processing\nResumed work\nNext step", 30),
    ]:
        now = start + timedelta(seconds=seconds)
        entry = build_agent_status_entries(
            state, registry, now=now, capture_pane=lambda _: pane,
            tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
            rate_limit_status={}, activity_state=activity,
        )[0]
        assert entry.queued_reset_at is None, seconds
        if elapsed is None:
            assert entry.phase == "RATE" and entry.run_started_at is None
            assert entry.paused_elapsed_seconds == 20
        else:
            assert entry.phase == "RUNNING", seconds
            assert entry.run_started_at == now - timedelta(seconds=elapsed)
    print(None)


BROADCAST_PANE = (
        "\u25e6 Resuming in 3h 13m 13s \u2022 esc to interrupt\n"
        "\n"
        "\u2022 Queued follow-u08in49ts\n"
        "  ? 1 question\n"
        "    shift+\u2190 to answer\n"
        "\n"
        "\n"
        "\u203a Ask Codex to do anything\n"
        "Broadcast message from root@host on pts/63 (Tue 2026-12-22 02:40:56 EET):\n"
        "  GPT-6.3-Astra high \xb7 Context 10% left \xb7 +11581 -2496 \xb7 971K used \xb7 29.6M in \xb7 54.9K out\n"
        "The system will power off at Tue 2026-12-22 03:50:56 EET!                                   Pursuing goal (54m) \xb7 \u26a0 8 warnings \xb7 f2 to view\n"
        "\n"
        "                                                                                                            9     \u26a0 8 warnings \xb7 f2 to view\n"
)


@pytest.mark.parametrize(("pane", "limited"), [
    (BROADCAST_PANE, True),
    (BROADCAST_PANE.replace("Queued follow-u", "Queued follo2-u"), True),
    ("\u25e6 Resuming in 20m 10s \u2022 esc to interrupt\n\n"
     "\u2022 Messages to 19m59sbmitted at end of turn\n  \u21b3 Next\n\n\u203a Ask Codex to do anything\n", True),
    ("\u25e6 Resuming in 20m 10s \u2022 esc to interrupt\n\n"
     "\u2022 Ask Codex to do09any37ing\nBroadcast message from root@host on pts/1:\n"
     "The system will power off soon!\n", True),
    ("\u25e6 Resuming in 20m 10s \u2022 esc to interrupt\n\n"
     "\u203a submitted prompt\n\n\u2022 New output\n", False),
    ("\u25e6 Resuming in 20m 10s \u2022 esc to interrupt\n\n"
     "\u2022 New output\n\n\u203a Ask Codex to do anything\n"
     "Broadcast message from root@host on pts/1:\n", False),
])
def test_terminal_broadcast_keeps_countdown(pane, limited):
    """Read a live countdown after a system broadcast shifts Codex's screen.

    Parameters: pane - captured terminal text; limited - whether the wait is live.
    Returns: None.
    """
    print(f"pane={pane} limited={limited}")
    from stale_pane_monitor import codex_resume_seconds

    seconds = codex_resume_seconds(pane)
    assert (seconds is not None) is limited
    print(None)


@pytest.mark.parametrize("kind", ["codex", "qwen", "api", "openrouter", "nvidia"])
@pytest.mark.parametrize("scroll_pill", [
    "↓ Back to bottom · esc",
    "New activity · ↓ Back to bottom · esc",
    "↓ Back to bottom",
    "↓ Bottom · esc",
    "↓ Bottom",
    "New activity · ↓ Bottom",
    "New · ↓ Bottom",
    "↓",
])
def test_scrolled_codex_interface_keeps_resume_countdown(kind, retry_session, scroll_pill):
    """Keep the resuming countdown across Codex scroll pills and deeper history scrolling.

    Parameters: kind - Codex-family harness; retry_session - tracked turn fixture;
        scroll_pill - Codex follow-control label shown when scrolled up.
    Returns: None.
    """
    print(f"kind={kind} retry_session={retry_session} scroll_pill={scroll_pill!r}")
    from acc_afk_indicator import dashboard_entries
    from acc_model_status_bar import build_model_status_payload, format_agent_phase_label
    from agent_activity_age import activity_ages_for_entries
    from agent_phase_resolve import live_text_box_has_draft, live_text_box_present

    start, state, registry, activity = retry_session
    name = registry[0]["tmux_name"]
    scrolled_with_countdown = (
        "    ▸ 7 tool calls · Ran git status\n\n"
        "  Personal usage limit reached (Auto-continue is enabled)\n"
        "  Upgrade your subscription to continue sooner, or wait for your usage limit to reset.\n\n"
        "› 1. Upgrade\n"
        "  2. Keep waiting\n\n"
        "  Press a number to choose · ↑ to move up · ↓ to move down · enter to select\n\n"
        "◦ Resuming in 3h 30m 28s • esc to interrupt\n"
        "  └ Tip: Use /export to save your conversation as Markdown.\n"
        f"                                                           {scroll_pill} \n\n"
        "›\n\n"
        "  GPT-6.3-Astra low · Context 27% left · +19 -16 · 499K used · 28.9M in · 37.7K out · Main [default]\n"
        "  enter/esc latest · ? shortcuts                                                             "
        "Pursuing goal (50m)  ⚠ 6 warnings · f2 to view\n"
    )
    assert live_text_box_present(scrolled_with_countdown)
    assert not live_text_box_has_draft(scrolled_with_countdown)

    expected_reset = start + timedelta(hours=3, minutes=30, seconds=28)
    entry = build_agent_status_entries(
        state, registry, now=start, capture_pane=lambda _: scrolled_with_countdown,
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status={}, activity_state=activity,
    )[0]
    row = entry.as_dict(now=start)
    assert (entry.phase, entry.phase_reason) == ("RATE", "auto-continue-reset")
    assert entry.queued_reset_at == expected_reset
    assert entry.live_reasoning_effort == "low"
    assert row["run_active"] is False
    assert dashboard_entries({"entries": [row]}, start) == [(row, 12628)]
    assert activity_ages_for_entries([row])[name].text(start.timestamp()) == "-3:30:28"
    payload = build_model_status_payload([row], registry, now=start)
    assert format_agent_phase_label(payload["providers"][0]["agents"][0], now=start) == "-3:30:28"

    # Scrolling further up into older output (including an older Worked-for line)
    # must retain the countdown until work resumes or the deadline passes.
    scrolled_deep = (
        "• Earlier summary\n"
        "Worked for 6m 17s · Yesterday at 10:39 AM\n"
        f"                                                           {scroll_pill} \n\n"
        "›\n\n"
        "  GPT-6.3-Astra low · Context 27% left\n"
        "  enter/esc latest · ? shortcuts\n"
    )
    later = start + timedelta(seconds=15)
    deep_entry = build_agent_status_entries(
        state, registry, now=later, capture_pane=lambda _: scrolled_deep,
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status={}, activity_state=activity,
    )[0]
    assert (deep_entry.phase, deep_entry.phase_reason) == ("RATE", "auto-continue-reset")
    assert deep_entry.queued_reset_at == expected_reset

    # Once Codex resumes real work at the live bottom, the wait clears immediately.
    resumed = build_agent_status_entries(
        state, registry, now=start + timedelta(seconds=30),
        capture_pane=lambda _: "• Working (2m • esc to interrupt)\n\n›\n",
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status={}, activity_state=activity,
    )[0]
    assert resumed.phase == "RUNNING"
    assert resumed.queued_reset_at is None
    print(None)


def test_scrolled_claude_interface_keeps_auto_continue_countdown(monkeypatch):
    """Keep Claude's auto-continue timer and timezone across scroll pills and off-screen scroll.

    Parameters: monkeypatch - environment and clock override fixture.
    Returns: None.
    """
    print("monkeypatch=<fixture>")
    from agent_phase_resolve import live_text_box_has_draft

    # Force a non-Helsinki local timezone so scrolled-off timezone loss fails loudly.
    monkeypatch.setenv("TZ", "UTC")
    import time
    if hasattr(time, "tzset"):
        time.tzset()

    now = datetime(2026, 12, 24, 22, 2, tzinfo=timezone.utc)
    expected_reset = datetime(2026, 12, 25, 1, 20, tzinfo=timezone.utc)
    rule = "─" * 80
    at_bottom = (
        "  ⎿ \xa0You've hit your 5-hour limit · resets 3:20am (Europe/Helsinki)\n\n"
        f"{rule}\n"
        "❯\xa0\n"
        f"{rule}\n"
        "  ⚠ Usage limit reached · limit resets 3:20am\n"
        "    Continuing automatically at 3:20am · esc to cancel · /usage-credits to continue now\n"
        "  Opus 5.6 · low | 110.8k/1.0M (28%) | +0/-0 | $35.34          ◎ /goal paused\n"
        "  ⏵⏵ bypass permissions on (shift+tab to cycle)\n"
    )
    scrolled_with_footer = (
        "✻ Baked for 1m 43s · done 11:50 PM\n"
        "• Older tool output far above the rate-limit message\n"
        "  Jump to bottom (click)\n"
        f"{rule}\n"
        "❯\xa0\n"
        f"{rule}\n"
        "  ⚠ Usage limit reached · limit resets 3:20am\n"
        "    Continuing automatically at 3:20am · esc to cancel · /usage-credits to continue now\n"
        "  Opus 5.6 · low | 110.8k/1.0M (28%) | +0/-0 | $35.34          ◎ /goal paused\n"
        "  ⏵⏵ bypass permissions on (shift+tab to cycle)\n"
    )
    scrolled_off_footer = (
        "• Reviewing the earliest turn in Claude transcript mode\n"
        "✻ Baked for 1m 43s · done 11:50 PM\n"
        "• More historical lines without the bottom composer\n"
    )
    cancelled_at_bottom = (
        "Automatic continue was turned off\n"
        f"{rule}\n"
        "❯\xa0\n"
        f"{rule}\n"
        "  Opus 5.6 · low | 110.8k/1.0M (28%) | +0/-0 | $35.34\n"
        "  ⏵⏵ bypass permissions on (shift+tab to cycle)\n"
    )
    assert not live_text_box_has_draft(scrolled_with_footer)

    registry = [{"id": "claude-scroll", "kind": "claude", "tmux_name": "acc-claude-scroll", "launch_env": {}}]
    activity: dict = {}
    for offset, pane, expected_phase, expected_deadline in [
        (0, at_bottom, "RATE", expected_reset),
        (5, scrolled_with_footer, "RATE", expected_reset),
        (10, scrolled_off_footer, "RATE", expected_reset),
        (25, cancelled_at_bottom, "DONE", None),
    ]:
        entry = build_agent_status_entries(
            {"agents": {}}, registry, now=now + timedelta(seconds=offset),
            capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
            tmux_session_starts=lambda: {}, rate_limit_status={}, activity_state=activity,
        )[0]
        assert entry.phase == expected_phase, (offset, entry)
        assert entry.queued_reset_at == expected_deadline, (offset, entry)
    print(None)


@pytest.mark.parametrize(("kind", "cli_key", "scroll_pill"), [
    ("opencode", "opencode_go", "Scroll to bottom"),
    ("antigravity", "antigravity", "↓ Back to bottom · esc"),
    ("vibe", "vibe", "↓ Back to bottom · esc"),
    ("grok", "grok", "↓ Back to bottom · esc"),
    ("claude", "claude_code", "Jump to bottom (click)"),
    ("codex", "codex", "↓ Back to bottom · esc"),
])
def test_scrolled_every_harness_keeps_poller_reset_countdown(kind, cli_key, scroll_pill):
    """Keep the reset countdown while scrolled up across every quota-polled harness.

    Parameters: kind - ACC harness kind; cli_key - poller CLI key; scroll_pill - scroll cue shown on screen.
    Returns: None.
    """
    print(f"kind={kind} cli_key={cli_key} scroll_pill={scroll_pill!r}")
    now = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)
    reset = now + timedelta(minutes=35)
    name = f"acc-{kind}-scroll-rate"
    registry = [{
        "id": name, "kind": kind, "tmux_name": name,
        "launch_env": {"ACC_MODEL_NAME": "gemini-4-neon-high"} if kind == "antigravity" else {},
    }]
    windows = [{"label": "5h", "used_percent": 100.0, "resets_at": reset.timestamp()}]
    if kind == "antigravity":
        windows = [
            {"label": "5h", "used_percent": 20.0, "resets_at": reset.timestamp()},
            {"label": "Claude/GPT 5h", "used_percent": 100.0, "resets_at": reset.timestamp()},
        ]
    status = {"clis": {cli_key: {"enabled": True, "available": True, "windows": windows}}}

    if kind == "antigravity":
        at_bottom = (
            "────────────────────────────────────────────────────────────────────────────────\n"
            "> Accept-edits mode: file edits auto-approved (shift+tab to cycle)\n"
            "────────────────────────────────────────────────────────────────────────────────\n"
            "? for shortcuts                                accept-edits · Claude Opus 5.5 · high · 1 subagent(s)\n"
        )
    else:
        at_bottom = "• Rate limit reached\n› \n"
    scrolled_with_old_finish = (
        "Worked for 5m 12s · Yesterday at 9:00 AM\n"
        "✻ Baked for 1m 43s · done 9:00 AM\n"
        f"  {scroll_pill}\n"
        "› \n"
    )
    scrolled_off_composer = (
        "• Historical output line 1\n"
        "• Historical output line 2\n"
    )

    activity: dict = {}
    for offset, pane in [(0, at_bottom), (5, scrolled_with_old_finish), (10, scrolled_off_composer)]:
        entry = build_agent_status_entries(
            {"agents": {}}, registry, now=now + timedelta(seconds=offset),
            capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
            tmux_session_starts=lambda: {}, rate_limit_status=status,
            activity_state=activity, inactive_done_seconds=0,
        )[0]
        assert entry.phase == "RATE", (kind, offset, entry)
        assert entry.queued_reset_at == reset, (kind, offset, entry)
    print(None)

