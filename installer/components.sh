#!/usr/bin/env bash
# components.sh - Component manifest for agent_command_center.
#
# Maps each Agent Command Center component to the function (defined in lib/ and
# sourced by scripts/install_standalone.sh) that installs it. The standalone
# installer sources the lib files and this manifest, then routes execution
# through component_main from component_runtime.sh.
#
# Entry format: "id|label|default(on/off)|function".

ISC_REPO_NAME="agent_command_center"
ISC_REPO_LABEL="Agent Command Center"

# The standalone Codex/Claude/Cline/Grok setup is a required dependency, not a
# per-run environment tweak, so it belongs on ISC_CORE (always runs, first) and
# not on ISC_PREFLIGHT (fires only in front of the first component that actually
# runs, so `--select ''` skipped it and left the wrappers with no CLIs to wrap).
# See the framework README, "Core vs. optional components".
ISC_CORE="acc_core"
ISC_POSTFLIGHT="acc_postflight"

ISC_COMPONENTS=(
  "codex_wrapper|Tracking-aware Codex wrapper|on|install_tracking_codex_wrapper|detect_codex_wrapper|uninstall_codex_wrapper|Agent tools"
  "grok_wrapper|Tracking-aware Grok wrapper|on|install_tracking_grok_wrapper|detect_grok_wrapper|uninstall_grok_wrapper|Agent tools"
  "qwen3_8_27b_model|Local coding models (Qwen3.8-27B default; A adds URLs/specs)|on|install_qwen3_8_27b_model|detect_qwen3_8_27b_model||Local model||configure_acc_models"
  "lm_studio|LM Studio local-agent serving (optional delegated install)|off|acc_install_lmstudio|detect_lm_studio|uninstall_lm_studio"
  "qwen_notify_hook|Local Codex (qa) tracking wrapper refresh|on|setup_qwen_notify_hook|detect_qwen_notify_hook|uninstall_qwen_notify_hook"
  "openrouter_notify_hook|OpenRouter Codex (oa) tracking wrapper refresh|on|setup_openrouter_notify_hook|detect_openrouter_notify_hook|uninstall_openrouter_notify_hook"
  "nvidia_notify_hook|NVIDIA Codex (na/nvi) CLI install/refresh|on|setup_nvidia_notify_hook|detect_nvidia_notify_hook|uninstall_nvidia_notify_hook"
  "claude_integration|Claude Code ACC project-instruction hook|on|configure_claude_notifications|detect_claude_integration|uninstall_claude_integration"
  "agent_tracker|Codex agent tracker tmux service|on|configure_codex_agent_tracker|detect_agent_tracker|uninstall_agent_tracker"
  "agent_sessions|Agent tmux session list (Super+S)|on|configure_agent_sessions|detect_agent_sessions|uninstall_agent_sessions|Core|agent_tracker"
  "pxpipe_proxy|pxpipe Claude proxy (significantly reduces Fable 5 usage)|off|install_pxpipe_proxy|detect_pxpipe_proxy|uninstall_pxpipe_proxy|Tweaks|agent_tracker"
  "kitty_titles|Linked Kitty prompt-title summaries (OpenRouter, optional)|on|configure_kitty_titles|detect_kitty_titles|uninstall_kitty_titles"
  "git_identity|Git/Claude/Codex author identity & attribution|on|configure_git_identity|detect_git_identity|uninstall_git_identity"
  "graphify|graphify knowledge-graph CLI for Claude Code|on|install_graphify|detect_graphify|uninstall_graphify|Agent tools"
)

