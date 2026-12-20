"""Focused sibling module of programming_prompts.py (programming_prompts_skill_config).
"""
from __future__ import annotations

import sys
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path




def codex_skill_config_override(
    harness_name: str,
    *,
    settings_path: Path | None = None,
    home: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> str | None:
    """Return a Codex ``-c`` override for explicitly disabled skills.

    The filter applies saved ACC policy selections at launch. A matching
    standalone skill registered by the native installer remains available on demand.

    Parameters: harness_name - ACC harness; settings_path - optional persistent settings file;
        home - optional target home; environ - optional source discovery environment.
    Returns: the Codex TOML override, or None when no filter applies.
    """
    print(
        f"harness_name={harness_name} settings_path={settings_path} home={home} "
        f"environment_keys={None if environ is None else tuple(environ)}",
        file=sys.stderr,
    )
    normalized_name = (harness_name or "").strip().lower()
    if normalized_name not in HARNESS_BY_NAME:
        print(None, file=sys.stderr)
        return None
    target_home = home or Path.home()
    settings = _read_settings(settings_path or default_settings_path(target_home))
    root = prompts_root(target_home, environ)
    # The standalone setup installer owns these registrations below the shared
    # Codex root. ACC policy selections use separate, flat skill paths.
    standalone_root = target_home / ".agents/skills/programming-prompts"
    disabled_names: list[str] = []
    for family in PROMPT_SPECS:
        skills = discover_skill_specs(
            family.key,
            home=target_home,
            settings=settings,
            environ=environ,
        )
        if not skills and _configured_status(settings, family.key, normalized_name) is False:
            # A legacy settings file may outlive the checkout that supplied
            # it. Keep filtering the historical family entry, while all
            # current skill names continue to come from discovery/config.
            prompt = prompt_spec(family.key)
            skills = (
                _make_skill_spec(
                    family.key,
                    prompts_root(target_home, environ) / prompt.source_relative,
                    prompts_root(target_home, environ),
                    configured_name=prompt.skill_name,
                ),
            )
        for skill in skills:
            skill_status = _configured_skill_status(settings, skill, normalized_name)
            family_status = _configured_status(settings, skill.family, normalized_name)
            if skill_status is False or (skill_status is None and family_status is False):
                if family.key == "original":
                    native_body = standalone_root / skill.skill_name / "SKILL.md"
                    if native_body.is_file() and native_body.resolve() == _skill_source_path(skill, root).resolve():
                        continue
                disabled_names.extend(skill.config_names)
    if not disabled_names:
        print(None, file=sys.stderr)
        return None
    entries = ",".join(f'{{name="{name}",enabled=false}}' for name in dict.fromkeys(disabled_names))
    result = f"skills.config=[{entries}]"
    print(result, file=sys.stderr)
    return result


def _skill_has_managed_content(harness: HarnessSpec, home: Path, skill: SkillSpec) -> bool:
    """Return whether one skill is present in a harness's managed surfaces.

    Parameters: harness - harness filesystem descriptor; home - target user's home;
        skill - skill descriptor being checked.
    Returns: True when the skill has a managed block or matching native payload.
    """
    print(f"harness={harness}, home={home}, skill={skill}", file=sys.stderr)
    for path in harness.instruction_paths(home):
        if not path.is_file():
            continue
        try:
            if skill.marker_start in path.read_text(encoding="utf-8"):
                print(True, file=sys.stderr)
                return True
        except OSError:
            continue
    # Several policy families share a native directory name. Verify the payload
    # before inferring a selection where no managed block or setting exists.
    source = skill.source_path
    if source.is_file():
        for path in harness.skill_paths(home, skill.family, skill.skill_name):
            native_body = path / "SKILL.md"
            matches = (
                native_body.is_file() and native_body.resolve() == source
                if path.is_symlink()
                else _skill_matches(path, source, skill.family, skill.skill_name)
            )
            if matches:
                print(True, file=sys.stderr)
                return True
    print(False, file=sys.stderr)
    return False


def selected_skill_names(
    harness_name: str,
    *,
    home: Path | None = None,
    settings_path: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> tuple[str, ...]:
    """Return the currently selected skill names for one harness.

    Args:
        harness_name: ACC harness family, such as ``ca`` or ``cca``.
        home: Target home used for native skill detection.
        settings_path: Persistent ACC settings file.
        environ: Optional environment mapping containing the checkout override.

    Returns:
        Selected skill names in family/catalog order. An empty tuple means no
        managed skill is selected.
    """
    normalized_name = (harness_name or "").strip().lower()
    harness = HARNESS_BY_NAME.get(normalized_name)
    if harness is None:
        return ()
    target_home = home or Path.home()
    settings = _read_settings(settings_path or default_settings_path(target_home))
    names: list[str] = []
    for family in PROMPT_SPECS:
        for skill in discover_skill_specs(
            family.key,
            home=target_home,
            settings=settings,
            environ=environ,
        ):
            configured = _configured_skill_status(settings, skill, normalized_name)
            family_configured = _configured_status(settings, skill.family, normalized_name)
            enabled = (
                configured
                if configured is not None
                else family_configured
                if family_configured is not None
                else _skill_has_managed_content(harness, target_home, skill)
            )
            if enabled:
                names.append(skill.skill_name)
    duplicates = {name for name in names if names.count(name) > 1}
    result: list[str] = []
    for family in PROMPT_SPECS:
        for skill in discover_skill_specs(
            family.key,
            home=target_home,
            settings=settings,
            environ=environ,
        ):
            if skill.skill_name not in names:
                continue
            label = f"{skill.family}:{skill.skill_name}" if skill.skill_name in duplicates else skill.skill_name
            if label not in result:
                result.append(label)
    return tuple(result)


def skill_in_use(
    selector: str,
    *,
    harnesses: Iterable[str] | None = None,
    home: Path | None = None,
    settings_path: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> tuple[bool, tuple[str, ...]]:
    """Report whether one managed skill is currently applied to any harness.

    Skill files are written once by ``acc pp enable`` and are never refreshed
    on their own, so an agent that improves a ``SKILL.md`` in the checkout only
    reaches a live harness after the skill is reapplied. This helper is the
    reliable "is this skill in use right now?" gate for that decision: it reads
    the same effective per-skill state ``acc pp status`` renders, rather than
    guessing from the checkout contents.

    Args:
        selector: Skill name, or a ``family:name`` selector when the bare name
            exists in more than one family.
        harnesses: Optional harness names to restrict the answer to. ``None``
            considers every harness in the catalog.
        home: Target home whose harness files and settings are inspected.
        settings_path: Persistent ACC settings file.
        environ: Optional environment mapping containing the checkout override.

    Returns:
        A ``(in_use, harnesses)`` pair. ``harnesses`` lists, in catalog order,
        every considered harness whose managed files match the source in all
        registered accounts; ``in_use`` is
        ``True`` exactly when that list is non-empty.

    Raises:
        ProgrammingPromptError: If the selector is empty, ambiguous, names an
            unknown skill, or names an unknown harness. An unknown skill is an
            error rather than a silent ``False`` so a caller never reads a
            typo as "safe to skip".
    """
    normalized = (selector or "").strip().lower()
    if not normalized:
        raise ProgrammingPromptError("skill selector must not be empty")
    wanted = _normalize_selectors(harnesses) or HARNESS_NAMES
    result = apply_action(
        "status",
        home=home,
        settings_path=settings_path,
        environ=environ,
    )
    catalog = [
        skill
        for family in PROMPT_SPECS
        for skill in result.skills_by_family.get(family.key, ())
    ]
    matches = [
        skill
        for skill in catalog
        if normalized in {skill.skill_name.lower(), skill.key.lower()}
    ]
    if len(matches) > 1:
        raise ProgrammingPromptError(
            f"skill selector {selector!r} is ambiguous; use family:name"
        )
    if not matches:
        raise ProgrammingPromptError(
            f"unknown skill {selector!r}; available: "
            + ", ".join(skill.key for skill in catalog)
        )
    skill = matches[0]
    statuses = result.skill_statuses(skill.family).get(skill.skill_name, {})
    target_home = home or Path.home()
    source = _skill_source_path(skill, prompts_root(target_home, environ))
    active = tuple(
        name for name in HARNESS_NAMES
        if name in wanted and statuses.get(name, False)
        and _skill_deployment_current(HARNESS_BY_NAME[name], target_home, skill, source)
    )
    return bool(active), active
