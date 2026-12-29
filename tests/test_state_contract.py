"""Python and Rust must read, write and lock the shared state files alike."""

import dataclasses
import fcntl
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import time

import pytest

import agent_workflow_status as workflow
import tracker_sessions as sessions
from rust_tools import state_probe

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
NOW = 1_790_000_000
PHASES = ["Investigate", "Plan", "Establish worktree", "Write code", "Write documentation", "Other"]
STATUSES = ["pending", "in_progress", "complete", "skipped", "done"]


def rust(*calls: dict) -> list:
    """Run library calls in one probe process.

    Parameters: calls - operations with their arguments.
    Returns: one decoded result for each call.
    """
    print(f"calls={len(calls)}")
    done = subprocess.run([state_probe()], input="".join(json.dumps(call) + "\n" for call in calls),
                          capture_output=True, text=True, check=True)
    result = [json.loads(line) for line in done.stdout.splitlines()]
    print(f"results={len(result)}")
    return result


def python(code: str, *arguments: object, **environment: str) -> subprocess.Popen:
    """Start a Python process that uses the tracker modules.

    Parameters: code - program; arguments - its argv; environment - extra variables.
    Returns: the running process.
    """
    print(f"arguments={arguments}")
    result = subprocess.Popen([sys.executable, "-c", code, *map(str, arguments)], stderr=subprocess.DEVNULL,
                              env={**os.environ, "PYTHONPATH": str(SCRIPTS), **environment})
    print(f"pid={result.pid}")
    return result


def probe(call: dict) -> subprocess.Popen:
    """Start one library call without waiting for it.

    Parameters: call - operation with its arguments.
    Returns: the running process.
    """
    print(f"call={call}")
    result = subprocess.Popen([state_probe()], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, text=True)
    result.stdin.write(json.dumps(call) + "\n")
    result.stdin.close()
    print(f"pid={result.pid}")
    return result


def finish(processes: list) -> None:
    """Wait for every process and require success.

    Parameters: processes - running processes.
    Returns: None.
    """
    print(f"processes={len(processes)}")
    assert [process.wait(timeout=120) for process in processes] == [0] * len(processes)
    print(None)


def registry_files(root: Path) -> tuple[Path, Path]:
    """Locate the registry through the Python code.

    Parameters: root - state directory.
    Returns: registry and lock paths.
    """
    print(f"root={root}")
    result = sessions.registry_path(root), sessions.registry_lock_path(root)
    print(result)
    return result


def test_registry_rewrite_is_byte_identical(tmp_path):
    """Rust keeps every value, unknown key, escape and number that Python wrote.

    Parameters: tmp_path - state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    path, lock = registry_files(tmp_path)
    with sessions.locked_registry(tmp_path) as data:
        data["z"] = [1e16, 1e-7, 0.1, -0.0, 2**70, 1_790_000_000_123_456_789, True, None, {}, []]
        data["sessions"]["é😀\u2028\x7f\"\\/\x01"] = {"b": {"d": 1, "c": 2}, "a": "日本", "￿": 1, "😀": 2}
    before, mode = path.read_bytes(), path.stat().st_mode
    assert rust({"op": "rewrite", "path": str(path), "lock": str(lock)}) == [True]
    assert (path.read_bytes(), path.stat().st_mode) == (before, mode)
    assert sorted(item.name for item in path.parent.iterdir()) == ["registry.json", "registry.lock"]
    print(None)


@pytest.mark.parametrize("content", ['{"sessions": {', '{"a": "\\ud800"}', '{"a": NaN}', "\ufeff{}", ""])
def test_unreadable_registry_is_never_overwritten(tmp_path, content):
    """A document Rust cannot represent exactly is an error, not an empty registry.

    Parameters: tmp_path - state directory; content - document.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} content={content!r}")
    path, lock = registry_files(tmp_path)
    path.parent.mkdir()
    path.write_text(content, encoding="utf-8")
    result, = rust({"op": "rewrite", "path": str(path), "lock": str(lock)})
    assert "error" in result and path.read_text(encoding="utf-8") == content
    print(None)


def test_each_language_waits_for_the_others_lock(tmp_path):
    """A held lock blocks the other language until it is released.

    Parameters: tmp_path - state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    path, lock = registry_files(tmp_path)
    call = {"op": "increment", "path": str(path), "lock": str(lock), "key": "n", "count": 1}
    with sessions.locked_registry(tmp_path) as data:
        waiting = probe(call)
        time.sleep(0.4)
        assert waiting.poll() is None and not path.exists()
        data["n"] = 41
    finish([waiting])
    assert json.loads(path.read_text())["n"] == 42
    busy = probe({**call, "count": 3000})
    blocked = False
    with lock.open("a") as stream:
        while busy.poll() is None and not blocked:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(stream, fcntl.LOCK_UN)
            except BlockingIOError:
                blocked = True
    finish([busy])
    assert blocked
    print(None)


REGISTRY_WRITER = """
import sys, pathlib, tracker_sessions as s
for _ in range(int(sys.argv[3])):
    with s.locked_registry(pathlib.Path(sys.argv[1])) as data:
        data[sys.argv[2]] = data.get(sys.argv[2], 0) + 1
        data["shared"] = data.get("shared", 0) + 1
