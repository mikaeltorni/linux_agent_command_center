#!/usr/bin/env python3
"""Public regression tests for qa /goal config, follow-up system removal, and quiet tracker output."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path

import pytest


ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULTS_SH = ROOT_DIR / "configs" / "lmstudio" / "defaults.sh"
QWEN_LIB = ROOT_DIR / "lib" / "qwen_codex.sh"
QWEN_TERMINAL_LIB = ROOT_DIR / "lib" / "qwen_terminal.sh"
OPENROUTER_LIB = ROOT_DIR / "lib" / "openrouter_codex.sh"
NVIDIA_LIB = ROOT_DIR / "lib" / "nvidia_codex.sh"
TRACKER_BIN = ROOT_DIR / "scripts" / "codex-agent-tracker"

if str(ROOT_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT_DIR / "scripts"))


def _generate_provider_artifacts(tmp_path: Path) -> dict[str, Path]:
    """Generate provider config files and wrapper scripts into an isolated home.

    Parameters: tmp_path - isolated temporary directory used as TARGET_HOME.
    Returns: mapping of generated config and wrapper file paths.
    """
    print(f"tmp_path={tmp_path}")
    bin_dir = tmp_path / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    for subdir in (".codex-qwen", ".codex-openrouter", ".codex-nvidia"):
        (tmp_path / subdir).mkdir(parents=True, exist_ok=True)
    script = "\n".join(
        [
            "set -euo pipefail",
            f"export TARGET_HOME={str(tmp_path)!r}",
            'run_as_target() { "$@"; }',
            "msg() { :; }",
            "log() { :; }",
            'toml_string_array() { printf "[]"; }',
            f"source {str(DEFAULTS_SH)!r}",
            "agent_command_center_apply_target_defaults",
            f"source {str(QWEN_LIB)!r}",
            f"source {str(OPENROUTER_LIB)!r}",
            f"source {str(NVIDIA_LIB)!r}",
            'write_qwen_config_toml "$QWEN_CODEX_HOME"',
            "write_qwen_wrapper",
            'write_openrouter_config_toml "$OPENROUTER_CODEX_HOME"',
            "write_openrouter_wrapper",
            'write_nvidia_config_toml "$NVIDIA_CODEX_HOME"',
            "write_nvidia_wrapper",
        ]
    )
    proc = subprocess.run(
        ["bash", "-c", script],
        cwd=ROOT_DIR,
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    artifacts = {
        "qwen_config": tmp_path / ".codex-qwen" / "config.toml",
        "qwen_profile": tmp_path / ".codex-qwen" / "qwen.config.toml",
        "openrouter_config": tmp_path / ".codex-openrouter" / "config.toml",
        "nvidia_config": tmp_path / ".codex-nvidia" / "config.toml",
        "qwen_wrapper": bin_dir / "qwen-local",
        "openrouter_wrapper": bin_dir / "openrouter",
        "nvidia_wrapper": bin_dir / "nvidia",
    }
    print(artifacts)
    return artifacts


def test_provider_configs_and_wrappers_disable_untrusted_as_tool_output(tmp_path: Path) -> None:
    """Non-OpenAI provider configs and wrappers must disable untrusted_as_tool_output.

    Parameters: tmp_path - isolated temporary home directory for generated files.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    artifacts = _generate_provider_artifacts(tmp_path)

    for key in ("qwen_config", "qwen_profile", "openrouter_config", "nvidia_config"):
        parsed = tomllib.loads(artifacts[key].read_text(encoding="utf-8"))
        assert parsed["features"].get("untrusted_as_tool_output") is False, (
            f"{key} missing features.untrusted_as_tool_output = false"
        )

    for key in ("qwen_wrapper", "openrouter_wrapper", "nvidia_wrapper"):
        wrapper_text = artifacts[key].read_text(encoding="utf-8")
        assert "--disable untrusted_as_tool_output" in wrapper_text, (
            f"{key} missing --disable untrusted_as_tool_output"
        )
        assert wrapper_text.count("--disable untrusted_as_tool_output") == wrapper_text.count(
            "--disable enable_mcp_apps"
        ), f"{key} must disable untrusted_as_tool_output on every Codex launch path"
    print(None)


