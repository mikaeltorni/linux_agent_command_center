"""test_agent_sessions checks: restore scenarios (split from tests/test_agent_sessions.py)."""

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


def test_build_restore_command_uses_resume_not_initial_prompt():
    entry = {
        "kind": "grok",
        "launch_command": [
            "/bin/grok",
            "--permission-mode",
            "bypassPermissions",
            "/goal Fix the original bug now",
        ],
        "runtime_session_id": "019f43ba-b518-76e1-8e18-42818648729e",
    }
    command = tracker_sessions.build_restore_command(
        entry,
        runtime_session_id=entry["runtime_session_id"],
    )
    assert command == ["/bin/grok", "--permission-mode", "bypassPermissions", "--resume", "019f43ba-b518-76e1-8e18-42818648729e"]
    assert "Fix the original bug now" not in command
    assert "/goal" not in command


def test_build_restore_command_opencode_uses_session_id():
    entry = {
        "kind": "opencode",
        "launch_command": [
            "/bin/opencode",
            "--auto",
            "--model",
            "opencode-go/glm-5.2",
            "--prompt",
            "/goal hello",
        ],
        "runtime_session_id": "ses_0bc28e602ffe74NFmTrvalD9xd",
    }
    command = tracker_sessions.build_restore_command(
        entry,
        runtime_session_id=entry["runtime_session_id"],
    )
    assert command == [
        "/bin/opencode",
        "--auto",
        "--model",
        "opencode-go/glm-5.2",
        "--session",
        "ses_0bc28e602ffe74NFmTrvalD9xd",
    ]
    assert "/goal hello" not in command


def test_should_accept_runtime_session_id_rejects_claimed_and_existing_ids(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="grok",
        project_path="/repo",
        project_name="repo",
        summary="First grok",
        tmux_name="acc-grok-first0001",
        session_id="first0001",
        launch_command=["grok"],
        runtime_session_id="runtime-a",
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    second = {
        "kind": "grok",
        "id": "second0001",
        "project_path": "/repo",
        "pre_launch_runtime_session_id": "runtime-old",
        "runtime_session_id": "runtime-b",
    }
    assert tracker_sessions.should_accept_runtime_session_id(second, "runtime-old", root=tmp_path) is False
    assert tracker_sessions.should_accept_runtime_session_id(second, "runtime-a", root=tmp_path) is False
    assert tracker_sessions.should_accept_runtime_session_id(second, "runtime-b", root=tmp_path) is True
    assert tracker_sessions.should_accept_runtime_session_id(second, "runtime-c", root=tmp_path) is False
    fresh = {
        "kind": "grok",
        "id": "third0001",
        "project_path": "/repo",
        "pre_launch_runtime_session_id": "runtime-old",
        "runtime_session_id": "",
    }
    assert tracker_sessions.should_accept_runtime_session_id(fresh, "runtime-c", root=tmp_path) is True


def test_build_restore_command_codex_style_resume():
    entry = {
        "kind": "codex",
        "launch_command": ["/bin/codex", "--yolo", "/goal hello world"],
        "runtime_session_id": "sess-uuid-123",
    }
    command = tracker_sessions.build_restore_command(
        entry,
        runtime_session_id=entry["runtime_session_id"],
    )
    assert command == ["/bin/codex", "--yolo", "resume", "sess-uuid-123"]


def test_record_observed_gpt6_repairs_codex_restore_command_without_model_flag(
    tmp_path, monkeypatch
):
    """A pane-observed GPT-6 model becomes part of future session restores."""
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Model restore",
        tmux_name="acc-codex-model01",
        session_id="model01",
        launch_command=[
            "/bin/codex",
            "--yolo",
            '-c',
            'model_reasoning_effort="high"',
            "/goal original prompt",
        ],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )

    updated = tracker_sessions.record_observed_model(
        "acc-codex-model01", "gpt-6-astra", root=tmp_path
    )

    assert updated is not None
    assert updated["observed_model"] == "gpt-6-astra"
    assert updated["launch_command"] == [
        "/bin/codex",
        "--yolo",
        "-c",
        'model_reasoning_effort="high"',
        "-m",
        "gpt-6-astra",
        "/goal original prompt",
    ]
    assert tracker_sessions.build_restore_command(
        updated, runtime_session_id="runtime-1"
    ) == [
        "/bin/codex",
        "--yolo",
        "-c",
        'model_reasoning_effort="high"',
        "-m",
        "gpt-6-astra",
        "resume",
        "runtime-1",
    ]


