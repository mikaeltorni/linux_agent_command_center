"""test_agent_status_publisher checks: draft scenarios (split from tests/test_agent_status_publisher.py)."""

from __future__ import annotations
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock
import pytest
import agent_status_publisher as publisher
from agent_phase_resolve import PHASE_ATTN, PHASE_DONE, PHASE_DRAFT, PHASE_INTERRUPTED, PHASE_RUNNING, PHASE_STOPPED, codex_footer_elapsed_seconds, live_text_box_draft_text, live_text_box_has_draft, live_text_box_present, pane_has_active_goal, pane_turn_completed, pane_turn_in_progress
from lifecycle_common import resolve_lifecycle_decision, resolve_lifecycle_phase
from agent_activity_age import GOAL_TIMER_RGB, RUN_TIMER_RGB, activity_ages_for_entries
from agent_work_history import WORK_HISTORY_FILENAME, WorkHistory
from agent_status_publisher import AgentStatusEntry, apply_outlines_from_entries, activity_content_lines, build_agent_status_entries, build_status_snapshot, is_agent_write_change, log_phase_transitions, pane_write_fingerprint, publish_agent_status_tick, publisher_runtime_metadata, read_status_snapshot, snapshot_path, update_pane_activity, write_status_snapshot
from stale_pane_monitor import INTERRUPTED_RUN_PHASE, STOPPED_RUN_PHASE

from test_agent_status_publisher_common import (
    ANTIGRAVITY_PICKER,
    VIBE_PICKER,
    _antigravity_pools_quota,
    _claude_pane,
    _claude_working_pane,
    _codex_registry_row,
    _codex_working_pane,
    _grok_pane,
    _grok_working_pane,
    _isolate_rate_limit_poller,
    _now,
    _realistic_sticky_prompt_scroll_pair,
    _restore_history,
    assert_question_speech,
)


def test_grok_empty_box_placeholder_is_not_draft_text():
    """Grok's grey ``Build anything`` hint is chrome, not a typed draft."""
    pane = _grok_pane(placeholder=True)
    assert live_text_box_present(pane) is True
    assert live_text_box_draft_text(pane) == ""
    assert live_text_box_has_draft(pane) is False


def test_grok_placeholder_box_reports_done_not_draft():
    """An idle Grok box showing only its placeholder settles to DONE."""
    now = datetime(2026, 8, 5, 12, 0, 0, tzinfo=timezone.utc)
    phase = resolve_lifecycle_phase(
        alive=True,
        active_turn=True,
        pane_text=_grok_pane(placeholder=True),
        last_activity_at=now - timedelta(hours=3),
        pane_write_at=now - timedelta(hours=3),
        now=now,
    )
    assert phase == PHASE_DONE


def test_placeholder_text_typed_with_more_words_still_counts_as_draft():
    """A placeholder used as a prefix of real typing stays a genuine draft."""
    pane = _grok_pane("Build anything that ships today")
    assert live_text_box_draft_text(pane) == "Build anything that ships today"
    assert live_text_box_has_draft(pane) is True


@pytest.mark.parametrize(
    "hint",
    [
        "Ask Codex to do anything",
        "Ask Codex to do\n  anything",
        "Explain this codebase",
        "Summarize recent commits",
        "Implement {feature}",
        "Find and fix a bug in @filename",
        "Write tests for @filename",
        "Improve documentation in @filename",
        "Run /review on my current changes",
        "Use /skills to list available skills",
    ],
)
def test_codex_composer_placeholders_are_not_draft_text(hint):
    """Codex's rotating dim hints are empty-box chrome after tmux capture."""
    pane = f"─ Worked for 3m ─\n\n› {hint}\n\n  gpt-6-astra high · Context 25% left\n"

    assert live_text_box_present(pane) is True
    assert live_text_box_draft_text(pane) == ""
    decision = resolve_lifecycle_decision(
        alive=True,
        active_turn=False,
        pane_text=pane,
        last_activity_at=_now() - timedelta(minutes=5),
        pane_write_at=_now() - timedelta(minutes=5),
        now=_now(),
    )
    assert decision.phase == PHASE_DONE
    assert decision.reason == "settled-empty-prompt"