def test_generated_provider_wrappers_remove_custom_followup_system(tmp_path: Path) -> None:
    """Generated qwen-local, openrouter, and nvidia wrappers must omit the custom follow-up system while preserving terminal restoration.

    Parameters: tmp_path - isolated temporary home directory for generated wrappers.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    artifacts = _generate_provider_artifacts(tmp_path)
    forbidden_tokens = (
        "qwen follow-up>",
        "oa follow-up>",
        "na follow-up>",
        "prompt_for_qwen_followup",
        "prompt_for_followup",
        "should_prompt_for_followup",
        "should_show_qwen_followup_after_status",
        "read_qwen_followup",
        "_read_qwen_followup_python",
        "sanitize_qwen_followup",
        "start_qwen_queued_turn_watcher",
        "start_qwen_direct_followup_watcher",
        "start_qwen_picker_handoff_watcher",
        "ACC_FOLLOWUP_CHAIN",
        "ACC_SELECTED_SESSION_FILE",
        "--followup-chain",
    )

    for key in ("qwen_wrapper", "openrouter_wrapper", "nvidia_wrapper"):
        wrapper = artifacts[key]
        syntax = subprocess.run(
            ["bash", "-n", str(wrapper)],
            text=True,
            capture_output=True,
            check=False,
        )
        assert syntax.returncode == 0, f"{key} failed bash -n: {syntax.stderr}"
        source = wrapper.read_text(encoding="utf-8")
        assert "restore_qwen_terminal" in source, f"{key} must preserve terminal restoration"
        for token in forbidden_tokens:
            assert token not in source, f"{key} still contains removed follow-up token {token!r}"

    terminal_source = QWEN_TERMINAL_LIB.read_text(encoding="utf-8")
    for token in ("read_qwen_followup", "_read_qwen_followup_python", "sanitize_qwen_followup"):
        assert token not in terminal_source, f"qwen_terminal.sh still contains {token!r}"

    defaults_source = DEFAULTS_SH.read_text(encoding="utf-8")
    assert "WAIT_FOR_FOLLOWUP" not in defaults_source
    print(None)


def test_qwen_turn_completion_never_interrupts_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """Completing a Local/Qwen turn must never queue or send SIGINT to the live Codex session.

    Parameters: monkeypatch - pytest monkeypatch fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from test_agent_tracker_runtime_common import load_tracker_module
    from tracker_test_support import locked_state_stub

    tracker = load_tracker_module()
    state = {
        "agents": {
            "qwen-run-1": {
                "token": "qwen-run-1",
                "kind": "qwen",
                "label": "Local",
                "pid": 12345,
                "child_pid": 12346,
                "queue_id": "qa-1",
                "active_turn": True,
                "active_turn_id": "turn-1",
                "active_started_at": "2026-12-25T20:00:00+00:00",
                "voice": "",
                "codex_home": "/tmp/codex-qwen",
                "cwd": "/repo",
                "project_path": "/repo",
                "project_name": "Repo",
            }
        },
        "qwen_queue": [{"id": "qa-1", "status": "running"}],
        "pending_qwen_interrupts": {},
        "settings": {},
    }
    kills = []
    spawns = []
    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))
    monkeypatch.setattr(tracker, "pid_alive", lambda _pid: True)
    monkeypatch.setattr(tracker.os, "kill", lambda pid, sig: kills.append((pid, sig)))
    monkeypatch.setattr(tracker.os, "killpg", lambda pgid, sig: kills.append((pgid, sig)))
    monkeypatch.setattr(tracker, "announce_finish_once", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "finish_agent_workflow", lambda *a, **k: False)
    if hasattr(tracker, "spawn_pending_qwen_interrupt_processor"):
        monkeypatch.setattr(
            tracker,
            "spawn_pending_qwen_interrupt_processor",
            lambda *a, **k: spawns.append((a, k)),
        )

    matched = tracker.complete_tracked_turn("qa-1", "qwen-run-1", "turn-1", 0)
    assert matched is True
    assert state["pending_qwen_interrupts"] == {}
    assert spawns == []

    # Even if stale pending_qwen_interrupts exist from an older version, processing clears them without killing.
    state["pending_qwen_interrupts"] = {"qwen-run-1": {"reason": "stale"}}
    tracker.process_pending_qwen_interrupts(state)
    assert state["pending_qwen_interrupts"] == {}
    assert kills == []
    print(None)


