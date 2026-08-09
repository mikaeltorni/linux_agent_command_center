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

CODEX_AGENT_TRACKER_TMUX_SESSION="${CODEX_AGENT_TRACKER_TMUX_SESSION:-codex_agents}"
CODEX_AGENT_TRACKER_SERVICE_NAME="${CODEX_AGENT_TRACKER_SERVICE_NAME:-codex-agent-tracker-tmux.service}"
CODEX_AGENT_TRACKER_COMMAND="${CODEX_AGENT_TRACKER_COMMAND:-codex-agent-tracker}"
CODEX_AGENT_TRACKER_STATE_DIR="${CODEX_AGENT_TRACKER_STATE_DIR:-$TARGET_HOME/.local/state/codex-agent-tracker}"
AGENT_COMMAND_CENTER_TMUX_SESSION="${AGENT_COMMAND_CENTER_TMUX_SESSION:-agent_command_center}"
AGENT_COMMAND_CENTER_SERVICE_NAME="${AGENT_COMMAND_CENTER_SERVICE_NAME:-agent-command-center-tmux.service}"
AGENT_COMMAND_CENTER_COMMAND="${AGENT_COMMAND_CENTER_COMMAND:-agent-command-center}"
AGENT_COMMAND_CENTER_STATE_DIR="${AGENT_COMMAND_CENTER_STATE_DIR:-$CODEX_AGENT_TRACKER_STATE_DIR}"
AGENT_COMMAND_CENTER_QWEN_PARALLELISM="${AGENT_COMMAND_CENTER_QWEN_PARALLELISM:-1}"
AGENT_COMMAND_CENTER_DIR="${AGENT_COMMAND_CENTER_DIR:-$SCRIPT_DIR}"
CODEX_CLAUDE_SETUP_DIR="${CODEX_CLAUDE_SETUP_DIR:-$TARGET_HOME/projects/linux_codex_claude_code_setup}"
CODEX_CLAUDE_SETUP_REPO_URL="${CODEX_CLAUDE_SETUP_REPO_URL:-https://github.com/mikaeltorni/linux_codex_claude_code_setup.git}"
CLAUDE_CODE_STATUS_BAR_DIR="${CLAUDE_CODE_STATUS_BAR_DIR:-$TARGET_HOME/projects/claude_code_status_bar}"
# Optional legacy programming.md lookup. Plugin installation is owned by the
# standalone Codex/Claude/Cline setup dependency above.
PROGRAMMING_PROMPTS_DIR="${PROGRAMMING_PROMPTS_DIR:-$TARGET_HOME/projects/programming_prompts}"
export PROGRAMMING_PROMPTS_DIR
AGENT_COMMAND_CENTER_PROGRAMMING_MD="${AGENT_COMMAND_CENTER_PROGRAMMING_MD:-$SCRIPT_DIR/AGENTS.md}"
LM_STUDIO_VERSION="${LM_STUDIO_VERSION:-0.4.16-2}"
agent_command_center_apply_target_defaults

# Optional linked TTS announcements repository. Disabled by default because ACC
# owns its generated codex/qwen wrappers; linked installers must be explicitly
# opted in so they cannot replace those wrappers unexpectedly.
TTS_ANNOUNCEMENTS_DIR="${TTS_ANNOUNCEMENTS_DIR:-$TARGET_HOME/projects/linux_codex_claude_code_tts_announcements}"
TTS_ANNOUNCEMENTS_REPO_URL="${TTS_ANNOUNCEMENTS_REPO_URL:-https://github.com/mikaeltorni/linux_codex_claude_code_tts_announcements.git}"
AGENT_COMMAND_CENTER_INSTALL_TTS_ANNOUNCEMENTS="${AGENT_COMMAND_CENTER_INSTALL_TTS_ANNOUNCEMENTS:-0}"

# Linked LM Studio local-agent serving repository. Owns the LM Studio app, the
# model registry, and the serve service; ACC delegates to it like the TTS engine
# rather than bundling its own serving implementation.
LMSTUDIO_LOCAL_AGENTS_DIR="${LMSTUDIO_LOCAL_AGENTS_DIR:-$TARGET_HOME/projects/linux_lmstudio_local_agents}"
LMSTUDIO_LOCAL_AGENTS_REPO_URL="${LMSTUDIO_LOCAL_AGENTS_REPO_URL:-https://github.com/mikaeltorni/linux_lmstudio_local_agents.git}"
AGENT_COMMAND_CENTER_INSTALL_LMSTUDIO="${AGENT_COMMAND_CENTER_INSTALL_LMSTUDIO:-0}"

