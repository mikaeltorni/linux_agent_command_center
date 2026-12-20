"""Focused sibling module of programming_prompts.py (programming_prompts_selectors).
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from pathlib import Path




def _env_controls(
    environ: Mapping[str, str], version: str = "original"
) -> tuple[dict[str, str | None], tuple[str, ...]]:
    """Read per-harness action variables.

    ``AGENT_COMMAND_CENTER_PP_*`` is accepted as a compatibility alias for
    installations that use the longer ACC namespace.
    """
    controls: dict[str, str | None] = {}
    used: list[str] = []
    prompt = prompt_spec(version)
    prefixes = (
        "ACC_PP_" + prompt.env_prefix,
        "AGENT_COMMAND_CENTER_PP_" + prompt.env_prefix,
    )
    for spec in HARNESS_SPECS:
        for prefix in prefixes:
            variable = prefix + spec.name.upper()
            if variable not in environ:
                continue
            raw = environ[variable].strip().lower()
            if raw in TRUTHY:
                controls[spec.name] = "enable"
            elif raw in FALSY:
                controls[spec.name] = "disable"
            elif raw in ACTION_NAMES - {"status"}:
                controls[spec.name] = raw
            else:
                raise ProgrammingPromptError(
                    f"{variable} must be one of enable/disable/1/0, got {environ[variable]!r}"
                )
            used.append(f"{variable}={environ[variable]}")
            break
    return controls, tuple(used)


def _normalize_selectors(selectors: Iterable[str] | None) -> tuple[str, ...]:
    """Validate and order command-line harness selectors by catalog order."""
    selected = {str(name).strip().lower() for name in (selectors or ()) if str(name).strip()}
    unknown = sorted(selected - set(HARNESS_NAMES))
    if unknown:
        raise ProgrammingPromptError(f"unknown harness: {', '.join(unknown)}")
    return tuple(spec.name for spec in HARNESS_SPECS if spec.name in selected)


def _has_managed_content(
    spec: HarnessSpec,
    home: Path,
    version: str = "original",
    skill: SkillSpec | None = None,
) -> bool:
    """Detect managed instruction markers or skill paths.

    Args:
        spec: Harness filesystem descriptor.
        home: Target user's home.
        version: Prompt family key.
        skill: Optional individual skill descriptor.

    Returns:
        ``True`` when the requested family/skill has managed content.
    """
    if skill is not None:
        return _skill_has_managed_content(spec, home, skill)
    marker_start, _marker_end = _skill_markers(version)
    for path in spec.instruction_paths(home):
        if not path.is_file():
            continue
        try:
            if marker_start in path.read_text(encoding="utf-8"):
                return True
        except OSError:
            continue
    return any(path.exists() or path.is_symlink() for path in spec.skill_paths(home, version))


def _configured_status(settings: dict, version: str, harness_name: str) -> bool | None:
    """Read a versioned status, including the pre-V2 boolean settings format."""
    configured = settings.get(SETTINGS_KEY, {})
    if not isinstance(configured, dict):
        return None
    prompt = prompt_spec(version)
    versions = configured.get("versions")
    if isinstance(versions, dict):
        version_values = versions.get(prompt.key)
        if isinstance(version_values, dict) and harness_name in version_values:
            return bool(version_values[harness_name])
    if prompt.key == "original" and harness_name in configured:
        value = configured[harness_name]
        if isinstance(value, bool):
            return value
    return None


def _set_configured_status(settings: dict, version: str, harness_name: str, enabled: bool) -> None:
    """Persist one version while retaining compatibility with old settings."""
    configured = settings.setdefault(SETTINGS_KEY, {})
    if not isinstance(configured, dict):
        configured = {}
        settings[SETTINGS_KEY] = configured
    versions = configured.setdefault("versions", {})
    if not isinstance(versions, dict):
        versions = {}
        configured["versions"] = versions
    version_values = versions.setdefault(prompt_spec(version).key, {})
    if not isinstance(version_values, dict):
        version_values = {}
        versions[prompt_spec(version).key] = version_values
    version_values[harness_name] = bool(enabled)
    if prompt_spec(version).key == "original":
        configured[harness_name] = bool(enabled)


def _normalize_versions(
    version: str = "original",
    versions: Iterable[str] | None = None,
    both: bool = False,
) -> tuple[str, ...]:
    """Validate and order one or more prompt families.

    Args:
        version: Backward-compatible single family argument.
        versions: Optional explicit family list.
        both: Whether to select ORIGINAL and V2 together.

    Returns:
        Family keys in catalog order.

    Raises:
        ProgrammingPromptError: If a family is unknown or incompatible.
    """
    requested = list(versions or (() if version == "both" else (version,)))
    if both:
        requested.extend(("original", "v2"))
    normalized = {str(item).strip().lower() for item in requested if str(item).strip()}
    if not normalized:
        normalized = {"original"}
    unknown = sorted(normalized - set(PROMPT_BY_VERSION))
    if unknown:
        raise ProgrammingPromptError(
            f"unknown programming prompt family: {', '.join(unknown)}; use "
            + ", ".join(PROMPT_BY_VERSION)
        )
    if "linux" in normalized and {"original", "v2"}.issubset(normalized):
        raise ProgrammingPromptError("--linux cannot be combined with --both/original+v2")
    return tuple(spec.key for spec in PROMPT_SPECS if spec.key in normalized)


def _normalize_skill_selectors(selectors: Iterable[str] | None) -> tuple[str, ...]:
    """Normalize repeatable and comma-separated skill selectors.

    Args:
        selectors: Values such as ``srp``, ``v2:logging``, or ``srp,logging``.

    Returns:
        Lowercase selector values in input order without duplicates.
    """
    result: list[str] = []
    for value in selectors or ():
        for item in str(value).split(","):
            normalized = item.strip().lower()
            if normalized and normalized not in result:
                result.append(normalized)
    return tuple(result)


def _select_skills(
    catalogs: Mapping[str, tuple[SkillSpec, ...]],
    families: Iterable[str],
    selectors: Iterable[str] | None,
) -> dict[str, tuple[SkillSpec, ...]]:
    """Select all discovered skills or validate explicit skill selectors.

    Args:
        catalogs: Discovered skill descriptors by family.
        families: Families participating in this operation.
        selectors: Optional unqualified or family-qualified skill names.

    Returns:
        Selected skill descriptors grouped by family.

    Raises:
        ProgrammingPromptError: If a selected skill does not exist or is
            ambiguous across families.
    """
    selected = _normalize_skill_selectors(selectors)
    available = [skill for family in families for skill in catalogs.get(family, ())]
    if not selected:
        return {family: catalogs.get(family, ()) for family in families}
    result: dict[str, list[SkillSpec]] = {family: [] for family in families}
    for selector in selected:
        matches = [
            skill
            for skill in available
            if selector in {skill.skill_name.lower(), skill.key.lower()}
        ]
        if len(matches) > 1:
            raise ProgrammingPromptError(
                f"skill selector {selector!r} is ambiguous; use family:name"
            )
        if not matches:
            raise ProgrammingPromptError(
                f"unknown skill {selector!r}; available: "
                + ", ".join(skill.key for skill in available)
            )
        skill = matches[0]
        result[skill.family].append(skill)
    return {family: tuple(result[family]) for family in families}


def _effective_skill_status(
    home: Path,
    settings: dict,
    controls: Mapping[str, str | None],
    harness: HarnessSpec,
    skill: SkillSpec,
) -> bool:
    """Resolve one skill's effective state for one harness.

    Args:
        home: Target user's home.
        settings: Persistent ACC settings object.
        controls: Environment action overrides for the skill's family.
        harness: Harness being queried.
        skill: Skill descriptor being queried.

    Returns:
        ``True`` when the skill is selected for the harness.
    """
    override = controls.get(harness.name)
    if override in {"enable", "disable"}:
        return override == "enable"
    configured = _configured_skill_status(settings, skill, harness.name)
    if configured is not None:
        return configured
    family_configured = _configured_status(settings, skill.family, harness.name)
    if family_configured is not None:
        return family_configured
    return _skill_has_managed_content(harness, home, skill)
