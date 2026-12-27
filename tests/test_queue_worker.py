"""The native queue worker and the Python monitor must treat the agent table alike."""

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import random
import re
import shutil
import signal
import subprocess
import sys
import time

import pytest

from rust_tools import state_probe, tool_path

ROOT = Path(__file__).resolve().parents[1]
BOOT = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
DEAD_PID = 2 ** 22 + 5
SETTLE = """
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path
tracker = SourceFileLoader("tracker", sys.argv[1]).load_module()
for line in sys.stdin:
    root = Path(line.rstrip("\\n"))
    tracker.STATE_DIR, tracker.STATE_FILE, tracker.LOCK_FILE = root, root / "state.json", root / "state.lock"
    with tracker.locked_state() as state:
        tracker.clean_stale_agents(state)
        tracker.scan_live_agents(state)
        tracker.process_pending_qwen_interrupts(state)
        tracker.clean_stale_queue_items(state)
        tracker.mark_running_queue_done(state)
        tracker.update_all_finished_announcement(state)
"""


@pytest.fixture
def home(tmp_path):
    """Prepare a home with a speech program that records its arguments.

    Parameters: tmp_path - test directory.
    Returns: yields the home directory.
    """
    print(f"tmp_path={tmp_path}")
    program = tmp_path / ".local/bin/agent-tts"
    program.parent.mkdir(parents=True)
    program.write_text('#!/bin/sh\nprintf "%s|" "$@" "$ATTS_ANNOUNCE_WORKSPACE" >> "$ACC_TRACKER_STATE_DIR/spoken"\n')
    program.chmod(0o755)
    yield tmp_path
    print(None)


def environment(home: Path, log: str = "log") -> dict:
    """Build an environment that reaches nothing outside the test home.

    Parameters: home - test home; log - log folder name.
    Returns: environment variables.
    """
    print(f"home={home} log={log}")
    result = {"HOME": str(home), "PATH": os.environ["PATH"], "ACC_LOG_DIR": str(home / log), "TZ": "Europe/Helsinki",
              "ACC_TRACKER_STATE_DIR": str(home / "unused"), "PYTHONPATH": str(ROOT / "scripts"), "PYTHONDONTWRITEBYTECODE": "1"}
    print(sorted(result))
    return result


