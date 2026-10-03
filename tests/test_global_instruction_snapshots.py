"""Saved public snapshot checks; execution is left to the operator."""

from pathlib import Path

import programming_prompts as pp


def test_snapshot_preserves_selection_and_user_content(tmp_path):
    root = Path(__file__).resolve().parents[2] / "programming_prompts"
    # Linked worktrees use the explicitly configured canonical content source.
    root = Path.home() / "projects/programming_prompts" if not root.is_dir() else root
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
    assert "Document the program" in text
    assert "programming-prompts:v2:docs:start" in text
    assert "programming-prompts:v2:commits:start" not in text


def test_configuration_rebuilds_global_file_without_prompt_annotation(tmp_path):
    root = Path.home() / "projects/programming_prompts"
    env = {"PROGRAMMING_PROMPTS_DIR": str(root)}
    kwargs = dict(home=tmp_path, settings_path=tmp_path / "settings.json", environ=env,
                  selectors=["cca"], version="v2", skill_selectors=["docs"])
    pp.apply_action("enable", **kwargs)
    target = tmp_path / ".claude/CLAUDE.md"
    assert "# Global agent instructions" in target.read_text()
    assert "## Policy: v2:docs" in target.read_text()
    pp.apply_action("disable", **kwargs)
    assert not target.exists()
    assert pp.annotate_prompt_with_selected_skills("Fix a quoted input", "cca") == "Fix a quoted input"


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