# acc_core - ISC_CORE entry: install the standalone Codex/Claude/Cline/Grok
# setup dependency that ACC's tracking wrappers wrap.
#
# Runs first and unconditionally, so an install that selects no components (or
# whose rows the user deselected in the master menu) still provides the CLIs the
# rest of the repository is built on.
#
# Idempotent: ensure_linked_repository reuses an existing checkout and the
# delegated installer re-runs its own default component set in place.
#
# A failure is reported and swallowed rather than returned: components such as
# graphify, git_identity, and agent_sessions do not need the Codex CLIs, and
# returning non-zero here would abort the whole repository (component_main
# returns 2 and installs nothing). This preserves the tolerant behavior the
# preflight had while fixing the case where it never ran at all.
#
# Returns: 0 always.
acc_core() {
  install_codex_claude_setup_dependency || {
    log "warn" "Codex/Claude setup dependency failed; continuing with ACC components"
    msg "WARN: Codex/Claude setup dependency failed - Codex-based wrappers may not work"
  }
  return 0
}

# acc_install_lmstudio - install the linked LM Studio local-agent serving repo
# (linux_lmstudio_local_agents), which owns the LM Studio app, the model
# registry, and the serve service the local Codex/Qwen agents talk to. The
# master installer exposes that repository directly so model downloads stay
# selectable there; this optional standalone fallback degrades gracefully when
# the checkout is absent.
acc_install_lmstudio() {
  AGENT_COMMAND_CENTER_INSTALL_LMSTUDIO=1 install_lmstudio_local_agents
  _isc_mark_installed "lm_studio" || true
}

# acc_disable_programming_prompts - remove any prompt files installed indirectly
# by the delegated provider setup. The explicit ``acc pp enable`` command is
# the only supported way to opt a harness back in after installation.
acc_disable_programming_prompts() {
  local command_path="$TARGET_HOME/.local/bin/$AGENT_COMMAND_CENTER_COMMAND"
  if [[ ! -x "$command_path" ]]; then
    log "error" "Programming-prompt cleanup command missing: $command_path"
    return 1
  fi
  msg "Disabling programming prompts after provider setup"
  local prompts_dir="${PROGRAMMING_PROMPTS_DIR:-$TARGET_HOME/projects/programming_prompts}"
  local original_source="$prompts_dir/skills/general-programming-guidelines/SKILL.md"
  local v2_root="$prompts_dir/programming_prompt_rewritten_with_evals/prompts/programming-skills"
  local legacy_v2_source="$prompts_dir/programming_prompt_rewritten_with_evals/prompts/programming-skill/SKILL.md"
  if [[ -f "$original_source" ]]; then
    run_as_target env \
      HOME="$TARGET_HOME" \
      PROGRAMMING_PROMPTS_DIR="$prompts_dir" \
      "$command_path" pp disable
  else
    msg "WARNING: ORIGINAL programming prompt source not detected at $original_source; skipping cleanup"
  fi
  if [[ -d "$v2_root" || -f "$legacy_v2_source" ]]; then
    run_as_target env \
      HOME="$TARGET_HOME" \
      PROGRAMMING_PROMPTS_DIR="$prompts_dir" \
      "$command_path" pp disable -v2
  else
    msg "WARNING: V2 programming prompt source not detected at $v2_root; skipping cleanup"
  fi
}

# acc_postflight - retire obsolete numbered wrappers and report skipped root
# steps after the selected components install.
acc_postflight() {
  retire_numbered_codex_local_wrappers || true
  acc_reapply_status_bar_tui_configs || true
  acc_disable_programming_prompts || return 1
  report_sudo_required || true
}


# ensure_claude_integration - detect if Claude integration features are present
ensure_claude_integration() {
  local settings="$TARGET_HOME/.claude/settings.json"
  [ -f "$settings" ] && grep -q "load_project_agents\|project_instructions" "$settings" 2>/dev/null  
}

# ensure_agent_tracker - detect if agent tracker features are present
ensure_agent_tracker() { 
  [ -d "$TARGET_HOME/.config/codex-agent-tracker" ] || [ -e "$TARGET_HOME/.local/bin/agent-tts" ]
}

# ensure_kitty_titles - detect if kitty terminal descriptions exist  
ensure_kitty_titles() {
  [ -x "$TARGET_HOME/.local/bin/kitty-terminal-description" ]
}
