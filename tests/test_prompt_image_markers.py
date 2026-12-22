"""Status-preview image markers and bounding behavior for harness prompts."""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from acc_model_status_bar import build_model_status_payload  # noqa: E402

NOW = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)


def test_opencode_v2_goal_context_shows_image_marker_after_bounding(tmp_path):
    """Read an OpenCode v2 /goal objective and keep its image marker in status previews.

    Parameters: tmp_path - isolated OpenCode database and tracker state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import sqlite3
    data_home = tmp_path / "opencode-data"
    database = data_home / "opencode/opencode.db"
    database.parent.mkdir(parents=True)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, seq INT, "
            "time_created INT, time_updated INT, data TEXT)"
        )
        connection.execute(
            "CREATE TABLE session_part (message_id TEXT, session_id TEXT, ordinal INT, type TEXT, "
            "call_id TEXT, time_created INT, time_updated INT, data TEXT)"
        )
        connection.execute("CREATE TABLE message (id, session_id, time_created, data)")
        connection.execute("CREATE TABLE part (message_id, time_created, data)")
        for index, (session_id, objective) in enumerate([
            (
                "ses_short_goal",
                "can you see the image, right?\n\n"
                "The user-provided image attachments below are part of this task. Before solving it, "
                "inspect every path below with your image or file-reading tool:\n"
                '- "/tmp/private-screenshot.png"',
            ),
            (
                "ses_long_goal",
                ("describe this very long screenshot carefully " * 10).strip() + "\n\n"
                "The user-provided image attachments below are part of this task. Before solving it, "
                "inspect every path below with your image or file-reading tool:\n"
                '- "/tmp/long-screenshot.png"',
            ),
        ]):
            goal_text = (
                "A goal is now active for this session. Work toward it across turns until it is met.\n\n"
                "<untrusted_objective>\n"
                f"{objective}\n"
                "</untrusted_objective>\n\n"
                "Start now."
            )
            connection.execute(
                "INSERT INTO session_message VALUES (?, ?, 'synthetic', 1, ?, ?, ?)",
                (f"m{index}", session_id, index + 1, index + 1,
                 json.dumps({"metadata": {"source": "goal"}, "text": goal_text})),
            )
    registry = [
        {
            "id": "short-goal", "kind": "opencode", "tmux_name": "acc-opencode-short",
            "runtime_session_id": "", "copy_prompt": "/goal can you see the image, right?",
            "launch_command": ["opencode", "--session", "ses_short_goal"],
            "launch_env": {"XDG_DATA_HOME": str(data_home)},
        },
        {
            "id": "long-goal", "kind": "opencode", "tmux_name": "acc-opencode-long",
            "runtime_session_id": "",
            "copy_prompt": "/goal " + ("describe this very long screenshot carefully " * 10).strip(),
            "launch_command": ["opencode", "--session", "ses_long_goal"],
            "launch_env": {"XDG_DATA_HOME": str(data_home)},
        },
    ]
    active = [
        {"key": "short-goal", "kind": "opencode", "phase": "RUNNING", "tmux_name": "acc-opencode-short"},
        {"key": "long-goal", "kind": "opencode", "phase": "RUNNING", "tmux_name": "acc-opencode-long"},
    ]
    agents = {
        agent["key"]: agent
        for provider in build_model_status_payload(active, registry, now=NOW)["providers"]
        for agent in provider["agents"]
    }
    assert agents["short-goal"]["session_context"] == {
        "kind": "prompt", "text": "/goal can you see the image, right? 🖼 1",
    }
    preview = agents["long-goal"]["session_context"]["text"]
    assert preview.startswith("/goal describe this very long screenshot carefully")
    assert preview.endswith("🖼 1")
    assert len(preview) <= 240
    assert "/tmp/" not in preview
    assert "/tmp/" not in agents["short-goal"]["session_context"]["text"]
    print(None)


def test_vibe_long_status_prompt_keeps_trailing_image_marker():
    """Bound a long Vibe prompt preview while keeping its trailing image marker.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from unittest.mock import patch
    import tempfile
    from acc_model_status_bar import _session_context_presentation

    with tempfile.TemporaryDirectory() as directory:
        home = Path(directory) / "vibe"
        runtime_id = "vibe-long-preview"
        journal = home / "logs/session/unified" / runtime_id / "journal/0000000000000001.jsonl"
        journal.parent.mkdir(parents=True)
        prompt = (
            "Goal: " + ("describe this very long screenshot carefully " * 10).strip()
            + "\n\nThe user-provided image attachments below are part of this task. Before solving it, "
            "inspect every path below with your image or file-reading tool:\n"
            '- "/tmp/private-vibe-screenshot.png"'
        )
        event = {"type": "core_input", "payload": {"input": {"command": {
            "type": "user_message", "content": [{"type": "text", "text": prompt}],
        }}}}
        journal.write_text(json.dumps(event) + "\n")
        entry = {
            "id": "vibe-long", "kind": "vibe", "tmux_name": "acc-vibe-long",
            "runtime_session_id": runtime_id, "copy_prompt": prompt,
            "launch_env": {"VIBE_HOME": str(home)},
        }
        with patch("acc_model_status_bar.time.monotonic", lambda: 100.0):
            result = _session_context_presentation(entry, False)
        context = result["session_context"]
        assert result["goal_active"] is True
        assert context["kind"] == "goal"
        assert context["text"].startswith("describe this very long screenshot carefully")
        assert context["text"].endswith("🖼 1")
        assert len(context["text"]) <= 240
        assert "/tmp/" not in context["text"]
    print(None)


def test_afk_narrow_card_keeps_trailing_image_marker(monkeypatch, tmp_path):
    """Keep an image marker visible when a narrow AFK card clips a long prompt context.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    script = Path(__file__).resolve().parents[1] / "scripts/acc_afk_indicator.py"
    spec = importlib.util.spec_from_file_location("afk_image_clip", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 800
    canvas.winfo_height.return_value = 600
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "800x600+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "fit_card_text", lambda _canvas, text, _width, _size, bold=False: text)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    long_context = (
        "Investigate the narrow dashboard layout carefully with every screenshot detail "
        "and all surrounding prompt copy before truncation "
        "image file: /tmp/narrow-card.png"
    )
    status = tmp_path / "agent_status_snapshot.json"
    status.write_text(json.dumps({"entries": [{
        "phase": "RUNNING", "session_context": {"kind": "prompt", "text": long_context},
    }]}))
    module.watch()
    texts = [str(call.kwargs.get("text", "")) for call in canvas.create_text.call_args_list]
    context_texts = [text for text in texts if "Investigate" in text]
    assert len(context_texts) == 1, texts
    rendered = context_texts[0]
    assert rendered.endswith("🖼 1"), rendered
    assert len(rendered) <= 94, rendered
    assert "/tmp/" not in rendered
    print(None)
