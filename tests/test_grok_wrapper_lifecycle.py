"""Execute generated Grok launchers with isolated native hooks and no audio."""

import importlib.util
import json
import os
import subprocess
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# The native CLI stand-in runs real tracker hook commands against isolated state.
# It also executes a nested wrapper to check that ownership cannot leak to it.
NATIVE_PROBE = r'''#!/usr/bin/env python3
import importlib.util
import json
import os
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

keys = ("CODEX_AGENT_RUN_ID", "CODEX_AGENT_SKIP_TRACKER", "ATTS_SUPPRESS_ANNOUNCEMENTS",
        "ATTS_LIFECYCLE_TRACKED", "ACC_GROK_WRAPPER_RUN_ID")
report = {key: os.environ.get(key, "") for key in keys}
report["argv"] = sys.argv[1:]
if "nested-probe" in sys.argv:
    Path(os.environ["ACC_TEST_CHILD_REPORT"]).write_text(json.dumps(report))
    sys.exit(0)
sys.path.insert(0, str(Path(os.environ["ACC_TEST_TRACKER"]).parent))
loader = SourceFileLoader("native_hook_tracker", os.environ["ACC_TEST_TRACKER"])
spec = importlib.util.spec_from_loader(loader.name, loader)
tracker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tracker)
speech = []
tracker.spawn_agent_tts = lambda args, **kwargs: speech.append({"args": args, **kwargs})
report["registered_tokens"] = list(tracker.load_state().get("agents", {}))
if os.environ.get("ATTS_SUPPRESS_ANNOUNCEMENTS") != "1":
    token = os.environ["CODEX_AGENT_RUN_ID"]
    for turn in ("first", "second"):
        tracker.cmd_turn_start(tracker.parse_args(["turn-start", "--token", token,
            "--turn-id", turn, "--prompt", "Optimize project list loading"]))
        subprocess.run([os.environ["ACC_TEST_WRAPPER"], "nested-probe"], check=True)
        tracker.cmd_turn_complete(tracker.parse_args(["turn-complete", "--token", token,
            "--turn-id", "old-turn"]))
        report[turn + "_stale_active"] = tracker.load_state()["agents"][token]["active_turn"]
        tracker.cmd_turn_complete(tracker.parse_args(["turn-complete", "--token", token,
            "--turn-id", turn]))
        tracker.cmd_turn_complete(tracker.parse_args(["turn-complete", "--token", token,
            "--turn-id", turn]))
report["speech"] = speech
Path(os.environ["ACC_TEST_REPORT"]).write_text(json.dumps(report))
'''


