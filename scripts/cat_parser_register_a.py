"""codex-agent-tracker — subparser registration helpers, first half (session, transfer, management commands).
"""

import sys
import argparse
import os
import sys
from pathlib import Path
from programming_prompts import HARNESS_BY_NAME, HARNESS_NAMES, HARNESS_SPECS, ProgrammingPromptError, apply_action as apply_programming_prompt_action, annotate_prompt_with_selected_skills, codex_skill_config_override, skill_in_use
from agent_model_catalog import DEFAULT_MODELS, DEFAULT_EFFORTS, HARNESS_SELECTORS, VIBE_MODELS, vibe_model_environment, effort_specs, normalize_reasoning_effort, MODEL_FLAG_COMMAND_KINDS, OPENCODE_DEEPSEEK_FLASH_FREE_MODEL, format_model_list, is_public_repo_only_model, model_specs, resolve_effort, resolve_model_flag, resolve_model_effort_flag, model_metadata_label, pronounce_decimal_points, supported_efforts



def _register_start_parser(sub, parser):
    """Register the 'start' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new start subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    start = sub.add_parser("start")
    start.add_argument("--token", required=True)
    start.add_argument("--label", required=True)
    start.add_argument("--kind", required=True)
    start.add_argument("--pid", type=int, required=True)
    start.add_argument("--cwd", default="")
    start.add_argument("--command", default="")
    start.add_argument("--voice", default="")
    start.add_argument("--codex-home", default=str(Path.home() / ".codex"))
    start.add_argument("--lmstudio-model", default="")
    start.add_argument("--model-name", default="")
    start.add_argument("--project-path", default="")
    start.add_argument("--project-name", default="")
    start.add_argument("--completion-message", default="")
    # Launch session key scoping the stored feature label; wrappers may omit it
    # because cmd_start falls back to the inherited ACC_FEATURE_KEY.
    start.add_argument("--feature-key", default="")
    start.add_argument("--instance-number", default="")
    start.add_argument("--codex-instance", default="")
    start.add_argument("--agent-display", default="")
    start.add_argument("--queue-id", default="")
    start.add_argument("--followup-chain", default="")
    start.add_argument("--kitty-window-id", default="")
    start.add_argument("--terminal-device", default="")
    start.add_argument("--quiet", action="store_true")
    start.set_defaults(func=cmd_start)
    print(start, file=sys.stderr)
    return start



def _register_finish_parser(sub, parser):
    """Register the 'finish' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new finish subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    finish = sub.add_parser("finish")
    finish.add_argument("--token", required=True)
    finish.add_argument("--status", type=int, default=0)
    finish.add_argument("--quiet", action="store_true")
    finish.set_defaults(func=cmd_finish)
    print(finish, file=sys.stderr)
    return finish



def _register_window_wait_parser(sub, parser):
    """Register the 'window_wait' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new window_wait subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)
    window_wait = sub.add_parser(
        "w",
        help="exit 0 when comma-separated CLI window ids are already done",
    )
    window_wait.add_argument(
        "selector",
        help="window ids such as 2,4, all, or a workspace range such as WS1-8",
    )
    window_wait.set_defaults(func=cmd_w)
    print(window_wait, file=sys.stderr)
    return window_wait



def _register_shutdown_parser(sub, parser):
    """Register the 'shutdown' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new shutdown subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)
    shutdown = sub.add_parser("request-shutdown", aliases=["rs"])
    shutdown.add_argument("-np", "--no-push", dest="no_push", action="store_true", help="skip private repository backup")
    shutdown.add_argument("-dc", "--dont-close-discord", dest="keep_discord", action="store_true", help="leave Discord running")
    shutdown.set_defaults(func=cmd_request_shutdown)
    print(shutdown, file=sys.stderr)
    return shutdown



