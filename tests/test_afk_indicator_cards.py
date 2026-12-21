"""test_afk_indicator checks: cards scenarios (split from tests/test_afk_indicator.py)."""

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


def test_watcher_draws_detailed_agent_cards(monkeypatch, tmp_path):
    """Render separate agent cards with status, identity and activity details.

    Parameters: monkeypatch - isolated desktop and idle probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_card_ui", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    window = MagicMock()
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"tmux_name": "acc-alpha", "phase": "RUNNING", "kind": "codex", "project_path": "/work/alpha", "branch": "feat/one", "last_activity_ago": "2m"},
        {"tmux_name": "acc-beta", "phase": "RUNNING", "kind": "grok", "project_path": "/work/beta", "branch": "feat/two", "last_activity_ago": "5m"},
    ]}))
    module.watch()
    texts = " ".join(str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    for expected in ("codex", "• feat/one", "grok", "• feat/two"):
        assert expected.lower() in texts.lower(), (expected, texts)
    for hidden_repo_name in ("alpha", "beta"):
        assert hidden_repo_name not in texts.lower(), (hidden_repo_name, texts)
    assert canvas.create_rectangle.call_count >= 2
    print(None)


def test_watcher_draws_category_badges_on_agent_cards(monkeypatch, tmp_path):
    """Draw the task category in its category color at each card's top-right corner.

    The badge uses the same category data as the bottom taskbar logo tint and
    never shows the old workspace label. An invalid published color falls back
    to the shared palette, and an uncategorized card gets no badge.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_categories", SCRIPT)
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
    sessions = [
        ("Build feature", "feature", "4ade80", "#4ade80"),
        ("Fix crash", "bugfix", "f87171", "#f87171"),
        ("Tune config", "config", "bogus", "#fbbf24"),
        ("Uncategorized task", None, None, None),
    ]
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [
        {"tmux_name": f"acc-{index}", "phase": "RUNNING", "kind": "codex"}
        for index in range(len(sessions))
    ]}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers": [{"agents": [
        {"tmux_name": f"acc-{index}", "workspace": 5, "title": title,
         "model": "gpt-test", "branch": "feat/demo",
         **({"category": category, "category_color": color} if category else {})}
        for index, (title, category, color, _) in enumerate(sessions)
    ]}]}))
    module.watch()
    calls = canvas.create_text.call_args_list
    labels = {call.kwargs.get("text"): call for call in calls}
    assert "WORKSPACE 5" not in labels and "UNASSIGNED WORKSPACE" not in labels
    assert "1 ACTIVE" not in labels
    for workspace_label in ("W4", "W5", "W9", "W?"):
        assert workspace_label not in labels
    for title, category, _, expected_color in sessions[:3]:
        badge = labels[category.upper()]
        name = labels[title]
        assert badge.kwargs["anchor"] == "ne"
        assert badge.kwargs["fill"] == expected_color
        assert badge.args[1] == name.args[1]
        assert badge.args[0] > name.args[0] + name.kwargs["width"]
    assert "Uncategorized task" in labels
    assert any("gpt-test" in label for label in labels)
    assert any(label.startswith("\u2022 feat/demo") for label in labels), labels
    assert not any("gpt-test" in label and "feat/demo" in label for label in labels), labels
    print(None)


