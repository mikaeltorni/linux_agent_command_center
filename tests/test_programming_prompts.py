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
    source = root / "skills" / "general-programming-guidelines" / "SKILL.md"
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


def _write_dynamic_v2_sources(root: Path, names=("srp", "logging", "worktree")) -> Path:
    """Create several rewrite-branch skills for discovery tests."""
    skill_root = root / "programming_prompt_rewritten_with_evals" / "prompts" / "programming-skills"
    for name in names:
        source = skill_root / name / "SKILL.md"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(
            f"---\nname: {name}\ndescription: dynamic test skill\n---\n# {name}\n",
            encoding="utf-8",
        )
    return skill_root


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


def test_both_discovers_and_installs_every_current_v2_skill(tmp_path: Path):
    """The both option combines original and every currently discovered V2 skill."""
    prompts = tmp_path / "prompts"
    original = _write_source(prompts)
    v2_root = _write_dynamic_v2_sources(prompts)
    home = tmp_path / "home"
    environ = {"PROGRAMMING_PROMPTS_DIR": str(prompts)}

    result = _apply(
        "enable",
        home,
        original,
        selectors=["ca"],
        both=True,
        environ=environ,
    )

    assert (home / ".codex" / "skills" / pp.SKILL_NAME).is_symlink()
    for name in ("srp", "logging", "worktree"):
        assert (home / ".codex" / "skills" / name).is_symlink()
        assert result.skill_statuses("v2")[name]["ca"] is True
    assert result.statuses["ca"] is True
    assert result.v2_statuses["ca"] is True
    assert {skill.skill_name for skill in result.skills_by_family["v2"]} == {
        "srp",
        "logging",
        "worktree",
    }
    assert v2_root.is_dir()


def test_per_skill_selection_leaves_other_discovered_skills_disabled(tmp_path: Path):
    """A repeatable skill selector changes only the named V2 skills."""
    prompts = tmp_path / "prompts"
    _write_dynamic_v2_sources(prompts, names=("srp", "logging"))
    home = tmp_path / "home"

    result = _apply(
        "enable",
        home,
        None,
        selectors=["ca"],
        version="v2",
        skill_selectors=["srp"],
        environ={"PROGRAMMING_PROMPTS_DIR": str(prompts)},
    )

    assert (home / ".codex" / "skills" / "srp").is_symlink()
    assert not (home / ".codex" / "skills" / "logging").exists()
    assert result.skill_statuses("v2")["srp"]["ca"] is True
    assert result.skill_statuses("v2")["logging"]["ca"] is False


