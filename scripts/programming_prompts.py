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
from dataclasses import dataclass
from pathlib import Path

try:
    from acc_logging_utils import get_logger
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger


logger = get_logger(__name__)

SKILL_NAME = "general-programming-guidelines"
MARKER_START = f"<!-- programming-prompts:{SKILL_NAME}:start -->"
MARKER_END = f"<!-- programming-prompts:{SKILL_NAME}:end -->"
DEFAULT_PROMPTS_DIR_NAME = "programming_prompts"
SETTINGS_KEY = "programming_prompts"
TRUTHY = frozenset({"1", "true", "yes", "y", "on", "enable", "enabled"})
FALSY = frozenset({"0", "false", "no", "n", "off", "disable", "disabled"})
ACTION_NAMES = frozenset({"enable", "disable", "status"})

LogFunction = Callable[[str], None]


class ProgrammingPromptError(ValueError):
    """Raised when a prompt lifecycle operation cannot be completed safely."""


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

    def skill_path(self, home: Path) -> Path:
        """Return the native skill directory managed for this harness."""
        return self.home_path(home) / self.skill_relative

    def skill_paths(self, home: Path) -> tuple[Path, ...]:
        """Return primary and legacy native skill paths for this harness."""
        return (self.skill_path(home),) + tuple(home / relative for relative in self.extra_skill_relatives)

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


@dataclass(frozen=True)
class OperationResult:
    """Result of one ``acc pp`` operation.

    Args:
        action: Requested global action (``enable``, ``disable``, or ``status``).
        changed: Harness names selected for this operation, in catalog order.
        env_overrides: Per-harness environment variables that participated.
        statuses: Effective final state for every supported harness.
    """

    action: str
    changed: tuple[str, ...]
    env_overrides: tuple[str, ...]
    statuses: dict[str, bool]

    def render(self) -> str:
        """Render a concise report with enabled and disabled harnesses."""
        lines = [f"Programming prompts: {self.action}"]
        if self.changed:
            lines.append("Harnesses updated: " + ", ".join(self.changed))
        else:
            lines.append("Harnesses updated: none")
        if self.env_overrides:
            lines.append("Environment overrides used: " + ", ".join(self.env_overrides))
        lines.append("Harness status:")
        for spec in HARNESS_SPECS:
            state = "enabled" if self.statuses.get(spec.name, False) else "disabled"
            lines.append(f"  {spec.name} ({spec.title}): {state}")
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
    configured = _read_settings(settings_path or default_settings_path()).get(SETTINGS_KEY, {})
    if not isinstance(configured, dict) or configured.get(normalized_name) is not False:
        return None
    entries = ",".join(
        f'{{name="{name}",enabled=false}}'
        for name in PROGRAMMING_SKILL_CONFIG_NAMES
    )
    return f"skills.config=[{entries}]"


