"""codex-agent-tracker — per-harness launch/resume command handlers.
"""
import json
import os
import re
import subprocess
import sys
from urllib import error, parse, request
from pathlib import Path




def vibe_goal_text(prompt: str) -> str:
    """Express ACC's goal prefix as text understood by Vibe's interactive CLI.

    Parameters: prompt - prepared ACC prompt, potentially prefixed with /goal.
    Returns: Vibe-compatible prompt preserving the user's goal.
    """
    print(f"prompt={prompt}", file=sys.stderr)
    if prompt == "/goal" or prompt.startswith("/goal "):
        result = "Goal: " + prompt[len("/goal"):].lstrip()
    else:
        result = prompt
    print(result, file=sys.stderr)
    return result


def antigravity_selection(model, effort):
    """Select the native model tier, defaulting to Neon Medium.

    Parameters: model - parsed identifier or alias; effort - requested effort.
    Returns: native model slug and any remaining native effort option.
    """
    print(f"model={model} effort={effort}", file=sys.stderr)
    model = resolve_model_flag("antigravity", model or "neon") or model
    for spec in model_specs("antigravity"):
        base = spec.model.removesuffix("-medium")
        variants = tuple(f"{base}-{tier}" for tier in spec.efforts)
        if effort and (model == spec.model or model in variants):
            if effort not in spec.efforts:
                raise ValueError(f"{spec.label} does not support {effort} reasoning")
            result = f"{base}-{effort}", None
            print(result, file=sys.stderr)
            return result
    result = model, effort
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
    print(f"args={args}", file=sys.stderr)
    raw_prompt = " ".join(args.prompt).strip()
    supergoal_repo, supergoal_requested = _supergoal_args(args)
    if not raw_prompt and supergoal_requested:
        print(fetch_supergoal_research(supergoal_repo))
        print(0, file=sys.stderr)
        return 0
    prompt = (
        prefix_goal(raw_prompt)
        if raw_prompt and should_prefix_goal(args, supergoal_requested)
        else raw_prompt
    )
    research = fetch_supergoal_research(supergoal_repo) if raw_prompt and supergoal_requested else ""
    if research:
        search_target = supergoal_repo or "the default repository"
        prompt = f"{prompt}\n\nSearch results for `{search_target}`:\n{research}\n"
    prompt = apply_night_mode_prompt(prompt, getattr(args, "night_mode", False))
    try:
        model, effort = antigravity_selection(args.model, args.reasoning_effort)
    except ValueError as error:
        print(f"aa: {error}", file=sys.stderr)
        print(2, file=sys.stderr)
        return 2
    if raw_prompt:
        set_launch_prompt_title("antigravity", raw_prompt, resolve_project_root())
    result = launch_agent("antigravity", prompt, model=model,
                          note_text=launch_note_text(args, raw_prompt),
                          reasoning_effort=effort, interactive=True, image_paths=args.images,
                          no_skills=getattr(args, "no_skills", False))
    print(result, file=sys.stderr)
    return result


def cmd_launch_vibe(args) -> int:
    """Launch Vibe interactively with ACC prompt and session conventions.

    Parameters: args - parsed Vibe launcher options and prompt tokens.
    Returns: runtime launch status, or the supergoal response status.
    """
    print(f"args={args}", file=sys.stderr)
    raw_prompt, prompt, supergoal_only = prepare_codex_prompt(args, allow_empty=True)
    if supergoal_only:
        print(prompt)
        print(0, file=sys.stderr)
        return 0
    if not raw_prompt:
        prompt = ""
    else:
        prompt = vibe_goal_text(prompt)
        project = resolve_project_root()
        set_launch_prompt_title("vibe", raw_prompt, project)
    result = launch_agent("vibe", prompt, model=args.model,
                          reasoning_effort=args.reasoning_effort,
                          note_text=launch_note_text(args, raw_prompt),
                          image_paths=getattr(args, "images", []),
                          no_skills=getattr(args, "no_skills", False))
    print(result, file=sys.stderr)
    return result


