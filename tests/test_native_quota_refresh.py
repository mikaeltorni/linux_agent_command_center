"""Public quota command exercised with local account and process fixtures."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import time

import pytest

from rust_tools import tool_path


STUB = """#!/usr/bin/python3
import json, os, sys
from pathlib import Path

program = Path(sys.argv[0]).name
with Path(os.environ["HOME"], "events").open("a") as output:
    print(json.dumps([program, *sys.argv[1:]]), file=output)
fault = os.environ.get("FAULT", "")
if program == "agentic-cli-status":
    sys.exit(int(fault == "poll"))
if fault == "cleanup" and sys.argv[1] == "run-shell":
    sys.exit(1)
if fault == "launch" and "ACC_CODEX_INSTANCE=2" in str(sys.argv):
    sys.exit(1)
"""


def environment(root, fault):
    """Provide recorded process substitutes and isolated account state.
    Parameters: root - isolated home and checkout; fault - simulated failure.
    Returns: environment for the native tracker.
    """
    print(f"root={root} fault={fault}")
    tools = root / "bin"
    tools.mkdir()
    (tools / "git").symlink_to("/usr/bin/git")
    for name in ("tmux", "agentic-cli-status"):
        if name == "agentic-cli-status" and fault == "missing":
            continue
        stub = tools / name
        stub.write_text(STUB)
        stub.chmod(0o755)
    if fault != "outside":
        subprocess.run(["git", "init", "-q", root], check=True)
    (root / "agentic-cli-status").mkdir()
    (root / "events").touch()
    result = {
        "HOME": str(root), "TMPDIR": str(root), "PATH": str(tools),
        "ACC_TRACKER_STATE_DIR": str(root), "XDG_STATE_HOME": str(root),
        "FAULT": fault, "ACC_TRACKER_NATIVE_ONLY": "1",
    }
    print("result=<isolated environment>")
    return result


def accounts(root, ids):
    """Set up three accounts with expired short windows and live weekly windows.
    Parameters: root - isolated home; ids - registered account numbers.
    Returns: account rows with the published quota data.
    """
    print(f"root={root} ids={ids}")
    now = time.time()
    rows = []
    for ident in ids:
        home = root / f"account-{ident}"
        home.mkdir()
        (home / "auth.json").write_text("{}")
        (home / "AGENTS.md").write_text("DO NOT LOAD")
        (home / "skills").mkdir()
        rows.append({"id": ident, "home": str(home), "observed_at": now, "windows": [
            {"label": "5h", "used_percent": 1, "resets_at": now - 1},
            {"label": "week", "used_percent": 1, "resets_at": now + 86400},
        ]})
    (root / "codex-instances.json").write_text(json.dumps({"instances": rows}))
    print("result=<fixture accounts>")
    return rows


def refresh(root, env, rows, arguments, expected):
    """Run the public tracker without falling back to Python.
    Parameters: root - isolated project; env - process settings; rows - observed quota;
        arguments - command words; expected - required exit code.
    Returns: ordered calls to the poller and tmux.
    """
    print(f"root={root} env=<isolated> rows=<fixture> arguments={arguments} expected={expected}")
    status = root / "agentic-cli-status/status.json"
    status.write_text(json.dumps({"clis": {"codex": {"instances": rows}}}))
    events = root / "events"
    events.write_text("")
    result = subprocess.run([tool_path("acc-tracker"), *arguments], cwd=root,
                            env=env, capture_output=True, text=True, timeout=15)
    assert result.returncode == expected, (arguments, result.stderr)
    calls = [json.loads(line) for line in events.read_text().splitlines()]
    print(f"result=<recorded calls> count={len(calls)}")
    return calls


@pytest.mark.parametrize("fault,expected", [
    ("", 0), ("missing", 1), ("poll", 1), ("launch", 1), ("cleanup", 1), ("outside", 2),
])
def test_refresh(tmp_path, fault, expected):
    """Refresh all accounts, preserve private homes and contain per-account failures.
    Parameters: tmp_path - isolated checkout; fault - simulated failure; expected - exit status.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} fault={fault} expected={expected}")
    env = environment(tmp_path, fault)
    rows = accounts(tmp_path, [1, 2, 3])
    for args in (["s"], ["s"], ["s", "-nn"]) if not fault else (["s"],):
        calls = refresh(tmp_path, env, rows, args, expected)
        if fault == "outside":
            assert not calls
            continue
        if fault != "missing":
            assert calls.pop(0) == ["agentic-cli-status", "--once", "--no-tmux-refresh"]
        for row in rows:
            ident = row["id"]
            launch = calls.pop(0)
            assert launch[0] == "tmux" and "new-session" in launch
            session = launch[launch.index("-s") + 1]
            assert session.startswith(f"acc-ratelimit-{ident}-")
            assert launch[launch.index("-c") + 1] == str(tmp_path)
            words = shlex.split(launch[launch.index("-lc") + 1])
            assert words[:3] == ["env", f"ACC_CODEX_INSTANCE={ident}", "ACC_RATE_LIMIT_PROBE=1"]
            private = Path(words[3].removeprefix("ACC_RATE_LIMIT_CODEX_HOME="))
            assert words[4:7] == ["ACC_SESSION_RUN=1", "ACC_SKIP_TRACKER=1", "ATTS_SUPPRESS_ANNOUNCEMENTS=1"]
            assert Path(words[7]).name == "codex-agent-tracker"
            assert words[8:] == ["ca", "-ng", "-nn", "-6", "-l", "Do not think. Say nothing."]
            if fault == "launch" and ident == 2:
                assert not private.exists()
                continue
            cleanup = calls.pop(0)
            assert cleanup[:3] == ["tmux", "run-shell", "-b"]
            assert shlex.split(cleanup[3]) == ["sleep", "60;", "tmux", "kill-session", "-t", session + ";", "rm", "-rf", "--", str(private)]
            if fault == "cleanup":
                assert calls.pop(0) == ["tmux", "kill-session", "-t", session]
                assert not private.exists()
            else:
                home = Path(row["home"])
                assert (private / "auth.json").resolve() == home / "auth.json"
                assert (private / "probe-instructions.txt").read_text() == "No tools."
                assert not (private / "AGENTS.md").exists()
                assert not (private / "skills").exists()
                assert (home / "AGENTS.md").read_text() == "DO NOT LOAD"
        assert not calls
    print(None)