def test_record_observed_codex_display_name_uses_model_id(tmp_path, monkeypatch):
    """A pane's display label must never become the Codex API model ID."""
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Display model restore",
        tmux_name="acc-codex-display01",
        session_id="display01",
        launch_command=["/bin/codex", "-m", "gpt-6-astra", "/goal first turn"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )

    updated = tracker_sessions.record_observed_model(
        "acc-codex-display01", "GPT-6-Sol", root=tmp_path
    )

    assert updated["observed_model"] == "gpt-6.1-sol"
    assert updated["launch_command"] == [
        "/bin/codex", "-m", "gpt-6.1-sol", "/goal first turn"
    ]
    assert tracker_sessions.build_restore_command(
        updated, runtime_session_id="runtime-1"
    ) == ["/bin/codex", "-m", "gpt-6.1-sol", "resume", "runtime-1"]


def test_restore_repairs_legacy_codex_display_name_without_registry_rewrite():
    """Existing sessions with bad saved labels resume with the model ID."""
    entry = {
        "kind": "codex",
        "launch_command": [
            "/bin/codex", "-m", "GPT-6-Sol", "/goal first turn"
        ],
        "observed_model": "GPT-6-Sol",
    }

    assert tracker_sessions.build_restore_command(
        entry, runtime_session_id="runtime-2"
    ) == ["/bin/codex", "-m", "gpt-6.1-sol", "resume", "runtime-2"]
    assert entry["launch_command"][2] == "GPT-6-Sol"


def test_record_observed_model_replaces_stale_claude_model_flag(tmp_path, monkeypatch):
    """A user model switch is reflected in Claude's next restore command."""
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="claude",
        project_path="/repo",
        project_name="repo",
        summary="Claude model restore",
        tmux_name="acc-claude-model01",
        session_id="claude-model01",
        launch_command=[
            "/bin/claude",
            "--model",
            "fable[1m]",
            "--effort",
            "low",
            "/goal original prompt",
        ],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )

    updated = tracker_sessions.record_observed_model(
        "acc-claude-model01", "opus[1m]", root=tmp_path
    )

    assert updated is not None
    assert updated["launch_command"][1:4] == ["--model", "opus[1m]", "--effort"]


