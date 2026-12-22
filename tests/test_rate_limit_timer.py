"""Tests for the shared rate-limit countdown consumed by agent terminals."""

from __future__ import annotations

import rate_limit_timer as R


def _status(cli: str, windows: list[dict], *, enabled: bool = True) -> dict:
    """Build a poller status document holding one CLI's windows."""
    return {"clis": {cli: {"enabled": enabled, "windows": windows}}}


NOW = 1_000_000.0


def test_timer_is_hidden_while_budget_remains():
    """A harness with quota left shows no banner at all."""
    status = _status(
        "codex",
        [
            {"label": "5h", "used_percent": 6.0, "resets_at": NOW + 3600},
            {"label": "week", "used_percent": 18.0, "resets_at": NOW + 90000},
        ],
    )
    assert R.timer_for_kind("codex", status=status, now=NOW) is None


def test_timer_appears_only_once_a_window_is_exhausted():
    """At 100% used the banner turns on and counts down to that window's reset."""
    status = _status(
        "grok",
        [{"label": "week", "used_percent": 100.0, "resets_at": NOW + 7200}],
    )
    timer = R.timer_for_kind("grok", status=status, now=NOW)
    assert timer is not None
    assert timer.exhausted is True
    assert timer.percent_left == 0
    assert timer.label == "week"
    assert timer.deadline == int(NOW + 7200)
    assert timer.prefix == "reset"


def test_rate_limited_prefix_is_reset_only():
    """The red banner and live countdown make status text redundant."""
    assert R.timer_prefix("5h", exhausted=True) == "reset"
    assert R.timer_prefix("rolling", exhausted=True) == "reset"


def test_exhausted_window_wins_over_a_sooner_healthy_reset():
    """The blocking limit is shown even when another window resets sooner."""
    status = _status(
        "claude_code",
        [
            {"label": "5h", "used_percent": 40.0, "resets_at": NOW + 600},
            {"label": "week", "used_percent": 100.0, "resets_at": NOW + 90000},
        ],
    )
    timer = R.timer_for_kind("claude", status=status, now=NOW)
    assert timer is not None
    assert timer.label == "week"


def test_rolled_over_exhausted_window_shows_nothing():
    """A reset already in the past means the window refilled — no banner."""
    status = _status(
        "grok",
        [{"label": "week", "used_percent": 100.0, "resets_at": NOW - 5}],
    )
    assert R.timer_for_kind("grok", status=status, now=NOW) is None


def test_kinds_without_a_rate_limit_surface_never_show_a_banner():
    """Local/API harnesses have no poller entry and stay clean."""
    status = _status(
        "codex",
        [{"label": "5h", "used_percent": 100.0, "resets_at": NOW + 60}],
    )
    for kind in ("qwen", "nvidia", "cline", ""):
        assert R.timer_for_kind(kind, status=status, now=NOW) is None


def test_disabled_cli_shows_nothing_even_when_exhausted():
    """A CLI the poller reports as disabled must not paint a banner."""
    status = _status(
        "codex",
        [{"label": "5h", "used_percent": 100.0, "resets_at": NOW + 60}],
        enabled=False,
    )
    assert R.timer_for_kind("codex", status=status, now=NOW) is None


def test_timers_for_entries_only_maps_rate_limited_agents():
    """Only blocked agents get an entry, keyed by their outline note id."""
    status = _status(
        "grok",
        [{"label": "week", "used_percent": 100.0, "resets_at": NOW + 60}],
    )
    entries = [
        {"note_id": "n-grok", "kind": "grok"},
        {"note_id": "n-codex", "kind": "codex"},
    ]
    timers = R.timers_for_entries(entries, status=status, now=NOW)
    assert set(timers) == {"n-grok"}


