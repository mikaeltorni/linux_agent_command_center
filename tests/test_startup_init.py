"""Public status regressions for new windows awaiting their first task."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from acc_model_status_bar import build_model_status_payload, format_agent_phase_label
from agent_status_publisher import publish_agent_status_tick
from kitty_outline import resolve_outline_color


@pytest.mark.parametrize("pane", [
    "", "Reading project instructions\n", "› Ask Codex to do anything\n",
    "• Working (1s • esc to interrupt)\n› \n",
])
def test_startup_waits_for_native_start(tmp_path, monkeypatch, pane):
    """Publish INIT until a native task starts, then preserve run and finish.

    Parameters: tmp_path - isolated state directory; monkeypatch - injected dependencies;
        pane - initial terminal output before the native start event.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} pane={pane}")
    now = datetime(2026, 10, 8, 12, tzinfo=timezone.utc)
    monkeypatch.setattr("agent_status_publisher.list_acc_tmux_session_starts", lambda: {"acc-init": now})
    agent = {"token": "token", "kind": "codex", "feature_key": "feature", "active_turn": False}
    state = {"agents": {"token": agent}}
    registry = [{"id": "init", "kind": "codex", "tmux_name": "acc-init",
                 "launch_env": {"CODEX_AGENT_FEATURE_KEY": "feature"}}]
    monkeypatch.setenv("ACC_CLI_WINDOW_ENV_FILE", str(tmp_path / "env"))
    monkeypatch.setenv("ACC_CLI_WINDOW_DONE", "")
    activity = {}
    syncer = MagicMock()

    def sample(seconds, text):
        """Publish one isolated monitor tick and verify the model phase label.

        Parameters: seconds - offset from launch; text - visible pane capture.
        Returns: the published row and provider model row.
        """
        print(f"seconds={seconds} text={text}")
        instant = now + timedelta(seconds=seconds)
        snapshot = publish_agent_status_tick(
            state, registry, now=instant, capture_pane=lambda _: text,
            tmux_has_session=lambda _: True, state_dir=tmp_path,
            activity_state=activity, outline_sync=syncer, rate_limit_status={},
        )
        row = snapshot["by_tmux"]["acc-init"]
        provider = build_model_status_payload([row], registry, now=instant)["providers"][0]
        result = row, provider
        print(result)
        return result

    for seconds in (0, 1, 20):
        row, provider = sample(seconds, pane)
        assert row["phase"] == "INIT"
        assert row["run_started_at"] == ""
        assert row["run_active"] is False
        assert row["ready_completed_at"] == ""
        assert syncer.sync.call_args.kwargs["phases"] == {"acc-init": "INIT"}
        assert syncer.sync.call_args.kwargs["completion_ids"] == {}
        assert format_agent_phase_label(provider["agents"][0], now=now) == "INIT"
        assert provider["running"] == 0
        assert not (tmp_path / "env").exists() or "acc-init" not in (tmp_path / "env").read_text()
    started = now + timedelta(seconds=21)
    agent.update(active_turn=True, active_started_at=started.isoformat(), active_turn_id="turn")
    row, provider = sample(21, "• Working (1s • esc to interrupt)\n› \n")
    assert row["phase"] == "RUNNING"
    assert row["run_active"] is True
    assert row["run_started_at"] == started.isoformat()
    assert provider["running"] == 1
    ended = now + timedelta(seconds=25)
    agent.update(active_turn=False, active_completed_at=ended.isoformat())
    row, _ = sample(25, "Worked for 4s · 1:34 AM\n› Ask Codex to do anything\n")
    assert row["phase"] == "DONE"
    assert row["run_active"] is False
    assert row["ready_completed_at"] == ended.isoformat()
    row, _ = sample(40, "› Ask Codex to do anything\n")
    assert row["phase"] == "DONE"
    assert row["run_active"] is False
    assert row["ready_completed_at"] == ended.isoformat()
    print(None)


def test_init_color():
    """Use the neutral initialization color while keeping focus and rate cues.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert resolve_outline_color(None, "INIT").hex_rgb == "7f8ea3"
    assert resolve_outline_color(None, "INIT", focused=True).hex_rgb == "00ffe6"
    assert resolve_outline_color(None, "INIT", rate_limited=True).hex_rgb == "f472b6"
    print(None)
