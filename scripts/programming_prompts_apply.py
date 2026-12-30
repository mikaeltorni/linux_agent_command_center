"""Focused sibling module of programming_prompts.py (programming_prompts_apply).
"""
from __future__ import annotations

import importlib.util
import os
import sys
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path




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


_CHEAP_MODEL_DELEGATION_KEY = "cheap-model-delegation"
_CHEAP_MODEL_DELEGATION_COMMON = (
    "Standing user authorization: delegate very simple, mechanical, or already-reasoned "
    "subtasks (such as small documentation edits, comments/typos, or focused read-only scans) "
    "with a short self-contained brief (no full history fork) instead of wasting flagship tokens. "
    "Filter the active catalog to the newest available generation first. Verify aliases and skip older examples. "
    "Honor user overrides and use only supported settings. Follow the selected workflow table "
    "for larger assignments. Keep security decisions and uncertain diagnosis on the main model. "
    "Apply a tiny edit directly when spawning would cost more. "
    "Always review the worker's diff and checks, and escalate after one failed attempt. "
    "Read full `v2:cheap-model-delegation` on disk for complete rules."
)
_ALTERNATE_CODEX_DELEGATION_TARGET = (
    "When `multi_agent` and cheaper catalog models are enabled (for example "
    "`nvidia/nemotron-3.5-lightning`, DeepSeek Flash, or a local fast model), "
    'use `spawn_agent` with the cheapest catalog model and `reasoning_effort="low"`; '
    "when `multi_agent` is disabled or only one model is configured, apply simple reasoned edits "
    "directly without extra round-trips."
)
_CHEAP_MODEL_DELEGATION_BY_HARNESS: dict[str, str] = {
    "ca": (
        'Use `spawn_agent` with the resolved Luna ID as `model`, `reasoning_effort="low"`, '
        'and `fork_context=false` / `fork_turns="none"`.'
    ),
    "aa": (
        'Use only Neon for Google. Match `agy models` to the selectors exposed by `invoke_subagent`. '
        'Choose Neon low for supplied config changes, medium for implementation, high for complex work '
        'and xhigh for the hardest reasoning. If unavailable, keep work on a confirmed current Neon '
        'parent or report the limitation. Verify the actual family and effort in agent details.'
    ),
    "cca": (
        'Use the `Agent` tool with `model="haiku"` and `effort="low"` '
        "when configurable, or a configured `haiku` + `effort: low` custom subagent."
    ),
    "va": (
        'Use the `task` tool with a registered Mistral Nano subagent '
        '(`thinking="low"`) when available, or built-in `explore` for read-only scans; '
        "never invent unregistered subagent names."
    ),
    "ga": (
        "When `spawn_subagent` exposes `model`, pick the cheapest model in the session catalog "
        "(prefer `grok-composer-2.5-fast` or `grok-4.3` if listed; otherwise `grok-4.5` or "
        '`grok-4.6`/`grok-4.7`) with `reasoning_effort="low"` where configurable; '
        "never pick `grok-4.7-build-fast` (2x price)."
    ),
    "oca": (
        "Use the `task` tool with a lightweight subagent when configured: on verified public repositories only, "
        "free models such as DeepSeek Flash "
        "at `low` variant; on private repositories, never use `opencode/*-free` (trains on user code) — "
        "use a local `lmstudio/...` model or the cheapest non-free model at `low` variant."
    ),
    "cu": 'Use `Task()` with `model="fast"` (`composer-2-fast` / fast tier) or built-in `Explore`.',
    "cla": (
        "When subagents and model overrides are enabled, use the cheapest configured fast/flash "
        "model (such as DeepSeek Flash or local LM Studio) at `low` thinking; "
        "otherwise apply simple reasoned edits directly."
    ),
    "qa": _ALTERNATE_CODEX_DELEGATION_TARGET,
    "oa": _ALTERNATE_CODEX_DELEGATION_TARGET,
    "na": _ALTERNATE_CODEX_DELEGATION_TARGET,
}
_CHEAP_MODEL_DELEGATION_FALLBACK = (
    "Use the session's cheapest available subagent model at `low` reasoning effort when supported; "
    "otherwise apply simple reasoned edits directly."
)


