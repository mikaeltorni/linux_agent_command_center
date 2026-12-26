"""Public checks for the tracker commands that run without Python."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unicodedata
from pathlib import Path

import pytest
from rust_tools import tool_path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = '#!/bin/bash\nprintf "%s|" "$@" > "$HOME/engine"\necho answer\nexit 3\n'


def run(home: Path, *words: str, program: str = "native", env_overrides: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """Run one tracker command in an isolated home.

    Parameters: home - isolated home; words - command line; program - native, standalone without fallback, or python; env_overrides - optional safe test values.
    Returns: the completed process.
    """
    print(f"home={home} words=<redacted> program={program} env_overrides=<redacted>")
    native = str(tool_path("acc-tracker"))
    command = [native] if program != "python" else [sys.executable, str(ROOT / "scripts/codex-agent-tracker")]
    env = {
        "HOME": str(home),
        "PATH": os.defpath,
        "ACC_TRACKER_STATE_DIR": str(home),
        "ACC_LOG_DIR": str(home / "log"),
        "ACC_PYTHON_UNICODE_VERSION": unicodedata.unidata_version,
        "LANG": "C.UTF-8",
    }
    if env_overrides:
        env.update(env_overrides)
    if program == "standalone":
        env["ACC_TRACKER_NATIVE_ONLY"] = "1"
    result = subprocess.run([*command, *words], env=env, capture_output=True, text=True, timeout=60)
    print(f"result=<redacted process> status={result.returncode}")
    return result


@pytest.mark.parametrize("program", ["standalone", "python"])
def test_model_status(tmp_path, program):
    """Render the published model snapshot without requiring a Python fallback.

    Parameters: tmp_path - isolated tracker root; program - public tracker entrypoint.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program}")
    path = tmp_path / "model_status_bar.json"
    path.write_text("{")
    empty = run(tmp_path, "model-status", program=program)
    assert empty.returncode == 0 and "No agent terminals are running." in empty.stdout
    assert path.read_text() == "{"
    agent = {"phase": "RATE", "model_at_capacity": True, "paused_elapsed_seconds": 65,
             "title": "Résumé", "project_tag": "acc", "worktree": "/repo", "branch": "main"}
    rates = [{"kind": "cx", "tokens_per_minute": 1500}, {"label": "idle", "tokens_per_minute": 0}]
    document = {"providers": [{"label": "Codex", "running": 0, "live": 1, "agents": [agent]}],
                "harness_rates": rates, "total_live": 1}
    path.write_text(json.dumps(document))
    plain = run(tmp_path, "model-status", program=program)
    assert plain.returncode == 0
    assert plain.stdout.endswith(
        "Rates: cx 0/s 2k/min n/a/h\nCodex: 0 running / 1 live\n"
        "  acc RATE · 1:05  Résumé\n               /repo [main]\n"
    ), plain.stdout
    raw = run(tmp_path, "model-status", "--json", program=program)
    assert raw.returncode == 0
    assert json.loads(raw.stdout) == dict(document, codex_instance_count=1, total_running=0)
    assert run(tmp_path, "model-status", "--invalid", program=program).returncode != 0
    assert json.loads(path.read_text()) == document
    print(None)


def save(home: Path, **fields: object) -> None:
    """Write an agent table of the current boot.

    Parameters: home - isolated home; fields - content of the table.
    Returns: None.
    """
    print(f"home={home} fields={fields}")
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    (home / "state.json").write_text(json.dumps({"boot_id": boot, **fields}))
    print(None)


def load(home: Path) -> dict:
    """Read the agent table.

    Parameters: home - isolated home.
    Returns: its content.
    """
    print(f"home={home}")
    result = json.loads((home / "state.json").read_text())
    print(result)
    return result


