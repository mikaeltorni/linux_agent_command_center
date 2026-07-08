"""Tests for Grok runtime session id capture scoping."""

from __future__ import annotations

import importlib.util
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TRACKER_PATH = ROOT / "scripts" / "codex-agent-tracker"


def load_tracker_module():
    spec = importlib.util.spec_from_loader(
        "grok_capture_tracker",
        SourceFileLoader("grok_capture_tracker", str(TRACKER_PATH)),
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_latest_grok_session_id_excludes_claimed_and_pre_launch_ids(tmp_path, monkeypatch):
    tracker = load_tracker_module()
    from urllib.parse import quote

    codex_home = tmp_path / ".grok"
    project_path = "/repo"
    encoded = quote(str(Path(project_path).resolve()), safe="")
    project_dir = codex_home / "sessions" / encoded
    older = project_dir / "runtime-older"
    newer = project_dir / "runtime-newer"
    older.mkdir(parents=True)
    newer.mkdir(parents=True)
    now = time.time()
    older.touch()
    time.sleep(0.01)
    newer.touch()

    session_id = tracker.latest_grok_session_id(
        project_path,
        str(codex_home),
        since_epoch=now - 5,
        exclude_ids={"runtime-prelaunch", "runtime-newer"},
    )
    assert session_id == "runtime-older"