@pytest.mark.parametrize(
    ("body", "expected_phase"),
    [
        ("x", PHASE_DRAFT),
        ("", PHASE_DONE),
        (" ", PHASE_DONE),
        ("Ask Codex to do anything", PHASE_DONE),
    ],
)
@pytest.mark.parametrize(
    ("footer", "notice"),
    [
        ("gpt-6.1-sol high · +4 -2", "⚠ 1 update available"),
        ("gpt-6.1-sol high · +4 -2", "⚠ 1 warning · f2 to view"),
        (
            "gpt-6-astra xhigh · Context 34% left · +104 -32 · 100k used",
            " " * 60 + "⚠ 1 warning · f2 to view",
        ),
        (
            "gpt-6-astra xhigh · Context 34% left · +104 -32 · 100k used",
            " " * 60 + "⚠ 2 warnings · f2 to view",
        ),
    ],
)
def test_codex_status_footer_below_composer_keeps_one_character_threshold(
    body, expected_phase, footer, notice
):
    """Full and compact footer warnings must not hide or invent composer text."""
    pane = (
        "• Previous response.\n\n"
        f"› {body}\n\n"
        f"  {footer}\n"
        f"{notice}\n"
    )

    assert live_text_box_present(pane) is True
    has_draft = live_text_box_has_draft(pane)
    assert has_draft is (expected_phase == PHASE_DRAFT)
    assert pane_write_fingerprint(pane) == pane_write_fingerprint(
        pane.replace(f"› {body}\n", "› \n", 1)
    )
    assert resolve_lifecycle_decision(
        alive=True,
        active_turn=False,
        pane_text=pane,
        last_activity_at=_now() - timedelta(minutes=5),
        pane_write_at=_now() - timedelta(minutes=5),
        now=_now(),
    ).phase == expected_phase


@pytest.mark.parametrize(
    ("body", "attention", "spinner", "expected"),
    [
        ("Ask Codex to do anything", False, False, PHASE_DONE),
        ("Ask Codex to do anything", True, False, PHASE_ATTN),
        ("Ask Codex to do anything", True, True, PHASE_RUNNING),
        ("x", False, False, PHASE_DRAFT),
        ("Ask Codex to do anything useful", False, False, PHASE_DRAFT),
        ("Ask Codex to do anything useful", True, False, PHASE_DRAFT),
        ("Ask Codex to do anything useful", False, True, PHASE_RUNNING),
        ("", False, False, PHASE_DONE),
    ],
)
def test_restored_codex_input_preserves_lifecycle_precedence(
    body, attention, spinner, expected
):
    """Cold-start detection separates idle hints, typing, attention and work."""
    pane = "• Previous response.\n\n"
    if spinner:
        pane += "• Working (17s • esc to interrupt)\n\n"
    pane += f"› {body}\n\n  gpt-6-astra high · Context 34% left\n"
    decision = resolve_lifecycle_decision(
        alive=True,
        pane_text=pane,
        attention=attention,
        last_activity_at=None,
        pane_write_at=None,
        now=_now(),
    )
    assert decision.phase == expected
    # Typing/clearing the composer must not create agent-output activity.
    empty_pane = pane.replace(f"› {body}", "› ")
    assert pane_write_fingerprint(pane) == pane_write_fingerprint(empty_pane)


def test_codex_placeholder_prefix_with_real_typing_stays_a_draft():
    """Exact matching must not hide a user extending a suggested prompt."""
    pane = "› Write tests for @filename covering the reload race\n"

    assert live_text_box_draft_text(pane) == (
        "Write tests for @filename covering the reload race"
    )
    assert live_text_box_has_draft(pane) is True


def test_grok_labelled_box_border_is_not_draft_text():
    """Grok's status-labelled bottom border must not read as a typed draft."""
    pane = _grok_pane()
    assert live_text_box_present(pane) is True
    assert live_text_box_draft_text(pane) == ""
    assert live_text_box_has_draft(pane) is False


def test_grok_idle_empty_box_reports_done_not_draft():
    """An idle Grok run with an empty box settles to DONE, not sticky DRAFT."""
    now = datetime(2026, 8, 5, 12, 0, 0, tzinfo=timezone.utc)
    phase = resolve_lifecycle_phase(
        alive=True,
        active_turn=True,
        pane_text=_grok_pane(),
        last_activity_at=now - timedelta(hours=3),
        pane_write_at=now - timedelta(hours=3),
        now=now,
    )
    assert phase == PHASE_DONE