def _register_model_status_parser(sub, parser):
    """Register the 'model_status' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new model_status subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    model_status = sub.add_parser("model-status")
    model_status.add_argument("--json", action="store_true")
    model_status.set_defaults(func=native_command("model-status", flags=("json",)))
    print(model_status, file=sys.stderr)
    return model_status



def _register_voice_parser(sub, parser):
    """Register the 'voice' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new voice subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    voice = sub.add_parser("voice")
    voice.add_argument("--text", required=True)
    voice.add_argument("--voice", required=True)
    voice.add_argument("--codex-home", required=True)
    voice.add_argument("--no-play", action="store_true")
    voice.set_defaults(func=native_command("voice", options=("text", "voice", "codex_home"), flags=("no_play",)))
    print(voice, file=sys.stderr)
    return voice



def _register_announce_parser(sub, parser):
    """Register the 'announce' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new announce subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    announce = sub.add_parser("announce")
    announce.add_argument("--event", required=True, choices=["start", "finish"])
    announce.add_argument("--voice", required=True)
    announce.add_argument("--codex-home", required=True)
    announce.add_argument("--label", default="")
    announce.add_argument("--project-name", default="")
    announce.add_argument("--project-path", default="")
    announce.add_argument("--task-description", default="")
    announce.add_argument("--completion-message", default="")
    announce.add_argument("--model-name", default="")
    announce.add_argument("--feature-key", default="")
    announce.set_defaults(func=cmd_announce)
    print(announce, file=sys.stderr)
    return announce



def _register_clarify_parser(sub, parser):
    """Register the 'clarify' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new clarify subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    clarify = sub.add_parser("clarify")
    clarify.add_argument("--voice", required=True)
    clarify.add_argument("--codex-home", required=True)
    clarify.add_argument("--project-name", default="")
    clarify.add_argument("--project-path", default="")
    clarify.add_argument("--task-description", default="")
    # Accepted for notify-hook compatibility; the spoken question is project-based
    # and never echoes raw attention text, so this value is intentionally ignored.
    clarify.add_argument("--question", default="")
    clarify.set_defaults(func=native_command("clarify", options=("voice", "codex_home", "project_name", "project_path")))
    print(clarify, file=sys.stderr)
    return clarify