# Linked Kitty prompt-title repository. Owns OpenRouter-summarized terminal
# titles; ACC's optional kitty_titles component clones it on demand and transfers
# OPENROUTER_API_KEY into its private env file. Clone target and URL default to
# the conventional sibling location so a clean home reproduces the feature.
LINUX_KITTY_TERMINAL_DESCRIPTION_DIR="${LINUX_KITTY_TERMINAL_DESCRIPTION_DIR:-$TARGET_HOME/projects/linux_kitty_terminal_description}"
KITTY_TERMINAL_DESCRIPTION_REPO_URL="${KITTY_TERMINAL_DESCRIPTION_REPO_URL:-https://github.com/mikaeltorni/linux_kitty_terminal_description.git}"

# Refresh installed tracker runtime modules before delegated installers run.
# Codex/Claude plugin setup can invoke existing notify hooks, which call the
# installed tracker. Updating these files first makes reinstalls safe even when
# the previous tracker import graph is stale.
preinstall_agent_command_center_runtime() {
  local bin_dir="$TARGET_HOME/.local/bin"
  run_as_target mkdir -p "$bin_dir"
  run_as_target install -D -m 0755 "$SCRIPT_DIR/scripts/codex-agent-tracker" "$bin_dir/$CODEX_AGENT_TRACKER_COMMAND"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/agent_command_center_activation.py" "$bin_dir/agent_command_center_activation.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/agent_model_catalog.py" "$bin_dir/agent_model_catalog.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_help.py" "$bin_dir/acc_help.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_logging_utils.py" "$bin_dir/acc_logging_utils.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/tracker_project_context.py" "$bin_dir/tracker_project_context.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/tracker_formatting.py" "$bin_dir/tracker_formatting.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/tracker_research.py" "$bin_dir/tracker_research.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/tracker_sessions.py" "$bin_dir/tracker_sessions.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/tracker_phrase_automation.py" "$bin_dir/tracker_phrase_automation.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/stale_pane_monitor.py" "$bin_dir/stale_pane_monitor.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/agent_phase_resolve.py" "$bin_dir/agent_phase_resolve.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/agent_status_publisher.py" "$bin_dir/agent_status_publisher.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/acc_model_status_bar.py" "$bin_dir/acc_model_status_bar.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/kitty_outline.py" "$bin_dir/kitty_outline.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/kitty_outline_helper.py" "$bin_dir/kitty_outline_helper.py"
  run_as_target install -D -m 0644 "$SCRIPT_DIR/scripts/worktree_transfer.py" "$bin_dir/worktree_transfer.py"
}

# Install the standalone Codex/Claude/Cline/Grok setup dependency before ACC.
install_codex_claude_setup_dependency() {
  ensure_linked_repository \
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
    | awk -F '\t' '$3 == "on" && $4 != "Models" && $1 != "ornstein_model" && $1 != "custom_coding_model" { ids = ids (ids ? "," : "") $1 } END { print ids }')"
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

# Install the programming_prompts plugins into one ACC-owned Codex home using the
# setup repository's own installer (single source of the plugin mechanism). Used
# for .codex-api (ca) and .codex-qwen (qa), which ACC creates after the shared
# preflight already provisioned the default .codex and .claude. Best-effort: a
# missing setup checkout or Codex binary must not abort ACC installation.
install_programming_plugins_into_codex_home() {
  local codex_home="$1"
  local plugins_installer="$CODEX_CLAUDE_SETUP_DIR/scripts/install_programming_plugins.sh"
  [[ -f "$plugins_installer" ]] || { msg "Setup plugins installer missing; skipping plugins for $codex_home"; return 0; }
  msg "Installing programming_prompts plugins into $codex_home"
  # Plain bash (inherit privilege): this installer resolves its target user from
  # SUDO_USER, which run_as_target's `sudo -u` would reset to root.
  if ! env CODEX_HOMES="$codex_home" bash "$plugins_installer"; then
    msg "Plugin installation into $codex_home failed"
    return 1
  fi
  # Run the explicit verifier as the ACC boundary. The setup script also
  # verifies after a normal install, but this second call proves the isolated
  # home still satisfies the contract after ACC's surrounding provisioning.
  if ! env CODEX_HOMES="$codex_home" bash "$plugins_installer" verify; then
    msg "Plugin instruction verification failed for $codex_home"
    return 1
  fi
}

# Load the shared installer framework + shared install-time helpers (msg,
# need_cmd, is_root, run_as_target, and the sudo-skip reporting) before defining
# the repo-specific helpers below (apt_install/toml_string_array), so those
# override the shared defaults. No vendored copy: resolve a sibling checkout or
# download on demand.
for __isc_d in "${ISC_FUNCTIONS_DIR:-}" \
               "$SCRIPT_DIR/../linux_installation_scripts_functions" \
               "$HOME/projects/linux_installation_scripts_functions"; do
  [ -n "$__isc_d" ] && [ -f "$__isc_d/component_loader.sh" ] && { source "$__isc_d/component_loader.sh"; break; }
