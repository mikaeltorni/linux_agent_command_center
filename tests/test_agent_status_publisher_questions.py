"""test_agent_status_publisher checks: questions scenarios (split from tests/test_agent_status_publisher.py)."""

from __future__ import annotations
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock
import pytest
import agent_status_publisher as publisher
from agent_phase_resolve import PHASE_ATTN, PHASE_DONE, PHASE_DRAFT, PHASE_INTERRUPTED, PHASE_RUNNING, PHASE_STOPPED, codex_footer_elapsed_seconds, live_text_box_draft_text, live_text_box_has_draft, live_text_box_present, pane_has_active_goal, pane_turn_completed, pane_turn_in_progress, resolve_lifecycle_decision, resolve_lifecycle_phase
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


@pytest.mark.parametrize("kind", ["vibe", "antigravity"])
def test_question_picker_publishes_attention_and_speaks_once(tmp_path, monkeypatch, kind):
    """Publish and speak for the terminal blocked at a native question picker.

    Parameters: tmp_path - isolated tracker state; monkeypatch - command and environment fixture; kind - harness under test.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} kind={kind}")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CLARIFY_VOICE", "test-voice")
    monkeypatch.setenv("TMUX", "/tmp/example/default,100,1")
    monkeypatch.setenv("TMUX_PANE", "%8")
    monkeypatch.setenv("WINDOWID", "123456")
    spawn = MagicMock()
    pane_lookup = MagicMock(side_effect=[
        publisher.subprocess.CompletedProcess([], 0, stdout="%37\n"),
        publisher.subprocess.CompletedProcess([], 1, stdout=""),
    ])
    monkeypatch.setattr(publisher, "subprocess", MagicMock(wraps=publisher.subprocess, Popen=spawn, run=pane_lookup))
    names = [f"acc-{kind}-question", f"acc-{kind}-sibling"]
    question = VIBE_PICKER if kind == "vibe" else ANTIGRAVITY_PICKER
    if kind == "antigravity":
        monkeypatch.setattr(publisher, "read_launch_status", lambda *args, **kwargs: {"state": "working"})
    now = _now()
    project = str(tmp_path)
    registry = [
        {"id": name, "kind": kind, "tmux_name": name, "project_name": "Sample",
         "project_path": project, "launch_env": {"ACC_FEATURE_KEY": name}}
        for name in names
    ]
    state = {"agents": {
        name: {"token": name, "kind": kind, "feature_key": name, "active_turn": True,
               "active_started_at": now.isoformat()}
        for name in names
    }}
    work = "• Working (42s • esc to interrupt)\n"
    activity = {}
    cases = [
        (work, PHASE_RUNNING, 0, False),
        (question, PHASE_ATTN, 1, False),
        (question.replace("Enter select", "Enter submit"), PHASE_ATTN, 1, False),
        (None, PHASE_ATTN, 1, False),
        (question, PHASE_ATTN, 1, True),
        (work, PHASE_RUNNING, 1, False),
        (question.replace("esc Skip", "esc Skip · ctrl+r Review"), PHASE_ATTN, 2, False),
        (work + "Question 1/1: Continue?", PHASE_RUNNING, 2, False),
    ]
    for seconds, (pane, phase, speech_count, restart) in enumerate(cases):
        if restart:
            activity = {}
        snapshot = publish_agent_status_tick(
            state, registry, now=now + timedelta(seconds=seconds * 20),
            capture_pane=lambda name: pane if name == names[0] else work,
            tmux_has_session=lambda name: name in names, state_dir=tmp_path,
            apply_outlines=False, activity_state=activity, rate_limit_status={},
        )
        waiting = snapshot["by_tmux"][names[0]]
        assert waiting["phase"] == phase, (seconds, waiting)
        assert waiting["active_turn"] is True
        assert snapshot["by_tmux"][names[1]]["phase"] == PHASE_RUNNING
        assert spawn.call_count == speech_count
        bar = json.loads((tmp_path / "model_status_bar.json").read_text())
        provider = next(group for group in bar["providers"] if group["kind"] == kind)
        tiles = {tile["tmux_name"]: tile for tile in provider["agents"]}
        assert tiles[names[0]]["phase"] == phase
        assert tiles[names[1]]["phase"] == PHASE_RUNNING
        if phase == PHASE_ATTN:
            assert tiles[names[0]]["phase_reason"] == "awaiting-user-answer"
            assert waiting["phase_reason"] == "awaiting-user-answer"
            assert waiting["run_active"] is False
    assert_question_speech(spawn, pane_lookup, names[0], project)
    print(None)


def test_vibe_questions_respect_quiet_launch_and_prevent_false_finish(tmp_path, monkeypatch):
    """Hold completion while a quiet Vibe session still awaits an answer.

    Parameters: tmp_path - isolated tracker state; monkeypatch - command and environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    spawn = MagicMock()
    monkeypatch.setattr(publisher, "subprocess", MagicMock(wraps=publisher.subprocess, Popen=spawn))
    name = "acc-vibe-quiet"
    now = _now()
    registry = [{"id": "quiet", "kind": "vibe", "tmux_name": name,
                 "launch_env": {"ATTS_SUPPRESS_ANNOUNCEMENTS": "1"}}]
    activity = {}
    for seconds, (pane, phase) in enumerate([
        ("• Working (17s • esc to interrupt)\n", PHASE_RUNNING),
        ("■ Asking 1 question\n⠋ User input required… (20s Esc/Ctrl+C to interrupt)\n", PHASE_ATTN),
        ("■ Asking 1 question\n⠋ User input required… (20s Esc/Ctrl+C to interrupt)\n", PHASE_ATTN),
        (VIBE_PICKER + "▾ Answered\n⠋ Generating… (2m52s Esc/Ctrl+C to interrupt)\n", PHASE_RUNNING),
        ("■ Asking 1 question\n⠋ Working… (55s Esc/Ctrl+C to interrupt)\n", PHASE_RUNNING),
    ]):
        snapshot = publish_agent_status_tick(
            {"agents": {}}, registry, now=now + timedelta(seconds=seconds * 20),
            capture_pane=lambda _: pane, tmux_has_session=lambda _: True, state_dir=tmp_path,
            apply_outlines=False, activity_state=activity, rate_limit_status={},
        )
        assert snapshot["by_tmux"][name]["phase"] == phase, (seconds, snapshot["by_tmux"][name])
        spawn.assert_not_called()
    print(None)