def test_codex_instance_indicator_stays_visible_while_budget_remains():
    """A bound Codex terminal identifies itself even without poller data."""
    entries = [{"kind": "codex", "note_id": "n2", "codex_instance": "2"}]

    banners = R.terminal_banners_for_entries(entries, status={}, now=NOW)

    assert set(banners) == {"n2"}
    assert banners["n2"].prefix == "CX2"
    assert banners["n2"].deadline == 0
    assert banners["n2"].rgb == R.CODEX_INSTANCE_RGB
    assert banners["n2"].limited is False


def test_codex_instance_and_rate_limit_share_one_top_left_banner():
    """Keep the blocked Codex identity and color without a countdown.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    status = _codex_instances(
        [
            {
                "id": 2,
                "selected": True,
                "windows": [
                    {"label": "5h", "used_percent": 100.0, "resets_at": NOW + 600}
                ],
            }
        ]
    )
    entries = [{"kind": "codex", "note_id": "n2", "codex_instance": "2"}]

    banners = R.terminal_banners_for_entries(entries, status=status, now=NOW)

    assert banners["n2"].prefix == "CX2"
    assert banners["n2"].deadline == 0
    assert banners["n2"].rgb == R.EMPTY_RGB
    # The outline reads this flag to paint the whole terminal border red.
    assert banners["n2"].limited is True
    print(None)


def test_lone_grok_terminal_keeps_gk1_identity_banner():
    """A published Grok agent stays numbered GK1 even when it is the only Grok.

    Parameters: none

    Returns: None.
    """
    print("parameters=none")
    entries = [{"kind": "grok", "note_id": "g1"}]
    status = _status(
        "grok",
        [{"label": "week", "used_percent": 20.0, "resets_at": NOW + 600}],
    )

    banners = R.terminal_banners_for_entries(entries, status=status, now=NOW)

    assert set(banners) == {"g1"}
    assert banners["g1"].prefix == "GK1"
    assert banners["g1"].deadline == 0
    assert banners["g1"].rgb == R.CODEX_INSTANCE_RGB
    assert banners["g1"].limited is False
    print(None)


def test_lone_grok_rate_limit_follows_gk1_in_the_same_banner():
    """A blocked Grok terminal keeps GK1 in front of the reset countdown.

    Parameters: none

    Returns: None.
    """
    print("parameters=none")
    status = _status(
        "grok",
        [{"label": "week", "used_percent": 100.0, "resets_at": NOW + 600}],
    )
    entries = [{"kind": "grok", "note_id": "g1"}]

    banners = R.terminal_banners_for_entries(entries, status=status, now=NOW)

    assert banners["g1"].prefix == "GK1 · reset"
    assert banners["g1"].deadline == NOW + 600
    assert banners["g1"].limited is True
    print(None)


def test_lone_claude_terminal_keeps_cc1_identity_banner():
    """A published Claude Code agent stays numbered CC1 even when it is the only Claude.

    Parameters: none

    Returns: None.
    """
    print("parameters=none")
    entries = [{"kind": "claude", "note_id": "c1"}]
    status = _status(
        "claude_code",
        [{"label": "week", "used_percent": 20.0, "resets_at": NOW + 600}],
    )

    banners = R.terminal_banners_for_entries(entries, status=status, now=NOW)

    assert set(banners) == {"c1"}
    assert banners["c1"].prefix == "CC1"
    assert banners["c1"].deadline == 0
    assert banners["c1"].rgb == R.CODEX_INSTANCE_RGB
    assert banners["c1"].limited is False
    print(None)


def test_lone_claude_rate_limit_follows_cc1_in_the_same_banner():
    """A blocked Claude terminal keeps CC1 in front of the reset countdown.

    Parameters: none

    Returns: None.
    """
    print("parameters=none")
    status = _status(
        "claude_code",
        [{"label": "week", "used_percent": 100.0, "resets_at": NOW + 600}],
    )
    entries = [{"kind": "claude", "note_id": "c1"}]

    banners = R.terminal_banners_for_entries(entries, status=status, now=NOW)

    assert banners["c1"].prefix == "CC1 · reset"
    assert banners["c1"].deadline == NOW + 600
    assert banners["c1"].limited is True
    print(None)


def test_other_harnesses_keep_numbered_identity_banners():
    """Live ACC kinds without extra logins still get a numbered two-letter tag.

    Parameters: none

    Returns: None.
    """
    print("parameters=none")
    cases = (
        ("qwen", "QA1"),
        ("openrouter", "OA1"),
        ("nvidia", "NA1"),
        ("opencode", "OC1"),
        ("cline", "CL1"),
        ("api", "AP1"),
    )
    for kind, tag in cases:
        entries = [{"kind": kind, "note_id": f"n-{kind}"}]
        banners = R.terminal_banners_for_entries(entries, status={}, now=NOW)
        assert set(banners) == {f"n-{kind}"}
        assert banners[f"n-{kind}"].prefix == tag
        assert banners[f"n-{kind}"].limited is False
    print(None)


def test_timer_text_ticks_down_between_renders():
    """The helper's local re-render shrinks the countdown as time passes."""
    early = R.timer_text("reset", int(NOW + 7200), NOW)
    later = R.timer_text("reset", int(NOW + 7200), NOW + 3600)
    assert early != later
    assert early.startswith("reset")