def settle_python(home: Path, roots: list[Path]) -> None:
    """Settle state directories with the Python functions that the monitor uses.

    Parameters: home - test home; roots - state directories.
    Returns: None.
    """
    print(f"roots={len(roots)}")
    subprocess.run([sys.executable, "-c", SETTLE, str(ROOT / "scripts/codex-agent-tracker")], check=True, text=True,
                   input="".join(f"{root}\n" for root in roots), env=environment(home, "python-log"),
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(None)


def settle_rust(home: Path, roots: list[Path]) -> None:
    """Settle state directories with the native library.

    Parameters: home - test home; roots - state directories.
    Returns: None.
    """
    print(f"roots={len(roots)}")
    calls = "".join(json.dumps({"op": "settle", "path": str(root)}) + "\n" for root in roots)
    done = subprocess.run([state_probe()], input=calls, text=True, capture_output=True, check=True, env=environment(home, "rust-log"))
    assert set(done.stdout.split()) == {"null"}, done.stdout
    print(None)


def random_case(source: random.Random, now: datetime, live_pid: int) -> dict:
    """Compose the files of one tracker.

    Parameters: source - seeded generator; now - time of the test; live_pid - a process that is running.
    Returns: file names with their JSON documents.
    """
    print(f"now={now} live_pid={live_pid}")
    pick = source.choice

    def moment():
        """Choose a time around the published status.

        Parameters: none.
        Returns: ISO text, empty text or None.
        """
        print("parameters=none")
        ago = timedelta(seconds=pick([1, 5, 20, 21, 60, 4000]), microseconds=pick([0, 7]))
        result = pick([None, "", (now - ago).isoformat(), (now - ago).isoformat().replace("+00:00", "Z")])
        print(result)
        return result

    tokens = ["run-a", "run-b", "run-c"]
    agents, retired = {}, {}
    for token in tokens:
        started = moment()
        agent = {
            "pid": pick([live_pid] * 4 + [DEAD_PID, 0, None]), "label": pick(["Codex 2", "Local 1", "", "mistral Vibe"]),
            "kind": pick(["codex", "qwen", "vibe", "claude", "", "api"]), "agent_display": pick(["Codex Agent", "Local 3", "Google Antigravity", ""]),
            "voice": pick(["af_sky", "af_kore", ""]), "active_turn": pick([True, False, False]), "active_started_at": started,
            "active_completed_at": moment(), "project_path": pick(["/x/my--big_repo/", "/x/y/..", ""]), "cwd": pick(["/tmp/a_b", ""]),
            "project_name": pick(["Shop", ""]), "completion_message": pick(["", "", " fixed it! "]), "feature_key": pick(["", "key"]),
            "goal_completion_deferred": pick([True, False]), "goal_completion_checked_at": moment(), "queue_id": pick(["", "", "q1"]),
            "codex_instance": pick(["2", "", None]),
        }
        if source.random() < 0.3:
            agent.update(rate_limited_turn_at=started, rate_limited_turn_deadline=pick([0, now.timestamp() + 5400, now.timestamp() - 9]))
        if source.random() < 0.4:
            agent["session_completion_pending_hook"] = True
        if source.random() < 0.75:
            agents[token] = agent
        elif source.random() < 0.5:
            retired[token] = agent
    entries = []
    for token in [*tokens, "", "gone"]:
        if source.random() < 0.6:
            row = {
                "run_token": token, "tmux_name": pick(["", "acc-x"]), "phase": pick(["RUNNING", "DONE", "DONE", "RATE", "STOPPED", "INTERRUPTED"]),
                "phase_reason": pick(["", "awaiting-user-answer", "completed-footer", "settled-empty-prompt", "in-flight-footer", "recent-pane-activity"]),
                "kind": pick(["codex", "vibe", "grok"]), "active_turn": pick([True, False]), "goal_active": pick([True, False]),
                "ready_completed_at": moment() or "", "model_at_capacity": pick([True, False, False, None]),
            }
            if row["phase"] == "RATE" and source.random() < 0.7:
                row.update(rate_speech_deadline=pick([now.timestamp() + 90120, 0]), turn_started_at=moment() or "", codex_instance=pick([3, "4", None]))
            entries.append(row)
    items = [{"id": pick(["q1", "q2"]), "status": pick(["queued", "running", "done"]), "started_at": pick([(now - timedelta(seconds=30)).isoformat(), (now + timedelta(hours=1)).isoformat(), None, "bad"]),
              "owner_pid": pick([0, live_pid, DEAD_PID])} for _ in range(source.randrange(3))]
    state = {"boot_id": pick([BOOT] * 9 + ["old"]), "agents": agents, "retired_end_hook_agents": retired, "qwen_queue": items,
             "extra": {"é": [1.50, 2]}, "pending_qwen_interrupts": pick([{}, {"run-x": {"reason": "r"}}])}
    if source.random() < 0.3:
        state["all_done_since"] = moment()
    snapshot = {"updated_at": pick([moment(), (now - timedelta(seconds=20)).isoformat(), "2020-01-01T00:00:00"]), "entries": entries}
    transition = {"boot_id": pick([BOOT] * 9 + ["old"]), "updated_at": pick([moment(), (now + timedelta(hours=1)).isoformat()] + [None] * 4),
                  "running": pick([True, True, True, False]), "running_tokens": source.sample([*tokens, "gone", "acc-x"], source.randrange(1, 5))}
    if source.random() < 0.5:
        transition["waiting_since"] = pick([moment(), None])
    if agents and source.random() < 0.3:
        transition["covered_hooks"] = {token: agent["active_started_at"] or "" for token, agent in agents.items()}
    result = {"state.json": state, "agent_status_snapshot.json": snapshot, "all-finished-transition.json": transition}
    print(sorted(result))
    return result


def outcome(root: Path, started: str) -> dict:
    """Read what settling left behind, hiding times written by the test run.

    Parameters: root - state directory; started - time when the test started.
    Returns: file names with their contents.
    """
    print(f"root={root} started={started}")
    limit = (datetime.fromisoformat(started) + timedelta(minutes=30)).isoformat()

    def hide(match):
        """Replace a time of this run.

        Parameters: match - regular expression match.
        Returns: replacement text.
        """
        print("match=<time>")
        result = "NOW" if started <= match[0] <= limit else match[0]
        print(result)
        return result

    result = {}
    for path in sorted(root.iterdir()):
        text = re.sub(r"\d{4}-\d\d-\d\dT[\d:.]+\+00:00", hide, path.read_text())
        result[path.name] = json.loads(text) if path.name == "all-finished-transition.json" else text
    print(sorted(result))
    return result


def test_settling_matches_python(home):
    """Both languages leave the same files, log and speech for generated trackers.

    Parameters: home - test home.
    Returns: None.
    """
    print(f"home={home}")
    # Compile before sampling the clock so both workers see the same minute.
    state_probe()
    source, now = random.Random(5), datetime.now(timezone.utc) - timedelta(seconds=1)
    live = subprocess.Popen(["sleep", "600"])
    pairs = []
    try:
        for number in range(300):
            pair = [home / language / str(number) for language in ("python", "rust")]
            case = random_case(source, now, live.pid)
            for root in pair:
                (root / "feature-label").mkdir(parents=True)
                for name, document in case.items():
                    (root / name).write_text(json.dumps(document), encoding="utf-8")
                (root / "feature-label").rmdir()
            pairs.append(pair)
        settle_python(home, [pair[0] for pair in pairs])
        settle_rust(home, [pair[1] for pair in pairs])
    finally:
        live.kill()
        live.wait()
    time.sleep(1)
    started = now.isoformat()
    spoken = 0
    for python, rust in pairs:
        expected = outcome(python, started)
        assert outcome(rust, started) == expected, python
        spoken += "spoken" in expected
    assert spoken > 20
    logs = [[re.sub(r"^\S+ | age=\d+s", "", line) for line in (home / name / "events.log").read_text().splitlines()] for name in ("python-log", "rust-log")]
    # Agents of the real user are found by both, in case one runs beside the test.
    logs = [[line for line in log if not line.startswith("discovered")] for log in logs]
    assert logs[0] == logs[1] and len(logs[0]) > 100
    print(None)


@pytest.mark.parametrize("name, variables", [
    (".local/codex-qwen/bin/codex", {"ACC_LABEL": "Local 7", "ACC_FEATURE_KEY": "k", "ATTS_QWEN_VOICE": "af_bella"}),
    (".local/share/linux_codex_claude_code_setup/npm/bin/codex", {"CODEX_AGENT_PROJECT_NAME": "Shop", "AGENT_COMMAND_CENTER_DISPLAY": "X"}),
    ("odd/.local/codex-api/lib/node_modules/@openai/codex/bin/codex", {"CODEX__TTS_VOICE": "af_v"}),
    (".local/bin/qwen12", {}),
    (".local/bin/codex-extra", {"CODEX_HOME": "/x/.codex-api"}),
    (".local/bin/other", {}),
])
def test_started_agents_are_found_alike(home, name, variables):
    """An agent started outside ACC gets the same row, and its child processes get none.

    Parameters: home - test home; name - agent program; variables - its environment.
    Returns: None.
    """
    print(f"home={home} name={name} variables={sorted(variables)}")
    program = home / name
    program.parent.mkdir(parents=True, exist_ok=True)
    wrapper = name.startswith(".local/bin")
    if wrapper:
        program.write_text(f'#!/bin/bash\n(exec -a "{home}/.local/codex-qwen/bin/codex" sleep 60) &\necho ready\nwait\n')
        command = ["bash", str(program), "two words"]
    else:
        command = [str(program), "-c", 'import time; print("ready", flush=True); time.sleep(60)']
    settings = home / ".config/agent-tts/voices.json"
    settings.parent.mkdir(parents=True)
    settings.write_text('{"codex": "af_saved"}')
    library = home / ".local/share/codex-claude-tts-announcements/lib/agent_tts/voices.py"
    library.parent.mkdir(parents=True)
    library.write_text('def saved_voice(kind):\n    return {"codex": "af_saved"}.get(kind, "")\n')
    agent = subprocess.Popen(command, executable=None if wrapper else sys.executable, cwd=home, stdout=subprocess.PIPE,
                             env={"HOME": str(home), "PATH": os.environ["PATH"], **variables}, start_new_session=True)
    found = []
    try:
        assert agent.stdout.readline() == b"ready\n"
        time.sleep(0.2)
        for settle, language in ((settle_python, "python"), (settle_rust, "rust")):
            root = home / language
            settle(home, [root])
            rows = json.loads((root / "state.json").read_text())["agents"]
            for row in rows.values():
                assert datetime.fromisoformat(row.pop("started_at"))
            found.append({token: row for token, row in rows.items() if str(home) in row["command"]})
    finally:
        os.killpg(agent.pid, signal.SIGKILL)
        agent.wait()
    assert found[0] == found[1]
    # A wrapper that ACC does not know hides nothing, so its child counts.
    assert len(found[1]) == 1
    print(None)


@pytest.mark.parametrize("child", [True, False])
def test_waiting_interrupt_reaches_the_agent(home, child):
    """Stale pending_qwen_interrupts entries are cleared without killing live Local sessions.

    Parameters: home - test home; child - whether the agent process is known.
    Returns: None.
    """
    print(f"home={home} child={child}")
    code = 'import signal,sys,time\nsignal.signal(2, lambda *_: sys.exit(42))\nprint("ready", flush=True)\ntime.sleep(60)'
    agent = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, start_new_session=True)
    root = home / "state"
    root.mkdir()
    row = {"kind": "qwen", "queue_id": "q", "pid": agent.pid, "child_pid": agent.pid if child else 0}
    (root / "state.json").write_text(json.dumps({"boot_id": BOOT, "agents": {"t": row}, "pending_qwen_interrupts": {"t": {"reason": "done"}}}))
    try:
        assert agent.stdout.readline() == b"ready\n"
        settle_rust(home, [root])
        assert agent.poll() is None
    finally:
        if agent.poll() is None:
            agent.kill()
            agent.wait(timeout=5)
    assert json.loads((root / "state.json").read_text())["pending_qwen_interrupts"] == {}
    print(None)


