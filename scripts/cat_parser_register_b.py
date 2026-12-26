"""codex-agent-tracker — subparser registration helpers, second half (harness launch and queue commands).
"""

import sys
import argparse
# Standalone imports do not run the tracker sibling loader.
if "_register_tracker_command" not in globals():
    from cat_parser_register_a import _bind_partial, _register_tracker_command
from agent_model_catalog import DEFAULT_MODELS, DEFAULT_EFFORTS, HARNESS_SELECTORS, VIBE_MODELS, vibe_model_environment, effort_specs, normalize_reasoning_effort, MODEL_FLAG_COMMAND_KINDS, OPENCODE_DEEPSEEK_FLASH_FREE_MODEL, format_model_list, is_public_repo_only_model, model_specs, resolve_effort, resolve_model_flag, resolve_model_effort_flag, model_metadata_label, pronounce_decimal_points, supported_efforts

_register_parser_na_parser = _bind_partial(_register_tracker_command, 'na')
_register_parser_nr_parser = _bind_partial(_register_tracker_command, 'nr')
_register_parser_cca_parser = _bind_partial(_register_tracker_command, 'cca')
_register_parser_cla_parser = _bind_partial(_register_tracker_command, 'cla')
_register_parser_clr_parser = _bind_partial(_register_tracker_command, 'clr')
_register_parser_cr_parser = _bind_partial(_register_tracker_command, 'cr')
_register_parser_ccr_parser = _bind_partial(_register_tracker_command, 'ccr')
_register_parser_cra_parser = _bind_partial(_register_tracker_command, 'cra')
_register_parser_clra_parser = _bind_partial(_register_tracker_command, 'clra')
_register_parser_ccra_parser = _bind_partial(_register_tracker_command, 'ccra')
_register_parser_qa_parser = _bind_partial(_register_tracker_command, 'qa')
_register_parser_qr_parser = _bind_partial(_register_tracker_command, 'qr')
_register_parser_qra_parser = _bind_partial(_register_tracker_command, 'qra')
_register_parser_commit_codex_parser = _bind_partial(_register_tracker_command, 'cac')
_register_parser_commit_claude_parser = _bind_partial(_register_tracker_command, 'ccc')
_register_parser_commit_cline_parser = _bind_partial(_register_tracker_command, 'clac')


def _register_parser_qac_parser(sub, parser):
    """Register the 'parser_qac' subparser, nested subparsers, options and defaults.

    Parameters: sub - subparsers action of the root dispatcher parser; parser - the root parser.
    Returns: the new parser_qac subparser.
    """
    print(f"sub={sub} parser={parser}", file=sys.stderr)

    parser_qac = _register_tracker_command("qac", sub, parser)
    for name in ("ora", "nra", "oac", "nac"):
        _register_tracker_command(name, sub, parser)
    print(parser_qac, file=sys.stderr)
    return parser_qac

_register_parser_help_parser = _bind_partial(_register_tracker_command, 'help')
_register_parser_kitty_guide_parser = _bind_partial(_register_tracker_command, 'kitty-guide')
_register_sg_parser = _bind_partial(_register_tracker_command, 'sg')
_register_process_pending_parser = _bind_partial(_register_tracker_command, 'process-pending-qwen-interrupts')
_register_turn_start_parser = _bind_partial(_register_tracker_command, 'turn-start')
_register_vibe_resumed_turn_parser = _bind_partial(_register_tracker_command, 'vibe-resumed-turn')
_register_turn_input_parser = _bind_partial(_register_tracker_command, 'turn-input')
_register_turn_complete_parser = _bind_partial(_register_tracker_command, 'turn-complete')
_register_child_pid_parser = _bind_partial(_register_tracker_command, 'set-child-pid')
_register_latest_parser = _bind_partial(_register_tracker_command, 'latest-session-id')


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
