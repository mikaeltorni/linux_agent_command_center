"""Public checks for hiding rate-limited terminals, with a fake desktop and real processes."""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from rust_tools import tool_path
from test_standalone_install_common import installed_tracker_modules

CLAUDE = "acc-claude-90b3c9092ac4"
CODEX = "acc-codex-02c6aea9b72d"
XDOTOOL = """#!/bin/bash
echo "xdotool $*" >> "$DESK/calls"
case "$1" in
  search) cat "$DESK/windows" ;;
  getwindowpid) cat "$DESK/pid-$2" ;;
  *) [[ ! -e "$DESK/refuse-${!#}" ]] ;;
esac
"""


class Desk:
    """A fake desktop whose terminals are real processes."""

    def __init__(self, root: Path) -> None:
        """Create the fake programs.

        Parameters: root - isolated directory, also the tracker state.
        Returns: None.
        """
        print(f"root={root}")
        self.root, self.processes = root, []
        (root / "windows").touch()
        (root / "calls").touch()
        for name, text in {"xdotool": XDOTOOL, "gdbus": '#!/bin/bash\necho "gdbus $*" >> "$DESK/calls"\n'}.items():
            (root / name).write_text(text)
            (root / name).chmod(0o700)
        self.publish({})
        print(None)

    def open(self, window: str, title: str) -> None:
        """Open a terminal whose child process has the given command line.

        Parameters: window - window ID; title - command line of the child.
        Returns: None.
        """
        print(f"self={self!r} window={window} title={title}")
        script = 'bash -c \'exec -a "$0" sleep 60\' "$1" & wait'
        process = subprocess.Popen(["bash", "-c", script, "terminal", title], start_new_session=True)
        self.processes.append(process)
        (self.root / f"pid-{window}").write_text(f"{process.pid}\n")
        with (self.root / "windows").open("a") as windows:
            windows.write(f"{window}\n")
        wanted = title.encode()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            children = Path(f"/proc/{process.pid}/task/{process.pid}/children").read_text().split()
            if any(Path(f"/proc/{child}/cmdline").read_bytes().startswith(wanted) for child in children):
                break
            time.sleep(0.01)
        else:
            raise AssertionError("the terminal did not start")
        print(None)

    def publish(self, programs: dict) -> None:
        """Publish the quotas.

        Parameters: programs - quota by program.
        Returns: None.
        """
        print(f"self={self!r} programs={programs}")
        path = self.root / "agentic-cli-status/status.json"
        path.parent.mkdir(exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"clis": programs}))
        temporary.replace(path)
        print(None)

    def run(self, *arguments: str) -> subprocess.CompletedProcess:
        """Run the program.

        Parameters: arguments - command line after the state directory.
        Returns: the completed process.
        """
        print(f"self={self!r} arguments={arguments}")
        env = {**os.environ, "DESK": str(self.root), "PATH": f"{self.root}:{os.environ['PATH']}",
               "XDG_STATE_HOME": str(self.root), "ACC_RATE_LIMIT_WATCH_INTERVAL": "0.1"}
        command = [tool_path("acc-limited-windows"), "--state-root", str(self.root), *arguments]
        result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
        print(result)
        return result

    def calls(self, word: str) -> list[str]:
        """List the desktop calls that contain a word.

        Parameters: word - text to find.
        Returns: the matching command lines.
        """
        print(f"self={self!r} word={word}")
        result = [line for line in (self.root / "calls").read_text().splitlines() if word in line]
        print(result)
        return result

    def hidden(self) -> list[dict]:
        """Read the list of hidden terminals.

        Parameters: self - desktop.
        Returns: the saved entries.
        """
        print(f"self={self!r}")
        path = self.root / "rate-limit-hidden.json"
        result = json.loads(path.read_text())["hidden"] if path.exists() else []
        print(result)
        return result

    def save(self, *windows: tuple[str, str, str]) -> None:
        """Save a list of hidden terminals.

        Parameters: windows - window ID, session and Codex account of each.
        Returns: None.
        """
        print(f"self={self!r} windows={windows}")
        rows = [{"window_id": window, "tmux_name": name, "kind": name.split("-")[1], "codex_instance": account}
                for window, name, account in windows]
        (self.root / "rate-limit-hidden.json").write_text(json.dumps({"hidden": rows}))
        print(None)


