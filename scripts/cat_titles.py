"""codex-agent-tracker — title refresh and phrase automation linkage.
"""
import fcntl
import json
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager, nullcontext, redirect_stdout
from pathlib import Path




def completion_has_active_goal(feature_key: str, codex_home: str, runtime_id: str = "") -> bool:
    """Read completion eligibility from the exact conversation's selected account.

    Parameters: feature_key - stable launch identity; codex_home - fallback account home;
        runtime_id - exact native thread identity when no registry binding exists.
    Returns: True when that conversation's native goal remains active.
    """
    print(f"feature_key={feature_key} codex_home={codex_home} runtime_id={runtime_id}")
    for row in list_sessions():
        env = row.get("launch_env") or {}
        if feature_key and env.get("CODEX_AGENT_FEATURE_KEY") == feature_key:
            if row.get("runtime_session_id"):
                result = codex_thread_has_active_goal(row)
                print(result)
                return result
    result = codex_thread_has_active_goal({
        "kind": "codex", "runtime_session_id": runtime_id,
        "launch_env": {"CODEX_HOME": codex_home},
    })
    print(result)
    return result


def cmd_announce(args) -> int:
    """Speak a start or finish announcement by delegating to the agent-tts engine.

    Thin wrapper delegating to _cmd_announce_impl.
    Parameters: args.
    Returns: the _cmd_announce_impl result.
    """
    print(f"args={args}", file=sys.stderr)
    _result = _cmd_announce_impl(args)
    print(_result, file=sys.stderr)
    return _result

def _cmd_announce_impl(args) -> int:
    """Speak a start or finish announcement by delegating to the agent-tts engine.

    A direct Stop announcement from a registered wrapper uses the same
    completion operation as its lifecycle hook. Standalone speech keeps
    its existing summary and duplicate handling.

    Parameters: args - parsed argparse namespace describing the announcement.
    Returns: zero after speech delegation or suppression for an active goal/duplicate.
    """
    print(f"args={args}")
    codex_home = Path(args.codex_home).expanduser()
    feature_key = getattr(args, "feature_key", "") or ""
    explicit_message = (args.completion_message or "").strip()
    run_token = os.environ.get("CODEX_AGENT_RUN_ID", "")
    if args.event == "finish" and run_token and complete_tracked_turn(
        "", run_token, "", 0, feature_key=feature_key, completion_message=explicit_message,
    ):
        print(0)
        return 0
    if args.event == "finish" and completion_has_active_goal(
        feature_key, str(codex_home), feature_key
    ):
        append_log(f"finish speech suppressed for active goal feature_key={feature_key}")
        print(0)
        return 0
    model_name = getattr(args, "model_name", "") or ""
    # De-dupe BEFORE building the (potentially OpenRouter-backed, CPU-heavy)
    # finish summary so re-fired hooks neither resummarize nor replay the chime.
    # Claude Code re-fires Stop whenever a blocking Stop hook (e.g. a /goal
    # condition) keeps the turn going; each re-fire used to resummarize and speak
    # again. The signature uses stable identity fields only — the auto-generated
    # finish label is intentionally excluded because it can differ between
    # re-fires (cache miss / model nondeterminism / generic fallback) and would
    # otherwise defeat dedup, looping the voice and pinning the CPU on repeated
    # Kokoro synthesis. The task description is stable across Stop/SubagentStop
    # delivery for one turn and changes for a later prompt, so it prevents the
    # dedup window from muting distinct Claude turns in the same project. An
    # explicit completion message (e.g. commit flows) also differentiates
    # distinct announcements.
    signature = "\0".join(
        [str(codex_home), feature_key, args.label or "", model_name, args.task_description or "", explicit_message]
    )
    if announce_recently_spoken(args.event, args.project_name or "", signature):
        append_log(f"dedup announce event={args.event} project={args.project_name or ''}")
        print(0)
        return 0
    # Finish announcements gain a feature label compressed from the prompt via
    # OpenRouter, e.g. "Project X done with <feature>". The label is cached by
    # prompt so it is the same one the terminal title used — one API source for
    # both. Any explicit completion message (e.g. commit flows) wins untouched.
    completion_message = explicit_message
    if args.event == "finish" and not completion_message:
        summary_args = [
            args.project_name or "",
            args.task_description or "",
            codex_home,
            args.project_path or "",
        ]
        if feature_key:
            summary_args.append(feature_key)
        completion_message = summarized_completion_message(*summary_args)
    run_agent_tts(
        [
            "announce",
            "--event",
            args.event,
            "--voice",
            args.voice,
            "--codex-home",
            str(codex_home),
            "--label",
            args.label or "",
            "--project-name",
            args.project_name or "",
            "--project-path",
            args.project_path or "",
            "--task-description",
            args.task_description or "",
            "--completion-message",
            completion_message,
            "--model-name",
            model_name,
        ]
    )
    print(0)
    return 0


