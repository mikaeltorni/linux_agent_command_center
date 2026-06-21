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

ISC_POSTFLIGHT="acc_postflight"

ISC_COMPONENTS=(
  "lm_studio|LM Studio local-agent serving (delegated to linux_lmstudio_local_agents)|on|acc_install_lmstudio"
  "codex_cli|Codex CLI|on|install_codex_cli"
  "codex_notify_hook|Codex notify hook|on|install_codex_notify_hook"
  "qwen_notify_hook|Qwen notify hook refresh|on|refresh_qwen_notify_hook"
  "shared_skills|Shared Codex skills (from programming_prompts)|on|install_shared_codex_skills"
  "claude_code|Claude Code CLI|on|install_claude_code"
  "agent_tracker|Codex agent tracker tmux service|on|configure_codex_agent_tracker"
  "git_identity|Git/Claude/Codex author identity & attribution|on|configure_git_identity"
  "tts_announcements|Linked TTS announcements engine + hooks (recommended)|on|acc_install_tts"
)

# acc_install_tts - install the linked TTS announcements repo, which provides
# the standalone agent-tts speech engine the tracker delegates all speech to,
# plus the Codex/Claude notify hooks. Recommended and enabled by default;
# disabling it leaves the tracker fully functional but silent. Enabling this
# component opts in explicitly (the underlying installer otherwise skips unless
# AGENT_COMMAND_CENTER_INSTALL_TTS_ANNOUNCEMENTS=1).
acc_install_tts() {
  AGENT_COMMAND_CENTER_INSTALL_TTS_ANNOUNCEMENTS=1 install_tts_announcements
}

# acc_install_lmstudio - install the linked LM Studio local-agent serving repo
# (linux_lmstudio_local_agents), which owns the LM Studio app, the model
# registry, and the serve service the local Codex/Qwen agents talk to. Enabling
# this component opts in explicitly; it degrades gracefully when the checkout is
# absent. The summarizer-style split keeps LM Studio serving out of ACC.
acc_install_lmstudio() {
  AGENT_COMMAND_CENTER_INSTALL_LMSTUDIO=1 install_lmstudio_local_agents
}

# acc_postflight - retire obsolete numbered wrappers and report skipped root
# steps after the selected components install.
acc_postflight() {
  retire_numbered_codex_local_wrappers || true
  report_sudo_required || true
}
