"""Send provider logos to a recorded Kitty through the native library."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PIL import Image

import agent_status_publisher as publisher
import kitty_background_logo as logo
from agent_activity_age import TASK_COLORS
from agent_status_publisher import AgentStatusEntry, apply_outlines_from_entries
from kitty_outline import DEFAULT_KITTY_LISTEN_ON, KittyOutlineTarget
from test_standalone_install_common import installed_tracker_modules

ROOT = Path(__file__).resolve().parent.parent
KINDS = sorted(path.stem for path in (ROOT / "assets/afk-icons").glob("*.svg"))
FAKE = """#!/bin/bash
echo "$*" >> "$FAKE_KITTY/calls"
[ ! -e "$FAKE_KITTY/broken" ]
"""


@pytest.fixture
def kitty(tmp_path, monkeypatch) -> Path:
    """Replace Kitty with a recording program.

    Parameters: tmp_path - isolated folder; monkeypatch - environment fixture.
    Returns: folder with `calls`; a file named `broken` makes Kitty fail.
    """
    print(f"tmp_path={tmp_path}")
    folder = tmp_path / "kitty"
    folder.mkdir()
    program = folder / "kitty"
    program.write_text(FAKE, encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:/usr/bin:/bin")
    monkeypatch.setenv("FAKE_KITTY", str(folder))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path / "state"))
    for name in ("ACC_KITTY_BACKGROUND_LOGO", "ACC_KITTY_BACKGROUND_LOGO_OPACITY"):
        monkeypatch.delenv(name, raising=False)
    print(folder)
    return folder


def calls(folder: Path) -> list[list[str]]:
    """Read the recorded commands.

    Parameters: folder - fake Kitty.
    Returns: the words of each command.
    """
    print(f"folder={folder}")
    path = folder / "calls"
    result = [line.split() for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
    print(result)
    return result


def target(note: str = "note-1", window: str = "7", listen_on: str = "unix:@acc-1") -> KittyOutlineTarget:
    """Describe one Kitty window.

    Parameters: note - terminal; window - Kitty window; listen_on - socket.
    Returns: the target.
    """
    print(f"note={note} window={window} listen_on={listen_on}")
    result = KittyOutlineTarget(note, listen_on, window, 0)
    print(result)
    return result


def draw(folder: Path, kind: str, category: str = "") -> Image.Image:
    """Send one logo and open its picture.

    Parameters: folder - fake Kitty; kind - harness; category - task category.
    Returns: the RGBA picture.
    """
    print(f"folder={folder} kind={kind} category={category}")
    style = logo.BackgroundLogoStyle(kind, category)
    assert logo.KittyBackgroundLogoSync().sync(styles={"note-1": style}, targets=[target()])
    result = Image.open(calls(folder)[-1][-2])
    print(result)
    return result


def test_sends_only_new_or_changed_logos(kitty) -> None:
    """Each window gets one command; repeats send none and a new category sends again.

    Parameters: kitty - fake Kitty.
    Returns: None.
    """
    print(f"kitty={kitty}")
    syncer = logo.KittyBackgroundLogoSync()
    targets = [target(), target(window="8"), target(note="other")]
    styles = {"note-1": logo.BackgroundLogoStyle("Codex", "feature")}
    first = syncer.sync(styles=styles, targets=targets)
    assert list(first) == ["note-1"]
    sent = calls(kitty)
    picture = sent[0][-2]
    assert sent == [
        ["@", "--to", "unix:@acc-1", "kitten", "--match", f"id:{window}", str(logo.KITTEN), picture, "0.5"]
        for window in ("7", "8")
    ]
    assert Path(picture).name.startswith(f"codex-{TASK_COLORS['feature'].lower()}-160-1024x1024-")
    assert syncer.sync(styles=styles, targets=targets) == first
    assert len(calls(kitty)) == 2
    styles = {"note-1": logo.BackgroundLogoStyle("codex", "bugfix")}
    assert syncer.sync(styles=styles, targets=targets) != first
    assert len(calls(kitty)) == 4
    assert syncer.sync(styles={}, targets=targets) == {}
    print(None)


def test_skips_unusable_windows_and_retries_failures(kitty) -> None:
    """The shared socket is not called, and a failed logo is tried again.

    Parameters: kitty - fake Kitty.
    Returns: None.
    """
    print(f"kitty={kitty}")
    syncer = logo.KittyBackgroundLogoSync()
    styles = {"note-1": logo.BackgroundLogoStyle()}
    for unusable in (target(listen_on=DEFAULT_KITTY_LISTEN_ON), target(listen_on=""), target(window="")):
        assert syncer.sync(styles=styles, targets=[unusable]) == {}
    assert calls(kitty) == []
    (kitty / "broken").touch()
    assert syncer.sync(styles=styles, targets=[target()]) == {}
    (kitty / "broken").unlink()
    assert list(syncer.sync(styles=styles, targets=[target()])) == ["note-1"]
    assert len(calls(kitty)) == 2
    print(None)


@pytest.mark.parametrize("setting", ["0", "false", "NO", " off "])
def test_user_can_turn_logos_off(kitty, monkeypatch, setting) -> None:
    """The setting stops every command.

    Parameters: kitty - fake Kitty; monkeypatch - environment fixture; setting - text that means off.
    Returns: None.
    """
    print(f"kitty={kitty} setting={setting}")
    monkeypatch.setenv("ACC_KITTY_BACKGROUND_LOGO", setting)
    styles = {"note-1": logo.BackgroundLogoStyle()}
    assert logo.KittyBackgroundLogoSync().sync(styles=styles, targets=[target()]) == {}
    assert calls(kitty) == []
    print(None)


@pytest.mark.parametrize("category", [*TASK_COLORS, "", "unknown"])
def test_color_follows_the_category(kitty, monkeypatch, category) -> None:
    """The picture has the category color at the chosen strength.

    Parameters: kitty - fake Kitty; monkeypatch - environment fixture; category - task category.
    Returns: None.
    """
    print(f"kitty={kitty} category={category}")
    monkeypatch.setenv("ACC_KITTY_BACKGROUND_LOGO_OPACITY", "0.4")
    pixels = {pixel for _, pixel in draw(kitty, "codex", category).getcolors(1 << 20) if pixel[3]}
    color = bytes.fromhex(TASK_COLORS.get(category, logo.NEUTRAL_LOGO_COLOR).lstrip("#"))
    assert {pixel[:3] for pixel in pixels} == {tuple(color)}
    assert max(pixel[3] for pixel in pixels) == 102
    print(None)


@pytest.mark.parametrize("kind", KINDS)
def test_every_icon_is_centered_and_sharp(kitty, kind) -> None:
    """Margins match on both axes, and soft edges stay narrow.

    Parameters: kitty - fake Kitty; kind - bundled icon.
    Returns: None.
    """
    print(f"kitty={kitty} kind={kind}")
    alpha = draw(kitty, kind).getchannel("A")
    left, top, right, bottom = alpha.getbbox()
    assert alpha.size == (1024, 1024)
    assert abs(left + right - 1024) <= 1 and abs(top + bottom - 1024) <= 1
    assert max(right - left, bottom - top) > 800
    assert alpha.getextrema()[1] == 41
    if kind in {"antigravity", "vibe"}:
        levels = alpha.histogram()
        assert sum(levels[26:37]) > sum(levels[1:]) / 5
    assert sum(alpha.histogram()[1:20]) < 1024 * 1024 * 0.08
    print(None)


def test_unknown_harness_gets_the_common_icon(kitty) -> None:
    """A new harness still has a logo.

    Parameters: kitty - fake Kitty.
    Returns: None.
    """
    print(f"kitty={kitty}")
    assert Path(draw(kitty, "brand-new").filename).name.startswith("generic-")
    print(None)


def test_claude_mark_is_symmetric(kitty) -> None:
    """The Claude mark has twelve equal rays and mirrors onto itself.

    Parameters: kitty - fake Kitty.
    Returns: None.
    """
    print(f"kitty={kitty}")
    alpha = draw(kitty, "claude").getchannel("A").point(lambda value: 255 if value > 20 else 0)
    painted = alpha.histogram()[255]
    for turn in (Image.Transpose.FLIP_LEFT_RIGHT, Image.Transpose.FLIP_TOP_BOTTOM, Image.Transpose.ROTATE_90):
        pairs = zip(alpha.tobytes(), alpha.transpose(turn).tobytes(), strict=True)
        assert sum(one != other for one, other in pairs) < painted * 0.01, turn
    reaches = []
    for ray in range(12):
        x, y = math.cos(math.radians(ray * 30)), math.sin(math.radians(ray * 30))
        reaches.append(max(r for r in range(512) if alpha.getpixel((int(512 + r * x), int(512 + r * y)))))
    assert max(reaches) - min(reaches) <= 3
    print(None)


def test_publisher_sends_kind_and_category(monkeypatch) -> None:
    """The publisher finds windows once and shares them with outlines and logos.

    Parameters: monkeypatch - replaces the lookups.
    Returns: None.
    """
    print("parameters=monkeypatch")
    outline, background, window = MagicMock(), MagicMock(), target("note-2")
    outline.sync.return_value = {"note-2": "outline"}
    monkeypatch.setattr(publisher, "resolve_kitty_targets_for_tmux", lambda note_tmux: [window])
    monkeypatch.setattr(publisher, "_get_outline_sync", lambda: outline)
    monkeypatch.setattr(publisher, "get_default_background_logo_sync", lambda: background)
    entry = AgentStatusEntry(
        key="session-2",
        phase="RUNNING",
        last_activity_at=datetime(2026, 7, 23, 12, 0, tzinfo=timezone.utc),
        kind="codex",
        tmux_name="acc-codex-two",
        note_id="note-2",
        category="bugfix",
    )
    assert apply_outlines_from_entries([entry]) == {"note-2": "outline"}
    assert background.sync.call_args.kwargs == {
        "styles": {"note-2": logo.BackgroundLogoStyle("codex", "bugfix")},
        "targets": [window],
    }
    print(None)


def test_installers_ship_logos() -> None:
    """Both installers copy the icons, and the former helper modules are gone.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    names = {name for name in installed_tracker_modules() if name.startswith("kitty_background")}
    assert names == {"kitty_background_logo.py", "kitty_background_logo_kitten.py"}
    for installer in ("lib/codex_agent_tracker.sh", "scripts/install_standalone.sh"):
        text = (ROOT / installer).read_text(encoding="utf-8")
        assert "{png,svg}" in text and "librsvg2-common" in text, installer
    print(None)