"""


def test_concurrent_registry_writers_lose_nothing(tmp_path):
    """Three Python and six Rust writers keep every update, and readers see whole files.

    Parameters: tmp_path - state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    path, lock = registry_files(tmp_path)
    writers = [python(REGISTRY_WRITER, tmp_path, f"py{n}", 200) for n in range(3)]
    writers += [probe({"op": "increment", "path": str(path), "lock": str(lock), "key": key, "count": 200})
                for key in ["rs0", "rs1", "rs2", "shared", "shared", "shared"]]
    reads = 0
    while any(writer.poll() is None for writer in writers):
        if path.exists():
            json.loads(path.read_text(encoding="utf-8"))
            reads += 1
    finish(writers)
    data = json.loads(path.read_text())
    assert reads and data.pop("sessions") == {}
    assert data == {"py0": 200, "py1": 200, "py2": 200, "rs0": 200, "rs1": 200, "rs2": 200, "shared": 1200}
    print(None)


TRACKER_WRITER = """
import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader("tracker", sys.argv[1])
tracker = importlib.util.module_from_spec(importlib.util.spec_from_loader("tracker", loader))
loader.exec_module(tracker)
tracker.announce_finished_transition = lambda *_args, **_kwargs: None
for _ in range(int(sys.argv[2])):
    with tracker.locked_state() as state:
        state["shared"] = state.get("shared", 0) + 1
"""


def test_concurrent_tracker_state_writers_lose_nothing(tmp_path):
    """The tracker's own state file follows the same rules.

    Parameters: tmp_path - state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    tracker = SCRIPTS / "codex-agent-tracker"
    environment = {"ACC_TRACKER_STATE_DIR": str(tmp_path)}
    finish([python(TRACKER_WRITER, tracker, 1, **environment)])
    call = {"op": "increment", "path": str(tmp_path / "state.json"), "lock": str(tmp_path / "state.lock"),
            "key": "shared", "count": 100}
    finish([python(TRACKER_WRITER, tracker, 60, **environment) for _ in range(2)] + [probe(call) for _ in range(3)])
    state = json.loads((tmp_path / "state.json").read_text())
    assert state["shared"] == 421 and {"agents", "boot_id", "settings"} <= state.keys()
    print(None)


BIND_WRITER = """
import sys, pathlib, tracker_sessions as s
root = pathlib.Path(sys.argv[1])
for n in range(30):
    s.persist_runtime_session_id_for_entry(s.get_session(sys.argv[2], root), f"run{n}", root=root)
"""


def test_one_conversation_has_one_owner(tmp_path):
    """Sessions racing for the same conversations never share one.

    Parameters: tmp_path - state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    with sessions.locked_registry(tmp_path) as data:
        for n in range(6):
            data["sessions"][f"s{n}"] = {"id": f"s{n}", "kind": "vibe", "project_path": str(tmp_path)}
    racers = [python(BIND_WRITER, tmp_path, f"s{n}") for n in range(3)]
    racers += [probe({"op": "bind", "path": str(tmp_path), "id": f"s{n}", "runtime": "run0"}) for n in range(3, 6)]
    finish(racers)
    owned = [row.get("runtime_session_id") for row in sessions.list_sessions(tmp_path)]
    owned = [runtime for runtime in owned if runtime]
    assert owned.count("run0") == 1 and len(owned) == len(set(owned))
    print(None)


