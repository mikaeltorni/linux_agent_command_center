"""AFK cards and counts while tracker and taskbar publications overlap."""

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from test_afk_indicator_common import _load_afk_module, isolate_display_session


def test_afk_live_session_refresh(tmp_path, monkeypatch):
    """Show newly running agents alongside retries, then honor a newer finish.

    Parameters: tmp_path - isolated publications; monkeypatch - desktop and clock isolation.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    module = _load_afk_module("afk_live_sessions")
    canvas, window = MagicMock(), MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=lambda: window, Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda **kw: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    now = datetime.now(timezone.utc)
    active = dict(tmux_name="acc-current", kind="codex", title="Current task", phase="RUNNING", run_active=True)
    other = dict(active, tmux_name="acc-other", title="Other task", kind="antigravity",
                 run_active=False, workflow={"interaction": {"state": "active"}})
    retry = dict(title="Retry task", phase="RATE", queued_reset_at=(now + timedelta(minutes=5)).isoformat())
    done = dict(active, phase="DONE", run_active=False)
    bar = dict(total_running=2, lifecycle_observed_at=now.isoformat(), providers=[dict(agents=[active, other])])
    (tmp_path / "model_status_bar.json").write_text(json.dumps(bar))
    for offset, entries, count in [(-1, [done, retry], 2), (0, [done], 2), (1, [done, retry], 0)]:
        canvas.reset_mock()
        stamp = (now + timedelta(seconds=offset)).isoformat()
        status = dict(updated_at=stamp, entries=entries, by_note_id={"current": done})
        (tmp_path / "agent_status_snapshot.json").write_text(json.dumps(status))
        module.watch()
        texts = [call.kwargs.get("text", "") for call in canvas.create_text.call_args_list]
        for title in ("Current task", "Other task"):
            assert texts.count(title) == int(count > 0), (offset, title)
        assert texts.count("Retry task") == int(retry in entries), offset
        assert any(str(text).startswith(f"{count} running |") for text in texts), offset
    print(None)


def test_claude_dashboard_requires_work_for_account_countdown():
    """Only real work and scheduled Claude retries get cards on an exhausted account.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from acc_afk_format import dashboard_entries
    from agent_status_publisher import build_agent_status_entries, build_status_snapshot
    from test_agent_status_publisher_common import _claude_pane, _claude_working_pane

    now = datetime(2026, 12, 28, 10, tzinfo=timezone.utc)
    status = {"clis": {"claude_code": {"enabled": True, "available": True, "windows": [
        {"label": "week", "used_percent": 100, "resets_at": (now + timedelta(days=3)).timestamp()},
    ]}}}
    panes = {
        "acc-idle": _claude_pane(),
        "acc-paused": ("∷ Goal paused · usage limit reached · continues automatically when it resets\n"
                   "  ⎿  You've hit your 5-hour limit · resets 8:30pm (Europe/Helsinki)\n"
                   + _claude_pane()),
        "acc-retry": _claude_pane() + "  Continuing automatically at 11am (UTC) · esc to cancel\n",
        "acc-working": _claude_working_pane("✻ Working… (52s · ↓ 1.0k tokens)"),
    }
    registry = [{"id": name, "kind": "claude", "tmux_name": name} for name in panes]
    activity = {}
    for offset in (0, 5, 10):
        if offset == 5:
            panes["acc-working"] = "• Rate limit reached\n› \n"
            panes["acc-retry"] = _claude_pane()
        elif offset == 10:
            panes = dict.fromkeys(panes, "Historical output\n")
        at = now + timedelta(seconds=offset)
        entries = build_agent_status_entries(
            {"agents": {}}, registry, now=at, capture_pane=panes.get,
            tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
            rate_limit_status=status, activity_state=activity,
        )
        snapshot = build_status_snapshot(entries, now=at)
        visible = {row["tmux_name"]: wait for row, wait in dashboard_entries(snapshot, at)}
        assert visible == ({"acc-retry": 3600, "acc-working": 259200} if offset == 0 else {}), offset
        for name in ("acc-idle", "acc-paused"):
            row = snapshot["by_tmux"][name]
            assert row["provider_exhausted"] and not row["queued_reset_at"]
    print(None)
