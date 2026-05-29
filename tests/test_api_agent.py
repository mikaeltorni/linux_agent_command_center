#!/usr/bin/env python3
"""Tests for FreeLLMAPI agent integration.

Components:
  - load_tracker_module(): Imports the tracker without executing its CLI.
  - test_tracker_defines_api_agent_type(): Verifies API agent defaults.
  - test_tracker_api_session_paths(): Verifies isolated API session storage.
  - test_activation_maps_fla_and_fr(): Verifies activation env variables.
  - test_installer_creates_api_helpers(): Verifies shell helper installation.

Usage:
  python3 tests/test_api_agent.py
"""

from __future__ import annotations

from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
import sys
from uuid import uuid4


ROOT_DIR = Path(__file__).resolve().parent.parent
TRACKER_PATH = ROOT_DIR / "scripts" / "codex-agent-tracker"
sys.path.insert(0, str(ROOT_DIR / "scripts"))


def load_tracker_module():
    """Import the tracker module under a unique test name."""
    name = f"tracker_test_{uuid4().hex}"
    loader = SourceFileLoader(name, str(TRACKER_PATH))
    spec = spec_from_loader(name, loader)
    if spec is None or spec.loader is None:
        raise RuntimeError("Unable to create import spec for tracker")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_tracker_defines_api_agent_type():
    """Tracker should define a first-class FreeLLMAPI agent type."""
    module = load_tracker_module()

    api = module.AGENT_TYPES["api"]

    assert api["display"] == "API"
    assert api["command"].endswith("/.local/bin/api")
    assert api["codex_home"].endswith("/.codex-api")
    assert api["queue"] is False


def test_tracker_api_session_paths():
    """API sessions should live in ~/.codex-api and classify as api."""
    module = load_tracker_module()

    assert str(module.session_root_for_kind("api")).endswith("/.codex-api/sessions")
    assert module.session_kind(Path.home() / ".codex-api" / "sessions" / "session.jsonl") == "api"


def test_activation_maps_fla_and_fr():
    """Activation helpers should map FreeLLMAPI launch/resume commands."""
    source = (ROOT_DIR / "scripts" / "agent_command_center_activation.py").read_text(encoding="utf-8")
    shell_source = (ROOT_DIR / "scripts" / "activate_agent_instructions.sh").read_text(encoding="utf-8")

    assert '"fla": "FLA"' in source
    assert '"fr": "FR"' in source
    assert "[FLA]=\"FreeLLMAPI Agent\"" in shell_source
    assert "[FR]=\"FreeLLMAPI Resume\"" in shell_source


def test_installer_creates_api_helpers():
    """Shared installer should create fla/fr helpers next to ca/cr/qa/qr."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert "for command_name in ca qa cr qr fla fr acc" in source
    assert "ca|qa|fla)" in source


if __name__ == "__main__":
    tests = [t for name, t in sorted(globals().items()) if name.startswith("test_") and callable(t)]
    failed = 0
    for test_fn in tests:
        try:
            test_fn()
            print(f"  PASS: {test_fn.__doc__}")
        except Exception as exc:
            failed += 1
            print(f"  FAIL: {test_fn.__doc__} - {exc}")
    raise SystemExit(failed)
