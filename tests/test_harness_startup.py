"""Measure public ACC launches with isolated tmux and offline dummy providers."""

import hashlib
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import time

import pytest


ENTRYPOINT = Path(__file__).resolve().parents[1] / "scripts/agent-command-center"
PROMPT = "check startup"
TITLE_DELAY = 2.0
LOW = ("-c", 'model_reasoning_effort="low"')


def check_native_selection(harness, args, selectors, vibe_model, vibe_effort, opencode_config):
    """Check the model and effort delivered to the dummy native provider.

    Parameters: harness - public command; args - dummy argv; selectors - expected argv pairs;
        vibe_model - Vibe model; vibe_effort - Vibe effort; opencode_config - OpenCode startup JSON.
    Returns: None.
    """
    print(f"harness={harness} args={object.__repr__(args)} selectors={selectors} "
          f"vibe_model={vibe_model} vibe_effort={vibe_effort} opencode_config=<redacted>")
    for option, value in zip(selectors[::2], selectors[1::2]):
        assert (option, value) in tuple(zip(args, args[1:])), args
    if harness == "va":
        assert (vibe_model, vibe_effort) == ("zai-glm-5-3-flash", "low")
    if harness == "oca":
        assert json.loads(opencode_config)["model"] == "dummy/model#high"
        assert args == ["--standalone", "--auto", "--prompt", PROMPT]
    print(None)


