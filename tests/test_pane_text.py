"""Checks for the Python access to the native pane facts."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import pane_text  # noqa: E402
from agent_model_catalog import CODEX_STATUS_EFFORTS  # noqa: E402


@pytest.mark.parametrize("effort", CODEX_STATUS_EFFORTS)
def test_every_catalog_effort_is_read_from_the_status_row(effort: str) -> None:
    """The native pattern knows each effort of the Python catalog.

    Parameters: effort - catalog effort.
    Returns: None.
    """
    print(f"effort={effort}")
    pane = f"done\n\n› next\n\n  gpt-5.5 {effort} · 50% left · ~/work\n"
    assert pane_text.codex_footer_reasoning_effort(pane) == effort
    print(None)


def test_missing_and_damaged_captures_are_accepted() -> None:
    """An absent capture has no facts, and a lone surrogate does not fail.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert pane_text.live_text_box_draft_text(None) == ""
    assert not pane_text.pane_turn_in_progress(None)
    assert pane_text.live_text_box_draft_text("❯ typed \udcff") == "typed ?"
    print(None)


def test_one_capture_is_read_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Several questions about one capture cost one native call.

    Parameters: monkeypatch - replaces the native call.
    Returns: None.
    """
    print("monkeypatch=<fixture>")
    calls = []
    native = pane_text.acc_native.call

    def counted(*args: object, **fields: object) -> object:
        """Count and forward one native call.

        Parameters: args - logger and operation; fields - operation input.
        Returns: the native result.
        """
        print(f"operation={args[1]}")
        calls.append(args[1])
        result = native(*args, **fields)
        print("<redacted>")
        return result

    monkeypatch.setattr(pane_text.acc_native, "call", counted)
    pane = "● unique capture for the call count\n\n❯ typed"
    assert pane_text.live_text_box_has_draft(pane)
    assert pane_text.live_text_box_present(pane)
    assert not pane_text.pane_has_active_goal(pane)
    assert calls == ["pane_facts"]
    print(None)
