"""Focused sibling module of codex-agent-tracker (cat_imports).
"""
import os
from contextvars import ContextVar
from pathlib import Path


from antigravity_images import INITIAL_IMAGES_OPTION, run_with_initial_images
from codex_model_definitions import PERSISTENT_EFFORT, PERSISTENT_MODEL

from agent_model_catalog import (
    DEFAULT_MODELS,
    DEFAULT_EFFORTS,
    HARNESS_SELECTORS,
    VIBE_MODELS,
    vibe_launch_selection,
    vibe_model_environment,
    effort_specs,
    normalize_reasoning_effort,
    MODEL_FLAG_COMMAND_KINDS,
    OPENCODE_DEEPSEEK_FLASH_FREE_MODEL,
    format_model_list,
    is_public_repo_only_model,
    model_specs,
    resolve_effort,
    resolve_model_flag,
    resolve_model_effort_flag,
    model_metadata_label,
    pronounce_decimal_points,
    supported_efforts,
)
from agent_parameter_catalog import (
    NIGHT_MODE_PROMPT_SUFFIX,
    TRAILING_TITLE_COMMANDS,
    apply_night_mode_prompt,
    register_parameter,
)
from tracker_project_context import (
    completion_message_for_project,
    default_project_root,
    git_summary_for_project,
    human_project_name,
    normalize_task_description,
    project_folder_name,
    project_git_context,
    build_window_title,
    task_description_from_command,
    test_run_message_for_project,
)
from tracker_formatting import (
    fmt_number,
    fmt_percent,
    fmt_tps,
    format_duration,
    format_lmstudio_summary,
    format_usage_summary,
    lmstudio_stats_for_agent,
    usage_for_kind,
)
from tracker_research import (
    DEFAULT_GITHUB_REPOSITORY,
    RequestWithHeaders,
    _duckduckgo_supergoal_results,
    _http_json,
    _looks_like_repo_arg,
    _readme_for_repo,
    _read_git_config_value,
    _supergoal_lines_from_readme,
    fetch_supergoal_research,
    normalize_github_slug,
    resolve_repo_slug,
)
from tracker_phrase_automation import (
    KBW_IN_PROGRESS_NOTE_ID_ENV,
    KBW_NOTES_FILE_ENV,
    add_phrase_automation_in_progress_note,
    mark_phrase_automation_note_transferred,
    maybe_mark_phrase_automation_note_done,
    phrase_automation_linkage_from_env,
    resolve_pa_command,
)
from session_prompt_history import (
    IMAGE_CONTEXT_HEADER,
    discussion_for_session,
    prompt_records_for_session,
    prompts_for_session,
    show_prompt_history_popup,
)
from session_prompt_image_files import turns_with_viewable_images, viewable_images
from stale_pane_monitor import capture_pane_tail, native_interruption_times, resolve_agent_workspace_number, update_stopped_agents_from_panes
from active_harnesses import read_current_harness_status
from rate_limit_timer import (
    CODEX_WEEKLY_FLOOR_KEY, available_cli_instances, codex_weekly_floor, codex_weekly_restrictions,
    read_status as read_rate_limit_status, require_weekly_floor,
    remaining_usage_windows, timer_for_kind,
)
from agent_workflow_status import (restart_registered_workflow, finish_registered_workflow,
    native_workflow_continuation, workflow_prompt_mode, parse_native_workflow_prompt,
    parse_native_goal_creation, update_workflow_recovery, workflow_request_source,
    read_workflow_request)