@pytest.mark.parametrize("program", ["native", "python"])
def test_queue_commands(tmp_path, program):
    """List, cancel, retry and clear queue items, and report unknown ones.

    Parameters: tmp_path - isolated home; program - entry point.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program}")
    item = {"prompt": "x" * 91, "project_name": "Demo", "created_at": "today"}
    save(tmp_path, qwen_queue=[{**item, "id": "a", "status": "queued"}, {**item, "id": "b", "status": "failed", "token": "t"}])
    listed = run(tmp_path, "queue", "list", program=program)
    assert listed.stdout.splitlines()[:2] == ["- a [queued] Demo today", "  " + "x" * 87 + "..."]
    assert run(tmp_path, "queue", "cancel", "a", program=program).stdout == "Cancelled a.\n"
    assert run(tmp_path, "queue", "retry", "b", program=program).stdout == "Requeued b.\n"
    first, second = load(tmp_path)["qwen_queue"]
    assert first["status"] == "cancelled" and first["finished_at"]
    assert second["status"] == "queued" and second["token"] is None
    for action, message in (("cancel", "No queued item found for zz."), ("retry", "No retryable item found for zz.")):
        missing = run(tmp_path, "queue", action, "zz", program=program)
        assert missing.returncode == 1 and message in missing.stderr
    assert run(tmp_path, "queue", "clear-done", program=program).stdout == "Removed 1 completed queue item(s).\n"
    assert [item["id"] for item in load(tmp_path)["qwen_queue"]] == ["b"]
    run(tmp_path, "reset", program=program)
    assert run(tmp_path, "queue", "list", program=program).stdout == "Local queue is empty.\n"
    print(None)


def test_child_pid_shutdown_and_reset(tmp_path):
    """Change the agent table, and let only reset replace a damaged one.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    save(tmp_path, agents={"t": {"kind": "codex", "pid": 1}}, shutdown_requested=True)
    assert run(tmp_path, "set-child-pid", "--token", "t", "--pid", "42").returncode == 0
    assert run(tmp_path, "set-child-pid", "--token", "other", "--pid", "42").returncode == 1
    assert run(tmp_path, "cancel-shutdown").stdout == "Shutdown request cancelled.\n"
    state = load(tmp_path)
    assert state["agents"]["t"]["child_pid"] == 42 and state["shutdown_requested"] is False
    assert "Cleared 1 tracked session(s) and 0 queue item(s)" in run(tmp_path, "reset").stdout
    assert load(tmp_path)["agents"] == {}
    (tmp_path / "state.json").write_text("{damaged")
    assert run(tmp_path, "cancel-shutdown").returncode == 1
    assert (tmp_path / "state.json").read_text() == "{damaged"
    assert run(tmp_path, "reset").returncode == 0
    assert load(tmp_path)["pending_qwen_interrupts"] == {}
    print(None)


@pytest.mark.parametrize("program", ["native", "python"])
@pytest.mark.parametrize("words, sent, answer", [
    (["speed"], "speed|", 3),
    (["speed", "1.25"], "speed|1.25|", 3),
    (["volume", "80%"], "volume|80%|", 3),
    (["silent", "on", "--voice", "v", "--codex-home", "/c"], "silent|on|--voice|v|--codex-home|/c|", 3),
    (["silent", "--codex-home", "/c"], "silent|toggle|--voice|af_sky|--codex-home|/c|", 3),
    (["voice", "--text", "GPT 6.2 ok.", "--voice", "v", "--codex-home", "/c", "--no-play"],
     "voice|--text|GPT 6 point 2 ok.|--voice|v|--codex-home|/c|--no-play|", 0),
    (["clarify", "--voice", "v", "--codex-home", "/c", "--question", "Why?"],
     "clarify|--voice|v|--codex-home|/c|--project-name||--project-path||", 0),
])
def test_speech_commands(tmp_path, program, words, sent, answer):
    """Pass settings with their answer, and speech without output, to the engine.

    Parameters: tmp_path - isolated home; program - entry point; words - command; sent - engine arguments; answer - exit status.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program} words={words} sent={sent} answer={answer}")
    assert run(tmp_path, *words, program=program).returncode == 0
    engine = tmp_path / ".local/bin/agent-tts"
    engine.parent.mkdir(parents=True)
    engine.write_text(ENGINE)
    engine.chmod(0o755)
    done = run(tmp_path, *words, program=program)
    assert (done.returncode, done.stdout) == (answer, "answer\n" if answer else "")
    assert (tmp_path / "engine").read_text() == sent
    print(None)


def test_other_lines_reach_python(tmp_path):
    """Leave help and wrong arguments to the Python program.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    shown = run(tmp_path, "queue", "cancel", "-h")
    assert shown.returncode == 0 and "usage:" in shown.stdout
    wrong = run(tmp_path, "speed", "1", "2")
    assert wrong.returncode == 2 and "unrecognized arguments" in wrong.stderr
    print(None)


