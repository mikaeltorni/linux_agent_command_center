"""Tests for the native program that starts idle quota windows."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from rust_tools import state_probe, tool_path

START = 1_790_000_000
ID = "00000000-0000-0000-0000-000000000001"
BOOT = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
EDITOR = ".cursor/extensions/openai.chatgpt-26.1111.21308-linux-x64/bin/linux-x86_64/codex"
# Starts the given command as its child and reports the child's process ID.
WRAPPER = """import json, os, signal, subprocess, sys
call = json.loads(sys.argv[1])
files = [os.open(path, mode) for path, mode in call["files"]]
child = subprocess.Popen(call["argv"], executable=call["python"], env=call["env"], cwd=call["cwd"], pass_fds=files)
print(child.pid, flush=True)
signal.pause()
"""


class Lab:
    """A private home with two Codex accounts and a tmux that records its calls."""

    def __init__(self, root: Path) -> None:
        """Create the home, the accounts and the fake programs.

        Parameters: root - empty test directory.
        Returns: None.
        """
        print(f"self={type(self).__name__} root={root}")
        self.root, self.home, self.state = root, root / "home", root / "state"
        self.processes: list[subprocess.Popen] = []
        self.accounts = [root / "codex-1", root / "codex-2"]
        for folder in (self.home / "bin", self.state / "sessions", root / "status/agentic-cli-status", *self.accounts):
            folder.mkdir(parents=True)
        for account in self.accounts:
            (account / "auth.json").write_text("{}", encoding="utf-8")
        self.script("bin/tmux", 'case "$1" in\nlist-sessions) cat "$HOME/names" ;;\nlist-panes) cat "$HOME/panes" ;;\n'
                                '*) printf "%s\\n" "$@" >> "$HOME/tmux-calls"; echo --- >> "$HOME/tmux-calls" ;;\nesac 2>/dev/null')
        # Python runs this file when the fake agent is started as `app-server`.
        (root / "app-server").write_text("import signal\nsignal.pause()\n", encoding="utf-8")
        self.write("codex-instances.json", {"instances": [{"id": n, "home": str(home)} for n, home in enumerate(self.accounts, 1)]})
        self.env = {"HOME": str(self.home), "PATH": f"{self.home / 'bin'}:/usr/bin:/bin", "TMPDIR": str(root),
                    "XDG_STATE_HOME": str(root / "status"), "ACC_TRACKER_STATE_DIR": str(self.state), "ACC_LOG_DIR": str(root / "log")}
        print(None)

    def script(self, name: str, body: str) -> Path:
        """Create a shell program below the home directory.

        Parameters: name - relative path; body - shell code.
        Returns: the program path.
        """
        print(f"self={type(self).__name__} name={name}")
        program = self.home / name
        program.parent.mkdir(parents=True, exist_ok=True)
        program.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        program.chmod(0o755)
        print(program)
        return program

    def write(self, name: str, document: dict) -> None:
        """Write a JSON file of the tracker.

        Parameters: name - file name; document - contents.
        Returns: None.
        """
        print(f"self={type(self).__name__} name={name}")
        (self.state / name).write_text(json.dumps(document), encoding="utf-8")
        print(None)

    def run(self, *arguments: str, **environment: str) -> subprocess.CompletedProcess:
        """Run the installed program to its end.

        Parameters: arguments - its command line; environment - extra variables.
        Returns: the finished process.
        """
        print(f"self={type(self).__name__} arguments={arguments}")
        result = subprocess.run([tool_path("acc-rate-limit-worker"), *arguments], env=self.env | environment, capture_output=True, text=True, timeout=20)
        print(result.returncode)
        return result

    def publish(self, status: dict) -> None:
        """Publish quotas as the status program does.

        Parameters: status - quota by agent.
        Returns: None.
        """
        print(f"self={type(self).__name__} status={status}")
        (self.root / "status/agentic-cli-status/status.json").write_text(json.dumps({"clis": status}), encoding="utf-8")
        print(None)

    def probe(self, call: dict) -> object:
        """Call the library behind the program.

        Parameters: call - operation and arguments.
        Returns: its decoded result.
        """
        print(f"self={type(self).__name__} call={call['op']}")
        reply = subprocess.run([state_probe()], input=json.dumps(call) + "\n", env=self.env, capture_output=True, text=True, check=True)
        result = json.loads(reply.stdout)
        print(result)
        return result

    def attempts(self, steps: list[tuple[float, dict]]) -> list[dict]:
        """Let one worker see several published statuses, each at its own time.

        Parameters: steps - times with the quota by agent.
        Returns: the times of the last probes of both kinds after each step.
        """
        print(f"self={type(self).__name__} steps={len(steps)}")
        path = self.root / "status/agentic-cli-status/status.json"
        result = self.probe({"op": "quota", "path": str(self.state), "status": str(path), "program": "tracker",
                             "steps": [{"now": now, "status": {"clis": status}} for now, status in steps]})
        result = [codex | antigravity for codex, antigravity in result]
        print(result)
        return result

    def in_use(self) -> bool:
        """Ask whether the first account may be in use.

        Parameters: none.
        Returns: the answer of the library.
        """
        print(f"self={type(self).__name__}")
        result = self.probe({"op": "in_use", "path": str(self.state), "home": str(self.accounts[0])})
        print(result)
        return result

    def agent(self, argv: list[str], env: dict, files: tuple = (), parent: str = "bash") -> tuple[int, int]:
        """Start a waiting process that looks like an agent to other programs.

        Parameters: argv - its command line; env - its environment; files - paths and modes to keep open;
            parent - name of the process that starts it.
        Returns: the parent and child process IDs.
        """
        print(f"self={type(self).__name__} argv={argv} files={len(files)} parent={parent}")
        call = json.dumps({"argv": argv, "env": env, "files": files, "cwd": str(self.root), "python": sys.executable})
        process = subprocess.Popen([parent, "-c", WRAPPER, call], executable=sys.executable, stdout=subprocess.PIPE, text=True, start_new_session=True)
        self.processes.append(process)
        result = process.pid, int(process.stdout.readline())
        print(result)
        return result


@pytest.fixture
def lab(tmp_path: Path):
    """Provide a private home and stop its processes afterwards.

    Parameters: tmp_path - test directory.
    Returns: yields the home.
    """
    print(f"tmp_path={tmp_path}")
    result = Lab(tmp_path)
    yield result
    for process in result.processes:
        os.killpg(process.pid, 9)
        process.wait()
    print(None)


def codex(*rows: dict) -> dict:
    """Publish Codex accounts.

    Parameters: rows - account entries.
    Returns: the quota by agent.
    """
    print(f"rows={len(rows)}")
    result = {"codex": {"instances": list(rows)}}
    print(result)
    return result


def window(label: str, used: float, reset: float | None) -> dict:
    """Describe one quota window.

    Parameters: label - window name; used - used percentage; reset - reset time.
    Returns: the published window.
    """
    print(f"label={label} used={used} reset={reset}")
    result = {"label": label, "used_percent": used, "resets_at": reset}
    print(result)
    return result


def metadata(lab: Lab, at: float, *windows: dict) -> dict:
    """Publish windows of the first account that Codex reported itself.

    Parameters: lab - private home; at - time of the reading; windows - quota windows.
    Returns: the quota by agent.
    """
    print(f"lab={type(lab).__name__} at={at} windows={windows}")
    result = codex({"id": 1, "timer_home": str(lab.accounts[0]), "timer_observed_at": at, "timer_windows": list(windows)})
    print(result)
    return result


def test_only_ended_and_unused_windows_are_started(lab: Lab) -> None:
    """Probe an account with an ended window; skip running, old and used readings.

    Parameters: lab - private home.
    Returns: None.
    """
    print(f"lab={type(lab).__name__}")
    ended, running = window("week", 0, START - 1), window("5h", 10, START + 3600)
    assert lab.attempts([(START, codex({"id": 1, "observed_at": START, "windows": [running, ended]},
                                       {"id": 2, "observed_at": START, "windows": [running]}))])[0] == {"1": START}
    (lab.state / "auto-rate-limit-attempts.json").unlink()
    assert lab.attempts([(START, codex({"id": 1, "observed_at": START - 1000, "windows": [ended]},
                                       {"id": 2, "observed_at": START, "windows": [window("5h", 5, START - 1)]}))])[0] == {}
    print(None)


@pytest.mark.parametrize(("label", "duration", "sliding"), [("5h", 18_000, True), ("week", 604_800, True), ("5h", 18_000, False)])
def test_a_full_window_starts_after_its_reset_time_moved(lab: Lab, label: str, duration: int, sliding: bool) -> None:
    """Six seconds decide with Codex's own times; one reading or a fixed time never do.

    Parameters: lab - private home; label - window; duration - its length; sliding - whether its reset time moves.
    Returns: None.
    """
    print(f"lab={type(lab).__name__} label={label} duration={duration} sliding={sliding}")
    steps = [(START + n, metadata(lab, START + n, window(label, 0, START + duration + n * sliding))) for n in (0, 2, 4, 6)]
    assert lab.attempts(steps) == [{}, {}, {}, {"1": START + 6} if sliding else {}]
    print(None)


def test_terminal_readings_need_three_minutes(lab: Lab) -> None:
    """Times read from a terminal are rounded, so a decision needs more distance.

    Parameters: lab - private home.
    Returns: None.
    """
    print(f"lab={type(lab).__name__}")
    steps = []
    for now in range(START, START + 241, 60):
        rows = [{"id": n, "source": "codex_pane", "observed_at": now, "windows": [window("5h", 0, reset)]}
                for n, reset in ((1, now + 18_000), (2, START + 18_000))]
        steps.append((now, codex(*rows)))
    assert lab.attempts(steps) == [{}, {}, {}, {"1": START + 180}, {"1": START + 180}]
    print(None)


def test_each_new_window_is_started_once(lab: Lab) -> None:
    """Follow two rollovers, with the pause between attempts.

    Parameters: lab - private home.
    Returns: None.
    """
    print(f"lab={type(lab).__name__}")
    end = START + 60 + 18_000
    steps = [(now, metadata(lab, now, window("5h", used, reset))) for now, used, reset in (
        (START - 60, 7, START), (START + 60, 7, START), (START + 90, 0, START), (START + 120, 0, end), (START + 180, 0, end), (end + 60, 7, end))]
    assert [step.get("1") for step in lab.attempts(steps)] == [None, *[START + 60] * 4, end + 60]
    print(None)


def test_a_newer_running_reading_vetoes_an_idle_timer(lab: Lab) -> None:
    """Codex's own older time loses against a newer reading that shows use.

    Parameters: lab - private home.
    Returns: None.
    """
    print(f"lab={type(lab).__name__}")
    status = metadata(lab, START - 60, window("5h", 0, None))
    row = status["codex"]["instances"][0]
    row |= {"home": str(lab.accounts[0]), "observed_at": START, "windows": [window("5h", 99, START + 9000)]}
    older = {"codex": {"instances": [row | {"observed_at": START - 120}]}}
    assert lab.attempts([(START, status), (START, older)]) == [{}, {"1": START}]
    print(None)


def test_weekly_reserve_is_respected(lab: Lab) -> None:
    """An account at its weekly reserve is not probed.

    Parameters: lab - private home.
    Returns: None.
    """
    print(f"lab={type(lab).__name__}")
    lab.write("settings.json", {"codex_weekly_floor_percent": 20})
    rows = [{"id": n, "observed_at": START, "windows": [window("5h", 0, START - 1), window("week", 80, START + 99)]} for n in (1, 2)]
    assert lab.attempts([(START, codex(*rows))]) == [{"1": START}]
    print(None)


@pytest.mark.parametrize(("argv", "variables", "parent", "expected"), [
    (["/opt/codex-native", "-c", "import signal; signal.pause()"], {}, "bash", True),
    (["/opt/codex-native", "-c", "import signal; signal.pause()"], {"CODEX_HOME": "/elsewhere"}, "bash", False),
    (["/opt/codex-native", "-c", "import signal; signal.pause()"], {"ACC_SKIP_TRACKER": "1", "TMUX_PANE": "%1"}, "bash", False),
    (["/opt/codex-native", "-c", "import signal; signal.pause()"], {"ACC_SKIP_TRACKER": "1", "TMUX_PANE": "%2"}, "bash", True),
    (["/opt/codex-native", "app-server", "--stdio"], {"ACC_SKIP_TRACKER": "1"}, "agentic-cli-status", False),
    (["/opt/codex-native", "app-server", "--stdio"], {"ACC_SKIP_TRACKER": "1"}, "bash", True),
    ([f"/home/test/{EDITOR}", "app-server", "--analytics-default-enabled"], {}, "bash", True),
])
def test_untracked_processes_keep_their_account(lab: Lab, argv: list[str], variables: dict, parent: str, expected: bool) -> None:
    """Only the status program's own readers may share an account with a probe.

    Parameters: lab - private home; argv - command line; variables - environment; parent - parent name;
        expected - whether the account counts as in use.
    Returns: None.
    """
    print(f"lab={type(lab).__name__} argv={argv} variables={variables} parent={parent} expected={expected}")
    (lab.home / "panes").write_text("%1\tagentic-cli-status\tcodex-2\n%2\tagentic-cli-status\tcodexx\n", encoding="utf-8")
    lab.agent(argv, {"CODEX_HOME": str(lab.accounts[0])} | variables, parent=parent)
    assert lab.in_use() is expected
    print(None)


@pytest.mark.parametrize(("changes", "turns", "mode", "expected"), [
    ({"active_completed_at": "2026-12-08T10:20:00+00:00"}, (), None, False),
    ({"active_completed_at": "x", "active_turn": True}, (), None, True),
    ({"active_completed_at": "x", "session_completion_pending_hook": True}, (), None, True),
    ({"active_completed_at": "x", "pid": 99}, (), None, True),
    ({"active_completed_at": "x", "feature_key": "other"}, (), None, True),
    ({}, ("task_started", "task_complete"), os.O_WRONLY, False),
    ({}, ("task_started", "task_complete", "task_started"), os.O_WRONLY, True),
    ({}, ("task_started", "task_complete"), os.O_RDONLY, True),
    ({}, (), None, True),
    ({"started_at": "2026-12-08T10:30:00+00:00"}, ("task_started", "task_complete"), os.O_WRONLY, True),
])
def test_an_open_session_is_free_only_when_its_turn_is_finished(lab: Lab, changes: dict, turns: tuple, mode: int | None, expected: bool) -> None:
    """The tracker or the conversation file must prove that nothing runs.

    Parameters: lab - private home; changes - edits of the tracked row; turns - events in the conversation;
        mode - how the process holds the file open, None without a file; expected - whether the account is in use.
    Returns: None.
    """
    print(f"lab={type(lab).__name__} changes={changes} turns={turns} mode={mode} expected={expected}")
    rollout = lab.accounts[0] / f"sessions/2026/rollout-{ID}.jsonl"
    rollout.parent.mkdir(parents=True)
    records = [{"type": "session_meta", "payload": {"id": ID}}]
    for number, kind in enumerate(turns):
        records.append({"type": "event_msg", "timestamp": f"2026-12-08T10:{18 + number}:00Z", "payload": {"type": kind, "turn_id": f"t{number // 2}"}})
    rollout.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    env = {"CODEX_HOME": str(lab.accounts[0]), "ACC_RUN_ID": "run", "ACC_FEATURE_KEY": "feature"}
    wrapper, _ = lab.agent(["/opt/codex-native", "-c", "import signal; signal.pause()"], env, () if mode is None else ((str(rollout), mode),))
    row = {"kind": "codex", "pid": wrapper, "codex_home": env["CODEX_HOME"], "feature_key": "feature", "active_turn": False,
           "started_at": "2026-12-08T10:16:06Z"}
    lab.write("state.json", {"boot_id": BOOT, "agents": {"run": row | changes}})
    lab.write("sessions/registry.json", {"sessions": {"s": {"id": "s", "kind": "codex", "tmux_name": "acc-codex", "launch_env": env}}})
    (lab.home / "names").write_text("acc-codex\n", encoding="utf-8")
    assert lab.in_use() is expected
    print(None)


@pytest.mark.parametrize(("names", "expected"), [("acc-codex-3\n", True), ("acc-codex-4\n", False), ("", False)])
def test_open_bookmarks_keep_their_account(lab: Lab, names: str, expected: bool) -> None:
    """A session in tmux without a known process counts as in use.

    Parameters: lab - private home; names - open tmux sessions; expected - whether account 1 is in use.
    Returns: None.
    """
    print(f"lab={type(lab).__name__} names={names!r} expected={expected}")
    rows = {str(n): {"id": str(n), "kind": "codex", "tmux_name": f"acc-codex-{n}", "launch_env": {"ACC_CODEX_INSTANCE": "1" if n == 3 else "2"}} for n in range(40)}
    lab.write("sessions/registry.json", {"sessions": rows})
    (lab.home / "names").write_text(names, encoding="utf-8")
    assert lab.in_use() is expected
    print(None)


def test_probe_uses_a_private_home_and_closes_itself(lab: Lab) -> None:
    """The program opens one session per idle account and does not repeat it.

    Parameters: lab - private home.
    Returns: None.
    """
    print(f"lab={type(lab).__name__}")
    now = time.time()
    lab.publish(codex({"id": 1, "observed_at": now, "windows": [window("5h", 0, now - 1)]}))
    for _ in range(2):
        assert lab.run("--once", "/opt/it's tracker", str(lab.root)).returncode == 0
    calls = (lab.home / "tmux-calls").read_text(encoding="utf-8").split("---\n")
    assert len(calls) == 3 and calls[2] == ""
    private = next(lab.root.glob("acc-codex-home-*"))
    assert private.stat().st_mode & 0o777 == 0o700
    assert (private / "auth.json").resolve() == lab.accounts[0] / "auth.json"
    assert sorted(path.name for path in private.iterdir()) == ["auth.json", "probe-instructions.txt"]
    launch = calls[0].splitlines()
    inner = launch[launch.index("-lc") + 1]
    shown = subprocess.run(["bash", "-c", f"set -- {inner}; printf '%s\\n' \"$@\""], capture_output=True, text=True, check=True).stdout.splitlines()
    assert shown == ["env", "ACC_CODEX_INSTANCE=1", "ACC_RATE_LIMIT_PROBE=1", f"ACC_RATE_LIMIT_CODEX_HOME={private}", "ACC_SESSION_RUN=1",
                     "ACC_SKIP_TRACKER=1", "ATTS_SUPPRESS_ANNOUNCEMENTS=1", "/opt/it's tracker", "ca", "-ng", "-nn", "-6", "-l", "Do not think. Say nothing."]
    assert launch[launch.index("-c") + 1] == str(lab.root)
    session = launch[launch.index("-s") + 1]
    assert session.startswith("acc-ratelimit-1-")
    assert calls[1].splitlines() == ["run-shell", "-b", f"sleep 60; tmux kill-session -t {session}; rm -rf -- '{private}'"]
    print(None)


def test_failed_probe_leaves_no_login_behind(lab: Lab) -> None:
    """The private home is removed when tmux cannot open the session.

    Parameters: lab - private home.
    Returns: None.
    """
    print(f"lab={type(lab).__name__}")
    lab.script("bin/tmux", "exit 1")
    now = time.time()
    lab.publish(codex({"id": 1, "observed_at": now, "windows": [window("5h", 0, now - 1)]}))
    assert lab.run("--once", "tracker", "/tmp").returncode == 0
    assert not list(lab.root.glob("acc-codex-home-*"))
    assert "rate-limit probe failed instance=1" in (lab.root / "log/events.log").read_text(encoding="utf-8")
    print(None)


def test_damaged_ledger_stops_probes(lab: Lab) -> None:
    """Without the last attempts nothing is started, and the file stays.

    Parameters: lab - private home.
    Returns: None.
    """
    print(f"lab={type(lab).__name__}")
    now = time.time()
    lab.publish(codex({"id": 1, "observed_at": now, "windows": [window("5h", 0, now - 1)]}))
    (lab.state / "auto-rate-limit-attempts.json").write_text("{damaged", encoding="utf-8")
    assert lab.run("--once", "tracker", "/tmp").returncode == 1
    assert (lab.state / "auto-rate-limit-attempts.json").read_text(encoding="utf-8") == "{damaged"
    assert not (lab.home / "tmux-calls").exists()
    print(None)


@pytest.mark.parametrize(("session", "agent", "expected"), [
    (False, {}, True),
    (True, {"active_turn": False}, True),
    (True, {"active_turn": True}, False),
    (True, {"active_turn": False, "started_at": "2099-01-01T00:00:00+00:00"}, False),
    (True, {"active_turn": False, "feature_key": "other"}, False),
])
def test_antigravity_models_start_while_no_agent_works(lab: Lab, session: bool, agent: dict, expected: bool) -> None:
    """Both quota groups start once, unless an open session may be working.

    Parameters: lab - private home; session - whether one is open; agent - its tracked row; expected - whether probes start.
    Returns: None.
    """
    print(f"lab={type(lab).__name__} session={session} agent={agent} expected={expected}")
    if session:
        row = {"id": "s", "kind": "antigravity", "tmux_name": "acc-antigravity", "launch_env": {"ACC_FEATURE_KEY": "feature"}}
        lab.write("sessions/registry.json", {"sessions": {"s": row}})
        (lab.home / "names").write_text("acc-antigravity\n", encoding="utf-8")
    row = {"kind": "antigravity", "feature_key": "feature", "started_at": "2020-01-01T00:00:00+00:00"}
    lab.write("state.json", {"boot_id": BOOT, "agents": {"a": row | agent}})
    steps = []
    for now in (START, START + 60):
        entry = {"available": True, "enabled": True, "source": "antigravity_usage", "observed_at": now,
                 "windows": [window("5h", 0, now + 18_000), window("week", 3, now + 9), window("Claude/GPT 5h", 0, None)]}
        steps.append((now, {"antigravity": entry}))
    assert lab.attempts(steps)[1] == ({"gemini-4-hydrogen-low": START, "claude-sonnet-5-5-low": START} if expected else {})
    print(None)


def test_antigravity_probe_is_isolated_and_removed(lab: Lab) -> None:
    """The real launch sees an empty home and none of the caller's secrets.

    Parameters: lab - private home.
    Returns: None.
    """
    print(f"lab={type(lab).__name__}")
    seen = lab.root / "seen"
    lab.script(".local/share/linux_codex_claude_code_setup/antigravity/agy",
               f'{{ pwd; echo "$HOME"; cat .gemini/config/agents/quota-probe/agent.md; env; printf "%s\\n" "$@"; }} > "{seen}.part"; mv "{seen}.part" "{seen}"')
    now = time.time()
    lab.publish({"antigravity": {"available": True, "enabled": True, "source": "antigravity_usage", "observed_at": now, "windows": [window("5h", 0, now - 1)]}})
    assert lab.run("--once", "tracker", "/tmp", GEMINI_API_KEY="secret", ACC_WORKFLOW_FILE="/plan.md", XDG_CONFIG_HOME="/mine").returncode == 0
    deadline = time.monotonic() + 10
    while not seen.exists():
        assert time.monotonic() < deadline
        time.sleep(0.02)
    text = seen.read_text(encoding="utf-8")
    home = Path(text.splitlines()[0])
    assert text.splitlines()[1] == str(home) and home.name.startswith("acc-antigravity-probe-")
    assert "tools: []\nskills: []\n" in text and f"XDG_CONFIG_HOME={home}/.config" in text
    assert not any(word in text for word in ("GEMINI_API_KEY", "ACC_WORKFLOW_FILE", "/mine"))
    assert text.splitlines()[-12:] == ["--agent", "quota-probe", "--model", "gemini-4-hydrogen-low", "--sandbox", "--disable-slash-commands",
                                       "--print-timeout", "45s", "--output-format", "json", "-p", "Say OK."]
    while home.exists():
        assert time.monotonic() < deadline
        time.sleep(0.02)
    print(None)


def test_worker_stops_with_its_parent_and_logs_an_error_once(lab: Lab) -> None:
    """The background program ends when the monitor is gone.

    Parameters: lab - private home.
    Returns: None.
    """
    print(f"lab={type(lab).__name__}")
    (lab.state / "auto-rate-limit-attempts.json").write_text("{damaged", encoding="utf-8")
    code = "import subprocess,sys,time; print(subprocess.Popen([sys.argv[1], 'tracker'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).pid, flush=True); time.sleep(5)"
    parent = subprocess.Popen([sys.executable, "-c", code, tool_path("acc-rate-limit-worker")], env=lab.env, stdout=subprocess.PIPE, text=True)
    worker = Path(f"/proc/{int(parent.stdout.readline())}/exe")
    parent.wait(timeout=15)
    assert worker.is_symlink()
    deadline = time.monotonic() + 5
    while worker.is_symlink():
        assert time.monotonic() < deadline
        time.sleep(0.05)
    log = (lab.root / "log/events.log").read_text(encoding="utf-8")
    assert log.count("automatic Codex probe check failed") == 1
    assert (lab.state / "auto-rate-limit-work").stat().st_mode & 0o777 == 0o700
    print(None)


def test_wrong_arguments_are_refused(lab: Lab) -> None:
    """Missing arguments print the usage and start nothing.

    Parameters: lab - private home.
    Returns: None.
    """
    print(f"lab={type(lab).__name__}")
    for arguments in ((), ("--once",), ("--once", "tracker"), ("a", "b")):
        done = lab.run(*arguments)
        assert done.returncode == 2 and "usage:" in done.stderr
    print(None)