def test_manual_skill_registration_is_loaded_from_settings(tmp_path: Path):
    """A config entry can add a skill outside the discovered source roots."""
    prompts = tmp_path / "prompts"
    custom = tmp_path / "custom" / "review/SKILL.md"
    custom.parent.mkdir(parents=True)
    custom.write_text("---\nname: review\n---\n# Review\n", encoding="utf-8")
    home = tmp_path / "home"
    settings = home / "settings.json"
    settings.parent.mkdir()
    settings.write_text(
        json.dumps(
            {
                "programming_prompts": {
                    "skills": {
                        "v2": {
                            "review": {
                                "source": str(custom),
                                "enabled": {"ca": True},
                            }
                        }
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    result = _apply(
        "status",
        home,
        prompts,
        version="v2",
        environ={"PROGRAMMING_PROMPTS_DIR": str(prompts)},
    )

    assert result.skill_statuses("v2")["review"]["ca"] is True
    assert pp.selected_skill_names(
        "ca",
        home=home,
        settings_path=settings,
        environ={"PROGRAMMING_PROMPTS_DIR": str(prompts)},
    ) == ("review",)


@pytest.mark.parametrize("harness_name", pp.HARNESS_NAMES)
@pytest.mark.parametrize("prompt", ["", "  ", "/goal inspect the repository", "/goal\nfix the bug\nkeep the details"])
def test_prompt_annotation_preserves_user_text_for_every_harness(tmp_path, harness_name, prompt):
    """Global policy loading never adds skill commands or rewrites user text."""
    assert pp.annotate_prompt_with_selected_skills(
        prompt, harness_name, home=tmp_path, settings_path=tmp_path / "settings.json",
    ) == prompt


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

    source_root = tmp_path / "prompts"
    _write_source(source_root)
    override = pp.codex_skill_config_override(
        "ca",
        settings_path=settings,
        home=tmp_path / "home",
        environ={"PROGRAMMING_PROMPTS_DIR": str(source_root)},
    )

    assert override is not None
    assert override.startswith("skills.config=")
    assert 'name="general-programming-guidelines",enabled=false' in override
    assert 'name="general-programming-guidelines",enabled=false' in override


def test_enabled_or_unconfigured_codex_harness_has_no_runtime_filter(tmp_path: Path):
    """Only an explicit per-harness disable adds the Codex skill override."""
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps({"programming_prompts": {"ca": True, "oa": False}}),
        encoding="utf-8",
    )

    source_root = tmp_path / "prompts"
    _write_source(source_root)
    environ = {"PROGRAMMING_PROMPTS_DIR": str(source_root)}
    assert pp.codex_skill_config_override("ca", settings_path=settings, home=tmp_path / "home", environ=environ) is None
    assert pp.codex_skill_config_override("oa", settings_path=settings, home=tmp_path / "home", environ=environ) is not None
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

    source_root = tmp_path / "prompts"
    _write_source(source_root)
    _write_dynamic_v2_sources(source_root)
    override = pp.codex_skill_config_override(
        "ca",
        settings_path=settings,
        home=tmp_path / "home",
        environ={"PROGRAMMING_PROMPTS_DIR": str(source_root)},
    )

    assert override == (
        'skills.config=[{name="logging",enabled=false},{name="srp",enabled=false},'
        '{name="worktree",enabled=false}]'
    )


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
        environ={"ACC_PP_CA": "disable"},
    )

    assert result.env_overrides == ("ACC_PP_CA=disable",)
    assert result.statuses["ca"] is False


def _load_tracker():
    """Import the ``acc`` dispatcher module for parser and menu assertions."""
    tracker_path = Path(__file__).resolve().parent.parent / "scripts" / "codex-agent-tracker"
    sys.path.insert(0, str(tracker_path.parent))
    loader = SourceFileLoader("programming_prompt_parser_tracker", str(tracker_path))
    spec = importlib.util.spec_from_loader("programming_prompt_parser_tracker", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tracker)
    return tracker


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

    both_args = tracker.parse_args(["pp", "enable", "--both", "--skill", "srp,logging", "-ca"])
    assert both_args.both is True
    assert both_args.skill_selectors == ["srp,logging"]
    assert both_args.harnesses == ["ca"]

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


def _write_linux_source(root: Path) -> Path:
    source = (
        root
        / "plugins"
        / "linux-desktop-configuration"
        / "skills"
        / "linux-configuration"
        / "SKILL.md"
    )
    source.parent.mkdir(parents=True)
    source.write_text(
        "---\n"
        "name: linux-configuration\n"
        "description: Mandatory Linux desktop configuration rules\n"
        "---\n"
        "# Linux Desktop Configuration Guidelines\n",
        encoding="utf-8",
    )
    return source


def test_linux_family_is_independent_of_the_programming_prompt(tmp_path: Path):
    """Linux rules install their own block and status without touching V1/V2."""
    original = _write_source(tmp_path)
    linux = _write_linux_source(tmp_path)
    home = tmp_path / "home"

    _apply("enable", home, original, selectors=["ca"])
    result = _apply("enable", home, linux, selectors=["ca"], version="linux")

    agents = (home / ".codex" / "AGENTS.md").read_text(encoding="utf-8")
    assert pp.MARKER_START in agents
    assert pp.LINUX_MARKER_START in agents
    assert (home / ".codex" / "skills" / pp.LINUX_SKILL_NAME).is_symlink()
    assert result.statuses["ca"] is True
    assert result.version_statuses("linux")["ca"] is True
    assert "enabled (LINUX)" in result.render()

    disabled = _apply("disable", home, linux, selectors=["ca"], version="linux")
    agents = (home / ".codex" / "AGENTS.md").read_text(encoding="utf-8")
    assert pp.LINUX_MARKER_START not in agents
    assert pp.MARKER_START in agents
    assert disabled.statuses["ca"] is True
    assert disabled.version_statuses("linux")["ca"] is False


def test_cursor_harness_writes_an_always_apply_global_rule(tmp_path: Path):
    """Cursor gets a home-level ``.mdc`` rule and no skill directory."""
    linux = _write_linux_source(tmp_path)
    home = tmp_path / "home"

    _apply("enable", home, linux, selectors=["cu"], version="linux")

    rule = home / ".cursor" / "rules" / pp.CURSOR_RULE_NAME
    text = rule.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    assert "alwaysApply: true" in text
    assert pp.LINUX_MARKER_START in text
    assert not (home / ".cursor" / "skills").exists()
    # The harness home itself must never be treated as a skill payload.
    assert pp.HARNESS_BY_NAME["cu"].skill_paths(home, "linux") == ()

    _apply("disable", home, linux, selectors=["cu"], version="linux")
    assert not rule.exists()


def test_linux_environment_control_uses_its_own_namespace(tmp_path: Path):
    """``ACC_PP_LINUX_<HARNESS>`` selects harnesses for the Linux family only."""
    linux = _write_linux_source(tmp_path)
    home = tmp_path / "home"

    result = _apply(
        "enable",
        home,
        linux,
        version="linux",
        environ={"ACC_PP_LINUX_CA": "1", "PROGRAMMING_PROMPTS_DIR": str(tmp_path)},
    )

    assert result.version_statuses("linux")["ca"] is True
    assert result.version_statuses("linux")["cca"] is False
    assert "ACC_PP_LINUX_CA=1" in result.env_overrides


def test_disabled_linux_family_filters_its_codex_skill(tmp_path: Path):
    """A disabled Linux family switches its catalog names off for Codex."""
    linux = _write_linux_source(tmp_path)
    home = tmp_path / "home"

    _apply("disable", home, linux, selectors=["ca"], version="linux")
    override = pp.codex_skill_config_override("ca", settings_path=home / "settings.json")

    assert override is not None
    assert 'name="linux-configuration",enabled=false' in override
    assert "general-programming-guidelines" not in override


def test_dispatcher_accepts_the_linux_family_selector():
    """``acc pp enable -linux`` targets the Linux family and renders in the menu."""
    tracker = _load_tracker()

    args = tracker.parse_args(["pp", "enable", "-linux", "-cu"])
    assert args.action == "enable"
    assert args.linux is True
    assert args.harnesses == ["cu"]

    menu = tracker._render_programming_prompt_menu(
        pp.OperationResult(
            "status",
            (),
            (),
            {"ca": True},
            v2_statuses={"ca": False},
            statuses_by_version={"original": {"ca": True}, "v2": {}, "linux": {"ca": True}},
        ),
        selected=0,
    )
    assert "3 toggle LINUX" in menu
    assert "| LINUX" in menu


def _in_use_setup(tmp_path: Path, *, names=("commits", "srp")) -> tuple[Path, dict]:
    """Build a checkout plus discovery environment for skill-usage tests.

    Args:
        tmp_path: Pytest temporary directory acting as the prompts checkout.
        names: V2 skill directories to create below the checkout.

    Returns:
        The target home and an environment mapping pointing discovery at the
        checkout, so no explicit ``source`` override is needed.
    """
    _write_source(tmp_path)
    _write_dynamic_v2_sources(tmp_path, names=names)
    return tmp_path / "home", {"PROGRAMMING_PROMPTS_DIR": str(tmp_path)}


def test_skill_in_use_reports_the_harnesses_that_currently_load_it(tmp_path: Path):
    """``skill_in_use`` answers the "may I update this skill?" question."""
    home, environ = _in_use_setup(tmp_path)
    settings = home / "settings.json"
    pp.apply_action(
        "enable",
        home=home,
        settings_path=settings,
        environ=environ,
        version="v2",
        skill_selectors=["commits"],
        selectors=["ca", "cca"],
    )

    assert pp.skill_in_use(
        "commits", home=home, settings_path=settings, environ=environ
    ) == (True, ("ca", "cca"))
    assert pp.skill_in_use(
        "srp", home=home, settings_path=settings, environ=environ
    ) == (False, ())


def test_skill_in_use_accepts_family_qualified_selectors(tmp_path: Path):
    """A ``family:name`` selector resolves the same way ``--skill`` does."""
    home, environ = _in_use_setup(tmp_path, names=("commits",))
    settings = home / "settings.json"
    pp.apply_action(
        "enable",
        home=home,
        settings_path=settings,
        environ=environ,
        version="v2",
        skill_selectors=["commits"],
        selectors=["ga"],
    )

    assert pp.skill_in_use(
        "v2:commits", home=home, settings_path=settings, environ=environ
    ) == (True, ("ga",))


def test_skill_in_use_can_be_narrowed_to_specific_harnesses(tmp_path: Path):
    """Callers that only care about one harness get that harness's answer."""
    home, environ = _in_use_setup(tmp_path, names=("commits",))
    settings = home / "settings.json"
    pp.apply_action(
        "enable",
        home=home,
        settings_path=settings,
        environ=environ,
        version="v2",
        skill_selectors=["commits"],
        selectors=["ca"],
    )

    assert pp.skill_in_use(
        "commits", harnesses=["ca"], home=home, settings_path=settings, environ=environ
    ) == (True, ("ca",))
    assert pp.skill_in_use(
        "commits", harnesses=["cca"], home=home, settings_path=settings, environ=environ
    ) == (False, ())


def test_skill_in_use_rejects_an_unknown_skill(tmp_path: Path):
    """An unknown name is an error, never a silent "not in use"."""
    home, environ = _in_use_setup(tmp_path, names=("commits",))

    with pytest.raises(pp.ProgrammingPromptError):
        pp.skill_in_use(
            "no-such-skill",
            home=home,
            settings_path=home / "settings.json",
            environ=environ,
        )


def test_reapply_refreshes_owned_copy_and_preserves_unmanaged_files(tmp_path):
    """A copied skill follows source updates while unrelated files survive."""
    source = _write_source(tmp_path / 'prompts')
    home = tmp_path / 'home'
    _apply('enable', home, source, selectors=['cca'])
    target = home / '.claude/skills/general-programming-guidelines'
    extra = target / 'user-note.txt'
    extra.write_text('keep')
    source.write_text(source.read_text() + '\nUpdated guidance.\n')
    _apply('enable', home, source, selectors=['cca'])
    assert (target / 'SKILL.md').read_bytes() == source.read_bytes()
    assert extra.read_text() == 'keep'
    (target / 'SKILL.md').write_text('User-owned replacement')
    before = (home / '.claude/CLAUDE.md').read_text()
    source.write_text(source.read_text() + '\nAnother revision.\n')
    with pytest.raises(pp.ProgrammingPromptError, match='unmanaged'):
        _apply('enable', home, source, selectors=['cca'])
    assert (home / '.claude/CLAUDE.md').read_text() == before


def test_codex_selector_updates_registered_accounts_and_shared_skills(tmp_path):
    """Account homes participate in enable, source refresh, and disable."""
    source = _write_source(tmp_path / 'prompts')
    home = tmp_path / 'home'
    account = home / '.codex-account-2'
    registry = home / '.local/state/codex-agent-tracker/codex-instances.json'
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({'instances': [{'id': 2, 'home': str(account)}]}))
    _apply('enable', home, source, selectors=['ca'])
    assert (account / 'AGENTS.md').is_file()
    assert (home / '.agents/skills/general-programming-guidelines/SKILL.md').read_bytes() == source.read_bytes()
    source.write_text(source.read_text() + '\nNew revision\n')
    _apply('enable', home, source, selectors=['ca'])
    assert 'New revision' in (account / 'AGENTS.md').read_text()
    _apply('disable', home, source, selectors=['ca'])
    assert not (account / 'skills/general-programming-guidelines').exists()


@pytest.mark.parametrize("damage", ["missing_account_skill", "missing_account_block", "stale_source", "broken_link"])
def test_skill_in_use_requires_current_deployment_in_every_account(tmp_path, damage):
    """Persisted selection cannot hide missing or stale account deployment."""
    home, environ = _in_use_setup(tmp_path, names=("worktree",))
    account = home / '.codex-account-2'
    registry = home / '.local/state/codex-agent-tracker/codex-instances.json'
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({'instances': [{'id': 2, 'home': str(account)}]}))
    kwargs = dict(home=home, settings_path=home / 'settings.json', environ=environ)
    pp.apply_action('enable', version='v2', skill_selectors=['worktree'], selectors=['ca'], **kwargs)
    target = account / 'skills/worktree'
    source = target.resolve() / 'SKILL.md'
    if damage == 'missing_account_skill':
        target.unlink()
    elif damage == 'missing_account_block':
        (account / 'AGENTS.md').write_text('Personal instructions\n')
    elif damage == 'stale_source':
        source.write_text(source.read_text() + '\nNew worktree policy\n')
    else:
        target.unlink()
        target.symlink_to(home / 'missing')
    assert pp.skill_in_use('worktree', harnesses=['ca'], **kwargs) == (False, ())
    if damage == 'broken_link':
        target.unlink()  # Do not claim ownership of an arbitrary replacement.
    pp.apply_action('enable', version='v2', skill_selectors=['worktree'], selectors=['ca'], **kwargs)
    assert pp.skill_in_use('worktree', harnesses=['ca'], **kwargs) == (True, ('ca',))


@pytest.mark.parametrize("prompt", ["", "  ", "/goal inspect files"])
def test_prompt_activation_leaves_unselected_and_empty_prompts_unchanged(tmp_path, prompt):
    """Read-first text must not activate disabled skills or empty launches."""
    home = tmp_path / "home"
    source = _write_source(tmp_path / "prompts")
    _apply("disable", home, source, selectors=["ca"])
    assert pp.annotate_prompt_with_selected_skills(
        prompt, "ca", home=home, settings_path=home / "settings.json",
    ) == prompt


def test_retired_generic_cleanup_survives_deleted_source(tmp_path):
    """Retire all managed harness payloads after the source is removed."""
    root = tmp_path / "prompts"
    source = _write_source(root)
    home = tmp_path / "home"
    settings = home / "settings.json"
    env = {"PROGRAMMING_PROMPTS_DIR": str(root)}
    pp.apply_action("enable", home=home, settings_path=settings, environ=env,
                    skill_selectors=("general-programming-guidelines",))
    source.unlink()
    result = pp.apply_action("disable", home=home, settings_path=settings,
                             environ=env,
                             skill_selectors=("general-programming-guidelines",))
    assert result.changed == pp.HARNESS_NAMES
    for harness in pp.HARNESS_SPECS:
        for path in harness.skill_paths(home):
            assert not path.exists() and not path.is_symlink()
        for path in harness.instruction_paths(home):
            assert not path.exists() or pp.MARKER_START not in path.read_text()
    assert all(not value for value in result.skill_statuses("original")[pp.SKILL_NAME].values())


def test_retired_generic_cleanup_without_source_or_settings(tmp_path):
    """A fresh installer can request retirement even with no skill catalog."""
    home = tmp_path / "home"
    home.mkdir()
    instruction = home / ".claude/CLAUDE.md"
    instruction.parent.mkdir()
    body = "---\nname: general-programming-guidelines\n---\nOld managed rules"
    instruction.write_text(f"Keep this\n{pp.MARKER_START}\n{body}\n{pp.MARKER_END}\n")
    installed = home / ".claude/skills/general-programming-guidelines"
    installed.mkdir(parents=True)
    (installed / "SKILL.md").write_text(body)
    env = {"PROGRAMMING_PROMPTS_DIR": str(tmp_path / "deleted-checkout")}
    for _ in range(2):
        pp.apply_action("disable", home=home, settings_path=home / "settings.json",
                        environ=env, skill_selectors=(pp.SKILL_NAME,))
    assert instruction.read_text().strip() == "Keep this"
    assert not installed.exists()


def test_retired_cleanup_preserves_modified_native_skill(tmp_path):
    """A stale managed block cannot authorize deletion of custom skill content."""
    home = tmp_path / "home"
    instruction = home / ".claude/CLAUDE.md"
    instruction.parent.mkdir(parents=True)
    instruction.write_text(f"{pp.MARKER_START}\nOriginal body\n{pp.MARKER_END}\n")
    installed = home / ".claude/skills/general-programming-guidelines/SKILL.md"
    installed.parent.mkdir(parents=True)
    installed.write_text("User customized skill")
    pp.apply_action("disable", home=home, settings_path=home / "settings.json",
                    environ={"PROGRAMMING_PROMPTS_DIR": str(tmp_path / "gone")},
                    skill_selectors=(pp.SKILL_NAME,))
    assert installed.read_text() == "User customized skill"


def test_explicit_v2_baseline_does_not_require_an_original_selection(tmp_path):
    """A qualified baseline can select only V2 even when both families are allowed."""
    root = tmp_path / "prompts"
    _write_dynamic_v2_sources(root, names=("testing", "docs"))
    home = tmp_path / "home"
    result = pp.apply_action("enable", home=home, settings_path=home / "settings.json",
                             environ={"PROGRAMMING_PROMPTS_DIR": str(root)},
                             both=True, skill_selectors=("v2:testing", "v2:docs"))
    assert all(result.skill_statuses("v2")["testing"].values())
    assert all(result.skill_statuses("v2")["docs"].values())
    assert not result.skills_by_family["original"]


def test_vibe_global_workflow_starts_before_investigation(tmp_path: Path):
    """Check the Vibe startup instruction follows workflow selection and rebuilds.

    Parameters: tmp_path - isolated policy catalog, home, and ACC settings.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    prompts = tmp_path / "prompts"
    original = prompts / "skills/workflow/SKILL.md"
    original.parent.mkdir(parents=True)
    original.write_text("# Original workflow\n", encoding="utf-8")
    _write_dynamic_v2_sources(prompts, ("commenting", "workflow"))
    home = tmp_path / "home"
    vibe_file = home / ".vibe/AGENTS.md"
    codex_file = home / ".codex/AGENTS.md"
    options = {
        "home": home,
        "settings_path": home / "settings.json",
        "selectors": ["va", "ca"],
        "environ": {"PROGRAMMING_PROMPTS_DIR": str(prompts)},
    }
    start = "## Policy: vibe-workflow-startup\n"
    pp.apply_action("enable", version="v2", skill_selectors=["commenting"], **options)
    assert start not in vibe_file.read_text(encoding="utf-8")

    for version in ("original", "v2"):
        pp.apply_action("enable", version=version, skill_selectors=["workflow"], **options)
        current = vibe_file.read_text(encoding="utf-8")
        lead = current.index(start)
        first_workflow = current.index(f"## Policy: {'v2:' if version == 'v2' else ''}workflow\n")
        assert lead < current.index("ACC_WORKFLOW_FILE", lead)
        assert current.index("Follow the selected workflow's startup order", lead) < first_workflow
        assert current.index("when ACC reports an overdue workflow checkpoint", lead) < first_workflow
        assert current.index("Leave unverified steps pending", lead) < first_workflow
        assert current.count(start) == 1
        assert start not in codex_file.read_text(encoding="utf-8")
    pp.apply_action("rebuild", **options)
    assert vibe_file.read_text(encoding="utf-8") == current

    pp.apply_action("disable", version="original", skill_selectors=["workflow"], **options)
    assert start in vibe_file.read_text(encoding="utf-8")
    pp.apply_action("disable", version="v2", skill_selectors=["workflow"], **options)
    current = vibe_file.read_text(encoding="utf-8")
    assert start not in current
    assert "## Policy: v2:commenting" in current
    print(None)


def test_antigravity_workflow_and_skills_use_native_paths(tmp_path: Path):
    """Enable and verify Antigravity's global instructions and skill discovery.

    Parameters: tmp_path - isolated prompt checkout and target home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    prompts = tmp_path / "prompts"
    _write_dynamic_v2_sources(prompts, ("commenting", "workflow"))
    home = tmp_path / "home"
    options = {
        "home": home,
        "settings_path": home / "settings.json",
        "selectors": ["aa"],
        "environ": {"PROGRAMMING_PROMPTS_DIR": str(prompts)},
    }
    pp.apply_action("enable", version="v2", skill_selectors=["workflow", "commenting"], **options)
    config = home / ".gemini/config"
    rules = (config / "AGENTS.md").read_text(encoding="utf-8")
    assert "## Policy: v2:workflow" in rules
    assert "## Policy: v2:commenting" in rules
    for name in ("workflow", "commenting"):
        assert (config / "skills" / name / "SKILL.md").is_file()
    print(None)


def test_workflow_native_instructions_record_actual_worktree_edits(tmp_path):
    """Apply and remove the attribution contract with workflow selection.

    Parameters: tmp_path - isolated harness homes and policy catalog.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    prompts = tmp_path / "prompts"
    _write_dynamic_v2_sources(prompts, ("commenting", "workflow"))
    home = tmp_path / "home"
    options = dict(
        home=home, settings_path=home / "settings.json",
        selectors=["ca", "cca", "va", "aa"],
        environ={"PROGRAMMING_PROMPTS_DIR": str(prompts)},
    )
    pp.apply_action("enable", version="v2", skill_selectors=["workflow", "commenting"], **options)
    paths = (".codex/AGENTS.md", ".claude/CLAUDE.md", ".vibe/AGENTS.md", ".gemini/config/AGENTS.md")
    for path in paths:
        text = (home / path).read_text()
        assert "## Policy: session-review-edits" in text
        assert "## Edited worktrees" in text and "after you first edit project files" in text
        assert "- `/absolute/worktree/root` | repository/feature" in text
        assert "each repository" in text
    pp.apply_action("rebuild", **options)
    assert all((home / path).read_text().count("## Policy: session-review-edits") == 1 for path in paths)
    pp.apply_action("disable", version="v2", skill_selectors=["workflow"], **options)
    assert all("## Policy: session-review-edits" not in (home / path).read_text() for path in paths)
    print(None)


def test_antigravity_review_edits_precedes_skill_bodies(tmp_path):
    """Place session-review-edits ahead of skill policies so Antigravity truncation keeps it.

    Parameters: tmp_path - isolated harness home and prompt catalog.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    prompts = tmp_path / "prompts"
    _write_dynamic_v2_sources(prompts, ("commenting", "workflow"))
    home = tmp_path / "home"
    pp.apply_action(
        "enable",
        version="v2",
        skill_selectors=["workflow", "commenting"],
        home=home,
        settings_path=home / "settings.json",
        selectors=["aa"],
        environ={"PROGRAMMING_PROMPTS_DIR": str(prompts)},
    )
    text = (home / ".gemini/config/AGENTS.md").read_text(encoding="utf-8")
    startup_pos = text.index("## Policy: antigravity-workflow-startup")
    review_pos = text.index("## Policy: session-review-edits")
    commenting_pos = text.index("## Policy: v2:commenting")
    assert startup_pos < review_pos < commenting_pos
    print(None)


def test_claude_workflow_startup_precedes_review_and_skills(tmp_path):
    """Add claude-workflow-startup ahead of review and skill blocks when workflow is enabled.

    Parameters: tmp_path - isolated harness home and prompt catalog.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    prompts = tmp_path / "prompts"
    original = prompts / "skills/workflow/SKILL.md"
    original.parent.mkdir(parents=True)
    original.write_text("# Original workflow\n", encoding="utf-8")
    _write_dynamic_v2_sources(prompts, ("commenting", "workflow"))
    home = tmp_path / "home"
    claude_file = home / ".claude/CLAUDE.md"
    options = {
        "home": home,
        "settings_path": home / "settings.json",
        "selectors": ["cca"],
        "environ": {"PROGRAMMING_PROMPTS_DIR": str(prompts)},
    }
    start = "## Policy: claude-workflow-startup"
    pp.apply_action("enable", version="v2", skill_selectors=["commenting"], **options)
    assert start not in claude_file.read_text(encoding="utf-8")

    for version in ("original", "v2"):
        pp.apply_action("enable", version=version, skill_selectors=["workflow"], **options)
        current = claude_file.read_text(encoding="utf-8")
        startup_pos = current.index(start)
        review_pos = current.index("## Policy: session-review-edits")
        commenting_pos = current.index("## Policy: v2:commenting")
        assert startup_pos < review_pos < commenting_pos
        assert "ACC_WORKFLOW_FILE" in current[startup_pos:review_pos]
        assert current.count(start) == 1
        pp.apply_action("rebuild", **options)
        assert claude_file.read_text(encoding="utf-8").count(start) == 1
        pp.apply_action("disable", version=version, skill_selectors=["workflow"], **options)
        assert start not in claude_file.read_text(encoding="utf-8")
    print(None)


def test_isolated_home_ignores_inherited_real_home_overrides(tmp_path, monkeypatch):
    """Isolated HOME runs must not clobber real-home CLAUDE/Codex/Grok/Vibe files via inherited env vars.

    Parameters: tmp_path - isolated test directories; monkeypatch - pytest env/attribute patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    prompts = tmp_path / "prompts"
    _write_dynamic_v2_sources(prompts, ("testing", "workflow"))
    builder_src = Path.home() / "projects/programming_prompts/scripts/global_instructions.py"
    builder_dst = prompts / "scripts/global_instructions.py"
    builder_dst.parent.mkdir(parents=True, exist_ok=True)
    builder_dst.write_text(builder_src.read_text(encoding="utf-8"), encoding="utf-8")
    real_home = tmp_path / "real_home"
    isolated_home = tmp_path / "isolated_home"
    custom_dir = tmp_path / "explicit_custom_claude"
    (real_home / ".claude").mkdir(parents=True)
    (real_home / ".codex").mkdir(parents=True)
    (real_home / ".grok").mkdir(parents=True)
    (real_home / ".vibe").mkdir(parents=True)
    live_claude_md = real_home / ".claude/CLAUDE.md"
    live_codex_md = real_home / ".codex/AGENTS.md"
    live_grok_md = real_home / ".grok/AGENTS.md"
    live_vibe_md = real_home / ".vibe/AGENTS.md"
    live_claude_md.write_text("# Live user CLAUDE.md\n", encoding="utf-8")
    live_codex_md.write_text("# Live user Codex AGENTS.md\n", encoding="utf-8")
    live_grok_md.write_text("# Live user Grok AGENTS.md\n", encoding="utf-8")
    live_vibe_md.write_text("# Live user Vibe AGENTS.md\n", encoding="utf-8")
    isolated_home.mkdir()

    monkeypatch.setattr(pp, "_process_user_home", lambda: real_home.resolve(), raising=False)
    monkeypatch.setenv("HOME", str(isolated_home))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(real_home / ".claude"))
    monkeypatch.setenv("CODEX_HOME", str(real_home / ".codex"))
    monkeypatch.setenv("GROK_HOME", str(real_home / ".grok"))
    monkeypatch.setenv("VIBE_HOME", str(real_home / ".vibe"))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(real_home / ".local/state/codex-agent-tracker"))

    pp.apply_action(
        "enable",
        version="v2",
        skill_selectors=["testing"],
        home=isolated_home,
        settings_path=isolated_home / "settings.json",
        selectors=["cca", "ca", "ga", "va"],
        environ={"PROGRAMMING_PROMPTS_DIR": str(prompts)},
    )

    assert live_claude_md.read_text(encoding="utf-8") == "# Live user CLAUDE.md\n"
    assert live_codex_md.read_text(encoding="utf-8") == "# Live user Codex AGENTS.md\n"
    assert live_grok_md.read_text(encoding="utf-8") == "# Live user Grok AGENTS.md\n"
    assert live_vibe_md.read_text(encoding="utf-8") == "# Live user Vibe AGENTS.md\n"
    assert (isolated_home / ".claude/CLAUDE.md").is_file()
    assert (isolated_home / ".vibe/AGENTS.md").is_file()

    # An explicit override outside real_home (e.g. a dedicated test dir) still applies.
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(custom_dir))
    pp.apply_action(
        "enable",
        version="v2",
        skill_selectors=["workflow"],
        home=isolated_home,
        settings_path=isolated_home / "settings.json",
        selectors=["cca"],
        environ={"PROGRAMMING_PROMPTS_DIR": str(prompts)},
    )
    assert (custom_dir / "CLAUDE.md").is_file()
    print(None)