@pytest.mark.parametrize("program", ["native", "python"])
def test_settings_commands(tmp_path, program):
    """Read, change and clear settings, and keep the other settings and a damaged file.

    Parameters: tmp_path - isolated home; program - entry point.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program}")
    path = tmp_path / "settings.json"
    path.write_text('{"other": 1}')
    for words, status, answer in (
        (["afk-time"], 0, "AFK timeout: 300 seconds"),
        (["at", "45"], 0, "AFK timeout: 45 seconds"),
        (["afk-time", "--muted"], 0, "AFK timeout while muted: 45 seconds"),
        (["afk-time", "--muted", "90"], 0, "AFK timeout while muted: 90 seconds"),
        (["afk-time", "-5"], 2, ""),
        (["afk-time", "--clear"], 0, "AFK timeout: 300 seconds"),
        (["cx-weekly-floor", "12.5"], 0, "Codex weekly floor: 12.5% remaining"),
        (["cx-weekly-floor", "101"], 2, ""),
        (["goal-default"], 0, "goal default: on"),
        (["gd", "toggle"], 0, "goal default: off"),
        (["goal-default", "status"], 0, "goal default: off"),
    ):
        done = run(tmp_path, *words, program=program)
        assert (done.returncode, done.stdout.strip()) == (status, answer), words
    assert json.loads(path.read_text()) == {
        "other": 1, "afk_muted_timeout_seconds": 90, "codex_weekly_floor_percent": 12.5, "goal_default": False,
    }
    path.write_text("{damaged")
    assert run(tmp_path, "goal-default", "off", program=program).returncode == 1
    assert path.read_text() == "{damaged"
    print(None)


def test_lmstudio_log_stores_model_statistics(tmp_path):
    """Merge the statistics of a prediction and ignore other log lines.

    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    save(tmp_path, lmstudio={"m": {"old": 1}})
    data = {"type": "llm.prediction.output", "modelIdentifier": "m", "stats": {"tokensPerSecond": 2.5}}
    env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "ACC_TRACKER_STATE_DIR": str(tmp_path)}
    for line, status in ((json.dumps({"data": data}), 0), ('{"data": {"type": "other"}}', 0), ("", 0), ("{", 1)):
        done = subprocess.run([str(tool_path("acc-tracker")), "lmstudio-log"], input=line, env=env, text=True, timeout=60)
        assert done.returncode == status, line
    model = load(tmp_path)["lmstudio"]["m"]
    assert model.pop("updated_at")
    assert model == {"old": 1, "tokensPerSecond": 2.5, "modelIdentifier": "m"}
    installer = (ROOT / "lib/codex_agent_tracker.sh").read_text()
    runner = installer.split('tee "$lmstudio_log_runner"', 1)[1].split("\nEOF\n", 1)[0]
    assert 'tracker="${bin_dir}/acc-tracker"' in runner
    print(None)


@pytest.mark.parametrize("program", ["native", "python"])
@pytest.mark.parametrize("words", [["voice", "--text", "x"], ["clarify"], ["silent", "status"]])
def test_speech_engine_receives_the_state_folders(tmp_path, program, words):
    """Give the engine the default ACC folder and keep an explicit engine folder.

    Parameters: tmp_path - isolated home; program - entry point; words - speech command.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program} words={words}")
    engine = tmp_path / ".local/bin/agent-tts"
    engine.parent.mkdir(parents=True)
    engine.write_text('#!/bin/bash\nprintf "%s|%s" "$ACC_TRACKER_STATE_DIR" "$ATTS_STATE_DIR" > "$HOME/folders"\n')
    engine.chmod(0o755)
    command = [str(tool_path("acc-tracker"))] if program == "native" else [sys.executable, str(ROOT / "scripts/codex-agent-tracker")]
    options = ["--voice", "v", "--codex-home", "/c"]
    env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], "ATTS_STATE_DIR": "/custom"}
    done = subprocess.run([*command, *words, *options], env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "folders").read_text() == f"{tmp_path}/.local/state/codex-agent-tracker|/custom"
    print(None)


@pytest.mark.parametrize("program", ["standalone", "python"])
def test_lmstudio_status(tmp_path, program):
    """Refresh model counters and retain the last good sample on a failed scan.
    Parameters: tmp_path - isolated tracker root; program - public entrypoint.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program}")
    lms = tmp_path / ".lmstudio/bin/lms"
    lms.parent.mkdir(parents=True)
    lms.write_text("#!/bin/sh\nexit 1\n")
    lms.chmod(0o755)
    empty = run(tmp_path, "lmstudio-status", program=program)
    assert empty.returncode == 0 and "No LM Studio stats observed yet." in empty.stdout
    save(tmp_path, lmstudio={"m": {"tokensPerSecond": 2.5, "predictedTokensCount": 1234}})
    lms.write_text("""#!/bin/sh
[ "$*" = "ps --json" ] || exit 1
echo '[{"identifier":"m","queued":3,"status":"loaded"},{"modelKey":"a","promptTokensCount":9}]'
""")
    shown = run(tmp_path, "lmstudio-status", program=program)
    expected = "a: n/a\nm: 2.5 tok/s, out 1,234, loaded, q 3\n"
    assert shown.returncode == 0 and shown.stdout.endswith(expected), shown
    before = load(tmp_path)["lmstudio"]
    assert before["m"]["updated_at"] and before["m"]["queued"] == 3
    lms.write_text("#!/bin/sh\necho '{'\n")
    assert run(tmp_path, "lmstudio-status", program=program).stdout.endswith(expected)
    assert run(tmp_path, "lmstudio-status", "extra", program=program).returncode != 0
    assert load(tmp_path)["lmstudio"] == before
    print(None)


