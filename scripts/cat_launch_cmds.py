"""codex-agent-tracker — per-harness launch/resume command handlers.
"""
import json
import os
import re
import subprocess
import sys
from urllib import error, parse, request
from pathlib import Path




def _provider_options(kind, model, commit=False, resume=False):
    """Request runtime-specific launch keywords from the native dispatcher.
    Parameters: kind - provider; model - selected model; commit - commit mode; resume - continuation mode.
    Returns: keyword arguments for the launch hook.
    """
    print(f"kind={kind} model={model} commit={commit} resume={resume}", file=sys.stderr)
    result = acc_native.call(None, "provider_launch", action="options", kind=kind,
                             model=model, commit=commit, resume=resume)
    print(result, file=sys.stderr)
    return result


def _provider_prompt(prompt, repository, requested, recursive=False):
    """Fetch optional research and pass it to the native prompt builder.
    Parameters: prompt - goal-adjusted prompt; repository - requested target; requested - fetch research; recursive - Claude loop mode.
    Returns: prepared provider prompt.
    """
    print(f"prompt=<private> repository=<private> requested={requested} recursive={recursive}", file=sys.stderr)
    research = fetch_supergoal_research(repository) if requested else ""
    result = acc_native.call(None, "provider_launch", action="prompt", prompt=prompt,
                             recursive=recursive, repository=repository, research=research)
    print("result=<private prompt>", file=sys.stderr)
    return result


def vibe_goal_text(prompt: str) -> str:
    """Express ACC's goal prefix as text understood by Vibe's interactive CLI.

    Parameters: prompt - prepared ACC prompt, potentially prefixed with /goal.
    Returns: Vibe-compatible prompt preserving the user's goal.
    """
    print("prompt=<private>", file=sys.stderr)
    result = acc_native.call(None, "provider_launch", action="vibe", prompt=prompt)
    print("result=<private prompt>", file=sys.stderr)
    return result


def antigravity_selection(model, effort):
    """Select the native model tier, defaulting to Neon Medium.

    Parameters: model - parsed identifier or alias; effort - requested effort.
    Returns: native model slug and any remaining native effort option.
    """
    print(f"model={model} effort={effort}", file=sys.stderr)
    model = resolve_model_flag("antigravity", model or "neon") or model
    selection = acc_native.call(
        None, "provider_launch", action="antigravity", model=model, effort=effort,
        catalog=[(spec.model, spec.label, spec.efforts) for spec in model_specs("antigravity")],
    )
    if isinstance(selection, str):
        raise ValueError(selection)
    result = tuple(selection)
    print(result, file=sys.stderr)
    return result


def _grok_model(args):
    """Read Grok's configured model when no explicit selector was supplied.
    Parameters: args - parsed model options.
    Returns: the selected model or None.
    """
    print("args=<private launch>", file=sys.stderr)
    model = args.model or default_model_for_kind("grok") or None
    if model and not args.model:
        append_log(f"grok model selected from GROK_CODEX_MODEL model={model}")
    print(model, file=sys.stderr)
    return model


def _grok_picker(args, project):
    """Open the interactive history picker using the current project instance.
    Parameters: args - model and reasoning selectors; project - launch directory.
    Returns: 127 if execution returns.
    """
    print(f"args=<private> project={project}", file=sys.stderr)
    project_name = human_project_name(project)
    with locked_state() as state:
        instance = active_project_instance_number(state, project, "grok")
    env = agent_metadata_env("grok", project, project_name, instance)
    command = acc_native.call(
        None, "provider_launch", action="picker",
        command=[AGENT_TYPES["grok"]["command"], *AGENT_TYPES["grok"].get("args", [])],
        selectors=runtime_selector_args("grok", _grok_model(args), args.reasoning_effort),
    )
    append_log("grok interactive resume picker requested")
    exec_agent_command("grok", project, env, command)
    print(127, file=sys.stderr)
    return 127