done
declare -F isc_load_helpers >/dev/null 2>&1 || \
  source <(curl -fsSL "https://raw.githubusercontent.com/mikaeltorni/linux_installation_scripts_functions/${ISC_FUNCTIONS_REF:-master}/component_loader.sh")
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

# Reload the target user systemd manager.
reload_systemd_daemon() {
  run_as_target systemctl --user daemon-reload || true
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
  if [ "$AGENT_COMMAND_CENTER_INSTALL_TTS_ANNOUNCEMENTS" != "1" ]; then
    msg "Skipping optional linked TTS announcements installer (set AGENT_COMMAND_CENTER_INSTALL_TTS_ANNOUNCEMENTS=1 to run it)"
    return 0
  fi

  ensure_linked_repository \
    "TTS announcements" \
    "$TTS_ANNOUNCEMENTS_DIR" \
    "$TTS_ANNOUNCEMENTS_REPO_URL" || {
      msg "TTS announcements repository unavailable; skipping linked installer"
      return 0
    }

  if [ -f "$TTS_ANNOUNCEMENTS_DIR/install.sh" ]; then
    msg "Installing TTS announcement hooks..."
    # --default: that installer is component-aware (component_main); with no
    # selection flag it opens its interactive submenu on the inherited TTY and
    # blocks forever, hanging the whole master run.
    run_as_target bash "$TTS_ANNOUNCEMENTS_DIR/install.sh" --default || true
  else
    msg "TTS announcements installer not found at '$TTS_ANNOUNCEMENTS_DIR/install.sh'; skipping"
  fi
}

# run_lmstudio_local_agents_installer - run the linked LM Studio owner repo with
# explicit component args. The owner repo supports additive model requests via
# LMSTUDIO_ADD_MODELS, so ACC can select its default models without overwriting
# custom models added in that repo's interactive selector.
run_lmstudio_local_agents_installer() {
  ensure_linked_repository \
    "LM Studio local-agents" \
    "$LMSTUDIO_LOCAL_AGENTS_DIR" \
    "$LMSTUDIO_LOCAL_AGENTS_REPO_URL" || {
      msg "LM Studio local-agents repository unavailable; skipping linked installer"
      return 0
    }

  if [ -f "$LMSTUDIO_LOCAL_AGENTS_DIR/install.sh" ]; then
    msg "Installing LM Studio local agents..."
    # Run it inheriting ACC's privilege rather than via run_as_target (as the
    # user): this installer needs root for apt (curl/unzip/wget) and self-resolves
    # the target user from SUDO_USER, dropping to the user internally for its
    # per-user serve service. Under the master's single sudo it then completes
    # without deferring its apt step and asking the operator to sudo this repo
    # separately. In sudo-free mode it runs as the user and defers apt as usual.
    bash "$LMSTUDIO_LOCAL_AGENTS_DIR/install.sh" "$@" || true
  else
    msg "LM Studio local-agents installer not found at '$LMSTUDIO_LOCAL_AGENTS_DIR/install.sh'; skipping"
  fi
}

# Optionally install the linked LM Studio local-agent serving repository, which
# owns the LM Studio app, the model registry, and the serve service. Cloned on
# demand and skipped gracefully when its installer is unavailable.
install_lmstudio_local_agents() {
  if [ "$AGENT_COMMAND_CENTER_INSTALL_LMSTUDIO" != "1" ]; then
    msg "Skipping optional linked LM Studio local-agents installer (set AGENT_COMMAND_CENTER_INSTALL_LMSTUDIO=1 to run it)"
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
source "$SCRIPT_DIR/lib/repo_paths.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/status_bar_coordination.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/qwen_codex.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/openrouter_codex.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/nvidia_codex.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/codex_wrapper.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/grok_wrapper.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/pxpipe_proxy.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/codex_agent_tracker.sh"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/lib/agent_sessions.sh"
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

# Run the standalone installer entry point.
main() {
  msg "Installing Agent Command Center for $TARGET_USER"
  preinstall_agent_command_center_runtime
  # Backward-compatible standalone opt-in. The master installer now exposes
  # the TTS repository directly, so ACC no longer duplicates it as a component.
  install_tts_announcements
  component_main "$@"
  msg "Agent Command Center installed. Restart shells or source ~/.config/codex-agent-tracker/env."
}

# Listing/help must print only their own output (the master installer parses
# --list-components); bypass the surrounding messages for those.
case "${1:-}" in
  --list-components|--list-configurable-components|--configure-component|--configure-component=*|--export-selection|--detect|--help|-h|--uninstall|--uninstall=*) component_main "$@"; exit $? ;;
esac

main "$@"