def test_worker_runs_until_stopped_and_keeps_a_damaged_table(home):
    """The program settles the queue repeatedly, and reports a damaged table without replacing it.

    Parameters: home - test home.
    Returns: None.
    """
    print(f"home={home}")
    root = home / "state"
    root.mkdir()
    (root / "state.json").write_text("{damaged")
    worker = subprocess.Popen([tool_path("acc-queue-worker")], stderr=subprocess.DEVNULL,
                              env={**environment(home), "ACC_TRACKER_STATE_DIR": str(root)})
    log = home / "log/events.log"
    try:
        deadline = time.monotonic() + 10
        while not (log.exists() and "queue worker error" in log.read_text()):
            assert time.monotonic() < deadline
            time.sleep(0.05)
        assert (root / "state.json").read_text() == "{damaged"
        (root / "state.json").write_text(json.dumps({"boot_id": BOOT, "agents": {"t": {"pid": DEAD_PID, "label": "Local"}}}))
        while "stale removed: Local" not in log.read_text():
            assert time.monotonic() < deadline
            time.sleep(0.05)
        time.sleep(0.1)
        settled = (root / "state.json").stat().st_mtime_ns
        time.sleep(2.2)
        assert (root / "state.json").stat().st_mtime_ns == settled, "an unchanged table is not rewritten"
        assert worker.poll() is None
    finally:
        worker.send_signal(signal.SIGINT)
        assert worker.wait(timeout=5) == -signal.SIGINT
    print(None)


def test_tracker_command_hands_over_to_native_worker(tmp_path):
    """Exec the adjacent worker and report when that program is missing.
    Parameters: tmp_path - isolated directory containing the copied public tracker.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    tracker = tmp_path / "acc-tracker"
    shutil.copy2(tool_path("acc-tracker"), tracker)
    worker = tmp_path / "acc-queue-worker"
    marker = tmp_path / "worker-ran"
    worker.write_text('#!/bin/sh\nprintf "ran" > "$MARKER"\nexit 37\n')
    worker.chmod(0o755)
    env = {**environment(tmp_path), "ACC_TRACKER_NATIVE_ONLY": "1", "MARKER": str(marker)}
    done = subprocess.run([tracker, "queue-worker"], env=env, capture_output=True, text=True, timeout=10)
    assert done.returncode == 37, done.stderr
    assert marker.read_text() == "ran"
    worker.unlink()
    missing = subprocess.run([tracker, "queue-worker"], env=env, capture_output=True, text=True, timeout=10)
    assert missing.returncode == 1
    assert "acc-queue-worker is missing. Run the Agent Command Center installer." in missing.stderr
    print(None)
