"""test_afk_indicator checks: workflow scenarios (split from tests/test_afk_indicator.py)."""

import json
import os
import subprocess
import sys
from pathlib import Path
import pytest

from test_afk_indicator_common import (
    SCRIPT,
    _ManualCanvas,
    _ManualWindow,
    _bg_canvas_spy,
    _load_afk_module,
    _load_indicator_with_stubbed_tk,
    _status_launcher,
    isolate_display_session,
)


def test_watcher_shows_workflow_progress_and_estimated_time(monkeypatch, tmp_path):
    """Show published workflow progress and estimates for running sessions.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_progress", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1100
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex", "task_time_estimate": {"status": "estimated", "remaining_seconds": 720}},
        {"tmux_name": "acc-two", "phase": "RUNNING", "kind": "codex"}]}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers": [{"agents": [
        {"tmux_name": "acc-one", "workspace": 2, "workflow": {"available": True, "label": "Write code", "completed": 3, "total": 8, "fraction": 0.375}},
        {"tmux_name": "acc-two", "workspace": 2, "workflow": {"available": False, "label": "Awaiting plan"}}]}]}))
    module.watch()
    texts = " ".join(str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    for expected in ("Write code", "3 / 8", "12m", "Awaiting plan", "~est"):
        assert expected.lower() in texts.lower(), (expected, texts)
    print(None)


def test_progress_rejects_unusable_published_estimates():
    """Avoid presenting malformed or unavailable values as real estimates.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    spec = importlib.util.spec_from_file_location("afk_bad_progress", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for row in ({}, {"workflow": {"available": True, "label": "Plan", "completed": 5, "total": 0}, "task_time_estimate": {"status": "estimated", "remaining_seconds": -4}}, {"task_time_estimate": {"status": "estimating", "remaining_seconds": 90}}):
        label, fraction, estimate = module.session_progress(row)
        assert fraction is None and estimate == "Estimating time", row
    for seconds, expected in ((60, "~1m left"), (60.25, "~2m left"), (3599.5, "~1h 0m left")):
        row = {"task_time_estimate": {"status": "estimated", "remaining_seconds": seconds}}
        assert module.session_progress(row)[2] == expected, row
    print(None)


def test_afk_workflow_bar_matches_terminal_segments(monkeypatch, tmp_path):
    """Render phase-colored, active and pending segments across a wider bar.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_segments", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1100
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"tmux_name":"running", "phase":"RUNNING"}]}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers":[{"agents":[{"tmux_name":"running", "workspace":1, "workflow":{"available":True, "label":"Write code", "completed":2, "total":4, "segments":[
        {"phase":"Establish worktree", "status":"complete"}, {"phase":"Plan", "status":"complete"}, {"phase":"Write code", "status":"in_progress"}, {"phase":"Write documentation", "status":"pending"}]}}]}]}))
    module.watch()
    rectangles = canvas.create_rectangle.call_args_list
    fills = {call.kwargs.get("fill") for call in rectangles}
    assert {"#5ca8ff", "#ae81ff", "#37d3be", "#605241"}.issubset(fills), fills
    bars = [call for call in rectangles if call.kwargs.get("fill") in {"#5ca8ff", "#ae81ff", "#37d3be", "#605241"}]
    assert all(call.args[3] - call.args[1] >= 8 for call in bars)
    print(None)


def test_afk_shows_neutral_bar_while_plan_is_unavailable(monkeypatch, tmp_path):
    """Show a neutral workflow track while an active session awaits its plan.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_awaiting_plan", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1100
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries":[{"tmux_name":"running", "phase":"RUNNING"}]}))
    module.watch()
    tracks = [call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") == "#303440"]
    assert len(tracks) == 1 and tracks[0].args[2] - tracks[0].args[0] > 300
    print(None)


def test_afk_bar_distinguishes_phase_and_feature_boundaries(monkeypatch, tmp_path):
    """Use larger gaps between phases than between consolidated code stages.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_bar_spacing", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries":[{"tmux_name":"running", "phase":"RUNNING"}]}))
    workflow = {"available":True, "label":"Write code", "completed":1, "total":4, "segments":[
        {"phase":"Write code", "stage":"3.1", "status":"complete"},
        {"phase":"Write code", "stage":"3.2", "status":"in_progress"},
        {"phase":"Write code", "stage":"3.3", "status":"pending"},
        {"phase":"Write documentation", "status":"pending"}]}
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers":[{"agents":[{"tmux_name":"running", "workflow":workflow}]}]}))
    module.watch()
    bars = [call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") in {"#37d3be", "#206065", "#605241"}]
    gaps = [bars[index + 1].args[0] - bars[index].args[2] for index in range(len(bars) - 1)]
    assert len(bars) == 4 and gaps == [2, 2, 7], gaps
    print(None)


def test_dense_workflow_segments_remain_inside_track():
    """Keep every dense-plan block within a narrow available bar.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    spec = importlib.util.spec_from_file_location("afk_dense_segments", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    workflow = {"segments": [{"phase":"Write code", "feature": f"F{i}", "status":"pending"} for i in range(50)]}
    for width in (20, 100, 500):
        blocks = module.workflow_segments(workflow, width)
        assert len(blocks) == 50, width
        assert all(0 <= start <= end <= width for start, end, color in blocks), width
    print(None)


def test_progress_fills_card_and_details_align_right(monkeypatch, tmp_path):
    """Use the full card as a progress field with right-aligned details.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_full_card", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"tmux_name": "agent", "phase": "RUNNING", "task_time_estimate": {"status": "estimated", "remaining_seconds": 720}}]}))
    workflow = {"available": True, "label": "Write code", "completed": 1, "total": 2, "segments": [{"phase": "Plan", "status": "complete"}, {"phase": "Write code", "status": "in_progress"}]}
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers": [{"agents": [{"tmux_name": "agent", "workflow": workflow}]}]}))
    module.watch()
    card = next(call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") == "#142235")
    fields = [call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("tags") == "progress-field"]
    assert len(fields) == 2
    assert all(call.args[1] == card.args[1] and call.args[3] == card.args[3] for call in fields), fields
    assert fields[0].args[0] == card.args[0] and fields[-1].args[2] == card.args[2], fields
    details = [call for call in canvas.create_text.call_args_list
               if call.kwargs.get("anchor") == "ne" and "12m" in str(call.kwargs.get("text", ""))]
    assert len(details) == 1, details
    # The workflow status moved to the same row (y+95), left-aligned next to the estimate.
    status = [call for call in canvas.create_text.call_args_list
              if call.kwargs.get("anchor") == "nw" and "Write code" in str(call.kwargs.get("text", ""))]
    assert len(status) == 1 and status[0].args[1] == details[0].args[1], (status, details)
    print(None)

def test_afk_cards_omit_stage_descriptions_and_keep_uniform_height(monkeypatch, tmp_path):
    """Omit workflow stage description lines from AFK cards while keeping prompt and uniform height.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_stage_text", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"tmux_name": "staged", "phase": "RUNNING"},
        {"tmux_name": "plain", "phase": "RUNNING"},
    ]}))
    workflow = {"available": True, "label": "3.2 Write code · 1 out of 3", "completed": 1, "total": 3, "segments": [
        {"phase": "Investigate", "status": "complete", "label": "Investigate",
         "description": "Inspect code and logs; reproduce the issue"},
        {"phase": "Write code", "stage": "3.2", "status": "in_progress", "label": "Write code",
         "description": "Implement each feature and run its checks"},
        {"phase": "Write documentation", "status": "pending", "label": "Write documentation",
         "description": "Update, verify and commit the README"},
    ]}
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers": [{"agents": [
        {"tmux_name": "staged", "workspace": 1, "title": "Staged", "workflow": workflow,
         "session_context": {"kind": "prompt", "text": "Fix the display glitch"}},
        {"tmux_name": "plain", "workspace": 2, "title": "Plain"},
    ]}]}))
    module.watch()
    texts = " ".join(str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    assert "Fix the display glitch" in texts, texts
    for description in ("Inspect code and logs; reproduce the issue",
                        "Implement each feature and run its checks",
                        "Update, verify and commit the README"):
        assert description not in texts, (description, texts)
    cards = [call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") == "#142235"]
    heights = [call.args[3] - call.args[1] for call in cards]
    assert len(cards) == 2 and heights[0] > 0 and heights[0] == heights[1], heights
    print(None)