@pytest.mark.parametrize("program", ["standalone", "python"])
def test_latest_session_id(tmp_path, program):
    """Select the newest matching rollout across provider homes.
    Parameters: tmp_path - isolated tracker root; program - public tracker entrypoint.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program}")
    root = tmp_path / ".codex-qwen" / "sessions" / "2026"
    root.mkdir(parents=True)
    for index, project in enumerate(("wanted", "other", "malformed"), 1):
        path = root / f"{index}.jsonl"
        payload = {"id": f"session-{index}", "cwd": str(tmp_path / project)}
        path.write_text("{" if index == 3 else json.dumps({"type": "session_meta", "payload": payload}))
        os.utime(path, (index, index))
    cases = [
        ([], 0, "session-2"),
        (["--cwd", str(tmp_path / "wanted")], 0, "session-1"),
        (["--kind=api"], 1, ""),
        (["--kind", "codex", "--codex-home=~/.codex-qwen"], 0, "session-2"),
        (["--kind", "bad"], 2, ""),
        (["--cwd"], 2, ""),
    ]
    for options, status, expected in cases:
        result = run(tmp_path, "latest-session-id", *options, program=program)
        assert result.returncode == status, (options, result.stderr)
        if expected:
            assert result.stdout.rstrip().endswith(expected), (options, result.stdout)
        else:
            assert "session-" not in result.stdout, options
    print(None)


@pytest.mark.parametrize("program", ["standalone", "python"])
def test_status_refresh(tmp_path, program):
    """Report active sessions and retire stale rows without triggering shutdown.
    Parameters: tmp_path - isolated tracker root; program - public tracker entrypoint.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program}")
    active = {"pid": os.getpid(), "kind": "vibe", "active_turn": True, "project_name": "Visible"}
    stale = {"pid": 2147483647, "label": "Gone"}
    queued = {"status": "queued", "owner_pid": 2147483647, "id": "stale-item"}
    save(tmp_path, agents={"live": active, "gone": stale}, qwen_queue=[queued],
         shutdown_requested=True, pending_qwen_interrupts={"old": {}})
    result = run(tmp_path, "status", program=program)
    assert result.returncode == 0, result.stderr
    assert "Removed stale sessions: Gone" in result.stdout
    assert "Removed stale queue item(s): stale-item" in result.stdout
    assert "1 tracked session(s) running:" in result.stdout
    assert "Visible (Mistral Vibe, pid " in result.stdout
    assert "Shutdown is armed" in result.stdout
    state = load(tmp_path)
    assert state["agents"]["live"] == active and "gone" not in state["agents"]
    assert state["qwen_queue"][0]["status"] == "cancelled"
    assert state["pending_qwen_interrupts"] == {} and state["shutdown_requested"]
    save(tmp_path)
    empty = run(tmp_path, "status", program=program)
    assert empty.returncode == 0 and "No tracked sessions running." in empty.stdout
    print(None)


