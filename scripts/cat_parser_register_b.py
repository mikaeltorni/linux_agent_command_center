"""codex-agent-tracker — subparser registration helpers, second half (harness launch and queue commands).
"""

import sys
import argparse
import sys
from agent_model_catalog import DEFAULT_MODELS, DEFAULT_EFFORTS, HARNESS_SELECTORS, VIBE_MODELS, vibe_model_environment, effort_specs, normalize_reasoning_effort, MODEL_FLAG_COMMAND_KINDS, OPENCODE_DEEPSEEK_FLASH_FREE_MODEL, format_model_list, is_public_repo_only_model, model_specs, resolve_effort, resolve_model_flag, resolve_model_effort_flag, model_metadata_label, pronounce_decimal_points, supported_efforts





def _register_parser_na_parser(sub, parser):
    """Register the 'parser_na' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_na subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    # ``na`` — NVIDIA Codex, standardized on ``oa``: same goal flags, model
    # override, and ``-l/-m/-h/-xh`` reasoning selection. It reuses
    # ``cmd_launch_codex`` with ``kind="nvidia"`` so multi-word prompts, default
    # ``/goal`` and reasoning effort behave exactly like ``ca``/``oa`` instead of a
    # duplicated launcher. Reasoning defaults to the NVIDIA config effort.
    parser_na = sub.add_parser("na", add_help=False)
    parser_na.add_argument("--help", action="help")
    _add_image_flags(parser_na)
    _add_goal_flags(parser_na)
    _add_note_flags(parser_na)
    parser_na.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
    parser_na.add_argument("--model", default="")
    _add_reasoning_effort_flags(
        parser_na,
        default="high",
        include_max=True,
        include_ultra=True,
    )
    parser_na.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_na.set_defaults(func=cmd_launch_codex, kind="nvidia")
    print(parser_na, file=sys.stderr)
    return parser_na



def _register_parser_nr_parser(sub, parser):
    """Register the 'parser_nr' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_nr subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    # ``nr`` — resume the most recent NVIDIA Codex session. Mirrors ``cr`` but
    # carries ``kind="nvidia"`` so the shared ``cmd_resume_codex`` targets the
    # isolated ``nvidia`` launcher and its ``.codex-nvidia`` home.
    parser_nr = sub.add_parser("nr", add_help=False)
    parser_nr.add_argument("--help", action="help")
    _add_goal_flags(parser_nr)
    _add_note_flags(parser_nr)
    parser_nr.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
    _add_reasoning_effort_flags(
        parser_nr,
        default="high",
        include_max=True,
        include_ultra=True,
    )
    parser_nr.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_nr.set_defaults(func=cmd_resume_codex, kind="nvidia")
    print(parser_nr, file=sys.stderr)
    return parser_nr



def _register_parser_cca_parser(sub, parser):
    """Register the 'parser_cca' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_cca subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_cca = sub.add_parser("cca", add_help=False)
    parser_cca.add_argument("--help", action="help")
    _add_image_flags(parser_cca)
    _add_goal_flags(parser_cca)
    _add_note_flags(parser_cca)
    parser_cca.add_argument("-r", "--recursive", action="store_true", help="run the prompt through Claude's /loop skill")
    parser_cca.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
    parser_cca.add_argument("--model", default=default_model_for_kind("claude") or resolve_model_flag("claude", "opus"))
    # Claude Code's --effort additionally accepts max (its highest level).
    _add_reasoning_effort_flags(parser_cca, default="medium", include_max=True)
    parser_cca.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_cca.set_defaults(func=cmd_launch_claude)
    print(parser_cca, file=sys.stderr)
    return parser_cca



def _register_parser_cla_parser(sub, parser):
    """Register the 'parser_cla' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_cla subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_cla = sub.add_parser("cla", add_help=False)
    parser_cla.add_argument("--help", action="help")
    _add_image_flags(parser_cla)
    _add_goal_flags(parser_cla)
    _add_note_flags(parser_cla)
    parser_cla.add_argument("--model", default="")
    _add_reasoning_effort_flags(parser_cla, default="medium")
    parser_cla.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_cla.set_defaults(func=cmd_launch_cline)
    print(parser_cla, file=sys.stderr)
    return parser_cla