@pytest.mark.parametrize(
    ("kind", "question"),
    [
        ("vibe", "■ Asking 1 question\n⠋ User input required… (20s Esc/Ctrl+C to interrupt)\n│ Enter select  Esc cancel │"),
        ("codex", "Question 1/1\n  1. Keep the current design\n  2. Use a new design\nenter to submit answer | tab to add notes"),
    ],
)
def test_terminal_clock_freezes_through_question_and_resumes_without_wait(tmp_path, monkeypatch, kind, question):
    """Freeze the published terminal clock through capture loss and publisher restart.

    Parameters: tmp_path - isolated tracker state; monkeypatch - notification stub;
        kind - harness name; question - native question-picker chrome.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} kind={kind} question={question}")
    from kitty_outline import build_frame_age_line
    from kitty_outline_helper import OutlineHelperApp

    monkeypatch.setattr(publisher, "announce_terminal_question", MagicMock())
    now = _now()
    name = f"acc-{kind}-question-clock"
    rows = [{"id": name, "kind": kind, "tmux_name": name,
             "launch_env": {"ACC_FEATURE_KEY": name}}]
    state = {"agents": {name: {
        "token": name, "kind": kind, "feature_key": name, "active_turn": True,
        "active_started_at": now.isoformat(),
    }}}
    work = "• Working (8s • esc to interrupt)"
    activity = {}
    app = object.__new__(OutlineHelperApp)
    app._ages = {}
    app.frames = {}
    cases = (
        (10, work, "0:10", True, False),
        (20, question, "0:20", False, False),
        (90, None, "0:20", False, False),
        (120, question, "0:20", False, True),
        (180, work, "0:20", True, False),
        (200, work, "0:40", True, False),
    )
    for elapsed, pane, expect, running, restarted in cases:
        if restarted:
            activity = {}
        at = now + timedelta(seconds=elapsed)
        snapshot = publish_agent_status_tick(
            state, rows, now=at, capture_pane=lambda _: pane,
            tmux_has_session=lambda _: True, state_dir=tmp_path,
            apply_outlines=False, activity_state=activity, rate_limit_status={},
        )
        row = snapshot["by_tmux"][name]
        assert row["run_active"] is running, (kind, elapsed, row)
        ages = activity_ages_for_entries([row])
        app._handle_age(build_frame_age_line(name, ages[name]).split())
        assert app._ages[name].text(at.timestamp()) == expect, (kind, elapsed, row)
        if not running:
            assert app._ages[name].text(at.timestamp() + 3600) == expect
    print(None)


@pytest.mark.parametrize("footer", [
    "tab to amend · ctrl+x r to report unwanted prompt · esc to cancel",
    "Esc to cancel · Tab to amend",
])
def test_claude_permission_prompt_shows_until_it_closes(tmp_path, monkeypatch, footer):
    """Publish a Claude permission prompt as awaiting an answer only while it is open.

    Parameters: tmp_path - isolated tracker state; monkeypatch - environment fixture; footer - prompt shortcut line.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} footer={footer}")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    spawn = MagicMock()
    monkeypatch.setattr(publisher, "subprocess", MagicMock(wraps=publisher.subprocess, Popen=spawn))
    monkeypatch.setattr(publisher.shutil, "which", lambda _name: "/usr/bin/agent-tts")
    project = tmp_path / "sample_project"
    now = _now()
    name = "acc-claude-permission"
    registry = [{"id": name, "kind": "claude", "tmux_name": name, "project_name": "Sample project",
                 "project_path": str(project), "launch_env": {"ACC_FEATURE_KEY": name}}]
    state = {"agents": {name: {
        "token": name, "kind": "claude", "feature_key": name, "active_turn": True,
        "active_started_at": now.isoformat(),
    }}}
    prompt = (
        " This shell -c script runs rm and could not be checked\n{notice}\n"
        " Do you want to proceed?\n ❯ 1. Yes\n   2. No\n ↑ 12 more lines\n " + footer + "\n\n"
    )
    countdown = " ⚠ Claude Code will automatically block this request in 0:11, to avoid holding up an unattended session"
    working = _claude_working_pane("● Smooshing… (4m 45s · ↓ 11.7k tokens)")
    quoted = _claude_working_pane(f"● {footer}\n● Smooshing… (4m 50s · ↓ 11.9k tokens)")
    activity = {}
    for seconds, (pane, waiting) in enumerate([
        (working, False), (prompt.format(notice=""), True), (prompt.format(notice=countdown), True),
        (None, True), (working, False), (quoted, False),
    ]):
        snapshot = publish_agent_status_tick(
            state, registry, now=now + timedelta(seconds=seconds), capture_pane=lambda _: pane,
            tmux_has_session=lambda _: True, state_dir=tmp_path, apply_outlines=False,
            activity_state=activity, rate_limit_status={},
        )
        row = snapshot["by_tmux"][name]
        assert (row["phase_reason"] == "awaiting-user-answer") is waiting, (seconds, row)
        assert (row["phase"] == PHASE_ATTN) is waiting, (seconds, row)
        bar = json.loads((tmp_path / "model_status_bar.json").read_text())
        tiles = [tile for group in bar["providers"] for tile in group["agents"] if tile["tmux_name"] == name]
        assert [tile["phase"] == PHASE_ATTN for tile in tiles] == [waiting], (seconds, tiles)
    commands = [call.args[0] for call in spawn.call_args_list if call.args[0][1:2] == ["clarify"]]
    assert len(commands) == 1, "one open prompt speaks once across redraws and failed captures"
    # The hook names the folder; the same words let the engine drop its repeat.
    assert commands[0][commands[0].index("--project-name") + 1] == "sample_project"
    print(None)


