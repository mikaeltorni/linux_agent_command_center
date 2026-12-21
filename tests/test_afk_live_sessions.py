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