def cmd_clarify(args) -> int:
    """Speak a clarification question by delegating to the agent-tts engine."""
    run_agent_tts(
        [
            "clarify",
            "--voice",
            args.voice,
            "--codex-home",
            args.codex_home,
            "--project-name",
            args.project_name or "",
            "--project-path",
            args.project_path or "",
        ]
    )
    return 0


def cmd_title(args) -> int:
    """Set a summarized terminal title from a prompt.

    Drives the Kitty window/tab title from the OpenRouter prompt summary so the
    visible title is the same feature label the spoken finish announcement uses
    (both read the shared summary cache). Uses a neutral title when
    summarization is unavailable.

    Parameters: args - parsed title command arguments.
    Returns: zero after resolving the title for the target terminal or session cache.
    """
    print(f"args={args}", file=sys.stderr)
    feature_key = getattr(args, "feature_key", "") or ""
    project_path = args.project_path or ""
    lock = nullcontext()
    if feature_key:
        # A fast native prompt hook can request the same title before the
        # background launch worker has populated the cache.
        path = _project_feature_label_path(project_path, feature_key).with_suffix(".lock")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            lock = path.open("a")
        except OSError as exc:
            append_log(f"feature label lock unavailable: {exc}")
    with lock as scope:
        if scope is not None:
            fcntl.flock(scope.fileno(), fcntl.LOCK_EX)
        title = summarized_prompt_title(
            args.prompt or "",
            project_path,
            args.codex_home or "",
            feature_key,
            kind=getattr(args, "kind", "") or "",
        )
    owner_pid, _, owner_start = os.environ.get("ACC_LAUNCH_TITLE_OWNER", "").partition(":")
    if not owner_pid or (owner_pid.isdecimal() and owner_start not in {"", "0"}
                         and str(read_stat(int(owner_pid))[1]) == owner_start):
        set_terminal_prompt_title(
            title,
            kitty_window_id=args.kitty_window_id or None,
            terminal_device=args.terminal_device or None,
        )
    print(0, file=sys.stderr)
    return 0


def cmd_silent(args) -> int:
    """Mute or unmute TTS announcements through the shared ACC state.

    Supports ``on``, ``off``, ``toggle`` (default), and ``status``. Harness
    wrappers share ``STATE_DIR`` through ``CODEX_AGENT_TRACKER_STATE_DIR``.
    Parameters: args - parsed silent command arguments.
    Returns: the engine exit code, or 0 when the engine is not installed.
    """
    print(f"args={args}", file=sys.stderr)
    action = getattr(args, "action", None) or "toggle"
    result = run_agent_tts(
        ["silent", action, "--voice", args.voice, "--codex-home", args.codex_home],
        inherit_output=True,
        announce_workspace=False,
    )
    print(result, file=sys.stderr)
    return result


def cmd_speed(args) -> int:
    """Read or update the TTS speed multiplier (delegated to agent-tts)."""
    value = getattr(args, "value", None)
    return run_agent_tts(["speed"] + ([value] if value is not None else []), inherit_output=True)


def cmd_volume(args) -> int:
    """Read or update the TTS volume percentage (delegated to agent-tts)."""
    value = getattr(args, "value", None)
    return run_agent_tts(["volume"] + ([value] if value is not None else []), inherit_output=True)