def test_grok_real_draft_still_reports_draft():
    """The border fix must not blind detection to genuinely typed text."""
    pane = _grok_pane("ship the release notes")
    assert live_text_box_draft_text(pane) == "ship the release notes"
    now = datetime(2026, 8, 5, 12, 0, 0, tzinfo=timezone.utc)
    phase = resolve_lifecycle_phase(
        alive=True,
        active_turn=False,
        pane_text=pane,
        last_activity_at=now - timedelta(hours=3),
        pane_write_at=now - timedelta(hours=3),
        now=now,
    )
    assert phase == PHASE_DRAFT


@pytest.mark.parametrize(
    "hint",
    [
        'Try "fix lint errors"',
        'Try "fix typecheck errors"',
        'Try "how do I log an error?"',
        'Try "create a util logging.py that..."',
        'Try "how does scripts/agent_phase_resolve.py work?"',
        'Try "refactor scripts/agent_phase_resolve.py"',
        'Try "edit scripts/agent_phase_resolve.py to..."',
        'Try "write a test for scripts/agent_phase_resolve.py"',
        'Try "edit <filepath> to..."',
        "Press up to edit queued messages",
        "Message @reviewer…",
    ],
)
def test_claude_empty_box_hints_are_not_draft_text(hint):
    """Every Claude empty-box hint is chrome; it never survives a keystroke."""
    pane = _claude_pane(hint)
    assert live_text_box_present(pane) is True
    assert live_text_box_draft_text(pane) == ""
    assert live_text_box_has_draft(pane) is False


def test_claude_prompt_suggestion_reports_done_not_draft():
    """An idle Claude box showing only its suggestion settles to DONE."""
    now = datetime(2026, 8, 5, 12, 0, 0, tzinfo=timezone.utc)
    phase = resolve_lifecycle_phase(
        alive=True,
        active_turn=True,
        pane_text=_claude_pane('Try "fix lint errors"'),
        last_activity_at=now - timedelta(hours=3),
        pane_write_at=now - timedelta(hours=3),
        now=now,
    )
    assert phase == PHASE_DONE


def test_wrapped_prompt_suggestion_is_still_chrome():
    """A suggestion that wrapped across two box rows is still not a draft."""
    pane = (
        "╭──────────────────────────────────────────╮\n"
        '│ > Try "write a test for                  │\n'
        '│ scripts/agent_phase_resolve.py"          │\n'
        "╰──────────────────────────────────────────╯\n"
    )
    assert live_text_box_draft_text(pane) == ""


@pytest.mark.parametrize(
    "typed",
    [
        'Try "fix lint errors" please',
        'Try "fix lint errors',
        "Try fix lint errors",
        "refactor scripts/agent_phase_resolve.py",
        "Message @reviewer to look at this",
        "Press up to edit queued messages now",
    ],
)
def test_text_resembling_a_hint_still_counts_as_draft(typed):
    """Near-miss bodies are real typing and must keep reporting DRAFT."""
    pane = _claude_pane(typed)
    assert live_text_box_draft_text(pane) == typed
    assert live_text_box_has_draft(pane) is True