def test_linux_shell_reload_precedes_skill_bodies_and_tracks_selection(tmp_path: Path):
    """Place linux-shell-reload after startup/review blocks and ahead of truncated skills.

    Parameters: tmp_path - isolated harness homes and prompt catalog.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    prompts = tmp_path / "prompts"
    _write_dynamic_v2_sources(prompts, ("commenting", "workflow"))
    _write_linux_source(prompts)
    home = tmp_path / "home"
    options = {
        "home": home,
        "settings_path": home / "settings.json",
        "selectors": ["aa", "ca", "cca"],
        "environ": {"PROGRAMMING_PROMPTS_DIR": str(prompts)},
    }
    files = {
        "aa": home / ".gemini/config/AGENTS.md",
        "ca": home / ".codex/AGENTS.md",
        "cca": home / ".claude/CLAUDE.md",
    }

    pp.apply_action("enable", version="v2", skill_selectors=["workflow", "commenting"], **options)
    for target in files.values():
        assert "## Policy: linux-shell-reload" not in target.read_text(encoding="utf-8")

    pp.apply_action("enable", version="linux", **options)
    for harness_name, target in files.items():
        text = target.read_text(encoding="utf-8")
        assert text.count("## Policy: linux-shell-reload") == 1
        review_pos = text.index("## Policy: session-review-edits")
        reload_pos = text.index("## Policy: linux-shell-reload")
        commenting_pos = text.index("## Policy: v2:commenting")
        if harness_name == "aa":
            startup_pos = text.index("## Policy: antigravity-workflow-startup")
            assert startup_pos < review_pos < reload_pos < commenting_pos
            startup_block = text[startup_pos:review_pos]
            assert "linux-configuration" in startup_block
            assert "v2:workflow" in startup_block
        elif harness_name == "cca":
            startup_pos = text.index("## Policy: claude-workflow-startup")
            assert startup_pos < review_pos < reload_pos < commenting_pos
        else:
            assert review_pos < reload_pos < commenting_pos
        assert len(text[:commenting_pos].encode("utf-8")) < 24_000
        reload_block = text[reload_pos:commenting_pos]
        assert '"$HOME/.local/bin/gnome-shell-reload"' in reload_block
        assert "beep" in reload_block.lower()
        assert "org.mtkstack.GnomeShellRestart" in reload_block
        assert "ACTIVE" in reload_block
        assert "disable-user-extensions" in reload_block

    pp.apply_action("rebuild", **options)
    for target in files.values():
        assert target.read_text(encoding="utf-8").count("## Policy: linux-shell-reload") == 1

    pp.apply_action("disable", version="linux", **options)
    for target in files.values():
        text = target.read_text(encoding="utf-8")
        assert "## Policy: linux-shell-reload" not in text
        assert "## Policy: v2:commenting" in text
        assert "## Policy: session-review-edits" in text
    print(None)


def test_cheap_model_delegation_startup_across_all_harnesses_and_lifecycle(tmp_path: Path):
    """Place tailored cheap-model-delegation ahead of skill bodies for all 11 harnesses.

    Parameters: tmp_path - isolated harness homes and prompt catalog.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    prompts = tmp_path / "prompts"
    _write_dynamic_v2_sources(prompts, ("commenting", "workflow", "cheap-model-delegation"))
    _write_linux_source(prompts)
    home = tmp_path / "home"
    all_harnesses = list(pp.HARNESS_NAMES)
    assert set(all_harnesses) == {
        "ca", "va", "aa", "cca", "cla", "qa", "oa", "na", "oca", "ga", "cu",
    }
    options = {
        "home": home,
        "settings_path": home / "settings.json",
        "selectors": all_harnesses,
        "environ": {"PROGRAMMING_PROMPTS_DIR": str(prompts)},
    }
    expected_tokens = {
        "ca": ("spawn_agent", "Luna", "newest available", 'reasoning_effort="low"', "fork_context=false"),
        "aa": ("newest available", "invoke_subagent", "Neon low", "medium", "high", "xhigh"),
        "cca": ("newest available", "`Agent`", 'model="haiku"', 'effort="low"'),
        "va": ("newest available", "`task`", "Mistral Nano", 'thinking="low"', "explore"),
        "ga": ("spawn_subagent", "grok-composer-2.5-fast", "grok-4.7-build-fast", 'reasoning_effort="low"'),
        "oca": (
            "newest available",
            "verified public repositories only",
            "DeepSeek Flash",
            "private repositories",
            "never use `opencode/*-free`",
            "lmstudio/",
        ),
        "cu": ("Task()", 'model="fast"', "composer-2-fast", "Explore"),
        "cla": ("subagents", "low", "directly"),
        "qa": ("multi_agent", "nvidia/nemotron-3.5-lightning", "spawn_agent", 'reasoning_effort="low"', "directly"),
        "oa": ("multi_agent", "nvidia/nemotron-3.5-lightning", "spawn_agent", 'reasoning_effort="low"', "directly"),
        "na": ("multi_agent", "nvidia/nemotron-3.5-lightning", "spawn_agent", 'reasoning_effort="low"', "directly"),
    }
    startup_headers = {
        "aa": "## Policy: antigravity-workflow-startup",
        "cca": "## Policy: claude-workflow-startup",
        "va": "## Policy: vibe-workflow-startup",
    }

    pp.apply_action("enable", version="v2", skill_selectors=["workflow", "commenting"], **options)
    pp.apply_action("enable", version="linux", **options)
    for harness_name in all_harnesses:
        for target in pp.HARNESS_BY_NAME[harness_name].instruction_paths(home):
            assert "## Policy: cheap-model-delegation" not in target.read_text(encoding="utf-8")

    pp.apply_action("enable", version="v2", skill_selectors=["cheap-model-delegation"], **options)
    start_marker = "<!-- programming-prompts:cheap-model-delegation:start -->"
    end_marker = "<!-- programming-prompts:cheap-model-delegation:end -->"
    for harness_name in all_harnesses:
        for target in pp.HARNESS_BY_NAME[harness_name].instruction_paths(home):
            text = target.read_text(encoding="utf-8")
            assert text.count("## Policy: cheap-model-delegation") == 1
            review_pos = text.index("## Policy: session-review-edits")
            reload_pos = text.index("## Policy: linux-shell-reload")
            delegation_pos = text.index("## Policy: cheap-model-delegation")
            full_skill_pos = text.index("## Policy: v2:cheap-model-delegation")
            commenting_pos = text.index("## Policy: v2:commenting")
            if harness_name in startup_headers:
                startup_pos = text.index(startup_headers[harness_name])
                assert startup_pos < review_pos < reload_pos < delegation_pos < full_skill_pos < commenting_pos
            else:
                assert review_pos < reload_pos < delegation_pos < full_skill_pos < commenting_pos
            if harness_name == "aa":
                assert len(text[:full_skill_pos].encode("utf-8")) < 24_000
                assert len(text[:commenting_pos].encode("utf-8")) < 24_000
            block = text.split(start_marker, 1)[1].split(end_marker, 1)[0]
            assert "v2:cheap-model-delegation" in block
            for token in expected_tokens[harness_name]:
                assert token in block, f"missing {token!r} for harness {harness_name}: {block}"

    pp.apply_action("rebuild", **options)
    for harness_name in all_harnesses:
        for target in pp.HARNESS_BY_NAME[harness_name].instruction_paths(home):
            assert target.read_text(encoding="utf-8").count("## Policy: cheap-model-delegation") == 1

    pp.apply_action("disable", version="v2", skill_selectors=["cheap-model-delegation"], **options)
    for harness_name in all_harnesses:
        for target in pp.HARNESS_BY_NAME[harness_name].instruction_paths(home):
            text = target.read_text(encoding="utf-8")
            assert "## Policy: cheap-model-delegation" not in text
            assert "## Policy: v2:cheap-model-delegation" not in text
            assert "## Policy: v2:commenting" in text
            assert "## Policy: session-review-edits" in text
            assert "## Policy: linux-shell-reload" in text
    print(None)