def _codex_instances(rows: list[dict]) -> dict:
    """Build a poller document with several independent ChatGPT logins."""
    selected = rows[0] if rows else {}
    return {
        "clis": {
            "codex": {
                "enabled": True,
                "windows": selected.get("windows", []),
                "credits": selected.get("credits"),
                "instances": rows,
            }
        }
    }


def test_each_chatgpt_login_gets_its_own_banner():
    """A limit on ca1 must not paint a banner across a ca2 terminal."""
    status = _codex_instances(
        [
            {
                "id": 1,
                "selected": True,
                "windows": [
                    {"label": "5h", "used_percent": 100.0, "resets_at": NOW + 1800},
                    {"label": "week", "used_percent": 16.0, "resets_at": NOW + 90000},
                ],
            },
            {
                "id": 2,
                "windows": [
                    {"label": "5h", "used_percent": 12.0, "resets_at": NOW + 1200},
                    {"label": "week", "used_percent": 4.0, "resets_at": NOW + 90000},
                ],
            },
        ]
    )
    blocked = R.timer_for_kind("codex", instance=1, status=status, now=NOW)
    assert blocked is not None and blocked.percent_left == 0
    assert blocked.deadline == NOW + 1800
    # The second login still has budget, so its terminal shows nothing.
    assert R.timer_for_kind("codex", instance=2, status=status, now=NOW) is None


def test_unpinned_terminal_falls_back_to_the_selected_login():
    """Without a pin the banner uses the account the bar itself selected."""
    status = _codex_instances(
        [
            {
                "id": 1,
                "windows": [
                    {"label": "5h", "used_percent": 3.0, "resets_at": NOW + 1800},
                ],
            },
            {
                "id": 2,
                "selected": True,
                "windows": [
                    {"label": "5h", "used_percent": 100.0, "resets_at": NOW + 600},
                ],
            },
        ]
    )
    timer = R.timer_for_kind("codex", instance=None, status=status, now=NOW)
    assert timer is not None and timer.deadline == NOW + 600
    # An id that no longer exists must not resurrect another account's limits.
    unknown = R.timer_for_kind("codex", instance=9, status=status, now=NOW)
    assert unknown is not None and unknown.deadline == NOW + 600


def test_terminals_on_different_logins_do_not_share_a_cached_banner():
    """timers_for_entries keys its cache by account, not just by kind."""
    status = _codex_instances(
        [
            {
                "id": 1,
                "selected": True,
                "windows": [
                    {"label": "5h", "used_percent": 100.0, "resets_at": NOW + 1800},
                ],
            },
            {
                "id": 2,
                "windows": [
                    {"label": "5h", "used_percent": 20.0, "resets_at": NOW + 1200},
                ],
            },
        ]
    )
    entries = [
        {"kind": "codex", "note_id": "n1", "codex_instance": "1"},
        {"kind": "codex", "note_id": "n2", "codex_instance": "2"},
    ]
    timers = R.timers_for_entries(entries, status=status, now=NOW)
    assert set(timers) == {"n1"}


