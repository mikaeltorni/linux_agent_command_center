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

ISC_PREFLIGHT="acc_preflight"
ISC_POSTFLIGHT="acc_postflight"

ISC_COMPONENTS=(
  "lm_studio|LM Studio local-agent serving (optional delegated install)|off|acc_install_lmstudio|detect_lm_studio|uninstall_lm_studio"
  "ornstein_model|Ornstein LM Studio coding-agent model|on|acc_install_ornstein_model|detect_lmstudio_ornstein_model"
  "nex_model|Nex LM Studio model (optional)|off|acc_install_nex_model|detect_lmstudio_nex_model"
  "qwen_notify_hook|Qwen notify hook refresh|on|refresh_qwen_notify_hook|detect_qwen_notify_hook|uninstall_qwen_notify_hook"
  "claude_integration|Claude Code ACC project-instruction hook|on|configure_claude_notifications|detect_claude_integration|uninstall_claude_integration"
  "agent_tracker|Codex agent tracker tmux service|on|configure_codex_agent_tracker|detect_agent_tracker|uninstall_agent_tracker"
  "kitty_titles|Linked Kitty prompt-title summaries (OpenRouter, optional)|on|configure_kitty_titles|detect_kitty_titles|uninstall_kitty_titles"
  "git_identity|Git/Claude/Codex author identity & attribution|on|configure_git_identity|detect_git_identity"
  "tts_announcements|Linked TTS announcements engine + hooks (recommended)|on|acc_install_tts|detect_tts_announcements|uninstall_tts_announcements"
)

# acc_preflight - install the standalone Codex/Claude dependency before ACC.
acc_preflight() {
  install_codex_claude_setup_dependency
}

# acc_install_tts - install the linked TTS announcements repo, which provides
# the standalone agent-tts speech engine the tracker delegates all speech to,
# plus the Codex/Claude notify hooks. Recommended and enabled by default;
# disabling it leaves the tracker fully functional but silent. Enabling this
# component opts in explicitly (the underlying installer otherwise skips unless
# AGENT_COMMAND_CENTER_INSTALL_TTS_ANNOUNCEMENTS=1).
acc_install_tts() {
  AGENT_COMMAND_CENTER_INSTALL_TTS_ANNOUNCEMENTS=1 install_tts_announcements
  _isc_mark_installed "tts_announcements" || true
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

# acc_install_lmstudio_model - add one ACC-owned default model through the LM
# Studio owner repo without replacing models selected there manually.
acc_install_lmstudio_model() {
  local model_id="$1"
  LMSTUDIO_ADD_MODELS="$model_id" \
    run_lmstudio_local_agents_installer --select lm_studio_app,serve,models
}

# acc_install_nex_model - install the optional ACC Nex model.
acc_install_nex_model() {
  acc_install_lmstudio_model "nex-n2-mini"
  _isc_mark_installed "nex_model" || true
}

# acc_install_ornstein_model - install Ornstein as ACC's default local model.
acc_install_ornstein_model() {
  LMSTUDIO_MAIN_MODEL="ornstein" acc_install_lmstudio_model "ornstein"
  _isc_mark_installed "ornstein_model" || true
}

# acc_postflight - retire obsolete numbered wrappers and report skipped root
# steps after the selected components install.
acc_postflight() {
  retire_numbered_codex_local_wrappers || true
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
