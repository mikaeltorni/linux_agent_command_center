"""Public regression: an F2 rename recolors its own Kitty logo at once."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

import kitty_background_logo_push as logo_push
import summary_rename
import tracker_sessions as sessions
from agent_activity_age import TASK_COLORS
from kitty_outline import KittyOutlineTarget


@pytest.fixture
def renamed_session(monkeypatch, tmp_path: Path) -> dict:
    """Register two sessions and record Kitty lookups and remote commands.

    Parameters: monkeypatch - pytest patching helper; tmp_path - isolated state.
    Returns: state root, looked-up session mappings and recorded commands.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    monkeypatch.delenv("ACC_KITTY_BACKGROUND_LOGO", raising=False)
    lookups: list[dict[str, str]] = []
    commands: list[list[str]] = []
    for name in ("picked", "other"):
        sessions.record_session(
            kind="claude", project_path="/tmp/demo", project_name="demo",
            summary="Original", tmux_name=f"acc-{name}", session_id=name,
            launch_env={"ACC_FEATURE_KEY": name}, root=tmp_path,
        )

    def resolve(note_tmux):
        """Return one Kitty window for the requested sessions.

        Parameters: note_tmux - outline id to tmux name mapping.
        Returns: resolved target list.
        """
        print(f"note_tmux={note_tmux}")
        lookups.append(dict(note_tmux))
        result = [
            KittyOutlineTarget(note_id=key, listen_on="unix:@test", window_id="7", platform_window_id=9)
            for key in note_tmux
        ]
        print(result)
        return result

    def run(argv, **kwargs):
        """Record one remote-control command.

        Parameters: argv - command; kwargs - subprocess options.
        Returns: successful completed process.
        """
        print(f"argv={argv} kwargs={kwargs}")
        commands.append(list(argv))
        result = subprocess.CompletedProcess(argv, 0, "", "")
        print(result)
        return result

    monkeypatch.setattr(logo_push, "resolve_kitty_targets_for_tmux", resolve)
    build = logo_push.KittyBackgroundLogoSync
    monkeypatch.setattr(
        logo_push, "KittyBackgroundLogoSync",
        lambda: build(run=run, which=lambda name: f"/bin/{name}", cache_dir=tmp_path / "logos"),
    )
    monkeypatch.setattr(summary_rename, "apply_session_window_title", lambda *args: None)
    result = {"root": tmp_path, "lookups": lookups, "commands": commands}
    print(result)
    return result


@pytest.mark.parametrize("category", ["bugfix", "docs"])
def test_rename_recolors_only_its_own_logo(renamed_session, category: str) -> None:
    """Apply the picked color before rename returns, without scanning sessions.

    Parameters: renamed_session - recorded rename environment; category - F2 pick.
    Returns: None.
    """
    print(f"renamed_session={renamed_session} category={category}")
    summary_rename.rename_summary("picked", "New title", category=category, root=renamed_session["root"])
    assert [list(item.values()) for item in renamed_session["lookups"]] == [["acc-picked"]]
    assert len(renamed_session["commands"]) == 1
    command = " ".join(renamed_session["commands"][0])
    assert "id:7" in command
    assert f"claude-{TASK_COLORS[category].lstrip('#').lower()}-" in command
    print(None)


def test_logo_failure_keeps_the_rename(renamed_session, monkeypatch) -> None:
    """Save the title and category even when Kitty lookup fails.

    Parameters: renamed_session - recorded rename environment; monkeypatch - patch helper.
    Returns: None.
    """
    print(f"renamed_session={renamed_session} monkeypatch={monkeypatch}")

    def fail(note_tmux):
        """Raise the lookup failure.

        Parameters: note_tmux - requested sessions.
        Returns: None.
        """
        print(f"note_tmux={note_tmux}")
        raise OSError("kitty unavailable")

    monkeypatch.setattr(logo_push, "resolve_kitty_targets_for_tmux", fail)
    result = summary_rename.rename_summary("picked", "New title", category="docs", root=renamed_session["root"])
    assert (result["summary"], result["category"]) == ("New title", "docs")
    assert renamed_session["commands"] == []
    print(None)


def test_disabled_logos_skip_the_window_lookup(renamed_session, monkeypatch) -> None:
    """Respect the logo opt-out during a rename.

    Parameters: renamed_session - recorded rename environment; monkeypatch - patch helper.
    Returns: None.
    """
    print(f"renamed_session={renamed_session} monkeypatch={monkeypatch}")
    monkeypatch.setenv("ACC_KITTY_BACKGROUND_LOGO", "0")
    summary_rename.rename_summary("picked", "New title", category="docs", root=renamed_session["root"])
    assert renamed_session["lookups"] == renamed_session["commands"] == []
    print(None)
