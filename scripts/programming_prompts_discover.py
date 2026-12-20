"""Focused sibling module of programming_prompts.py (programming_prompts_discover).
"""
from __future__ import annotations

import re
import sys
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path




def _skill_name_from_source(source: Path, fallback: str) -> str:
    """Read a skill name from frontmatter, falling back to its directory.

    Args:
        source: ``SKILL.md`` whose frontmatter may contain ``name``.
        fallback: Name to use when the file cannot be read or has no name.

    Returns:
        A filesystem-safe skill name.
    """
    try:
        head = source.read_text(encoding="utf-8")[:4096]
    except OSError:
        return fallback
    match = re.search(r"(?m)^name:\s*[\"']?([^\s\"']+)", head)
    return match.group(1).strip() if match else fallback


def _default_skill_config_names(
    family: str,
    skill_name: str,
    source_relative: str,
) -> tuple[str, ...]:
    """Build Codex catalog names from the discovered source path.

    Args:
        family: Prompt family owning the skill.
        skill_name: Skill name from frontmatter or the directory name.
        source_relative: Checkout-relative source path.

    Returns:
        De-duplicated names accepted by Codex's skill configuration.
    """
    del family
    names = [skill_name]
    parts = Path(source_relative).parts
    if "plugins" in parts:
        plugin_index = parts.index("plugins")
        if plugin_index + 1 < len(parts):
            names.append(f"{parts[plugin_index + 1]}:{skill_name}")
    return tuple(dict.fromkeys(name for name in names if name))


def _source_relative(source: Path, root: Path) -> str:
    """Return a stable source identifier relative to the checkout when possible.

    Args:
        source: Resolved source file.
        root: Programming-prompts checkout root.

    Returns:
        A relative POSIX path or an absolute path for external custom sources.
    """
    try:
        return source.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(source.resolve())


def _make_skill_spec(
    family: str,
    source: Path,
    root: Path,
    *,
    configured_name: str | None = None,
    configured_title: str | None = None,
    configured_config_names: Iterable[str] | None = None,
) -> SkillSpec:
    """Create one skill descriptor from a source file and optional config.

    Parameters: family - owning prompt family; source - skill file;
        root - checkout root; configured_name - optional native name;
        configured_title - optional title; configured_config_names - optional Codex aliases.
    Returns: A complete skill descriptor.
    """
    print(
        f"family={family}, source={source}, root={root}, configured_name={configured_name}, "
        f"configured_title={configured_title}, configured_config_names={configured_config_names}",
        file=sys.stderr,
    )
    source_path = source.expanduser().resolve()
    fallback = source_path.parent.name
    skill_name = configured_name or _skill_name_from_source(source_path, fallback)
    relative = _source_relative(source_path, root)
    config_names = tuple(configured_config_names or _default_skill_config_names(family, skill_name, relative))
    marker_name = skill_name
    if family == "v2" and skill_name != V2_SKILL_NAME:
        # V2 is a collection of independently selectable skills. Qualify its
        # markers so a same-named ORIGINAL skill can coexist in one AGENTS.md.
        marker_name = f"{family}:{skill_name}"
    result = SkillSpec(
        key=f"{family}:{skill_name}",
        family=family,
        skill_name=skill_name,
        title=configured_title or skill_name,
        source_relative=relative,
        source_path=source_path,
        marker_start=f"<!-- programming-prompts:{marker_name}:start -->",
        marker_end=f"<!-- programming-prompts:{marker_name}:end -->",
        config_names=config_names,
    )
    print(result, file=sys.stderr)
    return result


def _configured_skill_entries(settings: dict, family: str) -> Mapping[str, object]:
    """Return manual skill registrations for one family.

    Args:
        settings: Persistent ACC settings object.
        family: Prompt family to read.

    Returns:
        A mapping of configured skill identifiers to metadata.
    """
    programming = settings.get(SETTINGS_KEY, {})
    if not isinstance(programming, dict):
        return {}
    skills = programming.get(SKILLS_CONFIG_KEY, {})
    if not isinstance(skills, dict):
        return {}
    entries = skills.get(family, {})
    if not isinstance(entries, dict):
        return {}
    return entries


def _configured_skill_spec(
    family: str,
    name: str,
    value: object,
    root: Path,
) -> SkillSpec | None:
    """Build a manually registered skill descriptor.

    Args:
        family: Prompt family owning the registration.
        name: Configuration key for the skill.
        value: String path or metadata mapping from settings.
        root: Programming-prompts checkout root.

    Returns:
        A descriptor, or ``None`` for malformed non-registration values.
    """
    metadata: Mapping[str, object]
    if isinstance(value, str):
        metadata = {"source": value}
    elif isinstance(value, dict):
        metadata = value
    else:
        # A boolean entry is a status-only compatibility form. It is attached
        # to an auto-discovered skill when possible, not treated as a source.
        return None
    configured_name = str(metadata.get("skill_name") or name).strip()
    source_value = metadata.get("source")
    if source_value:
        source = Path(str(source_value)).expanduser()
        if not source.is_absolute():
            source = root / source
    else:
        source = root / SKILL_ROOT_RELATIVES[family] / configured_name / "SKILL.md"
    if source.is_dir():
        source = source / "SKILL.md"
    config_names = metadata.get("config_names", metadata.get("aliases", ()))
    if isinstance(config_names, str):
        config_names = (config_names,)
    if not isinstance(config_names, (list, tuple)):
        config_names = ()
    return _make_skill_spec(
        family,
        source,
        root,
        configured_name=configured_name,
        configured_title=str(metadata.get("title") or configured_name),
        configured_config_names=tuple(str(item).strip() for item in config_names if str(item).strip()),
    )


