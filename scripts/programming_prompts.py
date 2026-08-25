#!/usr/bin/env python3
"""Manage the optional general programming prompt in each ACC harness.

The module owns two deliberately separate concerns:

* ``apply_action`` installs or removes only the managed programming-guidelines
  block and skill directory for selected harnesses.
* ``OperationResult`` renders the final per-harness state so an operator can
  confirm what an environment override changed.

It never adds a skill command to a user prompt.  Native harness files are one
programming-prompt surface, while Codex-family launches also receive a
session-scoped skill filter when their persisted harness state is disabled.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

try:
    from acc_logging_utils import get_logger
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger


logger = get_logger(__name__)

SKILL_NAME = "general-programming-guidelines"
MARKER_START = f"<!-- programming-prompts:{SKILL_NAME}:start -->"
MARKER_END = f"<!-- programming-prompts:{SKILL_NAME}:end -->"
V2_SKILL_NAME = "programming-skill"
V2_MARKER_START = f"<!-- programming-prompts:{V2_SKILL_NAME}:start -->"
V2_MARKER_END = f"<!-- programming-prompts:{V2_SKILL_NAME}:end -->"
LINUX_SKILL_NAME = "linux-configuration"
LINUX_MARKER_START = f"<!-- programming-prompts:{LINUX_SKILL_NAME}:start -->"
LINUX_MARKER_END = f"<!-- programming-prompts:{LINUX_SKILL_NAME}:end -->"
CURSOR_RULE_NAME = "agent-command-center-guidelines.mdc"
DEFAULT_PROMPTS_DIR_NAME = "programming_prompts"
SETTINGS_KEY = "programming_prompts"
TRUTHY = frozenset({"1", "true", "yes", "y", "on", "enable", "enabled"})
FALSY = frozenset({"0", "false", "no", "n", "off", "disable", "disabled"})
ACTION_NAMES = frozenset({"enable", "disable", "status"})

LogFunction = Callable[[str], None]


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


PROMPT_SPECS: tuple[PromptSpec, ...] = (
    PromptSpec(
        "original",
        "Original prompt",
        SKILL_NAME,
        f"skills/{SKILL_NAME}/SKILL.md",
        MARKER_START,
        MARKER_END,
    ),
    PromptSpec(
        "v2",
        "Newest prompt (V2)",
        V2_SKILL_NAME,
        "programming_prompt_rewritten_with_evals/prompts/programming-skill/SKILL.md",
        V2_MARKER_START,
        V2_MARKER_END,
        "V2_",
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
class HarnessSpec:
    """Filesystem surfaces belonging to one user-facing ACC harness."""

    name: str
    title: str
    home_relative: str
    instruction_files: tuple[str, ...]
    skill_relative: str
    copy_skill: bool = False
    extra_skill_relatives: tuple[str, ...] = ()

    def home_path(self, home: Path) -> Path:
        """Return this harness's configuration home below ``home``."""
        return home / self.home_relative

    def skill_path(self, home: Path, version: str = "original") -> Path | None:
        """Return the native skill directory, or ``None`` when unsupported.

        A harness such as Cursor exposes global instruction files but no skill
        directory; returning ``None`` keeps callers from ever writing into the
        harness home itself.
        """
        if not self.skill_relative:
            return None
        prompt = prompt_spec(version)
        return self.home_path(home) / self.skill_relative.replace(SKILL_NAME, prompt.skill_name)

    def skill_paths(self, home: Path, version: str = "original") -> tuple[Path, ...]:
        """Return primary and legacy native skill paths for this harness."""
        prompt = prompt_spec(version)
        primary = self.skill_path(home, version)
        return ((primary,) if primary is not None else ()) + tuple(
            home / relative.replace(SKILL_NAME, prompt.skill_name)
            for relative in self.extra_skill_relatives
        )

    def instruction_paths(self, home: Path) -> tuple[Path, ...]:
        """Return all native global-instruction files for this harness."""
        return tuple(home / relative for relative in self.instruction_files)