def test_binding_rules_match(tmp_path):
    """Both languages accept and refuse the same conversations.

    Parameters: tmp_path - state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    project, link = tmp_path / "project", tmp_path / "link"
    project.mkdir()
    link.symlink_to(project)
    rows = {
        "free": {"kind": "vibe", "project_path": str(project)},
        "bound": {"kind": "vibe", "project_path": str(project), "runtime_session_id": "taken"},
        "other-kind": {"kind": "codex", "project_path": str(project), "runtime_session_id": "codex-run"},
        "elsewhere": {"kind": "vibe", "project_path": "/nowhere", "runtime_session_id": "far"},
        "linked": {"kind": "vibe", "project_path": str(link), "pre_launch_runtime_session_id": "old"},
    }
    for name, runtime in [(name, runtime) for name in rows
                          for runtime in ["taken", "codex-run", "far", "old", " new ", " "]]:
        files = []
        for language in ["python", "rust"]:
            root = tmp_path / language
            with sessions.locked_registry(root) as data:
                data["sessions"] = {key: {"id": key, **row} for key, row in rows.items()}
            if language == "python":
                sessions.persist_runtime_session_id_for_entry(sessions.get_session(name, root), runtime, root=root)
            else:
                rust({"op": "bind", "path": str(root), "id": name, "runtime": runtime})
            files.append(sessions.registry_path(root).read_text())
        assert files[0] == files[1], (name, runtime)
    print(None)


def random_plan(source: random.Random) -> str:
    """Compose a plan from valid, damaged and foreign rows.

    Parameters: source - seeded generator.
    Returns: Markdown text.
    """
    print("source=<random>")
    rows = ["## Tasks"]
    for _ in range(source.randrange(7)):
        rows.append(f"| {source.choice(['1', '2', 'x', ''])} | {source.choice(PHASES)} | {source.choice(STATUSES)} | d |")
    rows.append(source.choice(["## Microsteps", "## Microsteps ", "## Other"]))
    for _ in range(source.randrange(14)):
        middle = source.choice(["", f"{source.choice(['a/b', 'c', '-', ''])} | {source.choice(['3.0', '3.4', '3.12', '3.04', '-', '3'])} | "])
        rows.append(f"| {source.randrange(-1, 12)} | {source.choice(PHASES)} | {middle}"
                    f"{source.choice(['act', '', 'a \\| b', 'é|', 'x\\\\| y'])} | {source.choice(STATUSES)} | e |{source.choice(['', '|', ' ', 'z'])}")
    rows.insert(source.randrange(len(rows)), source.choice(["", "text", "| 1 | Plan | pending | |", "\x1f| 3 | Plan | complete | x |"]))
    result = source.choice(["\n", "\r\n", "\n\n", "\u2028", "\x0b"]).join(rows)
    print(f"characters={len(result)}")
    return result


def measured(plan: Path) -> list:
    """Read progress in Python in the layout the probe prints.

    Parameters: plan - plan path.
    Returns: JSON-compatible fields.
    """
    print(f"plan={plan}")
    p = workflow.read_workflow_progress(plan)
    result = json.loads(json.dumps([p.tasks, [dataclasses.astuple(step) for step in p.microsteps], p.awaiting_update,
        p.ended, p.unreported, p.skip_reason, p.interaction_mode, p.interaction_state, p.task_pending, p.checkpoint_due]))
    result[1] = [[s["step"], s["phase"], s["action"], s["status"], s["evidence"], s["feature"], s["stage"]]
                 for s in map(dataclasses.asdict, p.microsteps)]
    print(f"tasks={len(result[0])}")
    return result


def test_progress_matches_for_generated_plans(tmp_path):
    """Both parsers measure 400 generated plans and checkpoint states alike.

    Parameters: tmp_path - plan directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    source = random.Random(7)
    plans = []
    for number in range(400):
        plan = tmp_path / f"p{number}.md"
        plans.append(plan)
        now = int(time.time())
        asked = (now - source.choice([5, 2000])) * 10**9
        if source.random() < 0.95:
            plan.write_bytes(random_plan(source).encode() + source.choice([b""] * 9 + [b"\xff", b"x" * (workflow.PLAN_SIZE_LIMIT + 1)]))
            stamp = now - source.choice([0, 1000, 3000])
            os.utime(plan, (stamp, stamp))
        for child in range(source.choice([0, 0, 1, 2])):
            plan.with_suffix(".agents").mkdir(exist_ok=True)
            (plan.with_suffix(".agents") / f"{child}.md").write_text(random_plan(source), encoding="utf-8")
        if source.random() < 0.8:
            request = {"requested_at_ns": asked, "plan_requested_at_ns": source.choice([asked, 0, asked - 9, asked + 1, 1.0]),
                       "mode": source.choice(["task", "continue", "question", "", "odd"]), "turn_id": source.choice(["t", None]),
                       "steering": source.choice([True, False, 1]), "steering_receipt_ns": source.choice([0, asked + 10**9, True])}
            for key in source.sample(sorted(request), source.randrange(3)):
                del request[key]
            plan.with_suffix(".request.json").write_text(json.dumps(request))
        if source.random() < 0.4:
            plan.with_suffix(".completion.json").write_text(json.dumps(
                {"requested_at_ns": source.choice([asked, asked - 1]), "completed_at_ns": asked + source.choice([1, -5]),
                 "outcome": source.choice(["Complete", "Interrupted", "Odd"])}))
    results = rust(*[{"op": "progress", "path": str(plan)} for plan in plans])
    for plan, result in zip(plans, results, strict=True):
        assert result == measured(plan), plan
    assert sum(bool(result[0]) for result in results) > 200
    print(None)


