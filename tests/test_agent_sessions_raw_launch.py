"""test_agent_sessions checks: raw_launch scenarios (split from tests/test_agent_sessions.py)."""

from __future__ import annotations
import argparse
import importlib.util
import json
import os
import pty
import subprocess
import sys
import threading
import time
from contextlib import nullcontext
from importlib.machinery import SourceFileLoader
from pathlib import Path
from uuid import UUID
import pytest
import tracker_sessions
from acc_workspace_placement import ProjectPlacement

from test_agent_sessions_common import (
    ROOT,
    SCRATCH,
    TRACKER_PATH,
    _Stderr,
    _TerminalProcess,
    _raw_launch_outcome,
    _stub_inplace_placement,
    _stub_spawn_placement,
    load_tracker_module,
)


@pytest.mark.parametrize(
    "kind",
    ["codex", "qwen", "api", "claude", "cline", "grok", "openrouter", "nvidia", "opencode"],
)
def test_raw_launch_routes_a_native_wrapper_through_tmux(monkeypatch, tmp_path, kind):
    """Raw provider commands use the same tmux path as ACC front-ends."""
    tracker = load_tracker_module()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS", "1")
    monkeypatch.setattr(tracker, "resolve_project_root", lambda _path=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda _path: "repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *_args: 1)
    captured: dict[str, object] = {}

    def fake_exec(kind, project_path, env, command):
        captured.update(kind=kind, project_path=project_path, env=env, command=command)
        raise SystemExit(0)

    monkeypatch.setattr(tracker, "exec_agent_command", fake_exec)

    with pytest.raises(SystemExit) as exc:
        tracker.cmd_raw_launch(
            argparse.Namespace(
                kind=kind,
                command=["--", f"/home/test/.local/bin/{kind}", "--model", "selected"],
            )
        )

    assert exc.value.code == 0
    assert captured["kind"] == kind
    assert captured["project_path"] == "/repo"
    assert captured["command"] == [f"/home/test/.local/bin/{kind}", "--model", "selected"]
    env = captured["env"]
    assert isinstance(env, dict)
    assert env["AGENT_COMMAND_CENTER_RAW_LAUNCH"] == "1"
    assert env["CODEX_AGENT_PROJECT_PATH"] == "/repo"


@pytest.mark.parametrize("prompt_args", [("fix", "the", "bug"), ()])
def test_raw_codex_default_launch_uses_luna_for_selected_account(
    monkeypatch, tmp_path, prompt_args
):
    """Use the default Codex model and dotted label on a raw launch.

    Parameters: monkeypatch - substitute the launch environment; tmp_path - isolated tracker state;
        prompt_args - prompt words passed to Codex.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} prompt_args={prompt_args}")
    tracker = load_tracker_module()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(tracker, "resolve_project_root", lambda _path=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda _path: "repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *_args: 1)
    monkeypatch.setattr(tracker, "locked_state", lambda: nullcontext({"agents": {}}))
    monkeypatch.setattr(
        tracker,
        "agent_metadata_env",
        lambda *_args: {tracker.ACC_CODEX_INSTANCE_ENV: "3"},
    )
    monkeypatch.setattr(
        tracker,
        "timer_for_kind",
        lambda *_args, **_kwargs: pytest.fail(
            "the pinned default model does not depend on rate-limit state"
        ),
    )
    captured = {}
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, path, env, command: captured.update(
            kind=kind, path=path, env=env, command=command
        ),
    )

    result = tracker.cmd_raw_launch(
        argparse.Namespace(
            kind="codex",
            command=["--", "/home/test/.local/bin/codex", *prompt_args],
        )
    )

    assert result == 127
    assert captured["command"] == [
        "/home/test/.local/bin/codex",
        "-m",
        tracker.CODEX_DEFAULT_MODEL,
        *prompt_args,
    ]
    assert captured["env"]["CODEX_AGENT_MODEL_NAME"] == "GPT 6.3 Astra"
    assert captured["env"][tracker.ACC_CODEX_INSTANCE_ENV] == "3"
    print(None)


def test_raw_codex_explicit_model_skips_rate_limit_fallback(monkeypatch, tmp_path):
    """A raw Codex model selection remains byte-for-byte intact."""
    tracker = load_tracker_module()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(tracker, "resolve_project_root", lambda _path=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda _path: "repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *_args: 1)
    monkeypatch.setattr(tracker, "locked_state", lambda: nullcontext({"agents": {}}))
    monkeypatch.setattr(
        tracker,
        "agent_metadata_env",
        lambda *_args: {tracker.ACC_CODEX_INSTANCE_ENV: "3"},
    )
    monkeypatch.setattr(
        tracker,
        "timer_for_kind",
        lambda *_args, **_kwargs: pytest.fail("explicit model must skip fallback lookup"),
    )
    captured = {}
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, path, env, command: captured.update(command=command),
    )

    command = ["/home/test/.local/bin/codex", "--model", "gpt-6-astra", "fix", "the", "bug"]
    result = tracker.cmd_raw_launch(
        argparse.Namespace(kind="codex", command=["--", *command])
    )

    assert result == 127
    assert captured["command"] == command


@pytest.mark.parametrize("flag", ["--help", "-h", "--version", "-V"])
def test_raw_launch_executes_informational_probes_without_lifecycle(monkeypatch, flag):
    """Help/version probes never become tracked agent sessions or TTS events."""
    tracker = load_tracker_module()
    captured: dict[str, object] = {}

    monkeypatch.setattr(
        tracker,
        "resolve_project_root",
        lambda *_args: (_ for _ in ()).throw(AssertionError("probe resolved a project")),
    )
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda *_args: (_ for _ in ()).throw(AssertionError("probe entered agent lifecycle")),
    )

    def fake_execvpe(executable, command, env):
        captured.update(executable=executable, command=command, env=env)
        raise SystemExit(0)

    monkeypatch.setattr(tracker.os, "execvpe", fake_execvpe)

    with pytest.raises(SystemExit) as exc:
        tracker.cmd_raw_launch(
            argparse.Namespace(
                kind="codex",
                command=["--", "/home/test/.local/bin/codex", flag],
            )
        )

    assert exc.value.code == 0
    assert captured["executable"] == "/home/test/.local/bin/codex"
    assert captured["command"] == ["/home/test/.local/bin/codex", flag]
    env = captured["env"]
    assert isinstance(env, dict)
    assert env["AGENT_COMMAND_CENTER_RAW_LAUNCH"] == "1"
    assert env["CODEX_AGENT_SKIP_TRACKER"] == "1"
    assert env["ATTS_SUPPRESS_ANNOUNCEMENTS"] == "1"


@pytest.mark.parametrize("kind", ["codex", "qwen", "openrouter", "nvidia", "api"])
@pytest.mark.parametrize(
    "argv",
    [
        ["plugin", "list", "--json"],
        ["plugin", "remove", "x@personal", "--json"],
        ["login"],
        ["login", "status"],
        ["logout"],
        ["mcp", "list"],
        ["exec", "summarize the repo"],
        ["e", "summarize"],
        ["review"],
        ["completion", "bash"],
        ["features", "list"],
        ["doctor"],
        ["apply"],
        ["app-server"],
        ["-c", 'model="gpt-6-luna"', "plugin", "list", "--json"],
        ["-m", "gpt-6-luna", "exec", "hi"],
        ["--config=model=x", "mcp", "list"],
        ["--yolo", "-C", "/repo", "login", "status"],
    ],
)
def test_raw_launch_runs_noninteractive_codex_subcommands_directly(monkeypatch, kind, argv):
    """Headless Codex subcommands never become tracked terminal sessions.

    The setup installer calls ``codex plugin list --json`` once per Codex
    home; wrapping each one opened a Kitty agent window per call.

    Parameters: monkeypatch - pytest patcher; kind - Codex-family kind;
        argv - native arguments after the executable.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} kind={kind} argv={argv}")
    outcome = _raw_launch_outcome(monkeypatch, kind, argv)
    assert outcome["route"] == "direct"
    assert outcome["command"] == [f"/home/test/.local/bin/{kind}", *argv]
    assert outcome["env"]["AGENT_COMMAND_CENTER_RAW_LAUNCH"] == "1"
    assert outcome["env"]["CODEX_AGENT_SKIP_TRACKER"] == "1"
    assert outcome["env"]["ATTS_SUPPRESS_ANNOUNCEMENTS"] == "1"
    print(None)


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["fix", "the", "bug"],
        ["plugin list"],
        ["--", "plugin", "list"],
        ["resume", "--last"],
        ["fork"],
        ["agents"],
        ["cloud"],
        ["-m", "gpt-6-luna", "resume"],
        ["--model", "gpt-6-luna", "explain", "login", "flow"],
    ],
)
def test_raw_launch_still_wraps_interactive_codex_sessions(monkeypatch, argv):
    """Prompts, resume, fork and other TUIs keep the tracked tmux launch.

    Parameters: monkeypatch - pytest patcher; argv - native arguments.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} argv={argv}")
    outcome = _raw_launch_outcome(monkeypatch, "codex", argv)
    assert outcome["route"] == "wrapped"
    assert outcome["command"][0] == "/home/test/.local/bin/codex"
    assert outcome["command"][-len(argv):] == argv if argv else True
    print(None)


@pytest.mark.parametrize("kind", ["claude", "grok", "cline", "opencode"])
def test_raw_launch_subcommand_bypass_is_codex_family_only(monkeypatch, kind):
    """Other runtimes keep their existing raw-launch routing.

    Parameters: monkeypatch - pytest patcher; kind - non-Codex agent kind.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} kind={kind}")
    outcome = _raw_launch_outcome(monkeypatch, kind, ["exec", "hello"])
    assert outcome["route"] == "wrapped"
    print(None)