def cmd_launch_codex(args) -> int:
    """Handle a Codex-family launch (``ca``/``cx`` or ``oa`` openrouter).

    Thin wrapper delegating to _cmd_launch_codex_impl.
    Parameters: args.
    Returns: the _cmd_launch_codex_impl result.
    """
    print(f"args={args}", file=sys.stderr)
    _result = _cmd_launch_codex_impl(args)
    print(_result, file=sys.stderr)
    return _result

def _cmd_launch_codex_impl(args) -> int:
    """Handle a Codex-family launch (``ca``/``cx`` or ``oa`` openrouter).

    The runtime ``kind`` is carried on ``args`` (``set_defaults(kind=...)``) so
    the OpenRouter front-end reuses the exact same prompt-joining, default
    ``/goal`` and ``-l/-m/-h`` reasoning handling as ``ca`` instead of a
    duplicated wrapper. ``ca instance …`` and ``cx instance …`` are reserved
    for ChatGPT account management and are not sent as prompts.

    Parameters: args - parsed Codex-family options and prompt.
    Returns: launch or account-management status.
    """
    print(f"args={args}", file=sys.stderr)
    kind = getattr(args, "kind", "codex")
    command_name = getattr(args, "command", "ca")
    try:
        apply_codex_instance_arg(args)
    except CodexInstanceError as exc:
        append_log(f"codex instance select failed: {exc}")
        print(f"acc: {exc}", file=sys.stderr)
        print(2, file=sys.stderr)
        return 2
    if (
        kind == "codex"
        and command_name in {"ca", "cx"}
        and not getattr(args, "commit_mode", False)
        and args.prompt
        and args.prompt[0] == "instance"
    ):
        result = cmd_codex_instance(args.prompt[1:])
        print(result, file=sys.stderr)
        return result
    # The ``ls`` model-list shortcut only applies to runtimes with a flag
    # catalog. Single-model runtimes (openrouter) treat ``ls`` as a normal prompt.
    if args.prompt == ["ls"] and model_specs(kind):
        print(format_model_list(kind, command_name))
        print(0, file=sys.stderr)
        return 0
    project_path = resolve_project_root()
    raw_prompt, prompt, supergoal_only = prepare_codex_prompt(
        args, allow_empty=getattr(args, "commit_mode", False)
    )

    if supergoal_only:
        print(prompt)
        print(0, file=sys.stderr)
        return 0
    commit_mode = getattr(args, "commit_mode", False)
    if not raw_prompt and not commit_mode:
        print(f"{getattr(args, 'command', 'ca')} requires a prompt.", file=sys.stderr)
        print(2, file=sys.stderr)
        return 2

    if commit_mode:
        # Commit flows speak an explicit "commit complete" message, so keep the
        # raw prompt as the title rather than spending an OpenRouter call.
        set_terminal_prompt_title(build_window_title(raw_prompt, project_path))
    elif os.environ.get(RATE_LIMIT_PROBE_ENV, "").strip().lower() in TRUTHY:
        # Synthetic background probes must not make the title summarizer's
        # external request; their caller already owns session identification.
        append_log("rate-limit probe skipped terminal title summarization")
    else:
        set_launch_prompt_title(kind, raw_prompt, project_path)
    if commit_mode:
        prompt = apply_commit_skill(prompt)
    kwargs = {}
    if commit_mode:
        kwargs["completion_message"] = completion_message_for_project(human_project_name(project_path))
    model = getattr(args, "model", None)
    if model:
        kwargs["model"] = model
    priority_instance = 0
    explicit_instance = os.environ.get(ACC_CODEX_INSTANCE_ENV)
    if (kind == "codex" and command_name == "cx" and not commit_mode
            and not (explicit_instance or "").strip()):
        from codex_failover import preferred_cx_launch

        priority_instance = preferred_cx_launch()
    if priority_instance:
        os.environ[ACC_CODEX_INSTANCE_ENV] = str(priority_instance)
    try:
        result = launch_agent(
            kind,
            prompt,
            resume=False,
            reasoning_effort=args.reasoning_effort,
            note_text=launch_note_text(args, raw_prompt, commit_mode=commit_mode),
            image_paths=getattr(args, "images", []),
            no_skills=getattr(args, "no_skills", False),
            **kwargs,
        )
    finally:
        if priority_instance:
            if explicit_instance is None:
                os.environ.pop(ACC_CODEX_INSTANCE_ENV)
            else:
                os.environ[ACC_CODEX_INSTANCE_ENV] = explicit_instance
    print(result, file=sys.stderr)
    return result


