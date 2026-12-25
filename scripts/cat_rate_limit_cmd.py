"""codex-agent-tracker — rate-limit start and prompt copy commands.
"""
import sys




def cmd_rate_limit_start(args) -> int:
    """Refresh harnesses and probe Codex accounts whose windows need starting.

    Parameters: args - parsed ``s`` command namespace, including automatic and note options.
    Returns: zero on success, one on failed checks, or two outside a Git project for manual runs.
    """
    print(f"args={args}", file=sys.stderr)
    project_path = resolve_project_root()
    if getattr(args, "automatic", False):
        tracker = Path(__file__).resolve()
        worker = tracker.with_name("acc-rate-limit-worker")
        try:
            done = subprocess.run([str(worker), "--once", str(tracker), str(project_path)], check=False, stderr=subprocess.DEVNULL)
            result = done.returncode
        except OSError as exc:
            append_log(f"automatic probe check failed to start: {exc}")
            result = 1
        print(result, file=sys.stderr)
        return result
    try:
        require_git_project_root(project_path)
    except SystemExit:
        print(2, file=sys.stderr)
        return 2
    poll_succeeded = _refresh_configured_rate_limits()
    probes_succeeded = _start_registered_codex_probes(project_path)
    result = 0 if probes_succeeded and poll_succeeded else 1
    append_log(
        f"rate-limit refresh complete probes_ok={probes_succeeded} "
        f"all_harness_poll_ok={poll_succeeded} status={result}"
    )
    print(result, file=sys.stderr)
    return result


def prepare_codex_prompt(args, *, allow_empty: bool = False) -> tuple[str, str, bool]:
    """Build the shared Codex-family prompt before launch or clipboard export.

    Args:
        args: Parsed launcher arguments carrying the prompt and goal controls.
        allow_empty: Preserve the commit aliases' ability to omit a prompt.

    Returns:
        A ``(raw_prompt, final_prompt, supergoal_only)`` tuple. The final value
        is true when ``-sg`` was requested without a prompt and the middle
        value contains the printed research response.
    """
    raw_prompt = prompt_from_args_or_stdin(args.prompt, allow_empty=allow_empty)
    supergoal_repo, supergoal_requested = _supergoal_args(args)
    if not raw_prompt and supergoal_requested:
        return raw_prompt, fetch_supergoal_research(supergoal_repo), True

    prompt = raw_prompt
    if should_prefix_goal(args, supergoal_requested):
        prompt = prefix_goal(prompt)
    research = fetch_supergoal_research(supergoal_repo) if supergoal_requested else ""
    if research:
        search_target = supergoal_repo or "the default repository"
        prompt = f"{prompt}\n\nSearch results for `{search_target}`:\n{research}\n"
    prompt = apply_night_mode_prompt(prompt, getattr(args, "night_mode", False))
    return raw_prompt, prompt, False


def cmd_copy_prompt(args) -> int:
    """Copy a Codex-style prompt to the clipboard and confirm it visibly.

    ``cap`` follows the same prompt joining and default ``/goal`` handling as
    ``ca`` but deliberately never creates a tracked session or starts an
    agent. This makes the resulting text suitable for pasting into Cursor or
    another external coding client.
    """
    raw_prompt, prompt, supergoal_only = prepare_codex_prompt(args)
    if supergoal_only or not raw_prompt:
        append_log("clipboard copy rejected: empty prompt")
        print("cap requires a prompt.", file=sys.stderr)
        return 2
    if not copy_prompt_to_clipboard(prompt):
        return 1
    append_log(f"prompt copied to clipboard length={len(prompt)}")
    notify_prompt_copied()
    return 0