# Keep this catalog aligned with the user-facing harness families in acc_help.py.
# A runtime may have several command aliases, but one catalog row owns the
# programming-prompt files for that runtime.
HARNESS_SPECS: tuple[HarnessSpec, ...] = (
    HarnessSpec(
        "ca",
        "Codex",
        ".codex",
        (".codex/AGENTS.md", ".codex-api/AGENTS.md"),
        "skills/" + SKILL_NAME,
        extra_skill_relatives=(".codex-api/skills/" + SKILL_NAME,),
    ),
    HarnessSpec("cca", "Claude Code", ".claude", (".claude/CLAUDE.md",), "skills/" + SKILL_NAME, True),
    HarnessSpec(
        "cla",
        "Cline",
        ".cline",
        (".agents/AGENTS.md", "Documents/Cline/Rules/" + SKILL_NAME + ".md"),
        "skills/" + SKILL_NAME,
    ),
    HarnessSpec("qa", "Local/Qwen", ".codex-qwen", (".codex-qwen/AGENTS.md",), "skills/" + SKILL_NAME),
    HarnessSpec("oa", "OpenRouter", ".codex-openrouter", (".codex-openrouter/AGENTS.md",), "skills/" + SKILL_NAME),
    HarnessSpec("na", "NVIDIA", ".codex-nvidia", (".codex-nvidia/AGENTS.md",), "skills/" + SKILL_NAME),
    HarnessSpec("oca", "OpenCode", ".config/opencode", (".config/opencode/AGENTS.md",), "skills/" + SKILL_NAME),
    HarnessSpec("ga", "Grok", ".grok", (".grok/AGENTS.md",), "skills/" + SKILL_NAME),
    # Cursor has no global skills directory and stores its Settings "User
    # rules" in an application database we never touch.  Its supported on-disk
    # global surface is the home rules folder, where an ``alwaysApply`` rule is
    # loaded for every project without editing any project-local file.
    # One shared rule file holds every managed family, exactly like an
    # ``AGENTS.md``; the markers keep the families independently removable.
    HarnessSpec("cu", "Cursor", ".cursor", (".cursor/rules/" + CURSOR_RULE_NAME,), ""),
)
HARNESS_BY_NAME = {spec.name: spec for spec in HARNESS_SPECS}
HARNESS_NAMES = tuple(spec.name for spec in HARNESS_SPECS)

# Codex discovers these skills from global agent/plugin roots, so removing a
# harness-local ``AGENTS.md`` or ``skills/`` directory alone cannot disable
# them.  Keep both current plugin-qualified names and compatibility aliases in
# the session override sent to Codex-family runtimes.
PROGRAMMING_SKILL_CONFIG_NAMES = (
    "general-programming-guidelines",
    "programming-guidelines",
    "init-project",
    "init-project:init-project",
    "python-logging",
    "python-logging:python-logging",
    "refactoring",
    "refactoring:refactoring",
    "setup-repository-guidelines",
    "setup-repository-guidelines:setup-repository-guidelines",
)
LINUX_SKILL_CONFIG_NAMES = (
    LINUX_SKILL_NAME,
    f"linux-desktop-configuration:{LINUX_SKILL_NAME}",
    "linux-desktop-configuration",
)
# Catalog names a disabled version must switch off in a Codex session.
SKILL_CONFIG_NAMES_BY_VERSION: dict[str, tuple[str, ...]] = {
    "original": PROGRAMMING_SKILL_CONFIG_NAMES,
    "v2": (V2_SKILL_NAME,),
    "linux": LINUX_SKILL_CONFIG_NAMES,
}