def _dispatch_launch(args, kind, command, *, resume=False):
    """Apply native shortcut routing before reading stdin or preparing a provider.
    Parameters: args - parsed options; kind - runtime; command - default alias; resume - continuation mode.
    Returns: shortcut, validation or execution status.
    """
    print(f"args=<private> kind={kind} command={command} resume={resume}", file=sys.stderr)
    command = getattr(args, "command", command)
    commit = getattr(args, "commit_mode", False)
    route, operand = acc_native.call(
        None, "provider_launch", action="route", kind=kind, command=command,
        tokens=args.prompt, commit=commit, resume=resume,
        tty=resume and sys.stdin.isatty(), catalog=args.prompt == ["ls"] and bool(model_specs(kind)),
    )
    if route == "instance":
        result = cmd_codex_instance(operand)
    elif route == "models":
        print(format_model_list(kind, operand))
        result = 0
    elif route == "picker":
        result = _grok_picker(args, resolve_project_root())
    else:
        result = _prepare_launch(args, kind, command, commit, resume)
    print(result, file=sys.stderr)
    return result


def _prepare_launch(args, kind, command, commit, resume):
    """Resolve prompt input and check public model restrictions before launch effects.
    Parameters: args - parsed options; kind - provider; command - alias; commit - commit mode; resume - continuation mode.
    Returns: research, validation or provider status.
    """
    print(f"args=<private> kind={kind} command={command} commit={commit} resume={resume}", file=sys.stderr)
    project = None if kind in {"antigravity", "vibe"} else resolve_project_root()
    repository, research = _supergoal_args(args)
    if kind == "antigravity":
        raw = " ".join(args.prompt).strip()
    else:
        raw = prompt_from_args_or_stdin(args.prompt, allow_empty=commit or kind == "vibe")
    plan = acc_native.call(
        None, "provider_launch", action="plan", kind=kind, command=command,
        present=bool(raw), research=research, commit=commit, resume=resume,
        probe=os.environ.get(RATE_LIMIT_PROBE_ENV, "").strip().lower() in TRUTHY,
        pinned=bool(os.environ.get(ACC_CODEX_INSTANCE_ENV, "").strip()),
        goal=bool(getattr(args, "goal", False)), no_goal=bool(getattr(args, "no_goal", False)),
        recursive=bool(getattr(args, "recursive", False)),
    )
    if plan.get("research"):
        print(fetch_supergoal_research(repository))
        print(0, file=sys.stderr)
        return 0
    if "error" in plan:
        print(plan["error"], file=sys.stderr)
        print(2, file=sys.stderr)
        return 2
    model = getattr(args, "model", None)
    if kind == "opencode":
        effective_model = model or default_model_for_kind(kind)
        error = enforce_public_repo_model_policy(kind, effective_model, project)
        if error:
            print(error, file=sys.stderr)
            print(2, file=sys.stderr)
            return 2
    prompt = raw
    if plan["goal"] == "force" or (plan["goal"] == "default" and should_prefix_goal(args, research)):
        prompt = prefix_goal(prompt)
    prompt = _provider_prompt(prompt, repository, research, plan["recursive"])
    night = getattr(args, "night_mode", False)
    if plan["night_first"]:
        prompt = apply_night_mode_prompt(prompt, night)
    if kind == "antigravity":
        try:
            model, effort = antigravity_selection(model, args.reasoning_effort)
        except ValueError as exc:
            print(f"aa: {exc}", file=sys.stderr)
            print(2, file=sys.stderr)
            return 2
    else:
        effort = getattr(args, "reasoning_effort", None)
    if plan["title"] == "raw":
        set_terminal_prompt_title(build_window_title(raw, project))
    elif plan["title"] == "probe":
        append_log("rate-limit probe skipped terminal title summarization")
    elif plan["title"] == "summary":
        set_launch_prompt_title(kind, raw, resolve_project_root() if project is None else project)
    if plan["skill"] == "claude":
        prompt = apply_claude_commit_skill(prompt)
    elif plan["skill"] == "codex":
        prompt = apply_commit_skill(prompt)
    if not plan["night_first"]:
        prompt = apply_night_mode_prompt(prompt, night)
    if kind == "opencode":
        result = _execute_opencode(args, project, raw, prompt, effective_model, commit, resume)
    else:
        if kind == "vibe":
            prompt = vibe_goal_text(prompt) if raw else ""
        if kind == "grok":
            model = _grok_model(args)
        result = _start_provider(args, kind, project, raw, prompt, model, effort, commit, resume, plan["priority"])
    print(result, file=sys.stderr)
    return result


