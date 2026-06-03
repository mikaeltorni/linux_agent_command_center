#!/usr/bin/env python3
"""Tests for LM Studio ownership delegation to Agent Command Center.

Components:
  - test_lmstudio_runtime_is_not_installer_local(): Verifies the desktop
    installer no longer owns the LM Studio implementation module.
  - test_agent_command_center_entrypoint_uses_bundle_boundary(): Verifies the
    installer entrypoint no longer exposes LM Studio-specific helper names.

Usage:
  python3 tests/test_lm_studio.py
"""

from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent


def test_lmstudio_runtime_is_not_installer_local():
    """LM Studio runtime implementation should live in Agent Command Center."""
    assert not (ROOT_DIR / "lib" / "lm_studio.sh").exists()


def test_agent_command_center_entrypoint_uses_bundle_boundary():
    """Installer entrypoint should expose command-center bundles only."""
    source = (ROOT_DIR / "lib" / "agent_command_center.sh").read_text(encoding="utf-8")

    assert "install_agent_command_center_components()" in source
    assert "refresh_agent_command_center_configs()" in source
    assert "lm_studio" not in source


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
