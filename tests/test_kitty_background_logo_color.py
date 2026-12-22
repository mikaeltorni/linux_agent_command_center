"""Public checks for task-category-colored faint harness backgrounds.

Verifies the shared TASK_COLORS palette mapping, per-category rendered PNG
tints and cache separation, syncer recoloring when a task category changes,
and publisher forwarding of each status entry's task category.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import MagicMock

import kitty_background_logo as logo
from agent_activity_age import TASK_COLORS
from agent_status_publisher import AgentStatusEntry, apply_outlines_from_entries
from test_kitty_background_logo import (
    _decode_filter0_rgba_png,
    _pixel,
    _target,
    _write_icon,
)


def test_logo_color_for_category_uses_task_palette_with_neutral_fallback():
    """Every task category maps to TASK_COLORS; empty/unknown use neutral.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    for category, color in TASK_COLORS.items():
        assert logo.logo_color_for_category(category) == color
        assert logo.logo_color_for_category(f"  {category.upper()} ") == color
    for invalid in ("", None, "unknown", "local-qwen"):
        assert logo.logo_color_for_category(invalid) == logo.NEUTRAL_LOGO_COLOR
    print(None)


def test_ensure_tinted_logo_png_renders_category_colors_and_separate_cache(
    tmp_path: Path,
):
    """Feature and bugfix logos tint separately and default to neutral.

    Parameters: tmp_path - isolated test directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    icon_dir = tmp_path / "icons"
    cache_dir = tmp_path / "cache"
    _write_icon(icon_dir, "codex", (220, 233, 238, 255))
    feature = logo.ensure_tinted_logo_png(
        "codex",
        icon_dir=icon_dir,
        cache_dir=cache_dir,
        color_hex=logo.logo_color_for_category("feature"),
        opacity=0.16,
        canvas_size=(40, 40),
    )
    bugfix = logo.ensure_tinted_logo_png(
        "codex",
        icon_dir=icon_dir,
        cache_dir=cache_dir,
        color_hex=logo.logo_color_for_category("bugfix"),
        opacity=0.16,
        canvas_size=(40, 40),
    )
    neutral = logo.ensure_tinted_logo_png(
        "codex",
        icon_dir=icon_dir,
        cache_dir=cache_dir,
        opacity=0.16,
        canvas_size=(40, 40),
    )
    assert len({feature, bugfix, neutral}) == 3
    expected_alpha = round(255 * 0.16)
    for path, expected_hex in (
        (feature, TASK_COLORS["feature"]),
        (bugfix, TASK_COLORS["bugfix"]),
        (neutral, logo.NEUTRAL_LOGO_COLOR),
    ):
        width, height, pixels = _decode_filter0_rgba_png(path.read_bytes())
        rgb = tuple(int(expected_hex[index : index + 2], 16) for index in (0, 2, 4))
        assert _pixel(pixels, width, 20, 20) == (*rgb, expected_alpha)
    print(None)


def test_syncer_recolors_logo_when_task_category_changes(tmp_path: Path):
    """A category change recolors the logo; repeats skip and unknown is neutral.

    Parameters: tmp_path - isolated test directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    icon_dir = tmp_path / "icons"
    cache_dir = tmp_path / "cache"
    _write_icon(icon_dir, "codex", (220, 233, 238, 255))
    calls: list[list[str]] = []

    def _run(argv, **kwargs):
        """Record one successful Kitty remote-control call.

        Parameters: argv - command arguments; kwargs - subprocess options.
        Returns: successful completed process.
        """
        print(f"argv={argv} kwargs={kwargs}")
        calls.append(list(argv))
        result = CompletedProcess(argv, 0, "", "")
        print(result)
        return result

    syncer = logo.KittyBackgroundLogoSync(
        run=_run,
        which=lambda name: "/usr/bin/kitty" if name == "kitty" else None,
        icon_dir=icon_dir,
        cache_dir=cache_dir,
        window_size=lambda window_id: (40, 40),
        opacity=0.16,
    )
    feature_style = {
        "note-1": logo.BackgroundLogoStyle(kind="codex", category="feature")
    }
    first = syncer.sync(styles=feature_style, targets=[_target()])
    assert len(calls) == 1
    assert Path(calls[0][8]).name.startswith("codex-4ade80-")
    assert syncer.sync(styles=feature_style, targets=[_target()]) == first
    assert len(calls) == 1

    bugfix = syncer.sync(
        styles={"note-1": logo.BackgroundLogoStyle(kind="codex", category="bugfix")},
        targets=[_target()],
    )
    assert bugfix != first
    assert len(calls) == 2
    assert Path(calls[1][8]).name.startswith("codex-f87171-")

    neutral = syncer.sync(
        styles={"note-1": logo.BackgroundLogoStyle(kind="codex", category="unknown")},
        targets=[_target()],
    )
    assert neutral != bugfix
    assert len(calls) == 3
    assert Path(calls[2][8]).name.startswith("codex-e4e7ed-")
    print(None)


def test_outline_publisher_forwards_entry_category_to_background_style(monkeypatch):
    """The publisher passes each status entry's task category to the syncer.

    Parameters: monkeypatch - pytest patching helper.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import agent_status_publisher as publisher

    target = _target(note_id="note-7")
    outline_syncer = MagicMock()
    outline_syncer.sync.return_value = {}
    background_syncer = MagicMock()
    background_syncer.sync.return_value = {}
    monkeypatch.setattr(
        publisher,
        "resolve_kitty_targets_for_tmux",
        lambda note_tmux: [target],
    )
    monkeypatch.setattr(publisher, "_get_outline_sync", lambda: outline_syncer)
    monkeypatch.setattr(
        publisher,
        "get_default_background_logo_sync",
        lambda: background_syncer,
    )
    entry = AgentStatusEntry(
        key="session-7",
        phase="RUNNING",
        last_activity_at=datetime(2026, 7, 23, 12, 0, tzinfo=timezone.utc),
        kind="claude",
        tmux_name="acc-claude-seven",
        note_id="note-7",
        category="bugfix",
    )
    apply_outlines_from_entries([entry])
    assert background_syncer.sync.call_args.kwargs["styles"] == {
        "note-7": logo.BackgroundLogoStyle(kind="claude", category="bugfix")
    }
    print(None)