def cmd_launch_claude(args) -> int:
    """Launch Claude Code with ACC prompt conventions.

    Parameters: args - parsed Claude options and prompt.
    Returns: launch or information-command status.
    """
    print(f"args={args}", file=sys.stderr)
    if args.prompt == ["ls"]:
        print(format_model_list("claude", "cca"))
        print(0, file=sys.stderr)
        return 0
    project_path = resolve_project_root()
    raw_prompt = prompt_from_args_or_stdin(args.prompt, allow_empty=getattr(args, "commit_mode", False))
    supergoal_repo, supergoal_requested = _supergoal_args(args)
    if not raw_prompt and supergoal_requested:
        print(fetch_supergoal_research(supergoal_repo))
        print(0, file=sys.stderr)
        return 0
    commit_mode = getattr(args, "commit_mode", False)
    if not raw_prompt and not commit_mode:
        print(f"{getattr(args, 'command', 'cca')} requires a prompt.", file=sys.stderr)
        print(2, file=sys.stderr)
        return 2
    prompt = raw_prompt
    if should_prefix_goal(args, supergoal_requested):
        prompt = prefix_goal(prompt)
    if getattr(args, "recursive", False):
        prompt = f"/loop {prompt}"
    research = fetch_supergoal_research(supergoal_repo) if supergoal_requested else ""
    if research:
        target = supergoal_repo or "the default repository"
        prompt = f"{prompt}\n\nSearch results for `{target}`:\n{research}\n"
    prompt = apply_night_mode_prompt(prompt, getattr(args, "night_mode", False))
    if commit_mode:
        # Commit flows speak an explicit "commit complete" message, so keep the
        # raw prompt as the title rather than spending an OpenRouter call.
        set_terminal_prompt_title(build_window_title(raw_prompt, project_path))
    else:
        set_launch_prompt_title("claude", raw_prompt, project_path)
    if commit_mode:
        prompt = apply_claude_commit_skill(prompt)
    kwargs = {}
    if commit_mode:
        kwargs["completion_message"] = completion_message_for_project(human_project_name(project_path))
    model = getattr(args, "model", None)
    if model:
        kwargs["model"] = model
    result = launch_agent(
        "claude",
        prompt,
        reasoning_effort=args.reasoning_effort,
        note_text=launch_note_text(args, raw_prompt, commit_mode=commit_mode),
        image_paths=getattr(args, "images", []),
        no_skills=getattr(args, "no_skills", False),
        **kwargs,
    )
    print(result, file=sys.stderr)
    return result


