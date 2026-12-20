"""codex-agent-tracker — voice/announce commands and label summaries.
"""
import hashlib
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path




def cmd_voice(args) -> int:
    """Speak a literal line of text by delegating to the agent-tts engine."""
    engine_args = ["voice", "--text", args.text, "--voice", args.voice, "--codex-home", args.codex_home]
    if args.no_play:
        engine_args.append("--no-play")
    run_agent_tts(engine_args)
    return 0


# How long a legacy project-wide feature label is reused before the finish
# announcement falls back to summarizing the prompt itself. Session-scoped
# labels do not expire: their unique launch key prevents cross-task leakage and
# the initialization title must remain authoritative for that session.
FEATURE_LABEL_TTL_SECONDS = 2 * 60 * 60


def _project_feature_label_path(project_path: str, feature_key: str = "") -> Path:
    """Return the feature-label cache path for a project/runtime session.

    Args:
        project_path: Project whose summarized title is cached.
        feature_key: Optional stable runtime session id. Supplying it prevents
            concurrent sessions in the same project from replacing each
            other's title/finish label. An empty value preserves the legacy
            project-wide cache used by tracked Codex and Local launches.
    """
    project_identity = (project_path or "").strip()
    session_identity = (feature_key or "").strip()
    identity = (
        f"{project_identity}\0{session_identity}"
        if session_identity
        else project_identity
    )
    key = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return STATE_DIR / "feature-label" / f"{key}.txt"