def snapshot(root: Path) -> dict:
    """Read every file below a directory except locks.

    Parameters: root - directory.
    Returns: contents and permissions by relative path.
    """
    print(f"root={root}")
    result = {str(path.relative_to(root)): (path.read_bytes(), path.stat().st_mode & 0o777)
              for path in root.rglob("*") if path.is_file() and path.suffix != ".lock"}
    print(f"files={len(result)}")
    return result


def test_checkpoint_writers_match_for_generated_turns(tmp_path):
    """Sequences of prompts and turn ends leave the same files in both languages.

    Parameters: tmp_path - plan directories.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    source = random.Random(11)
    for number in range(60):
        roots = [tmp_path / str(number) / language for language in ["python", "rust"]]
        for root in roots:
            root.mkdir(parents=True)
        clock = NOW
        for _ in range(12):
            clock += source.choice([0, 0, 3, 100, -50])
            action = source.random()
            if action < 0.25:
                content = random_plan(source).encode()
                stamp = clock + source.choice([-1, 1])
                for root in roots:
                    (root / "s.agents").mkdir(exist_ok=True)
                    for path in [root / "s.md", root / "s.agents/a.md"]:
                        path.write_bytes(content)
                        os.utime(path, (stamp, stamp))
                continue
            if action < 0.45:
                call = {"op": "completion", "at": clock + 0.123456, "outcome": source.choice(["Complete", "Interrupted", "Odd"]),
                        "shutdown": source.random() < 0.4}
                accepted = workflow.record_workflow_completion(roots[0] / "s.md", call["at"], call["outcome"],
                                                              shutdown_interrupted=call["shutdown"])
            elif action < 0.55:
                for root in roots:
                    workflow.update_workflow_recovery(root / "s.md", boot_continuation_ns=(clock + 50) * 10**9)
                    workflow.update_workflow_recovery(root / "s.md", turn_id="t1", awaiting_input=True)
                continue
            else:
                call = {"op": "request", "at": clock + 0.75, "mode": source.choice(["", "task", "continue", "question"]),
                        "turn": source.choice(["", "t1", "t2"]), "new_plan": source.random() < 0.5,
                        "steering": source.random() < 0.3, "retain": source.random() < 0.2,
                        "prompt": source.choice(["", "a  <b> & \"c\"\n\x1fd", "é" * 1001]),
                        "recovered": source.choice([None, None, NOW * 10**9])}
                accepted = workflow.record_workflow_request(
                    roots[0] / "s.md", call["at"], False, call["mode"], call["turn"], call["recovered"],
                    new_plan=call["new_plan"], steering=call["steering"], prompt=call["prompt"], retain_plan=call["retain"])
            assert rust({**call, "path": str(roots[1] / "s.md")}) == [accepted], call
            files = [snapshot(root) for root in roots]
            for documents in files:
                name = "s.request.json"
                if name in documents:
                    request = json.loads(documents[name][0])
                    request["steering_receipt_ns"] = bool(request.get("steering_receipt_ns"))
                    documents[name] = (json.dumps(request), documents[name][1])
            assert files[0] == files[1], call
    print(None)


REQUEST_WRITER = """
import sys, pathlib, agent_workflow_status as w
for n in range(100):
    w.record_workflow_request(pathlib.Path(sys.argv[1]), int(sys.argv[2]) + n * 2, turn_id=f"py{n}")
"""


def test_concurrent_prompts_keep_the_newest(tmp_path):
    """Racing prompt writers end with the newest prompt and never show a partial file.

    Parameters: tmp_path - plan directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    plan, checkpoint = tmp_path / "s.md", tmp_path / "s.request.json"
    calls = "".join(json.dumps({"op": "request", "path": str(plan), "at": NOW + n * 2 + 1, "turn": f"rs{n}"}) + "\n"
                    for n in range(100))
    writers = [python(REQUEST_WRITER, plan, NOW) for _ in range(2)]
    for _ in range(2):
        writers.append(subprocess.Popen([state_probe()], stdin=subprocess.PIPE, text=True,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        writers[-1].stdin.write(calls)
        writers[-1].stdin.close()
    newest = 0
    while any(writer.poll() is None for writer in writers):
        if checkpoint.exists():
            current = json.loads(checkpoint.read_text())["requested_at_ns"]
            assert current >= newest
            newest = current
    finish(writers)
    assert workflow.read_workflow_request(plan)["turn_id"] == "rs99"
    assert not list(tmp_path.glob("*.tmp"))
    print(None)
