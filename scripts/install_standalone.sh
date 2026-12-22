#!/usr/bin/env bash
# install_standalone.sh — Install Agent Command Center without installation_scripts.
#
# Components:
#   - msg(): Small status logger for setup progress.
#   - run_as_target(): Executes filesystem and user-service operations as the
#     target desktop user.
#   - apt_install(): Installs required runtime packages.
#   - main(): Configures tracker binaries, tmux services, shell helpers, and
#     wrapper scripts by reusing lib/codex_agent_tracker.sh.
#
# Usage:
#   bash scripts/install_standalone.sh        # user-level install; apt steps skipped and reported
#   sudo bash scripts/install_standalone.sh   # full install including apt packages

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG_DIR="$SCRIPT_DIR/configs"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/configs/lmstudio/defaults.sh"
TARGET_USER="${SUDO_USER:-$USER}"
TARGET_UID="$(id -u "$TARGET_USER")"
TARGET_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"
RUNTIME_DIR="/run/user/${TARGET_UID}"
DISPLAY_VAL="${DISPLAY:-:0}"
USER_BUS="unix:path=${RUNTIME_DIR}/bus"
APT_UPDATED=0
# Internal run marker; this is deliberately not an environment override.
ACC_TRACKER_RUNTIME_CONFIGURED_THIS_RUN=0

ACC_TRACKER_TMUX_SESSION="${ACC_TRACKER_TMUX_SESSION:-codex_agents}"
ACC_TRACKER_SERVICE_NAME="${ACC_TRACKER_SERVICE_NAME:-codex-agent-tracker-tmux.service}"
ACC_TRACKER_COMMAND="${ACC_TRACKER_COMMAND:-codex-agent-tracker}"
ACC_TRACKER_STATE_DIR="${ACC_TRACKER_STATE_DIR:-$TARGET_HOME/.local/state/codex-agent-tracker}"
ACC_TMUX_SESSION="${ACC_TMUX_SESSION:-agent_command_center}"
ACC_SERVICE_NAME="${ACC_SERVICE_NAME:-agent-command-center-tmux.service}"
ACC_HARNESS_REFRESH_SERVICE_NAME="${ACC_HARNESS_REFRESH_SERVICE_NAME:-acc-harness-refresh.service}"
ACC_COMMAND="${ACC_COMMAND:-agent-command-center}"
ACC_STATE_DIR="${ACC_STATE_DIR:-$ACC_TRACKER_STATE_DIR}"
ACC_QWEN_PARALLELISM="${ACC_QWEN_PARALLELISM:-1}"
ACC_DIR="${ACC_DIR:-$SCRIPT_DIR}"

# Prefer an explicit override or a prepared neighboring checkout.
# Parameters: $1 - optional directory override; $2 - owner repository name;
# $3 - file identifying the owner checkout for this integration.
# Returns: the chosen directory on stdout and a zero exit status.
acc_install_owner_path() {
  printf 'override=%s owner=%s marker=%s\n' "$1" "$2" "$3" >&2
  local sibling="${SCRIPT_DIR%/*}/$2" result="${1:-$TARGET_HOME/projects/$2}"
  if [[ -z "$1" && -f "$sibling/$3" ]]; then
    result="$sibling"
  fi
  printf '%s\n' "$result"
  return 0
}

CODEX_CLAUDE_SETUP_DIR="$(acc_install_owner_path "${CODEX_CLAUDE_SETUP_DIR:-}" linux_codex_claude_code_setup install.sh)"
CODEX_CLAUDE_SETUP_REPO_URL="${CODEX_CLAUDE_SETUP_REPO_URL:-https://github.com/mikaeltorni/linux_codex_claude_code_setup.git}"
# Optional source checkout used by the explicit `acc pp enable` lifecycle
# command. Programming prompts are not installed during the ACC preflight.
PROGRAMMING_PROMPTS_DIR="$(acc_install_owner_path "${PROGRAMMING_PROMPTS_DIR:-}" programming_prompts scripts/global_instructions.py)"
export PROGRAMMING_PROMPTS_DIR
# Comma-separated skill names enabled after provider setup. The lifecycle is
# dynamic; this is only the configurable baseline, not a catalog of skills.
ACC_PP_DEFAULT_SKILLS="${ACC_PP_DEFAULT_SKILLS:-v2:commits,v2:worktree,v2:workflow,v2:docs,v2:testing,v2:srp,v2:commenting,v2:logging,v2:debug}"
export ACC_PP_DEFAULT_SKILLS
LM_STUDIO_VERSION="${LM_STUDIO_VERSION:-0.4.16-2}"
agent_command_center_apply_target_defaults