def cmd_launch_cline(args) -> int:
    """Launch Cline with ACC project context, title, and prompt conventions.

    Parameters: args - parsed Cline options and prompt.
    Returns: runtime launch or validation status.
    """
    print(f"args={args}", file=sys.stderr)
    project_path = resolve_project_root()
    commit_mode = getattr(args, "commit_mode", False)
    raw_prompt = prompt_from_args_or_stdin(args.prompt, allow_empty=commit_mode)
    supergoal_repo, supergoal_requested = _supergoal_args(args)
    if not raw_prompt and supergoal_requested:
        print(fetch_supergoal_research(supergoal_repo))
        print(0, file=sys.stderr)
        return 0
    if not raw_prompt and not commit_mode:
        print("cla requires a prompt.", file=sys.stderr)
        print(2, file=sys.stderr)
        return 2
    prompt = raw_prompt
    if (getattr(args, "goal", False) or supergoal_requested) and not getattr(args, "no_goal", False):
        prompt = prefix_goal(prompt)
    research = fetch_supergoal_research(supergoal_repo) if raw_prompt and supergoal_requested else ""
    if research:
        search_target = supergoal_repo or "the default repository"
        prompt = f"{prompt}\n\nSearch results for `{search_target}`:\n{research}\n"
    if commit_mode:
        set_terminal_prompt_title(build_window_title(raw_prompt, project_path))
        prompt = apply_claude_commit_skill(prompt)
    else:
        set_launch_prompt_title("cline", raw_prompt, project_path)
    prompt = apply_night_mode_prompt(prompt, getattr(args, "night_mode", False))
    kwargs = {}
    if commit_mode:
        kwargs["completion_message"] = completion_message_for_project(
            human_project_name(project_path)
        )
    result = launch_agent(
        "cline",
        prompt,
        reasoning_effort=args.reasoning_effort,
        model=args.model or None,
        interactive=not commit_mode,
        note_text=launch_note_text(args, raw_prompt, commit_mode=commit_mode),
        image_paths=getattr(args, "images", []),
        no_skills=getattr(args, "no_skills", False),
        **kwargs,
    )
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
    data: dict[str, Any] = {}
    if existing:
        try:
            parsed = json.loads(existing)
            if isinstance(parsed, dict):
                data = parsed
        except ValueError:
            pass
    raw_model = (model_id or "").strip()
    embedded_variant = ""
    if "#" in raw_model:
        raw_model, embedded_variant = raw_model.split("#", 1)
        raw_model = raw_model.strip()
        embedded_variant = embedded_variant.strip()
    selected_variant = (variant or "").strip()
    if selected_variant in {"", "default"}:
        selected_variant = embedded_variant if embedded_variant not in {"", "default"} else ""
    if raw_model:
        model_spec = f"{raw_model}#{selected_variant}" if selected_variant else raw_model
        data["model"] = model_spec
        agents = data.get("agents")
        if not isinstance(agents, dict):
            agents = {}
        else:
            agents = dict(agents)
        for role in ("build", "plan"):
            role_cfg = agents.get(role)
            merged_role = dict(role_cfg) if isinstance(role_cfg, dict) else {}
            merged_role["model"] = model_spec
            agents[role] = merged_role
        data["agents"] = agents
        provider_id = raw_model.split("/", 1)[0] if "/" in raw_model else ""
        if provider_id and provider_id != "opencode-go":
            disabled = list(data.get("disabled_providers") or []) if isinstance(data.get("disabled_providers"), list) else []
            if "opencode-go" not in disabled:
                disabled.append("opencode-go")
            data["disabled_providers"] = disabled
    result = json.dumps(data, separators=(",", ":"))
    print("result=<private configuration>", file=sys.stderr)
    return result


def _extract_model_from_opencode_config(raw: str) -> str:
    """Extract the configured model id from an OPENCODE_CONFIG_CONTENT JSON string.

    Parameters: raw - OPENCODE_CONFIG_CONTENT environment value.
    Returns: model string if present, otherwise an empty string.
    """
    print(f"raw_len={len(raw or '')}", file=sys.stderr)
    result = ""
    if raw:
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if isinstance(data, dict):
            top_model = data.get("model")
            if isinstance(top_model, str) and top_model.strip():
                result = top_model.strip()
            else:
                agent_cfg = data.get("agents") if isinstance(data.get("agents"), dict) else data.get("agent")
                if isinstance(agent_cfg, dict):
                    build_cfg = agent_cfg.get("build")
                    if isinstance(build_cfg, dict) and isinstance(build_cfg.get("model"), str):
                        result = build_cfg["model"].strip()
    print(result, file=sys.stderr)
    return result