@pytest.fixture
def grok_launcher(tmp_path, monkeypatch):
    """Generate the production wrapper around an isolated native CLI stand-in.

    Parameters: tmp_path - temporary home; monkeypatch - isolated launch environment.
    Returns: temporary home containing the generated launcher and native probe.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    home = tmp_path / "home"
    native = home / ".grok/bin/grok"
    native.parent.mkdir(parents=True)
    native.write_text(NATIVE_PROBE)
    native.chmod(0o755)
    monkeypatch.setenv("HOME", str(home))
    for key in ("CODEX_AGENT_RUN_ID", "CODEX_AGENT_SKIP_TRACKER", "ATTS_SUPPRESS_ANNOUNCEMENTS",
                "ATTS_LIFECYCLE_TRACKED", "ACC_GROK_WRAPPER_RUN_ID",
                "AGENT_COMMAND_CENTER_SESSION_RUN", "AGENT_COMMAND_CENTER_RAW_LAUNCH"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("AGENT_COMMAND_CENTER_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("ACC_TEST_TRACKER", str(ROOT / "scripts/codex-agent-tracker"))
    monkeypatch.setenv("ACC_TEST_REPORT", str(home / "report.json"))
    monkeypatch.setenv("ACC_TEST_CHILD_REPORT", str(home / "child.json"))
    monkeypatch.setenv("ACC_TEST_WRAPPER", str(home / ".local/bin/grok"))
    # Use the real atomic installer with a sudo-free target executor.
    script = r'''
# Execute installation commands as the fixture user.
# Parameters: positional arguments - command and its arguments.
# Returns: command exit status.
run_as_target() { "$@"; }
source "$ACC_TEST_ROOT/lib/generated_launcher.sh"
source "$ACC_TEST_ROOT/lib/grok_wrapper.sh"
install_tracking_grok_wrapper
'''
    subprocess.run(["bash", "-c", script], check=True, capture_output=True,
                   env={**os.environ, "TARGET_HOME": str(home), "ACC_TEST_ROOT": str(ROOT)})
    print(home)
    return home


@pytest.mark.parametrize("launch_mode", ["session", "direct"])
def test_acc_grok_hooks_keep_registered_token_and_speak_each_turn(grok_launcher, launch_mode, monkeypatch):
    """Keep ACC's token through Grok and speak one aggregate for each last-agent turn.

    Parameters: grok_launcher - generated launcher fixture; launch_mode - tmux or
        direct ACC child; monkeypatch - isolated environment and dependency controls.
    Returns: None.
    """
    print(f"grok_launcher={grok_launcher} launch_mode={launch_mode} monkeypatch={monkeypatch}")
    loader = SourceFileLoader("grok_lifecycle_tracker", str(ROOT / "scripts/codex-agent-tracker"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    tracker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tracker)
    monkeypatch.setattr(tracker, "sessions_enabled", lambda: False)
    monkeypatch.setattr(tracker, "require_git_project_root", lambda path: None)
    monkeypatch.chdir(grok_launcher)
    if launch_mode == "session":
        monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSION_RUN", "1")
    env = {"CODEX__TTS_VOICE": "af_kore", "CODEX_HOME": str(grok_launcher / ".grok"),
           "CODEX_AGENT_LABEL": "Phrase automation instance 1", "CODEX_AGENT_DISPLAY": "Grok Agent",
           "CODEX_AGENT_PROJECT_NAME": "Phrase automation", "CODEX_AGENT_PROJECT_PATH": str(grok_launcher),
           "CODEX_AGENT_FEATURE_KEY": "optimize-menu", "CODEX_AGENT_MODEL_NAME": "Grok 4 point 7",
           "CODEX_AGENT_COMPLETION_MESSAGE": "Optimize project list loading done"}
    with pytest.raises(SystemExit) as exit_info:
        tracker.exec_agent_command("grok", str(grok_launcher), env,
            [str(grok_launcher / ".local/bin/grok"), "Optimize project list loading"])
    assert exit_info.value.code == 0
    report = json.loads((grok_launcher / "report.json").read_text())
    assert report["CODEX_AGENT_RUN_ID"] in report["registered_tokens"]
    assert report["CODEX_AGENT_SKIP_TRACKER"] == ""
    assert report["ATTS_SUPPRESS_ANNOUNCEMENTS"] == ""
    assert report["ACC_GROK_WRAPPER_RUN_ID"] == ""
    assert report["first_stale_active"] is True
    assert report["second_stale_active"] is True
    events = [entry["args"][entry["args"].index("--event") + 1] for entry in report["speech"]]
    assert events == ["start", "finish", "start", "finish"]
    for entry in report["speech"]:
        args = entry["args"]
        assert args[args.index("--voice") + 1] == "af_kore"
        assert args[args.index("--label") + 1] == "grok"
        assert args[args.index("--project-name") + 1] == "Phrase automation"
        assert entry["terminal_pid"] > 0
        if args[args.index("--event") + 1] == "finish":
            assert (
                args[args.index("--completion-message") + 1]
                == "All agents finished with Optimize project list loading done."
            )
    child = json.loads((grok_launcher / "child.json").read_text())
    assert child["CODEX_AGENT_SKIP_TRACKER"] == "1"
    assert child["ATTS_SUPPRESS_ANNOUNCEMENTS"] == "1"
    assert child["CODEX_AGENT_RUN_ID"] != report["CODEX_AGENT_RUN_ID"]
    print(None)


@pytest.mark.parametrize("mode", ["nested", "mismatched", "version", "standalone"])
def test_grok_wrapper_preserves_other_lifecycle_boundaries(grok_launcher, mode, monkeypatch):
    """Suppress child/probe launches and keep a standalone fallback tracked.

    Parameters: grok_launcher - generated launcher fixture; mode - launch boundary;
        monkeypatch - isolated environment controls.
    Returns: None.
    """
    print(f"grok_launcher={grok_launcher} mode={mode} monkeypatch={monkeypatch}")
    env = dict(os.environ)
    args = [str(grok_launcher / ".local/bin/grok"), "nested-probe"]
    if mode in {"nested", "mismatched"}:
        env.update(CODEX_AGENT_RUN_ID="parent-token", AGENT_COMMAND_CENTER_SESSION_RUN="1")
        if mode == "mismatched":
            env["ACC_GROK_WRAPPER_RUN_ID"] = "other-token"
    elif mode == "version":
        args.append("--version")
    # A fallback tracker stub captures registration/exit without real effects.
    stub = grok_launcher / ".local/bin/codex-agent-tracker"
    stub.write_text('#!/bin/sh\nprintf "%s\\n" "$1" >> "$HOME/calls"\n')
    stub.chmod(0o755)
    subprocess.run(args, check=True, env=env, capture_output=True)
    child = json.loads((grok_launcher / "child.json").read_text())
    assert child["ACC_GROK_WRAPPER_RUN_ID"] == ""
    if mode == "standalone":
        assert child["ATTS_SUPPRESS_ANNOUNCEMENTS"] == ""
        assert (grok_launcher / "calls").read_text().splitlines() == ["start", "finish"]
    else:
        assert child["ATTS_SUPPRESS_ANNOUNCEMENTS"] == "1"
        assert not (grok_launcher / "calls").exists()
    print(None)