def _register_title_parser(sub, parser):
    """Register the 'title' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new title subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    title = sub.add_parser("title", help="summarize a prompt and set the terminal title")
    title.add_argument("--prompt", required=True)
    title.add_argument("--project-path", default="")
    title.add_argument("--codex-home", default="")
    title.add_argument("--kitty-window-id", default="")
    title.add_argument("--kitty-listen-on", default="")
    title.add_argument("--kitty-pid", default="")
    title.add_argument("--terminal-device", default="")
    title.add_argument("--feature-key", default="")
    title.add_argument("--kind", default="")
    title.set_defaults(func=cmd_title)

    silent = EnvironmentCommands(sub).add("silent", "mute or unmute ACC announcements", native_command("silent", values=("action",), options=("voice", "codex_home")), aliases=("sil",))
    silent.add_argument(
        "action",
        nargs="?",
        choices=["on", "off", "toggle", "status"],
        default="toggle",
    )
    silent.add_argument("--voice", default=os.environ.get("CODEX__TTS_VOICE", "af_sky"))
    silent.add_argument(
        "--codex-home",
        default=os.environ.get("CODEX_HOME", str(Path.home() / ".codex")),
    )

    speed = EnvironmentCommands(sub).add("speed", "read or set announcement speed multiplier", native_command("speed", values=("value",)), aliases=("sp",))
    speed.add_argument("value", nargs="?", default=None, help="positive speed multiplier, or status")

    volume = EnvironmentCommands(sub).add("volume", "read or set announcement volume percentage", native_command("volume", values=("value",)), aliases=("vol",))
    volume.add_argument("value", nargs="?", default=None, help="positive volume percentage, or status")
    print(title, file=sys.stderr)
    return title



def _register_programming_prompts_parser(sub, parser):
    """Register the 'programming_prompts' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new programming_prompts subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    programming_prompts = sub.add_parser(
        "pp",
        help="enable, disable, or report native programming prompts",
    )
    programming_prompt_actions = programming_prompts.add_subparsers(
        dest="pp_action", required=False
    )
    for pp_action in ("enable", "disable", "status", "rebuild"):
        pp_parser = programming_prompt_actions.add_parser(
            pp_action,
            help=f"{pp_action} programming prompts for selected harnesses",
        )
        family_group = pp_parser.add_mutually_exclusive_group()
        family_group.add_argument(
            "-v2",
            "--v2",
            dest="version2",
            action="store_true",
            help="target all currently discovered V2 skills",
        )
        family_group.add_argument(
            "-linux",
            "--linux",
            dest="linux",
            action="store_true",
            help="target the Linux desktop configuration skill family",
        )
        family_group.add_argument(
            "-both",
            "--both",
            dest="both",
            action="store_true",
            help="target ORIGINAL and all currently discovered V2 skills together",
        )
        pp_parser.add_argument(
            "--skill",
            "--skills",
            dest="skill_selectors",
            action="append",
            default=[],
            metavar="NAME[,NAME...]",
            help="target individual discovered skills (repeatable; use family:name when ambiguous)",
        )
        pp_parser.add_argument(
            "--check",
            dest="check",
            action="store_true",
            help=(
                "report whether each --skill is currently applied; prints one "
                "machine-readable line per skill and exits 0 in use, 1 idle"
            ),
        )
        for harness_name in HARNESS_NAMES:
            pp_parser.add_argument(
                f"-{harness_name}",
                f"--{harness_name}",
                dest="harnesses",
                action="append_const",
                const=harness_name,
                help=f"limit the operation to {HARNESS_BY_NAME[harness_name].title}",
            )
        pp_parser.set_defaults(func=cmd_programming_prompts, action=pp_action)
    programming_prompts.set_defaults(func=cmd_programming_prompts, action="status")

    configure_prompts = programming_prompt_actions.add_parser(
        "configure",
        aliases=["config"],
        help="open the arrow-key menu for both prompt versions",
    )
    configure_prompts.set_defaults(func=cmd_programming_prompts_configure, action="configure")
    print(programming_prompts, file=sys.stderr)
    return programming_prompts



def _register_session_exec_parser(sub, parser):
    """Register the 'session_exec' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new session_exec subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    session_exec = sub.add_parser("session-exec", add_help=False)
    session_exec.add_argument("--kind", required=True)
    session_exec.add_argument("--project", required=True)
    session_exec.add_argument("--env-json", required=True)
    session_exec.add_argument("command", nargs=argparse.REMAINDER)
    session_exec.set_defaults(func=cmd_session_exec)
    print(session_exec, file=sys.stderr)
    return session_exec



def _register_raw_launch_parser(sub, parser):
    """Register the 'raw_launch' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new raw_launch subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    raw_launch = sub.add_parser(
        "raw-launch",
        help="run a native agent wrapper through ACC tmux session handling",
    )
    raw_launch.add_argument("--kind", required=True, choices=sorted(AGENT_TYPES))
    raw_launch.add_argument("command", nargs=argparse.REMAINDER)
    raw_launch.set_defaults(func=cmd_raw_launch)
    print(raw_launch, file=sys.stderr)
    return raw_launch



def _register_capture_runtime_parser(sub, parser):
    """Register the 'capture_runtime' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new capture_runtime subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    capture_runtime = sub.add_parser("capture-runtime-session-id")
    capture_runtime.add_argument("--kind", default="")
    capture_runtime.add_argument("--project", default="")
    capture_runtime.add_argument("--tmux-name", default="")
    capture_runtime.add_argument("--attempts", type=int, default=12)
    capture_runtime.add_argument("--interval", type=float, default=5.0)
    capture_runtime.set_defaults(func=cmd_capture_runtime_session_id)
    print(capture_runtime, file=sys.stderr)
    return capture_runtime



def _register_reassert_title_parser(sub, parser):
    """Register the 'reassert_title' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new reassert_title subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    reassert_title = sub.add_parser(
        "reassert-session-title",
        help="re-apply full AI-project-worktree title for one live session",
    )
    reassert_title.add_argument("session_id")
    reassert_title.set_defaults(func=cmd_reassert_session_title)
    print(reassert_title, file=sys.stderr)
    return reassert_title