def test_draft_status_stays_on_its_console_among_same_workspace_windows(monkeypatch):
    """Only the System Lag console with typed text gets the DRAFT outline.

    Parameters: monkeypatch - injected test input.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    now = _now()
    workspace = "/workspace/installation_scripts"
    names = [
        "acc-codex-system-lag",
        "acc-codex-sibling-one",
        "acc-codex-sibling-two",
    ]
    note_ids = ["note-system-lag", "note-sibling-one", "note-sibling-two"]
    registry = [
        {
            "id": f"session-{index}",
            "kind": "codex",
            "tmux_name": name,
            "summary": (
                "System lag investigation" if index == 0 else f"Sibling {index}"
            ),
            "project_path": workspace,
            "launch_env": {
                "ACC_CODEX_INSTANCE": "2",
                "KBW_IN_PROGRESS_NOTE_ID": note_ids[index],
            },
        }
        for index, name in enumerate(names)
    ]
    panes = {
        names[0]: "› x\n",
        names[1]: "› Ask Codex to do anything\n",
        names[2]: "› \n",
    }
    status = {"clis": {"codex": {"enabled": True, "instances": [
        {"id": 2, "selected": True, "windows": [{
            "label": "week", "used_percent": 100.0,
            "resets_at": now.timestamp() + 3600,
        }]},
    ]}}}

    entries = build_agent_status_entries(
        {"agents": {}}, registry, now=now,
        capture_pane=lambda name: panes[name],
        tmux_has_session=lambda name: name in panes,
        tmux_session_starts=lambda: {}, rate_limit_status=status,
        activity_state={},
    )

    phases_by_name = {entry.tmux_name: entry.phase for entry in entries}
    assert phases_by_name == {
        names[0]: PHASE_DRAFT,
        names[1]: "RATE",
        names[2]: "RATE",
    }

    monkeypatch.setattr(publisher, "newest_change_epochs", lambda _paths: {})
    monkeypatch.setattr(publisher, "terminal_banners_for_entries", lambda _rows: {})
    monkeypatch.setattr(publisher, "activity_ages_for_entries", lambda _rows: {})
    monkeypatch.setattr(
        publisher, "note_tags_for_entries", lambda _rows, registry_rows=None: {}
    )
    syncer = MagicMock()
    syncer.sync.return_value = {}
    apply_outlines_from_entries(entries, outline_sync=syncer, registry_rows=registry)

    assert syncer.sync.call_args.kwargs["phases"] == {
        note_ids[0]: PHASE_DRAFT,
        note_ids[1]: "RATE",
        note_ids[2]: "RATE",
    }
    assert syncer.sync.call_args.kwargs["note_tmux"] == dict(zip(note_ids, names))
    print(None)


@pytest.mark.parametrize("kind", ["codex", "grok", "claude", "cline", "opencode", "qwen", "openrouter", "nvidia", "api"])
@pytest.mark.parametrize("attention", [False, True])
def test_active_task_draft_never_replaces_running(kind, attention, tmp_path):
    """Typing through a spinner redraw keeps every harness on the same clock."""
    now = _now()
    start = now - timedelta(minutes=12)
    agent = {"token": "run", "kind": kind, "feature_key": "fk", "active_turn": True,
             "active_started_at": start.isoformat()}
    pane = "Tool still running\n❯ keep working on the logo\n"
    decision = resolve_lifecycle_decision(
        alive=True, active_turn=True, agent=agent, pane_text=pane,
        attention=attention, last_activity_at=now - timedelta(minutes=2), now=now,
    )
    assert decision.phase == PHASE_RUNNING
    registry = [{"id": "session", "kind": kind, "tmux_name": f"acc-{kind}-run",
                 "launch_env": {"ACC_FEATURE_KEY": "fk"}}]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    row = build_agent_status_entries(
        {"agents": {"run": agent}}, registry, now=now, capture_pane=lambda _: pane,
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        activity_state={}, work_history=history,
    )[0]
    assert row.phase == PHASE_RUNNING
    assert row.run_started_at == start
    assert row.as_dict(now=now)["run_active"] is True


@pytest.mark.parametrize("kind", ["codex", "grok", "claude", "cline", "opencode", "qwen", "openrouter", "nvidia", "api"])
def test_completion_exposes_queued_draft_and_stops_clock(kind, tmp_path):
    """The same typed input is RUNNING before end, DRAFT after end."""
    now = _now()
    started = now - timedelta(minutes=12)
    agent = {"token": "run", "kind": kind, "feature_key": "fk", "active_turn": True,
             "active_started_at": started.isoformat()}
    registry = [{"id": "session", "kind": kind, "tmux_name": f"acc-{kind}-run",
                 "launch_env": {"ACC_FEATURE_KEY": "fk"}}]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    activity = {}
    pane = "• Working (12s • esc to interrupt)\n❯ queued follow-up\n"
    def sample(at):
        return build_agent_status_entries(
            {"agents": {"run": agent}}, registry, now=at, capture_pane=lambda _: pane,
            tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
            activity_state=activity, work_history=history,
        )[0]
    working = sample(now)
    assert working.phase == PHASE_RUNNING
    assert working.run_started_at == started
    ended = now + timedelta(seconds=5)
    agent.update(active_turn=False, active_completed_at=ended.isoformat())
    for at in (ended, ended + timedelta(seconds=30)):
        finished = sample(at)
        assert finished.phase == PHASE_DRAFT
        assert finished.run_started_at is None
        assert finished.as_dict(now=at)["run_active"] is False
        assert history.get(f"acc-{kind}-run").working_since is None


def test_advancing_footer_without_task_start_preserves_draft(tmp_path):
    """An advancing stale footer cannot activate a queued draft without a start.

    Parameters: tmp_path - isolated tracker directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    now = _now()
    agent = {"token": "run", "kind": "codex", "feature_key": "fk", "active_turn": False,
             "active_started_at": (now - timedelta(minutes=12)).isoformat(),
             "active_completed_at": (now - timedelta(minutes=1)).isoformat()}
    registry = [{"id": "session", "kind": "codex", "tmux_name": "acc-codex-run",
                 "launch_env": {"ACC_FEATURE_KEY": "fk"}}]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    activity = {}
    for at, seconds in ((now, 12), (now + timedelta(seconds=2), 14), (now + timedelta(seconds=2.5), 14)):
        row = build_agent_status_entries(
            {"agents": {"run": agent}}, registry, now=at,
            capture_pane=lambda _: f"• Working ({seconds}s • esc to interrupt)\n› queued follow-up\n",
            tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
            activity_state=activity, work_history=history,
        )[0]
        if at > now:
            assert row.phase == PHASE_DRAFT
            assert row.run_started_at is None
    print(None)