def test_cheap_model_delegation_handles_unknown_harness_and_avoids_duplicate_original_key(tmp_path: Path):
    """Return fallback guidance for unknown harnesses and avoid duplicate keys if original skill exists.

    Parameters: tmp_path - isolated harness home and prompt catalog.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    fallback = pp._cheap_model_delegation_rule("unknown-harness")
    assert "cheapest available subagent model" in fallback
    assert "low" in fallback
    assert "directly" in fallback

    prompts = tmp_path / "prompts"
    orig_skill = prompts / "skills" / "cheap-model-delegation" / "SKILL.md"
    orig_skill.parent.mkdir(parents=True)
    orig_skill.write_text(
        "---\nname: cheap-model-delegation\ndescription: original test skill\n---\n# delegation\n",
        encoding="utf-8",
    )
    _write_dynamic_v2_sources(prompts, ("cheap-model-delegation",))
    home = tmp_path / "home"
    pp.apply_action(
        "enable",
        versions=["original", "v2"],
        skill_selectors=["original:cheap-model-delegation", "v2:cheap-model-delegation"],
        home=home,
        settings_path=home / "settings.json",
        selectors=["ca"],
        environ={"PROGRAMMING_PROMPTS_DIR": str(prompts)},
    )
    text = (home / ".codex/AGENTS.md").read_text(encoding="utf-8")
    assert text.count("## Policy: cheap-model-delegation") == 1
    assert text.count("## Policy: v2:cheap-model-delegation") == 1
    print(None)