def _register_parser_clr_parser(sub, parser):
    """Register the 'parser_clr' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_clr subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_clr = sub.add_parser("clr", add_help=False)
    parser_clr.add_argument("--help", action="help")
    _add_goal_flags(parser_clr)
    _add_note_flags(parser_clr)
    parser_clr.add_argument("--id", dest="session_id", default="")
    parser_clr.add_argument("--model", default="")
    _add_reasoning_effort_flags(parser_clr, default="medium")
    parser_clr.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_clr.set_defaults(func=cmd_resume_cline)
    print(parser_clr, file=sys.stderr)
    return parser_clr



def _register_parser_cr_parser(sub, parser):
    """Register the 'parser_cr' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_cr subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_cr = sub.add_parser("cr", add_help=False)
    parser_cr.add_argument("--help", action="help")
    _add_goal_flags(parser_cr)
    _add_note_flags(parser_cr)
    parser_cr.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
    _add_reasoning_effort_flags(
        parser_cr,
        default="low",
        include_max=True,
        include_ultra=True,
        include_persistent=True,
    )
    parser_cr.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_cr.set_defaults(func=cmd_resume_codex)
    print(parser_cr, file=sys.stderr)
    return parser_cr



def _register_parser_ccr_parser(sub, parser):
    """Register the 'parser_ccr' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_ccr subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_ccr = sub.add_parser("ccr", add_help=False)
    parser_ccr.add_argument("--help", action="help")
    _add_goal_flags(parser_ccr)
    _add_note_flags(parser_ccr)
    parser_ccr.add_argument("-r", "--recursive", action="store_true", help="run the prompt through Claude's /loop skill")
    parser_ccr.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
    _add_reasoning_effort_flags(parser_ccr, default="low")
    parser_ccr.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_ccr.set_defaults(func=cmd_resume_claude)
    print(parser_ccr, file=sys.stderr)
    return parser_ccr



def _register_parser_cra_parser(sub, parser):
    """Register the 'parser_cra' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_cra subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    # All-repos resume pickers: cra/qra add --all to the codex/qwen picker,
    # clra opens Cline's native all-workspace history TUI, ccra opens a
    # cross-project Claude menu (Claude has no native all-repos resume).
    parser_cra = sub.add_parser("cra", add_help=False)
    parser_cra.add_argument("--help", action="help")
    _add_goal_flags(parser_cra)
    _add_note_flags(parser_cra)
    parser_cra.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
    _add_reasoning_effort_flags(parser_cra, default="low", include_persistent=True)
    parser_cra.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_cra.set_defaults(func=cmd_resume_codex, resume_all=True)
    print(parser_cra, file=sys.stderr)
    return parser_cra



def _register_parser_clra_parser(sub, parser):
    """Register the 'parser_clra' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_clra subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_clra = sub.add_parser("clra", add_help=False)
    parser_clra.add_argument("--help", action="help")
    parser_clra.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_clra.set_defaults(func=cmd_resume_cline_all)
    print(parser_clra, file=sys.stderr)
    return parser_clra



def _register_parser_ccra_parser(sub, parser):
    """Register the 'parser_ccra' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_ccra subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_ccra = sub.add_parser("ccra", add_help=False)
    parser_ccra.add_argument("--help", action="help")
    parser_ccra.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_ccra.set_defaults(func=cmd_resume_claude_all)
    print(parser_ccra, file=sys.stderr)
    return parser_ccra



def _register_parser_qa_parser(sub, parser):
    """Register the 'parser_qa' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_qa subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)


    parser_qa = sub.add_parser("qa", add_help=False)
    parser_qa.add_argument("--help", action="help")
    _add_image_flags(parser_qa)
    _add_goal_flags(parser_qa)
    _add_note_flags(parser_qa)
    parser_qa.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
    parser_qa.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_qa.set_defaults(func=cmd_queue_qwen)
    print(parser_qa, file=sys.stderr)
    return parser_qa



def _register_parser_qr_parser(sub, parser):
    """Register the 'parser_qr' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_qr subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_qr = sub.add_parser("qr", add_help=False)
    parser_qr.add_argument("--help", action="help")
    parser_qr.add_argument("--session-id", default="")
    _add_goal_flags(parser_qr)
    _add_note_flags(parser_qr)
    parser_qr.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
    parser_qr.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_qr.set_defaults(func=cmd_resume_qwen)
    print(parser_qr, file=sys.stderr)
    return parser_qr



def _register_parser_qra_parser(sub, parser):
    """Register the 'parser_qra' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_qra subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_qra = sub.add_parser("qra", add_help=False)
    parser_qra.add_argument("--help", action="help")
    parser_qra.add_argument("--session-id", default="")
    _add_goal_flags(parser_qra)
    _add_note_flags(parser_qra)
    parser_qra.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
    parser_qra.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_qra.set_defaults(func=cmd_resume_qwen, resume_all=True)
    print(parser_qra, file=sys.stderr)
    return parser_qra



def _register_parser_commit_codex_parser(sub, parser):
    """Register the 'parser_commit_codex' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_commit_codex subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    # Commit-mode aliases.
    parser_commit_codex = sub.add_parser("cac", add_help=False)
    parser_commit_codex.add_argument("--help", action="help")
    _add_goal_flags(parser_commit_codex, commit=True)
    _add_note_flags(parser_commit_codex)
    parser_commit_codex.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
    parser_commit_codex.add_argument("--model")
    _add_reasoning_effort_flags(parser_commit_codex, default="low", include_persistent=True)
    parser_commit_codex.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_commit_codex.set_defaults(func=cmd_launch_codex, commit_mode=True)
    print(parser_commit_codex, file=sys.stderr)
    return parser_commit_codex