# Optional standalone speech owner. The TTS installer only manages hooks and
# preserves ACC wrappers; keep the existing opt-in default for this integration.
TTS_ANNOUNCEMENTS_DIR="${TTS_ANNOUNCEMENTS_DIR:-$TARGET_HOME/projects/linux_codex_claude_code_tts_announcements}"
TTS_ANNOUNCEMENTS_REPO_URL="${TTS_ANNOUNCEMENTS_REPO_URL:-https://github.com/mikaeltorni/linux_codex_claude_code_tts_announcements.git}"
ACC_INSTALL_TTS_ANNOUNCEMENTS="${ACC_INSTALL_TTS_ANNOUNCEMENTS:-0}"

# Linked LM Studio local-agent serving repository. Owns the LM Studio app, the
# model registry, and the serve service; ACC delegates to it like the TTS engine
# rather than bundling its own serving implementation.
ACC_LMSTUDIO_LOCAL_AGENTS_DIR="${ACC_LMSTUDIO_LOCAL_AGENTS_DIR:-$TARGET_HOME/projects/linux_lmstudio_local_agents}"
ACC_LMSTUDIO_LOCAL_AGENTS_REPO_URL="${ACC_LMSTUDIO_LOCAL_AGENTS_REPO_URL:-https://github.com/mikaeltorni/linux_lmstudio_local_agents.git}"
ACC_INSTALL_LMSTUDIO="${ACC_INSTALL_LMSTUDIO:-0}"

# Linked Kitty prompt-title repository. Owns OpenRouter-summarized terminal
# titles; ACC's optional kitty_titles component clones it on demand and transfers
# OPENROUTER_API_KEY into its private env file. Clone target and URL default to
# the conventional sibling location so a clean home reproduces the feature.
LINUX_KITTY_TERMINAL_DESCRIPTION_DIR="${LINUX_KITTY_TERMINAL_DESCRIPTION_DIR:-$TARGET_HOME/projects/linux_kitty_terminal_description}"
KITTY_TERMINAL_DESCRIPTION_REPO_URL="${KITTY_TERMINAL_DESCRIPTION_REPO_URL:-https://github.com/mikaeltorni/linux_kitty_terminal_description.git}"

# The separate GNOME Shell extension owns the teal focus indicator for every
# application window. ACC keeps agent state and its colored Kitty outlines.
WINDOW_SELECTION_INDICATOR_DIR="$(acc_install_owner_path "${WINDOW_SELECTION_INDICATOR_DIR:-}" linux_window_selection_indicator install.sh)"
WINDOW_SELECTION_INDICATOR_REPO_URL="${WINDOW_SELECTION_INDICATOR_REPO_URL:-https://github.com/mikaeltorni/linux_window_selection_indicator.git}"

# ACC_REPO_URL_ALLOWLIST - the only accepted clone-source URL prefix (fail
# closed). Only HTTPS URLs under the owner's GitHub account are trusted;
# anything else (other hosts, ssh://, git@, local paths) is rejected before any
# git command runs. Plain constant: env overrides can never weaken it.
declare -ar ACC_REPO_URL_ALLOWLIST=("https://github.com/mikaeltorni/")

# acc_repo_url_allowed - Check a Git URL against ACC_REPO_URL_ALLOWLIST (fail closed).
# Parameters: $1 - URL to check. Returns: 0 when allowlisted; 1 otherwise.
acc_repo_url_allowed() {
  local url="$1" prefix
  for prefix in "${ACC_REPO_URL_ALLOWLIST[@]}"; do
    [[ -n "$prefix" && "$url" == "$prefix"* ]] && return 0
  done
  return 1
}

# acc_ensure_linked_repository - Allowlist-gated clone/update of a linked repo.
# Fails closed on non-allowlisted URLs even when the resolved framework helpers
# predate the ISC_REPO_URL_ALLOWLIST guard, then delegates to
# ensure_linked_repository, which clones --single-branch, records and verifies
# the cloned commit via git rev-parse HEAD, and never pulls an existing checkout
# without INSTALLER_UPDATE_REPOS=1 (before/after SHAs logged).
# Parameters: $1 - label; $2 - checkout dir; $3 - clone URL.
# Returns: 0 when the checkout is available; 1 when refused or unavailable.
acc_ensure_linked_repository() {
  local label="$1" repo_dir="$2" repo_url="$3"
  if ! acc_repo_url_allowed "$repo_url"; then
    log "warn" "refusing non-allowlisted ${label} repository URL: ${repo_url}"
    msg "WARN: ${label} repository URL is not allowlisted: ${repo_url} (allowed: https://github.com/mikaeltorni/)"
    return 1
  fi
  ensure_linked_repository "$label" "$repo_dir" "$repo_url"
}

# Reuse the installed Codex collector only when both queries are available.
# Parameters: $1 - installed collector path.
# Returns: zero if the executable provides both Python entrypoints.
acc_counter_ready() {
  printf 'installed=%s\n' "$1" >&2
  local status=1
  if [[ -x "$1" ]] && grep -q '^def commit_activity(' "$1" && grep -q '^def read_rollout(' "$1"; then
    status=0
  fi
  printf '%s\n' "$status" >&2
  return "$status"
}