def test_informational_probe_detection_stops_at_literal_argument_separator():
    """A prompt that literally contains ``--help`` remains a real agent turn."""
    tracker = load_tracker_module()

    assert tracker._is_informational_agent_command(["codex", "exec", "--help"])
    assert not tracker._is_informational_agent_command(
        ["codex", "exec", "--", "--help"]
    )


def test_direct_provider_wrappers_delegate_to_raw_launch():
    """Every ACC-owned direct provider wrapper uses the shared tmux dispatcher."""
    wrappers = {
        "lib/codex_wrapper.sh": "codex",
        "lib/qwen_codex.sh": "qwen",
        "lib/openrouter_codex.sh": "openrouter",
        "lib/nvidia_codex.sh": "nvidia",
        "lib/grok_wrapper.sh": "grok",
    }
    for relative_path, kind in wrappers.items():
        source = (ROOT / relative_path).read_text(encoding="utf-8")
        assert f"raw-launch --kind {kind}" in source
        assert "AGENT_COMMAND_CENTER_SESSION_RUN" in source
        assert "AGENT_COMMAND_CENTER_RAW_LAUNCH" in source
        assert "acc_informational_probe" in source
        assert "ATTS_SUPPRESS_ANNOUNCEMENTS" in source


def test_generated_wrappers_honor_untracked_informational_reentry():
    """Re-executed wrappers cannot recreate lifecycle events for a probe."""
    codex = (ROOT / "lib/codex_wrapper.sh").read_text(encoding="utf-8")
    qwen = (ROOT / "lib/qwen_codex.sh").read_text(encoding="utf-8")

    assert "tracking_active=0" in codex
    assert 'if [ "\\$tracking_active" = 1 ]' in codex
    qwen_start = qwen.split("start_agent_tracking() {", 1)[1].split("\n}", 1)[0]
    assert "CODEX_AGENT_SKIP_TRACKER" in qwen_start