def _start_provider(args, kind, project, raw, prompt, model, effort, commit, resume, priority):
    """Invoke the launch hook while scoping a preferred CX instance to this call.
    Parameters: args - options; kind - provider; project - launch root; raw - note text; prompt - prepared input;
        model - selected model; effort - reasoning level; commit - commit mode; resume - continuation; priority - consult CX priority.
    Returns: the launch hook status.
    """
    print(f"args=<private> kind={kind} project={project} raw=<private> prompt=<private> model={model} "
          f"effort={effort} commit={commit} resume={resume} priority={priority}", file=sys.stderr)
    kwargs = _provider_options(kind, model, commit, resume)
    if commit:
        kwargs["completion_message"] = completion_message_for_project(human_project_name(project))
    explicit = os.environ.get(ACC_CODEX_INSTANCE_ENV)
    instance = 0
    if priority:
        from codex_failover import preferred_cx_launch

        instance = preferred_cx_launch()
    if instance:
        os.environ[ACC_CODEX_INSTANCE_ENV] = str(instance)
    try:
        if not resume:
            kwargs["note_text"] = launch_note_text(args, raw, commit_mode=commit)
            kwargs["image_paths"] = getattr(args, "images", [])
        result = launch_agent(kind, prompt, reasoning_effort=effort,
                              no_skills=getattr(args, "no_skills", False), **kwargs)
    finally:
        if instance:
            if explicit is None:
                os.environ.pop(ACC_CODEX_INSTANCE_ENV)
            else:
                os.environ[ACC_CODEX_INSTANCE_ENV] = explicit
    print(result, file=sys.stderr)
    return result


def cmd_launch_antigravity(args) -> int:
    """Open Antigravity's interactive terminal through ACC.

    Prompt launches run as goals: with auto-``/goal`` on by default the prompt
    is prefixed with ``/goal`` (like ``ca``/``ga``), unless it already starts
    with ``/goal`` or ``-ng`` suppresses it for this run.

    Parameters: args - parsed prompt, images, goal and note options, model and effort selectors.
    Returns: native launcher status.
    """
    print("args=<private launch>", file=sys.stderr)
    result = _dispatch_launch(args, "antigravity", "aa")
    print(result, file=sys.stderr)
    return result


def cmd_launch_vibe(args) -> int:
    """Launch Vibe interactively with ACC prompt and session conventions.

    Parameters: args - parsed Vibe launcher options and prompt tokens.
    Returns: runtime launch status, or the supergoal response status.
    """
    print("args=<private launch>", file=sys.stderr)
    result = _dispatch_launch(args, "vibe", "va")
    print(result, file=sys.stderr)
    return result


def cmd_launch_codex(args) -> int:
    """Handle a Codex-family launch (``ca``/``cx`` or ``oa`` openrouter).

    Parameters: args - parsed launch options.
    Returns: the launch or account command status.
    """
    print("args=<private launch>", file=sys.stderr)
    try:
        apply_codex_instance_arg(args)
    except CodexInstanceError as exc:
        append_log(f"codex instance select failed: {exc}")
        print(f"acc: {exc}", file=sys.stderr)
        print(2, file=sys.stderr)
        return 2
    result = _dispatch_launch(args, getattr(args, "kind", "codex"), "ca")
    print(result, file=sys.stderr)
    return result


def cmd_launch_claude(args) -> int:
    """Launch Claude Code with ACC prompt conventions.

    Parameters: args - parsed Claude options and prompt.
    Returns: launch or information-command status.
    """
    print("args=<private launch>", file=sys.stderr)
    result = _dispatch_launch(args, "claude", "cca")
    print(result, file=sys.stderr)
    return result


def cmd_launch_cline(args) -> int:
    """Launch Cline with ACC project context, title, and prompt conventions.

    Parameters: args - parsed Cline options and prompt.
    Returns: runtime launch or validation status.
    """
    print("args=<private launch>", file=sys.stderr)
    result = _dispatch_launch(args, "cline", "cla")
    print(result, file=sys.stderr)
    return result


def cmd_launch_opencode(args) -> int:
    """Launch OpenCode through the shared dispatcher and tmux session wrap.
    Parameters: args - parsed OpenCode options.
    Returns: runtime launch or validation status.
    """
    print("args=<private launch>", file=sys.stderr)
    result = _dispatch_launch(args, "opencode", "oca")
    print(result, file=sys.stderr)
    return result


def cmd_resume_opencode(args) -> int:
    """Resume the latest OpenCode session with an optional follow-up prompt.
    Parameters: args - parsed OpenCode options.
    Returns: runtime launch or validation status.
    """
    print("args=<private launch>", file=sys.stderr)
    result = _dispatch_launch(args, "opencode", "ocr", resume=True)
    print(result, file=sys.stderr)
    return result