def _register_parser_commit_claude_parser(sub, parser):
    """Register the 'parser_commit_claude' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_commit_claude subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_commit_claude = sub.add_parser("ccc", add_help=False)
    parser_commit_claude.add_argument("--help", action="help")
    _add_goal_flags(parser_commit_claude, commit=True)
    _add_note_flags(parser_commit_claude)
    parser_commit_claude.add_argument("-r", "--recursive", dest="recursive", action="store_true", help="run the prompt through Claude's bundled /loop skill before applying the commit skill")
    parser_commit_claude.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
    parser_commit_claude.add_argument("--model", default="claude-haiku-4-5-20251001")
    _add_reasoning_effort_flags(parser_commit_claude, default="low")
    parser_commit_claude.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_commit_claude.set_defaults(func=cmd_launch_claude, commit_mode=True)
    print(parser_commit_claude, file=sys.stderr)
    return parser_commit_claude



def _register_parser_commit_cline_parser(sub, parser):
    """Register the 'parser_commit_cline' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_commit_cline subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_commit_cline = sub.add_parser("clac", add_help=False)
    parser_commit_cline.add_argument("--help", action="help")
    _add_goal_flags(parser_commit_cline, commit=True)
    _add_note_flags(parser_commit_cline)
    parser_commit_cline.add_argument("--model", default="")
    _add_reasoning_effort_flags(parser_commit_cline, default="medium")
    parser_commit_cline.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_commit_cline.set_defaults(func=cmd_launch_cline, commit_mode=True)
    print(parser_commit_cline, file=sys.stderr)
    return parser_commit_cline



def _register_parser_qac_parser(sub, parser):
    """Register the 'parser_qac' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_qac subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_qac = sub.add_parser("qac", add_help=False)
    parser_qac.add_argument("--help", action="help")
    _add_goal_flags(parser_qac, commit=True)
    _add_note_flags(parser_qac)
    parser_qac.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
    parser_qac.set_defaults(reasoning_effort="low")
    parser_qac.add_argument("prompt", nargs=argparse.REMAINDER)
    parser_qac.set_defaults(func=cmd_queue_qwen, commit_mode=True)

    for command_name, runtime_kind, mode in (
        ("ora", "openrouter", "resume"), ("nra", "nvidia", "resume"),
        ("oac", "openrouter", "commit"), ("nac", "nvidia", "commit"),
    ):
        provider_parser = sub.add_parser(command_name, add_help=False)
        provider_parser.add_argument("--help", action="help")
        _add_goal_flags(provider_parser, commit=mode == "commit")
        _add_note_flags(provider_parser)
        provider_parser.add_argument("-sg", "--supergoal", dest="supergoal_repo", default="")
        provider_parser.add_argument("prompt", nargs=argparse.REMAINDER)
        provider_parser.set_defaults(
            func=cmd_resume_codex if mode == "resume" else cmd_launch_codex,
            kind=runtime_kind, resume_all=mode == "resume", commit_mode=mode == "commit",
        )
    print(parser_qac, file=sys.stderr)
    return parser_qac



def _register_parser_help_parser(sub, parser):
    """Register the 'parser_help' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_help subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_help = sub.add_parser(
        "help", help="print the full parameter, model, and runtime reference"
    )
    parser_help.add_argument(
        "topic",
        nargs="?",
        help="narrow to one command (cca), runtime (grok), 'models', or 'env'",
    )
    parser_help.set_defaults(func=cmd_help)
    print(parser_help, file=sys.stderr)
    return parser_help



def _register_parser_kitty_guide_parser(sub, parser):
    """Register the 'parser_kitty_guide' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_kitty_guide subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_kitty_guide = sub.add_parser(
        "kitty-guide",
        help="print a compact models, reasoning-efforts, and options tooltip for a Kitty launcher prompt",
    )
    parser_kitty_guide.add_argument(
        "--pid",
        type=int,
        default=None,
        help="Kitty process id whose active window screen is inspected",
    )
    parser_kitty_guide.add_argument(
        "--text",
        default=None,
        help="terminal screen text to inspect directly instead of querying Kitty",
    )
    parser_kitty_guide.add_argument(
        "--command",
        dest="command_name",
        default="",
        help="explicit ACC launcher command (for example cx1, ca, va2, cca)",
    )
    parser_kitty_guide.set_defaults(func=cmd_kitty_guide)
    print(parser_kitty_guide, file=sys.stderr)
    return parser_kitty_guide



def _register_sg_parser(sub, parser):
    """Register the 'sg' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new sg subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    sg = sub.add_parser("sg", help="search the web for a repository supergoal")
    sg.add_argument("repo", nargs="?")
    sg.set_defaults(func=cmd_supergoal_search)
    print(sg, file=sys.stderr)
    return sg



