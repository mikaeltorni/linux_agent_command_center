"""Finding agent windows asks tmux once and reuses window IDs between passes."""

from __future__ import annotations

import collections
import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

import kitty_outline as outline

CLIENTS = "acc-a\t101\nacc-a\t102\nacc-b\t103\nacc-a2\t104\n"


class FakeCommands:
    """Answer tmux and Kitty queries from memory and count them."""

    def __init__(self, address: str) -> None:
        """Start with working commands.

        Parameters: self - fake commands; address - prefix that keeps cached IDs apart between tests.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} address={address}", file=sys.stderr)
        self.address, self.offset = address, 1000
        self.kitty_status = self.tmux_status = 0
        self.counts: collections.Counter[str] = collections.Counter()
        print(None, file=sys.stderr)

    def run(self, command: list[str], **options: object) -> subprocess.CompletedProcess[str]:
        """Answer one command.

        Parameters: self - fake commands; command - argv; options - ignored run options.
        Returns: the completed process.
        """
        print(f"self={object.__repr__(self)} command={command} options={options}", file=sys.stderr)
        if "list-clients" in command:
            self.counts["list-clients"] += 1
            result = subprocess.CompletedProcess(command, self.tmux_status, CLIENTS, "")
        else:
            self.counts["ls"] += 1
            pid = int(command[command.index("--to") + 1].rsplit("-", 1)[1])
            payload = [{"platform_window_id": self.offset + pid, "tabs": [{"windows": [{"id": 1}]}]}]
            result = subprocess.CompletedProcess(command, self.kitty_status, json.dumps(payload), "")
        print(result, file=sys.stderr)
        return result

    def lookup(self, tmux: str | None = "/usr/bin/tmux") -> dict[str, list[int]]:
        """Look up the windows of three notes.

        Parameters: self - fake commands; tmux - tmux path, or None when it is not installed.
        Returns: window IDs for each note that has a window.
        """
        print(f"self={object.__repr__(self)} tmux={tmux}", file=sys.stderr)
        targets = outline.resolve_kitty_targets_for_tmux(
            {"note-a": "acc-a", "note-b": "acc-b", "note-c": "acc-c"},
            run=self.run,
            which=lambda name: tmux if name == "tmux" else f"/usr/bin/{name}",
            environ_for=lambda pid: {"KITTY_WINDOW_ID": "1", "KITTY_LISTEN_ON": f"unix:@{self.address}-{pid}"},
        )
        result: dict[str, list[int]] = {}
        for target in targets:
            result.setdefault(target.note_id, []).append(target.platform_window_id)
        print(result, file=sys.stderr)
        return result


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Control the time the lookup sees.

    Parameters: monkeypatch - pytest patcher.
    Returns: a one-item list holding the current monotonic time.
    """
    print(f"monkeypatch={monkeypatch}", file=sys.stderr)
    now = [500.0]
    names = outline.resolve_kitty_targets_for_tmux.__globals__
    monkeypatch.setitem(names, "time", SimpleNamespace(monotonic=lambda: now[0]))
    print(now, file=sys.stderr)
    return now


def test_window_ids_are_reused_until_they_expire(clock: list[float]) -> None:
    """Repeated passes ask tmux once each and Kitty only after ten seconds.

    Parameters: clock - controlled time.
    Returns: None.
    """
    print(f"clock={clock}", file=sys.stderr)
    commands = FakeCommands("reuse")
    first = {"note-a": [1101, 1102], "note-b": [1103]}
    assert commands.lookup() == first
    assert commands.counts == {"list-clients": 1, "ls": 3}
    commands.offset = 2000
    clock[0] += 9
    assert commands.lookup() == first
    assert commands.counts == {"list-clients": 2, "ls": 3}
    clock[0] += 2
    assert commands.lookup() == {"note-a": [2101, 2102], "note-b": [2103]}
    assert commands.counts == {"list-clients": 3, "ls": 6}
    print(None, file=sys.stderr)


def test_unknown_window_id_is_retried_on_the_next_pass(clock: list[float]) -> None:
    """A window Kitty could not name yet is looked up again at once.

    Parameters: clock - controlled time.
    Returns: None.
    """
    print(f"clock={clock}", file=sys.stderr)
    commands = FakeCommands("retry")
    commands.kitty_status = 1
    assert commands.lookup() == {"note-a": [0, 0], "note-b": [0]}
    commands.kitty_status = 0
    assert commands.lookup() == {"note-a": [1101, 1102], "note-b": [1103]}
    print(None, file=sys.stderr)


@pytest.mark.parametrize(("tmux", "status"), [(None, 0), ("/usr/bin/tmux", 1)], ids=["not-installed", "no-server"])
def test_no_windows_without_a_tmux_server(clock: list[float], tmux: str | None, status: int) -> None:
    """Without tmux there are no windows and Kitty is not asked.

    Parameters: clock - controlled time; tmux - tmux path or None; status - tmux exit status.
    Returns: None.
    """
    print(f"clock={clock} tmux={tmux} status={status}", file=sys.stderr)
    commands = FakeCommands("missing")
    commands.tmux_status = status
    assert commands.lookup(tmux) == {}
    assert commands.counts["ls"] == 0
    print(None, file=sys.stderr)
