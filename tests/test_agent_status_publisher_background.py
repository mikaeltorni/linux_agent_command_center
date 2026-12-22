"""test_agent_status_publisher checks: background scenarios (split from tests/test_agent_status_publisher.py)."""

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


def test_background_status_publisher_keeps_polling_while_monitor_is_busy(monkeypatch):
    """The main thread can wait on a slow scan while drafts publish and recover.

    Parameters: monkeypatch - replace the public tick with a recovery observer.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import threading

    observed = threading.Event()
    calls = []
    state = {"agents": {}}
    rows = [{"tmux_name": "acc-test"}]

    def publish(received_state, received_rows, **options):
        """Observe continued ticks after a transient failure.

        Parameters: received_state - fixture state; received_rows - registry;
            options - cached optional rates passed by the worker.
        Returns: None.
        """
        print(f"received_state={object.__repr__(received_state)} received_rows={object.__repr__(received_rows)} options={options}")
        assert received_state is state
        assert received_rows is rows
        calls.append(1)
        if len(calls) == 1:
            raise OSError("temporary snapshot failure")
        observed.set()
        print(None)

    monkeypatch.setattr(publisher, "publish_agent_status_tick", publish)
    with publisher.background_status_publisher(lambda: state, lambda: rows) as worker:
        assert observed.wait(1.0), "status polling waited for the main monitor"
        assert worker.is_alive()
    assert not worker.is_alive()
    assert len(calls) >= 2
    print(None)


def test_effort_poll_saves_changes_while_dashboard_tick_is_blocked(tmp_path, monkeypatch):
    """Persist consecutive pane selections on schedule while publication waits.

    Parameters: tmp_path - isolated tracker state; monkeypatch - runtime overrides.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import threading
    import time
    import tracker_sessions

    name = "acc-codex-effort-poll"
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="codex", project_path=str(tmp_path), project_name="repo", summary="Effort poll",
        tmux_name=name, session_id="poll", launch_command=["codex"], root=tmp_path,
    )
    entered = threading.Event()
    release = threading.Event()
    hotkey_selection = ["medium"]

    def blocked_tick(state, rows, **options):
        """Hold dashboard publication until the two independent polls finish.

        Parameters: state - tracker state; rows - registry; options - tick parameters.
        Returns: an empty dashboard snapshot.
        """
        print(f"state={state} rows={rows} options={options}")
        entered.set()
        release.wait(8.0)
        result = {"entries": []}
        print(result)
        return result

    monkeypatch.setattr(publisher, "publish_agent_status_tick", blocked_tick)
    monkeypatch.setattr(publisher, "list_live_acc_tmux_names", lambda rows: [name])
    monkeypatch.setattr(
        publisher, "capture_pane_tail",
        lambda *_args, **_kwargs: f"› Ask Codex to do anything\n\n  GPT-6.2-Sol {hotkey_selection[0]}\n",
    )
    with publisher.background_status_publisher(
            lambda: {"agents": {}}, tracker_sessions.list_sessions, startup_grace=0.0):
        try:
            assert entered.wait(1.0), "the dashboard did not start"
            for effort in ("medium", "high"):
                hotkey_selection[0] = effort
                deadline = time.monotonic() + 3.5
                while time.monotonic() < deadline:
                    current = tracker_sessions.list_sessions(root=tmp_path)[0]
                    if current.get("observed_reasoning_effort") == effort:
                        break
                    time.sleep(0.05)
                else:
                    pytest.fail(f"{effort} was not saved while the dashboard was blocked")
        finally:
            release.set()
    print(None)


def test_draft_latency_through_isolated_tmux_and_publisher(monkeypatch, tmp_path):
    """Real pane keystrokes reach snapshots and outline dispatch within a second.

    Parameters: monkeypatch - isolate external dependencies; tmp_path - fixture files.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import shutil
    import subprocess
    import threading
    import time
    import stale_pane_monitor

    if not shutil.which("tmux"):
        pytest.skip("tmux required for isolated terminal integration")
    socket = str(tmp_path / "tmux.sock")
    editor = tmp_path / "editor.py"
    editor.write_text(
        "import os, tty\n"
        "tty.setraw(0)\n"
        "body = ''\n"
        "while True:\n"
        "    os.write(1, ('\\r\\x1b[2K› ' + (body or 'Ask Codex to do anything')).encode())\n"
        "    key = os.read(0, 1)\n"
        "    body = '' if key == b'\\x7f' else body + key.decode()\n"
    )
    run = subprocess.run

    def isolated_run(argv, **kwargs):
        """Route tmux probes only to this test's private background server."""
        if argv[0] == "tmux":
            argv = ["tmux", "-S", socket, *argv[1:]]
        return run(argv, **kwargs)

    monkeypatch.setattr(stale_pane_monitor.subprocess, "run", isolated_run)
    ready = threading.Event()
    expected = [PHASE_DONE]
    observed = []

    class Outline:
        """Capture the final outline protocol input without opening windows."""
        def sync(self, **kwargs):
            """Signal only after the expected phase reaches the outline boundary."""
            if kwargs["phases"].get("acc-latency") == expected[0]:
                observed.append(expected[0])
                ready.set()
            return {}

    original_publish = publisher.publish_agent_status_tick
    def publish(state, registry, **options):
        """Exercise the real publisher with its destination and GUI isolated.

        Parameters: state - tracker state; registry - live fixture rows;
            options - optional cached rate rows forwarded by the worker.
        Returns: the written status snapshot.
        """
        print(f"state={object.__repr__(state)} registry={object.__repr__(registry)} options={options}")
        result = original_publish(
            state, registry, state_dir=tmp_path, outline_sync=Outline(),
            activity_state=activity, **options,
        )
        print(result)
        return result

    monkeypatch.setattr(publisher, "publish_agent_status_tick", publish)
    activity = {}
    registry = [{"tmux_name": f"acc-closed-{i}"} for i in range(1200)]
    registry.append({"tmux_name": "acc-latency", "id": "latency"})
    latencies = []
    try:
        isolated_run(
            ["tmux", "-f", "/dev/null", "new-session", "-d", "-s", "acc-latency",
             "-x", "80", "-y", "24", "python3", str(editor)], check=True,
        )
        # Seed only after the fake TUI is ready; its initial screen paint is
        # genuine output and otherwise introduces an unrelated activity grace.
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            pane = isolated_run(
                ["tmux", "capture-pane", "-p", "-t", "acc-latency"],
                capture_output=True, text=True, check=True,
            ).stdout
            if "› Ask Codex to do anything" in pane:
                break
            time.sleep(0.01)
        else:
            pytest.fail("isolated composer did not start")
        with publisher.background_status_publisher(lambda: {"agents": {}}, lambda: registry):
            assert ready.wait(2), "initial empty composer was not published"
            for key, phase in [("x", PHASE_DRAFT), ("BSpace", PHASE_DONE)]:
                expected[0] = phase
                ready.clear()
                started = time.monotonic()
                isolated_run(["tmux", "send-keys", "-t", "acc-latency", key], check=True)
                assert ready.wait(1), "keystroke waited for a slow monitor scan"
                latencies.append(time.monotonic() - started)
                snapshot = read_status_snapshot(tmp_path / "agent_status_snapshot.json")
                assert snapshot["by_tmux"]["acc-latency"]["phase"] == phase
        assert observed[0] == PHASE_DONE
        print("tmux input to snapshot/outline latency ms:", [round(v * 1000, 1) for v in latencies])
    finally:
        run(["tmux", "-S", socket, "kill-server"], capture_output=True, check=False)
    print(None)
