"""test_afk_indicator checks: labels scenarios (split from tests/test_afk_indicator.py)."""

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


def test_watcher_uses_actual_model_instead_of_spoken_name(monkeypatch, tmp_path):
    """Display the actual session model rather than the speech pronunciation.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_model_labels", SCRIPT)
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
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries":[{"tmux_name":"active", "phase":"RUNNING", "kind":"codex"}]}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers":[{"agents":[{"tmux_name":"active", "model":"GPT 6 point 1 Terra"}]}]}))
    (tmp_path / "sessions").mkdir()
    (tmp_path / "sessions/registry.json").write_text(json.dumps({"sessions":{"a":{"tmux_name":"active", "kind":"codex", "observed_model":"gpt-6.1-terra", "launch_command":["codex", "-m", "gpt-6-luna"]}}}))
    module.watch()
    texts = " ".join(str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    assert "GPT-6.1 Terra" in texts and "point 1" not in texts, texts
    print(None)


def test_model_label_fallbacks(tmp_path):
    """Retain launch selections and map known speech names without exposing prompts.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import importlib.util
    spec = importlib.util.spec_from_file_location("afk_model_fallbacks", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    path = tmp_path / "registry.json"
    path.write_text(json.dumps({"sessions":{"1":{"tmux_name":"one", "launch_command":["codex", "-m", "gpt-6.1-terra", "private prompt"]}}}))
    assert module.read_session_metadata(path, {"one"}) == ({"one": "gpt-6.1-terra"}, {})
    assert module.display_model("codex", "GPT 6 point 1 Terra") == "GPT-6.1 Terra"
    assert module.display_model("codex", "unknown/vendor") == "unknown/vendor"
    assert module.read_session_metadata(tmp_path / "missing", {"one"}) == ({}, {})
    print(None)


def test_afk_cards_display_gpt_6_3_astra():
    """Resolve the new GPT-6.3 Astra model and pane labels on AFK cards.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    spec = importlib.util.spec_from_file_location("afk_astra_cards", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.display_model("codex", "gpt-6.3-astra") == "GPT-6.3 Astra"
    assert module.display_model("codex", "astra") == "GPT-6.3 Astra"
    assert module.display_model("codex", "GPT-6.3-Astra") == "GPT-6.3 Astra"
    snapshot = {"entries": [{"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex"}]}
    bar = {"providers": [{"agents": [{"tmux_name": "acc-one"}]}], "codex_instance_count": 1}
    result = module.workspace_snapshot(snapshot, bar, {"acc-one": "gpt-6.3-astra"}, {})
    assert result["entries"][0]["model"] == "GPT-6.3 Astra", result
    print(None)


def test_afk_cards_split_antigravity_slug_into_label_and_effort():
    """Resolve effort-suffixed antigravity slugs to the label plus effort badge.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    spec = importlib.util.spec_from_file_location("afk_antigravity_slug", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.display_model("antigravity", "gemini-4-neon-high") == "Gemini 4 Neon"
    snapshot = {"entries": [{"tmux_name": "acc-aa", "phase": "RUNNING", "kind": "antigravity"}]}
    bar = {"providers": [{"agents": [{"tmux_name": "acc-aa"}]}], "codex_instance_count": 1}
    result = module.workspace_snapshot(snapshot, bar, {"acc-aa": "gemini-4-neon-high"}, {})
    entry = result["entries"][0]
    assert entry["model"] == "Gemini 4 Neon", entry
    assert entry["reasoning_effort"] == "high", entry
    print(None)


def test_watcher_shows_elapsed_run_time_without_last_activity(monkeypatch, tmp_path):
    """Show running duration without the redundant last activity indicator.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_elapsed", SCRIPT)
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
    started = (datetime.now(timezone.utc) - timedelta(seconds=125)).isoformat()
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries":[{"tmux_name":"active", "phase":"RUNNING", "run_started_at":started, "last_activity_ago":"15s ago"}]}))
    module.watch()
    texts = " ".join(str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    assert "2m" in texts, texts
    assert "running" not in texts.lower(), texts
    assert "last activity" not in texts.lower(), texts
    assert "15s ago" not in texts, texts
    print(None)


def test_elapsed_run_time_handles_invalid_and_future_values():
    """Avoid fabricating a running duration for invalid or future start times.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    from datetime import datetime, timedelta, timezone
    spec = importlib.util.spec_from_file_location("afk_run_time", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for value in (None, "not-a-time", "2026-01-01T00:00:00", (now + timedelta(seconds=30)).isoformat()):
        assert module.elapsed_run_time(value, now) is None, value
    assert module.elapsed_run_time((now - timedelta(seconds=3725)).isoformat(), now) == "1h 02m"
    print(None)


def test_afk_shows_reasoning_effort_with_distinct_colors(monkeypatch, tmp_path):
    """Show current effort and retain the launch fallback for older status rows.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_effort", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1100
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING", "tmux_name": "one", "kind": "codex"}, {"phase": "RUNNING", "tmux_name": "two", "kind": "codex", "reasoning_effort": "xhigh"}]}))
    (tmp_path / "sessions").mkdir()
    (tmp_path / "sessions/registry.json").write_text(json.dumps({"sessions": {"1": {"tmux_name": "one", "launch_command": ["codex", "-m", "gpt-6.1-terra", "-c", "model_reasoning_effort=low"]}, "2": {"tmux_name": "two", "launch_env": {"ACC_REASONING_EFFORT": "high"}}}}))
    module.watch()
    calls = canvas.create_text.call_args_list
    low = next(call for call in calls if call.kwargs.get("text") == "LOW")
    high = next(call for call in calls if call.kwargs.get("text") == "XHIGH")
    assert low.kwargs["fill"] == "#42e68b"
    assert high.kwargs["fill"] != low.kwargs["fill"]
    assert all(call.kwargs.get("text") != "HIGH" for call in calls)
    assert any("GPT-6.1 Terra" in str(call.kwargs.get("text", "")) for call in calls)
    print(None)


def test_afk_shows_queued_resume_but_not_ordinary_idle(monkeypatch, tmp_path):
    """Show a scheduled auto-continue with its countdown and hide ordinary idle rows.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_queued_resume", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    canvas, window = MagicMock(), MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1778x1000+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    status = tmp_path / "agent_status_snapshot.json"
    now = datetime.now(timezone.utc)
    clock = MagicMock(wraps=datetime)
    clock.now.return_value = now
    monkeypatch.setattr(module, "datetime", clock)
    deadline = (now + timedelta(minutes=4, seconds=12)).isoformat()
    status.write_text(json.dumps({"entries": [{"phase": "WAITING", "title": "Scheduled task", "queued_reset_at": deadline}, {"phase": "DONE", "title": "Idle task"}]}))
    module.watch()
    window.deiconify.assert_called_once()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert "Scheduled task" in texts and "Idle task" not in texts, texts
    timer = next((call for call in canvas.create_text.call_args_list if call.kwargs.get("text") == "-4:12"), None)
    assert timer is not None, texts
    title = next(call for call in canvas.create_text.call_args_list if call.kwargs.get("text") == "Scheduled task")
    assert timer.args == (title.args[0], title.args[1] + 27)
    assert timer.kwargs["fill"] == "#f5c451"
    assert all("Resumes in" not in text and text != "Estimating time" for text in texts), texts
    canvas.reset_mock()
    window.reset_mock()
    status.write_text(json.dumps({"entries": [{"phase": "DONE", "title": "Idle task"}, {"phase": "WAITING", "queued_reset_at": "bad deadline"}, {"phase": "WAITING", "queued_reset_at": (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()}]}))
    module.watch()
    window.deiconify.assert_not_called()
    print(None)


def test_afk_context_uses_color_without_goal_or_prompt_prefix(monkeypatch, tmp_path):
    """Display goal and prompt text in their colors without artificial prefixes.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_unprefixed_context", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    rows = [{"phase": "RUNNING", "session_context": {"kind": "goal", "text": "Build the feature"}}, {"phase": "RUNNING", "session_context": {"kind": "prompt", "text": "Check the result"}}]
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": rows}))
    module.watch()
    calls = canvas.create_text.call_args_list
    goal = next(call for call in calls if call.kwargs.get("text") == "Build the feature")
    prompt = next(call for call in calls if call.kwargs.get("text") == "Check the result")
    assert goal.kwargs["fill"] == "#c59af4"
    assert prompt.kwargs["fill"] == "#a9bac8"
    print(None)


def test_afk_effort_sits_after_model_and_worktree_tag_takes_details_row(monkeypatch):
    """Place the colored effort right after the model on row 2; the worktree tag moves to row 3.

    Parameters: monkeypatch - isolated font and desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_effort_alignment", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    monkeypatch.setattr(module.tkfont, "Font", lambda **kwargs: SimpleNamespace(measure=lambda text: len(text) * 8))
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    snapshot = {"codex_instance_count": 2, "entries": [{"phase": "RUNNING", "kind": "codex", "codex_instance": 1, "model": "GPT-6.1 Terra", "reasoning_effort": "high", "branch": "master"}]}
    regions = module.draw_dashboard(canvas, snapshot)
    calls = canvas.create_text.call_args_list
    model = next(call for call in calls if call.kwargs.get("text") == "GPT-6.1 Terra")
    effort = next(call for call in calls if call.kwargs.get("text") == "HIGH")
    branch = next(call for call in calls if "master" in str(call.kwargs.get("text", "")))
    assert effort.kwargs["anchor"] == "nw"
    assert 0 < effort.args[0] - (model.args[0] + len("GPT-6.1 Terra") * 8) <= 12
    card_x, card_y = regions[0][0], regions[0][1]
    scale = (model.args[1] - card_y) / 39
    assert str(branch.kwargs.get("text", "")).startswith("\u2022 master")
    assert abs(branch.args[1] - (card_y + 65 * scale)) < 1e-6, (branch.args, card_y, scale)
    assert abs(branch.args[0] - (card_x + 20 * scale)) < 1e-6, (branch.args, card_x, scale)
    assert effort.kwargs["fill"] == "#ffc64f"
    print(None)


def test_afk_effort_remains_visible_with_long_model(monkeypatch):
    """Fit a long model name before the effort without overlapping its details.

    Parameters: monkeypatch - isolated font and desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_effort_long_model", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    monkeypatch.setattr(module.tkfont, "Font", lambda **kwargs: SimpleNamespace(measure=lambda text: len(text) * 8))
    canvas = MagicMock()
    canvas.winfo_width.return_value = 900
    canvas.winfo_height.return_value = 900
    snapshot = {"codex_instance_count": 2, "entries": [{"phase": "RUNNING", "kind": "codex", "codex_instance": 1, "model": "A very long model name " * 12, "reasoning_effort": "xhigh"}]}
    regions = module.draw_dashboard(canvas, snapshot)
    calls = canvas.create_text.call_args_list
    model = next(call for call in calls if str(call.kwargs.get("text", "")).startswith("A very long"))
    effort = next(call for call in calls if call.kwargs.get("text") == "XHIGH")
    assert model.kwargs["text"].endswith("…")
    assert effort.args[0] >= model.args[0] + len(model.kwargs["text"]) * 8
    # The effort stays on the card's second row, inside the card's right edge.
    assert effort.args[0] + len("XHIGH") * 8 <= regions[0][2], (effort.args, regions[0])
    print(None)


def test_afk_context_compacts_numbered_image_paths(monkeypatch, tmp_path):
    """Replace adjacent and separated image-file paths with numbered image markers.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_image_markers", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 2400
    canvas.winfo_height.return_value = 1200
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "2400x1200+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    status = tmp_path / "agent_status_snapshot.json"
    for context, expected in (
        ("image file: /home/mk/.codex/attachments/abc/image-1.pngthe font looks rough", "🖼 1 the font looks rough"),
        ("image file: /tmp/a.png image file: /tmp/b.jpg compare them and image file: /tmp/c.webp later", "🖼 1,2 compare them and 🖼 3 later"),
        ("make it instead what is that 0.0 gb[Image #1] ok just add home directory", "make it instead what is that 0.0 gb🖼 1 ok just add home directory"),
        ("two images [Image #1] and [Image #2] here", "two images 🖼 1 and 🖼 2 here"),
        ("see @/tmp/shot.png and @'/tmp/my shot.png' done", "see 🖼 1 and 🖼 2 done"),
        ("fix the menu <image name=\"🖼 1\" path=\"/tmp/codex-clipboard-Ex3n1.png\"> </image> please", "fix the menu 🖼 1 please"),
        ("<image path=\"/tmp/clip.png\">", "🖼 1"),
        ("two <image name=\"a\" path=\"/tmp/1.png\"> </image> and <image name=\"b\" path=\"/tmp/2.png\">x</image>", "two 🖼 1 and 🖼 2"),
        ("see [Image #2]: /tmp/shot.png now", "see 🖼 2 now"),
        ("plain prompt without images", "plain prompt without images"),
    ):
        canvas.reset_mock()
        status.write_text(json.dumps({"entries": [{"phase": "RUNNING", "session_context": {"kind": "prompt", "text": context}}]}))
        module.watch()
        texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
        assert expected in texts, (context, texts)
        assert all("/tmp/" not in text and "/home/mk/" not in text for text in texts), texts
        assert all("[Image" not in text for text in texts), texts
    print(None)


@pytest.mark.parametrize(("notice", "capacity"), [
    ("└ Selected model is at capacity. Please try a different model.", True),
    ("└ Selected model is at capacity. Please try a different model.\n"
     "• Working… (10s • esc to interrupt)", False),
    ("■ API Error: 503 service unavailable", False),
])
def test_afk_shows_current_model_capacity_banner(monkeypatch, notice, capacity):
    """Render a capacity warning for the current model block from the tracker.

    Parameters: monkeypatch - isolated desktop probes; notice - visible pane output;
        capacity - whether the dashboard should show a capacity warning.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} notice={notice} capacity={capacity}")
    from datetime import datetime, timezone
    from unittest.mock import MagicMock

    from agent_status_publisher import build_agent_status_entries, build_status_snapshot

    module = _load_afk_module("afk_model_capacity")
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    canvas = MagicMock()
    now = datetime.now(timezone.utc)
    name = "acc-codex-capacity"
    pane = (
        f"• Reconnecting... 2/5 (47m 17s • esc to interrupt)\n  {notice}\n\n"
        "  ⚠ 5h limit: 24% left · resets at 7:06 PM · /status\n\n"
        "› Ask Codex to do anything\n\n"
        "  GPT-6.2-Sol high · Context 77% left · 128K used\n"
        "  ← for agents · ? for shortcuts     Pursuing goal (47m) · ⚠ 5 warnings · f2 to view\n"
    )
    entries = build_agent_status_entries(
        {"agents": {}},
        [{"id": "test-session", "kind": "codex", "tmux_name": name}],
        now=now,
        capture_pane=lambda _: pane,
        tmux_has_session=lambda _: True,
        tmux_session_starts=dict,
        activity_state={},
    )
    snapshot = build_status_snapshot(entries, now=now)
    regions = module.draw_dashboard(canvas, snapshot, (1600, 900))
    warnings = [
        call for call in canvas.create_text.call_args_list
        if call.kwargs.get("text") == "! Model at capacity"
    ]
    if capacity:
        assert [row["tmux_name"] for *_, row in regions] == [name]
        assert len(warnings) == 1
        assert warnings[0].kwargs["fill"] == "#ff7185"
    else:
        assert not warnings
    print(None)


def test_vibe_session_models_resolve_for_afk_cards(tmp_path):
    """Vibe registry rows contribute their model to the AFK overlay like codex rows.

    Parameters: tmp_path - isolated tracker state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import importlib.util
    spec = importlib.util.spec_from_file_location("afk_vibe_models", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    home = tmp_path / "vibe"
    root = home / "logs" / "session" / "unified" / "vibe-9"
    root.mkdir(parents=True)
    (root / "meta.json").write_text(json.dumps({"config": {"active_model": "mistral-large-4-0"}}), encoding="utf-8")
    path = tmp_path / "registry.json"
    path.write_text(json.dumps({"sessions": {
        "1": {"tmux_name": "one", "kind": "codex", "launch_command": ["codex", "-m", "gpt-6.1-terra"]},
        "2": {"tmux_name": "two", "kind": "vibe", "launch_command": ["vibe-acc", "--yolo", "prompt"],
              "launch_env": {"VIBE_ACTIVE_MODEL": "zai-glm-5-3-flash"}},
        "3": {"tmux_name": "three", "kind": "vibe", "runtime_session_id": "vibe-9",
              "launch_command": ["vibe-acc", "--yolo", "prompt"], "launch_env": {"VIBE_HOME": str(home)}},
    }}))
    models, _ = module.read_session_metadata(path, {"one", "two", "three"})
    assert models == {"one": "gpt-6.1-terra", "two": "zai-glm-5-3-flash", "three": "mistral-large-4-0"}, models
    assert module.display_model("vibe", models["two"]) == "GLM-5.3 Flash"
    assert module.display_model("vibe", models["three"]) == "Mistral Large 4"
    assert module.display_model("vibe", "unknown-model") == "unknown-model"
    print(None)


def test_afk_shows_vibe_reasoning_effort_from_session_journal(monkeypatch, tmp_path):
    """Render the vibe session's live thinking level as the colored effort label on the AFK card.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_vibe_effort", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1800
    canvas.winfo_height.return_value = 1100
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"phase": "RUNNING", "tmux_name": "acc-vibe-one", "kind": "vibe"},
    ]}))
    vibe_home = tmp_path / "vibe-home"
    journal = vibe_home / "logs" / "session" / "unified" / "vibe-afk" / "journal"
    journal.mkdir(parents=True)
    (journal / "0000000000000001.jsonl").write_text(
        json.dumps({"type": "projection_delta", "payload": {"session_api": {"agent_config": {"completion": {"model": "mistral-large-4-0", "reasoning_effort": "high"}}}}}) + "\n",
        encoding="utf-8",
    )
    (tmp_path / "sessions").mkdir()
    (tmp_path / "sessions/registry.json").write_text(json.dumps({"sessions": {"1": {
        "tmux_name": "acc-vibe-one", "kind": "vibe", "runtime_session_id": "vibe-afk",
        "launch_env": {"VIBE_HOME": str(vibe_home)},
        "launch_command": ["/home/mk/.local/bin/vibe-acc", "--yolo", "Goal: show effort"],
    }}}))
    module.watch()
    calls = canvas.create_text.call_args_list
    high = next(call for call in calls if call.kwargs.get("text") == "HIGH")
    assert high.kwargs["fill"] == "#ffc64f"
    assert any("Mistral Large 4" in str(call.kwargs.get("text", "")) for call in calls)
    print(None)