def test_codex_agent_tracker_start_and_finish_quiet_produce_no_output(tmp_path: Path) -> None:
    """codex-agent-tracker start/finish --quiet must stay completely silent on stdout and stderr, even with an active workflow turn.

    Parameters: tmp_path - isolated state and home directory for tracker CLI runs.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    state_dir = tmp_path / "tracker-state"
    state_dir.mkdir(parents=True, exist_ok=True)
    workflow_dir = state_dir / "workflow"
    workflow_dir.mkdir(parents=True, exist_ok=True)
    workflow_file = workflow_dir / "quiet-session.md"
    workflow_file.write_text(
        "# Workflow\n\n## Tasks\n| Order | Task | Status | Details |\n| --- | --- | --- | --- |\n"
        "| 1 | Investigate | complete | Done |\n| 2 | Plan | complete | Done |\n",
        encoding="utf-8",
    )
    boot_id = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()
    now_iso = datetime.now(timezone.utc).isoformat()
    (state_dir / "status-snapshot.json").write_text(
        json.dumps(
            {
                "updated_at": now_iso,
                "entries": [
                    {
                        "run_token": "run-quiet-1",
                        "phase": "RUNNING",
                        "kind": "qwen",
                        "active_turn": True,
                        "phase_reason": "in-flight",
                        "goal_active": False,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (state_dir / "all-finished-transition.json").write_text(
        json.dumps(
            {
                "updated_at": "2020-01-01T00:00:00+00:00",
                "running": True,
                "running_tokens": ["run-quiet-1"],
                "boot_id": boot_id,
            }
        ),
        encoding="utf-8",
    )

    env = {
        **os.environ,
        "HOME": str(tmp_path),
        "ACC_TRACKER_STATE_DIR": str(state_dir),
        "ACC_WORKFLOW_FILE": str(workflow_file),
        "ATTS_SUPPRESS_ANNOUNCEMENTS": "1",
    }
    start_proc = subprocess.run(
        [
            sys.executable,
            str(TRACKER_BIN),
            "start",
            "--quiet",
            "--token",
            "run-quiet-1",
            "--label",
            "Local",
            "--kind",
            "qwen",
            "--pid",
            str(os.getpid()),
            "--cwd",
            str(tmp_path),
            "--command",
            "qwen-local test",
            "--codex-home",
            str(tmp_path / ".codex-qwen"),
        ],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert start_proc.returncode == 0, start_proc.stderr + start_proc.stdout
    assert start_proc.stdout == "", f"unexpected start --quiet stdout: {start_proc.stdout!r}"
    assert start_proc.stderr == "", f"unexpected start --quiet stderr: {start_proc.stderr!r}"

    # Mark the agent as having an active turn with a workflow file so finish exercises finish_agent_workflow.
    state_file = state_dir / "state.json"
    state_doc = json.loads(state_file.read_text(encoding="utf-8"))
    state_doc["agents"]["run-quiet-1"]["active_turn"] = True
    state_doc["agents"]["run-quiet-1"]["workflow_file"] = str(workflow_file)
    state_file.write_text(json.dumps(state_doc), encoding="utf-8")

    finish_proc = subprocess.run(
        [
            sys.executable,
            str(TRACKER_BIN),
            "finish",
            "--quiet",
            "--token",
            "run-quiet-1",
            "--status",
            "0",
        ],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert finish_proc.returncode == 0, finish_proc.stderr + finish_proc.stdout
    assert finish_proc.stdout == "", f"unexpected finish --quiet stdout: {finish_proc.stdout!r}"
    assert finish_proc.stderr == "", f"unexpected finish --quiet stderr: {finish_proc.stderr!r}"
    print(None)


def test_announce_helpers_write_diagnostics_to_stderr_not_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    """Lifecycle announcement helpers must keep stdout clean for CLI callers.

    Parameters: capsys - pytest stdout/stderr capture fixture.
    Returns: None.
    """
    print(f"capsys={capsys}")
    import agent_status_publisher_announce as announce

    capsys.readouterr()
    running = announce.completion_running_tokens(
        [{"run_token": "tok-1", "phase": "RUNNING", "active_turn": True, "phase_reason": ""}],
        was_running=True,
        previous_tokens=["tok-1"],
    )
    captured = capsys.readouterr()
    assert running == {"tok-1"}
    assert captured.out == "", f"expected clean stdout, got: {captured.out!r}"
    print(None)
