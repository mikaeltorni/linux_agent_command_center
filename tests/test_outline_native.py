"""Drive the native outlines through their Python calls, their program and a private display."""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

import kitty_outline
from agent_activity_age import ActivityAgeBanner
from kitty_outline import KittyOutlineSync, KittyOutlineTarget, OutlineNoteInput
from test_standalone_install_common import installed_tracker_modules

ROOT = Path(__file__).resolve().parent.parent
PROGRAM = ROOT / "target/release/acc-outline-helper"
TARGET = KittyOutlineTarget("one", "unix:@acc-1", "7", 77, 5)


def wait_for(check: Callable[[], object], seconds: float = 8) -> object:
    """Repeat a check until it holds.

    Parameters: check - returns a true value when done; seconds - longest wait.
    Returns: the last value of the check.
    """
    print(f"seconds={seconds}")
    end = time.monotonic() + seconds
    while not (result := check()) and time.monotonic() < end:
        time.sleep(0.02)
    print(result)
    return result


def script(path: Path, body: str) -> Path:
    """Write a program that replaces a desktop tool.

    Parameters: path - file to write; body - shell commands.
    Returns: the file.
    """
    print(f"path={path}")
    path.write_text(f"#!/bin/bash\n{body}\n", encoding="utf-8")
    path.chmod(0o755)
    print(path)
    return path


@pytest.fixture
def outlines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[KittyOutlineSync, Path]]:
    """Record what the outline program and Kitty receive.

    Parameters: tmp_path - isolated folder; monkeypatch - environment fixture.
    Returns: the outlines and the folder with `lines` and `kitty`.
    """
    print(f"tmp_path={tmp_path}")
    script(tmp_path / "kitty", f'echo "$*" >> {tmp_path}/calls')
    script(tmp_path / "xdotool", "echo 0")
    helper = script(tmp_path / "helper", f"exec cat >> {tmp_path}/lines")
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    monkeypatch.setenv("DISPLAY", ":none")
    monkeypatch.setenv("XAUTHORITY", "none")
    monkeypatch.setattr(kitty_outline, "_program", lambda: str(helper))
    result = KittyOutlineSync()
    result.close()
    yield result, tmp_path
    result.close()
    print(None)


def test_sync_sends_only_changes(outlines: tuple[KittyOutlineSync, Path]) -> None:
    """A terminal is described once, then only what changed is sent, and it is removed at the end.

    Parameters: outlines - outlines with recording programs.
    Returns: None.
    """
    print("outlines=<recorded>")
    syncer, folder = outlines
    lines = lambda: (folder / "lines").read_text(encoding="utf-8").splitlines() if (folder / "lines").exists() else []
    state = {
        "notes": [OutlineNoteInput("one", (1, 2, 3))], "targets": [TARGET],
        "rate_limit_timers": {"one": SimpleNamespace(prefix="CX1", deadline=9, rgb=(1, 2, 3))},
        "activity_ages": {"one": ActivityAgeBanner(since=40, running=True, rgb=(4, 5, 6))},
        "workflow_projects": {"one": "/p/workflow.md"},
    }
    assert syncer.sync(phases={"one": "RUNNING"}, **state) == {"one": "RUNNING"}
    assert wait_for(lambda: len(lines()) >= 5)
    first = {line.split()[0]: line.split() for line in lines()}
    assert first["UPSERT"][1:3] == ["one", "77"] and first["PROGRESS"][2] == "1"
    assert base64.b64decode(first["LABEL"][6]) == b"CX1"
    assert first["AGE"][2:7] == ["4", "5", "6", "40", "run"]
    assert base64.b64decode(first["WORKFLOW"][2]) == b"/p/workflow.md"
    count = len(lines())
    syncer.sync(phases={"one": "RUNNING"}, **state)
    syncer.sync(phases={"one": "RUNNING"}, **{**state, "activity_ages": {}})
    assert wait_for(lambda: len(lines()) > count)
    assert lines()[count:] == ["AGE one -"]
    syncer.sync(phases={}, **state)
    assert wait_for(lambda: lines()[-1] == "REMOVE one")
    print(None)


def test_restarted_program_gets_everything_again(outlines: tuple[KittyOutlineSync, Path]) -> None:
    """After the program ended, the next update starts it and sends the full state.

    Parameters: outlines - outlines with recording programs.
    Returns: None.
    """
    print("outlines=<recorded>")
    syncer, folder = outlines
    found = lambda: (folder / "lines").read_text().count("UPSERT") if (folder / "lines").exists() else 0
    for expected in (1, 2):
        syncer.sync(notes=[], phases={"one": "DONE"}, targets=[TARGET])
        assert wait_for(lambda: found() == expected)
        syncer.close()
    print(None)


