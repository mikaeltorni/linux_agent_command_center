#!/usr/bin/env python3
"""Public regression tests for qa /goal config, follow-up helper embedding, and quiet tracker output."""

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


def test_generated_provider_wrappers_define_followup_python_helpers(tmp_path: Path) -> None:
    """Generated qwen-local, openrouter, and nvidia wrappers must define _read_qwen_followup_python and all parts.

    Parameters: tmp_path - isolated temporary home directory for generated wrappers.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    artifacts = _generate_provider_artifacts(tmp_path)
    expected_parts = [f"_shpart__read_qwen_followup_python_{idx}" for idx in range(11)]
    expected_funcs = [*expected_parts, "_read_qwen_followup_python", "read_qwen_followup"]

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
        # Extract the embedded helper definitions before the wrapper's runtime body.
        marker = "restore_qwen_terminal_if_tty()" if key == "qwen_wrapper" else "restore_terminal_if_tty()"
        header_end = source.index(marker)
        defs_start = source.index("reset_qwen_terminal_modes ()")
        helper_block = source[defs_start:header_end]

        check_cmd = "\n".join(
            [
                "set -euo pipefail",
                helper_block,
                "declare -F " + " ".join(expected_funcs) + " >/dev/null",
                # Verify all python parts concatenate into valid Python syntax.
                "python_src=$({ " + "; ".join(expected_parts) + "; })",
                'python3 -c "import ast, sys; ast.parse(sys.stdin.read())" <<<"$python_src"',
            ]
        )
        proc = subprocess.run(
            ["bash", "-c", check_cmd],
            text=True,
            capture_output=True,
            check=False,
        )
        assert proc.returncode == 0, f"{key} helper verification failed: {proc.stderr + proc.stdout}"
    print(None)


def test_codex_agent_tracker_start_and_finish_quiet_produce_no_output(tmp_path: Path) -> None:
    """codex-agent-tracker start/finish --quiet must stay completely silent on stdout and stderr.

    Parameters: tmp_path - isolated state and home directory for tracker CLI runs.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    state_dir = tmp_path / "tracker-state"
    state_dir.mkdir(parents=True, exist_ok=True)
    boot_id = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()
    now_iso = datetime.now(timezone.utc).isoformat()
    # Seed a running lifecycle transition so cmd_finish exercises update_all_finished_announcement
    # -> claim_all_agents_finished -> completion_running_tokens.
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
