"""Focused sibling module of programming_prompts.py (programming_prompts_harnesses).
"""
from __future__ import annotations


import json
import os
import pwd
import sys
from dataclasses import dataclass, field
from pathlib import Path


def _process_user_home() -> Path | None:
    """Return the real OS home directory of the current process user.

    Parameters: none.
    Returns: resolved Path from the passwd database, or None if unavailable.
    """
    print("parameters=none", file=sys.stderr)
    try:
        result = Path(pwd.getpwuid(os.getuid()).pw_dir).expanduser().resolve()
    except (KeyError, OSError):
        result = None
    print(result, file=sys.stderr)
    return result


def _env_home_override(home: Path, env_var: str) -> Path | None:
    """Resolve a harness-home environment override only when safe for *home*.

    When ``HOME`` is redirected to an isolated temporary directory (for
    example in tests or staged installs), inherited overrides pointing inside
    the real OS user's home are ignored so isolated runs cannot overwrite live
    harness instruction files such as ``~/.claude/CLAUDE.md``.

    Parameters: home - target user home being configured; env_var - environment variable name to inspect.
    Returns: expanded Path when the override applies to *home*, otherwise None.
    """
    print(f"home={home} env_var={env_var}", file=sys.stderr)
    raw = os.environ.get(env_var, "").strip()
    if not raw:
        print(None, file=sys.stderr)
        return None
    resolved_home = home.expanduser().resolve()
    if resolved_home != Path.home().expanduser().resolve():
        print(None, file=sys.stderr)
        return None
    candidate = Path(raw).expanduser()
    resolved_candidate = candidate.resolve()
    real_home = _process_user_home()
    if real_home is not None and resolved_home != real_home:
        if resolved_candidate == real_home or real_home in resolved_candidate.parents:
            logger.warning(
                "ignoring inherited %s=%s pointing inside real home %s while targeting isolated home %s",
                env_var,
                resolved_candidate,
                real_home,
                resolved_home,
            )
            print(None, file=sys.stderr)
            return None
    print(candidate, file=sys.stderr)
    return candidate


def _codex_account_homes(home: Path) -> tuple[Path, ...]:
    """Read registered Codex homes for the target user without touching auth.

    Honor the live tracker state override only for the actual user's home;
    explicit temporary homes remain isolated for installer verification.

    Parameters: home - target user's home directory.
    Returns: deduplicated tuple of extra Codex account home paths.
    """
    print(f"home={home}", file=sys.stderr)
    state_override = _env_home_override(home, "ACC_TRACKER_STATE_DIR")
    state = state_override if state_override is not None else home / ".local/state/codex-agent-tracker"
    registry = state / "codex-instances.json"
    if not registry.is_file():
        print((), file=sys.stderr)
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
        result = tuple(dict.fromkeys(homes))
        print(result, file=sys.stderr)
        return result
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
        vibe_override = _env_home_override(home, "VIBE_HOME") if self.name == "va" else None
        if vibe_override is not None:
            result = vibe_override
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
        if self.name == "cca":
            claude_override = _env_home_override(home, "CLAUDE_CONFIG_DIR")
            if claude_override is not None:
                paths += (claude_override / "skills" / native_name,)
        if self.name == "ga":
            grok_override = _env_home_override(home, "GROK_HOME")
            if grok_override is not None:
                paths += (grok_override / "skills" / native_name,)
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
            codex_override = _env_home_override(home, "CODEX_HOME")
            if codex_override is not None:
                paths += (codex_override / "AGENTS.md",)
        if self.name == "cca":
            claude_override = _env_home_override(home, "CLAUDE_CONFIG_DIR")
            if claude_override is not None:
                paths += (claude_override / "CLAUDE.md",)
        if self.name == "ga":
            grok_override = _env_home_override(home, "GROK_HOME")
            if grok_override is not None:
                paths += (grok_override / "AGENTS.md",)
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