from acc_activity_stats import background_activity_publisher
from acc_github_activity import background_github_activity_monitor
from agent_status_publisher import (
    all_agents_finished_message,
    announce_finished_transition,
    announce_zero_running_agents,
    background_status_publisher,
    claim_all_agents_finished,
    codex_thread_has_active_goal,
    hook_running_snapshot,
    publish_agent_status_tick,
    rate_limit_announcement_deadline,
    rate_limit_announcement_text,
    rate_limit_instance_key,
    rate_limit_speech_text,
    read_status_snapshot,
)
from openrouter_key import (
    fallback_session_label,
    has_openrouter_api_key,
    openrouter_subprocess_env,
)
from opencode_status import project_session_id as latest_opencode_session_id
from tracker_sessions import (
    live_tmux_session_names,
    live_wrapped_sessions,
    BOOT_CONTINUATION_PROMPT,
    vibe_home_at_project,
    recover_vibe_resumed_turn,
    LAUNCHER_MODEL_KINDS,
    SESSION_KINDS,
    TITLE_RESCAN_INTERVAL_SECONDS,
    TITLE_PENDING_SUMMARY,
    TMUX_WRAP_KINDS,
    PruneNoCurrentSession,
    attach_session,
    bind_opencode_runtime_session,
    browse_sessions_interactive,
    claimed_runtime_session_ids,
    claude_resume_options,
    cline_storage_options,
    close_transfer_source,
    create_tmux_agent_session,
    current_tmux_session_name,
    focus_attached_session_window,
    format_plain_row,
    get_session,
    get_session_by_tmux_name,
    install_interrupt_guard,
    list_sessions,
    notify_message,
    persist_runtime_session_id_for_entry,
    pick_focused_transfer_destination,
    prune_greeting_harness_sessions,
    prune_sessions,
    record_observed_model,
    reassert_session_title,
    resolve_transfer_session,
    resolve_transfer_session_by_window_title,
    restore_failed_transfer_source,
    rescan_live_session_titles,
    resolve_summary_label,
    store_task_category,
    reload_session,
    restore_all_sessions,
    boot_restore_selection,
    session_run_active,
    session_window_title,
    select_codex_transfer_destination,
    set_tmux_window_title,
    settling_session_workspace,
    sessions_enabled,
    spawn_terminal_with_command,
    select_transfer_agent_interactive,
    tmux_has_session,
    transfer_receiver_console_open,
    transfer_receiver_health,
    TRANSFERRED_SOURCE_SESSION_TAG,
    wrap_launch_in_tmux,
    ACC_TRANSFER_SOURCE_TMUX_ENV,
)
from worktree_transfer import HARNESS_TO_KIND, prepare_transfer_plan
from codex_account_instances import (
    INSTANCE_ENV as ACC_CODEX_INSTANCE_ENV,
    CodexInstanceError,
    list_instances,
    require_selectable_codex_instance,
    resolve_instance,
    resolve_selected_instance,
    run_instance_command,
    select_instance,
)
# Prompt-to-label summarization lives entirely in the standalone
# linux_kitty_terminal_description repository; the tracker consumes it through
# the `kitty-terminal-description` CLI (see external_kitty_description). Only the
# status vocabulary and the spoken billing-warning orchestration stay here,
# because deciding *when* and *how* to announce a failure is the tracker's job.
PROMPT_TITLE_OVERRIDE_CONTEXT = ContextVar("prompt_title_override", default="")
STATUS_OK = "ok"
STATUS_RATE_LIMITED = "rate_limited"
STATUS_OUT_OF_CREDITS = "out_of_credits"
CODEX_DEFAULT_MODEL = DEFAULT_MODELS["codex"]
RATE_LIMIT_PROBE_MODEL = CODEX_DEFAULT_MODEL
RATE_LIMIT_PROBE_PROMPT = "Do not think. Say nothing."
RATE_LIMIT_PROBE_ENV = "ACC_RATE_LIMIT_PROBE"
RATE_LIMIT_PROBE_TMUX_PREFIX = "acc-ratelimit-"
RATE_LIMIT_PROBE_DURATION_SECONDS = 60
CODEX_STYLE_KINDS = frozenset({"codex", "qwen", "openrouter", "nvidia", "api"})

DEFAULT_WARNING_VOICE = "af_nova"
WARNING_MESSAGES = {
    STATUS_RATE_LIMITED: "Open router rate limited. Prompt summary skipped.",
    STATUS_OUT_OF_CREDITS: "Open router out of credits. Prompt summary skipped.",
}


def warning_voice() -> str:
    """Return the TTS voice id used for OpenRouter billing-warning sounds."""
    return (os.environ.get("OPENROUTER_WARNING_VOICE") or "").strip() or DEFAULT_WARNING_VOICE


def warning_for_status(status: str) -> "tuple[str, str] | None":
    """Return ``(spoken_text, voice)`` for a billing-failure status, else None.

    Args:
        status: A ``STATUS_*`` code from the kitty summarizer payload.

    Returns:
        A ``(text, voice)`` pair when the status warrants a spoken warning
        (rate limited or out of credits), otherwise ``None``.
    """
    message = WARNING_MESSAGES.get(status)
    if not message:
        return None
    return message, warning_voice()


STATE_DIR = Path(os.environ.get("ACC_TRACKER_STATE_DIR", Path.home() / ".local/state/codex-agent-tracker"))
LOG_DIR = Path(
    os.environ.get(
        "ACC_LOG_DIR",
        Path.home() / "projects" / "linux_agent_command_center" / ".log",
    )
)
STATE_FILE = STATE_DIR / "state.json"
LOCK_FILE = STATE_DIR / "state.lock"
LOG_FILE = LOG_DIR / "events.log"
RUNTIME_RELOAD_STABLE_POLLS = 3
TRUTHY = {"1", "true", "yes", "y", "on", "shutdown", "poweroff"}
DEFAULT_QWEN_PARALLELISM = int(os.environ.get("ACC_QWEN_PARALLELISM", "1"))
PXPIPE_PROXY_URL = "http://127.0.0.1:47821"
PXPIPE_PROXY_HELPER = Path.home() / ".local/bin/acc-pxpipe-proxy"
PXPIPE_PROXY_SERVICE = "pxpipe-proxy.service"
SUPERGOAL_DEFAULT_PROMPT_TOKEN = "__ACC_SUPERGOAL_DEFAULT_PROMPT__"
COMMIT_SKILL_PREFIX = "/skill commit\n"
CLAUDE_CODE_OAUTH_TOKEN_FILE_ENV = "CLAUDE_CODE_OAUTH_TOKEN_FILE"
DEFAULT_CLAUDE_CODE_OAUTH_TOKEN_FILE = (
    Path.home() / ".config" / "claude-code" / "oauth-token"
)
# Claude Code has no `/skill` command and exposes the commit skill under an
# install-dependent plugin namespace (e.g. commit-guidelines:commit), so a slash
# invocation is brittle. The skill permits model-invocation and its description
# triggers on exactly this request, so a natural-language instruction activates
# it deterministically and degrades gracefully if the skill is absent.
CLAUDE_COMMIT_INSTRUCTION = (
    "Invoke the commit-guidelines skill now and commit this repository's changes. "
    "This is an executable task, not a question: do not reply with only an "
    "acknowledgment, a description of the changes, or a request for confirmation. "
    "Inspect every staged and unstaged change, group them into clean logical "
    "commits, then stage and create each commit one at a time until the working "
    "tree has no uncommitted changes left. Start now and run to completion."
)