def _antigravity_pane(
    body: str = "",
    *,
    footer: str = "? for shortcuts                                accept-edits · Gemini Neon · high",
    subagents: tuple[str, ...] = (),
) -> str:
    """Build an Antigravity CLI pane capture with an optional subagent tray.

    Parameters: body - text inside the composer after the prompt glyph; footer - bottom shortcut and status row; subagents - subagent tray rows rendered below the composer rule.
    Returns: formatted pane capture text.
    """
    print(f"body={body!r} footer={footer!r} subagents={subagents!r}")
    rule = "─" * 79
    lines = ["● Previous response.", "", rule]
    body_lines = body.splitlines() or [""]
    lines.append(f"> {body_lines[0]}".rstrip())
    for continuation in body_lines[1:]:
        lines.append(f"  {continuation}".rstrip())
    lines.append(rule)
    if subagents:
        lines.extend(subagents)
        lines.append(rule)
    lines.append(footer)
    result = "\n".join(lines) + "\n"
    print(result)
    return result


@pytest.mark.parametrize(
    "placeholder",
    [
        "Accept-edits mode: file edits auto-approved (shift+tab to cycle)",
        "Accept-edits mode: file edits\nauto-approved (shift+tab to cycle)",
        "Auto mode: edits & safe commands auto-approved (shift+tab to cycle)",
        "Plan mode: research & plan only (shift+tab to cycle)",
        "Best-of-N mode: parallel arms, /model to pick models (shift+tab to cycle)",
        "Best-of-N mode: parallel arms,\n/model to pick models (shift+tab to cycle)",
    ],
)
@pytest.mark.parametrize(
    ("subagents", "footer"),
    [
        ((), "? for shortcuts"),
        ((), "? for shortcuts                                accept-edits · Gemini Neon · max"),
        ((), "? for shortcuts                                auto · Gemini Neon · xhigh"),
        ((), "? for shortcuts                                plan · Gemini Neon · minimal"),
        ((), "? for shortcuts                                best-of-n · Gemini Neon · ultra"),
        ((), "? for shortcuts                                default · Gemini Neon"),
        (
            ("  ● Agent(self: ACC Qwen4 Default Maintainer) · Gemini Neon  Editing files · 5m44s",),
            "? for shortcuts                                accept-edits · Gemini Neon · high · 1 subagent(s)",
        ),
        (
            ("  ● Agent(self: ACC Qwen4 Default Maintainer) · Gemini Neon  Test environments risk le",),
            "? for shortcuts                                accept-edits · Gemini Neon · max",
        ),
        (
            (
                "  ● Agent(self: ACC Qwen4 Default Maintainer) · Gemini Neon  Editing files · 5m44s",
                "  ✓ Agent(research: Codebase Explorer) · Gemini Neon  Finished · 1m12s",
            ),
            "? for shortcuts                                plan · Gemini Neon · xhigh · 2 subagent(s)",
        ),
    ],
)
def test_antigravity_mode_placeholders_and_subagent_tray_are_not_drafts(
    placeholder, subagents, footer
):
    """Antigravity mode hints and subagent trays never report as typed drafts.

    Parameters: placeholder - empty-box mode hint; subagents - ruled subagent tray rows; footer - bottom shortcut and status row.
    Returns: None.
    """
    print(f"placeholder={placeholder!r} subagents={subagents!r} footer={footer!r}")
    pane = _antigravity_pane(placeholder, footer=footer, subagents=subagents)
    empty_pane = _antigravity_pane("", footer=footer, subagents=subagents)
    typed_pane = _antigravity_pane("follow-up draft", footer=footer, subagents=subagents)

    assert live_text_box_present(pane) is True
    assert live_text_box_draft_text(pane) == ""
    assert live_text_box_has_draft(pane) is False
    decision = resolve_lifecycle_decision(
        alive=True,
        active_turn=False,
        pane_text=pane,
        last_activity_at=_now() - timedelta(minutes=5),
        pane_write_at=_now() - timedelta(minutes=5),
        now=_now(),
    )
    assert decision.phase == PHASE_DONE
    assert pane_write_fingerprint(pane) == pane_write_fingerprint(empty_pane)
    assert pane_write_fingerprint(typed_pane) == pane_write_fingerprint(empty_pane)
    print(None)


