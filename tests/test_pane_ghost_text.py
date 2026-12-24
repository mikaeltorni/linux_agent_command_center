"""Suggested composer text is not a draft; typed text still is."""
from __future__ import annotations

import shlex
import shutil
import subprocess
import sys
import time

import pytest

import stale_pane_monitor
from agent_phase_resolve import live_text_box_draft_text, live_text_box_present

RULE = "─" * 60
FOOTER = "  ⏵⏵ bypass permissions on (shift+tab to cycle)"


@pytest.fixture
def capture_screen(monkeypatch, tmp_path):
    """Provide a function that shows a screen in private tmux and captures it.

    Parameters: monkeypatch - routes the capture; tmp_path - socket and screen files.
    Returns: yields the capture function, then stops the private server.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    if not shutil.which("tmux"):
        pytest.skip("tmux required for terminal integration")
    socket = str(tmp_path / "tmux.sock")
    run = subprocess.run

    def isolated_run(argv, **kwargs):
        """Send tmux commands to the private server.

        Parameters: argv - command; kwargs - subprocess options.
        Returns: completed process.
        """
        print(f"argv={argv} kwargs={kwargs}")
        if argv[0] == "tmux":
            argv = ["tmux", "-S", socket, "-f", "/dev/null", *argv[1:]]
        result = run(argv, **kwargs)
        print(result)
        return result

    def capture(screen: str) -> str:
        """Draw a screen in a new pane and read it through the tracker.

        Parameters: screen - terminal output including styling.
        Returns: text reported by capture_pane_tail.
        """
        print(f"screen={screen!r}")
        source = tmp_path / "screen"
        source.write_text(screen + "\nREADY", encoding="utf-8")
        code = f"import sys,time;sys.stdout.write(open({str(source)!r},encoding='utf-8').read());sys.stdout.flush();time.sleep(60)"
        isolated_run(["tmux", "kill-server"], capture_output=True)
        isolated_run(
            ["tmux", "-u", "new-session", "-d", "-s", "ghost", "-x", "80", "-y", "24",
             shlex.join([sys.executable, "-X", "utf8", "-c", code])],
            check=True,
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            pane = stale_pane_monitor.capture_pane_tail("ghost", line_count=0) or ""
            if "READY" in pane:
                result = pane.replace("READY", "")
                print(result)
                return result
            time.sleep(0.05)
        pytest.fail(f"screen was not drawn: {pane!r}")

    monkeypatch.setattr(stale_pane_monitor.subprocess, "run", isolated_run)
    yield capture
    isolated_run(["tmux", "kill-server"], capture_output=True)
    print(None)


@pytest.mark.parametrize(
    ("composer", "expected"),
    [
        ("❯\u00a0\x1b[2mpush it\x1b[0m", ""),
        ("❯\u00a0\x1b[7mp\x1b[0;2mush it\x1b[0m", ""),
        ("❯\u00a0\x1b[2mtest it with many\n  subagents running\x1b[0m", ""),
        ("❯\u00a0/go\x1b[2mal\x1b[0m", "/go"),
        ("❯\u00a0push it", "push it"),
        ("❯\u00a0\x1b[38;5;2mpush it\x1b[0m", "push it"),
        ("❯\u00a0\x1b[38;2;2;2;2mpush it\x1b[0m", "push it"),
        ("❯\u00a0pus\x1b[7mh\x1b[0m it", "push it"),
        ("❯\u00a0\x1b[2mfaint\x1b[22m typed", "faint typed"),
        ("❯\u00a0", ""),
    ],
    ids=["suggestion", "cursor-on-suggestion", "wrapped-suggestion", "typed-prefix",
         "typed", "indexed-colour-2", "rgb-colour-2", "cursor-in-typed",
         "typed-after-faint", "empty"],
)
def test_only_typed_composer_text_is_a_draft(capture_screen, composer, expected):
    """Faint text trailing the cursor is a suggestion; everything else is typed.

    Parameters: capture_screen - tmux capture; composer - styled input box;
        expected - typed text.
    Returns: None.
    """
    print(f"capture_screen={capture_screen} composer={composer!r} expected={expected!r}")
    pane = capture_screen(f"● Done.\n\n{RULE}\n{composer}\n{RULE}\n{FOOTER}")
    assert live_text_box_present(pane)
    assert live_text_box_draft_text(pane) == expected
    print(None)


def test_faint_text_outside_the_composer_is_kept(capture_screen):
    """Faint output, links and footers stay readable to the other detectors.

    Parameters: capture_screen - tmux capture.
    Returns: None.
    """
    print(f"capture_screen={capture_screen}")
    pane = capture_screen(
        "\x1b[2mfaint output\x1b[0m \x1b]8;;https://example.com\x1b\\link\x1b]8;;\x1b\\\n"
        f"{RULE}\n❯\u00a0\x1b[2mpush it\x1b[0m\n{RULE}\n\x1b[2m{FOOTER}\x1b[0m"
    )
    assert "faint output link" in pane
    assert FOOTER in pane
    assert "push it" not in pane
    assert "\x1b" not in pane
    print(None)
