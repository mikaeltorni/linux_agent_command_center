"""Saved public snapshot checks; execution is left to the operator."""

from pathlib import Path

import programming_prompts as pp
import pytest


def test_snapshot_preserves_selection_and_user_content(tmp_path):
    """Render the selected policy body while preserving personal instructions.

    Parameters: tmp_path - isolated source and target home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    root = tmp_path / "prompts"
    source = root / "programming_prompt_rewritten_with_evals/prompts/programming-skills/docs/SKILL.md"
    source.parent.mkdir(parents=True)
    source.write_text("Document the fixture program.\n", encoding="utf-8")
    env = {"PROGRAMMING_PROMPTS_DIR": str(root)}
    settings = {}
    skills = pp.discover_skill_specs("v2", home=tmp_path, settings=settings, environ=env)
    chosen = next(skill for skill in skills if skill.skill_name == "docs")
    pp._set_configured_skill_status(settings, chosen, "ca", True)
    target = tmp_path / ".codex/AGENTS.md"
    target.parent.mkdir()
    target.write_text("Personal policy.\n")
    pp.save_instruction_snapshot(pp.HARNESS_BY_NAME["ca"], tmp_path, settings, {"v2": skills}, environ=env)
    text = target.read_text()
    assert "Personal policy." in text
    assert "Document the fixture program." in text
    assert "programming-prompts:v2:docs:start" in text
    assert "programming-prompts:v2:commits:start" not in text
    print(None)


@pytest.mark.parametrize("harness", ["ca", "cca"])
@pytest.mark.parametrize(
    ("family", "selected_key", "other_key"),
    [("original", "docs", "v2:docs"), ("v2", "v2:docs", "docs")],
)
def test_configuration_rebuilds_global_file_without_prompt_annotation(tmp_path, harness, family, selected_key, other_key):
    """Keep same-name original and V2 policies independent through configuration.

    Parameters: tmp_path - isolated policy catalog and home; harness - launcher
        family; family - selected policy generation; selected_key - expected
        snapshot key; other_key - disabled snapshot key.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}, harness={harness}, family={family}, selected_key={selected_key}, other_key={other_key}")
    root = tmp_path / "prompts"
    original = root / "skills/docs/SKILL.md"
    rewritten = root / "programming_prompt_rewritten_with_evals/prompts/programming-skills/docs/SKILL.md"
    original.parent.mkdir(parents=True)
    rewritten.parent.mkdir(parents=True)
    original.write_text("# Original documentation fixture\n", encoding="utf-8")
    rewritten.write_text("# V2 documentation fixture\n", encoding="utf-8")
    env = {"PROGRAMMING_PROMPTS_DIR": str(root)}
    kwargs = dict(home=tmp_path, settings_path=tmp_path / "settings.json", environ=env,
                  selectors=[harness], version=family, skill_selectors=["docs"])
    pp.apply_action("enable", **kwargs)
    target = tmp_path / (".codex/AGENTS.md" if harness == "ca" else ".claude/CLAUDE.md")
    enabled_text = target.read_text(encoding="utf-8")
    assert "# Global agent instructions" in enabled_text
    assert f"## Policy: {selected_key}\n" in enabled_text
    assert f"## Policy: {other_key}\n" not in enabled_text
    status = pp.apply_action("status", **kwargs)
    other_family = "original" if family == "v2" else "v2"
    assert status.skill_statuses(family)["docs"][harness] is True
    assert status.skill_statuses(other_family)["docs"][harness] is False
    pp.apply_action("rebuild", **kwargs)
    assert target.read_text(encoding="utf-8") == enabled_text
    pp.apply_action("disable", **kwargs)
    assert not target.exists()
    assert pp.annotate_prompt_with_selected_skills("Fix a quoted input", harness) == "Fix a quoted input"
    print(None)


def test_snapshot_updates_all_registered_accounts_and_their_budget(tmp_path):
    import json
    import tomllib

    root = Path.home() / "projects/programming_prompts"
    env = {"PROGRAMMING_PROMPTS_DIR": str(root)}
    registry = tmp_path / ".local/state/codex-agent-tracker/codex-instances.json"
    registry.parent.mkdir(parents=True)
    homes = [tmp_path / ".codex", tmp_path / ".codex-account-2", tmp_path / ".codex-account-3"]
    registry.write_text(json.dumps({"instances": [{"id": index, "home": str(home)} for index, home in enumerate(homes, 1)]}))
    pp.apply_action("enable", home=tmp_path, settings_path=tmp_path / "settings.json", environ=env,
                    selectors=["ca"], version="v2", skill_selectors=["docs"])
    for home in homes:
        assert "## Policy: v2:docs" in (home / "AGENTS.md").read_text()
        assert tomllib.loads((home / "config.toml").read_text())["project_doc_max_bytes"] >= 1048576