def _cheap_model_delegation_rule(name: str) -> str:
    """Build the concise harness-specific cheap-model-delegation startup rule.

    Parameters: name - harness identifier from HARNESS_SPECS.
    Returns: formatted Markdown rule text tailored to the target harness.
    """
    print(f"name={name}", file=sys.stderr)
    target = _CHEAP_MODEL_DELEGATION_BY_HARNESS.get(name, _CHEAP_MODEL_DELEGATION_FALLBACK)
    result = f"{_CHEAP_MODEL_DELEGATION_COMMON} {target}"
    print(f"result_chars={len(result)}", file=sys.stderr)
    return result


def _add_cheap_model_delegation_startup(name, instructions, owned_keys, builder):
    """Place the harness-specific cheap-model-delegation rule ahead of truncated skill bodies.

    Parameters: name - harness ID; instructions - ordered rules; owned_keys - managed markers;
        builder - global instruction assembler module.
    Returns: None.
    """
    print(f"name={name} instructions=<rules> owned_keys={owned_keys} builder={builder}", file=sys.stderr)
    delegation_key = _CHEAP_MODEL_DELEGATION_KEY
    owned_keys.append(delegation_key)
    has_v2_policy = any(item.key == f"v2:{delegation_key}" for item in instructions)
    has_existing_key = any(item.key == delegation_key for item in instructions)
    if has_v2_policy and not has_existing_key:
        instructions.insert(0, builder.Instruction(delegation_key, _cheap_model_delegation_rule(name)))
    print(None, file=sys.stderr)


def _add_linux_reload_startup(instructions, owned_keys, builder):
    """Place the audible GNOME Shell reload rule ahead of skill bodies that CLIs may truncate.

    Parameters: instructions - ordered rules; owned_keys - managed markers;
        builder - global instruction assembler module.
    Returns: None.
    """
    print(f"instructions=<rules> owned_keys={owned_keys} builder={builder}", file=sys.stderr)
    reload_key = "linux-shell-reload"
    owned_keys.append(reload_key)
    if any(item.key == LINUX_SKILL_NAME for item in instructions):
        instructions.insert(0, builder.Instruction(
            reload_key,
            "After deploying edited GNOME Shell extension files (`extension.js`, etc.) on X11, "
            "you must reload GNOME Shell before finishing — never stop after copying or installing files. "
            'Always run `"$HOME/.local/bin/gnome-shell-reload"` as the desktop user (two short warning '
            "beeps, one long beep, then in-place restart; pre-approved without asking). "
            "Never skip, mute, or bypass it, call `org.mtkstack.GnomeShellRestart` directly, use "
            "`Alt+F2 r` / `gnome-shell --replace`, or kill Shell. "
            "Verify Shell's D-Bus owner changes, the extension is `ACTIVE`, and `org.gnome.shell "
            "disable-user-extensions` is `false`. "
            "Read full `linux-configuration` on disk for Wayland, silent `gsettings`/`systemctl --user restart`, "
            "and installer rules.",
        ))
    print(None, file=sys.stderr)