def _register_sessions_parser(sub, parser):
    """Register the 'sessions' subparser, nested subparsers, options and defaults.

    Thin wrapper delegating to __register_sessions_parser_impl.
    Parameters: sub, parser.
    Returns: the __register_sessions_parser_impl result.
    """
    print(f"sub={sub}, parser={parser}", file=sys.stderr)
    _result = __register_sessions_parser_impl(sub, parser)
    print(_result, file=sys.stderr)
    return _result

def __register_sessions_parser_impl(sub, parser):
    """Register the 'sessions' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new sessions subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    sessions = sub.add_parser("sessions", help="list and attach wrapped agent tmux sessions")
    sessions_sub = sessions.add_subparsers(dest="sessions_command", required=True)
    sessions_rename = sessions_sub.add_parser("rename", help="replace a session's AI summary")
    sessions_rename.add_argument("session_id", help="stable ACC session id")
    sessions_rename.add_argument("summary", help="replacement summary; quote multiword text")
    sessions_rename.add_argument(
        "--category", default="",
        help="explicit task category (feature, bugfix, docs, query, config, refactor, test, prompt, other, performance); "
             "the F2 rename editors map the first nine to Alt+1..Alt+9; "
             "without it the AI picks one from the new title and the session's prompt history",
    )
    sessions_rename.set_defaults(func=cmd_sessions_rename)
    sessions_list = sessions_sub.add_parser("list", help="list recorded sessions")
    sessions_list.add_argument("--plain", action="store_true", help="machine-readable TSV rows")
    sessions_list.set_defaults(func=cmd_sessions_list)
    sessions_worktrees = sessions_sub.add_parser(
        "worktrees",
        help="list linked Git worktrees established by a session",
    )
    sessions_worktrees.add_argument("--kind", default="codex", help="ACC agent kind")
    sessions_worktrees.add_argument("--runtime-id", help="native runtime session id")
    sessions_worktrees.add_argument("--project", help="launch repository path")
    sessions_worktrees.add_argument("--codex-home", default="", help="Codex home for the session")
    sessions_worktrees.add_argument(
        "--title",
        default="",
        help="focused Kitty window title; lists only that session's worktrees",
    )
    sessions_worktrees.add_argument(
        "--all",
        action="store_true",
        help="list linked worktrees for every recorded session",
    )
    sessions_worktrees.add_argument(
        "--gui",
        action="store_true",
        help="show the list in a zenity overlay",
    )
    sessions_worktrees.set_defaults(func=cmd_sessions_worktrees)
    sessions_sub.add_parser("browse", help="arrow-key browser; Enter attaches").set_defaults(
        func=cmd_sessions_browse
    )
    sessions_attach = sessions_sub.add_parser("attach", help="attach to one session by id")
    sessions_attach.add_argument("session_id")
    sessions_attach.set_defaults(func=cmd_sessions_attach)
    sessions_reload = sessions_sub.add_parser(
        "reload",
        help="reload one session in its default project checkout",
    )
    sessions_reload.add_argument("session_id")
    sessions_reload.set_defaults(func=cmd_sessions_reload)
    sessions_record_model = sessions_sub.add_parser(
        "record-model",
        help="persist a Claude/Codex model observed in a live tmux pane",
    )
    sessions_record_model.add_argument("tmux_name")
    sessions_record_model.add_argument("--model", required=True)
    sessions_record_model.set_defaults(func=cmd_sessions_record_model)
    sessions_sub.add_parser(
        "restore",
        help="restore selected detached tmux panes without opening windows",
    ).set_defaults(func=cmd_sessions_restore)
    sessions_sub.add_parser(
        "prune-greeting",
        help="kill and unregister installation_scripts greeting harness rows",
    ).set_defaults(func=cmd_sessions_prune_greeting)
    sessions_sub.add_parser(
        "prune",
        help="kill and unregister every wrapped session except the current tmux session",
    ).set_defaults(func=cmd_sessions_prune)
    sessions_sub.add_parser(
        "close-transfer-source",
        help="close the old tmux session authorized for this transfer receiver",
    ).set_defaults(func=cmd_sessions_close_transfer_source)
    print(sessions, file=sys.stderr)
    return sessions



def _register_transfer_parser(sub, parser):
    """Register the 'transfer' subparser, nested subparsers, options and defaults.

    Thin wrapper delegating to __register_transfer_parser_impl.
    Parameters: sub, parser.
    Returns: the __register_transfer_parser_impl result.
    """
    print(f"sub={sub}, parser={parser}", file=sys.stderr)
    _result = __register_transfer_parser_impl(sub, parser)
    print(_result, file=sys.stderr)
    return _result

def __register_transfer_parser_impl(sub, parser):
    """Register the 'transfer' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new transfer subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    transfer = sub.add_parser(
        "transfer",
        help=(
            "continue a task inside an existing git worktree; optional source "
            "session transcript + free-text prompt (used by phrase_automation "
            "Shift+Enter transfer mode)"
        ),
    )
    transfer.add_argument(
        "--worktree",
        default="",
        help=(
            "absolute path of the existing worktree to launch in; inferred "
            "from --source-session when omitted"
        ),
    )
    transfer.add_argument(
        "--source-session",
        default="",
        help="source ACC registry id or acc-* tmux name selected for transfer",
    )
    transfer.add_argument(
        "--prompt",
        default="",
        help="free-text continue instructions (empty → read chat history)",
    )
    transfer.add_argument(
        "--session-id",
        default="",
        help="optional source ACC tmux session to capture as transcript",
    )
    transfer.add_argument(
        "--compact",
        action="store_true",
        help="compact the captured transcript into instructions before launch",
    )
    transfer.add_argument(
        "--harness",
        default="ca",
        help="receiver harness (ca, aa/ag, va, cca, ga, oa, …); default ca",
    )
    transfer.add_argument(
        "--codex-instance",
        type=int,
        default=0,
        help="registered CX account id for a Codex receiver",
    )
    transfer.add_argument(
        "--model",
        default="",
        help="optional upstream model id or catalog flag",
    )
    transfer.add_argument(
        "--effort",
        default="",
        help="optional reasoning effort (-l/-m/-h/-xh/-max or low/medium/…)",
    )
    transfer.add_argument(
        "--note-id",
        default="",
        help="phrase_automation in-progress note id for linkage",
    )
    transfer.add_argument(
        "--notes-file",
        default="",
        help="phrase_automation notes document path for linkage",
    )
    transfer.add_argument(
        "--note-text",
        default="",
        help="original task note text embedded in the composed prompt",
    )
    transfer_output = transfer.add_mutually_exclusive_group()
    transfer_output.add_argument(
        "--dry-run",
        action="store_true",
        help="print the composed prompt and exit without launching",
    )
    transfer_output.add_argument(
        "--copy",
        dest="copy_only",
        action="store_true",
        help="copy the handoff prompt without launching or closing any session",
    )
    transfer.set_defaults(func=cmd_transfer)
    print(transfer, file=sys.stderr)
    return transfer