@pytest.fixture
def desk(tmp_path):
    """Provide a fake desktop and stop everything it started.

    Parameters: tmp_path - isolated directory.
    Returns: an iterator over the desktop.
    """
    print(f"tmp_path={tmp_path}")
    result = Desk(tmp_path)
    yield result
    result.publish({})
    pid = tmp_path / "rate-limit-watch.pid"
    if pid.exists():
        subprocess.run(["kill", pid.read_text().strip()], stderr=subprocess.DEVNULL)
    for process in result.processes:
        os.killpg(process.pid, 9)
        process.wait()
    print(None)


def limit(used: float = 100.0, seconds: float = 3600, label: str = "5h", **fields: object) -> dict:
    """Build the quota of one account.

    Parameters: used - percent used; seconds - time until the reset; label - window; fields - further fields.
    Returns: the quota.
    """
    print(f"used={used} seconds={seconds} label={label} fields={fields}")
    window = {"label": label, "used_percent": used, "resets_at": time.time() + seconds}
    result = {"enabled": True, "windows": [window], **fields}
    print(result)
    return result


def test_hide_records_blocked_terminals_once(desk):
    """Hide only blocked agents, keep the entry on a second press and forget closed terminals.

    Parameters: desk - fake desktop.
    Returns: None.
    """
    print(f"desk={desk!r}")
    desk.open("1", f"tmux attach -t {CLAUDE}")
    desk.open("2", f"tmux attach -t {CODEX}")
    desk.open("3", "plain shell")
    desk.open("4", "launcher acc-claude-aaaaaaaaaaaa")
    desk.open("5", f"tmux attach -t {CLAUDE}")
    desk.save(("9", "acc-grok-deadbeefcafe", ""))
    quota = limit()
    desk.publish({"claude_code": quota, "codex": limit(used=10)})
    assert desk.run("hide").stdout == "hidden=1\nwaiting=1\n"
    [entry] = desk.hidden()
    assert (entry["window_id"], entry["tmux_name"], entry["kind"]) == ("1", CLAUDE, "claude")
    assert entry["deadline"] == int(quota["windows"][0]["resets_at"])
    assert desk.run("hide").stdout == "hidden=0\nwaiting=1\n"
    assert desk.hidden() == [entry] and desk.calls("windowminimize") == ["xdotool windowminimize 1"]
    print(None)


@pytest.mark.parametrize(("blocked", "hidden"), [(2, 1), (1, 0)])
def test_codex_account_decides(desk, blocked, hidden):
    """Use the limit of the account that the session signed in with.

    Parameters: desk - fake desktop; blocked - account at its limit; hidden - expected count.
    Returns: None.
    """
    print(f"desk={desk!r} blocked={blocked} hidden={hidden}")
    desk.open("2", f"tmux attach -t {CODEX}")
    (desk.root / "sessions").mkdir()
    row = {"tmux_name": CODEX, "launch_env": {"ACC_CODEX_INSTANCE": "2"}}
    (desk.root / "sessions/registry.json").write_text(json.dumps({"sessions": {"02c6aea9b72d": row}}))
    accounts = [{"id": number, "selected": number == 1, **limit(100.0 if number == blocked else 5.0)} for number in (1, 2)]
    desk.publish({"codex": {"enabled": True, "instances": accounts}})
    assert desk.run("hide").stdout.startswith(f"hidden={hidden}\n")
    print(None)


def test_refused_minimize_and_damaged_list(desk):
    """Leave out a terminal that stays visible, and ignore a damaged list.

    Parameters: desk - fake desktop.
    Returns: None.
    """
    print(f"desk={desk!r}")
    desk.open("1", f"tmux attach -t {CLAUDE}")
    desk.publish({"claude_code": limit()})
    (desk.root / "rate-limit-hidden.json").write_text("{not json")
    (desk.root / "refuse-1").touch()
    assert desk.run("hide").stdout == "hidden=0\nwaiting=0\n"
    (desk.root / "refuse-1").unlink()
    assert desk.run("hide").stdout == "hidden=1\nwaiting=1\n"
    print(None)


