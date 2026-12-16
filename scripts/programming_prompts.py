#!/usr/bin/env python3
"""Manage independently selectable programming skills in each ACC harness.

The module owns two deliberately separate concerns:

* ``apply_action`` installs or removes only managed skill blocks and skill
  directories for selected harnesses.
* ``OperationResult`` renders the final per-harness state so an operator can
  confirm what an environment override changed.

The skill catalog is discovered from the configured ``programming_prompts``
checkout. The family catalog below describes only where to look; skill names
and the V2 skill set are never baked into the launcher. Native harness files
are one skill surface, while Codex-family launches also receive a
session-scoped skill filter when their persisted harness state is disabled.
Launch prompts use each runtime's documented skill protocol: Codex-family
references use ``$``, slash-command runtimes use ``/``, and runtimes whose
selected content is loaded through native configuration receive no invented
text marker.
"""

from __future__ import annotations

import json
import importlib.util
import os
import re
import shutil
import sys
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
ACTION_NAMES = frozenset({"enable", "disable", "status", "rebuild"})
SKILLS_CONFIG_KEY = "skills"
# These are source-layout contracts, not a list of skills. Each directory is
# scanned for immediate child ``SKILL.md`` files, so adding a skill to the
# checkout makes it available without a code change. A manually configured
# entry can point at any other ``SKILL.md`` path.
SKILL_ROOT_RELATIVES = {
    "original": "skills",
    "v2": "programming_prompt_rewritten_with_evals/prompts/programming-skills",
    "linux": "plugins/linux-desktop-configuration/skills",
}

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


def _codex_account_homes(home: Path) -> tuple[Path, ...]:
    """Read registered Codex homes for the target user without touching auth.

    Honor the live tracker state override only for the actual user's home;
    explicit temporary homes remain isolated for installer verification.
    """
    state = home / ".local/state/codex-agent-tracker"
    if home == Path.home() and os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR"):
        state = Path(os.environ["CODEX_AGENT_TRACKER_STATE_DIR"])
    registry = state / "codex-instances.json"
    if not registry.is_file():
        return ()
    try:
        data = json.loads(registry.read_text(encoding="utf-8"))
        rows = data["instances"]
        if not isinstance(rows, list):
            raise ValueError("instances must be a list")
        homes = []
        for row in rows:
            path = Path(row["home"]).expanduser()
            if not path.is_absolute():
                raise ValueError("account home must be absolute")
            if path != home / ".codex":
                homes.append(path)
        return tuple(dict.fromkeys(homes))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.error("invalid Codex instance registry path=%s error=%s", registry, exc)
        raise ProgrammingPromptError(f"invalid Codex instance registry: {registry}") from exc


