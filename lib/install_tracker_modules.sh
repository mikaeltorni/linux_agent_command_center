#!/usr/bin/env bash
# Python modules the installed ACC runtime imports, shared by both install paths.

# Install the tracker's Python modules beside its commands.
# One install process copies them all: a process per file slowed every login.
# Parameters: $1 - directory containing the ACC scripts; $2 - existing destination directory.
# Returns: zero after copying every module, or 1 when a module is missing or the copy fails.
install_tracker_modules() {
  printf 'source=%s destination=%s\n' "$1" "$2" >&2
  local source="$1" destination="$2" name path
  local -a paths=()
  local -A listed=()
  local -a modules=(
    acc_activity_stats acc_cli_windows acc_daily_runtime acc_github_activity acc_help
    acc_logging_utils acc_native acc_model_status_bar acc_project_commands acc_project_registry
    acc_runtime_history acc_session_monitors acc_token_usage
    acc_window_icons
    acc_workspace_placement active_harnesses agent_activity_age
    agent_model_catalog agent_note_tags agent_parameter_catalog agent_phase_resolve
    agent_status_publisher agent_task_estimation antigravity_quota_continue
    agent_workflow_status codex_accounts codex_failover codex_model_definitions
    kitty_background_logo kitty_outline kitty_session_title
    opencode_status openrouter_key
    pane_text programming_prompts rate_limit_timer session_prompt_antigravity
    session_prompt_history session_prompt_image_files session_prompt_images
    session_prompt_opencode session_prompt_text session_skills
    session_worktree sibling_loader scan_pass stale_pane_monitor summary_rename
    tracker_formatting tracker_phrase_automation tracker_project_context
    tracker_research tracker_sessions
    checkout_signature workflow_stage_segments harness_rate_worker worktree_behind worktree_transfer
  )
  # Scripts split into <name>_*.py siblings, which sibling_loader.py reads at runtime.
  local -a split_scripts=(
    tracker_sessions kitty_outline kitty_background_logo acc_afk agent_status_publisher
    programming_prompts session_worktree session_prompt_history
    agent_workflow_status acc_help acc_model_status_bar
    rate_limit_timer acc_cli_windows cat
  )
  for name in "${modules[@]}"; do
    paths+=("$source/$name.py")
    listed["$source/$name.py"]=1
  done
  for name in "${split_scripts[@]}"; do
    for path in "$source/${name}"_*.py; do
      # install refuses the same file twice, and a listed module can match a prefix.
      [ -e "$path" ] && [ -z "${listed[$path]:-}" ] && paths+=("$path")
      listed["$path"]=1
    done
  done
  # Native programs replaced these modules.
  run_as_target rm -f "$destination"/acc_token_usage_*.py "$destination"/opencode_free_{usage,continue}.py \
    "$destination"/session_worktree_{antigravity,decode,evidence,kinds,latest,tools}.py \
    "$destination"/{worktree_activity,acc_window_select,acc_window_grid,acc_unviewed_tasks,pane_ghost_text}.py \
    "$destination"/{agent_phase_resolve_*,agent_workflow_status_timing,vibe_admin_usage}.py \
    "$destination"/{agent_run_start,agent_status_publisher_run_record,agent_work_history,session_prompt_cache}.py \
    "$destination"/{cat_nested_run,cat_opencode_theme,cat_probes,task_category}.py \
    "$destination"/acc_rate_limit_windows*.py "$destination"/codex_account_instances*.py \
    "$destination"/acc_workspace_placement_*.py \
    "$destination"/kitty_background_logo_{cache,png,push,sync}.py \
    "$destination"/kitty_outline_*.py \
    "$destination"/{acc_window_index,summary_inline_x11,workflow_code_summaries,acc_cli_windows_paint}.py \
    "$destination"/acc_cli_windows_{active,details,done_env,finished,identify,publish,resolve,select}.py
  run_as_target install -m 0644 -t "$destination" "${paths[@]}" || return 1
  printf '0\n' >&2
}
