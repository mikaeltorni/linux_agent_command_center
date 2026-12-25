"""AFK card change details: unpushed commits, unreviewed commits and line delta."""
import json
from unittest.mock import MagicMock

import pytest

from test_afk_indicator_common import _load_afk_module


STATS = {"paths": ["/w/a"], "commits": 140, "additions": 56707, "deletions": 56254}


def _drawn(monkeypatch, tmp_path, row, stats, screen=1920):
    """Draw one session through the dashboard watcher.

    Parameters: monkeypatch - isolated probes; tmp_path - state directory; row - session fields; stats - review totals; screen - width.
    Returns: (text, color) pairs of the change row.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} row={row} stats={stats} screen={screen}")
    module = _load_afk_module("afk_review")
    canvas = MagicMock()
    canvas.winfo_width.return_value = screen
    canvas.winfo_height.return_value = 1080
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=MagicMock()), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: f"{screen}x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    entry = {"tmux_name": "acc-a", "phase": "RUNNING", "kind": "claude", **row}
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [entry]}))
    if stats is not None:
        (tmp_path / "session_review_stats.json").write_text(json.dumps({"acc-a": stats}))
    module.watch()
    result = [(call.kwargs["text"], call.kwargs["fill"]) for call in canvas.create_text.call_args_list
              if call.kwargs.get("tags") == "review-details"]
    print(result)
    return result


def test_card_shows_colored_change_details(monkeypatch, tmp_path):
    """Show every tooltip detail with its own color.

    Parameters: monkeypatch - isolated probes; tmp_path - state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    drawn = _drawn(monkeypatch, tmp_path, {"worktree_unpushed": 128, "review_worktrees": ["/w/a"]}, STATS)
    assert [item for item in drawn if item[0] != "·"] == [
        ("↑128", "#7cc4ff"), ("140 unreviewed commits", "#f5c451"), ("+56707", "#4ade80"), ("-56254", "#f87171")]
    print(None)


@pytest.mark.parametrize("row, stats, expected", [
    ({"worktree_unpushed": 3}, None, ["↑3"]),
    ({"worktree_unpushed": 3, "review_worktrees": ["/w/b"]}, STATS, ["↑3"]),
    ({"worktree_unpushed": True, "review_worktrees": ["/w/a"]}, {**STATS, "commits": 1}, ["1 unreviewed commit", "·", "+56707", "-56254"]),
    ({"review_worktrees": ["/w/a"]}, {**STATS, "commits": 0, "additions": 2, "deletions": 0}, ["+2", "-0"]),
    ({"worktree_unpushed": 0, "review_worktrees": ["/w/a"]}, {**STATS, "commits": 0, "additions": 0, "deletions": 0}, []),
    ({"review_worktrees": ["/w/a"]}, {**STATS, "commits": "x"}, []),
])
def test_card_change_details_variants(monkeypatch, tmp_path, row, stats, expected):
    """Omit missing, stale, empty and malformed totals.

    Parameters: monkeypatch - isolated probes; tmp_path - state directory; row, stats - inputs; expected - drawn texts.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} row={row} stats={stats} expected={expected}")
    assert [text for text, _color in _drawn(monkeypatch, tmp_path, row, stats)] == expected
    print(None)


@pytest.mark.parametrize("width, commits", [(1000, "140 unreviewed commits"), (280, "140 commits"), (180, None)])
def test_change_details_shorten_on_narrow_cards(width, commits):
    """Shorten and then drop the commit text while keeping the delta.

    Parameters: width - available room; commits - expected commit text or None.
    Returns: None.
    """
    print(f"width={width} commits={commits}")
    module = _load_afk_module("afk_review_narrow")
    canvas = MagicMock()
    module.draw_review_details.__globals__["measure_card_text"] = lambda canvas, text, size, bold: len(text) * 8
    module.draw_review_details(canvas, {"worktree_unpushed": 128, "review_stats": STATS}, 0, 0, width, 1)
    texts = [call.kwargs["text"] for call in canvas.create_text.call_args_list]
    assert texts[0] == "↑128" and texts[-2:] == ["+56707", "-56254"]
    assert [text for text in texts if "commit" in text] == ([commits] if commits else [])
    print(None)