def _register_transfer_menu_parser(sub, parser):
    """Register the 'transfer_menu' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new transfer_menu subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    transfer_menu = sub.add_parser(
        "transfer-menu",
        help="pick a receiving agent and edit context for one source session",
    )
    transfer_menu.add_argument(
        "--source-session",
        required=True,
        help="source ACC registry id or acc-* tmux name",
    )
    transfer_menu.set_defaults(func=cmd_transfer_menu)
    print(transfer_menu, file=sys.stderr)
    return transfer_menu



def _register_transfer_window_parser(sub, parser):
    """Register the 'transfer_window' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new transfer_window subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    transfer_window = sub.add_parser(
        "transfer-window",
        help="choose a transfer destination in a desktop menu before opening its console",
    )
    transfer_window_source = transfer_window.add_mutually_exclusive_group(required=True)
    transfer_window_source.add_argument(
        "--title", help="exact focused Kitty title published by the source ACC session",
    )
    transfer_window_source.add_argument(
        "--session-id", help="exact registered ACC session id",
    )
    transfer_window.set_defaults(func=cmd_transfer_window)
    print(transfer_window, file=sys.stderr)
    return transfer_window



def _register_copy_window_parser(sub, parser):
    """Register the 'copy_window' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new copy_window subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    copy_window = sub.add_parser(
        "copy-window",
        help="copy the transfer handoff for the ACC session behind a Kitty title",
    )
    copy_window_source = copy_window.add_mutually_exclusive_group(required=True)
    copy_window_source.add_argument(
        "--title", help="exact focused Kitty title published by the source ACC session",
    )
    copy_window_source.add_argument(
        "--session-id", help="exact registered ACC session id",
    )
    copy_window.set_defaults(func=cmd_copy_window)
    print(copy_window, file=sys.stderr)
    return copy_window



def _register_prompt_history_parser(sub, parser):
    """Register the 'prompt_history' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new prompt_history subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    prompt_history = sub.add_parser(
        "prompt-history", help="show this ACC session's conversation in a popup",
    )
    prompt_history_source = prompt_history.add_mutually_exclusive_group()
    prompt_history_source.add_argument("--session-id", default="")
    prompt_history_source.add_argument("--title", default="")
    prompt_history.add_argument(
        "--json", action="store_true",
        help="print the exact session title, prompts, and conversation turns as JSON",
    )
    prompt_history.set_defaults(func=cmd_prompt_history)
    print(prompt_history, file=sys.stderr)
    return prompt_history