def update_lmstudio_process_state(state: dict) -> None:
    """Update lmstudio process state."""
    lms = shutil.which("lms")
    if not lms:
        local_lms = Path.home() / ".lmstudio/bin/lms"
        if local_lms.is_file():
            lms = str(local_lms)
    if not lms:
        return
    try:
        result = subprocess.run(
            [lms, "ps", "--json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
            check=False,
        )
    except Exception:
        return
    if result.returncode != 0 or not result.stdout.strip():
        return
    try:
        models = json.loads(result.stdout)
    except Exception:
        return
    lmstudio = state.setdefault("lmstudio", {})
    for model in models if isinstance(models, list) else []:
        model_id = model.get("identifier") or model.get("modelKey") or model.get("path")
        if not model_id:
            continue
        entry = lmstudio.setdefault(model_id, {})
        entry.update({
            "updated_at": now(),
            "status": model.get("status"),
            "queued": model.get("queued"),
            "parallel": model.get("parallel"),
            "contextLength": model.get("contextLength"),
            "maxContextLength": model.get("maxContextLength"),
            "displayName": model.get("displayName"),
        })


def cmd_lmstudio_log(args) -> int:
    """Handle the lmstudio log command."""
    data = json.loads(sys.stdin.read() or "{}")
    payload = data.get("data") if isinstance(data, dict) else {}
    if not isinstance(payload, dict) or payload.get("type") != "llm.prediction.output":
        return 0
    model_id = payload.get("modelIdentifier")
    stats = payload.get("stats")
    if not model_id or not isinstance(stats, dict):
        return 0
    with locked_state() as state:
        entry = state.setdefault("lmstudio", {}).setdefault(model_id, {})
        entry.update(stats)
        entry["updated_at"] = now()
        entry["modelIdentifier"] = model_id
    return 0


def cmd_lmstudio_status(_args) -> int:
    """Handle the lmstudio status command."""
    with locked_state() as state:
        update_lmstudio_process_state(state)
        lmstudio = dict(state.get("lmstudio", {}))
    if not lmstudio:
        print("No LM Studio stats observed yet.")
        return 0
    for model_id, stats in sorted(lmstudio.items()):
        print(f"{model_id}: {format_lmstudio_summary(stats)}")
    return 0


def inside_tracked_agent_session() -> bool:
    """Report whether this process runs inside a tracked agent's own shell.

    ACC exports ``CODEX_AGENT_LABEL`` into the agent child it starts, and keeps
    that kitty window alive with ``exec bash -l`` after the agent exits. Any
    ``ca``/``cca``/… typed in that surviving shell therefore inherits the
    finished agent's ``PHRASE_AUTOMATION_*`` linkage. A Notes menu launch has
    no inherited label, even though title generation mints and exports its own
    ``CODEX_AGENT_FEATURE_KEY`` before this check.

    Returns:
        ``True`` when the parent agent's label is present in the environment.
    """
    return bool((os.environ.get("CODEX_AGENT_LABEL") or "").strip())


def attach_phrase_automation_linkage(
    kind: str,
    project_path: str,
    env: dict[str, str],
    *,
    note_text: str | None,
    model: str | None,
    reasoning_effort: str | None,
    resume: bool,
) -> None:
    """Attach a fresh terminal launch to its new in-progress note.

    Notes-menu launches already set ``PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID`` /
    ``PHRASE_AUTOMATION_NOTES_FILE`` in the child env (copied into ``env`` by
    :func:`agent_metadata_env`). Those must not create a second note or replace
    the caller's linkage. An identical-looking linkage also reaches a bare
    terminal launch typed inside an agent's own surviving shell, where it is a
    leftover of the *parent* agent; :func:`inside_tracked_agent_session` tells
    the two apart so such a launch still registers its own in-progress row.

    Parameters: kind - runtime key; project_path - working directory; env - launch metadata to update;
        note_text - original prompt; model - selected model; reasoning_effort - effective effort;
        resume - whether this continues an existing conversation.
    Returns: None.
    """
    print(f"kind={kind} project_path={project_path} env={object.__repr__(env)} "
          f"note_text={note_text} model={model} reasoning_effort={reasoning_effort} resume={resume}",
          file=sys.stderr)
    if resume or not (note_text or "").strip():
        print(None, file=sys.stderr)
        return
    existing_note_id = (env.get(PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID_ENV) or "").strip()
    existing_notes_file = (env.get(PHRASE_AUTOMATION_NOTES_FILE_ENV) or "").strip()
    if existing_note_id and existing_notes_file:
        if not inside_tracked_agent_session():
            append_log(
                "phrase-automation linkage skipped: already linked "
                f"note_id={existing_note_id}"
            )
            print(None, file=sys.stderr)
            return
        append_log(
            "phrase-automation linkage inherited from the parent agent shell; "
            f"minting a fresh note instead of reusing note_id={existing_note_id}"
        )
    harness = AGENT_HARNESS_FOR_KIND.get(kind)
    if harness is None:
        append_log(f"phrase-automation linkage skipped: unsupported kind={kind}")
        print(None, file=sys.stderr)
        return
    selected_model = model or default_model_for_kind(kind) or None
    note_effort = reasoning_effort
    if kind == "grok" and note_effort:
        # Record the effort the launcher will really pass, not the requested
        # one: grok clamps per model (4.5 tops out at high, composer takes
        # none), so an unclamped note would misreport the run.
        note_effort = resolve_effort(kind, selected_model or "", note_effort) or None
    note_id, notes_file = add_phrase_automation_in_progress_note(
        note_text or "",
        harness=harness,
        project_path=project_path,
        model=selected_model,
        effort=note_effort,
        log=append_log,
    )
    if not note_id or not notes_file:
        print(None, file=sys.stderr)
        return
    env[PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID_ENV] = note_id
    env[PHRASE_AUTOMATION_NOTES_FILE_ENV] = notes_file
    append_log(
        f"phrase-automation in-progress note linked kind={kind} note_id={note_id}"
    )
    print(None, file=sys.stderr)


def require_persistent_model(kind: str, model: str | None) -> str:
    """Validate the model for Codex Persistent mode and supply it when omitted.

    Parameters: kind - runtime key; model - explicit model identifier, if any.
    Returns: the model identifier that supports Persistent mode.
    """
    print(f"kind={kind} model={model}", file=sys.stderr)
    if kind != "codex" or (model and model != PERSISTENT_MODEL):
        raise ValueError("-pers requires GPT-6.3 Astra on Codex")
    print(PERSISTENT_MODEL, file=sys.stderr)
    return PERSISTENT_MODEL