def test_credit_block_replaces_the_countdown_that_cannot_lift_it():
    """A depleted credit balance blocks past every window reset."""
    status = _codex_instances(
        [
            {
                "id": 1,
                "selected": True,
                "windows": [
                    {"label": "5h", "used_percent": 20.0, "resets_at": NOW + 1800},
                    {"label": "week", "used_percent": 16.0, "resets_at": NOW + 90000},
                ],
                "credits": {
                    "blocked": True,
                    "reached_type": "workspace_member_credits_depleted",
                },
            }
        ]
    )
    timer = R.timer_for_kind("codex", instance=1, status=status, now=NOW)
    assert timer is not None
    assert timer.prefix == "team credits out"
    # No deadline: nothing counts down, so the banner shows the reason alone.
    assert timer.deadline == 0
    assert R.timer_text(timer.prefix, timer.deadline, now=NOW) == (
        "team credits out"
    )


def test_generic_credit_block_is_named_without_a_plan():
    """An unknown credit reason still says credits, not a window reset."""
    status = _codex_instances(
        [
            {
                "id": 1,
                "selected": True,
                "windows": [
                    {"label": "5h", "used_percent": 4.0, "resets_at": NOW + 1800},
                ],
                "credits": {"blocked": True, "reached_type": "user_credits_depleted"},
            }
        ]
    )
    timer = R.timer_for_kind("codex", instance=1, status=status, now=NOW)
    assert timer is not None and timer.prefix == "credits out"


def test_zero_balance_without_a_block_shows_no_banner():
    """A 0 balance is only a block once Codex actually refuses a turn."""
    status = _codex_instances(
        [
            {
                "id": 1,
                "selected": True,
                "windows": [
                    {"label": "5h", "used_percent": 4.0, "resets_at": NOW + 1800},
                ],
                "credits": {"blocked": False, "balance": "0", "reached_type": None},
            }
        ]
    )
    assert R.timer_for_kind("codex", instance=1, status=status, now=NOW) is None


def test_single_login_harnesses_ignore_the_instance_argument():
    """Claude and Grok have no instances list; the pin must not break them."""
    status = _status(
        "grok",
        [{"label": "week", "used_percent": 100.0, "resets_at": NOW + 7200}],
    )
    timer = R.timer_for_kind("grok", instance=2, status=status, now=NOW)
    assert timer is not None and timer.deadline == NOW + 7200


def _antigravity_pools_status() -> dict:
    """Build an Antigravity poller document with generic and Claude/GPT pools.

    Parameters: none.
    Returns: status document whose generic 5h window has budget while the
        Claude/GPT 5h pool is exhausted.
    """
    print("parameters=none")
    result = _status(
        "antigravity",
        [
            {"label": "5h", "used_percent": 73.0, "resets_at": NOW + 10_000},
            {"label": "week", "used_percent": 20.0, "resets_at": NOW + 500_000},
            {"label": "Claude/GPT 5h", "used_percent": 100.0, "resets_at": NOW + 12_000},
            {"label": "Claude/GPT week", "used_percent": 50.0, "resets_at": NOW + 600_000},
        ],
    )
    print(result)
    return result