def _register_process_pending_parser(sub, parser):
    """Register the 'process_pending' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new process_pending subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    process_pending = sub.add_parser("process-pending-qwen-interrupts")
    process_pending.add_argument("--delay", type=float, default=0.0)
    process_pending.set_defaults(func=cmd_process_pending_qwen_interrupts)
    print(process_pending, file=sys.stderr)
    return process_pending



def _register_turn_start_parser(sub, parser):
    """Register the 'turn_start' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new turn_start subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    turn_start = sub.add_parser("turn-start")
    turn_start.add_argument("--token", default="")
    turn_start.add_argument("--turn-id", default="")
    turn_start.add_argument("--prompt", default="")
    turn_start.set_defaults(func=cmd_turn_start)
    print(turn_start, file=sys.stderr)
    return turn_start



def _register_vibe_resumed_turn_parser(sub, parser):
    """Register the internal command that the native Vibe hook uses on resume.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)
    resumed = sub.add_parser("vibe-resumed-turn")
    resumed.add_argument("--session", required=True)
    resumed.add_argument("--transcript", required=True)
    resumed.set_defaults(func=cmd_vibe_resumed_turn)
    print(resumed, file=sys.stderr)
    return resumed


def _register_turn_input_parser(sub, parser):
    """Register the 'turn_input' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new turn_input subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    turn_input = sub.add_parser("turn-input")
    turn_input.add_argument("event", choices=("waiting", "answered"))
    turn_input.add_argument("--token", required=True, help="tracked OpenCode run token")
    turn_input.add_argument("--turn-id", required=True, help="current native turn ID")
    turn_input.add_argument("--request-id", required=True, help="native input request ID")
    turn_input.set_defaults(func=cmd_turn_input)
    print(turn_input, file=sys.stderr)
    return turn_input



def _register_turn_complete_parser(sub, parser):
    """Register the 'turn_complete' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new turn_complete subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    turn_complete = sub.add_parser("turn-complete")
    turn_complete.add_argument("--queue-id", default="")
    turn_complete.add_argument("--token", default="")
    turn_complete.add_argument("--turn-id", default="")
    turn_complete.add_argument("--status", type=int, default=0)
    turn_complete.set_defaults(func=cmd_turn_complete)
    print(turn_complete, file=sys.stderr)
    return turn_complete



def _register_child_pid_parser(sub, parser):
    """Register the 'child_pid' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new child_pid subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    child_pid = sub.add_parser("set-child-pid")
    child_pid.add_argument("--token", required=True)
    child_pid.add_argument("--pid", type=int, required=True)
    child_pid.set_defaults(func=native_command("set-child-pid", options=("token", "pid")))
    print(child_pid, file=sys.stderr)
    return child_pid



def _register_latest_parser(sub, parser):
    """Register the 'latest' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new latest subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    latest = sub.add_parser("latest-session-id")
    latest.add_argument("--kind", choices=["codex", "qwen", "api", "openrouter", "nvidia"], default="qwen")
    latest.add_argument("--cwd", default="")
    latest.add_argument("--codex-home", default="")
    latest.set_defaults(func=native_command("latest-session-id", options=("kind", "cwd", "codex_home")))
    print(latest, file=sys.stderr)
    return latest



def _register_queue_parser(sub, parser):
    """Register the 'queue' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new queue subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    queue = sub.add_parser("queue")
    queue_sub = queue.add_subparsers(dest="queue_command", required=True)
    queue_sub.add_parser("list").set_defaults(func=native_command("queue", "list"))
    queue_cancel = queue_sub.add_parser("cancel")
    queue_cancel.add_argument("id")
    queue_cancel.set_defaults(func=native_command("queue", "cancel", values=("id",)))
    queue_retry = queue_sub.add_parser("retry")
    queue_retry.add_argument("id")
    queue_retry.set_defaults(func=native_command("queue", "retry", values=("id",)))
    queue_sub.add_parser("clear-done").set_defaults(func=native_command("queue", "clear-done"))
    _complete_harness_selector_parsers(sub)
    print(queue, file=sys.stderr)
    return queue