@dataclass(frozen=True)
class OperationResult:
    """Result of one ``acc pp`` operation.

    Args:
        action: Requested global action (``enable``, ``disable``, or ``status``).
        changed: Harness names selected for this operation, in catalog order.
        env_overrides: Per-harness environment variables that participated.
        statuses: Effective final state for every supported harness.
        variant: Version targeted by the operation.
        v2_statuses: Effective V2 state for every supported harness.
        statuses_by_version: Effective state per prompt family; ``statuses``
            and ``v2_statuses`` remain the compatibility views of it.
    """

    action: str
    changed: tuple[str, ...]
    env_overrides: tuple[str, ...]
    statuses: dict[str, bool]
    variant: str = "original"
    v2_statuses: dict[str, bool] = field(default_factory=dict)
    statuses_by_version: dict[str, dict[str, bool]] = field(default_factory=dict)

    def version_statuses(self, version: str) -> dict[str, bool]:
        """Return the effective per-harness state for one prompt family."""
        if version in self.statuses_by_version:
            return self.statuses_by_version[version]
        if version == "original":
            return self.statuses
        if version == "v2":
            return self.v2_statuses
        return {}

    def render(self) -> str:
        """Render a concise report containing every prompt family's state."""
        target = prompt_spec(self.variant).title.upper()
        lines = [f"Programming prompts: {self.action.upper()} ({target})"]
        if self.changed:
            lines.append("Harnesses updated: " + ", ".join(self.changed))
        else:
            lines.append("Harnesses updated: none")
        if self.env_overrides:
            lines.append("Environment overrides used: " + ", ".join(self.env_overrides))
        lines.append("Harness status (all prompt families):")
        for spec in HARNESS_SPECS:
            states = " | ".join(
                ("enabled" if self.version_statuses(prompt.key).get(spec.name, False) else "disabled")
                + f" ({prompt.key.upper()})"
                for prompt in PROMPT_SPECS
            )
            lines.append(f"  {spec.name} ({spec.title}): {states}")
        return "\n".join(lines)


def noop_log(_message: str) -> None:
    """Ignore a diagnostic when a caller does not provide a logger."""


def default_settings_path(home: Path | None = None) -> Path:
    """Return the persistent ACC settings path for ``home``."""
    return (home or Path.home()) / ".local/state/codex-agent-tracker/settings.json"