def test_workspace_cards_fit_the_primary_display(monkeypatch, tmp_path):
    """Fit long titles beside their category badges within the window.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_fit", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 3456
    canvas.winfo_height.return_value = 1944
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "3840x2160+0+2160")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    agents = [{"tmux_name": f"agent-{i}", "phase": "RUNNING", "kind": "codex"} for i in range(10)]
    categories = ["feature", "bugfix", "docs", "config", "query", "refactor", "test", "prompt", "other", "performance"]
    palette = {"feature": "4ade80", "bugfix": "f87171", "docs": "60a5fa", "query": "22d3ee", "config": "fbbf24",
               "refactor": "c084fc", "test": "f472b6", "prompt": "2dd4bf", "other": "cbd5e1",
               "performance": "38bdf8"}
    bar = [{"tmux_name": f"agent-{i}", "workspace": 4 if i < 3 else 5 if i < 8 else 0,
            "title": "A long agent task name that must not overlap the status line",
            "category": categories[i], "category_color": palette[categories[i]]} for i in range(10)]
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": agents}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers": [{"agents": bar}]}))
    module.watch()
    cards = [call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") == "#142235"]
    assert len(cards) == 10
    assert max(call.args[3] for call in cards) <= 1944
    titles = [call for call in canvas.create_text.call_args_list if call.kwargs.get("text", "").startswith("A long agent")]
    badges = [call for call in canvas.create_text.call_args_list
              if call.kwargs.get("anchor") == "ne" and call.kwargs.get("text") in {c.upper() for c in categories}]
    assert len(titles) == len(badges) == len(cards)
    for title, badge, card in zip(titles, badges, cards):
        assert title.kwargs["text"].endswith("…")
        assert title.args[0] + title.kwargs["width"] < badge.args[0] < card.args[2]
    print(None)


def test_watcher_shows_only_running_sessions(monkeypatch, tmp_path):
    """Filter completed and non-running sessions from the AFK workspace view.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_running_only", SCRIPT)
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
        {"tmux_name": "active-work", "phase": "RUNNING", "kind": "codex"},
        {"tmux_name": "finished-work", "phase": "DONE", "kind": "codex"},
        {"tmux_name": "stopped-work", "phase": "STOPPED", "kind": "codex"},
        {"tmux_name": "waiting-work", "phase": "WAITING", "kind": "codex"},
        {"tmux_name": "unknown-work", "kind": "codex"}]}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers": [{"agents": [{"tmux_name": "active-work", "title": "Active work"}]}]}))
    module.watch()
    texts = " ".join(str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    assert "Active work" in texts and "W?" not in texts
    assert "AGENTS TRACKED" not in texts
    assert any(call.kwargs.get("anchor") == "ne" and ":" in str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list)
    for excluded in ("finished-work", "stopped-work", "waiting-work", "unknown-work"):
        assert excluded not in texts, (excluded, texts)
    assert "Codex limits unavailable" in texts
    print(None)


def test_watcher_empty_state_when_all_sessions_finished(monkeypatch, tmp_path):
    """Keep the window hidden when every recorded session has finished.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_empty_running", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    window = MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"tmux_name":"finished-work", "phase":"DONE"}]}))
    module.watch()
    window.deiconify.assert_not_called()
    canvas.create_text.assert_not_called()
    print(None)


def test_session_cards_are_compact_and_preserve_details(monkeypatch, tmp_path):
    """Fit short session cards with progress and identity on separate rows.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_compact_cards", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1778x1000+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"tmux_name": f"agent-{i}", "phase": "RUNNING", "kind": "codex", "project_path": "/work/project"} for i in range(6)]}))
    module.watch()
    cards = [call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") == "#142235"]
    assert len(cards) == 6
    assert all(call.args[3] - call.args[1] <= 165 for call in cards), cards
    assert len({call.args[1] for call in cards}) == 2
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert sum("Awaiting plan" in text for text in texts) == 6
    assert sum("Estimating time" in text for text in texts) == 0
    assert sum("~est" in text for text in texts) == 6
    assert sum("project" in text for text in texts) == 0
    print(None)


def test_afk_card_shows_active_session_context(monkeypatch, tmp_path):
    """Show a short goal or prompt inside running cards only.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_context", SCRIPT)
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
    rows = [{"tmux_name": "running", "phase": "RUNNING"}, {"tmux_name": "done", "phase": "DONE"}]
    agents = [{"tmux_name": "running", "session_context": {"kind": "goal", "text": "Build a useful feature with more details for the future"}}, {"tmux_name": "done", "session_context": {"kind": "prompt", "text": "PRIVATE INACTIVE PROMPT"}}]
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": rows}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers": [{"agents": agents}]}))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert any("Build a useful feature" in text for text in texts), texts
    assert all("PRIVATE INACTIVE PROMPT" not in text for text in texts), texts
    print(None)


def test_afk_queued_rate_limit_card_shows_latest_prompt(monkeypatch, tmp_path):
    """Render the latest prompt on a rate-limit queued card from published model status.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock
    from acc_model_status_bar import build_model_status_payload

    spec = importlib.util.spec_from_file_location("afk_queued_context", SCRIPT)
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
    now = datetime.now(timezone.utc)
    reset_at = (now + timedelta(minutes=9, seconds=56)).isoformat()
    prompt_text = "images are not marked to here across the harnesses"
    rows = [{
        "key": "opencode-queued",
        "kind": "opencode",
        "phase": "RATE",
        "phase_reason": "opencode-free-limit",
        "queued_reset_at": reset_at,
        "tmux_name": "acc-opencode-queued",
    }]
    registry = [{
        "id": "opencode-queued",
        "kind": "opencode",
        "tmux_name": "acc-opencode-queued",
        "project_path": str(tmp_path),
        "copy_prompt": prompt_text,
        "launch_env": {},
    }]
    bar_payload = build_model_status_payload(rows, registry, now=now)
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": rows}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps(bar_payload))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert any("images are not marked" in text for text in texts), texts
    print(None)


def test_running_cards_show_matching_provider_logos(monkeypatch, tmp_path):
    """Render the bundled Codex, Claude, and Vibe logos beside running card titles.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_logos", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    tk = MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas))
    monkeypatch.setattr(module, "tk", tk)
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    rows = [{"tmux_name": "one", "phase": "RUNNING", "kind": "codex"}, {"tmux_name": "two", "phase": "RUNNING", "kind": "claude"}, {"tmux_name": "vibe-one", "phase": "RUNNING", "kind": "vibe"}, {"tmux_name": "ag-one", "phase": "RUNNING", "kind": "antigravity"}, {"tmux_name": "done", "phase": "DONE", "kind": "grok"}]
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": rows}))
    module.watch()
    files = [str(call.kwargs.get("file", "")) for call in tk.PhotoImage.call_args_list]
    assert any(path.endswith("codex.png") for path in files), files
    assert any(path.endswith("claude.png") for path in files), files
    assert any(path.endswith("vibe.png") for path in files), files
    assert any(path.endswith("antigravity.png") for path in files), files
    assert not any(path.endswith("grok.png") for path in files), files
    assert not any(path.endswith("generic.png") for path in files), files
    assert canvas.create_image.call_count == 4
    print(None)


def test_long_card_text_stays_inside_its_column(monkeypatch, tmp_path):
    """Keep long titles and branch details within narrow session cards.

    Parameters: monkeypatch - isolated desktop and font metrics; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    import tkinter.font
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_text_bounds", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(tkinter.font, "Font", lambda **kwargs: MagicMock(measure=lambda value: len(value) * 12))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    rows = [{"tmux_name": f"agent-{i}", "phase": "RUNNING", "kind": "codex", "project_path": "/work/a-really-long-project-name"} for i in range(5)]
    agents = [{"tmux_name": f"agent-{i}", "title": "A very long title that must fit the card", "branch": "master", "model": "GPT-6.1 Terra"} for i in range(5)]
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": rows}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers": [{"agents": agents}]}))
    module.watch()
    texts = [call for call in canvas.create_text.call_args_list if call.kwargs.get("width")]
    assert texts
    for call in texts:
        assert len(call.kwargs["text"]) * 12 <= call.kwargs["width"], call
        assert "\n" not in call.kwargs["text"], call
    print(None)