@pytest.mark.parametrize("program", ["standalone", "python"])
def test_pending_interrupt_cleanup(tmp_path, program):
    """Reject malformed delays and clear legacy requests without touching live agents.
    Parameters: tmp_path - isolated tracker root; program - public tracker entrypoint.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program}")
    command = "process-pending-qwen-interrupts"
    agents = {"live": {"pid": os.getpid(), "active_turn": True}}
    save(tmp_path, agents=agents, pending_qwen_interrupts={"old": {}})
    initial = load(tmp_path)
    assert run(tmp_path, command, "--delay=bad", program=program).returncode == 2
    assert load(tmp_path) == initial
    assert run(tmp_path, command, "--delay", "0.001", program=program).returncode == 0
    state = load(tmp_path)
    assert state["pending_qwen_interrupts"] == {} and state["agents"] == agents
    assert run(tmp_path, command, program=program).returncode == 0
    print(None)


@pytest.mark.parametrize("program", ["standalone", "python"])
def test_codex_select(tmp_path, program):
    """Switch the persisted Codex login without launching or accepting extra words.
    Parameters: tmp_path - isolated tracker root; program - public tracker entrypoint.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program}")
    registry = tmp_path / "codex-instances.json"
    rows = [
        {"id": 1, "home": str(tmp_path / ".codex"), "label": "", "builtin": True},
        {"id": 2, "home": str(tmp_path / ".codex-account-2"), "label": "Second"},
    ]
    registry.write_text(json.dumps({"version": 1, "selected": 1, "instances": rows}))
    selected = run(tmp_path, "codex-select", "2", program=program)
    assert selected.returncode == 0, selected.stderr
    assert f"selected Codex instance 2 home={rows[1]['home']} label=Second" in selected.stdout
    assert json.loads(registry.read_text())["selected"] == 2
    for words in (("2", "-h", "fix"), ("bad",), ("9",)):
        before = registry.read_text()
        rejected = run(tmp_path, "codex-select", *words, program=program)
        assert rejected.returncode == 2, (words, rejected.stderr)
        assert registry.read_text() == before, words
        if words == ("9",):
            assert "unknown Codex instance 9" in rejected.stderr
    assert run(tmp_path, "codex-select", "1", program=program).returncode == 0
    assert json.loads(registry.read_text())["selected"] == 1
    print(None)


@pytest.mark.parametrize("program", ["standalone", "python"])
def test_window_wait(tmp_path, program):
    """Describe selected windows and poll until every identity is recorded done.
    Parameters: tmp_path - isolated tracker root; program - public tracker entrypoint.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program}")
    windows = [
        {"instance_id": "id-2", "display_id": 2, "desktop": 0, "x": 1, "y": 2},
        {"instance_id": "id-4", "display_id": 4, "desktop": 7},
    ]
    (tmp_path / "cli_window_ids.json").write_text(json.dumps({"windows": windows}))
    env_file = tmp_path / ".config/codex-agent-tracker/env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text("export ACC_CLI_WINDOW_DONE=''\n")
    refused = run(tmp_path, "w", "9", program=program)
    assert refused.returncode == 1
    assert "no instances detected that are in progress" in refused.stdout
    assert run(tmp_path, "w", "2", "extra", program=program).returncode == 2
    native = str(tool_path("acc-tracker"))
    command = [native] if program != "python" else [sys.executable, str(ROOT / "scripts/codex-agent-tracker")]
    env = {"HOME": str(tmp_path), "PATH": os.defpath, "ACC_TRACKER_STATE_DIR": str(tmp_path),
           "ACC_LOG_DIR": str(tmp_path / "log"), "LANG": "C.UTF-8", "PYTHONUNBUFFERED": "1"}
    if program == "standalone":
        env["ACC_TRACKER_NATIVE_ONLY"] = "1"
    waiting = subprocess.Popen([*command, "w", "2,4"], env=env, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True)
    try:
        lines = []
        for _ in range(4):
            line = waiting.stdout.readline()
            if not line:
                break
            if "instance=id-" in line:
                lines.append(line)
            if len(lines) == 2:
                break
        assert len(lines) == 2, lines
        first, second = lines
        assert "id=2 instance=id-2" in first, first
        assert "id=4 instance=id-4" in second, second
        assert waiting.poll() is None
        env_file.write_text("export ACC_CLI_WINDOW_DONE='id-2,id-4'\n")
        remainder, _ = waiting.communicate(timeout=10)
    finally:
        if waiting.poll() is None:
            waiting.kill()
            waiting.communicate()
    assert waiting.returncode == 0
    assert "id=2 instance=id-2" in first + remainder
    print(None)
