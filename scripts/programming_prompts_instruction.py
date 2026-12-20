"""Focused sibling module of programming_prompts.py (programming_prompts_instruction).
"""
from __future__ import annotations


import json
import os
import shutil
import sys
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path




def _native_skill_reference_name(selected_name: str) -> str:
    """Return the provider-facing name from a family-qualified selection.

    Duplicate names are qualified as ``family:name`` by the dynamic selector
    so configuration can distinguish them. Native skill directories still use
    the final name component, which is the token providers resolve.
    """
    family, separator, native_name = selected_name.partition(":")
    if separator and family in PROMPT_BY_VERSION:
        return native_name
    return selected_name


def _normalize_goal_prompt(prompt: str) -> str:
    """Keep ``/goal`` and its user text on the first prompt line.

    The dispatcher normally creates ``/goal <prompt>`` already. This small
    normalization also handles callers that supplied ``/goal`` on its own
    line, without changing non-goal commands such as ``/skill commit``.
    """
    lines = prompt.splitlines()
    if not lines:
        return prompt
    first = lines[0].strip()
    if first != "/goal" and not first.startswith("/goal "):
        return prompt
    inline = first[len("/goal") :].lstrip()
    body_lines = ([inline] if inline else []) + lines[1:]
    body = "\n".join(body_lines)
    return "/goal" + (f" {body}" if body else "")