def cmd_launch_grok(args) -> int:
    """Launch Grok with ACC project context and g-prefixed conventions.

    Parameters: args - parsed frontend options.
    Returns: runtime status code, including validation or cancellation results.
    """
    print("args=<private launch>", file=sys.stderr)
    result = _dispatch_launch(args, "grok", "ga")
    print(result, file=sys.stderr)
    return result


def cmd_resume_grok(args) -> int:
    """Open Grok's global session picker or continue the newest session.

    A bare interactive ``gr`` starts Grok's TUI with its ``/resume`` history
    picker open and resumes the selected session inside the full interface.
    Supplying a prompt preserves the direct ``--continue`` workflow.

    Parameters: args - parsed frontend options.
    Returns: runtime status code, including validation or cancellation results.
    """
    print("args=<private launch>", file=sys.stderr)
    result = _dispatch_launch(args, "grok", "gr", resume=True)
    print(result, file=sys.stderr)
    return result


def default_opencode_variant() -> str:
    """Read the default OpenCode reasoning variant.
    Parameters: none.
    Returns: the configured variant or high.
    """
    print("parameters=none", file=sys.stderr)
    result = os.environ.get("OPENCODE_VARIANT", "high")
    print(result, file=sys.stderr)
    return result


def _opencode_config(raw):
    """Decode optional settings before sending them to the model selector.
    Parameters: raw - JSON configuration text or None.
    Returns: the decoded value or None when absent or malformed.
    """
    print("raw=<private configuration>", file=sys.stderr)
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        data = None
    print("data=<private configuration>", file=sys.stderr)
    return data


def build_opencode_config_content(
    model_id: str | None,
    variant: str | None = None,
    existing: str | None = None,
) -> str:
    """Build OPENCODE_CONFIG_CONTENT JSON selecting the model and variant for standalone OpenCode v2.

    Parameters: model_id - provider/model identifier (may include #variant); variant - optional variant override; existing - optional prior JSON config string.
    Returns: serialized JSON string for OPENCODE_CONFIG_CONTENT.
    """
    print(f"model_id={model_id} variant={variant} existing={bool(existing)}", file=sys.stderr)
    data = acc_native.call(
        None, "opencode_launch", action="configure", model=model_id,
        variant=variant, data=_opencode_config(existing),
    )
    result = json.dumps(data, separators=(",", ":"))
    print("result=<private configuration>", file=sys.stderr)
    return result


def _extract_model_from_opencode_config(raw: str) -> str:
    """Extract the configured model id from an OPENCODE_CONFIG_CONTENT JSON string.

    Parameters: raw - OPENCODE_CONFIG_CONTENT environment value.
    Returns: model string if present, otherwise an empty string.
    """
    print(f"raw_len={len(raw or '')}", file=sys.stderr)
    result = acc_native.call(None, "opencode_launch", action="config_model", data=_opencode_config(raw))
    print(result, file=sys.stderr)
    return result


def sync_opencode_state_variant(model_id: str | None, variant: str | None) -> None:
    """Keep OpenCode's model.json variant map aligned with the ACC launch flag.

    Parameters: model_id - provider/model identifier; variant - requested OpenCode variant or 'default'.
    Returns: None.
    """
    print(f"model_id={model_id} variant={variant}", file=sys.stderr)
    state_home = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local/state"))
    model_json = state_home / "opencode" / "model.json"
    try:
        data = json.loads(model_json.read_text(encoding="utf-8")) if model_json.is_file() else {}
        data = acc_native.call(
            None, "opencode_launch", action="state", model=model_id, variant=variant, data=data,
        )
        if data is None:
            print(None, file=sys.stderr)
            return
        model_json.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = model_json.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        tmp_path.replace(model_json)
    except (OSError, ValueError):
        pass
    print(None, file=sys.stderr)