@pytest.mark.parametrize(
    ("subagents", "footer"),
    [
        (
            ("  ● Agent(self: ACC Qwen4 Default Maintainer) · Gemini Neon  Editing files · 5m44s",),
            "? for shortcuts                                accept-edits · Gemini Neon · high · 1 subagent(s)",
        ),
        (
            ("  ● Agent(self: ACC Qwen4 Default Maintainer) · Gemini Neon  Test environments risk le",),
            "? for shortcuts                                accept-edits · Gemini Neon · max",
        ),
        (
            (
                "  ● Agent(self: Fix high latency) · Gemini Neon  Editing · 2m",
                "  ○ Agent(research: Codebase Explorer) · Gemini Neon  Waiting · 1m12s",
            ),
            "? for shortcuts                                accept-edits · Gemini Neon · xhigh · 2 subagent(s)",
        ),
    ],
)
def test_antigravity_real_draft_with_subagent_tray_excludes_tray_rows(subagents, footer):
    """Typing in Antigravity with a subagent tray returns only the typed draft.

    Parameters: subagents - ruled subagent tray rows; footer - bottom shortcut and status row.
    Returns: None.
    """
    print(f"subagents={subagents!r} footer={footer!r}")
    pane = _antigravity_pane("please check the unit file", footer=footer, subagents=subagents)

    assert live_text_box_present(pane) is True
    assert live_text_box_draft_text(pane) == "please check the unit file"
    assert live_text_box_has_draft(pane) is True
    decision = resolve_lifecycle_decision(
        alive=True,
        active_turn=False,
        pane_text=pane,
        last_activity_at=_now() - timedelta(minutes=5),
        pane_write_at=_now() - timedelta(minutes=5),
        now=_now(),
    )
    assert decision.phase == PHASE_DRAFT
    print(None)


@pytest.mark.parametrize(
    "typed",
    [
        "Accept-edits mode: file edits auto-approved (shift+tab to cycle) extra",
        "Auto mode: edits & safe commands auto-approved (shift+tab to cycle) now",
        "Plan mode: research & plan only (shift+tab to cycle) please",
        "Best-of-N mode: parallel arms, /model to pick models (shift+tab to cycle)!",
    ],
)
def test_antigravity_mode_placeholder_prefix_with_extra_text_stays_draft(typed):
    """Typed text extending an Antigravity mode placeholder stays a real draft.

    Parameters: typed - user text starting with a mode placeholder.
    Returns: None.
    """
    print(f"typed={typed!r}")
    pane = _antigravity_pane(
        typed,
        footer="? for shortcuts                                accept-edits · Gemini Neon · max",
    )

    assert live_text_box_present(pane) is True
    assert live_text_box_draft_text(pane) == typed
    assert live_text_box_has_draft(pane) is True
    print(None)


def test_antigravity_unruled_agent_row_and_unknown_below_rule_do_not_invent_draft():
    """Unruled agent transcript rows and unknown rows below a rule never fabricate drafts.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    unruled = "Some transcript line\n  ● Agent(self: Foo) · Gemini Neon  Done\n"
    assert live_text_box_present(unruled) is False
    assert live_text_box_draft_text(unruled) == ""
    assert live_text_box_has_draft(unruled) is False

    rule = "─" * 79
    unknown_widget = (
        f"{rule}\n"
        "> Accept-edits mode: file edits auto-approved (shift+tab to cycle)\n"
        f"{rule}\n"
        "  Some unexpected status notice below the rule\n"
        f"{rule}\n"
        "? for shortcuts\n"
    )
    assert live_text_box_draft_text(unknown_widget) == ""
    assert live_text_box_has_draft(unknown_widget) is False
    print(None)
