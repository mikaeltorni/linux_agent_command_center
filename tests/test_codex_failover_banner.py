"""test_codex_failover checks: banner scenarios (split from tests/test_codex_failover.py)."""

import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
import pytest
import codex_failover
import tracker_sessions as sessions
from kitty_outline_helper import BannerSpec, TerminalBannerHost
from rate_limit_timer import terminal_banners_for_entries

from test_codex_failover_common import _codex_row, _running_inputs, _seed_target, state


def test_terminal_banner_shows_the_failover_target_suffix():
    """The top-left banner reads CX1→2 while a failover target is set.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    entries = [
        {"note_id": "n1", "tmux_name": "acc-a", "kind": "codex", "codex_instance": "1"}
    ]
    banners = terminal_banners_for_entries(entries, status={}, failover_targets={"n1": 2})
    assert banners["n1"].prefix == "CX1→2"
    banners = terminal_banners_for_entries(entries, status={}, failover_targets={"n1": 1})
    assert banners["n1"].prefix == "CX1"
    banners = terminal_banners_for_entries(entries, status={})
    assert banners["n1"].prefix == "CX1"
    print(None)


def test_old_rotation_cannot_divert_a_blocked_taskbar_destination(state):
    """Wait for the selected tile even if an old console allowed rotation.

    Parameters: state - isolated registry.
    Returns: None.
    """
    print(f"state={state}")
    row = _codex_row(state)
    with sessions.locked_registry(state) as registry:
        registry["sessions"][row["id"]].update(codex_failover_target=2, codex_failover_forever=True)
    accounts = [
        dict(id=i, authenticated=True, available=True, failover_target=2 if i == 1 else None,
             windows=[dict(label="5h", used_percent=used, resets_at=2000)])
        for i, used in ((1, 100), (2, 100), (3, 10))
    ]
    before = sessions.list_sessions(root=state)
    quota = {"clis": {"codex": {"enabled": True, "instances": accounts}}}
    run = lambda: codex_failover.auto_failover_once(
        before, quota=quota, root=state, now=1000, tmux_has_session=lambda _: True,
        retarget_fn=lambda *_: 0,
    )
    assert run() == []
    accounts[1]["windows"][0]["used_percent"] = 20
    assert run() == [dict(session_id=row["id"], from_instance=1, to_instance=2, status=0)]
    assert sessions.list_sessions(root=state) == before
    print(None)


def test_terminal_banner_shows_forever_marker():
    """The banner reads CX1→2∞ while forever-cycling failover is on.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    entries = [
        {"note_id": "n1", "tmux_name": "acc-a", "kind": "codex", "codex_instance": "1"}
    ]
    banners = terminal_banners_for_entries(
        entries, status={}, failover_targets={"n1": 2}, failover_forever={"n1": True}
    )
    assert banners["n1"].prefix == "CX1→2∞"
    banners = terminal_banners_for_entries(entries, status={}, failover_forever={"n1": True})
    assert banners["n1"].prefix == "CX1∞"
    banners = terminal_banners_for_entries(
        entries, status={}, failover_targets={"n1": 2}
    )
    assert banners["n1"].prefix == "CX1→2"
    print(None)


def test_parse_and_compose_codex_banner_forever_marker():
    """The ∞ marker round-trips through the parse and compose helpers.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from kitty_outline_helper import parse_cli_banner
    from rate_limit_timer import cli_banner_identity

    assert parse_cli_banner("CX1→2∞ · 5h") == ("CX1", 2, True, " · 5h")
    assert parse_cli_banner("CX1→2 · 5h") == ("CX1", 2, False, " · 5h")
    assert parse_cli_banner("CX1∞") == ("CX1", 0, True, "")
    assert parse_cli_banner("CX1") == ("CX1", 0, False, "")
    assert parse_cli_banner("GK1") == ("GK1", 0, False, "")
    assert parse_cli_banner("VB1→CX2∞ · monthly") == ("VB1", "CX2", True, " · monthly")
    assert cli_banner_identity("CX1", 2, True) + " · 5h" == "CX1→2∞ · 5h"
    assert cli_banner_identity("CX1", 0, True) == "CX1∞"
    assert cli_banner_identity("CX1", 2, False) == "CX1→2"
    print(None)


def test_banner_background_teal_and_forever_flag():
    """Teal background tracks the target; the forever flag tracks the marker.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from kitty_outline_helper import BANNER_BG_RGB, CODEX_FAILOVER_BG_RGB, BannerSpec

    spec = BannerSpec("CX1→2∞", 0, (192, 132, 252))
    assert spec.background_rgb == CODEX_FAILOVER_BG_RGB
    assert spec.cycle_forever is True
    spec = BannerSpec("CX1→2", 0, (192, 132, 252))
    assert spec.background_rgb == CODEX_FAILOVER_BG_RGB
    assert spec.cycle_forever is False
    spec = BannerSpec("CX1∞", 0, (192, 132, 252))
    assert spec.background_rgb == BANNER_BG_RGB
    assert spec.cycle_forever is True
    print(None)


def test_banner_paints_purple_outline_only_in_forever_mode(monkeypatch):
    """place() draws the purple square outline only when the ∞ marker is set.

    Parameters: monkeypatch - fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import kitty_outline_helper as helper

    monkeypatch.setattr(helper, "_X11", MagicMock())
    display = MagicMock()
    display.text_extents.return_value = (120, 14, 11)
    banner = TerminalBannerHost(display, "n1", align="left")
    banner.win = 7
    banner._draw = object()
    banner._ensure_window = lambda: True
    banner._paint = lambda text, ascent: None

    banner.spec = BannerSpec(prefix="CX1→2∞", deadline=0, rgb=(192, 132, 252))
    banner.place(100, 200, 800, thickness=4, parent=None, offset=None, now=1.0)
    display.paint_rect_outline.assert_called_once()
    args = display.paint_rect_outline.call_args[0]
    assert args[0] == 7
    assert args[3] == helper.CODEX_FAILOVER_FOREVER_RGB

    display.paint_rect_outline.reset_mock()
    banner.spec = BannerSpec(prefix="CX1→2", deadline=0, rgb=(192, 132, 252))
    banner.place(100, 200, 800, thickness=4, parent=None, offset=None, now=3.0)
    display.paint_rect_outline.assert_not_called()
    print(None)
