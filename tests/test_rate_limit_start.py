"""Tests for the ``acc s`` Codex account probe dispatcher."""

from __future__ import annotations

import importlib.util
import os
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TRACKER = ROOT / "scripts" / "codex-agent-tracker"


def load_tracker():
    """Load the executable tracker as a test module."""
    sys.path.insert(0, str(ROOT / "scripts"))
    loader = SourceFileLoader("codex_agent_tracker_rate_limit_start", str(TRACKER))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_parser_exposes_acc_s_and_optional_no_note_flag():
    """The public ``acc s`` command accepts the existing ``-nn`` switch."""
    tracker = load_tracker()

    plain = tracker.parse_args(["s"])
    no_note = tracker.parse_args(["s", "-nn"])

    assert plain.func is tracker.cmd_rate_limit_start
    assert no_note.func is tracker.cmd_rate_limit_start
    assert no_note.no_note is True


def test_rate_limit_start_spawns_one_probe_per_registered_codex_instance(
    monkeypatch, tmp_path
):
    """Each registered account gets a low-effort GPT-6 Astra child with no skills."""
    tracker = load_tracker()
    spawned: list[tuple[int, str]] = []

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda: str(tmp_path))
    monkeypatch.setattr(tracker, "require_git_project_root", lambda _path: None)
    monkeypatch.setattr(
        tracker,
        "list_instances",
        lambda: [{"id": 1}, {"id": 3}],
    )
    monkeypatch.setattr(
        tracker,
        "_spawn_rate_limit_probe",
        lambda instance_id, project_path: spawned.append((instance_id, project_path)) or True,
    )

    assert tracker.cmd_rate_limit_start(tracker.parse_args(["s"])) == 0
    assert spawned == [(1, str(tmp_path)), (3, str(tmp_path))]


def test_rate_limit_probe_uses_shared_ca_gpt6_low_argv(monkeypatch):
    """Probe construction keeps model and reasoning selection on ``ca``."""
    tracker = load_tracker()
    monkeypatch.setattr(tracker, "_tracker_executable_path", lambda: "/usr/bin/acc")

    assert tracker._rate_limit_probe_argv() == [
        "/usr/bin/acc",
        "ca",
        "-ng",
        "-nn",
        "-6",
        "-l",
        "Do not think. Say nothing.",
    ]


def test_spawn_rate_limit_probe_is_quiet_and_pinned_to_instance(
    monkeypatch, tmp_path
):
    """The first-stage child launch is detached and receives the account env."""
    tracker = load_tracker()
    captured = {}

    class Process:
        """Minimal Popen result double."""

        pid = 4321

    monkeypatch.setattr(tracker, "_rate_limit_probe_argv", lambda: ["acc", "ca"])
    monkeypatch.setattr(
        tracker.subprocess,
        "Popen",
        lambda *args, **kwargs: captured.update(argv=args[0], kwargs=kwargs) or Process(),
    )
    monkeypatch.setenv("BASELINE", "kept")

    assert tracker._spawn_rate_limit_probe(3, str(tmp_path)) is True
    assert captured["argv"] == ["acc", "ca"]
    assert captured["kwargs"]["cwd"] == str(tmp_path)
    assert captured["kwargs"]["env"][tracker.ACC_CODEX_INSTANCE_ENV] == "3"
    assert (
        captured["kwargs"]["env"][tracker.RATE_LIMIT_PROBE_SKIP_SKILLS_ENV]
        == "1"
    )
    assert captured["kwargs"]["stdin"] is tracker.subprocess.DEVNULL
    assert captured["kwargs"]["stdout"] is tracker.subprocess.DEVNULL
    assert captured["kwargs"]["stderr"] is tracker.subprocess.DEVNULL
    assert captured["kwargs"]["start_new_session"] is True
    assert os.environ["BASELINE"] == "kept"
