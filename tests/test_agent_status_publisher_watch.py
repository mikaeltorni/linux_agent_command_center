"""agent_status_publisher checks: question watch between status passes."""

from __future__ import annotations

import subprocess
import threading

import pytest

import agent_status_publisher as publisher

PROMPT = " Do you want to proceed?\n ❯ 1. Yes\n   2. No\n\n Esc to cancel · Tab to amend\n"
WORKING = "* Smooshing… (4m 45s)\n  esc to interrupt\n"
ENTRIES = [
    {"tmux_name": "acc-a", "kind": "claude"},
    {"tmux_name": "acc-b", "kind": "claude"},
    {"tmux_name": "", "kind": "claude"},
]


@pytest.mark.parametrize(("before", "after"), [(WORKING, PROMPT), (PROMPT, WORKING)])
def test_rest_ends_when_a_prompt_opens_or_closes(monkeypatch, before, after):
    """A changed prompt starts the next pass; an unchanged one does not.
    Parameters: monkeypatch - publisher overrides; before - first pane; after - changed pane.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} before={before!r} after={after!r}")
    panes = {"acc-a": WORKING, "acc-b": before}
    monkeypatch.setattr(publisher, "capture_visible_panes", lambda names: dict(panes))
    stop = threading.Event()
    seen: dict[str, bool] = {}
    assert publisher.rest_until_question_change(stop, 0.0, ENTRIES, seen) is False
    assert publisher.rest_until_question_change(stop, 0.01, ENTRIES, seen) is False
    panes["acc-b"] = after
    assert publisher.rest_until_question_change(stop, 60.0, ENTRIES, seen) is True
    assert seen == {"acc-a": False, "acc-b": after == PROMPT}
    # A failed read keeps the last answer and must not start a pass.
    panes.clear()
    assert publisher.rest_until_question_change(stop, 0.01, ENTRIES, seen) is False
    assert seen["acc-b"] is (after == PROMPT)
    stop.set()
    assert publisher.rest_until_question_change(stop, 60.0, ENTRIES, seen) is False
    print(None)


def test_visible_panes_are_read_with_one_command(monkeypatch):
    """One tmux call returns every pane, and failures return no panes.
    Parameters: monkeypatch - subprocess replacement.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    calls = []

    def run(command, **options):
        """Answer the batched command with one block per requested pane.
        Parameters: command - tmux arguments; options - subprocess options.
        Returns: the completed command.
        """
        print(f"command={command} options={options}")
        calls.append(command)
        markers = [part for part in command if part.endswith(("acc-a", "acc-b")) and part.startswith("@@")]
        result = subprocess.CompletedProcess(command, 1, f"{markers[0]}\none\ntwo\n{markers[1]}\nthree\n", "")
        print(result)
        return result

    monkeypatch.setattr(publisher.subprocess, "run", run)
    monkeypatch.setattr(publisher.shutil, "which", lambda name: "/usr/bin/tmux")
    assert publisher.capture_visible_panes(["acc-a", "acc-b"]) == {"acc-a": "one\ntwo", "acc-b": "three"}
    assert len(calls) == 1
    assert publisher.capture_visible_panes([]) == {}
    assert len(calls) == 1

    def timeout(command, **options):
        """Fail like an unresponsive tmux server.
        Parameters: command - tmux arguments; options - subprocess options.
        Returns: None; always raises.
        """
        print(f"command={command} options={options}")
        raise subprocess.TimeoutExpired(command, 2)

    monkeypatch.setattr(publisher.subprocess, "run", timeout)
    assert publisher.capture_visible_panes(["acc-a"]) == {}
    print(None)