def test_missing_program_is_reported(
    outlines: tuple[KittyOutlineSync, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture,
) -> None:
    """The publisher continues when the outline program is not installed.

    Parameters: outlines - outlines with recording programs; monkeypatch - replaces the program; capsys - output fixture.
    Returns: None.
    """
    print("outlines=<recorded>")
    monkeypatch.setattr(kitty_outline, "_program", lambda: "/missing/helper")
    warnings = []
    monkeypatch.setattr(kitty_outline.logger, "warning", lambda *words: warnings.append(words))
    assert outlines[0].sync(notes=[], phases={"one": "RUNNING"}, targets=[TARGET])
    assert "outline helper unavailable" in str(warnings)
    print(None)


def test_targets_come_from_the_kitty_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The process attached to a tmux session names its Kitty window.

    Parameters: tmp_path - isolated folder; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    client = subprocess.Popen(["sleep", "30"], env={"KITTY_WINDOW_ID": "3", "KITTY_LISTEN_ON": "unix:@acc-9", "KITTY_PID": "12"})
    listing = json.dumps([{"platform_window_id": 71, "tabs": [{"windows": [{"id": 3}]}]}])
    script(tmp_path / "tmux", f"printf 'acc-one\\t{client.pid}\\nother\\t1\\n'")
    script(tmp_path / "kitty", f"echo >> {tmp_path}/lookups; echo '{listing}'")
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    try:
        found = kitty_outline.resolve_kitty_targets_for_tmux({"one": "acc-one", "gone": "acc-gone"})
        again = kitty_outline.resolve_kitty_targets_for_tmux({"one": "acc-one", "gone": "acc-gone"})
    finally:
        client.kill()
        client.wait()
    assert found == [KittyOutlineTarget("one", "unix:@acc-9", "3", 71, 12)]
    # The second pass reuses the window number instead of asking Kitty again.
    assert again == found
    assert (tmp_path / "lookups").read_text(encoding="utf-8").count("\n") == 1
    print(None)


def test_notes_skip_unusable_rows() -> None:
    """Rows need a name, and only a complete color is used.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    rows = [{"note_id": "a", "project_color": [1, 2, 3]}, {"tmux_name": "b", "project_color": [1]}, {"note_id": " "}, None]
    assert kitty_outline.outline_notes_from_status_entries(rows) == [OutlineNoteInput("a", (1, 2, 3)), OutlineNoteInput("b")]
    print(None)


@pytest.mark.skipif(not shutil.which("Xvfb"), reason="needs Xvfb")
def test_program_draws_on_a_private_display(tmp_path: Path) -> None:
    """The program numbers a real window, removes it on request and stops with its input.

    Parameters: tmp_path - isolated folder.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    read_end, write_end = os.pipe()
    command = ["Xvfb", "-displayfd", str(write_end), "-screen", "0", "800x600x24", "-extension", "GLX", "-nolisten", "tcp"]
    server = subprocess.Popen(command, pass_fds=(write_end,), stderr=subprocess.DEVNULL)
    os.close(write_end)
    with os.fdopen(read_end) as pipe:
        display = f":{pipe.readline().strip()}"
    environment = {**os.environ, "DISPLAY": display, "HOME": str(tmp_path), "ACC_TRACKER_STATE_DIR": str(tmp_path)}
    environment.pop("ACC_STATE_DIR", None)
    environment.pop("XAUTHORITY", None)
    root = subprocess.run(["xprop", "-root", "-f", "ACC", "32x", "-set", "ACC", "1"], env=environment, check=False)
    helper = subprocess.Popen([PROGRAM], stdin=subprocess.PIPE, env=environment, text=True)
    try:
        assert root.returncode == 0
        helper.stdin.write("UPSERT one 99999 1 2 3 0.78 4\nBROKEN\n")
        helper.stdin.flush()
        time.sleep(0.5)
        assert helper.poll() is None
        helper.stdin.write("REMOVE one\nQUIT\n")
        helper.stdin.close()
        assert helper.wait(5) == 0
    finally:
        helper.kill()
        server.terminate()
        server.wait()
    print(None)


@pytest.mark.parametrize(("words", "code", "message"), [(["--wrong"], 2, "usage"), ([], 1, "cannot open")])
def test_program_explains_why_it_stops(words: list[str], code: int, message: str) -> None:
    """Wrong options and a missing display end with a message.

    Parameters: words - command line; code - exit code; message - part of the error text.
    Returns: None.
    """
    print(f"words={words} code={code} message={message}")
    environment = {**os.environ, "DISPLAY": ":none"}
    run = subprocess.run([PROGRAM, *words], capture_output=True, text=True, env=environment, check=False)
    assert run.returncode == code and message in run.stderr
    print(None)


def test_title_command_answers_with_json_only(tmp_path: Path) -> None:
    """The title editor saves through a command whose output is only its answer.

    Parameters: tmp_path - isolated folder.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    environment = {**os.environ, "ACC_TRACKER_STATE_DIR": str(tmp_path), "PYTHONPATH": str(ROOT / "scripts")}
    record = "import sys; import tracker_sessions as s; s.record_session(kind='codex', project_path='/tmp/x', project_name='x', summary='Old', tmux_name='acc-t', session_id='one')"
    subprocess.run(["python3", "-c", record], env=environment, check=True, capture_output=True)
    request = json.dumps({"session": "one", "title": "New title", "category": "docs"})
    run = subprocess.run(["python3", "-m", "summary_rename"], input=request, env=environment, capture_output=True, text=True, check=True)
    assert json.loads(run.stdout) == {"category": "docs", "category_source": "manual"}
    assert "New title" in (tmp_path / "sessions/registry.json").read_text(encoding="utf-8")
    print(None)


def test_installer_ships_the_program_and_one_module() -> None:
    """Only the thin Python module and the native program are installed.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    names = installed_tracker_modules()
    assert {name for name in names if name.startswith("kitty_outline")} == {"kitty_outline.py"}
    assert not names & {"summary_inline_x11.py", "acc_window_index.py", "workflow_code_summaries.py"}
    assert "acc-outline-helper" in (ROOT / "lib/acc_rust_tools.sh").read_text(encoding="utf-8")
    print(None)
