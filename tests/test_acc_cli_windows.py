"""Check window numbers, finish records and `acc w` through the native library."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from acc_cli_windows import (
    DONE_ENV_NAME,
    NO_IN_PROGRESS_MESSAGE,
    assign_present_cli_window_ids,
    publish_cli_window_ids,
    remember_finished_cli_windows,
    wait_for_selected_cli_windows,
)
from test_standalone_install_common import installed_tracker_modules

ROOT = Path(__file__).resolve().parent.parent


def numbers(rows, state_dir) -> dict[str, int]:
    """Number windows.

    Parameters: rows - windows; state_dir - tracker state.
    Returns: number by identity.
    """
    print(f"rows={rows} state_dir={state_dir}")
    result = {row["instance_id"]: row["display_id"] for row in assign_present_cli_window_ids(rows, state_dir)}
    print(result)
    return result


def done_text(*names: str) -> str:
    """Write the export line of finished agents.

    Parameters: names - identities.
    Returns: environment file text.
    """
    print(f"names={names}")
    result = f"export {DONE_ENV_NAME}='{','.join(names)}'\n"
    print(result)
    return result


@pytest.fixture
def state(tmp_path, monkeypatch) -> Path:
    """Publish three windows, one of them finished, with an empty finish record.

    Parameters: tmp_path - isolated folder; monkeypatch - environment fixture.
    Returns: the state folder.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    for name in ("ACC_STATE_DIR", "ACC_TRACKER_STATE_DIR"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setenv("ACC_CLI_WINDOW_ENV_FILE", str(tmp_path / "env"))
    rows = [
        {"instance_id": "id-2", "display_id": 2, "desktop": 0, "x": 1, "y": 2},
        {"instance_id": "id-4", "display_id": 4, "desktop": 7},
        {"instance_id": "off", "display_id": 5, "desktop": 0, "in_progress": False},
    ]
    assert publish_cli_window_ids(rows)
    (tmp_path / "env").write_text(done_text(), encoding="utf-8")
    print(tmp_path)
    return tmp_path


def test_numbers_are_permanent_and_never_reused(tmp_path) -> None:
    """Closing windows keeps their numbers reserved, beyond one hundred too.

    Parameters: tmp_path - isolated state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    assert numbers([{"note_id": "old"}, {"note_id": "kept"}], tmp_path) == {"old": 0, "kept": 1}
    assert numbers([], tmp_path) == {}
    for number in range(2, 102):
        assert numbers([{"note_id": f"closed-{number}"}], tmp_path) == {f"closed-{number}": number}
    assert numbers([{"note_id": "new", "x": 0}, {"note_id": "kept", "x": 9}], tmp_path) == {"new": 102, "kept": 1}
    assert numbers([{"note_id": " "}, {"note_id": "old", "phase": "DONE"}], tmp_path) == {"old": 0}
    print(None)


def test_published_numbers_seed_a_new_ledger(tmp_path) -> None:
    """An older installation keeps the numbers on screen.

    Parameters: tmp_path - isolated state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    path = tmp_path / "cli_window_ids.json"
    assert publish_cli_window_ids([{"instance_id": "old", "display_id": 37, "in_progress": True}], path)
    row = json.loads(path.read_text(encoding="utf-8"))["windows"][0]
    assert row == {
        "instance_id": "old", "display_id": 37, "note_id": "old",
        "desktop": None, "x": None, "y": None, "in_progress": True,
    }
    assert numbers([{"note_id": "new"}, {"note_id": "old"}], tmp_path) == {"new": 38, "old": 37}
    print(None)


def test_concurrent_writers_get_unique_numbers(tmp_path) -> None:
    """Competing writers share the number of one identity and never collide.

    Parameters: tmp_path - isolated state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    with ThreadPoolExecutor(max_workers=8) as pool:
        batches = list(pool.map(lambda n: numbers([{"note_id": f"s-{n}"}, {"note_id": "shared"}], tmp_path), range(20)))
    assert len({batch["shared"] for batch in batches}) == 1
    assert len({number for batch in batches for number in batch.values()}) == 21
    print(None)


def test_damaged_ledger_fails_closed(tmp_path) -> None:
    """A damaged ledger is reported and left alone instead of reusing numbers.

    Parameters: tmp_path - isolated state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    ledger = tmp_path / "cli_window_id_ledger.sqlite3"
    ledger.write_bytes(b"broken database")
    with pytest.raises(RuntimeError, match="not a database"):
        numbers([{"note_id": "new"}], tmp_path)
    assert ledger.read_bytes() == b"broken database"
    print(None)


def test_finished_and_vanished_windows_are_recorded_once(tmp_path) -> None:
    """Finished and closed agents join the record, and other settings stay.

    Parameters: tmp_path - isolated folder.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    env_file = tmp_path / "env"
    env_file.write_text("export ACC_KEEP='stay'\n", encoding="utf-8")
    places = {"state_dir": tmp_path, "env_file": env_file}
    rows = [{"note_id": "it's", "phase": "DONE"}, {"note_id": "busy", "phase": "RUNNING"}]
    for _ in range(2):
        assert remember_finished_cli_windows(rows, **places) == ("it's",)
    assert remember_finished_cli_windows((), **places) == ("it's", "busy")
    assert remember_finished_cli_windows((), **places) == ("it's", "busy")
    text = env_file.read_text(encoding="utf-8")
    assert text == "export ACC_KEEP='stay'\nexport ACC_CLI_WINDOW_DONE='it'\\''s,busy'\n"
    shell = subprocess.run(["bash", "-c", f'. "{env_file}"; echo "$ACC_CLI_WINDOW_DONE"'], capture_output=True, text=True)
    assert shell.stdout == "it's,busy\n"
    print(None)


def test_running_window_leaves_no_record(tmp_path, monkeypatch) -> None:
    """A working agent writes no file, and tests never touch the user's file.

    Parameters: tmp_path - isolated home; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    env_file = tmp_path / "env"
    assert remember_finished_cli_windows([{"note_id": "busy"}], state_dir=tmp_path, env_file=env_file) == ()
    assert not env_file.exists()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("ACC_CLI_WINDOW_ENV_FILE", raising=False)
    assert remember_finished_cli_windows([{"note_id": "x", "phase": "DONE"}], state_dir=tmp_path) == ()
    assert not (tmp_path / ".config").exists()
    print(None)


def test_wait_follows_the_first_agents(state, capsys) -> None:
    """A number that moves to another agent does not end the wait.

    Parameters: state - published windows; capsys - output fixture.
    Returns: None.
    """
    print(f"state={state} capsys={capsys}")
    steps = [done_text("new-2", "id-4"), done_text("new-2", "id-4", "id-2")]

    def pause(seconds) -> None:
        """Hand the number over, then finish the first agent.

        Parameters: seconds - requested pause.
        Returns: None.
        """
        print(f"seconds={seconds}")
        publish_cli_window_ids([{"instance_id": "new-2", "display_id": 2}])
        (state / "env").write_text(steps.pop(0), encoding="utf-8")
        print(None)

    assert wait_for_selected_cli_windows("2,4", sleep=pause) == 0
    assert steps == []
    assert "id=2 instance=id-2 note=id-2 desktop=0 x=1 y=2 " in capsys.readouterr().out
    print(None)


@pytest.mark.parametrize(("selector", "finished"), [("all", ("id-2", "id-4")), ("WS1-2", ("id-2",)), ("ws8-8", ("id-4",))])
def test_ranges_wait_only_for_their_windows(state, selector, finished) -> None:
    """Workspace ranges and `all` skip finished and outside windows.

    Parameters: state - published windows; selector - range; finished - agents that end the wait.
    Returns: None.
    """
    print(f"state={state} selector={selector} finished={finished}")
    pauses = []
    result = wait_for_selected_cli_windows(
        selector, sleep=lambda _: pauses.append((state / "env").write_text(done_text(*finished), encoding="utf-8"))
    )
    assert (result, len(pauses)) == (0, 1)
    print(None)


@pytest.mark.parametrize("selector", ["", None, "2,x", "WS8-1", "WS3-4", "9", "5", "2,5"])
def test_nothing_to_wait_for_is_refused(state, selector, capsys) -> None:
    """Wrong text, unknown numbers and finished windows end at once.

    Parameters: state - published windows; selector - text to refuse; capsys - output fixture.
    Returns: None.
    """
    print(f"state={state} selector={selector} capsys={capsys}")
    assert wait_for_selected_cli_windows(selector, sleep=pytest.fail) == 1
    assert NO_IN_PROGRESS_MESSAGE in capsys.readouterr().out
    print(None)


def test_command_blocks_until_all_agents_finish(state) -> None:
    """`codex-agent-tracker w` holds the next shell command back.

    Parameters: state - published windows.
    Returns: None.
    """
    print(f"state={state}")
    command = [sys.executable, str(ROOT / "scripts/codex-agent-tracker"), "w"]
    refused = subprocess.run([*command, "9"], capture_output=True, text=True, timeout=30)
    assert refused.returncode == 1
    assert NO_IN_PROGRESS_MESSAGE in refused.stdout
    assert subprocess.run([*command, "2", "extra"], capture_output=True, timeout=30).returncode != 0
    waiting = subprocess.Popen([*command, "2,4"], stdout=subprocess.PIPE, text=True, env=dict(os.environ))
    try:
        (state / "env").write_text(done_text("id-2"), encoding="utf-8")
        time.sleep(1.5)
        assert waiting.poll() is None
        (state / "env").write_text(done_text("id-2", "id-4"), encoding="utf-8")
        output, _ = waiting.communicate(timeout=10)
    finally:
        waiting.kill()
    assert waiting.returncode == 0
    assert "id=4 instance=id-4" in output
    print(None)


def test_help_and_installer_cover_the_command() -> None:
    """Help promises permanent numbers, and only the remaining modules are installed.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    help_text = subprocess.run(
        [sys.executable, str(ROOT / "scripts/codex-agent-tracker"), "help", "w"], capture_output=True, text=True, check=True
    )
    assert "never reused" in help_text.stdout
    names = {name for name in installed_tracker_modules() if name.startswith("acc_cli_windows")}
    assert names == {"acc_cli_windows.py", "acc_cli_windows_paint.py"}
    print(None)