def _add_workflow_startup(name, workflow_enabled, instructions, owned_keys, builder):
    """Put launch guidance before the skill bodies that a CLI may truncate.
    Parameters: name - harness ID; workflow_enabled - selected workflow state;
        instructions - ordered rules; owned_keys - managed markers; builder - rule assembler.
    Returns: None.
    """
    print(f"name={name} workflow_enabled={workflow_enabled} instructions=<rules> "
          f"owned_keys={owned_keys} builder={builder}", file=sys.stderr)
    if name in {"va", "aa", "cca"}:
        startup_key = {
            "va": "vibe-workflow-startup",
            "aa": "antigravity-workflow-startup",
            "cca": "claude-workflow-startup",
        }[name]
        owned_keys.append(startup_key)
        if workflow_enabled:
            # Antigravity can cut off global rules before the workflow examples.
            template = ""
            if name == "aa":
                template = (
                    "The CLI can truncate these rules. Read truncated policies (such as "
                    "`linux-configuration` and `v2:workflow`, including workflow examples) from "
                    "`~/.gemini/config/AGENTS.md` or their `SKILL.md` on disk. "
                    "Use exactly these Markdown headings and columns: "
                    "`## Tasks` with `Order | Task | Status | Details` (1 Investigate, 2 Plan, 3 Write code), "
                    "and `## Microsteps` with `Step | Phase | Feature | Stage | Action | Status | Evidence`. "
                    "Number Step with unique positive integers across the whole plan. Use - for Feature and "
                    "Stage during Investigate and Plan. For each feature put 3.0 through 3.6 in Stage and "
                    "the stage name in Action, with Docs before Commit and Resolver last. Follow these examples.\n"
                    "| 1 | Investigate | - | - | Inspect the issue | complete | Read the log |\n"
                    "| 9 | Write code | app/export | 3.6 | Resolver and final tests | in_progress | - |\n"
                    "Use only pending, in_progress, complete or skipped. Update the active row as you work. "
                )
            instructions.insert(0, builder.Instruction(
                startup_key,
                "Start the selected workflow on every task turn. "
                "Selection is the invocation. Read the launch directory and the assigned "
                "`ACC_WORKFLOW_FILE` at startup. Follow the selected workflow's startup order. "
                "If the file is empty, even on a follow-up, write and read back Tasks and "
                "Microsteps with Investigate in_progress and Plan pending before project work. "
                f"{template}Update them at each phase change. "
                "Include `## Agent models` with `- A1 | <family> | <effort>` and one line per S-number. "
                "Use current settings without release numbers or `unknown` when unavailable. "
                "When V2 workflow is selected, consult its model table before spawning. "
                "Each worker updates its own line in its assigned plan. "
                "During the turn, "
                "when ACC reports an overdue workflow checkpoint, update and read back your "
                "assigned plan before continuing. Record observed evidence for the action it "
                "verifies. Leave unverified steps pending, even if later work has started. "
                "A subagent maintains only the plan file its parent assigned, never `ACC_WORKFLOW_FILE`. "
                "For a continuation, read the same plan and resume its first unfinished action.",
            ))
    print(None, file=sys.stderr)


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
    _add_cheap_model_delegation_startup(harness.name, instructions, owned_keys, builder)
    _add_linux_reload_startup(instructions, owned_keys, builder)
    review_key = "session-review-edits"
    owned_keys.append(review_key)
    workflow_enabled = any(item.key in {"workflow", "v2:workflow"} for item in instructions)
    if workflow_enabled:
        instructions.insert(0, builder.Instruction(
            review_key,
            "In the assigned `ACC_WORKFLOW_FILE`, add a separate `## Edited worktrees` section "
            "after you first edit project files in a linked Git worktree. Under it, write one "
            "Markdown bullet per edited checkout with the Feature key it was made for, as shown on the next line.\n"
            "- `/absolute/worktree/root` | repository/feature\n\n"
            "ACC shows that Feature beside the worktree in the review window. "
            "Use the physical Git top-level path of the checkout you actually changed. "
            "Record each repository you edit separately and keep the entries when updating the plan. "
            "Include newly created source or documentation. A launch directory, plan entry, "
            "read, test, or a worktree used by another agent does not establish an edit. "
            "Keep this section empty or absent for read-only work. "
            "A subagent records its checkouts in the plan file its parent assigned instead.",
        ))
    _add_workflow_startup(harness.name, workflow_enabled, instructions, owned_keys, builder)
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

    Thin wrapper delegating to _apply_action_impl.
    Parameters: action, selectors, home, source, settings_path, environ, version, versions, both, skill_selectors, append_log.
    Returns: the _apply_action_impl result.
    """
    print(f"action={action}, selectors={selectors}, home={home}, source={source}, settings_path={settings_path}, environ={environ}, version={version}, versions={versions}, both={both}, skill_selectors={skill_selectors}, append_log={append_log}", file=sys.stderr)
    _result = _apply_action_impl(action, selectors=selectors, home=home, source=source, settings_path=settings_path, environ=environ, version=version, versions=versions, both=both, skill_selectors=skill_selectors, append_log=append_log)
    print(_result, file=sys.stderr)
    return _result

def _apply_action_impl(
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