def build_opencode_launch_command(
    *,
    prompt: str = "",
    resume: bool = False,
    variant_override: str | None = None,
    model: str | None = None,
    image_paths: list[str] | None = None,
) -> list[str]:
    """Build a normal OpenCode v2 TUI argv (--standalone --auto), with cached image context.

    Parameters: prompt - task prompt; resume - whether to continue a session; variant_override - ignored on argv (applied via OPENCODE_CONFIG_CONTENT); model - ignored on argv (applied via OPENCODE_CONFIG_CONTENT); image_paths - validated attached images.
    Returns: the complete OpenCode v2 argument vector.
    """
    print(f"prompt=<private> resume={resume} variant_override={variant_override} model={model} image_paths=<private>", file=sys.stderr)
    executable = AGENT_TYPES["opencode"]["command"]
    _unused_command, prompt = apply_image_inputs(
        "opencode", [], prompt, image_paths or []
    )
    command = [executable, *AGENT_TYPES["opencode"].get("args", [])]
    _selector_result = acc_native.call(
        None, "opencode_launch", action="launch", command=command, prompt=prompt, resume=resume,
    )
    print("result=<private command>", file=sys.stderr)
    return _selector_result


def parse_github_owner_repo(remote_url: str) -> str | None:
    """Extract an owner/repo slug from a GitHub HTTPS or SSH remote URL.

    Parameters: remote_url - Git remote URL string.
    Returns: owner/repo slug when the URL targets github.com, or None otherwise.
    """
    print("remote_url=<private remote>", file=sys.stderr)
    slug = acc_native.call(None, "provider_launch", action="github", remote=remote_url or "")
    print(slug, file=sys.stderr)
    return slug


