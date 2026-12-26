"""Tests for ACC-owned provider window classes and freedesktop entries."""

from __future__ import annotations

from pathlib import Path

import acc_window_icons as icons
import tracker_sessions


def test_native_icon_installer(tmp_path):
    """Verify native installation, rejected arguments and unchanged files.
    Parameters: tmp_path - isolated freedesktop root.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import os
    import subprocess
    tool = Path(__file__).resolve().parents[1] / "target/release/acc-window-icons"
    env = dict(os.environ, XDG_DATA_HOME=str(tmp_path))
    for args in ([], ["--unknown"], ["--install-all", "extra"]):
        assert subprocess.run([tool, *args], env=env, timeout=10).returncode == 2, args
        assert not list(tmp_path.iterdir()), args
    entry = tmp_path / "applications/agent-command-center-codex.desktop"
    subprocess.run([tool, "--install-all"], env=env, timeout=10, check=True)
    assert "StartupWMClass=kitty-acc-agent-codex" in entry.read_text()
    before = entry.stat().st_mtime_ns
    subprocess.run([tool, "--install-all"], env=env, timeout=10, check=True)
    assert entry.stat().st_mtime_ns == before
    print(None)


def test_every_session_provider_has_a_distinct_window_class():
    """All wrapped runtime kinds should receive their own stable Kitty class.

    Parameters: none.
    Returns: None after asserting every kind maps to a distinct branded class.
    """
    print("parameters=none")
    classes = {
        kind: icons.window_class_for_kind(kind)
        for kind in sorted(tracker_sessions.SESSION_KINDS)
    }

    assert "antigravity" in classes
    assert all(value and value.startswith("kitty-acc-agent-") for value in classes.values())
    assert len(set(classes.values())) == len(classes)
    assert icons.window_class_for_kind("unknown") is None
    print(None)


def test_ensure_provider_window_icon_writes_isolated_entry(tmp_path: Path):
    """ACC files must not reuse or overwrite Phrase Automation's namespace.

    Parameters: tmp_path - pytest fixture providing an isolated data home.
    Returns: None after asserting the codex icon, desktop entry, and isolation.
    """
    print(f"tmp_path={tmp_path}")
    wm_class = icons.ensure_provider_window_icon("codex", data_home=tmp_path)

    assert wm_class == "kitty-acc-agent-codex"
    icon = tmp_path / "agent-command-center/agent-icons/codex.svg"
    entry = tmp_path / "applications/agent-command-center-codex.desktop"
    assert icon.is_file()
    assert "#10a37f" in icon.read_text(encoding="utf-8")
    desktop = entry.read_text(encoding="utf-8")
    assert "StartupWMClass=kitty-acc-agent-codex" in desktop
    assert str(icon) in desktop
    assert not (tmp_path / "applications/phrase-automation-agent-ca.desktop").exists()
    print(None)


def test_window_can_attach_in_place_only_for_branded_classes():
    """Generic Kitty must not keep a command-line agent; Phrase/ACC brands may.

    Parameters: none.
    Returns: None after asserting the in-place attach rules per window class.
    """
    print("parameters=none")
    assert icons.window_can_attach_in_place("grok", "kitty") is False
    assert icons.window_can_attach_in_place("grok", "") is False
    assert icons.window_can_attach_in_place("grok", None) is False
    assert icons.window_can_attach_in_place("grok", "kitty-agent-ga") is True
    assert icons.window_can_attach_in_place("grok", "kitty-agent-ca") is False
    assert icons.window_can_attach_in_place("grok", "kitty-acc-agent-grok") is True
    assert icons.window_can_attach_in_place("codex", "kitty-acc-agent-grok") is False
    assert icons.window_can_attach_in_place("grok", "kitty-acc-agent-codex") is False
    assert icons.window_can_attach_in_place("vibe", "kitty") is False
    assert icons.window_can_attach_in_place("vibe", "kitty-acc-agent-vibe") is True
    assert icons.window_can_attach_in_place("vibe", "kitty-acc-agent-codex") is False
    assert icons.window_can_attach_in_place("antigravity", "kitty") is False
    assert icons.window_can_attach_in_place("antigravity", "kitty-agent-aa") is True
    assert icons.window_can_attach_in_place("antigravity", "kitty-acc-agent-antigravity") is True
    assert icons.window_can_attach_in_place("antigravity", "kitty-acc-agent-codex") is False
    print(None)


def test_install_all_provider_window_icons_is_idempotent(tmp_path: Path):
    """A clean install and later refresh should produce the same complete set.

    Parameters: tmp_path - pytest fixture providing an isolated data home.
    Returns: None after asserting idempotent installation of every provider entry.
    """
    print(f"tmp_path={tmp_path}")
    expected = len(icons.PROVIDER_ICONS)

    assert icons.install_all_provider_window_icons(data_home=tmp_path) == expected
    assert icons.install_all_provider_window_icons(data_home=tmp_path) == expected
    assert len(list((tmp_path / "applications").glob("agent-command-center-*.desktop"))) == expected
    print(None)


def test_vibe_window_icon_uses_the_mistral_mark(tmp_path: Path):
    """Vibe sessions must brand their kitty window with the taskbar's mistral mark.

    Parameters: tmp_path - pytest fixture providing an isolated data home.
    Returns: None after asserting the vibe class, mistral artwork, and desktop entry.
    """
    print(f"tmp_path={tmp_path}")
    wm_class = icons.ensure_provider_window_icon("vibe", data_home=tmp_path)

    assert wm_class == "kitty-acc-agent-vibe"
    icon = tmp_path / "agent-command-center/agent-icons/vibe.svg"
    entry = tmp_path / "applications/agent-command-center-vibe.desktop"
    svg = icon.read_text(encoding="utf-8")
    assert "#FA500F" in svg
    assert "#FFAF01" in svg
    desktop = entry.read_text(encoding="utf-8")
    assert "StartupWMClass=kitty-acc-agent-vibe" in desktop
    assert "Name=Mistral Vibe (ACC)" in desktop
    assert str(icon) in desktop
    print(None)


def test_antigravity_window_icon_writes_branded_entry(tmp_path: Path):
    """Antigravity sessions must brand their kitty window with a dedicated class and icon.

    Parameters: tmp_path - pytest fixture providing an isolated data home.
    Returns: None after asserting the antigravity class, SVG icon, and desktop entry.
    """
    print(f"tmp_path={tmp_path}")
    wm_class = icons.ensure_provider_window_icon("antigravity", data_home=tmp_path)

    assert wm_class == "kitty-acc-agent-antigravity"
    icon = tmp_path / "agent-command-center/agent-icons/antigravity.svg"
    entry = tmp_path / "applications/agent-command-center-antigravity.desktop"
    assert icon.is_file()
    svg = icon.read_text(encoding="utf-8")
    assert "#4285F4" in svg
    assert "#EA4335" in svg
    assert "#FBBC05" in svg
    assert "#34A853" in svg
    assert "ag-arch" in svg
    desktop = entry.read_text(encoding="utf-8")
    assert "StartupWMClass=kitty-acc-agent-antigravity" in desktop
    assert "Name=Google Antigravity (ACC)" in desktop
    assert str(icon) in desktop
    print(None)


def test_claude_window_icon_uses_the_cli_terminal_mark(tmp_path: Path):
    """Claude taskbar icons must draw the same mark as the CLI terminal logo.

    Parameters: tmp_path - pytest fixture providing an isolated data home.
    Returns: None after asserting the window icon embeds the claude.svg path.
    """
    print(f"tmp_path={tmp_path}")
    import re

    cli_svg = (Path(__file__).resolve().parent.parent / "assets/afk-icons/claude.svg").read_text(encoding="utf-8")
    cli_path = re.search(r'<path d="([^"]+)"', cli_svg).group(1)
    icons.ensure_provider_window_icon("claude", data_home=tmp_path)
    svg = (tmp_path / "agent-command-center/agent-icons/claude.svg").read_text(encoding="utf-8")
    assert cli_path in svg
    assert "#d97757" in svg
    print(None)
