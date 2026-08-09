"""Tests for per-harness programming-prompt installation state."""

from __future__ import annotations

from pathlib import Path
from importlib.machinery import SourceFileLoader
import importlib.util
import sys

import pytest

import programming_prompts as pp


def _write_source(root: Path) -> Path:
    source = root / "programming_prompts" / "skills" / "general-programming-guidelines" / "SKILL.md"
    source.parent.mkdir(parents=True)
    source.write_text(
        "---\n"
        "name: general-programming-guidelines\n"
        "description: v9.9.9 — Mandatory engineering workflow\n"
        "---\n"
        "# Managed programming guidelines\n",
        encoding="utf-8",
    )
    return source


def _apply(
    action: str,
    home: Path,
    source: Path,
    **kwargs,
) -> pp.OperationResult:
    return pp.apply_action(
        action,
        home=home,
        source=source,
        settings_path=home / "settings.json",
        **kwargs,
    )


def test_disable_removes_only_selected_harnesses(tmp_path: Path):
    """Disable removes managed files for selected harnesses only."""
    source = _write_source(tmp_path)
    home = tmp_path / "home"

    _apply("enable", home, source, selectors=["ca", "cca"])
    assert (home / ".codex-api" / "AGENTS.md").exists()
    assert (home / ".codex-api" / "skills" / pp.SKILL_NAME).is_symlink()
    result = _apply("disable", home, source, selectors=["ca"])

    assert result.changed == ("ca",)
    assert not (home / ".codex" / "AGENTS.md").exists()
    assert not (home / ".codex" / "skills" / pp.SKILL_NAME).exists()
    assert not (home / ".codex-api" / "AGENTS.md").exists()
    assert not (home / ".codex-api" / "skills" / pp.SKILL_NAME).exists()
    assert (home / ".claude" / "CLAUDE.md").exists()
    assert (home / ".claude" / "skills" / pp.SKILL_NAME).exists()
    assert result.statuses["ca"] is False
    assert result.statuses["cca"] is True


def test_environment_actions_are_scoped_and_report_all_statuses(tmp_path: Path):
    """Per-harness env variables can select and override one operation."""
    source = _write_source(tmp_path)
    home = tmp_path / "home"
    _apply("enable", home, source)

    result = _apply(
        "enable",
        home,
        source,
        environ={"ACC_PP_CA": "disable", "ACC_PP_CCA": "1"},
    )

    assert result.changed == ("ca", "cca")
    assert result.env_overrides == ("ACC_PP_CA=disable", "ACC_PP_CCA=1")
    assert result.statuses["ca"] is False
    assert result.statuses["cca"] is True
    assert result.statuses["qa"] is True
    report = result.render()
    assert "Environment overrides used:" in report
    assert "ca (Codex): disabled" in report
    assert "cca (Claude Code): enabled" in report
    assert "qa (Local/Qwen): enabled" in report


def test_enable_installs_managed_payload_without_prompt_invocation(tmp_path: Path):
    """Enable restores native files without creating a skill command prompt."""
    source = _write_source(tmp_path)
    home = tmp_path / "home"

    _apply("enable", home, source, selectors=["ca"])

    agents = (home / ".codex" / "AGENTS.md").read_text(encoding="utf-8")
    skill = home / ".codex" / "skills" / pp.SKILL_NAME
    assert "programming-prompts:general-programming-guidelines:start" in agents
    assert skill.is_symlink()
    assert skill.resolve() == source.parent
    assert "$general-programming-guidelines" not in agents


def test_unknown_harness_is_rejected(tmp_path: Path):
    """Typos cannot silently modify every harness."""
    source = _write_source(tmp_path)

    with pytest.raises(pp.ProgrammingPromptError, match="unknown harness"):
        _apply("disable", tmp_path / "home", source, selectors=["not-a-harness"])


def test_long_environment_namespace_is_accepted(tmp_path: Path):
    """The longer environment namespace remains a compatible selector alias."""
    source = _write_source(tmp_path)
    home = tmp_path / "home"
    _apply("enable", home, source, selectors=["ca"])

    result = _apply(
        "enable",
        home,
        source,
        environ={"AGENT_COMMAND_CENTER_PP_CA": "disable"},
    )

    assert result.env_overrides == ("AGENT_COMMAND_CENTER_PP_CA=disable",)
    assert result.statuses["ca"] is False


def test_dispatcher_accepts_multi_harness_pp_selectors():
    """The shared ``acc`` dispatcher parses ``acc pp disable -ca -cca``."""
    tracker_path = Path(__file__).resolve().parent.parent / "scripts" / "codex-agent-tracker"
    sys.path.insert(0, str(tracker_path.parent))
    loader = SourceFileLoader("programming_prompt_parser_tracker", str(tracker_path))
    spec = importlib.util.spec_from_loader("programming_prompt_parser_tracker", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tracker)

    args = tracker.parse_args(["pp", "disable", "-ca", "-cca"])

    assert args.action == "disable"
    assert args.harnesses == ["ca", "cca"]