def _register_parser_ca_parser(sub, parser):
    """Register the 'parser_ca' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_ca subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_ca = sub.add_parser("ca", aliases=["cx"], add_help=False)
    parser_ca.add_argument("--help", action="help")
    _add_image_flags(parser_ca)
    _add_goal_flags(parser_ca)
    _add_note_flags(parser_ca)
    parser_ca.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
    parser_ca.add_argument("--model", default="")
    _add_reasoning_effort_flags(
        parser_ca,
        default=DEFAULT_EFFORTS.get("codex", "medium"),
        include_max=True,
        include_ultra=True,
        include_persistent=True,
    )
    parser_ca.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_ca.set_defaults(func=cmd_launch_codex)
    print(parser_ca, file=sys.stderr)
    return parser_ca



def _register_parser_aa_parser(sub, parser):
    """Register the 'parser_aa' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_aa subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_aa = sub.add_parser("aa", aliases=["ag"], add_help=False, help="launch Google Antigravity")
    parser_aa.add_argument("--help", action="help")
    parser_aa.add_argument("--model")
    parser_aa.add_argument("--effort", dest="reasoning_effort",
                           choices=HARNESS_SELECTORS["antigravity"].efforts)
    for effort in effort_specs():
        if effort.name in HARNESS_SELECTORS["antigravity"].efforts:
            parser_aa.add_argument(f"-{effort.suffix}", f"--{effort.name}",
                                   dest="reasoning_effort", action="store_const", const=effort.name)
    _add_image_flags(parser_aa)
    _add_goal_flags(parser_aa)
    _add_note_flags(parser_aa)
    parser_aa.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_aa.set_defaults(func=cmd_launch_antigravity)
    print(parser_aa, file=sys.stderr)
    return parser_aa



