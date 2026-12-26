"""Tests for the ``acc s`` Codex account probe dispatcher."""

from __future__ import annotations

import importlib.util
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TRACKER = ROOT / "scripts" / "codex-agent-tracker"


def load_tracker():
    """Load the executable tracker as a test module."""
    sys.path.insert(0, str(ROOT / "scripts"))
    loader = SourceFileLoader("codex_agent_tracker_rate_limit_start", str(TRACKER))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_rate_limit_probe_launch_skips_title_summarization(monkeypatch, tmp_path):
    """Background probes avoid title API calls and preserve the explicit model.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - temporary project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker = load_tracker()
    launched = {}

    def fail_if_called(*_args, **_kwargs):
        """Detect unwanted title calls.
        Parameters: _args - inputs; _kwargs - keyword inputs.
        Returns: None.
        """
        print("_args=<redacted> _kwargs=<redacted>")
        raise AssertionError("probe should not set or summarize a terminal title")

    monkeypatch.setenv(tracker.RATE_LIMIT_PROBE_ENV, "1")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda: str(tmp_path))
    monkeypatch.setattr(
        tracker,
        "summarized_prompt_title",
        fail_if_called,
    )
    monkeypatch.setattr(
        tracker,
        "set_terminal_prompt_title",
        fail_if_called,
    )
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: launched.update(
            kind=kind, prompt=prompt, kwargs=kwargs
        ) or 0,
    )
    monkeypatch.setattr(tracker, "should_prefix_goal", lambda *_args, **_kwargs: False)

    args = tracker.parse_args(
        ["ca", "-ng", "-nn", "-luna", "-l", "Do not think. Say nothing."]
    )
    assert tracker.cmd_launch_codex(args) == 0
    assert launched["prompt"] == "Do not think. Say nothing."
    assert launched["kwargs"]["model"] == "gpt-6-luna"
    assert launched["kwargs"]["reasoning_effort"] == "low"
    print(None)


def test_rate_limit_probe_metadata_preserves_quiet_child_settings(
    monkeypatch, tmp_path
):
    """Curated runtime metadata keeps probe suppression on the native CLI."""
    tracker = load_tracker()
    monkeypatch.setenv(tracker.RATE_LIMIT_PROBE_ENV, "1")
    monkeypatch.setattr(
        tracker,
        "resolve_selected_instance",
        lambda: {"id": 3, "home": str(tmp_path)},
    )
    monkeypatch.setattr(tracker, "launch_feature_key", lambda: "probe-test")

    env = tracker.agent_metadata_env("codex", str(tmp_path), "project", 1)

    assert env[tracker.RATE_LIMIT_PROBE_ENV] == "1"
    assert env["ACC_SKIP_TRACKER"] == "1"
    assert env["ATTS_SUPPRESS_ANNOUNCEMENTS"] == "1"