def _write_settings(path: Path, settings: dict) -> None:
    """Atomically write the persistent settings object."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(settings, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def _source_from_value(value: str | Path, home: Path) -> Path | None:
    """Resolve a source directory or skill file to its canonical ``SKILL.md``."""
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = home / candidate
    if candidate.is_dir():
        candidate = candidate / "skills" / SKILL_NAME / "SKILL.md"
    if candidate.is_file():
        return candidate.resolve()
    return None


def resolve_source(
    *,
    home: Path | None = None,
    source: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> Path | None:
    """Find the authoritative ``SKILL.md`` used by ``enable``.

    ``source`` is preferred for tests and callers that already resolved the
    checkout. Production calls use ``PROGRAMMING_PROMPTS_DIR`` and otherwise
    fall back to the conventional ``~/projects/programming_prompts`` checkout.
    """
    target_home = home or Path.home()
    if source is not None:
        return _source_from_value(source, target_home)
    env = environ if environ is not None else os.environ
    prompts_dir = env.get("PROGRAMMING_PROMPTS_DIR", "")
    if prompts_dir:
        resolved = _source_from_value(prompts_dir, target_home)
        if resolved:
            return resolved
    return _source_from_value(
        target_home / "projects" / DEFAULT_PROMPTS_DIR_NAME,
        target_home,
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


def _managed_block(body: str) -> str:
    """Wrap a skill body in the markers owned by this module."""
    return f"{MARKER_START}\n{body}\n{MARKER_END}"


def _merge_instruction(path: Path, body: str) -> bool:
    """Insert or replace the managed instruction block in ``path``."""
    current = path.read_text(encoding="utf-8") if path.exists() else ""
    has_start = MARKER_START in current
    has_end = MARKER_END in current
    if has_start != has_end:
        raise ProgrammingPromptError(f"incomplete managed markers in {path}")
    block = _managed_block(body)
    if has_start:
        prefix, remainder = current.split(MARKER_START, 1)
        _old, suffix = remainder.split(MARKER_END, 1)
        updated = f"{prefix}{block}{suffix}"
    else:
        updated = f"{current.rstrip()}\n\n{block}\n" if current.strip() else f"{block}\n"
    if updated == current:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(updated, encoding="utf-8")
    return True


def _remove_instruction(path: Path) -> bool:
    """Remove the managed instruction block while preserving user text."""
    if not path.is_file():
        return False
    current = path.read_text(encoding="utf-8")
    has_start = MARKER_START in current
    has_end = MARKER_END in current
    if not has_start and not has_end:
        return False
    if has_start != has_end:
        raise ProgrammingPromptError(f"incomplete managed markers in {path}")
    prefix, remainder = current.split(MARKER_START, 1)
    _old, suffix = remainder.split(MARKER_END, 1)
    updated = prefix + suffix
    if updated.strip():
        path.write_text(updated.lstrip("\n"), encoding="utf-8")
    else:
        path.unlink()
    return True


def _skill_matches(path: Path, source: Path | None) -> bool:
    """Return whether ``path`` is a skill payload this module may remove."""
    if not path.exists() and not path.is_symlink():
        return False
    if path.is_symlink():
        target = path.resolve()
        return bool(source and target == source.parent) or DEFAULT_PROMPTS_DIR_NAME in target.parts
    if not path.is_dir() or source is None:
        return False
    skill_file = path / "SKILL.md"
    try:
        return skill_file.read_bytes() == source.read_bytes()
    except OSError:
        return False


def _install_skills(spec: HarnessSpec, home: Path, source: Path) -> bool:
    """Install all native skill paths without overwriting user files."""
    changed = False
    for target in spec.skill_paths(home):
        if target.is_symlink() and target.resolve() == source.parent:
            continue
        if target.exists() or target.is_symlink():
            if not _skill_matches(target, source):
                raise ProgrammingPromptError(f"refusing to overwrite unmanaged skill {target}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if spec.copy_skill:
            shutil.copytree(source.parent, target)
        else:
            target.symlink_to(source.parent, target_is_directory=True)
        changed = True
    return changed


def _remove_skills(spec: HarnessSpec, home: Path, source: Path | None) -> bool:
    """Remove only matching managed skill paths for one harness."""
    changed = False
    for target in spec.skill_paths(home):
        if not _skill_matches(target, source):
            continue
        if target.is_symlink() or target.is_file():
            target.unlink()
        else:
            shutil.rmtree(target)
        changed = True
    return changed


def _env_controls(environ: Mapping[str, str]) -> tuple[dict[str, str | None], tuple[str, ...]]:
    """Read per-harness action variables.

    ``AGENT_COMMAND_CENTER_PP_*`` is accepted as a compatibility alias for
    installations that use the longer ACC namespace.
    """
    controls: dict[str, str | None] = {}
    used: list[str] = []
    for spec in HARNESS_SPECS:
        for prefix in ("ACC_PP_", "AGENT_COMMAND_CENTER_PP_"):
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


def _has_managed_content(spec: HarnessSpec, home: Path) -> bool:
    """Detect managed instruction markers or a managed skill path."""
    for path in spec.instruction_paths(home):
        if not path.is_file():
            continue
        try:
            if MARKER_START in path.read_text(encoding="utf-8"):
                return True
        except OSError:
            continue
    return any(path.exists() or path.is_symlink() for path in spec.skill_paths(home))


def _statuses(
    home: Path,
    settings: dict,
    controls: Mapping[str, str | None],
) -> dict[str, bool]:
    """Resolve effective enabled state for every harness."""
    configured = settings.get(SETTINGS_KEY, {})
    if not isinstance(configured, dict):
        configured = {}
    result: dict[str, bool] = {}
    for spec in HARNESS_SPECS:
        override = controls.get(spec.name)
        if override in {"enable", "disable"}:
            result[spec.name] = override == "enable"
        elif spec.name in configured:
            result[spec.name] = bool(configured[spec.name])
        else:
            result[spec.name] = _has_managed_content(spec, home)
    return result


def apply_action(
    action: str,
    *,
    selectors: Iterable[str] | None = None,
    home: Path | None = None,
    source: Path | None = None,
    settings_path: Path | None = None,
    environ: Mapping[str, str] | None = None,
    append_log: LogFunction = noop_log,
) -> OperationResult:
    """Enable or disable native programming prompts for selected harnesses.

    Args:
        action: ``enable`` or ``disable``. ``status`` is accepted for callers
            that only need the final report and performs no filesystem changes.
        selectors: Harness names such as ``ca`` and ``cca``. Empty selectors
            target every harness unless per-harness environment variables exist.
        home: Target user's home; defaults to ``Path.home()``.
        source: Authoritative ``SKILL.md`` for enable operations.
        settings_path: Persistent settings file; defaults below ``home``.
        environ: Environment mapping used for ``ACC_PP_<HARNESS>`` controls.
        append_log: Tracker-facing logger for action and boundary diagnostics.

    Returns:
        An ``OperationResult`` containing every harness's final effective state.
    """
    normalized_action = (action or "").strip().lower()
    if normalized_action not in ACTION_NAMES:
        raise ProgrammingPromptError("pp action must be enable, disable, or status")
    target_home = (home or Path.home()).expanduser().resolve()
    settings_file = settings_path or default_settings_path(target_home)
    env = environ if environ is not None else os.environ
    controls, env_overrides = _env_controls(env)
    cli_selectors = _normalize_selectors(selectors)
    targets = cli_selectors or tuple(spec.name for spec in HARNESS_SPECS if spec.name in controls) or HARNESS_NAMES
    resolved_source = resolve_source(home=target_home, source=source, environ=env)
    if normalized_action == "status":
        return OperationResult(
            action=normalized_action,
            changed=(),
            env_overrides=env_overrides,
            statuses=_statuses(target_home, _read_settings(settings_file), controls),
        )
    if any((controls.get(name) or normalized_action) == "enable" for name in targets) and resolved_source is None:
        raise ProgrammingPromptError(
            "programming prompt source not found; set PROGRAMMING_PROMPTS_DIR"
        )
    body = _source_body(resolved_source) if resolved_source else ""
    settings = _read_settings(settings_file)
    configured = settings.setdefault(SETTINGS_KEY, {})
    if not isinstance(configured, dict):
        configured = {}
        settings[SETTINGS_KEY] = configured

    for spec in HARNESS_SPECS:
        if spec.name not in targets:
            continue
        effective_action = controls.get(spec.name) or normalized_action
        if effective_action == "enable":
            for instruction in spec.instruction_paths(target_home):
                _merge_instruction(instruction, body)
            _install_skills(spec, target_home, resolved_source)  # type: ignore[arg-type]
            configured[spec.name] = True
            message = f"programming prompts enabled harness={spec.name}"
        else:
            for instruction in spec.instruction_paths(target_home):
                _remove_instruction(instruction)
            _remove_skills(spec, target_home, resolved_source)
            configured[spec.name] = False
            message = f"programming prompts disabled harness={spec.name}"
        logger.info(message)
        append_log(message)

    _write_settings(settings_file, settings)
    statuses = _statuses(target_home, settings, controls)
    return OperationResult(
        action=normalized_action,
        changed=tuple(targets),
        env_overrides=env_overrides,
        statuses=statuses,
    )