def test_record_observed_model_keeps_model_flag_for_opencode(tmp_path, monkeypatch):
    """opencode is a non-codex CLI whose wrapper does not inject a model itself."""
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="opencode",
        project_path="/repo",
        project_name="repo",
        summary="opencode model restore",
        tmux_name="acc-opencode-model01",
        session_id="opencode-model01",
        launch_command=["/bin/opencode", "--auto", "--prompt", "/goal prompt"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    updated = tracker_sessions.record_observed_model(
        "acc-opencode-model01", "opencode-go/glm-5.2", root=tmp_path
    )

    assert updated is not None
    assert updated["observed_model"] == "opencode-go/glm-5.2"
    assert "--model" not in updated["launch_command"]
    assert '"opencode-go/glm-5.2"' in updated["launch_env"]["OPENCODE_CONFIG_CONTENT"]
    command = tracker_sessions.build_restore_command(
        updated, runtime_session_id="opencode-runtime"
    )
    assert "--model" not in command
    assert "--session" in command

    # Non-provider status labels like "Build" or "Plan" must never overwrite OpenCode model state.
    rejected = tracker_sessions.record_observed_model(
        "acc-opencode-model01", "Build", root=tmp_path
    )
    assert rejected is None
    saved = tracker_sessions.get_session("opencode-model01", root=tmp_path)
    assert saved is not None
    assert saved["observed_model"] == "opencode-go/glm-5.2"
    assert '"opencode-go/glm-5.2"' in saved["launch_env"]["OPENCODE_CONFIG_CONTENT"]


@pytest.mark.parametrize(
    "kind,launcher,model",
    [
        ("openrouter", "/bin/openrouter", "stealth/ox-alpha"),
        ("nvidia", "/bin/nvidia", "deepseek-ai/deepseek-v4-pro"),
        ("qwen", "/bin/qwen", "qwen3-coder"),
        ("api", "/bin/api", "gpt-6-astra"),
    ],
)
def test_launcher_managed_kinds_do_not_duplicate_model_on_restore(
    tmp_path, monkeypatch, kind, launcher, model
):
    """openrouter/nvidia/qwen/api wrappers inject ``-m`` themselves.

    Their resume argv must never carry a model flag, or the underlying ``codex``
    CLI sees ``--model`` twice and aborts with exit code 2. The observed model is
    still recorded on the entry (so the UI can show it) but not baked into argv.
    """
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind=kind,
        project_path="/repo",
        project_name="repo",
        summary=f"{kind} model restore",
        tmux_name=f"acc-{kind}-model01",
        session_id=f"{kind}-model01",
        launch_command=[launcher, "-c", 'model_reasoning_effort="high"', "/goal prompt"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    updated = tracker_sessions.record_observed_model(
        f"acc-{kind}-model01", model, root=tmp_path
    )

    assert updated is not None
    assert updated["observed_model"] == model
    # The launch argv is left untouched: no model flag is inserted.
    assert "-m" not in updated["launch_command"]
    assert "--model" not in updated["launch_command"]
    command = tracker_sessions.build_restore_command(
        updated, runtime_session_id=f"{kind}-runtime"
    )
    assert "-m" not in command
    assert "--model" not in command
    assert command[0] == launcher
    assert command[-2:] == ["resume", f"{kind}-runtime"]


def test_launcher_managed_kind_strips_pre_existing_model_flag(tmp_path):
    """Legacy registry rows already carry a baked-in ``-m`` from the old bug.

    build_restore_command must strip it at read time so those sessions reopen
    without a duplicated ``--model`` — no destructive registry rewrite required.
    """
    entry = {
        "kind": "openrouter",
        "launch_command": [
            "/bin/openrouter",
            "-c",
            'model_reasoning_effort="high"',
            "-m",
            "stealth/ox-alpha",
            "/goal prompt",
        ],
        "observed_model": "stealth/ox-alpha",
    }
    command = tracker_sessions.build_restore_command(
        entry, runtime_session_id="or-runtime"
    )
    assert "-m" not in command
    assert "--model" not in command
    assert command == [
        "/bin/openrouter",
        "-c",
        'model_reasoning_effort="high"',
        "resume",
        "or-runtime",
    ]


def test_bare_codex_launch_does_not_corrupt_executable_position():
    """A bare ['/bin/codex'] launch must keep the executable first when a model
    is observed, and rebuild a valid resume argv."""
    assert tracker_sessions._prompt_index_in_launch_command(["/bin/codex"]) == -1
    with_model = tracker_sessions._command_with_model(
        "codex", ["/bin/codex"], "gpt-6-astra"
    )
    assert with_model == ["/bin/codex", "-m", "gpt-6-astra"]


def test_build_restore_command_repairs_misplaced_executable():
    """Registry rows corrupted by the old insert-before-argv0 bug still reopen."""
    entry = {
        "kind": "codex",
        "launch_command": ["-m", "gpt-6-astra", "/bin/codex"],
        "observed_model": "gpt-6-astra",
    }
    command = tracker_sessions.build_restore_command(
        entry, runtime_session_id="codex-runtime"
    )
    assert command[0] == "/bin/codex"
    assert command.count("-m") == 1
    assert command == ["/bin/codex", "-m", "gpt-6-astra", "resume", "codex-runtime"]


def test_update_runtime_session_id_persists_to_registry(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Task",
        tmux_name="acc-codex-abc",
        session_id="abc",
        launch_command=["codex", "fix"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    updated = tracker_sessions.update_runtime_session_id("abc", "runtime-99", root=tmp_path)
    assert updated is not None
    stored = tracker_sessions.get_session("abc", root=tmp_path)
    assert stored is not None
    assert stored["runtime_session_id"] == "runtime-99"


def test_restore_session_recreates_missing_tmux(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="grok",
        project_path="/repo",
        project_name="repo",
        summary="Restore me",
        tmux_name="acc-grok-restore01",
        session_id="restore01",
        launch_env={},
        launch_command=[
            "/bin/grok",
            "--permission-mode",
            "bypassPermissions",
            "/goal Fix the original bug now",
        ],
        runtime_session_id="019f43ba-b518-76e1-8e18-42818648729e",
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    calls: list[list[str]] = []

    def fake_create(tmux_name, project_path, inner_argv):
        calls.append([tmux_name, project_path, inner_argv])
        return 0

    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)
    monkeypatch.setattr(tracker_sessions, "create_tmux_agent_session", fake_create)

    assert tracker_sessions.restore_session("restore01", root=tmp_path) is True
    assert calls[0][0] == "acc-grok-restore01"
    assert calls[0][2][0] == "/bin/agent-command-center"
    inner = calls[0][2]
    assert "--resume" in inner
    assert "019f43ba-b518-76e1-8e18-42818648729e" in inner
    assert "Fix the original bug now" not in inner
    assert "/goal" not in inner


def test_prune_sessions_aborts_when_no_keep_target(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="grok",
        project_path="/only",
        project_name="only",
        summary="Only session",
        tmux_name="acc-grok-only0001",
        session_id="only0001",
        launch_command=["grok"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    monkeypatch.setattr(tracker_sessions, "current_tmux_session_name", lambda: "")
    with pytest.raises(tracker_sessions.PruneNoCurrentSession):
        tracker_sessions.prune_sessions(root=tmp_path)
    assert len(tracker_sessions.list_sessions(root=tmp_path)) == 1


def test_prune_sessions_keeps_current_tmux_session(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="grok",
        project_path="/keep",
        project_name="keep",
        summary="Keep me",
        tmux_name="acc-grok-keep0001",
        session_id="keep0001",
        launch_command=["grok"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    tracker_sessions.record_session(
        kind="grok",
        project_path="/drop",
        project_name="drop",
        summary="Drop me",
        tmux_name="acc-grok-drop0001",
        session_id="drop0001",
        launch_command=["grok"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    killed: list[str] = []
    monkeypatch.setattr(tracker_sessions, "current_tmux_session_name", lambda: "acc-grok-keep0001")
    monkeypatch.setattr(tracker_sessions, "kill_tmux_session", lambda name: killed.append(name))

    pruned = tracker_sessions.prune_sessions(root=tmp_path)
    assert pruned == ["drop0001"]
    assert killed == ["acc-grok-drop0001"]
    rows = tracker_sessions.list_sessions(root=tmp_path)
    assert len(rows) == 1
    assert rows[0]["id"] == "keep0001"
    assert rows[0]["tmux_name"] == "acc-grok-keep0001"


def test_attach_restores_gone_session_before_tmux_attach(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Gone session",
        tmux_name="acc-codex-gone01",
        session_id="gone01",
        launch_env={},
        launch_command=["codex", "hi"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    monkeypatch.setattr(tracker_sessions, "restore_session", lambda session_id, root=None, **kwargs: True)
    monkeypatch.setattr(
        tracker_sessions,
        "get_session",
        lambda session_id, root=None: {
            "id": session_id,
            "tmux_name": "acc-codex-gone01",
            "launch_command": ["codex", "hi"],
        },
    )
    monkeypatch.setattr(tracker_sessions, "attach_tmux_session", lambda _name, window_title="": 0)

    assert tracker_sessions.attach_session("gone01", root=tmp_path) == 0


def test_attach_tmux_session_updates_outer_terminal_title(monkeypatch):
    """The direct attach path forwards the restored title to Kitty."""
    titles: list[str] = []
    monkeypatch.setattr(
        tracker_sessions.shutil,
        "which",
        lambda name: "/usr/bin/tmux" if name == "tmux" else None,
    )
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: True)
    monkeypatch.setattr(tracker_sessions, "set_tmux_window_title", lambda *_args: None)
    monkeypatch.setattr(tracker_sessions.os, "execvp", lambda *_args: None)

    assert (
        tracker_sessions.attach_tmux_session(
            "acc-codex-title01",
            window_title="Fix login · Agent command center · fix/restore-title",
            terminal_title_setter=titles.append,
        )
        == 127
    )
    assert titles == ["Fix login · Agent command center · fix/restore-title"]


def test_restore_all_sessions_only_restores_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="codex",
        project_path="/a",
        project_name="a",
        summary="live",
        tmux_name="acc-codex-live01",
        session_id="live01",
        launch_command=["codex"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    tracker_sessions.record_session(
        kind="codex",
        project_path="/b",
        project_name="b",
        summary="missing",
        tmux_name="acc-codex-miss01",
        session_id="miss01",
        launch_command=["codex"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )

    def fake_status(entry):
        return "live" if entry["id"] == "live01" else "reopen"

    restored: list[str] = []
    monkeypatch.setattr(tracker_sessions, "session_status", fake_status)
    monkeypatch.setattr(
        tracker_sessions,
        "restore_session",
        lambda session_id, root=None, **kwargs: restored.append(session_id) or True,
    )

    assert tracker_sessions.restore_all_sessions(root=tmp_path) == 1
    assert restored == ["miss01"]


def test_cmd_sessions_prune_fails_when_no_current_session(monkeypatch, tmp_path):
    tracker = load_tracker_module()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="grok",
        project_path="/only",
        project_name="only",
        summary="Only session",
        tmux_name="acc-grok-only0001",
        session_id="only0001",
        launch_command=["grok"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    monkeypatch.setattr(tracker_sessions, "current_tmux_session_name", lambda: "")
    result = tracker.cmd_sessions_prune(tracker.parse_args(["sessions", "prune"]))
    assert result == 1
    assert len(tracker_sessions.list_sessions(root=tmp_path)) == 1


def test_cmd_sessions_restore_noop_when_boot_restore_disabled(monkeypatch, tmp_path, capsys):
    """Check that disabled login recovery leaves a saved session alone.

    Parameters: monkeypatch - isolated boot preference; tmp_path - registry root; capsys - command output.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} capsys={capsys}")
    tracker = load_tracker_module()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT", "0")
    tracker_sessions.record_session(
        kind="codex",
        project_path="/repo",
        project_name="repo",
        summary="Inactive",
        tmux_name="acc-codex-inactive1",
        session_id="inactive1",
        launch_command=["codex"],
        tracker_executable="/bin/agent-command-center",
        root=tmp_path,
    )
    restored: list[int] = []
    monkeypatch.setattr(tracker, "restore_all_sessions", lambda **_kwargs: restored.append(1) or 1)
    assert tracker.cmd_sessions_restore(tracker.parse_args(["sessions", "restore"])) == 0
    assert restored == []
    assert "disabled" in capsys.readouterr().out
    print(None)
