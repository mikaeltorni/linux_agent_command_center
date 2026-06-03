#!/usr/bin/env python3
"""Tests for Agent Command Center desktop installer ownership.

Components:
  - test_desktop_installer_boundary_exists(): Verifies the high-level desktop
    installer boundary exists.
  - test_desktop_installer_owns_full_install_sequence(): Verifies the full
    desktop install bundle calls the detailed local-agent helpers.
  - test_desktop_installer_owns_config_refresh_sequence(): Verifies config-only
    refresh behavior is owned by Agent Command Center.

Usage:
  python3 tests/test_desktop_installer_lib.py
"""

from __future__ import annotations

from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent
DESKTOP_LIB = ROOT_DIR / "lib" / "desktop_installer.sh"


def test_desktop_installer_boundary_exists():
    """desktop_installer.sh should provide the installer-facing boundary."""
    assert DESKTOP_LIB.is_file()
    source = DESKTOP_LIB.read_text(encoding="utf-8")

    assert "install_agent_command_center_components() {" in source
    assert "configure_agent_command_center_runtime() {" in source
    assert "refresh_agent_command_center_configs() {" in source


def test_desktop_installer_owns_full_install_sequence():
    """The full install bundle should own detailed local-agent setup calls."""
    source = DESKTOP_LIB.read_text(encoding="utf-8")
    body = source.split("install_agent_command_center_components() {", 1)[1].split("}", 1)[0]

    expected_calls = [
        "configure_lm_studio_local_agents",
        "install_lm_studio",
        "install_qwen_codex_cli",
        "install_codex_cli",
        "install_codex_notify_hook",
        "install_shared_codex_skills",
    ]
    for call in expected_calls:
        assert call in body


def test_desktop_installer_owns_config_refresh_sequence():
    """The config refresh bundle should own local-agent regeneration calls."""
    source = DESKTOP_LIB.read_text(encoding="utf-8")
    body = source.split("refresh_agent_command_center_configs() {", 1)[1].split("}", 1)[0]

    expected_calls = [
        "configure_lm_studio_local_agents",
        "regenerate_qwen_config_toml",
        "regenerate_qwen_model_catalog",
        "refresh_codex_config",
    ]
    for call in expected_calls:
        assert call in body