def test_codex_probe_inside_agent_reenters_dispatcher_without_tracking(tmp_path):
    """An install probe inherited from a live agent cannot announce a fake turn."""
    home = tmp_path / "home"
    bin_dir = home / ".local/bin"
    raw_dir = home / ".local/share/linux_codex_claude_code_setup/npm/bin"
    bin_dir.mkdir(parents=True)
    raw_dir.mkdir(parents=True)
    dispatch_log = tmp_path / "dispatch.log"
    tracker_log = tmp_path / "tracker.log"
    raw_log = tmp_path / "raw.log"

    (raw_dir / "codex").write_text(
        "#!/usr/bin/env bash\n"
        f"printf '%s|%s|%s\\n' \"$CODEX_AGENT_SKIP_TRACKER\" \"$ATTS_SUPPRESS_ANNOUNCEMENTS\" \"$*\" > {raw_log}\n",
        encoding="utf-8",
    )
    (raw_dir / "codex").chmod(0o755)
    (bin_dir / "codex-agent-tracker").write_text(
        f"#!/usr/bin/env bash\nprintf '%s\\n' \"$*\" >> {tracker_log}\n",
        encoding="utf-8",
    )
    (bin_dir / "codex-agent-tracker").chmod(0o755)
    (bin_dir / "agent-command-center").write_text(
        "#!/usr/bin/env bash\n"
        f"printf '%s\\n' \"$*\" > {dispatch_log}\n"
        "while [ \"$1\" != -- ]; do shift; done\n"
        "shift\n"
        "export AGENT_COMMAND_CENTER_RAW_LAUNCH=1 CODEX_AGENT_SKIP_TRACKER=1 ATTS_SUPPRESS_ANNOUNCEMENTS=1\n"
        "exec \"$@\"\n",
        encoding="utf-8",
    )
    (bin_dir / "agent-command-center").chmod(0o755)

    install = subprocess.run(
        [
            "bash",
            "-c",
            'set -e; run_as_target() { "$@"; }; msg() { :; }; '
            'source "$1/lib/codex_wrapper.sh"; install_tracking_codex_wrapper',
            "install-probe-test",
            str(ROOT),
        ],
        cwd=ROOT,
        env={**os.environ, "HOME": str(home), "TARGET_HOME": str(home)},
        text=True,
        capture_output=True,
        check=False,
    )
    assert install.returncode == 0, install.stderr

    probe = subprocess.run(
        [str(bin_dir / "codex"), "--version"],
        env={
            **os.environ,
            "HOME": str(home),
            "AGENT_COMMAND_CENTER_SESSION_RUN": "1",
        },
        text=True,
        capture_output=True,
        check=False,
    )

    assert probe.returncode == 0, probe.stderr
    assert "raw-launch --kind codex" in dispatch_log.read_text(encoding="utf-8")
    assert raw_log.read_text(encoding="utf-8").strip() == "1|1|--version"
    assert not tracker_log.exists()


def test_raw_launch_rejects_an_empty_native_command(capsys):
    """Raw-launch reports a useful error instead of attempting an empty exec."""
    tracker = load_tracker_module()

    assert tracker.cmd_raw_launch(argparse.Namespace(kind="codex", command=["--"])) == 2
    assert "raw-launch requires an agent command" in capsys.readouterr().err