def _read_settings(path: Path) -> dict:
    """Read the persistent settings object, tolerating absent or invalid files."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def codex_skill_config_override(
    harness_name: str,
    *,
    settings_path: Path | None = None,
) -> str | None:
    """Return a Codex ``-c`` override when one harness is explicitly disabled.

    Codex's skill catalog is assembled from global roots and installed plugins,
    including locations outside the ACC harness home.  This override disables
    the programming-prompt catalog for the selected harness at session start
    without changing the shared installation used by other harnesses.

    Args:
        harness_name: ACC harness family, such as ``ca`` or ``oa``.
        settings_path: Persistent ACC settings file; defaults to the user's
            standard tracker settings path.

    Returns:
        A complete ``skills.config=...`` value for Codex's ``-c`` option, or
        ``None`` when the harness is enabled, unconfigured, or unsupported.
    """
    normalized_name = (harness_name or "").strip().lower()
    if normalized_name not in HARNESS_BY_NAME:
        return None
    settings = _read_settings(settings_path or default_settings_path())
    disabled_names: list[str] = []
    for spec in PROMPT_SPECS:
        if _configured_status(settings, spec.key, normalized_name) is False:
            disabled_names.extend(SKILL_CONFIG_NAMES_BY_VERSION.get(spec.key, (spec.skill_name,)))
    if not disabled_names:
        return None
    entries = ",".join(f'{{name="{name}",enabled=false}}' for name in dict.fromkeys(disabled_names))
    return f"skills.config=[{entries}]"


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
        candidate = candidate / prompt.source_relative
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


def _managed_block(body: str, version: str = "original") -> str:
    """Wrap a skill body in the markers owned by this module."""
    prompt = prompt_spec(version)
    return f"{prompt.marker_start}\n{body}\n{prompt.marker_end}"


def _instruction_header(path: Path, version: str = "original") -> str:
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


def _merge_instruction(path: Path, body: str, version: str = "original") -> bool:
    """Insert or replace the managed instruction block in ``path``."""
    prompt = prompt_spec(version)
    current = path.read_text(encoding="utf-8") if path.exists() else ""
    has_start = prompt.marker_start in current
    has_end = prompt.marker_end in current
    if has_start != has_end:
        raise ProgrammingPromptError(f"incomplete managed markers in {path}")
    block = _managed_block(body, version)
    if has_start:
        prefix, remainder = current.split(prompt.marker_start, 1)
        _old, suffix = remainder.split(prompt.marker_end, 1)
        updated = f"{prefix}{block}{suffix}"
    else:
        updated = (
            f"{current.rstrip()}\n\n{block}\n"
            if current.strip()
            else f"{_instruction_header(path, version)}{block}\n"
        )
    if updated == current:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(updated, encoding="utf-8")
    return True


def _remove_instruction(path: Path, version: str = "original") -> bool:
    """Remove the managed instruction block while preserving user text."""
    prompt = prompt_spec(version)
    if not path.is_file():
        return False
    current = path.read_text(encoding="utf-8")
    has_start = prompt.marker_start in current
    has_end = prompt.marker_end in current
    if not has_start and not has_end:
        return False
    if has_start != has_end:
        raise ProgrammingPromptError(f"incomplete managed markers in {path}")
    prefix, remainder = current.split(prompt.marker_start, 1)
    _old, suffix = remainder.split(prompt.marker_end, 1)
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


def _skill_matches(path: Path, source: Path | None, version: str = "original") -> bool:
    """Return whether ``path`` is a skill payload this module may remove."""
    prompt = prompt_spec(version)
    if not path.exists() and not path.is_symlink():
        return False
    if path.is_symlink():
        target = path.resolve()
        return bool(source and target == source.parent) or path.name == prompt.skill_name
    if not path.is_dir() or source is None:
        return False
    skill_file = path / "SKILL.md"
    try:
        return skill_file.read_bytes() == source.read_bytes()
    except OSError:
        return False


def _install_skills(spec: HarnessSpec, home: Path, source: Path, version: str = "original") -> bool:
    """Install all native skill paths without overwriting user files."""
    changed = False
    for target in spec.skill_paths(home, version):
        if target.is_symlink() and target.resolve() == source.parent:
            continue
        if target.exists() or target.is_symlink():
            if not _skill_matches(target, source, version):
                raise ProgrammingPromptError(f"refusing to overwrite unmanaged skill {target}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if spec.copy_skill:
            shutil.copytree(source.parent, target)
        else:
            target.symlink_to(source.parent, target_is_directory=True)
        changed = True
    return changed


def _remove_skills(spec: HarnessSpec, home: Path, source: Path | None, version: str = "original") -> bool:
    """Remove only matching managed skill paths for one harness."""
    changed = False
    for target in spec.skill_paths(home, version):
        if not _skill_matches(target, source, version):
            continue
        if target.is_symlink() or target.is_file():
            target.unlink()
        else:
            shutil.rmtree(target)
        changed = True
    return changed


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


def _has_managed_content(spec: HarnessSpec, home: Path, version: str = "original") -> bool:
    """Detect managed instruction markers or a managed skill path."""
    prompt = prompt_spec(version)
    for path in spec.instruction_paths(home):
        if not path.is_file():
            continue
        try:
            if prompt.marker_start in path.read_text(encoding="utf-8"):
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


def _statuses(
    home: Path,
    settings: dict,
    controls: Mapping[str, str | None],
    version: str = "original",
) -> dict[str, bool]:
    """Resolve effective enabled state for every harness."""
    result: dict[str, bool] = {}
    for spec in HARNESS_SPECS:
        override = controls.get(spec.name)
        if override in {"enable", "disable"}:
            result[spec.name] = override == "enable"
        elif (configured_status := _configured_status(settings, version, spec.name)) is not None:
            result[spec.name] = configured_status
        else:
            result[spec.name] = _has_managed_content(spec, home, version)
    return result


def _build_result(
    action: str,
    changed: tuple[str, ...],
    env_overrides: tuple[str, ...],
    home: Path,
    settings: dict,
    controls_by_version: Mapping[str, Mapping[str, str | None]],
    variant: str,
) -> OperationResult:
    """Assemble the report covering every prompt family in the catalog."""
    statuses_by_version = {
        spec.key: _statuses(home, settings, controls_by_version.get(spec.key, {}), spec.key)
        for spec in PROMPT_SPECS
    }
    return OperationResult(
        action=action,
        changed=changed,
        env_overrides=env_overrides,
        statuses=statuses_by_version["original"],
        variant=variant,
        v2_statuses=statuses_by_version.get("v2", {}),
        statuses_by_version=statuses_by_version,
    )


def apply_action(
    action: str,
    *,
    selectors: Iterable[str] | None = None,
    home: Path | None = None,
    source: Path | None = None,
    settings_path: Path | None = None,
    environ: Mapping[str, str] | None = None,
    version: str = "original",
    append_log: LogFunction = noop_log,
) -> OperationResult:
    """Enable or disable native programming prompts for selected harnesses.

    Args:
        action: ``enable`` or ``disable``. ``status`` is accepted for callers
            that only need the final report and performs no filesystem changes.
        version: ``original`` or ``v2``; versions are independent and may both
            be enabled for the same harness.
        selectors: Harness names such as ``ca`` and ``cca``. Empty selectors
            target every harness unless per-harness environment variables exist.
        home: Target user's home; defaults to ``Path.home()``.
        source: Authoritative ``SKILL.md`` for the selected version.
        settings_path: Persistent settings file; defaults below ``home``.
        environ: Environment mapping used for ``ACC_PP_<HARNESS>`` controls.
        append_log: Tracker-facing logger for action and boundary diagnostics.

    Returns:
        An ``OperationResult`` containing every harness's final effective state.
    """
    normalized_action = (action or "").strip().lower()
    if normalized_action not in ACTION_NAMES:
        raise ProgrammingPromptError("pp action must be enable, disable, or status")
    prompt = prompt_spec(version)
    target_home = (home or Path.home()).expanduser().resolve()
    settings_file = settings_path or default_settings_path(target_home)
    env = environ if environ is not None else os.environ
    controls_by_version: dict[str, dict[str, str | None]] = {}
    env_overrides: tuple[str, ...] = ()
    for candidate in PROMPT_SPECS:
        candidate_controls, candidate_overrides = _env_controls(env, candidate.key)
        controls_by_version[candidate.key] = candidate_controls
        env_overrides += candidate_overrides
    controls = controls_by_version[prompt.key]
    cli_selectors = _normalize_selectors(selectors)
    targets = cli_selectors or tuple(spec.name for spec in HARNESS_SPECS if spec.name in controls) or HARNESS_NAMES
    resolved_source = resolve_source(home=target_home, source=source, environ=env, version=prompt.key)
    settings = _read_settings(settings_file)
    if normalized_action == "status":
        return _build_result(
            normalized_action, (), env_overrides, target_home, settings, controls_by_version, prompt.key
        )
    if resolved_source is None:
        expected_root = env.get("PROGRAMMING_PROMPTS_DIR") or str(
            target_home / "projects" / DEFAULT_PROMPTS_DIR_NAME
        )
        raise ProgrammingPromptError(
            f"WARNING: {prompt.title} source was not detected.\n"
            f"  Expected: {Path(expected_root).expanduser() / prompt.source_relative}\n"
            "  Set PROGRAMMING_PROMPTS_DIR to the programming prompts checkout "
            "(use this uppercase variable name).\n"
            "  No harness files were changed."
        )
    body = _source_body(resolved_source) if normalized_action == "enable" else ""

    for spec in HARNESS_SPECS:
        if spec.name not in targets:
            continue
        effective_action = controls.get(spec.name) or normalized_action
        if effective_action == "enable":
            for instruction in spec.instruction_paths(target_home):
                _merge_instruction(instruction, body, prompt.key)
            _install_skills(spec, target_home, resolved_source, prompt.key)  # type: ignore[arg-type]
            _set_configured_status(settings, prompt.key, spec.name, True)
            message = f"programming prompts enabled version={prompt.key} harness={spec.name}"
        else:
            for instruction in spec.instruction_paths(target_home):
                _remove_instruction(instruction, prompt.key)
            _remove_skills(spec, target_home, resolved_source, prompt.key)
            _set_configured_status(settings, prompt.key, spec.name, False)
            message = f"programming prompts disabled version={prompt.key} harness={spec.name}"
        logger.info(message)
        append_log(message)

    _write_settings(settings_file, settings)
    return _build_result(
        normalized_action,
        tuple(targets),
        env_overrides,
        target_home,
        settings,
        controls_by_version,
        prompt.key,
    )
