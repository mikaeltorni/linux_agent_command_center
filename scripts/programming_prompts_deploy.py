"""Focused sibling module of programming_prompts.py (programming_prompts_deploy).
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from pathlib import Path




def _skill_deployment_current(
    harness: HarnessSpec, home: Path, skill: SkillSpec, source: Path,
) -> bool:
    """Verify every managed surface, including all registered Codex accounts.

    Selection remains independent of deployment so re-enabling repairs stale
    files. The check command additionally requires current source content.
    """
    try:
        source_text = source.read_text(encoding="utf-8")
        builder = _instruction_builder(prompts_root(home))
        key = skill.marker_start.removeprefix("<!-- programming-prompts:").removesuffix(":start -->")
        start, end = builder.Instruction(key, "").markers()
        section = builder.policy_section(builder.Instruction(key, source_text, str(source.resolve())))
        block = f"{start}\n{section}\n{end}"
        for path in harness.instruction_paths(home):
            if block not in path.read_text(encoding="utf-8"):
                logger.warning("stale skill instruction skill=%s path=%s", skill.key, path)
                return False
        for target in harness.skill_paths(home, skill.family, skill.skill_name):
            path = target / "SKILL.md"
            if path.read_text(encoding="utf-8") != source_text:
                logger.warning("stale native skill skill=%s path=%s", skill.key, path)
                return False
    except (OSError, UnicodeError) as exc:
        logger.warning("skill deployment unreadable skill=%s error=%s", skill.key, exc)
        return False
    return True


def annotate_prompt_with_selected_skills(
    prompt: str,
    harness_name: str,
    *,
    home: Path | None = None,
    settings_path: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Return the user prompt unchanged; policies are global instance files."""
    return prompt