def discover_skill_specs(
    family: str,
    *,
    home: Path | None = None,
    settings: dict | None = None,
    source: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> tuple[SkillSpec, ...]:
    """Discover current skills and merge manually configured registrations.

    Args:
        family: ``original``, ``v2``, or ``linux``.
        home: Target home used for default paths.
        settings: Already-read persistent settings, if available.
        source: Optional explicit file/directory used for one operation.
        environ: Optional environment mapping containing the checkout override.

    Returns:
        Skill descriptors in deterministic source/configuration order.

    Raises:
        ProgrammingPromptError: If ``family`` is unknown.
    """
    prompt = prompt_spec(family)
    root = prompts_root(home, environ)
    configured = settings or {}
    source_path = source.expanduser().resolve() if source is not None else None
    if source_path and source_path.is_file():
        candidates = [source_path]
    else:
        scan_root = source_path if source_path and source_path.is_dir() else root / prompt.source_root_relative
        if scan_root.is_file():
            candidates = [scan_root]
        else:
            candidates = sorted(scan_root.glob("*/SKILL.md")) if scan_root.is_dir() else []

    specs: dict[str, SkillSpec] = {}
    for candidate in candidates:
        spec = _make_skill_spec(family, candidate, root)
        specs[spec.skill_name] = spec
    for name, value in _configured_skill_entries(configured, family).items():
        manual = _configured_skill_spec(family, str(name), value, root)
        if manual is not None:
            specs[manual.skill_name] = manual
    return tuple(specs.values())


def _skill_source_path(skill: SkillSpec, root: Path) -> Path:
    """Resolve a descriptor's configured source path.

    Args:
        skill: Skill descriptor.
        root: Programming-prompts checkout root.

    Returns:
        The resolved ``SKILL.md`` path.
    """
    source = Path(skill.source_relative)
    return source if source.is_absolute() else root / source


def _configured_skill_status(settings: dict, skill: SkillSpec, harness_name: str) -> bool | None:
    """Read an optional per-skill, per-harness setting.

    Args:
        settings: Persistent ACC settings object.
        skill: Skill descriptor being queried.
        harness_name: ACC harness name.

    Returns:
        ``True``/``False`` for an explicit setting, otherwise ``None``.
    """
    entries = _configured_skill_entries(settings, skill.family)
    value = entries.get(skill.skill_name, entries.get(skill.key))
    if isinstance(value, bool):
        return value
    if not isinstance(value, dict):
        return None
    enabled = value.get("enabled", value.get("harnesses"))
    if isinstance(enabled, bool):
        return enabled
    if isinstance(enabled, dict) and harness_name in enabled:
        return bool(enabled[harness_name])
    if harness_name in value and isinstance(value[harness_name], bool):
        return bool(value[harness_name])
    return None


def _set_configured_skill_status(settings: dict, skill: SkillSpec, harness_name: str, enabled: bool) -> None:
    """Persist one skill's enabled state for one harness.

    Args:
        settings: Persistent ACC settings object to mutate.
        skill: Skill descriptor being updated.
        harness_name: ACC harness name.
        enabled: New effective state.

    Returns:
        None.
    """
    programming = settings.setdefault(SETTINGS_KEY, {})
    if not isinstance(programming, dict):
        programming = {}
        settings[SETTINGS_KEY] = programming
    skills = programming.setdefault(SKILLS_CONFIG_KEY, {})
    if not isinstance(skills, dict):
        skills = {}
        programming[SKILLS_CONFIG_KEY] = skills
    family_entries = skills.setdefault(skill.family, {})
    if not isinstance(family_entries, dict):
        family_entries = {}
        skills[skill.family] = family_entries
    value = family_entries.get(skill.skill_name)
    metadata = dict(value) if isinstance(value, dict) else {}
    current_enabled = metadata.get("enabled")
    enabled_by_harness = dict(current_enabled) if isinstance(current_enabled, dict) else {}
    enabled_by_harness[harness_name] = bool(enabled)
    metadata["enabled"] = enabled_by_harness
    metadata.setdefault("title", skill.title)
    metadata.setdefault("source", skill.source_relative)
    family_entries[skill.skill_name] = metadata