def store_project_feature_label(project_path: str, label: str, feature_key: str = "") -> None:
    """Persist the title label for one project/runtime-session scope.

    The title hook (UserPromptSubmit) summarizes the prompt once and records the
    label here so the finish announcement (Stop) speaks the *exact same* feature
    — one OpenRouter call, shown in the Kitty title and spoken aloud. A runtime
    session key isolates concurrent Claude sessions sharing a working directory.
    Best effort: a write failure just means the announcement re-summarizes.

    Args:
        project_path: Project whose summarized title is cached.
        label: Summarized feature label shown and later spoken.
        feature_key: Optional stable runtime session id; empty retains the
            project-wide scope used by tracked Codex and Local launches.
    """
    label = (label or "").strip()
    if not label:
        return
    try:
        path = _project_feature_label_path(project_path, feature_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(label, encoding="utf-8")
        tmp.replace(path)
        append_log(
            f"feature label stored project={project_path} session_scoped={bool(feature_key)}"
        )
    except OSError as exc:
        append_log(f"feature label store failed project={project_path}: {exc}")


def read_project_feature_label(project_path: str, feature_key: str = "") -> str:
    """Return the stored label for a project/runtime-session scope, or ``""``.

    Keyed labels remain valid for the lifetime of their session so long-running
    agents keep the title chosen at initialization. Legacy project-wide labels
    return empty once older than :data:`FEATURE_LABEL_TTL_SECONDS`, preventing
    an unrelated later launch from inheriting an old task. Never raises.

    Args:
        project_path: Project whose summarized title is requested.
        feature_key: Optional stable runtime session id matching the title hook.
    """
    try:
        path = _project_feature_label_path(project_path, feature_key)
        if not path.is_file():
            append_log(
                f"feature label miss project={project_path} session_scoped={bool(feature_key)}"
            )
            return ""
        if not feature_key and (
            time.time() - path.stat().st_mtime
        ) > FEATURE_LABEL_TTL_SECONDS:
            append_log(
                f"feature label stale project={project_path} session_scoped={bool(feature_key)}"
            )
            return ""
        label = path.read_text(encoding="utf-8").strip()
        append_log(
            f"feature label hit project={project_path} session_scoped={bool(feature_key)}"
        )
        return label
    except OSError as exc:
        append_log(f"feature label read failed project={project_path}: {exc}")
        return ""


def stored_completion_message(
    project_name: str, project_path: str = "", feature_key: str = ""
) -> str:
    """Build ``"Project X done with <feature>"`` from the stored label only.

    Reads the feature label the launch/title path already cached for this
    project — no OpenRouter call — so Stop-hook finish announcements speak the
    same feature shown in the terminal title. Returns
    ``""`` when no fresh label is stored, so the caller keeps the generic
    "finished on <folder>" wording.

    Args:
        project_name: Human-readable project name spoken in the message.
        project_path: Project path the label was stored under.
        feature_key: The finishing agent's launch session key. When set, only
            that session's own label is read — never the project-wide one,
            which a concurrent launch in the same project may have replaced
            (speaking a wrong label is worse than the generic fallback).

    Returns:
        The spoken completion message, or ``""`` to fall back.
    """
    label = read_project_feature_label(project_path, feature_key)
    if not label:
        return ""
    project_label = (
        project_name.strip()
        or (human_project_name(project_path) if project_path.strip() else "")
        or "this project"
    )
    return f"Project {project_label} done with {label}"


def play_summary_warning(status: str, codex_home: Path) -> bool:
    """Speak the OpenRouter warning sound for a billing-failure status.

    Rate-limited and out-of-credits failures get distinct spoken warnings in an
    otherwise-unused female voice (see ``warning_for_status``) so a human can
    tell which one happened. The actual speech is delegated to the agent-tts
    engine, which honors ``ATTS_NO_AUDIO`` so test runs stay silent.

    Args:
        status: A ``STATUS_*`` code from the kitty summarizer payload.
        codex_home: Config directory holding the TTS voice assets.

    Returns:
        True when a warning was dispatched, False otherwise.
    """
    warning = warning_for_status(status)
    if not warning:
        return False
    text, voice = warning
    append_log(f"openrouter warning status={status} voice={voice}")
    run_agent_tts(["voice", "--text", text, "--voice", voice, "--codex-home", str(codex_home)])
    return True


def summarized_completion_message(
    project_name: str,
    task_description: str,
    codex_home: Path,
    project_path: str = "",
    feature_key: str = "",
) -> str:
    """Build a feature-aware finish message from the task prompt.

    Returns a message like ``"Project agent command center done with persistent
    dark mode toggle"``. The feature label is the **exact** one the terminal
    title computed when the runtime session was initialized: the title hook
    stores it per session, and this reads it back so the Kitty title and spoken
    feature remain identical from a single OpenRouter call. A keyed session
    never summarizes a later prompt when that stored title is unavailable; it
    uses generic finish wording instead. Legacy unkeyed runtimes may summarize
    the prompt as a compatibility fallback. On a billing failure the matching
    warning sound is played and an empty string is returned so the caller falls
    back to generic wording; the same empty-string fallback covers a missing
    key, network errors, and unusable responses.

    Args:
        project_name: Human-readable project name spoken in the message.
        task_description: The user's task prompt, summarized only for an
            unkeyed compatibility fallback.
        codex_home: Config directory used for the TTS voice cache.
        project_path: Project path used to read the stored label and to recover a
            name when ``project_name`` is empty, so announcements never say a
            generic placeholder.
        feature_key: Optional stable runtime session id matching the title hook.

    Returns:
        The spoken completion message, or an empty string to fall back.
    """
    project_label = (
        project_name.strip()
        or (human_project_name(project_path) if project_path.strip() else "")
        or "this project"
    )
    # Prefer the label the title hook already computed for this project/session,
    # so the spoken feature matches the Kitty title exactly and no second
    # OpenRouter call is made.
    stored = read_project_feature_label(project_path, feature_key)
    if stored:
        return f"Project {project_label} done with {stored}"
    if feature_key:
        # A keyed launch already had its one opportunity to create the title.
        # Never replace that session identity by summarizing a later follow-up;
        # a missing cache safely degrades to agent-tts's generic finish wording.
        append_log(
            "session feature label unavailable; finish summary not regenerated "
            f"project={project_path}"
        )
        return ""
    task = " ".join((task_description or "").split())
    if not task:
        return ""
    # The kitty CLI owns summarization; fall back to generic wording when it is
    # unavailable so a missing sibling repo never breaks the announcement.
    external = external_kitty_description(task, project_path)
    if external:
        status = external.get("status", "")
        label = external.get("label", "")
        if status == STATUS_OK and label:
            store_project_feature_label(project_path, label, feature_key)
            return f"Project {project_label} done with {label}"
        if play_summary_warning(status, codex_home):
            append_log(f"summary unavailable status={status} detail={external.get('detail', '')}")
    return ""


def summarized_prompt_title(
    prompt: str,
    project_path: str = "",
    codex_home: str = "",
    feature_key: str = "",
    kind: str = "",
) -> str:
    """Return the supplied title, a cached/OpenRouter prompt summary, or the fallback title.

    Thin wrapper delegating to _summarized_prompt_title_impl.
    Parameters: prompt, project_path, codex_home, feature_key, kind.
    Returns: the _summarized_prompt_title_impl result.
    """
    print(f"prompt={prompt}, project_path={project_path}, codex_home={codex_home}, feature_key={feature_key}, kind={kind}", file=sys.stderr)
    _result = _summarized_prompt_title_impl(prompt, project_path, codex_home, feature_key, kind)
    print(_result, file=sys.stderr)
    return _result

def _summarized_prompt_title_impl(
    prompt: str,
    project_path: str = "",
    codex_home: str = "",
    feature_key: str = "",
    kind: str = "",
) -> str:
    """Return the supplied title, a cached/OpenRouter prompt summary, or the fallback title.

    A nonempty trailing ``-t`` value is scoped to the active command and used
    directly, while the normal path keeps the visible terminal title and finish
    announcement aligned through the shared summary cache. When OpenRouter is
    not configured, skips summarization and categorization and falls back to the
    agent kind label (for example ``(codex)``).

    Parameters: prompt - user's task text; project_path - project used for Git title context; codex_home - config dir for billing warnings; feature_key - stable runtime session id for matching the finish announcement; kind - optional runtime agent kind for unconfigured fallback naming.
    Returns: terminal title text to set.
    """
    print(
        f"prompt={prompt} project_path={project_path} codex_home={codex_home} feature_key={feature_key} kind={kind}",
        file=sys.stderr,
    )
    title_override = PROMPT_TITLE_OVERRIDE_CONTEXT.get().strip()
    if title_override:
        first_letter_index = next(
            (index for index, character in enumerate(title_override) if character.isalpha()),
            None,
        )
        if first_letter_index is not None:
            title_override = (
                title_override[:first_letter_index]
                + title_override[first_letter_index].upper()
                + title_override[first_letter_index + 1:]
            )
        append_log(f"using supplied prompt title label={title_override!r}")
        store_project_feature_label(project_path, title_override, feature_key)
        result = build_window_title(title_override, project_path)
        print(result, file=sys.stderr)
        return result
    task = normalize_task_description(prompt)
    fallback = build_window_title(fallback_session_label(kind), project_path)
    if not task:
        print(fallback, file=sys.stderr)
        return fallback
    # The first prompt of a runtime session defines its title for the whole
    # session: the task context generally stays the same within one context
    # window (a genuinely new task warrants a new chat). Reusing the stored
    # session label keeps the Kitty title and the spoken finish announcement
    # stable across follow-up prompts and skips redundant OpenRouter calls.
    if feature_key:
        stored = read_project_feature_label(project_path, feature_key)
        if stored:
            append_log(f"reusing session title label label={stored!r} session_scoped=True")
            result = build_window_title(stored, project_path)
            print(result, file=sys.stderr)
            return result
    if not has_openrouter_api_key():
        print(fallback, file=sys.stderr)
        return fallback
    external = external_kitty_description(task, project_path)
    if external and (external.get("title") or external.get("label")):
        status = external.get("status", "")
        label = external.get("label", "")
        if status == STATUS_OK and label:
            # Always recompose through build_window_title. The external helper
            # still returns the legacy "AI · Project" title string; using it
            # verbatim leaves Kitty on the wrong format while tmux already has
            # the "AI - worktree" form.
            append_log(f"external kitty prompt title status=ok label={label!r}")
            store_task_category(STATE_DIR, project_path, feature_key, external.get("category", ""))
            store_project_feature_label(project_path, label, feature_key)
            result = build_window_title(label, project_path)
            print(result, file=sys.stderr)
            return result
        append_log(f"external kitty prompt title status={status} detail={external.get('detail', '')}")
        if codex_home and play_summary_warning(status, Path(codex_home).expanduser()):
            append_log(f"external prompt title summary unavailable status={status} detail={external.get('detail', '')}")
        # The fallback keeps the original prompt out of the title.
        print(fallback, file=sys.stderr)
        return fallback
    # The kitty CLI owns prompt summarization; when it is unavailable (sibling
    # repo not installed) use a neutral title until a label is available.
    print(fallback, file=sys.stderr)
    return fallback


def set_launch_prompt_title(kind: str, prompt: str, project_path: str) -> None:
    """Show a provisional launch title and resolve uncached labels in the background.

    Parameters: kind - runtime key; prompt - original task text; project_path - launch directory.
    Returns: None after preparing the title or scheduling its resolution.
    """
    print(f"kind={kind} prompt={prompt} project_path={project_path}", file=sys.stderr)
    feature_key = launch_feature_key()
    if PROMPT_TITLE_OVERRIDE_CONTEXT.get().strip():
        title = summarized_prompt_title(prompt, project_path, feature_key=feature_key)
        set_terminal_prompt_title(title)
        print(None, file=sys.stderr)
        return

    # Wrapped sessions use the registry's title and its session-scoped rescan.
    # The detached worker must not write into the terminal that launched them.
    transfer_receiver = bool(os.environ.get(ACC_TRANSFER_SOURCE_TMUX_ENV, "").strip())
    wrapped = should_wrap_agent_launch(kind, transfer_receiver) and shutil.which("tmux")
    label = read_project_feature_label(project_path, feature_key)
    if not wrapped:
        set_terminal_prompt_title(build_window_title(label or fallback_session_label(kind), project_path))
    if (
        not label
        and normalize_task_description(prompt)
        and kitty_description_executable()
        and has_openrouter_api_key()
    ):
        worker_env = dict(os.environ)
        command = [
            _tracker_executable_path(), "title", f"--prompt={prompt}",
            "--project-path", project_path, "--feature-key", feature_key,
            "--kind", kind,
        ]
        if wrapped:
            worker_env.pop("KITTY_WINDOW_ID", None)
        else:
            pid = os.getpid()
            worker_env["ACC_LAUNCH_TITLE_OWNER"] = f"{pid}:{read_stat(pid)[1]}"
            if sys.stdout.isatty():
                command.extend(["--terminal-device", os.ttyname(sys.stdout.fileno())])
        try:
            subprocess.Popen(
                command, env=worker_env, start_new_session=True,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            append_log(f"launch title worker unavailable: {exc}")
    print(None, file=sys.stderr)


def announce_dedup_window() -> float:
    """Return the hook-announcement dedup window in seconds (0 disables).

    Claude Code re-fires lifecycle hooks: ``SessionStart`` repeats on every
    context compaction/resume, and ``Stop`` repeats whenever a blocking Stop
    hook (e.g. a ``/goal`` condition) keeps the turn going. Each re-fire would
    otherwise replay the identical cached clip a minute or two later — the
    "announcement comes again, like run again" symptom. Suppress an identical
    spoken announcement seen within this window. Override with
    ``AGENT_COMMAND_CENTER_ANNOUNCE_DEDUP_SECONDS``; set to 0 to disable.
    """
    raw = os.environ.get("AGENT_COMMAND_CENTER_ANNOUNCE_DEDUP_SECONDS", "")
    if raw.strip():
        try:
            return max(0.0, float(raw))
        except ValueError:
            pass
    return 300.0


def announce_recently_spoken(event: str, project_name: str, text: str) -> bool:
    """Return whether this exact announcement was already spoken recently.

    Records the first time an ``(event, project, text)`` triple is spoken and
    suppresses identical repeats until :func:`announce_dedup_window` seconds have
    elapsed since that first utterance, so re-fired hooks do not replay the clip.
    The window is measured from the first utterance (not refreshed on each
    suppressed repeat) so a genuinely new identical announcement is heard again
    once the window passes.

    Args:
        event: Announcement event keyword (e.g. ``"start"``/``"finish"``).
        project_name: Project name spoken in the announcement.
        text: The fully-resolved spoken text.

    Returns:
        True when the announcement should be suppressed as a recent duplicate.
    """
    window = announce_dedup_window()
    if window <= 0 or not text:
        return False
    key = hashlib.sha256(f"{event}\0{project_name}\0{text}".encode("utf-8")).hexdigest()
    current = datetime.now(timezone.utc)
    with locked_state() as state:
        seen = state.setdefault("hook_announcements", {})
        # Bound the dict: drop entries older than an hour or the window.
        cutoff = max(window, 3600.0)
        for stored_key, timestamp in list(seen.items()):
            parsed = parse_time(timestamp)
            if not parsed or (current - parsed).total_seconds() > cutoff:
                seen.pop(stored_key, None)
        parsed = parse_time(seen.get(key))
        if parsed and (current - parsed).total_seconds() <= window:
            return True
        seen[key] = current.isoformat()
    return False