# Install or upgrade only the shared activity collector.
# Parameters: none; uses the target home and an optional checkout override.
# Returns: zero when the collector is installed, otherwise failure.
install_codex_token_counter_dependency() {
  printf 'parameters=none\n' >&2
  local installed="$TARGET_HOME/.local/bin/linux_codex_token_counter.py" checkout status=0
  if ! acc_counter_ready "$installed"; then
    checkout="$(acc_install_owner_path "${CODEX_TOKEN_COUNTER_DIR:-}" linux_codex_token_counter_dep install.sh)"
    if { [[ -f "$checkout/install.sh" ]] || acc_ensure_linked_repository \
      "Codex token counter" "$checkout" "https://github.com/mikaeltorni/linux_codex_token_counter_dep.git"; } &&
      bash "$checkout/install.sh" --select token_counter && acc_counter_ready "$installed"; then
      status=0
    else
      msg "ERROR: Codex token counter dependency could not be installed"
      status=1
    fi
  fi
  printf '%s\n' "$status" >&2
  return "$status"
}

# Refresh installed tracker runtime modules before delegated installers run.
# Codex/Claude plugin setup can invoke existing notify hooks, which call the
# installed tracker. Updating these files first makes reinstalls safe even when
# the previous tracker import graph is stale.
#
# This also installs the `agent-command-center` dispatcher itself: every
# provider wrapper (codex/qwen/grok/openrouter/nvidia) and the session service
# exec `~/.local/bin/agent-command-center`, so it is core, not part of the
# optional `agent_tracker` component. Installing it here keeps any selection
# that omits agent_tracker from shipping wrappers that point at a missing file.
# Parameters: none. Returns: successful installation status.
preinstall_agent_command_center_runtime() {
  printf 'parameters=none\n'
  install_codex_token_counter_dependency || return 1
  local bin_dir="$TARGET_HOME/.local/bin"
  run_as_target mkdir -p "$bin_dir"
  source "$SCRIPT_DIR/lib/install_portable_sessions.sh"
  install_portable_sessions "$SCRIPT_DIR/scripts" || return 1
  local vibe_profile="$TARGET_HOME/.local/share/agent-command-center/vibe-chrome"
  run_as_target install -d -m 0700 "$vibe_profile"
  printf '%s\n' "For Vibe token totals, run acc vibe-login and sign in to Mistral in the dedicated Chrome window."
  # The running monitor can re-exec the tracker as soon as its file changes.
  install_acc_entrypoint "$SCRIPT_DIR/scripts/antigravity_images.py" "$bin_dir/antigravity_images.py" 0644 || return 1
  install_acc_entrypoint "$SCRIPT_DIR/scripts/agent-command-center" "$bin_dir/agent-command-center" || return 1
  install_acc_entrypoint "$SCRIPT_DIR/scripts/codex-agent-tracker" "$bin_dir/$ACC_TRACKER_COMMAND" || return 1
  run_as_target install -D -m 0755 "$SCRIPT_DIR/scripts/claude-auth-token" "$bin_dir/claude-auth-token"
  run_as_target install -D -m 0755 "$ISC_COMPONENT_LIB_DIR/tmux_background_output.py" "$bin_dir/tmux-background-output"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/programming_prompts.py" "$bin_dir/programming_prompts.py"
  # The setup dependency may supply the content checkout later on a clean host.
  if [[ -f "$PROGRAMMING_PROMPTS_DIR/scripts/global_instructions.py" ]]; then
    install_global_instruction_tool
  fi
  run_as_target rm -f "$bin_dir/agent_command_center_activation.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/agent_model_catalog.py" "$bin_dir/agent_model_catalog.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/agent_parameter_catalog.py" "$bin_dir/agent_parameter_catalog.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/codex_model_definitions.py" "$bin_dir/codex_model_definitions.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_help.py" "$bin_dir/acc_help.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/active_harnesses.py" "$bin_dir/active_harnesses.py"
  run_as_target install -D -m 0755 "$SCRIPT_DIR/scripts/acc_help_overlay.py" "$bin_dir/acc-help-overlay"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_logging_utils.py" "$bin_dir/acc_logging_utils.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/sibling_loader.py" "$bin_dir/sibling_loader.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_window_icons.py" "$bin_dir/acc_window_icons.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/tracker_project_context.py" "$bin_dir/tracker_project_context.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/openrouter_key.py" "$bin_dir/openrouter_key.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/tracker_formatting.py" "$bin_dir/tracker_formatting.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/tracker_research.py" "$bin_dir/tracker_research.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/session_worktree.py" "$bin_dir/session_worktree.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/tracker_sessions.py" "$bin_dir/tracker_sessions.py"
  run_as_target install -D -m 0755 "$SCRIPT_DIR/scripts/antigravity_status.py" "$bin_dir/antigravity_status.py"
  run_as_target install -D -m 0755 "$SCRIPT_DIR/scripts/vibe_session_hook.py" "$bin_dir/acc-vibe-hook"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc-opencode-lifecycle.js" "$TARGET_HOME/.config/opencode/plugins/acc-opencode-lifecycle.js"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/session_prompt_history.py" "$bin_dir/session_prompt_history.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/session_prompt_images.py" "$bin_dir/session_prompt_images.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/session_prompt_image_files.py" "$bin_dir/session_prompt_image_files.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/session_prompt_antigravity.py" "$bin_dir/session_prompt_antigravity.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/session_prompt_media.py" "$bin_dir/session_prompt_media.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/session_prompt_opencode.py" "$bin_dir/session_prompt_opencode.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/session_prompt_text.py" "$bin_dir/session_prompt_text.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/session_skills.py" "$bin_dir/session_skills.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/kitty_session_title.py" "$bin_dir/kitty_session_title.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/summary_rename.py" "$bin_dir/summary_rename.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/summary_inline_x11.py" "$bin_dir/summary_inline_x11.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/tracker_phrase_automation.py" "$bin_dir/tracker_phrase_automation.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/stale_pane_monitor.py" "$bin_dir/stale_pane_monitor.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/agent_phase_resolve.py" "$bin_dir/agent_phase_resolve.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/agent_run_start.py" "$bin_dir/agent_run_start.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/agent_work_history.py" "$bin_dir/agent_work_history.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/agent_task_estimation.py" "$bin_dir/agent_task_estimation.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/agent_workflow_status.py" "$bin_dir/agent_workflow_status.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/workflow_stage_segments.py" "$bin_dir/workflow_stage_segments.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/opencode_status.py" "$bin_dir/opencode_status.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/opencode_free_usage.py" "$bin_dir/opencode_free_usage.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/opencode_free_continue.py" "$bin_dir/opencode_free_continue.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/agent_status_publisher.py" "$bin_dir/agent_status_publisher.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_model_status_bar.py" "$bin_dir/acc_model_status_bar.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_token_usage.py" "$bin_dir/acc_token_usage.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/vibe_admin_usage.py" "$bin_dir/vibe_admin_usage.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_activity_stats.py" "$bin_dir/acc_activity_stats.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_github_activity.py" "$bin_dir/acc_github_activity.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_daily_runtime.py" "$bin_dir/acc_daily_runtime.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_runtime_history.py" "$bin_dir/acc_runtime_history.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_workspace_placement.py" "$bin_dir/acc_workspace_placement.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_project_commands.py" "$bin_dir/acc_project_commands.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_project_registry.py" "$bin_dir/acc_project_registry.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_session_monitors.py" "$bin_dir/acc_session_monitors.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_window_index.py" "$bin_dir/acc_window_index.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/codex_account_instances.py" "$bin_dir/codex_account_instances.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/codex_failover.py" "$bin_dir/codex_failover.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/rate_limit_timer.py" "$bin_dir/rate_limit_timer.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_rate_limit_windows.py" "$bin_dir/acc_rate_limit_windows.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/agent_activity_age.py" "$bin_dir/agent_activity_age.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/agent_note_tags.py" "$bin_dir/agent_note_tags.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/worktree_activity.py" "$bin_dir/worktree_activity.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/worktree_behind.py" "$bin_dir/worktree_behind.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/kitty_outline.py" "$bin_dir/kitty_outline.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/kitty_background_logo.py" "$bin_dir/kitty_background_logo.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/kitty_outline_helper.py" "$bin_dir/kitty_outline_helper.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_cli_windows.py" "$bin_dir/acc_cli_windows.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/worktree_transfer.py" "$bin_dir/worktree_transfer.py"
  # Install the focused sibling modules that the script facades above exec at
  # runtime (each facade loads its <name>_* helpers from its own directory).
  # One install process copies them all: a process per file slowed every login.
  local _acc_sibling
  local -a _acc_siblings=()
  for _acc_sibling in "$SCRIPT_DIR/scripts"/tracker_sessions_*.py "$SCRIPT_DIR/scripts"/kitty_outline_*.py \
      "$SCRIPT_DIR/scripts"/kitty_background_logo_*.py \
      "$SCRIPT_DIR/scripts"/acc_afk_*.py "$SCRIPT_DIR/scripts"/agent_status_publisher_*.py \
      "$SCRIPT_DIR/scripts"/programming_prompts_*.py "$SCRIPT_DIR/scripts"/session_worktree_*.py \
      "$SCRIPT_DIR/scripts"/codex_account_instances_*.py "$SCRIPT_DIR/scripts"/session_prompt_history_*.py \
      "$SCRIPT_DIR/scripts"/agent_workflow_status_*.py "$SCRIPT_DIR/scripts"/acc_help_*.py \
      "$SCRIPT_DIR/scripts"/acc_model_status_bar_*.py "$SCRIPT_DIR/scripts"/acc_workspace_placement_*.py \
      "$SCRIPT_DIR/scripts"/acc_token_usage_*.py "$SCRIPT_DIR/scripts"/rate_limit_timer_*.py \
      "$SCRIPT_DIR/scripts"/acc_cli_windows_*.py "$SCRIPT_DIR/scripts"/agent_phase_resolve_*.py \
      "$SCRIPT_DIR/scripts"/acc_rate_limit_windows_*.py "$SCRIPT_DIR/scripts"/cat_*.py; do
    [ -e "$_acc_sibling" ] && _acc_siblings+=("$_acc_sibling")
  done
  run_as_target install -m 0644 -t "$bin_dir" "${_acc_siblings[@]}" || return 1
  run_as_target env HOME="$TARGET_HOME" python3 "$bin_dir/acc_window_icons.py" --install-all
  local bg_logo_icon_dir="$TARGET_HOME/.local/share/acc-afk-icons"
  run_as_target mkdir -p "$bg_logo_icon_dir" || return 1
  run_as_target cp "$SCRIPT_DIR/assets/afk-icons"/*.{png,svg} "$bg_logo_icon_dir/" || return 1
  printf '0\n'
}

# Rebuild generated tracker files when the tracker was already installed but
# the component selector left it untouched. The unconditional preinstall above
# refreshes imported Python modules on every install, while the shared component
# runtime deliberately defaults already-installed components to "leave as-is".
# Without this reconciliation, an ordinary reinstall can pair new modules with
# an old tmux runner, service unit, shell front-ends, and environment file.
#
# Run this after component selection: a requested tracker uninstall has then
# removed its markers and stays removed, while a tracker configured by the
# component itself records the current generation and avoids duplicate work.
refresh_installed_agent_tracker_runtime() {
  if [[ "$ACC_TRACKER_RUNTIME_CONFIGURED_THIS_RUN" == "1" ]]; then
    return 0
  fi

  local config_dir="$TARGET_HOME/.config/codex-agent-tracker"
  local systemd_dir="$TARGET_HOME/.config/systemd/user"
  if [[ ! -f "$config_dir/env" \
        && ! -f "$systemd_dir/$ACC_TRACKER_SERVICE_NAME" \
        && ! -f "$systemd_dir/$ACC_SERVICE_NAME" ]]; then
    return 0
  fi

  msg "Refreshing installed Agent Command Center generated runtime"
  configure_codex_agent_tracker
}

# Regenerate installed provider launchers after component selection.
#
# The shared component runtime deliberately leaves already-installed components
# untouched on a normal reinstall. That is correct for optional stateful
# components, but generated shell launchers are build artifacts: leaving them
# untouched pairs new dispatcher code with old wrapper behavior. Refresh only
# launchers that still exist after selection, so an explicit uninstall is never
# resurrected.
#
# A corrupt launcher is refreshed too. The detect_* helpers identify a wrapper by
# its tracker marker, so a launcher left truncated by an interrupted write fails
# that test and would otherwise be skipped by every future refresh - permanently
# disabling the repair for the one file that needs it, while still shadowing the
# real CLI on PATH.
# Parameters: none.
# Returns: 0 after regenerating installed launchers.
refresh_installed_agent_wrappers() {
  printf 'parameters=none\n'
  local refreshed=0
  if detect_codex_wrapper ||
      detect_broken_generated_launcher "$TARGET_HOME/.local/bin/codex"; then
    install_tracking_codex_wrapper
    refreshed=1
  fi
  if detect_grok_wrapper ||
      detect_broken_generated_launcher "$TARGET_HOME/.local/bin/grok"; then
    install_tracking_grok_wrapper
    refreshed=1
  fi
  if [[ -x "$TARGET_HOME/.local/bin/${QWEN_CODEX_LAUNCHER_COMMAND:-qwen-local}" ]]; then
    setup_qwen_notify_hook
    refreshed=1
  fi
  if [[ -x "$TARGET_HOME/.local/bin/${OPENROUTER_CODEX_LAUNCHER_COMMAND:-openrouter}" ]]; then
    setup_openrouter_notify_hook
    refreshed=1
  fi
  if [[ -x "$TARGET_HOME/.local/bin/${NVIDIA_CODEX_LAUNCHER_COMMAND:-nvidia}" ]]; then
    # Login only regenerates ACC's configuration and launchers. Native runtime
    # updates may compile the local Codex fork and belong to explicit installs.
    if [[ "${ACC_HARNESS_REFRESH_ONLY:-0}" == "1" ]]; then
      refresh_nvidia_notify_hook
    else
      setup_nvidia_notify_hook
    fi
    refreshed=1
  fi
  if (( refreshed == 1 )); then
    msg "Refreshed installed Agent Command Center provider wrappers"
  fi
  if [[ -x "$TARGET_HOME/.local/bin/tts-reconcile" ]]; then
    run_as_target "$TARGET_HOME/.local/bin/tts-reconcile" || \
      msg "WARN: TTS hooks could not be refreshed; run tts-reconcile to retry"
  fi
  printf '0\n'
  return 0
}

# Refresh the generated ACC runtime at login/reboot without re-running the
# provider-owning installers. Generated front-ends and provider launchers are
# build artifacts: they must be rebuilt from this checkout whenever the
# machine starts, otherwise a source update (especially an oa model/template
# change) can leave ~/.local/bin running an older copy indefinitely.
# Parameters: none.
# Returns: 0 after refreshing installed harness files without native builds.
refresh_harnesses_from_source() {
  printf 'parameters=none\n'
  msg "Refreshing Agent Command Center harnesses from $SCRIPT_DIR"

  # The refresh service runs before the monitor service is started. Avoid
  # trying to start that service from inside the refresh transaction; systemd
  # will start it after this oneshot completes.
  export ACC_SKIP_SERVICE_START=1
  export ACC_HARNESS_REFRESH_ONLY=1
  preinstall_agent_command_center_runtime
  refresh_installed_agent_wrappers
  refresh_installed_agent_tracker_runtime
  refresh_installed_afk_indicator

  # Session browsing is a generated helper too. Refresh it only when the
  # feature is already installed, so boot never resurrects an opted-out
  # component.
  if declare -F detect_agent_sessions >/dev/null 2>&1 \
      && detect_agent_sessions; then
    configure_agent_sessions
  fi
  flush_systemd_reload
  unset ACC_SKIP_SERVICE_START ACC_HARNESS_REFRESH_ONLY
  printf '0\n'
  return 0
}

# Install the standalone Codex/Claude/Cline/Grok setup dependency before ACC.
install_codex_claude_setup_dependency() {
  acc_ensure_linked_repository \
    "standalone Codex/Claude/Cline/Grok setup" \
    "$CODEX_CLAUDE_SETUP_DIR" \
    "$CODEX_CLAUDE_SETUP_REPO_URL" || return 1
  if [[ ! -f "$CODEX_CLAUDE_SETUP_DIR/install.sh" ]]; then
    log "error" "Standalone Codex/Claude installer missing: $CODEX_CLAUDE_SETUP_DIR/install.sh"
    return 1
  fi
  msg "Installing standalone Codex/Claude/Cline/Grok setup dependency"
  local selected=""
  selected="$(bash "$CODEX_CLAUDE_SETUP_DIR/install.sh" --list-components \
    | awk -F '\t' '$3 == "on" && $4 != "Models" && $1 != "qwen3_8_27b_model" && $1 != "custom_coding_model" && $1 != "skill-general-programming-guidelines" { ids = ids (ids ? "," : "") $1 } END { print ids }')"
  if [[ -z "$selected" ]]; then
    log "error" "Codex/Claude/Cline setup exposed no non-model default components"
    return 1
  fi
  # Inherit privilege (plain bash) instead of run_as_target. That installer
  # resolves its target user/home from SUDO_USER; run_as_target's `sudo -u`
  # resets SUDO_USER to root inside, so it would resolve root and install into
  # /root (and re-prompt for sudo). Under the master's single sudo, plain bash
  # keeps SUDO_USER=<desktop user> and it installs into the right home; it drops
  # to that user internally where needed.
  # ACC deliberately excludes the setup repository's Models section: model
  # selection belongs to that repository's own menu and must not be silently
  # re-enabled by this required runtime preflight. The explicit ids preserve
  # that boundary with an older framework that emits only three list columns.
  bash "$CODEX_CLAUDE_SETUP_DIR/install.sh" --select "$selected"
}

# Reuse the enabled focus outline or install it through its owning repository.
# Parameters: none; uses WINDOW_SELECTION_INDICATOR_DIR and its repository URL.
# Returns: zero when the focus outline is installed, or a dependency failure.
install_window_selection_indicator_dependency() {
  printf 'parameters=none\n' >&2
  local status=0
  if ! acc_ensure_linked_repository \
    "window selection indicator" \
    "$WINDOW_SELECTION_INDICATOR_DIR" \
    "$WINDOW_SELECTION_INDICATOR_REPO_URL"; then
    printf '1\n' >&2
    return 1
  fi
  if [[ ! -f "$WINDOW_SELECTION_INDICATOR_DIR/install.sh" ]]; then
    log "error" "Window selection installer missing: $WINDOW_SELECTION_INDICATOR_DIR/install.sh"
    printf '1\n' >&2
    return 1
  fi
  if ! bash "$WINDOW_SELECTION_INDICATOR_DIR/install.sh" --detect |
      awk -F '\t' '$1 == "outline" && $2 == "installed" { found = 1 } END { exit !found }'; then
    msg "Installing window selection indicator dependency"
    bash "$WINDOW_SELECTION_INDICATOR_DIR/install.sh" --select outline || status=$?
  fi
  printf '%s\n' "$status" >&2
  return "$status"
}

# Load the shared installer framework + shared install-time helpers (msg,
# need_cmd, is_root, run_as_target, and the sudo-skip reporting) before defining
# the repo-specific helpers below (apt_install/toml_string_array), so those
# override the shared defaults. No vendored copy: resolve a sibling checkout or
# clone on demand.
# Generated by the shared framework owner; works without sibling downloads.
source "$SCRIPT_DIR/.installer-support/bootstrap.sh"
isc_load_helpers

# Render a bash array (passed by name) as a TOML/JSON array string, e.g.
# CODEX_STATUS_LINE=(a b) -> ["a","b"]. Empty/unset arrays render as [].
toml_string_array() {
  local -n _arr="$1" 2>/dev/null || { printf '[]'; return 0; }
  local out="" item
  for item in "${_arr[@]:-}"; do
    [ -z "$item" ] && continue
    item="${item//\\/\\\\}"
    item="${item//\"/\\\"}"
    if [ -z "$out" ]; then
      out="\"$item\""
    else
      out="$out,\"$item\""
    fi
  done
  printf '[%s]' "$out"
}

# run_as_target is provided by the framework's installer_helpers.sh (loaded
# above). Only the repo-specific apt_install (APT_UPDATED batching) is kept here.

# Install required apt packages (skipped with a notice when not root).
apt_install() {
  local missing=() pkg
  for pkg in "$@"; do
    dpkg -s "$pkg" >/dev/null 2>&1 || missing+=("$pkg")
  done
  [ "${#missing[@]}" -eq 0 ] && return 0
  if ! is_root; then
    note_sudo_required "apt install ${missing[*]}"
    return 0
  fi
  if [ "$APT_UPDATED" -eq 0 ]; then
    apt-get update
    APT_UPDATED=1
  fi
  DEBIAN_FRONTEND=noninteractive apt-get install -y "${missing[@]}"
}

# Enable and start a target user service.
enable_systemd_service() {
  local service_name="$1"
  run_as_target systemctl --user daemon-reload || true
  run_as_target systemctl --user enable "$service_name" || true
  run_as_target systemctl --user start "$service_name" || true
}

# Remove retired numbered local wrappers.
retire_numbered_codex_local_wrappers() {
  msg "Removing retired numbered Codex and Local wrapper scripts"
  local index
  for index in {1..10}; do
    run_as_target rm -f "$TARGET_HOME/.local/bin/codex${index}" "$TARGET_HOME/.local/bin/qwen${index}"
  done
}

# Optionally install TTS announcement hooks from the dedicated linked repo.
install_tts_announcements() {
  # Delegate hook configuration to the standalone TTS owner.
  # Parameters: none.
  # Returns: zero when disabled or after successful installation; failure otherwise.
  printf 'parameters=none\n' >&2
  if [ "$ACC_INSTALL_TTS_ANNOUNCEMENTS" != "1" ]; then
    msg "Skipping optional linked TTS announcements installer (set ACC_INSTALL_TTS_ANNOUNCEMENTS=1 to run it)"
    printf '0\n' >&2
    return 0
  fi

  acc_ensure_linked_repository \
    "TTS announcements" \
    "$TTS_ANNOUNCEMENTS_DIR" \
    "$TTS_ANNOUNCEMENTS_REPO_URL" || {
      msg "TTS announcements repository unavailable"
      printf '1\n' >&2
      return 1
    }

  if [ -f "$TTS_ANNOUNCEMENTS_DIR/install.sh" ]; then
    msg "Preparing TTS speech runtime and announcement hooks..."
    # The speech owner prepares models/dependencies and reuses saved voices;
    # ACC retains its tracker, title, summary and lifecycle ownership.
    local status=0
    run_as_target bash "$TTS_ANNOUNCEMENTS_DIR/install.sh" --prepare-speech || status=$?
    if (( status != 0 )); then printf '%s\n' "$status" >&2; return "$status"; fi
  else
    msg "TTS announcements installer not found at '$TTS_ANNOUNCEMENTS_DIR/install.sh'"
    printf '1\n' >&2
    return 1
  fi
  printf '0\n' >&2
}

# run_lmstudio_local_agents_installer - run the linked LM Studio owner repo with
# explicit component args. The owner repo supports additive model requests via
# LMLA_ADD_MODELS, so ACC can select its default models without overwriting
# custom models added in that repo's interactive selector.
run_lmstudio_local_agents_installer() {
  acc_ensure_linked_repository \
    "LM Studio local-agents" \
    "$ACC_LMSTUDIO_LOCAL_AGENTS_DIR" \
    "$ACC_LMSTUDIO_LOCAL_AGENTS_REPO_URL" || {
      msg "LM Studio local-agents repository unavailable; skipping linked installer"
      return 0
    }

  if [ -f "$ACC_LMSTUDIO_LOCAL_AGENTS_DIR/install.sh" ]; then
    msg "Installing LM Studio local agents..."
    # Run it inheriting ACC's privilege rather than via run_as_target (as the
    # user): this installer needs root for apt (curl/unzip/wget) and self-resolves
    # the target user from SUDO_USER, dropping to the user internally for its
    # per-user serve service. Under the master's single sudo it then completes
    # without deferring its apt step and asking the operator to sudo this repo
    # separately. In sudo-free mode it runs as the user and defers apt as usual.
    bash "$ACC_LMSTUDIO_LOCAL_AGENTS_DIR/install.sh" "$@" || true
  else
    msg "LM Studio local-agents installer not found at '$ACC_LMSTUDIO_LOCAL_AGENTS_DIR/install.sh'; skipping"
  fi
}

# Optionally install the linked LM Studio local-agent serving repository, which
# owns the LM Studio app, the model registry, and the serve service. Cloned on
# demand and skipped gracefully when its installer is unavailable.
install_lmstudio_local_agents() {
  if [ "$ACC_INSTALL_LMSTUDIO" != "1" ]; then
    msg "Skipping optional linked LM Studio local-agents installer (set ACC_INSTALL_LMSTUDIO=1 to run it)"
    return 0
  fi
  # --default keeps it non-interactive (component_main would otherwise open its
  # TTY submenu and hang the run); the owner repo's model component is default
  # off, so this installs only core app/service defaults.
  run_lmstudio_local_agents_installer --default
}

# Source the installer libraries that define the component functions. These were
# previously sourced inside main(); they are pulled up so component_main can
# resolve each component's install function for --select and --default runs.
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/user_units.sh"
source "$SCRIPT_DIR/lib/repo_paths.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/codex_main_runtime.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/status_bar_coordination.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/qwen_codex.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/openrouter_codex.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/nvidia_codex.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/generated_launcher.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/codex_wrapper.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/grok_wrapper.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/pxpipe_proxy.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/acc_hotkeys.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/codex_agent_tracker.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/agent_sessions.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/kitty_command_help.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/rate_limit_startup.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/afk_indicator.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/git_identity.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/graphify.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/lifecycle.sh"

# Component selection runtime and this repository's component manifest. The
# framework was already resolved above (for isc_load_helpers); activate the
# component runtime from the same checkout.
isc_activate_components
# shellcheck source=/dev/null
source "$SCRIPT_DIR/installer/components.sh"

# Apply a validated installation plan and refresh installed ACC entrypoints.
# Parameters: none; uses the shared framework's prepared component plan.
# Returns: zero on success or a component application or AFK refresh failure status.
main() {
  printf 'parameters=none\n' >&2
  local component_rc=0 afk_rc=0
  # Resolve the shared menu before installing packages, dependencies, or files.
  isc_plan_install || { component_rc=$?; printf '%s\n' "$component_rc" >&2; return "$component_rc"; }
  if [[ "$ISC_PLAN_ACTION" == install ]]; then
    msg "Installing Agent Command Center for $TARGET_USER"
    # Keep the dispatcher available for wrappers even with the tracker off.
    # Its desktop menus use GTK bindings for the system Python.
    apt_install python3 python3-gi gir1.2-gtk-3.0 librsvg2-common gpg util-linux
    if ! command -v google-chrome >/dev/null && ! command -v google-chrome-stable >/dev/null &&
       ! command -v chromium >/dev/null && ! command -v chromium-browser >/dev/null; then
      apt_install chromium-browser
    fi
    install_window_selection_indicator_dependency
    preinstall_agent_command_center_runtime
    # Preserve the environment opt-in for delegated noninteractive TTS setup.
    install_tts_announcements
  fi

  _isc_apply_plan "$ISC_ARGUMENT_ORIGIN" || component_rc=$?
  if [[ "$ISC_PLAN_ACTION" != install ]]; then
    printf '%s\n' "$component_rc" >&2
    return "$component_rc"
  fi

  refresh_installed_agent_wrappers
  refresh_installed_agent_tracker_runtime
  refresh_installed_afk_indicator || afk_rc=$?
  if (( component_rc != 0 )); then
    printf '%s\n' "$component_rc" >&2
    return "$component_rc"
  fi
  if (( afk_rc != 0 )); then
    printf '%s\n' "$afk_rc" >&2
    return "$afk_rc"
  fi
  msg "Agent Command Center installed. Restart shells or source ~/.config/codex-agent-tracker/env."
  printf '0\n' >&2
  return 0
}

# ACC's maintenance entrypoints use their own actions. For all shared installer
# modes, parse and validate once and handle queries/removal before the install.
case "${1:-}" in
  --instructions-only)
    # Deploy instruction/runtime files without rebuilding native provider CLIs.
    preinstall_agent_command_center_runtime
    install_global_instruction_tool
    acc_configure_programming_prompts
    run_as_target env DBUS_SESSION_BUS_ADDRESS="$USER_BUS" XDG_RUNTIME_DIR="$RUNTIME_DIR" \
      systemctl --user restart "$ACC_SERVICE_NAME"
    msg "Global instructions applied; start a fresh agent session to load them."
    exit 0
    ;;
  --refresh-harnesses)
    refresh_harnesses_from_source
    exit 0
    ;;
esac

isc_route_readonly_args "$@" || :
main