def _register_parser_va_parser(sub, parser):
    """Register the 'parser_va' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_va subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_va = sub.add_parser("va", aliases=["vx"], add_help=False)
    parser_va.add_argument("--help", action="help")
    _add_goal_flags(parser_va)
    _add_note_flags(parser_va)
    _add_image_flags(parser_va)
    parser_va.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
    vibe_models = parser_va.add_mutually_exclusive_group()
    vibe_models.add_argument("--model", default="", help="Vibe model alias (VIBE_ACTIVE_MODEL)")
    for flag, label, alias, _, levels, _vision in VIBE_MODELS:
        vibe_models.add_argument(flag, dest="model", action="store_const", const=alias,
                                 help=f"{label} ({alias}), thinking: {', '.join(levels)}")
    vibe_efforts = parser_va.add_mutually_exclusive_group()
    for effort in effort_specs():
        if any(effort.name in levels for *_, levels, _vision in VIBE_MODELS):
            vibe_efforts.add_argument(*effort.flags, dest="reasoning_effort", action="store_const",
                                      const=effort.name, help=f"use {effort.name} thinking with a supported Vibe model")
    parser_va.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_va.set_defaults(func=cmd_launch_vibe)
    print(parser_va, file=sys.stderr)
    return parser_va



def _register_parser_cap_parser(sub, parser):
    """Register the 'parser_cap' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_cap subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_cap = sub.add_parser("cap", add_help=False)
    parser_cap.add_argument("--help", action="help")
    _add_goal_flags(parser_cap, include_no_skills=False)
    parser_cap.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
    parser_cap.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_cap.set_defaults(func=cmd_copy_prompt)
    print(parser_cap, file=sys.stderr)
    return parser_cap



def _register_parser_codex_select_parser(sub, parser):
    """Register the 'parser_codex_select' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_codex_select subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    # ``catN`` front-end target: switch the persisted ChatGPT login only. It
    # takes no flags, so ``add_help`` stays off and stray tokens land in
    # ``extra`` where :func:`cmd_select_codex_instance` rejects them.
    parser_codex_select = sub.add_parser("codex-select", add_help=False)
    parser_codex_select.add_argument("instance_id")
    parser_codex_select.add_argument("extra", nargs=argparse.REMAINDER)
    parser_codex_select.set_defaults(func=cmd_select_codex_instance)
    print(parser_codex_select, file=sys.stderr)
    return parser_codex_select



def _register_rate_limit_start_parser(sub, parser):
    """Register the 'rate_limit_start' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new rate_limit_start subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    rate_limit_start = sub.add_parser(
        "s",
        help="refresh harnesses and probe Codex accounts with idle rate-limit windows",
    )
    rate_limit_start.add_argument("--automatic", action="store_true", help="check for expired or idle Codex and Antigravity windows without active work")
    _add_note_flags(rate_limit_start)
    rate_limit_start.set_defaults(func=native_command("s", flags=("automatic",)))
    print(rate_limit_start, file=sys.stderr)
    return rate_limit_start



def _register_parser_oa_parser(sub, parser):
    """Register the 'parser_oa' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_oa subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    # ``oa`` — OpenRouter Codex, standardized on ``ca``: same goal flags, model
    # override, and ``-l/-m/-h/-xh`` reasoning selection. It reuses
    # ``cmd_launch_codex`` with ``kind="openrouter"`` so multi-word prompts,
    # default ``/goal`` and reasoning effort behave exactly like ``ca`` instead of
    # a duplicated launcher. Reasoning defaults to the OpenRouter config effort.
    parser_oa = sub.add_parser("oa", add_help=False)
    parser_oa.add_argument("--help", action="help")
    _add_image_flags(parser_oa)
    _add_goal_flags(parser_oa)
    _add_note_flags(parser_oa)
    parser_oa.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
    parser_oa.add_argument("--model", default="")
    _add_reasoning_effort_flags(parser_oa, default="high")
    parser_oa.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_oa.set_defaults(func=cmd_launch_codex, kind="openrouter")
    print(parser_oa, file=sys.stderr)
    return parser_oa