@pytest.mark.parametrize("active, spoken", [(False, 0), (True, 1)], ids=["idle-menu", "turn-prompt"])
def test_claude_prompt_speaks_only_during_a_turn(tmp_path, monkeypatch, active, spoken):
    """Stay silent for a menu the user opened while Claude was idle.

    Parameters: tmp_path - isolated tracker state; monkeypatch - environment fixture;
        active - whether a turn is running; spoken - expected announcements.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} active={active} spoken={spoken}")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    speak = MagicMock()
    monkeypatch.setattr(publisher, "announce_terminal_question", speak)
    now = _now()
    name = "acc-claude-menu"
    registry = [{"id": name, "kind": "claude", "tmux_name": name, "launch_env": {"ACC_FEATURE_KEY": name}}]
    state = {"agents": {name: {
        "token": name, "kind": "claude", "feature_key": name, "active_turn": active,
        "active_started_at": now.isoformat(),
    }}}
    menu = " Select model\n\n ❯ 1. Opus\n   2. Sonnet\n\n Enter to confirm · Esc to cancel\n"
    idle = f"✻ Cooked for 3m 56s · done 1:37 AM\n\n{'─' * 60}\n❯ \n{'─' * 60}\n  Opus 5.6\n"
    first = _claude_working_pane("✻ Smooshing… (4m 45s · ↓ 11.7k tokens)") if active else idle
    activity = {}
    for seconds, pane in enumerate((first, menu, menu)):
        snapshot = publish_agent_status_tick(
            state, registry, now=now + timedelta(seconds=seconds), capture_pane=lambda _: pane,
            tmux_has_session=lambda _: True, state_dir=tmp_path, apply_outlines=False,
            activity_state=activity, rate_limit_status={},
        )
    assert snapshot["by_tmux"][name]["phase_reason"] == "awaiting-user-answer"
    assert speak.call_count == spoken
    print(None)