@dataclass(frozen=True)
class HarnessSpec:
    """Filesystem and prompt surfaces belonging to one ACC harness.

    ``skill_invocation_prefix`` is a provider protocol, not a skill catalog:
    skill names remain discovered from the configured checkout and persistent
    settings. ``None`` means selected content is loaded through native
    configuration and has no documented user-text marker.
    """

    name: str
    title: str
    home_relative: str
    instruction_files: tuple[str, ...]
    skill_relative: str
    copy_skill: bool = False
    extra_skill_relatives: tuple[str, ...] = ()
    skill_invocation_prefix: str | None = None

    def home_path(self, home: Path) -> Path:
        """Resolve this harness's native configuration directory.

        Parameters: self - harness specification; home - target user home.
        Returns: configuration home, honoring VIBE_HOME for the current user.
        """
        print(f"self={self} home={home}", file=sys.stderr)
        if self.name == "va" and home == Path.home() and os.environ.get("VIBE_HOME"):
            result = Path(os.environ["VIBE_HOME"]).expanduser()
        else:
            result = home / self.home_relative
        print(result, file=sys.stderr)
        return result

    def skill_path(
        self,
        home: Path,
        version: str = "original",
        skill_name: str | None = None,
    ) -> Path | None:
        """Return the native skill directory, or ``None`` when unsupported.

        A harness such as Cursor exposes global instruction files but no skill
        directory; returning ``None`` keeps callers from ever writing into the
        harness home itself.
        """
        if not self.skill_relative:
            return None
        prompt = prompt_spec(version)
        native_name = skill_name or prompt.skill_name
        return self.home_path(home) / self.skill_relative.replace(SKILL_NAME, native_name)

    def skill_paths(
        self,
        home: Path,
        version: str = "original",
        skill_name: str | None = None,
    ) -> tuple[Path, ...]:
        """Return the native skill paths managed for this harness.

        Parameters: self - harness specification; home - target user home;
            version - programming-prompt family; skill_name - optional native directory name.
        Returns: primary, legacy and applicable alternate skill paths.
        """
        print(f"self={self} home={home} version={version} skill_name={skill_name}", file=sys.stderr)
        prompt = prompt_spec(version)
        native_name = skill_name or prompt.skill_name
        primary = self.skill_path(home, version, native_name)
        paths = ((primary,) if primary is not None else ()) + tuple(
            home / relative.replace(SKILL_NAME, native_name)
            for relative in self.extra_skill_relatives
        )
        if self.name == "ca":
            paths += tuple(path / "skills" / native_name for path in _codex_account_homes(home))
        if home == Path.home():
            if self.name == "cca" and os.environ.get("CLAUDE_CONFIG_DIR"):
                paths += (Path(os.environ["CLAUDE_CONFIG_DIR"]).expanduser() / "skills" / native_name,)
            if self.name == "ga" and os.environ.get("GROK_HOME"):
                paths += (Path(os.environ["GROK_HOME"]).expanduser() / "skills" / native_name,)
        result = tuple(dict.fromkeys(paths))
        print(result, file=sys.stderr)
        return result

    def instruction_paths(self, home: Path) -> tuple[Path, ...]:
        """Resolve native global instruction files for the target harness.

        Parameters: self - harness specification; home - target user home.
        Returns: deduplicated native instruction paths.
        """
        print(f"self={self} home={home}", file=sys.stderr)
        if self.name == "va":
            paths = (self.home_path(home) / "AGENTS.md",)
        else:
            paths = tuple(home / relative for relative in self.instruction_files)
        if self.name == "ca":
            paths += tuple(path / "AGENTS.md" for path in _codex_account_homes(home))
        if home == Path.home():
            if self.name == "cca" and os.environ.get("CLAUDE_CONFIG_DIR"):
                paths += (Path(os.environ["CLAUDE_CONFIG_DIR"]).expanduser() / "CLAUDE.md",)
            if self.name == "ca" and os.environ.get("CODEX_HOME"):
                paths += (Path(os.environ["CODEX_HOME"]).expanduser() / "AGENTS.md",)
            if self.name == "ga" and os.environ.get("GROK_HOME"):
                paths += (Path(os.environ["GROK_HOME"]).expanduser() / "AGENTS.md",)
        result = tuple(dict.fromkeys(paths))
        print(result, file=sys.stderr)
        return result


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
        extra_skill_relatives=(".codex-api/skills/" + SKILL_NAME, ".agents/skills/" + SKILL_NAME),
        skill_invocation_prefix="$",
    ),
    HarnessSpec(
        "va", "Mistral Vibe", ".vibe", (".vibe/AGENTS.md",),
        "skills/" + SKILL_NAME, skill_invocation_prefix="/",
    ),
    HarnessSpec(
        "aa", "Google Antigravity", ".gemini/config", (".gemini/config/AGENTS.md",),
        "skills/" + SKILL_NAME, skill_invocation_prefix="/",
    ),
    HarnessSpec(
        "cca",
        "Claude Code",
        ".claude",
        (".claude/CLAUDE.md",),
        "skills/" + SKILL_NAME,
        True,
        skill_invocation_prefix="/",
    ),
    HarnessSpec(
        "cla",
        "Cline",
        ".cline",
        (".agents/AGENTS.md", "Documents/Cline/Rules/" + SKILL_NAME + ".md"),
        "skills/" + SKILL_NAME,
        skill_invocation_prefix=None,
    ),
    HarnessSpec(
        "qa",
        "Local/Qwen",
        ".codex-qwen",
        (".codex-qwen/AGENTS.md",),
        "skills/" + SKILL_NAME,
        skill_invocation_prefix="$",
    ),
    HarnessSpec(
        "oa",
        "OpenRouter",
        ".codex-openrouter",
        (".codex-openrouter/AGENTS.md",),
        "skills/" + SKILL_NAME,
        skill_invocation_prefix="$",
    ),
    HarnessSpec(
        "na",
        "NVIDIA",
        ".codex-nvidia",
        (".codex-nvidia/AGENTS.md",),
        "skills/" + SKILL_NAME,
        skill_invocation_prefix="$",
    ),
    HarnessSpec(
        "oca",
        "OpenCode",
        ".config/opencode",
        (".config/opencode/AGENTS.md",),
        "skills/" + SKILL_NAME,
        skill_invocation_prefix="/",
    ),
    HarnessSpec(
        "ga",
        "Grok",
        ".grok",
        (".grok/AGENTS.md",),
        "skills/" + SKILL_NAME,
        skill_invocation_prefix="/",
    ),
    # Cursor's managed programming content is an always-apply global rule. The
    # rule is already active for every prompt, so ACC must not append a slash
    # command for a skill directory it did not install.
    HarnessSpec(
        "cu",
        "Cursor",
        ".cursor",
        (".cursor/rules/" + CURSOR_RULE_NAME,),
        "",
        skill_invocation_prefix=None,
    ),
)
HARNESS_BY_NAME = {spec.name: spec for spec in HARNESS_SPECS}
HARNESS_NAMES = tuple(spec.name for spec in HARNESS_SPECS)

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
        skills_by_family: Discovered skill catalog by family.
        skill_statuses_by_family: Effective per-skill, per-harness state.
    """

    action: str
    changed: tuple[str, ...]
    env_overrides: tuple[str, ...]
    statuses: dict[str, bool]
    variant: str = "original"
    v2_statuses: dict[str, bool] = field(default_factory=dict)
    statuses_by_version: dict[str, dict[str, bool]] = field(default_factory=dict)
    skills_by_family: dict[str, tuple[SkillSpec, ...]] = field(default_factory=dict)
    skill_statuses_by_family: dict[str, dict[str, dict[str, bool]]] = field(default_factory=dict)

    def version_statuses(self, version: str) -> dict[str, bool]:
        """Return the effective per-harness state for one prompt family."""
        if version in self.statuses_by_version:
            return self.statuses_by_version[version]
        if version == "original":
            return self.statuses
        if version == "v2":
            return self.v2_statuses
        return {}

    def skill_statuses(self, family: str) -> dict[str, dict[str, bool]]:
        """Return per-skill status maps for one prompt family.

        Args:
            family: Prompt family such as ``original`` or ``v2``.

        Returns:
            Mapping of skill name to harness status mapping.
        """
        return self.skill_statuses_by_family.get(family, {})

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
        lines.append("Skills (each selectable independently):")
        for family in PROMPT_SPECS:
            for skill in self.skills_by_family.get(family.key, ()):
                states = " | ".join(
                    f"{harness.name}={'enabled' if self.skill_statuses(family.key).get(skill.skill_name, {}).get(harness.name, False) else 'disabled'}"
                    for harness in HARNESS_SPECS
                )
                lines.append(f"  {family.key}/{skill.skill_name}: {states}")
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


def prompts_root(
    home: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> Path:
    """Resolve the programming-prompts checkout used for skill discovery.

    Args:
        home: Target home used for the default checkout location.
        environ: Optional environment mapping containing the checkout override.

    Returns:
        An absolute checkout path.
    """
    target_home = (home or Path.home()).expanduser()
    env = environ if environ is not None else os.environ
    configured = env.get("PROGRAMMING_PROMPTS_DIR", "").strip()
    return Path(configured).expanduser().resolve() if configured else (
        target_home / "projects" / DEFAULT_PROMPTS_DIR_NAME
    ).resolve()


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


def _instruction_builder(root: Path):
    """Load the canonical assembler from the selected content checkout."""
    source = root / "scripts/global_instructions.py"
    if not source.is_file():
        source = Path(__file__).with_name("global_instructions.py")
    if not source.is_file():
        source = Path.home() / "projects/programming_prompts/scripts/global_instructions.py"
    if not source.is_file():
        raise ProgrammingPromptError(f"global instruction builder missing: {source}")
    spec = importlib.util.spec_from_file_location("acc_global_instructions", source)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def save_instruction_snapshot(
    harness: HarnessSpec,
    home: Path,
    settings: dict,
    skills_by_family: Mapping[str, tuple[SkillSpec, ...]],
    *,
    environ: Mapping[str, str] | None = None,
) -> tuple[Path, ...]:
    """Save the harness selection to every registered native instance home.

    Parameters: harness - native harness; home - target user's home; settings - persisted
        selections; skills_by_family - available policy descriptors; environ - optional environment.
    Returns: native instruction paths changed by this snapshot.
    """
    print(
        f"harness={harness.name} home={home} settings={tuple(settings)} "
        f"skills_by_family={tuple(skills_by_family)} environ={None if environ is None else tuple(environ)}",
        file=sys.stderr,
    )
    root = prompts_root(home, environ)
    builder = _instruction_builder(root)
    instructions = []
    owned_keys = []
    for skills in skills_by_family.values():
        for skill in skills:
            key = skill.marker_start.removeprefix("<!-- programming-prompts:").removesuffix(":start -->")
            owned_keys.append(key)
            if _effective_skill_status(home, settings, {}, harness, skill):
                source = _skill_source_path(skill, root)
                instructions.append(builder.Instruction(key, _source_body(source), str(source.resolve())))
    review_key = "session-review-edits"
    owned_keys.append(review_key)
    workflow_enabled = any(item.key in {"workflow", "v2:workflow"} for item in instructions)
    if workflow_enabled:
        instructions.insert(0, builder.Instruction(
            review_key,
            "In the assigned `ACC_WORKFLOW_FILE`, add a separate `## Edited worktrees` section "
            "after you first edit project files in a linked Git worktree. Under it, write one "
            "Markdown bullet per edited checkout, as shown on the next line.\n"
            "- `/absolute/worktree/root`\n\n"
            "Use the physical Git top-level path of the checkout you actually changed. "
            "Record each repository you edit separately and keep the entries when updating the plan. "
            "Include newly created source or documentation. A launch directory, plan entry, "
            "read, test, or a worktree used by another agent does not establish an edit. "
            "Keep this section empty or absent for read-only work.",
        ))
    if harness.name in {"va", "aa"}:
        startup_key = {"va": "vibe-workflow-startup", "aa": "antigravity-workflow-startup"}[harness.name]
        owned_keys.append(startup_key)
        if workflow_enabled:
            instructions.insert(0, builder.Instruction(
                startup_key,
                "Start the selected workflow on every task turn. "
                "Selection is the invocation. Read the launch directory and the assigned "
                "`ACC_WORKFLOW_FILE` at startup. Follow the selected workflow's startup order. "
                "If the file is empty, even on a follow-up, write and read back Tasks and "
                "Microsteps with Investigate in_progress and Plan pending before project work. "
                "Update them at each phase change. "
                "During the turn, "
                "when ACC reports an overdue workflow checkpoint, update and read back your "
                "assigned plan before continuing. Record observed evidence for the action it "
                "verifies. Leave unverified steps pending, even if later work has started. "
                "For a continuation, read the same plan and resume its first unfinished action.",
            ))
    changed = []
    for path in harness.instruction_paths(home):
        if instructions and path.suffix == ".mdc" and not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(_instruction_header(path), encoding="utf-8")
        if builder.write_instructions(path, instructions, owned_keys=owned_keys):
            if path.exists() and (not path.read_text(encoding="utf-8").strip()
                                  or _is_managed_leftover(path, path.read_text(encoding="utf-8"))):
                path.unlink()
            changed.append(path)
        if harness.name in {"ca", "qa", "oa", "na"}:
            budget = max(1048576, (path.stat().st_size if path.exists() else 0) + 65536)
            builder.ensure_codex_instruction_budget(path.parent, budget)
    result = tuple(changed)
    print(result, file=sys.stderr)
    return result


def _build_result(
    action: str,
    changed: tuple[str, ...],
    env_overrides: tuple[str, ...],
    home: Path,
    settings: dict,
    controls_by_version: Mapping[str, Mapping[str, str | None]],
    variant: str,
    skills_by_family: Mapping[str, tuple[SkillSpec, ...]],
) -> OperationResult:
    """Assemble the report covering every prompt family in the catalog."""
    skill_statuses_by_family: dict[str, dict[str, dict[str, bool]]] = {}
    statuses_by_version: dict[str, dict[str, bool]] = {}
    for family in PROMPT_SPECS:
        statuses: dict[str, bool] = {}
        per_skill: dict[str, dict[str, bool]] = {}
        for skill in skills_by_family.get(family.key, ()):
            per_skill[skill.skill_name] = {
                harness.name: _effective_skill_status(
                    home,
                    settings,
                    controls_by_version.get(family.key, {}),
                    harness,
                    skill,
                )
                for harness in HARNESS_SPECS
            }
        for harness in HARNESS_SPECS:
            statuses[harness.name] = any(
                per_skill.get(skill.skill_name, {}).get(harness.name, False)
                for skill in skills_by_family.get(family.key, ())
            )
        statuses_by_version[family.key] = statuses
        skill_statuses_by_family[family.key] = per_skill
    return OperationResult(
        action=action,
        changed=changed,
        env_overrides=env_overrides,
        statuses=statuses_by_version["original"],
        variant=variant,
        v2_statuses=statuses_by_version.get("v2", {}),
        statuses_by_version=statuses_by_version,
        skills_by_family=dict(skills_by_family),
        skill_statuses_by_family=skill_statuses_by_family,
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
    versions: Iterable[str] | None = None,
    both: bool = False,
    skill_selectors: Iterable[str] | None = None,
    append_log: LogFunction = noop_log,
) -> OperationResult:
    """Configure, report, or rebuild native programming policies.

    Parameters: action - enable, disable, status, or rebuild; selectors - target harness names;
        home - target user's home; source - optional authoritative skill file;
        settings_path - persistent settings file; environ - harness controls;
        version - selected family; versions - families to operate on together;
        both - select original and V2 together; skill_selectors - optional names within the families;
        append_log - tracker-facing logging callback.
    Returns: every harness's final effective policy state.
    """
    print(
        f"action={action}, selectors={selectors}, home={home}, source={source}, "
        f"settings_path={settings_path}, environment_keys={None if environ is None else tuple(environ)}, "
        f"version={version}, versions={versions}, both={both}, skill_selectors={skill_selectors}, append_log={append_log}",
        file=sys.stderr,
    )
    normalized_action = (action or "").strip().lower()
    if normalized_action not in ACTION_NAMES:
        raise ProgrammingPromptError("pp action must be enable, disable, or status")
    selected_families = _normalize_versions(version, versions, both)
    target_home = (home or Path.home()).expanduser().resolve()
    settings_file = settings_path or default_settings_path(target_home)
    env = environ if environ is not None else os.environ
    source_family: str | None = None
    if source is not None:
        source_path = source.expanduser().resolve()
        root = prompts_root(target_home, env)
        for family in selected_families:
            family_root = root / prompt_spec(family).source_root_relative
            if source_path == family_root or family_root in source_path.parents:
                source_family = family
                break
        if source_family is None:
            # A direct source file is unambiguous for the normal single-family
            # API. With ``both`` it is conventionally the first (ORIGINAL)
            # source, while the other family remains dynamically discovered.
            source_family = selected_families[0]
    controls_by_version: dict[str, dict[str, str | None]] = {}
    env_overrides: tuple[str, ...] = ()
    for candidate in PROMPT_SPECS:
        candidate_controls, candidate_overrides = _env_controls(env, candidate.key)
        controls_by_version[candidate.key] = candidate_controls
        env_overrides += candidate_overrides
    cli_selectors = _normalize_selectors(selectors)
    settings = _read_settings(settings_file)
    skills_by_family: dict[str, tuple[SkillSpec, ...]] = {}
    for family in PROMPT_SPECS:
        explicit_source = source if family.key == source_family else None
        skills_by_family[family.key] = discover_skill_specs(
            family.key,
            home=target_home,
            settings=settings,
            source=explicit_source,
            environ=env,
        )
    normalized_skill_selectors = _normalize_skill_selectors(skill_selectors)
    # Explicit retirement remains possible after deleting the generic source.
    # Keep the tombstone out of normal discovery and enable operations.
    if (normalized_action == "disable" and "original" in selected_families
            and any(name in {SKILL_NAME, f"original:{SKILL_NAME}"}
                    for name in normalized_skill_selectors)
            and not any(skill.skill_name == SKILL_NAME
                        for skill in skills_by_family["original"])):
        root = prompts_root(target_home, env)
        retired = _make_skill_spec("original", root / prompt_spec().source_relative, root)
        skills_by_family["original"] += (retired,)
        logger.info("using retired generic skill descriptor for cleanup")
    selected_skills = _select_skills(skills_by_family, selected_families, normalized_skill_selectors)
    if normalized_action == "status":
        result = _build_result(
            normalized_action,
            (),
            env_overrides,
            target_home,
            settings,
            controls_by_version,
            selected_families[-1],
            skills_by_family,
        )
        print(result, file=sys.stderr)
        return result
    if normalized_action == "rebuild":
        targets = cli_selectors or HARNESS_NAMES
        for name in targets:
            save_instruction_snapshot(HARNESS_BY_NAME[name], target_home, settings, skills_by_family, environ=env)
        result = _build_result(normalized_action, targets, env_overrides, target_home, settings,
                               controls_by_version, selected_families[-1], skills_by_family)
        print(result, file=sys.stderr)
        return result
    missing_families = [family for family in selected_families if not selected_skills.get(family)]
    if normalized_action == "enable" and missing_families and not normalized_skill_selectors:
        family = missing_families[0]
        prompt = prompt_spec(family)
        root = prompts_root(target_home, env)
        expected = root / prompt.source_root_relative
        raise ProgrammingPromptError(
            f"WARNING: no skills were discovered for {family}.\n"
            f"  Expected skill directory: {expected}\n"
            "  Set PROGRAMMING_PROMPTS_DIR to the programming prompts checkout "
            "or add a skill under programming_prompts.skills in settings.\n"
            "  No harness files were changed."
        )
    if normalized_action == "enable":
        root = prompts_root(target_home, env)
        missing_skills = [
            skill
            for family in selected_families
            for skill in selected_skills.get(family, ())
            if not _skill_source_path(skill, root).is_file()
        ]
        if missing_skills:
            skill = missing_skills[0]
            raise ProgrammingPromptError(
                f"WARNING: skill source was not detected for {skill.key}.\n"
                f"  Expected: {_skill_source_path(skill, root)}\n"
                "  Set PROGRAMMING_PROMPTS_DIR to the programming prompts checkout "
                "or add the skill's source under programming_prompts.skills in settings.\n"
                "  No harness files were changed."
            )
    changed: list[str] = []
    for family in selected_families:
        controls = controls_by_version[family]
        targets = cli_selectors or tuple(
            spec.name for spec in HARNESS_SPECS if spec.name in controls
        ) or HARNESS_NAMES
        for skill in selected_skills.get(family, ()):
            skill_source = _skill_source_path(skill, prompts_root(target_home, env))
            if normalized_action == "enable":
                body = _source_body(skill_source)
            else:
                body = ""
            for harness_name in targets:
                harness = HARNESS_BY_NAME[harness_name]
                effective_action = controls.get(harness_name) or normalized_action
                if effective_action == "enable":
                    previous_bodies = []
                    for instruction in harness.instruction_paths(target_home):
                        if instruction.is_file():
                            current = instruction.read_text(encoding="utf-8")
                            start, end = _skill_markers(family, skill)
                            if start in current and end in current:
                                previous_bodies.append(current.split(start, 1)[1].split(end, 1)[0].strip())
                    _install_skills(
                        harness, target_home, skill_source, family,
                        skill.skill_name, tuple(previous_bodies),
                    )
                    for instruction in harness.instruction_paths(target_home):
                        _merge_instruction(instruction, body, family, skill)
                    _set_configured_skill_status(settings, skill, harness_name, True)
                    if not skill_selectors:
                        _set_configured_status(settings, family, harness_name, True)
                    message = f"programming skill enabled family={family} skill={skill.skill_name} harness={harness_name}"
                else:
                    previous_bodies = []
                    for instruction in harness.instruction_paths(target_home):
                        if instruction.is_file():
                            current = instruction.read_text(encoding="utf-8")
                            start, end = _skill_markers(family, skill)
                            if start in current and end in current:
                                previous_bodies.append(current.split(start, 1)[1].split(end, 1)[0].strip())
                        _remove_instruction(instruction, family, skill)
                    _remove_skills(
                        harness,
                        target_home,
                        skill_source,
                        family,
                        skill.skill_name,
                        tuple(previous_bodies),
                    )
                    _set_configured_skill_status(settings, skill, harness_name, False)
                    if not skill_selectors:
                        _set_configured_status(settings, family, harness_name, False)
                    message = f"programming skill disabled family={family} skill={skill.skill_name} harness={harness_name}"
                if harness_name not in changed:
                    changed.append(harness_name)
                logger.info(message)
                append_log(message)

    for name in changed:
        save_instruction_snapshot(HARNESS_BY_NAME[name], target_home, settings, skills_by_family, environ=env)
    _write_settings(settings_file, settings)
    result = _build_result(
        normalized_action,
        tuple(changed),
        env_overrides,
        target_home,
        settings,
        controls_by_version,
        selected_families[-1],
        skills_by_family,
    )
    print(result, file=sys.stderr)
    return result