def test_show_restores_in_order_and_drops_closed_windows(desk):
    """Restore all windows, tile the ones that still exist and empty the list.

    Parameters: desk - fake desktop.
    Returns: None.
    """
    print(f"desk={desk!r}")
    names = [(str(number), f"acc-claude-00000000000{number}", "") for number in range(1, 7)]
    desk.save(*names)
    (desk.root / "refuse-2").touch()
    assert desk.run("show").stdout == "restored=6\nwaiting=0\n"
    assert desk.hidden() == []
    assert desk.calls("windowmap") == [f"xdotool windowmap {number}" for number in range(1, 7)]
    places = [line.rsplit(".", 1)[1] for line in desk.calls("gdbus")]
    assert places == ["TileLeftHalf", "TileRightHalf", "TileTopHalf", "TileBottomHalf", "TileLeftHalf"]
    print(None)


@pytest.mark.parametrize(("quota", "waiting"), [
    ({"claude_code": limit()}, 1),
    ({"claude_code": limit(label="month")}, 1),
    ({"claude_code": limit(used=99.9)}, 0),
    ({"claude_code": limit(seconds=-5)}, 0),
    ({"claude_code": limit(label="other")}, 0),
    ({"claude_code": {**limit(), "enabled": False}}, 0),
    ({"claude_code": limit(used=1, credits={"blocked": True})}, 1),
    ({"codex": limit()}, 0),
    ({}, 0),
])
def test_current_quota_decides_what_is_ready(desk, quota, waiting):
    """Restore a terminal as soon as the published quota no longer blocks it.

    Parameters: desk - fake desktop; quota - published quotas; waiting - terminals that stay hidden.
    Returns: None.
    """
    print(f"desk={desk!r} quota={quota} waiting={waiting}")
    desk.save(("1", CLAUDE, ""))
    for entry in quota.values():
        for window in entry["windows"]:
            window["resets_at"] = time.time() + (3600 if window["resets_at"] > time.time() - 1 else -5)
    desk.publish(quota)
    assert desk.run("show", "--when-ready").stdout == f"restored={1 - waiting}\nwaiting={waiting}\n"
    assert len(desk.hidden()) == waiting
    print(None)


def test_watcher_restores_when_the_limit_ends(desk):
    """Start one watcher with the first hidden terminal, which restores it and exits.

    Parameters: desk - fake desktop.
    Returns: None.
    """
    print(f"desk={desk!r}")
    # A number left by an earlier start of the computer must not stop the watcher.
    (desk.root / "rate-limit-watch.pid").write_text(f"{os.getpid()}\n")
    desk.open("1", f"tmux attach -t {CLAUDE}")
    desk.publish({"claude_code": limit()})
    desk.run("hide")
    first = (desk.root / "rate-limit-watch.pid").read_text()
    assert first != f"{os.getpid()}\n"
    desk.run("hide")
    assert (desk.root / "rate-limit-watch.pid").read_text() == first
    time.sleep(0.4)
    assert len(desk.hidden()) == 1
    desk.publish({"claude_code": limit(used=0)})
    deadline = time.monotonic() + 5
    while desk.hidden() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert desk.hidden() == [] and desk.calls("windowmap") == ["xdotool windowmap 1"]
    assert desk.run("watch").stdout == "restored=0\n"
    print(None)


@pytest.mark.parametrize("arguments", [[], ["other"], ["hide", "--when-ready"], ["--state-root"]])
def test_wrong_command_exits_2(desk, arguments):
    """Explain the commands after a wrong one.

    Parameters: desk - fake desktop; arguments - invalid command line.
    Returns: None.
    """
    print(f"desk={desk!r} arguments={arguments}")
    done = desk.run(*arguments)
    assert done.returncode == 2 and "{hide,show,watch}" in done.stdout + done.stderr
    print(None)


def test_installer_removes_the_old_module() -> None:
    """Keep the replaced Python modules out of the installed files.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert not any(name.startswith("acc_rate_limit_windows") for name in installed_tracker_modules())
    print(None)