def test_recent_rolling_account_and_weekly_reserve(tmp_path):
    """Honor fresh rolling readings over old timers, and leave the reserve untouched.
    Parameters: tmp_path - isolated checkout.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    env = environment(tmp_path, "")
    env.update(ACC_CODEX_WEEKLY_FLOOR_INSTANCES="2", ACC_CODEX_WEEKLY_FLOOR_PERCENT="10")
    rows = accounts(tmp_path, [1, 2, 3])
    now = time.time()
    for row in rows:
        row["windows"][0]["resets_at"] = now + 9000
    rows[1]["windows"][1]["used_percent"] = 95
    rows[1]["windows"][0]["resets_at"] = now - 1
    receiver = rows[2]
    receiver.update(timer_home=receiver["home"], timer_observed_at=now - 60,
                    timer_windows=[dict(receiver["windows"][0], used_percent=0, resets_at=None),
                                   receiver["windows"][1]])
    assert refresh(tmp_path, env, rows, ["s"], 0) == [["agentic-cli-status", "--once", "--no-tmux-refresh"]]
    receiver["observed_at"] = now - 120
    calls = refresh(tmp_path, env, rows, ["s"], 0)
    assert len(calls) == 3 and "ACC_CODEX_INSTANCE=3" in calls[1][calls[1].index("-lc") + 1]
    print(None)


def test_automatic_idle_check(tmp_path):
    """Automatic mode does not request a manual status refresh.
    Parameters: tmp_path - isolated checkout.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    env = environment(tmp_path, "")
    rows = accounts(tmp_path, [1, 3])
    assert not refresh(tmp_path, env, rows, ["s", "--automatic"], 0)
    commands = refresh(tmp_path, env, rows, ["s"], 0)
    assert [name for call in commands if "-s" in call for name in [call[call.index("-s")+1].split("-")[2]]] == ["1", "3"]
    print(None)