def test_antigravity_timer_scopes_to_the_session_model_pool():
    """A Claude/GPT session is blocked by its own pool, not the generic window.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    status = _antigravity_pools_status()
    timer = R.timer_for_kind("antigravity", status=status, now=NOW, model="Claude Sonnet 5.5")
    assert timer is not None
    assert timer.exhausted is True
    assert timer.label == "5h"
    assert timer.percent_left == 0
    assert timer.deadline == int(NOW + 12_000)
    # A Gemini session keeps the generic window's budget and shows no timer.
    assert R.timer_for_kind("antigravity", status=status, now=NOW, model="Gemini 3 Pro") is None
    # Without a model the generic window decides, exactly as before.
    assert R.timer_for_kind("antigravity", status=status, now=NOW) is None
    print(None)


def test_timers_for_entries_scopes_antigravity_by_entry_model():
    """Each Antigravity terminal's timer follows its own model pool.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    status = _antigravity_pools_status()
    entries = [
        {"note_id": "ag-claude", "tmux_name": "acc-antig0", "kind": "antigravity", "model": "claude-opus-5-5-medium"},
        {"note_id": "ag-gemini", "tmux_name": "acc-antig1", "kind": "antigravity", "model": "Gemini 3 Pro"},
    ]
    timers = R.timers_for_entries(entries, status=status, now=NOW)
    assert set(timers) == {"ag-claude"}
    assert timers["ag-claude"].exhausted is True
    assert timers["ag-claude"].deadline == int(NOW + 12_000)
    print(None)


def test_antigravity_banner_is_limited_for_the_exhausted_model_pool():
    """The terminal banner paints the AG identity red with the pool's reset.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    status = _antigravity_pools_status()
    entries = [
        {"note_id": "ag1", "tmux_name": "acc-antig0", "kind": "antigravity", "model": "Claude Opus 5.5"},
        {"note_id": "ag2", "tmux_name": "acc-antig1", "kind": "antigravity", "model": "Gemini 3 Pro"},
    ]
    banners = R.terminal_banners_for_entries(entries, status=status, now=NOW)
    assert set(banners) == {"ag1", "ag2"}
    assert banners["ag1"].limited is True
    assert banners["ag1"].prefix == "AG1 · reset"
    assert banners["ag1"].deadline == int(NOW + 12_000)
    assert banners["ag1"].rgb == R.EMPTY_RGB
    assert banners["ag2"].limited is False
    assert banners["ag2"].prefix == "AG1"
    print(None)


def test_opencode_free_entry_wins_when_free_tier_detected():
    """An opencode terminal reads the local free-tier reading over opencode_go."""
    status = {
        "clis": {
            "opencode_go": {
                "enabled": True,
                "available": False,
                "superseded_by": "opencode_free",
                "windows": [{"label": "rolling", "used_percent": 17.0, "resets_at": NOW + 3600}],
            },
            "opencode_free": {
                "enabled": True,
                "available": True,
                "free_tier": True,
                "windows": [{"label": "24h", "used_percent": 100.0, "resets_at": NOW + 7200, "estimated": True}],
            },
        }
    }
    timer = R.timer_for_kind("opencode", status=status, now=NOW)
    assert timer is not None
    assert timer.label == "24h"
    assert timer.exhausted is True
    assert timer.deadline == int(NOW + 7200)
    assert timer.prefix == "reset"
    assert R.opencode_free_entry(status["clis"]) is status["clis"]["opencode_free"]


def test_opencode_falls_back_to_go_segment_when_not_free():
    """Without a verified free-tier reading, the subscription segment is used."""
    go = {"enabled": True, "available": True, "windows": [{"label": "rolling", "used_percent": 100.0, "resets_at": NOW + 1800}]}
    status = {"clis": {"opencode_go": go, "opencode_free": {"enabled": True, "available": False, "free_tier": False, "windows": []}}}
    timer = R.timer_for_kind("opencode", status=status, now=NOW)
    assert timer is not None
    assert timer.label == "rolling"
    assert R.opencode_free_entry(status["clis"]) is None


def test_window_tags_cover_24h():
    """The 24h daily window has a banner tag and primary selection rank."""
    assert R.WINDOW_TAGS["24h"] == "24h"
    assert "24h" in R.PRIMARY_LABELS
    assert R.timer_prefix("24h", exhausted=False) == "24h reset"