def sync_opencode_state_variant(model_id: str | None, variant: str | None) -> None:
    """Keep OpenCode's model.json variant map aligned with the ACC launch flag.

    Parameters: model_id - provider/model identifier; variant - requested OpenCode variant or 'default'.
    Returns: None.
    """
    print(f"model_id={model_id} variant={variant}", file=sys.stderr)
    base_model = (model_id or "").strip().split("#", 1)[0].strip()
    if not base_model:
        print(None, file=sys.stderr)
        return
    state_home = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local/state"))
    model_json = state_home / "opencode" / "model.json"
    data: dict[str, Any] = {}
    try:
        if model_json.is_file():
            parsed = json.loads(model_json.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                data = parsed
        variants = data.get("variant")
        if not isinstance(variants, dict):
            variants = {}
        selected = (variant or "").strip()
        if selected in {"", "default"}:
            variants.pop(base_model, None)
        else:
            variants[base_model] = selected
        data["variant"] = variants
        if "/" in base_model:
            provider_id, model_name = base_model.split("/", 1)
            recent = data.get("recent")
            existing_recent = list(recent) if isinstance(recent, list) else []
            entry = {"providerID": provider_id, "modelID": model_name}
            filtered = [
                item for item in existing_recent
                if not (isinstance(item, dict) and item.get("providerID") == provider_id and item.get("modelID") == model_name)
            ]
            data["recent"] = [entry, *filtered]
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
    if resume:
        command.append("--continue")
    if prompt.strip():
        command.extend(["--prompt", prompt])
    _selector_result = command
    print("result=<private command>", file=sys.stderr)
    return _selector_result


def parse_github_owner_repo(remote_url: str) -> str | None:
    """Extract an owner/repo slug from a GitHub HTTPS or SSH remote URL.

    Parameters: remote_url - Git remote URL string.
    Returns: owner/repo slug when the URL targets github.com, or None otherwise.
    """
    print("remote_url=<private remote>", file=sys.stderr)
    raw = (remote_url or "").strip()
    patterns = (
        r"^https?://(?:[^@/\s]+@)?github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$",
        r"^git@github\.com:([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$",
        r"^ssh://(?:[^@/\s]+@)?github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$",
    )
    slug = None
    for pattern in patterns:
        match = re.match(pattern, raw)
        if match:
            slug = match.group(1)
            break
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
        result = (False, f"origin remote '{remote_url}' is not a verifiable GitHub repository")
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
    is_private = payload.get("isPrivate") if isinstance(payload, dict) else None
    visibility = str(payload.get("visibility", "")).strip().upper() if isinstance(payload, dict) else ""
    if is_private is False and visibility == "PUBLIC":
        result = (True, slug)
    else:
        result = (False, f"GitHub repository {slug} is {visibility or 'not public'}")
    print(result, file=sys.stderr)
    return result


def _extract_model_from_command(command: list[str]) -> str:
    """Read the explicit --model or -m operand from a runtime argv.

    Parameters: command - runtime argument vector.
    Returns: model string if present, otherwise an empty string.
    """
    print("command=<private command>", file=sys.stderr)
    result = ""
    for index, token in enumerate(command):
        if token in {"--model", "-m"} and index + 1 < len(command):
            result = str(command[index + 1]).strip()
            break
        if token.startswith("--model="):
            result = token.split("=", 1)[1].strip()
            break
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
    model, _, variant = model_spec.partition("#")
    provider, model_id = model.split("/", 1)
    reference = {"providerID": provider, "id": model_id}
    if variant:
        reference["variant"] = variant
    payload = {"location": {"directory": project_path}, "model": reference}
    response = subprocess.check_output(
        [executable, "api", "--standalone", "session.create", "-d", json.dumps(payload)],
        cwd=project_path, text=True, timeout=30,
    )
    session_id = json.loads(response)["data"]["id"]
    print(session_id, file=sys.stderr)
    return session_id


def _launch_opencode_from_args(args, *, resume: bool = False) -> int:
    """Shared OpenCode launch/resume path for ``oca``/``ocr``/``ocac``.

    Thin wrapper delegating to __launch_opencode_from_args_impl.
    Parameters: args, resume.
    Returns: the __launch_opencode_from_args_impl result.
    """
    print(f"args={args}, resume={resume}", file=sys.stderr)
    _result = __launch_opencode_from_args_impl(args, resume=resume)
    print(_result, file=sys.stderr)
    return _result

def __launch_opencode_from_args_impl(args, *, resume: bool = False) -> int:
    """Shared OpenCode launch/resume path for ``oca``/``ocr``/``ocac``.

    Parameters: args - parsed OpenCode options and prompt; resume - continue the latest conversation.
    Returns: runtime launch or validation status.
    """
    print(f"args={args} resume={resume}", file=sys.stderr)
    project_path = resolve_project_root()
    commit_mode = getattr(args, "commit_mode", False)
    raw_prompt = prompt_from_args_or_stdin(args.prompt, allow_empty=commit_mode)
    supergoal_repo, supergoal_requested = _supergoal_args(args)
    if not raw_prompt and supergoal_requested:
        print(fetch_supergoal_research(supergoal_repo))
        print(0, file=sys.stderr)
        return 0
    if not raw_prompt and not commit_mode and not resume:
        print("oca requires a prompt.", file=sys.stderr)
        print(2, file=sys.stderr)
        return 2
    model = getattr(args, "model", None) or None
    effective_model = model or default_model_for_kind("opencode")
    policy_error = enforce_public_repo_model_policy("opencode", effective_model, project_path)
    if policy_error:
        print(policy_error, file=sys.stderr)
        print(2, file=sys.stderr)
        return 2
    prompt = prefix_goal(raw_prompt) if should_prefix_goal(args, supergoal_requested) else raw_prompt
    research = fetch_supergoal_research(supergoal_repo) if raw_prompt and supergoal_requested else ""
    if research:
        search_target = supergoal_repo or "the default repository"
        prompt = f"{prompt}\n\nSearch results for `{search_target}`:\n{research}\n"
    if commit_mode:
        set_terminal_prompt_title(build_window_title(raw_prompt, project_path))
        prompt = apply_commit_skill(prompt)
    elif raw_prompt:
        set_launch_prompt_title("opencode", raw_prompt, project_path)
    prompt = apply_night_mode_prompt(prompt, getattr(args, "night_mode", False))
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
    # The native goal plugin can pick a disabled provider before config loads.
    if not resume and prompt.split(maxsplit=1)[:1] == ["/goal"]:
        try:
            session_id = create_opencode_goal_session(
                command[0], project_path, json.loads(env["OPENCODE_CONFIG_CONTENT"])["model"]
            )
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
            print(f"Cannot initialize OpenCode goal session: {exc}", file=sys.stderr)
            print(2, file=sys.stderr)
            return 2
        prompt_index = command.index("--prompt")
        command[prompt_index:prompt_index] = ["--session", session_id]
    exec_agent_command(
        "opencode",
        project_path,
        env,
        PromptLaunchCommand(command, copy_prompt=copy_prompt),
    )
    print(127, file=sys.stderr)
    return 127


def cmd_launch_opencode(args) -> int:
    """Launch OpenCode through the shared dispatcher and tmux session wrap."""
    return _launch_opencode_from_args(args, resume=False)


def cmd_resume_opencode(args) -> int:
    """Resume the latest OpenCode session with an optional follow-up prompt."""
    return _launch_opencode_from_args(args, resume=True)


def cmd_launch_grok(args) -> int:
    """Launch Grok with ACC project context and g-prefixed conventions.

    Parameters: args - parsed frontend options.
    Returns: runtime status code, including validation or cancellation results.
    """
    print(f"args={args}", file=sys.stderr)
    if args.prompt == ["ls"] and model_specs("grok"):
        print(format_model_list("grok", getattr(args, "command", "ga")))
        _selector_result = 0
        print(_selector_result, file=sys.stderr)
        return _selector_result
    project_path = resolve_project_root()
    commit_mode = getattr(args, "commit_mode", False)
    raw_prompt = prompt_from_args_or_stdin(args.prompt, allow_empty=commit_mode)
    supergoal_repo, supergoal_requested = _supergoal_args(args)
    if not raw_prompt and supergoal_requested:
        print(fetch_supergoal_research(supergoal_repo))
        _selector_result = 0
        print(_selector_result, file=sys.stderr)
        return _selector_result
    if not raw_prompt and not commit_mode:
        print("ga requires a prompt.", file=sys.stderr)
        _selector_result = 2
        print(_selector_result, file=sys.stderr)
        return _selector_result
    prompt = prefix_goal(raw_prompt) if should_prefix_goal(args, supergoal_requested) else raw_prompt
    research = fetch_supergoal_research(supergoal_repo) if raw_prompt and supergoal_requested else ""
    if research:
        search_target = supergoal_repo or "the default repository"
        prompt = f"{prompt}\n\nSearch results for `{search_target}`:\n{research}\n"
    if commit_mode:
        set_terminal_prompt_title(build_window_title(raw_prompt, project_path))
        prompt = apply_claude_commit_skill(prompt)
    else:
        set_launch_prompt_title("grok", raw_prompt, project_path)
    prompt = apply_night_mode_prompt(prompt, getattr(args, "night_mode", False))
    kwargs = {}
    if commit_mode:
        kwargs["completion_message"] = completion_message_for_project(human_project_name(project_path))
    model = args.model or default_model_for_kind("grok") or None
    if model and not args.model:
        append_log(f"grok model selected from GROK_CODEX_MODEL model={model}")
    _selector_result = launch_agent(
        "grok",
        prompt,
        model=model,
        reasoning_effort=args.reasoning_effort,
        interactive=not commit_mode,
        note_text=launch_note_text(args, raw_prompt, commit_mode=commit_mode),
        image_paths=getattr(args, "images", []),
        no_skills=getattr(args, "no_skills", False),
        **kwargs,
    )
    print(_selector_result, file=sys.stderr)
    return _selector_result


def cmd_resume_grok(args) -> int:
    """Open Grok's global session picker or continue the newest session.

    A bare interactive ``gr`` starts Grok's TUI with its ``/resume`` history
    picker open and resumes the selected session inside the full interface.
    Supplying a prompt preserves the direct ``--continue`` workflow.

    Parameters: args - parsed frontend options.
    Returns: runtime status code, including validation or cancellation results.
    """
    print(f"args={args}", file=sys.stderr)
    project_path = resolve_project_root()
    if not args.prompt and sys.stdin.isatty():
        project_name = human_project_name(project_path)
        with locked_state() as state:
            instance = active_project_instance_number(state, project_path, "grok")
        env = agent_metadata_env("grok", project_path, project_name, instance)
        model = args.model or default_model_for_kind("grok") or None
        if model and not args.model:
            append_log(f"grok model selected from GROK_CODEX_MODEL model={model}")
        command = [
            AGENT_TYPES["grok"]["command"],
            *AGENT_TYPES["grok"].get("args", []),
            *runtime_selector_args("grok", model, args.reasoning_effort),
            "/resume",
        ]
        append_log("grok interactive resume picker requested")
        exec_agent_command("grok", project_path, env, command)
        _selector_result = 127
        print(_selector_result, file=sys.stderr)
        return _selector_result
    prompt = prompt_from_args_or_stdin(args.prompt) or ""
    supergoal_repo, supergoal_requested = _supergoal_args(args)
    if not prompt and supergoal_requested:
        print(fetch_supergoal_research(supergoal_repo))
        _selector_result = 0
        print(_selector_result, file=sys.stderr)
        return _selector_result
    if prompt:
        if should_prefix_goal(args, supergoal_requested):
            prompt = prefix_goal(prompt)
        research = fetch_supergoal_research(supergoal_repo) if supergoal_requested else ""
        if research:
            search_target = supergoal_repo or "the default repository"
            prompt = f"{prompt}\n\nSearch results for `{search_target}`:\n{research}\n"
        prompt = apply_night_mode_prompt(prompt, getattr(args, "night_mode", False))
    model = args.model or default_model_for_kind("grok") or None
    if model and not args.model:
        append_log(f"grok model selected from GROK_CODEX_MODEL model={model}")
    _selector_result = launch_agent(
        "grok",
        prompt,
        resume=True,
        model=model,
        reasoning_effort=args.reasoning_effort,
        interactive=True,
        no_skills=getattr(args, "no_skills", False),
    )
    print(_selector_result, file=sys.stderr)
    return _selector_result
