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
