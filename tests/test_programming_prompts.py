"""Tests for per-harness programming-prompt installation state."""

from __future__ import annotations

import json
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


def _write_v2_source(root: Path) -> Path:
    source = root / "programming_prompt_rewritten_with_evals" / "prompts" / "programming-skill" / "SKILL.md"
    source.parent.mkdir(parents=True)
    source.write_text(
        "---\n"
        "name: programming-skill\n"
        "description: v0.1 — Newest programming prompt\n"
        "---\n"
        "# Newest programming guidelines\n",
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


def test_original_and_v2_can_be_enabled_together(tmp_path: Path):
    """Each prompt version has independent files and status."""
    original = _write_source(tmp_path)
    v2 = _write_v2_source(tmp_path)
    home = tmp_path / "home"

    _apply("enable", home, original, selectors=["ca"])
    result = _apply("enable", home, v2, selectors=["ca"], version="v2")

    agents = (home / ".codex" / "AGENTS.md").read_text(encoding="utf-8")
    assert pp.MARKER_START in agents
    assert pp.V2_MARKER_START in agents
    assert (home / ".codex" / "skills" / pp.SKILL_NAME).is_symlink()
    assert (home / ".codex" / "skills" / pp.V2_SKILL_NAME).is_symlink()
    assert result.statuses["ca"] is True
    assert result.v2_statuses["ca"] is True
    assert "ca (Codex): enabled (ORIGINAL) | enabled (V2)" in result.render()


def test_v2_source_resolution_uses_explicit_checkout_without_fallback(tmp_path: Path):
    """A bad PROGRAMMING_PROMPTS_DIR must warn instead of changing another tree."""
    home = tmp_path / "home"
    missing = tmp_path / "missing-prompts"

    assert pp.resolve_source(
        home=home,
        version="v2",
        environ={"PROGRAMMING_PROMPTS_DIR": str(missing)},
    ) is None
    with pytest.raises(pp.ProgrammingPromptError, match="PROGRAMMING_PROMPTS_DIR"):
        _apply(
            "enable",
            home,
            source=None,
            selectors=["ca"],
            version="v2",
            environ={"PROGRAMMING_PROMPTS_DIR": str(missing)},
        )


def test_disabled_codex_harness_returns_runtime_skill_filter(tmp_path: Path):
    """A disabled Codex harness filters globally discovered programming skills."""
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps({"programming_prompts": {"ca": False}}),
        encoding="utf-8",
    )

    override = pp.codex_skill_config_override("ca", settings_path=settings)

    assert override is not None
    assert override.startswith("skills.config=")
    assert 'name="general-programming-guidelines",enabled=false' in override
    assert 'name="programming-guidelines",enabled=false' in override
    assert 'name="init-project:init-project",enabled=false' in override
    assert 'name="python-logging:python-logging",enabled=false' in override
    assert 'name="refactoring:refactoring",enabled=false' in override
    assert 'name="setup-repository-guidelines:setup-repository-guidelines",enabled=false' in override


def test_enabled_or_unconfigured_codex_harness_has_no_runtime_filter(tmp_path: Path):
    """Only an explicit per-harness disable adds the Codex skill override."""
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps({"programming_prompts": {"ca": True, "oa": False}}),
        encoding="utf-8",
    )

    assert pp.codex_skill_config_override("ca", settings_path=settings) is None
    assert pp.codex_skill_config_override("oa", settings_path=settings) is not None
    assert pp.codex_skill_config_override("cca", settings_path=settings) is None


def test_v2_disabled_codex_harness_filters_only_v2_skill(tmp_path: Path):
    """Disabling V2 does not disable the original prompt catalog."""
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps(
            {
                "programming_prompts": {
                    "versions": {"original": {"ca": True}, "v2": {"ca": False}}
                }
            }
        ),
        encoding="utf-8",
    )

    override = pp.codex_skill_config_override("ca", settings_path=settings)

    assert override == 'skills.config=[{name="programming-skill",enabled=false}]'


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

    v2_args = tracker.parse_args(["pp", "enable", "-v2", "-ca"])
    assert v2_args.action == "enable"
    assert v2_args.version2 is True
    assert v2_args.harnesses == ["ca"]

    configure_args = tracker.parse_args(["pp", "configure"])
    assert configure_args.action == "configure"
    assert configure_args.func is tracker.cmd_programming_prompts_configure

    menu = tracker._render_programming_prompt_menu(
        pp.OperationResult(
            "status",
            (),
            (),
            {"ca": True},
            v2_statuses={"ca": False},
        ),
        selected=0,
    )
    assert "PROGRAMMING PROMPTS" in menu
    assert "1 toggle V1" in menu
    assert "2 toggle V2" in menu
    assert "HARNESS NAME        | V1 (ORIGINAL) | V2" in menu
    assert "> ca   Codex" in menu
    assert "\r\n" in menu
