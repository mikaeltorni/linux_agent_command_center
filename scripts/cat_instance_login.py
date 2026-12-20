"""codex-agent-tracker — prompt annotation and codex instance login/selection commands.
"""
import os
import sys

from programming_prompts import (
    HARNESS_BY_NAME,
    HARNESS_NAMES,
    HARNESS_SPECS,
    ProgrammingPromptError,
    apply_action as apply_programming_prompt_action,
    annotate_prompt_with_selected_skills,
    codex_skill_config_override,
    skill_in_use,
)




def annotate_agent_prompt(kind: str, prompt: str, *, no_skills: bool = False) -> str:
    """Append selected skills with the runtime's native prompt protocol.

    Args:
        kind: Agent runtime kind.
        prompt: User prompt, including any ACC goal prefix.
        no_skills: Return the prompt unchanged without selected-skill text.

    Returns:
        The original prompt or its selected-skill annotation.
    """
    if no_skills:
        append_log(
            f"programming prompt annotation skipped kind={kind} "
            "reason=no-skills"
        )
        return prompt
    if os.environ.get(RATE_LIMIT_PROBE_ENV, "").strip().lower() in TRUTHY:
        append_log(
            f"programming prompt annotation skipped kind={kind} "
            f"reason={RATE_LIMIT_PROBE_ENV}"
        )
        return prompt
    harness_name = AGENT_HARNESS_FOR_KIND.get(kind) or CODEX_PROGRAMMING_PROMPT_HARNESS_FOR_KIND.get(kind)
    if not harness_name:
        return prompt
    return annotate_prompt_with_selected_skills(
        prompt,
        harness_name,
        settings_path=SETTINGS_FILE,
    )


def _spawn_codex_instance_login(command: str, **kwargs) -> int:
    """Open a terminal for ``codex login`` without wrapping it as an agent.

    Tests patch this name on the tracker module so create never flashes a
    window. Production uses the shared session terminal launcher.

    Args:
        command: Shell command that runs isolated ``codex login``.
        **kwargs: Forwarded to :func:`spawn_terminal_with_command` (title, kind).

    Returns:
        0 when a terminal was spawned, otherwise the launcher status.
    """
    return spawn_terminal_with_command(command, **kwargs)


def _reload_retargeted_wrapped_session(session_id: str) -> bool:
    """Resume the preserved conversation inside the existing attached pane.

    Retarget preflight links the original rollout into the destination home.
    Pass that exact id explicitly; latest-thread heuristics must not replace
    the user's conversation during an account switch.

    Args:
        session_id: ACC session registry id.

    Returns:
        True when the pane was recreated.
    """
    entry = get_session(session_id) or {}
    runtime_id = str(entry.get("runtime_session_id") or "")
    return bool(runtime_id) and reload_session(
        session_id,
        runtime_session_id=runtime_id,
    )


def cmd_codex_instance(argv: list[str]) -> int:
    """Dispatch ``acc ca instance create|list|remove|retarget``.

    Args:
        argv: Tokens after the reserved ``instance`` word.

    Returns:
        Process exit status from :func:`run_instance_command`.
    """
    append_log(f"codex instance command argv={argv!r}")
    return run_instance_command(
        argv,
        spawn_terminal=_spawn_codex_instance_login,
        reload_session_fn=_reload_retargeted_wrapped_session,
    )


def cmd_select_codex_instance(args) -> int:
    """Switch the persisted ChatGPT login without launching an agent.

    ``cat2`` only changes which account later ``ca`` runs, Harbor jobs, and a
    bare ``codex`` invocation use, so a benchmark or script started afterwards
    bills the intended login. Flags and prompts are rejected so it can never be
    mistaken for ``ca2``, which would start an agent.

    Args:
        args: Parsed ``codex-select`` namespace with ``instance_id`` and
            any leftover tokens in ``extra``.

    Returns:
        0 on success, 2 when extra arguments are present or the id is unknown.
    """
    extra = [token for token in (getattr(args, "extra", None) or []) if token != "--"]
    if extra:
        append_log(f"codex-select rejected extra argv={extra!r}")
        print(
            "catN only switches the Codex login; it does not take flags or a prompt.",
            file=sys.stderr,
        )
        print("Launch with ca2 -l -6 \"prompt\", or run ca after cat2.", file=sys.stderr)
        return 2
    try:
        instance_id = int(str(args.instance_id))
        row = select_instance(instance_id)
    except (TypeError, ValueError, CodexInstanceError) as exc:
        append_log(f"codex-select failed: {exc}")
        print(f"acc: {exc}", file=sys.stderr)
        return 2
    label = str(row.get("label") or "").strip()
    suffix = f" label={label}" if label else ""
    print(f"selected Codex instance {row['id']} home={row['home']}{suffix}")
    append_log(f"codex-select id={row['id']} home={row['home']}")
    return 0
