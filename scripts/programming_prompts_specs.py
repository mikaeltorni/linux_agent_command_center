"""Focused sibling module of programming_prompts.py (programming_prompts_specs).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path




class ProgrammingPromptError(ValueError):
    """Raised when a prompt lifecycle operation cannot be completed safely."""


@dataclass(frozen=True)
class PromptSpec:
    """Describe one independently switchable programming-prompt family.

    Args:
        key: Version selector used by the CLI, settings, and environment.
        title: Operator-facing name printed by status reports.
        skill_name: Native skill directory and managed marker name.
        source_relative: ``SKILL.md`` path below the prompts checkout.
        marker_start: Opening managed-instruction marker.
        marker_end: Closing managed-instruction marker.
        env_prefix: Infix used by ``ACC_PP_<PREFIX><HARNESS>`` controls; the
            original prompt owns the bare ``ACC_PP_`` namespace.
    """

    key: str
    title: str
    skill_name: str
    source_relative: str
    marker_start: str
    marker_end: str
    env_prefix: str = ""
    source_root_relative: str = ""


PROMPT_SPECS: tuple[PromptSpec, ...] = (
    PromptSpec(
        "original",
        "Original prompt",
        SKILL_NAME,
        f"skills/{SKILL_NAME}/SKILL.md",
        MARKER_START,
        MARKER_END,
        source_root_relative="skills",
    ),
    PromptSpec(
        "v2",
        "Newest prompt (V2)",
        V2_SKILL_NAME,
        "programming_prompt_rewritten_with_evals/prompts/programming-skill/SKILL.md",
        V2_MARKER_START,
        V2_MARKER_END,
        "V2_",
        source_root_relative="programming_prompt_rewritten_with_evals/prompts/programming-skills",
    ),
    # The Linux desktop rules are a separate always-on family, not a competing
    # version of the programming prompt: they bind GNOME/gsettings/install.sh
    # work regardless of which programming prompt an operator prefers.
    PromptSpec(
        "linux",
        "Linux desktop configuration",
        LINUX_SKILL_NAME,
        f"plugins/linux-desktop-configuration/skills/{LINUX_SKILL_NAME}/SKILL.md",
        LINUX_MARKER_START,
        LINUX_MARKER_END,
        "LINUX_",
        source_root_relative="plugins/linux-desktop-configuration/skills",
    ),
)
PROMPT_BY_VERSION = {spec.key: spec for spec in PROMPT_SPECS}


def prompt_spec(version: str = "original") -> PromptSpec:
    """Return a prompt version or raise a clear operator-facing error."""
    normalized = (version or "original").strip().lower()
    try:
        return PROMPT_BY_VERSION[normalized]
    except KeyError as exc:
        raise ProgrammingPromptError(
            f"unknown programming prompt version: {version!r}; use "
            + ", ".join(PROMPT_BY_VERSION)
        ) from exc


@dataclass(frozen=True)
class SkillSpec:
    """Describe one independently selectable skill discovered from a checkout.

    Args:
        key: Stable family-qualified identifier used by configuration.
        family: Prompt family that owns the source layout.
        skill_name: Native skill directory/name from the source directory.
        title: Display label, normally the skill name.
        source_relative: Source ``SKILL.md`` path relative to the checkout.
        source_path: Resolved local source for checking native installations.
        marker_start: Opening managed-instruction marker.
        marker_end: Closing managed-instruction marker.
        config_names: Names that a Codex ``skills.config`` override should
            disable when this skill is disabled.
    """

    key: str
    family: str
    skill_name: str
    title: str
    source_relative: str
    source_path: Path
    marker_start: str
    marker_end: str
    config_names: tuple[str, ...]
