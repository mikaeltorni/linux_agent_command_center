"""test_agent_tracker_runtime checks: runtime_sources scenarios (split from tests/test_agent_tracker_runtime.py)."""

from __future__ import annotations
import argparse
import importlib.util
import io
import json
import os
import sys
import time
import tomllib
from types import SimpleNamespace
import pytest
from contextlib import redirect_stdout, contextmanager
from datetime import datetime
from importlib.machinery import SourceFileLoader
from pathlib import Path
import tracker_project_context
import tracker_sessions

from test_agent_tracker_runtime_common import (
    ROOT,
    TRACKER_PATH,
    _TtyStdin,
    _capture_agent_tts,
    _patch_qr_direct_launch,
    _silent_args,
    _write_lmstudio_selection,
    load_tracker_module,
)


@pytest.mark.parametrize(
    ("prefix", "expected_kind"),
    [
        (".local/share/linux_codex_claude_code_setup/npm", "codex"),
        (".local/codex-qwen", "qwen"),
        (".local/codex-openrouter", "codex"),
        (".local/codex-nvidia", "codex"),
    ],
)
def test_tracker_discovers_fork_binary_processes(monkeypatch, prefix, expected_kind):
    """The process-discovery fallback recognizes every fork-backed runtime."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "read_environ", lambda _pid: {})
    binary = Path.home() / prefix / "bin/codex"

    info = tracker.classify_process({"pid": os.getpid(), "cmdline": [str(binary), "--version"]})

    assert info is not None
    assert info["kind"] == expected_kind


def test_loaded_runtime_sources_are_limited_to_the_dispatcher_directory(tmp_path):
    """The monitor watches ACC modules, not arbitrary imported dependencies."""
    tracker = load_tracker_module()
    runtime_dir = tmp_path / "bin"
    runtime_dir.mkdir()
    dispatcher = runtime_dir / "codex-agent-tracker"
    local_module = runtime_dir / "agent_status_publisher.py"
    external_module = tmp_path / "site-packages" / "external.py"
    external_module.parent.mkdir()
    for path in (dispatcher, local_module, external_module):
        path.write_text("# source\n", encoding="utf-8")

    paths = tracker.loaded_runtime_source_paths(
        script_path=dispatcher,
        modules=[
            SimpleNamespace(__file__=str(local_module)),
            SimpleNamespace(__file__=str(external_module)),
            SimpleNamespace(__file__=None),
        ],
    )

    assert paths == (local_module.resolve(), dispatcher.resolve())


def test_runtime_source_guard_waits_for_a_stable_installed_generation(tmp_path):
    """Partial installer writes do not re-exec until the observed set settles."""
    tracker = load_tracker_module()
    source = tmp_path / "agent_phase_resolve.py"
    source.write_text("generation one\n", encoding="utf-8")
    guard = tracker.RuntimeSourceGuard((source,), stable_polls=2)

    assert guard.reload_required() is False
    source.write_text("generation two is larger\n", encoding="utf-8")
    assert guard.reload_required() is False
    source.write_text("generation three is larger still\n", encoding="utf-8")
    assert guard.reload_required() is False
    assert guard.reload_required() is True


def test_runtime_change_reexec_preserves_monitor_command(monkeypatch, tmp_path):
    """A settled source replacement reimports code in the existing tmux pane."""
    tracker = load_tracker_module()
    dispatcher = tmp_path / "codex-agent-tracker"
    dispatcher.write_text("# installed dispatcher\n", encoding="utf-8")
    calls: list[tuple[str, list[str]]] = []
    logs: list[str] = []

    class ChangedGuard:
        """Guard double reporting one stable installed generation."""

        @staticmethod
        def reload_required() -> bool:
            """Return the stable-change signal."""
            return True

    monkeypatch.setattr(tracker, "append_log", logs.append)
    monkeypatch.setattr(
        tracker.os,
        "execv",
        lambda executable, command: calls.append((executable, list(command))),
    )

    assert tracker.reexec_monitor_if_runtime_changed(
        ChangedGuard(),
        argv=["monitor"],
        executable="/usr/bin/python3",
        script_path=dispatcher,
    ) is True
    assert calls == [
        (
            "/usr/bin/python3",
            ["/usr/bin/python3", str(dispatcher.resolve()), "monitor"],
        )
    ]
    assert logs == [
        "monitor runtime sources changed and settled; re-executing installed tracker"
    ]