def test_internal_session_id_is_not_visible_in_running_cards(monkeypatch, tmp_path):
    """Hide tmux identifiers even when a session has no display title.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_no_internal_id", SCRIPT)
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
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"tmux_name": "acc-codex-123456789", "phase": "RUNNING", "kind": "codex"}]}))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    assert not any("acc-codex" in text for text in texts), texts
    assert any("codex" in text.lower() for text in texts), texts
    print(None)


def test_daily_activity_is_pinned_for_sparse_and_crowded_sessions(monkeypatch):
    """Keep the graph at the same visible bottom edge for any card count.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_pinned_activity", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    positions = []
    for count in (1, 20):
        canvas = MagicMock()
        canvas.winfo_width.return_value = 1600
        canvas.winfo_height.return_value = 900
        module.draw_dashboard(canvas, {"entries": [{"phase": "RUNNING", "workspace": i + 1} for i in range(count)]})
        heading = next(call for call in canvas.create_text.call_args_list if call.kwargs.get("text") == "STARS GAINED  /  STARS LOST  /  COMMITS  /  TOKENS")
        positions.append(heading.args[1])
    assert positions[0] == positions[1]
    assert 600 <= positions[0] < 900
    print(None)


def test_afk_overflowing_cards_are_never_sliced_at_viewport_edges(monkeypatch):
    """Keep all cards and upcoming timers visible across former page boundaries.

    Parameters: monkeypatch - isolated desktop probes and clock.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_no_slice", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace

    start = datetime(2026, 12, 21, tzinfo=timezone.utc)
    deadline = (start + timedelta(seconds=29)).isoformat()
    tasks = [{"phase": "RUNNING", "workspace": i + 1, "title": f"Task {i}"} for i in range(40)]
    waits = [{"kind": kind, "title": kind, "phase": "RATE", "queued_reset_at": deadline}
             for kind in ("opencode", "codex")]
    monkeypatch.setattr(module, "codex_limit_lines", lambda *args: [("Account", "#fff", [])] * 6)
    workflow = {"segments": [{"phase": phase} for phase in (
        "Investigate", "Plan", "Establish worktree", "Write code", "Write documentation")]}
    detailed = [dict(row, workflow=workflow) for row in tasks[:2] + waits]
    for rows, viewport, footer_y in [
        (detailed, (3456, 1944), 1484), (detailed, (1600, 850), 620), (tasks, (1600, 900), 670),
    ]:
        for tick in (0, 8, 16, 24):
            monkeypatch.setattr(module.time, "monotonic", lambda: tick)
            monkeypatch.setattr(module, "datetime", SimpleNamespace(now=lambda tz=None: start + timedelta(seconds=tick)))
            canvas = MagicMock()
            regions = module.draw_dashboard(canvas, {"entries": rows}, viewport)
            texts = [call.kwargs.get("text", "") for call in canvas.create_text.call_args_list]
            assert [box[4] for box in regions] == rows, (viewport, tick, len(regions))
            assert all(row["title"] in texts for row in rows), (viewport, tick)
            if rows is detailed:
                assert texts.count(f"-0:{29 - tick:02d}") == 2, tick
            footer = next(call for call in canvas.create_text.call_args_list
                          if call.kwargs.get("text", "").startswith("STARS GAINED"))
            assert footer.args[1] == footer_y
            header = next(call for call in canvas.create_rectangle.call_args_list
                          if call.args[:2] == (0, 0) and call.kwargs.get("fill") == "#0a1421")
            for x, y, right, bottom, row in regions:
                assert 0 <= x < right <= viewport[0], row
                assert header.args[3] <= y < bottom <= footer.args[1], (tick, row)
    print(None)


def test_afk_cards_use_available_vertical_space(monkeypatch):
    """Wrap five agents into wider cards when the viewport has room.

    Parameters: monkeypatch - isolated icon and desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    monkeypatch.setitem(sys.modules, "tkinter", MagicMock())
    monkeypatch.setitem(sys.modules, "tkinter.font", MagicMock())
    spec = importlib.util.spec_from_file_location("afk_card_layout", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    monkeypatch.setattr(module, "TclError", RuntimeError)
    for height, expected_rows in ((1200, 3), (900, 1)):
        canvas = MagicMock()
        canvas.winfo_width.return_value = 2048
        canvas.winfo_height.return_value = height
        entries = [{"phase": "RUNNING", "workspace": 5, "title": f"Agent {i}"} for i in range(5)]
        module.draw_dashboard(canvas, {"entries": entries})
        cards = [call.args for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") == "#142235"]
        assert len(cards) == 5
        assert len({card[1] for card in cards}) == expected_rows, (height, cards)
        footer = next(call.args[1] for call in canvas.create_text.call_args_list if call.kwargs.get("text") == "STARS GAINED  /  STARS LOST  /  COMMITS  /  TOKENS")
        assert max(card[3] for card in cards) <= footer, (height, cards, footer)
    print(None)


def test_workspace_sorted_cards_share_rows(monkeypatch):
    """Lay out workspace-sorted agent cards without breaking at workspace boundaries.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_workspace_rows", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    entries = [
        {"title": title, "phase": "RUNNING", "workspace": workspace}
        for title, workspace in [
            ("Five", 5), ("First four", 4), ("Unknown", None), ("Second four", 4), ("Nine", 9),
        ]
    ]
    module.draw_dashboard(canvas, {"entries": entries})

    titles = {entry["title"] for entry in entries}
    cards = [call for call in canvas.create_text.call_args_list if call.kwargs.get("text") in titles]
    assert [card.kwargs["text"] for card in cards] == ["First four", "Second four", "Five", "Nine", "Unknown"]
    assert cards[0].args[1] == cards[1].args[1] == cards[2].args[1]
    assert cards[0].args[0] < cards[1].args[0] < cards[2].args[0]
    assert cards[2].args[1] < cards[3].args[1] == cards[4].args[1]
    assert cards[3].args[0] == cards[0].args[0] < cards[4].args[0]
    print(None)


def test_waiting_cards_start_a_spaced_group_below_active_cards(monkeypatch):
    """Place waiting cards in their own row beneath the active sessions.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock

    spec = importlib.util.spec_from_file_location("afk_waiting_group", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    deadline = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    entries = [
        {"title": "Wait two", "workspace": 2, "phase": "WAITING", "queued_reset_at": deadline},
        {"title": "Active six", "workspace": 6, "phase": "RUNNING"},
        {"title": "Wait one", "workspace": 1, "phase": "WAITING", "queued_reset_at": deadline},
        {"title": "Active five", "workspace": 5, "phase": "RUNNING"},
        {"title": "Active four", "workspace": 4, "phase": "RUNNING"},
        {"title": "Active three", "workspace": 3, "phase": "RUNNING"},
    ]
    module.draw_dashboard(canvas, {"entries": entries})

    titles = {entry["title"] for entry in entries}
    cards = [call for call in canvas.create_text.call_args_list if call.kwargs.get("text") in titles]
    assert [card.kwargs["text"] for card in cards] == [
        "Active three", "Active four", "Active five", "Active six", "Wait one", "Wait two",
    ]
    active_y = cards[0].args[1]
    waiting_y = cards[4].args[1]
    assert all(card.args[1] == active_y for card in cards[:4])
    assert cards[5].args[1] == waiting_y
    assert waiting_y - active_y > 155 + 20  # Card height and normal row gap at scale 1.
    assert cards[4].args[0] == cards[0].args[0]
    assert cards[5].args[0] == cards[1].args[0]
    canvas.move.assert_not_called()
    print(None)


def test_question_cards_pulse_above_running_and_scheduled_sessions(monkeypatch):
    """Show question cards in a spaced top group with a changing highlight.

    Parameters: monkeypatch - isolated clocks and desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock

    spec = importlib.util.spec_from_file_location("afk_questions", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    deadline = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    question = {"title": "Needs an answer", "workspace": 5, "kind": "vibe",
                "phase": "ATTN", "phase_reason": "awaiting-user-answer"}
    entries = [
        {"title": "Running", "workspace": 1, "phase": "RUNNING"},
        {"title": "Scheduled", "workspace": 2, "phase": "RATE", "queued_reset_at": deadline},
        question,
        {"title": "Other attention", "workspace": 3, "phase": "ATTN", "phase_reason": "attention-pulse"},
    ]
    highlights = []
    for tick in (0, 1):
        monkeypatch.setattr(module.time, "monotonic", lambda: tick)
        canvas = MagicMock()
        canvas.winfo_width.return_value = 1600
        canvas.winfo_height.return_value = 1100
        module.draw_dashboard(canvas, {"entries": entries})
        captions = {call.kwargs.get("text"): call for call in canvas.create_text.call_args_list}
        assert "Other attention" not in captions
        question_y = captions["Needs an answer"].args[1]
        assert captions["AWAITING ANSWERS"].args[1] < question_y
        assert captions["RUNNING AGENTS"].args[1] > question_y + 155
        assert captions["Running"].args[1] > question_y + 175
        assert captions["Scheduled"].args[1] > captions["Running"].args[1]
        highlights.append(next(
            call.kwargs["fill"] for call in canvas.create_rectangle.call_args_list
            if call.args[1] == question_y - 12 and call.args[3] == question_y - 6
        ))
    assert highlights[0] != highlights[1]
    print(None)


def test_afk_watcher_stays_visible_for_an_unanswered_question(monkeypatch, tmp_path):
    """Keep the idle dashboard up when the question is the only live activity.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - private tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock

    spec = importlib.util.spec_from_file_location("afk_question_only", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    window, canvas, draw = MagicMock(), MagicMock(), MagicMock()
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: None)
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 600000)
    monkeypatch.setattr(module, "start_desktop_media_monitor", lambda: None)
    monkeypatch.setattr(module, "activity_socket", lambda: None)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "draw_dashboard", draw)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    row = {"kind": "vibe", "phase": "ATTN", "phase_reason": "awaiting-user-answer"}
    path = tmp_path / "agent_status_snapshot.json"
    path.write_text(json.dumps({"entries": [row]}))
    module.watch()
    window.deiconify.assert_called_once()
    assert draw.call_args.args[1]["entries"][0]["phase_reason"] == "awaiting-user-answer"
    print(None)


def test_card_at_and_focus_agent_argv():
    """Map click points onto card rows and build the taskbar-style focus command.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    spec = importlib.util.spec_from_file_location("acc_afk_cards", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    row = {"note_id": "note-1", "tmux_name": "acc-one"}
    regions = [(10, 20, 110, 120, row)]
    assert module.card_at(regions, 60, 70) is row
    assert module.card_at(regions, 10, 20) is row
    assert module.card_at(regions, 111, 70) is None
    assert module.card_at([], 60, 70) is None
    argv = module.focus_agent_argv(row)
    assert argv[1:] == ["--note-id", "note-1"] and "acc-window-select" in argv[0], argv
    assert module.focus_agent_argv({"tmux_name": "acc-one"}) is None
    assert module.focus_agent_argv("not-a-row") is None
    print(None)


def test_draw_dashboard_returns_clickable_card_regions(monkeypatch):
    """Publish a hit box per drawn agent card for click handling.

    Parameters: monkeypatch - isolated test patches.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("acc_afk_regions", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "tk", MagicMock())
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    snapshot = {"entries": [
        {"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex", "note_id": "n1", "project_path": "/work/alpha"},
    ]}
    regions = module.draw_dashboard(canvas, snapshot)
    assert len(regions) == 1, regions
    x0, y0, x1, y1, row = regions[0]
    assert row["note_id"] == "n1" and x1 > x0 and y1 > y0
    assert canvas._afk_card_regions == regions
    assert module.card_at(regions, (x0 + x1) // 2, (y0 + y1) // 2)["note_id"] == "n1"
    assert module.card_at(regions, x1 + 10, y0) is None
    print(None)


def test_dashboard_pins_questions_above_all_cards(monkeypatch):
    """Keep the live question clickable above every task with six usage rows.

    Parameters: monkeypatch - controlled frame clock, quota rows and icons.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from unittest.mock import MagicMock

    module = _load_afk_module("afk_pinned_questions")
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    monkeypatch.setattr(module, "codex_limit_lines", lambda *args: [("Account", "#fff", [])] * 6)
    monkeypatch.setattr(module.tkfont, "Font", lambda **kwargs: MagicMock(measure=lambda text: len(text) * 7))
    question = {"title": "Select a name", "kind": "antigravity", "workspace": 5,
                "phase": "ATTN", "phase_reason": "awaiting-user-answer"}
    tasks = [{"title": f"Running {i}", "phase": "RUNNING"} for i in range(12)]
    snapshot = {"entries": tasks + [question], "daily_activity": {"daily": {"runtime": {"total": 60}}}}
    seen = set()
    positions = set()
    for tick in range(0, 40, 8):
        monkeypatch.setattr(module.time, "monotonic", lambda: tick)
        canvas = MagicMock()
        cards = module.draw_dashboard(canvas, snapshot, (3456, 1944))
        assert len(cards) == len(tasks) + 1 and cards[0][4] is question, tick
        positions.add(cards[0][:4])
        footer_top = next(call.args[1] for call in canvas.create_text.call_args_list
                          if call.kwargs.get("text", "").startswith("STARS GAINED"))
        for _, top, _, bottom, row in cards[1:]:
            assert cards[0][3] < top < bottom <= footer_top
            seen.add(row["title"])
    assert len(positions) == 1
    assert seen == {task["title"] for task in tasks}
    print(None)


def test_cards_show_logo_only_for_single_instance_and_model_on_second_row(monkeypatch):
    """Show only the logo for single-instance harnesses; codex number left of the logo; model on row 2.

    Vibe and OpenCode have one instance each, so their cards draw no text
    badge - just the provider logo. Only a multi-instance Codex card gets
    the bare account number left of the logo, in the CX gradient color. The
    model/effort line moves to the card's second row (y+39), sharing it
    with the timer, and never repeats the harness kind word. The worktree
    tag (`• <branch>`) takes the details row (y+65) on the left, where the
    repo name used to sit; the repo name itself is never drawn. The workflow
    status moves to the next row (y+95) on the left, with the estimate on the
    right shown as `~est` while still estimating.

    Parameters: monkeypatch - controlled icons and font metrics.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from unittest.mock import MagicMock

    module = _load_afk_module("afk_logo_only_cards")
    monkeypatch.setattr(module, "provider_icon", lambda *args: object())
    monkeypatch.setattr(module.tkfont, "Font", lambda **kwargs: MagicMock(measure=lambda text: len(text) * 7))
    rows = [
        {"title": "Vibe task", "kind": "vibe", "phase": "RUNNING", "model": "vibe-test-model", "reasoning_effort": "high", "branch": "master", "project_path": "/work/vibe"},
        {"title": "OpenCode task", "kind": "opencode", "phase": "RUNNING", "model": "oc-test-model", "reasoning_effort": "max", "branch": "main", "project_path": "/work/oc"},
        {"title": "Codex task", "kind": "codex", "phase": "RUNNING", "codex_instance": 2, "model": "gpt-test", "reasoning_effort": "medium", "branch": "dev", "project_path": "/work/cx"},
    ]
    snapshot = {"entries": rows, "codex_instance_count": 3,
                "codex_status": {"clis": {"codex": {"instances": [{"id": index, "windows": []} for index in (1, 2, 3)]}}}}
    canvas = MagicMock()
    regions = module.draw_dashboard(canvas, snapshot, (3456, 1944))
    calls = canvas.create_text.call_args_list
    images = canvas.create_image.call_args_list
    texts = [str(call.kwargs.get("text", "")) for call in calls]
    # Single-instance harnesses get no text badge at all.
    assert "VB" not in texts and "OC" not in texts, texts
    assert not any(text.startswith(("VIBE", "OPENCODE")) for text in texts), texts
    # Only the multi-instance Codex card carries the bare account number.
    num = next(call for call in calls if call.kwargs.get("text") == "2")
    assert num.kwargs.get("fill") == module.codex_instance_tag(2, 3)[1], num.kwargs
    assert num.kwargs.get("anchor") == "center", num.kwargs
    assert any(img.args[1] == num.args[1] and img.args[0] > num.args[0] for img in images), num.args
    # The model line sits on the card's second row (y + 39 * scale), below the title row.
    card_y = regions[2][1]
    title = next(call for call in calls if call.kwargs.get("text") == "Codex task")
    scale = (title.args[1] - card_y) / 12
    model = next(call for call in calls if "gpt-test" in str(call.kwargs.get("text", "")))
    assert abs(model.args[1] - (card_y + 39 * scale)) < 1e-6, (model.args, card_y, scale)
    assert model.args[0] == regions[2][0] + 20 * scale, (model.args, regions[2])
    assert model.kwargs.get("text") == "gpt-test", model.kwargs
    # The worktree tag replaces the repo name on the details row (y + 65 * scale).
    branch = next(call for call in calls if str(call.kwargs.get("text", "")).startswith("\u2022 dev"))
    assert abs(branch.args[1] - (card_y + 65 * scale)) < 1e-6, (branch.args, card_y, scale)
    assert abs(branch.args[0] - (regions[2][0] + 20 * scale)) < 1e-6, (branch.args, regions[2])
    # The workflow status takes the next row (y + 95 * scale) on the left.
    status = next(call for call in calls if call.kwargs.get("text") == "Awaiting plan"
                  and abs(call.args[0] - (regions[2][0] + 20 * scale)) < 1e-6
                  and abs(call.args[1] - (card_y + 95 * scale)) < 1e-6)
    assert status.kwargs.get("anchor") == "nw", status.kwargs
    # The estimate sits on the same row at the right edge, as "~est" while estimating.
    eta = next(call for call in calls if call.kwargs.get("text") == "~est"
               and abs(call.args[0] - (regions[2][2] - 20 * scale)) < 1e-6
               and abs(call.args[1] - (card_y + 95 * scale)) < 1e-6)
    assert eta.kwargs.get("anchor") == "ne", eta.kwargs
    assert not any(text in {"vibe", "oc", "cx"} for text in texts), texts
    assert "HIGH" in texts and "MAX" in texts and "MEDIUM" in texts, texts
    assert any("vibe-test-model" in text for text in texts), texts
    assert any(text.startswith("\u2022 master") for text in texts), texts
    print(None)