def verify_public_repository(project_path: str) -> tuple[bool, str]:
    """Verify fail-closed that project_path is a Git checkout of a PUBLIC GitHub repository.

    Parameters: project_path - directory where the agent would launch.
    Returns: tuple of (is_public, repo_slug_or_reason).
    """
    print(f"project_path={project_path}", file=sys.stderr)
    if not project_path:
        result = (False, "project path is empty")
        print(result, file=sys.stderr)
        return result
    try:
        inside = subprocess.run(
            ["git", "-C", project_path, "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        result = (False, f"git check failed ({exc})")
        print(result, file=sys.stderr)
        return result
    if inside.returncode != 0 or inside.stdout.strip().lower() != "true":
        result = (False, f"{project_path} is not a Git repository")
        print(result, file=sys.stderr)
        return result
    try:
        remote = subprocess.run(
            ["git", "-C", project_path, "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        result = (False, f"git remote lookup failed ({exc})")
        print(result, file=sys.stderr)
        return result
    remote_url = remote.stdout.strip()
    if remote.returncode != 0 or not remote_url:
        result = (False, f"{project_path} has no 'origin' Git remote")
        print(result, file=sys.stderr)
        return result
    slug = parse_github_owner_repo(remote_url)
    if not slug:
        result = (False, "origin remote is not a verifiable GitHub repository")
        print(result, file=sys.stderr)
        return result
    try:
        gh_check = subprocess.run(
            ["gh", "repo", "view", slug, "--json", "isPrivate,visibility"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except FileNotFoundError:
        result = (False, "gh CLI is unavailable to verify repository visibility")
        print(result, file=sys.stderr)
        return result
    except (OSError, subprocess.SubprocessError) as exc:
        result = (False, f"GitHub visibility check failed for {slug} ({exc})")
        print(result, file=sys.stderr)
        return result
    if gh_check.returncode != 0:
        result = (False, f"could not verify GitHub visibility for {slug}")
        print(result, file=sys.stderr)
        return result
    try:
        payload = json.loads(gh_check.stdout)
    except ValueError:
        result = (False, f"invalid GitHub visibility response for {slug}")
        print(result, file=sys.stderr)
        return result
    result = tuple(acc_native.call(None, "provider_launch", action="visibility", slug=slug, payload=payload))
    print(result, file=sys.stderr)
    return result


def _extract_model_from_command(command: list[str]) -> str:
    """Read the explicit --model or -m operand from a runtime argv.

    Parameters: command - runtime argument vector.
    Returns: model string if present, otherwise an empty string.
    """
    print("command=<private command>", file=sys.stderr)
    result = acc_native.call(None, "opencode_launch", action="command_model", command=command)
    print(result, file=sys.stderr)
    return result


def enforce_public_repo_model_policy(
    kind: str, model_id: str | None, project_path: str
) -> str | None:
    """Enforce that free training-enabled OpenCode models only launch in verified public repos.

    Parameters: kind - runtime kind; model_id - resolved model id; project_path - launch directory.
    Returns: refusal message string when blocked, or None when allowed.
    """
    print(f"kind={kind} model_id={model_id} project_path={project_path}", file=sys.stderr)
    if kind != "opencode" or not is_public_repo_only_model(model_id):
        print(None, file=sys.stderr)
        return None
    is_public, detail = verify_public_repository(project_path)
    if is_public:
        print(None, file=sys.stderr)
        return None
    message = (
        f"Refusing to launch {model_id} in {project_path}: free OpenCode models train on code "
        f"and can only be launched on verified PUBLIC repositories ({detail})."
    )
    print(message, file=sys.stderr)
    return message


def create_opencode_goal_session(executable, project_path, model_spec):
    """Pin the selected model before OpenCode processes a startup goal.
    Parameters: executable - native CLI; project_path - verified launch root; model_spec - resolved provider/model with optional variant.
    Returns: native session identifier.
    """
    print(f"executable={executable} project_path={project_path} model_spec={model_spec}", file=sys.stderr)
    payload = acc_native.call(None, "provider_launch", action="session", project=str(project_path), spec=model_spec)
    if payload is None:
        raise ValueError("invalid OpenCode provider/model")
    response = subprocess.check_output(
        [executable, "api", "--standalone", "session.create", "-d", json.dumps(payload)],
        cwd=project_path, text=True, timeout=30,
    )
    session_id = json.loads(response)["data"]["id"]
    print("session_id=<private>", file=sys.stderr)
    return session_id


def _execute_opencode(args, project_path, raw_prompt, prompt, effective_model, commit_mode, resume):
    """Apply the verified model and note settings before executing OpenCode.
    Parameters: args - parsed options; project_path - verified launch root; raw_prompt - original text;
        prompt - prepared text; effective_model - approved model; commit_mode - commit flow; resume - continuation.
    Returns: 2 on goal setup failure or 127 if execution returns.
    """
    print(f"args=<private> project_path={project_path} raw_prompt=<private> prompt=<private> "
          f"effective_model={effective_model} commit_mode={commit_mode} resume={resume}", file=sys.stderr)
    model = getattr(args, "model", None) or None
    project_name = human_project_name(project_path)
    with locked_state() as state:
        instance = active_project_instance_number(state, project_path, "opencode")
    env = agent_metadata_env("opencode", project_path, project_name, instance)
    if commit_mode:
        env["ACC_COMPLETION_MESSAGE"] = completion_message_for_project(project_name)
    if model:
        env["ACC_MODEL_NAME"] = model_metadata_label("opencode", model)
    variant_override = getattr(args, "opencode_variant", None)
    effective_variant = (
        default_opencode_variant()
        if variant_override in {None, ""}
        else variant_override
    )
    env["OPENCODE_MODEL"] = effective_model
    env["OPENCODE_CONFIG_CONTENT"] = build_opencode_config_content(
        effective_model, effective_variant, env.get("OPENCODE_CONFIG_CONTENT")
    )
    sync_opencode_state_variant(effective_model, effective_variant)
    attach_phrase_automation_linkage(
        "opencode",
        project_path,
        env,
        note_text=launch_note_text(args, raw_prompt, commit_mode=commit_mode, resume=resume),
        model=model,
        reasoning_effort=effective_variant,
        resume=resume,
    )
    copy_prompt = prompt
    prompt = annotate_agent_prompt(
        "opencode", prompt, no_skills=getattr(args, "no_skills", False)
    )
    command = build_opencode_launch_command(
        prompt=prompt,
        resume=resume,
        variant_override=variant_override,
        model=model,
        image_paths=getattr(args, "images", []),
    )
    # OpenCode v2 TUI can pick a disabled provider before config loads unless pinned.
    if acc_native.call(None, "provider_launch", action="pin_goal", prompt=prompt, resume=resume):
        try:
            session_id = create_opencode_goal_session(
                command[0], project_path, json.loads(env["OPENCODE_CONFIG_CONTENT"])["model"]
            )
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
            print(f"Cannot initialize OpenCode goal session: {exc}", file=sys.stderr)
            print(2, file=sys.stderr)
            return 2
        if "--prompt" in command:
            prompt_index = command.index("--prompt")
            command[prompt_index:prompt_index] = ["--session", session_id]
        else:
            command.extend(["--session", session_id])
    exec_agent_command(
        "opencode",
        project_path,
        env,
        PromptLaunchCommand(command, copy_prompt=copy_prompt),
    )
    print(127, file=sys.stderr)
    return 127