def _write_settings(path: Path, settings: dict) -> None:
    """Atomically write the persistent settings object."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(settings, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def _source_from_value(value: str | Path, home: Path, version: str = "original") -> Path | None:
    """Resolve a source directory or skill file to its canonical ``SKILL.md``."""
    prompt = prompt_spec(version)
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = home / candidate
    if candidate.is_dir():
        direct = candidate / "SKILL.md"
        if direct.is_file():
            candidate = direct
        else:
            legacy = candidate / prompt.source_relative
            if legacy.is_file():
                candidate = legacy
            else:
                root = candidate / prompt.source_root_relative
                discovered = sorted(root.glob("*/SKILL.md")) if root.is_dir() else []
                candidate = discovered[0] if discovered else legacy
    if candidate.is_file():
        return candidate.resolve()
    return None


def resolve_source(
    *,
    home: Path | None = None,
    source: Path | None = None,
    environ: Mapping[str, str] | None = None,
    version: str = "original",
) -> Path | None:
    """Find the authoritative ``SKILL.md`` used by an enable/disable action.

    ``source`` is preferred for tests and callers that already resolved the
    checkout. Production calls use ``PROGRAMMING_PROMPTS_DIR`` and otherwise
    fall back to the conventional ``~/projects/programming_prompts`` checkout.
    """
    prompt = prompt_spec(version)
    target_home = home or Path.home()
    if source is not None:
        return _source_from_value(source, target_home, version)
    env = environ if environ is not None else os.environ
    prompts_dir = env.get("PROGRAMMING_PROMPTS_DIR", "")
    if prompts_dir:
        # An explicit checkout override is authoritative.  Falling back to the
        # default after a typo would make a command appear successful while
        # modifying a different prompt tree than the operator selected.
        return _source_from_value(prompts_dir, target_home, version)
    return _source_from_value(
        target_home / "projects" / DEFAULT_PROMPTS_DIR_NAME,
        target_home,
        prompt.key,
    )


def _source_body(source: Path) -> str:
    """Read and validate the non-empty authoritative skill body."""
    try:
        body = source.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ProgrammingPromptError(f"cannot read programming prompt source {source}: {exc}") from exc
    if not body:
        raise ProgrammingPromptError(f"programming prompt source is empty: {source}")
    return body


def _skill_markers(version: str, skill: SkillSpec | None = None) -> tuple[str, str]:
    """Return managed markers for a family or one discovered skill.

    Args:
        version: Prompt family key.
        skill: Optional individual skill descriptor.

    Returns:
        Opening and closing marker strings.
    """
    if skill is not None:
        return skill.marker_start, skill.marker_end
    prompt = prompt_spec(version)
    return prompt.marker_start, prompt.marker_end


def _managed_block(
    body: str,
    version: str = "original",
    skill: SkillSpec | None = None,
) -> str:
    """Wrap a skill body in the markers owned by this module."""
    marker_start, marker_end = _skill_markers(version, skill)
    return f"{marker_start}\n{body}\n{marker_end}"


def _instruction_header(
    path: Path,
    version: str = "original",
    skill: SkillSpec | None = None,
) -> str:
    """Return the file header a new instruction file needs before the block.

    Cursor ignores a rules file without frontmatter, so a freshly created
    ``.mdc`` rule is written with ``alwaysApply`` set; every other harness
    reads plain Markdown and needs no header.
    """
    if path.suffix != ".mdc":
        return ""
    prompt_spec(version)  # Validate the caller's version before writing.
    return (
        "---\n"
        'description: "Global agent rules managed by agent-command-center"\n'
        "globs:\n"
        "alwaysApply: true\n"
        "---\n\n"
    )


def _is_managed_leftover(path: Path, text: str) -> bool:
    """Return whether ``text`` is only generated frontmatter with no content."""
    if path.suffix != ".mdc":
        return False
    stripped = text.strip()
    if not stripped.startswith("---"):
        return False
    parts = stripped.split("---", 2)
    return len(parts) == 3 and not parts[2].strip()


def _merge_instruction(
    path: Path,
    body: str,
    version: str = "original",
    skill: SkillSpec | None = None,
) -> bool:
    """Insert or replace the managed instruction block in ``path``."""
    marker_start, marker_end = _skill_markers(version, skill)
    current = path.read_text(encoding="utf-8") if path.exists() else ""
    has_start = marker_start in current
    has_end = marker_end in current
    if has_start != has_end:
        raise ProgrammingPromptError(f"incomplete managed markers in {path}")
    block = _managed_block(body, version, skill)
    if has_start:
        prefix, remainder = current.split(marker_start, 1)
        _old, suffix = remainder.split(marker_end, 1)
        updated = f"{prefix}{block}{suffix}"
    else:
        updated = (
            f"{current.rstrip()}\n\n{block}\n"
            if current.strip()
            else f"{_instruction_header(path, version, skill)}{block}\n"
        )
    if updated == current:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(updated, encoding="utf-8")
    return True


def _remove_instruction(
    path: Path,
    version: str = "original",
    skill: SkillSpec | None = None,
) -> bool:
    """Remove the managed instruction block while preserving user text."""
    marker_start, marker_end = _skill_markers(version, skill)
    if not path.is_file():
        return False
    current = path.read_text(encoding="utf-8")
    has_start = marker_start in current
    has_end = marker_end in current
    if not has_start and not has_end:
        return False
    if has_start != has_end:
        raise ProgrammingPromptError(f"incomplete managed markers in {path}")
    prefix, remainder = current.split(marker_start, 1)
    _old, suffix = remainder.split(marker_end, 1)
    updated = prefix + suffix
    if _is_managed_leftover(path, updated):
        # A generated ``.mdc`` rule whose body is gone is just an empty
        # always-apply rule; remove the file instead of leaving it loaded.
        updated = ""
    if updated.strip():
        path.write_text(updated.lstrip("\n"), encoding="utf-8")
    else:
        path.unlink()
    return True


def _skill_matches(
    path: Path,
    source: Path | None,
    version: str = "original",
    skill_name: str | None = None,
) -> bool:
    """Return whether ``path`` is a skill payload this module may remove."""
    prompt = prompt_spec(version)
    native_name = skill_name or prompt.skill_name
    if not path.exists() and not path.is_symlink():
        return False
    if path.is_symlink():
        target = path.resolve()
        return bool(source and target == source.parent) or path.name == native_name
    if not path.is_dir() or source is None:
        return False
    skill_file = path / "SKILL.md"
    try:
        return skill_file.read_bytes() == source.read_bytes()
    except OSError:
        return False


def _previous_source_matches(installed: Path, source: Path, version: str, skill_name: str | None, previous_bodies: tuple[str, ...]) -> bool:
    """Prove ownership from legacy raw blocks or formatted snapshots."""
    text = installed.read_text(encoding="utf-8").strip()
    if text in previous_bodies:
        return True
    builder = _instruction_builder(prompts_root())
    key = f"v2:{skill_name}" if version == "v2" else skill_name or prompt_spec(version).skill_name
    return builder.policy_section(builder.Instruction(key, text, str(source.resolve()))) in previous_bodies


def _install_skills(
    spec: HarnessSpec,
    home: Path,
    source: Path,
    version: str = "original",
    skill_name: str | None = None,
    previous_bodies: tuple[str, ...] = (),
) -> bool:
    """Install native paths; refresh SKILL.md only when ownership is proven.

    previous_bodies contains the selected skill's prior managed instruction
    payloads, captured before updating them. Other directory files are preserved.
    """
    changed = False
    for target in spec.skill_paths(home, version, skill_name):
        if target.is_symlink() and target.resolve() == source.parent:
            continue
        if target.exists() or target.is_symlink():
            if not _skill_matches(target, source, version, skill_name):
                installed = target / "SKILL.md"
                if (target.is_dir() and not target.is_symlink()
                        and installed.is_file()
                        and _previous_source_matches(installed, source, version, skill_name, previous_bodies)):
                    installed.write_bytes(source.read_bytes())
                    logger.info("refreshed managed skill copy path=%s", target)
                    changed = True
                else:
                    raise ProgrammingPromptError(f"refusing to overwrite unmanaged skill {target}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if spec.copy_skill:
            shutil.copytree(source.parent, target)
        else:
            target.symlink_to(source.parent, target_is_directory=True)
        changed = True
    return changed


def _remove_skills(
    spec: HarnessSpec,
    home: Path,
    source: Path,
    version: str = "original",
    skill_name: str | None = None,
    previous_bodies: tuple[str, ...] = (),
) -> bool:
    """Remove managed paths, using their prior block when source was retired.

    Parameters: spec - harness descriptor; home - harness user's home;
    source - canonical path even if the file has been retired;
    version - selected policy family; skill_name - native skill name;
    previous_bodies - owned block payloads.
    Returns: whether any managed path was removed.
    """
    print(
        f"spec={spec}, home={home}, source={source}, version={version}, "
        f"skill_name={skill_name}, previous_bodies={previous_bodies}",
        file=sys.stderr,
    )
    changed = False
    source_present = source.is_file()
    for target in spec.skill_paths(home, version, skill_name):
        matches = _skill_matches(target, source, version, skill_name)
        if not matches and not source_present and target.is_dir() and not target.is_symlink():
            installed = target / "SKILL.md"
            try:
                matches = _previous_source_matches(installed, source, version, skill_name, previous_bodies)
            except (OSError, ValueError):
                matches = False
        if not matches:
            continue
        logger.info("removing managed skill path=%s source_present=%s", target, source_present)
        if target.is_symlink() or target.is_file():
            target.unlink()
        else:
            shutil.rmtree(target)
        changed = True
    print(changed, file=sys.stderr)
    return changed
