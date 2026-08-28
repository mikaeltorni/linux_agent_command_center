"""Tests for ``acc pp status --skill NAME --check`` exit codes and output."""

from __future__ import annotations

import importlib.util
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
TRACKER_PATH = ROOT_DIR / "scripts" / "codex-agent-tracker"


def _load_tracker_module():
    """Load the executable tracker as a test module."""
    sys.path.insert(0, str(ROOT_DIR / "scripts"))
    loader = SourceFileLoader("codex_agent_tracker_pp_check_test", str(TRACKER_PATH))
    spec = importlib.util.spec_from_loader("codex_agent_tracker_pp_check_test", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tracker)
    return tracker


@pytest.fixture(name="tracker")
def _tracker():
    """Provide the loaded tracker module for each test."""
    return _load_tracker_module()


def _stub_usage(tracker, monkeypatch, answers: dict) -> list[tuple]:
    """Record ``skill_in_use`` calls and replay canned answers."""
    calls: list[tuple] = []

    def _skill_in_use(name, *, harnesses=None, settings_path=None, **_kwargs):
        calls.append((name, tuple(harnesses or ())))
        answer = answers[name]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(tracker, "skill_in_use", _skill_in_use)
    monkeypatch.setattr(tracker, "append_log", lambda *_a, **_k: None)
    return calls


def test_check_reports_an_applied_skill_on_stdout(tracker, monkeypatch, capsys):
    """An in-use skill prints its harnesses and exits zero."""
    _stub_usage(tracker, monkeypatch, {"commits": (True, ("ca", "cca"))})

    code = tracker._report_programming_prompt_usage(["commits"], [])

    assert code == 0
    assert capsys.readouterr().out.strip() == "commits in-use harnesses=ca,cca"


def test_check_exits_nonzero_when_any_selected_skill_is_idle(tracker, monkeypatch, capsys):
    """A comma-joined batch reports every skill and fails if one is idle."""
    calls = _stub_usage(
        tracker,
        monkeypatch,
        {"commits": (True, ("ca",)), "srp": (False, ())},
    )

    code = tracker._report_programming_prompt_usage(["commits,srp"], ["ca"])

    assert code == 1
    assert calls == [("commits", ("ca",)), ("srp", ("ca",))]
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines == ["commits in-use harnesses=ca", "srp not-in-use harnesses=-"]


def test_check_without_a_skill_selector_is_a_usage_error(tracker, monkeypatch, capsys):
    """``--check`` alone cannot guess which skill the caller means."""
    _stub_usage(tracker, monkeypatch, {})

    code = tracker._report_programming_prompt_usage([], [])

    assert code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "--check requires --skill NAME" in captured.err


def test_check_reports_an_unknown_skill_as_an_error(tracker, monkeypatch, capsys):
    """An invalid selector exits 2 instead of reporting a false "idle"."""
    from programming_prompts import ProgrammingPromptError

    _stub_usage(
        tracker,
        monkeypatch,
        {"nope": ProgrammingPromptError("unknown skill 'nope'")},
    )

    code = tracker._report_programming_prompt_usage(["nope"], [])

    assert code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "unknown skill 'nope'" in captured.err


def test_check_flag_routes_through_the_pp_command(tracker, monkeypatch, capsys):
    """The parsed ``--check`` flag reaches the usage reporter, not an apply."""
    _stub_usage(tracker, monkeypatch, {"commits": (True, ("cca",))})

    def _fail(*_args, **_kwargs):
        raise AssertionError("--check must never mutate harness files")

    monkeypatch.setattr(tracker, "apply_programming_prompt_action", _fail)
    parser = tracker._build_parser()
    args = parser.parse_args(["pp", "status", "--skill", "commits", "--check", "-cca"])

    assert args.func(args) == 0
    assert capsys.readouterr().out.strip() == "commits in-use harnesses=cca"