@pytest.mark.parametrize(("harness", "executable", "flags", "selectors"), [
    ("ca", "codex", ("-l", "--model", "gpt-6-luna"), ("-m", "gpt-6-luna", *LOW)),
    ("qa", "qwen-local", ("-l", "--model", "qwen-dummy"), ("-m", "qwen-dummy", *LOW)),
    ("oa", "openrouter", ("-l", "--model", "router/dummy"), ("-m", "router/dummy", *LOW)),
    ("na", "nvidia", ("-l", "--model", "nvidia/dummy"), ("-m", "nvidia/dummy", *LOW)),
    ("cca", "claude", ("-sonnet",), ("--model", "claude-sonnet-5-6", "--effort", "medium")),
    ("cca", "claude", (), ("--model", "claude-opus-5-6", "--effort", "medium")),
    ("cca", "claude", ("-l", "--model", "claude-haiku-4-5-20251001"),
     ("--model", "claude-haiku-4-5-20251001", "--effort", "low")),
    ("cla", "cline", ("-l", "--model", "cline-dummy"),
     ("--model", "cline-dummy", "--thinking", "low")),
    ("ga", "grok", ("-l", "--model", "grok-4.6"), ("-m", "grok-4.6", "--reasoning-effort", "low")),
    ("oca", "opencode", ("-h", "--model", "dummy/model"), ()),
    ("va", "vibe-acc", ("-53f", "-l"), ()),
    ("aa", "antigravity-acc", ("neonh",), ("--model", "gemini-4-neon-high")),
    ("ag", "antigravity-acc", ("-h",), ("--model", "gemini-4-neon-high")),
    ("aa", "antigravity-acc", ("--model", "dummy-agy", "--effort", "low"),
     ("--model", "dummy-agy", "--effort", "low", "-i", PROMPT)),
    ("ag", "antigravity-acc", (), ("--model", "gemini-4-neon-medium", "-i", PROMPT)),
])
def test_wrapped_harness_starts_during_title_lookup(tmp_path, harness, executable, flags, selectors):
    """Start the dummy pane before its slow title lookup finishes.

    Parameters: tmp_path - isolated home and Git project; harness - public
        shorthand; executable - dummy native binary; flags - frontend options;
        selectors - expected consecutive native option/value pairs.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} harness={harness} executable={executable} flags={flags} selectors={selectors}")
    tmux_path = shutil.which("tmux")
    if tmux_path is None:
        pytest.skip("tmux required for the wrapped startup check")
    home = tmp_path / "home"
    bin_dir = home / ".local/bin"
    bin_dir.mkdir(parents=True)
    state_path = tmp_path / "state"
    project = tmp_path / "project"
    project.mkdir()
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    socket_path = tmp_path / "tmux.sock"
    tmux = [tmux_path, "-S", str(socket_path), "-f", "/dev/null"]
    ready = tmp_path / "ready.json"
    title_done = tmp_path / "title-done"
    title_calls = tmp_path / "title-calls"
    scripts = {
        "tmux": f"#!/bin/sh\nexec {shlex.join(tmux)} \"$@\"\n",
        "kitty": "#!/bin/sh\n[ \"$1\" = @ ] && exit 1\nexec /bin/sleep 1.5\n",
        "kitty-terminal-description": (
            "#!/bin/sh\n"
            f"echo title >> {shlex.quote(str(title_calls))}\n"
            f"sleep {TITLE_DELAY}\n"
            f"touch {shlex.quote(str(title_done))}\n"
            """printf '%s\\n' '{"status":"ok","label":"Check startup"}'\n"""
        ),
        executable: (
            "#!/usr/bin/python3\nimport json, os, sys, time\nfrom pathlib import Path\n"
            "if sys.argv[1:3] == ['history', '--json']:\n"
            "    print('[]')\n"
            "    sys.exit(0)\n"
            f"ready = Path({str(ready)!r})\n"
            "data = [time.monotonic(), sys.argv[1:], os.environ.get('ACC_WORKFLOW_FILE'), "
            "os.environ.get('VIBE_ACTIVE_MODEL'), os.environ.get('VIBE_MODELS__zai-glm-5-3-flash__THINKING'), "
            "os.environ.get('OPENCODE_CONFIG_CONTENT'), "
            f"Path({str(title_done)!r}).exists()]\n"
            "temp = ready.with_suffix('.tmp')\n"
            "temp.write_text(json.dumps(data))\n"
            "temp.replace(ready)\n"
        ),
    }
    for name, script in scripts.items():
        path = bin_dir / name
        path.write_text(script)
        path.chmod(0o755)
    environment = {
        "HOME": str(home),
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "TERM": "xterm",
        "DISPLAY": "",
        "XDG_RUNTIME_DIR": str(tmp_path / "xdg-runtime"),
        "ACC_TRACKER_STATE_DIR": str(state_path),
        "ACC_SESSIONS": "1",
        "OPENCODE_VARIANT": "default",
        "OPENROUTER_API_KEY": "offline-title-stub",
        "ATTS_NO_AUDIO": "1",
        "ATTS_SUPPRESS_ANNOUNCEMENTS": "1",
        "ACC_USE_EXTERNAL_KITTY_DESCRIPTION": "1",
        "PROGRAMMING_PROMPTS_DIR": str(tmp_path / "skills"),
    }
    goal_flags = () if harness == "cla" else ("-ng",)
    argv = [str(ENTRYPOINT), harness, *flags, *goal_flags, PROMPT]
    try:
        # Keep a server alive with the isolated environment and empty tmux config.
        subprocess.run([*tmux, "new-session", "-d", "-s", "test-server", "/bin/sleep 25"],
                       env=environment, check=True)
        started = time.monotonic()
        result = subprocess.run(argv, cwd=project, env=environment, text=True, capture_output=True, timeout=16)
        assert result.returncode == 0, result.stderr[-4000:]
        deadline = time.monotonic() + 8
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert ready.exists(), result.stderr[-4000:]
        reached, args, workflow, vibe_model, vibe_effort, opencode_config, summary_finished = json.loads(ready.read_text())
        elapsed = reached - started
        print(f"{harness} reached dummy runtime in {elapsed:.3f}s")
        assert args[-1].strip() == PROMPT, args
        check_native_selection(harness, args, selectors, vibe_model, vibe_effort, opencode_config)
        registry = json.loads((state_path / "sessions/registry.json").read_text())
        entry, = registry["sessions"].values()
        assert workflow and Path(workflow).stem == entry["id"]
        assert not Path(workflow).exists()
        feature_key = entry["launch_env"]["ACC_FEATURE_KEY"]
        if harness == "ca":
            # Simulate the native prompt hook requesting the same label while
            # the launch worker is still running.
            hook = [str(ENTRYPOINT), "title", f"--prompt={PROMPT}",
                    "--project-path", str(project), "--feature-key", feature_key]
            subprocess.run(hook, env=environment, cwd=project, check=True, capture_output=True, timeout=8)
        key = hashlib.sha256(f"{project}\0{feature_key}".encode()).hexdigest()
        label = state_path / "feature-label" / f"{key}.txt"
        while not label.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert label.read_text().strip() == "Check startup"
        assert title_calls.read_text().splitlines() == ["title"]
        assert not summary_finished, f"{harness} waited {elapsed:.3f}s before running"
    finally:
        subprocess.run([*tmux, "kill-server"], capture_output=True, check=False)
    print(None)
