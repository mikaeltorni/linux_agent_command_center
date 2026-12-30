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
ISC_POSTFLIGHT_REQUIRED=1

ISC_COMPONENTS=(
  "codex_wrapper|Tracking-aware Codex wrapper|on|install_tracking_codex_wrapper|detect_codex_wrapper|uninstall_codex_wrapper|Agent tools"
  "grok_wrapper|Tracking-aware Grok wrapper|on|install_tracking_grok_wrapper|detect_grok_wrapper|uninstall_grok_wrapper|Agent tools"
  "qwen3_8_27b_model|Local coding models (optional Qwen4-35B-A3B; A adds URLs/specs)|off|install_qwen3_8_27b_model|detect_qwen3_8_27b_model||Local model||configure_acc_models"
  "lm_studio|LM Studio local-agent serving (optional delegated install)|off|acc_install_lmstudio|detect_lm_studio|uninstall_lm_studio"
  "qwen_notify_hook|Local Codex (qa) tracking wrapper refresh|on|setup_qwen_notify_hook|detect_qwen_notify_hook|uninstall_qwen_notify_hook"
  "openrouter_notify_hook|OpenRouter Codex (oa) tracking wrapper refresh|on|setup_openrouter_notify_hook|detect_openrouter_notify_hook|uninstall_openrouter_notify_hook"
  "nvidia_notify_hook|NVIDIA Codex (na/nvi) CLI install/refresh|on|setup_nvidia_notify_hook|detect_nvidia_notify_hook|uninstall_nvidia_notify_hook"
  "claude_integration|Claude Code ACC project-instruction hook|on|configure_claude_notifications|detect_claude_integration|uninstall_claude_integration"
  "agent_tracker|Codex agent tracker tmux service|on|configure_codex_agent_tracker|detect_agent_tracker|uninstall_agent_tracker"
  "kitty_command_help|Kitty Ctrl+F1 ACC command reference|on|install_kitty_command_help|detect_kitty_command_help|uninstall_kitty_command_help|Core|agent_tracker"
  "agent_sessions|Agent tmux session list (Super+S)|on|configure_agent_sessions|detect_agent_sessions|uninstall_agent_sessions|Core|agent_tracker"
  "afk_indicator|AFK agent status display (idle dashboard + Super+letter hotkey)|on|configure_afk_indicator|detect_afk_indicator|uninstall_afk_indicator|Core|agent_tracker"
  "rate_limit_startup|Codex account boot rate-limit probes (acc s)|off|configure_rate_limit_startup|detect_rate_limit_startup|uninstall_rate_limit_startup|Core|agent_tracker"
  "pxpipe_proxy|pxpipe Claude proxy (significantly reduces Fable 5 usage)|off|install_pxpipe_proxy|detect_pxpipe_proxy|uninstall_pxpipe_proxy|Tweaks|agent_tracker"
  "tts_announcements|TTS voice announcements (optional; configure voices with right arrow)|off|configure_tts_announcements|detect_tts_announcements|uninstall_tts_announcements|Agent tools||configure_tts_voices"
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
# The dependency check can reuse installed defaults for a tracker-only
# refresh. A fresh install still delegates setup before any wrapper runs.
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
  ACC_INSTALL_LMSTUDIO=1 install_lmstudio_local_agents
  _isc_mark_installed "lm_studio" || true
}

# acc_configure_programming_prompts - establish the configured baseline after
# delegated provider setup. Skill selection remains in persistent ACC settings;
# this step only ensures the baseline skills and does not disable manually
# selected V2 or future skills.
#
# Explicit selectors preserve unrelated choices. Retire the generic skill even
# when its source has been deleted; ACC's managed-block cleanup owns migration.
# Parameters: none.
# Returns: zero on successful configuration, or a failure status.
acc_configure_programming_prompts() {
  printf 'parameters=none\n' >&2
  install_global_instruction_tool || { printf '1\n' >&2; return 1; }
  local command_path="$TARGET_HOME/.local/bin/$ACC_COMMAND"
  if [[ ! -x "$command_path" ]]; then
    log "error" "Programming-prompt configuration command missing: $command_path"
    printf '1\n' >&2
    return 1
  fi
  local prompts_dir="${PROGRAMMING_PROMPTS_DIR:-$TARGET_HOME/projects/programming_prompts}"
  local default_skills="${ACC_PP_DEFAULT_SKILLS:-v2:commits,v2:worktree,v2:workflow,v2:docs,v2:testing,v2:srp,v2:commenting,v2:logging,v2:debug}"
  # Preserve defaults and subsequent choices in ACC's own settings.
  local pp_settings="$TARGET_HOME/.local/state/codex-agent-tracker/settings.json"
  local initialize
  initialize="$(run_as_target python3 - "$pp_settings" "$default_skills" <<'PYDEFAULTS'
import json
import os
import sys
import tempfile
from pathlib import Path
path = Path(sys.argv[1])
settings = json.loads(path.read_text()) if path.is_file() else {}
pp = settings.setdefault("programming_prompts", {})
initialize = not bool(pp.get("skills") or pp.get("versions"))
pp.setdefault("default_skills", [name.strip() for name in sys.argv[2].split(",") if name.strip()])
path.parent.mkdir(parents=True, exist_ok=True)
fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".pp-settings-")
with os.fdopen(fd, "w") as stream:
    json.dump(settings, stream, indent=2)
    stream.write("\n")
os.replace(temporary, path)
print("1" if initialize else "0")
PYDEFAULTS
)" || { printf '1\n' >&2; return 1; }
  msg "Retiring generic programming instructions after provider setup"
  run_as_target env \
    HOME="$TARGET_HOME" \
    PROGRAMMING_PROMPTS_DIR="$prompts_dir" \
    "$command_path" pp disable --skill general-programming-guidelines || { printf '1\n' >&2; return 1; }
  if [[ "$initialize" == "1" ]]; then
    msg "Enabling initial programming policy defaults"
    run_as_target env HOME="$TARGET_HOME" PROGRAMMING_PROMPTS_DIR="$prompts_dir" \
      "$command_path" pp enable --both --skill "$default_skills" || { printf '1\n' >&2; return 1; }
  fi
  # Claude Code gets the always-on Linux desktop rules unless the operator has
  # already chosen a Claude setting for them; an explicit disable is preserved.
  local linux_skill="$prompts_dir/plugins/linux-desktop-configuration/skills/linux-configuration/SKILL.md"
  if [[ -f "$linux_skill" ]] && [[ "$(run_as_target python3 - "$pp_settings" <<'PYLINUX'
import json
import sys
from pathlib import Path
path = Path(sys.argv[1])
settings = json.loads(path.read_text()) if path.is_file() else {}
entry = settings.get("programming_prompts", {}).get("skills", {}).get("linux", {}).get("linux-configuration")
enabled = entry.get("enabled") if isinstance(entry, dict) else entry
chosen = isinstance(enabled, bool) or (isinstance(enabled, dict) and "cca" in enabled)
print("0" if chosen else "1")
PYLINUX
)" == "1" ]]; then
    msg "Enabling Linux desktop configuration for Claude Code"
    run_as_target env HOME="$TARGET_HOME" PROGRAMMING_PROMPTS_DIR="$prompts_dir" \
      "$command_path" pp enable -linux -cca --skill linux-configuration || { printf '1\n' >&2; return 1; }
  fi
  # Copy a pre-existing Codex selection only when Vibe has no prior choices.
  # The selector owns native skill installation; the marker preserves later edits.
  run_as_target env HOME="$TARGET_HOME" PROGRAMMING_PROMPTS_DIR="$prompts_dir" \
    PYTHONPATH="$TARGET_HOME/.local/bin${PYTHONPATH:+:$PYTHONPATH}" \
    python3 - "$command_path" "$pp_settings" <<'PYVIBE' || { printf '1\n' >&2; return 1; }
import subprocess
import sys
from pathlib import Path
import programming_prompts as pp

path = Path(sys.argv[2])
settings = pp._read_settings(path)
config = settings.setdefault("programming_prompts", {})
if not config.get("vibe_skills_initialized"):
    home = Path.home()
    catalogs = {family.key: pp.discover_skill_specs(family.key, home=home, settings=settings)
                for family in pp.PROMPT_SPECS}
    skills = [skill for group in catalogs.values() for skill in group
              if skill.skill_name != pp.SKILL_NAME]
    previous = any(pp._configured_status(settings, family.key, "va") is not None
                   for family in pp.PROMPT_SPECS)
    previous = previous or any(pp._configured_skill_status(settings, skill, "va") is not None
                               or pp._skill_has_managed_content(pp.HARNESS_BY_NAME["va"], home, skill)
                               for skill in skills)
    pending = config.get("vibe_skills_pending")
    if pending is None:
        pending = {}
        if not previous:
            for family in pp.PROMPT_SPECS:
                selected = [skill.key for skill in catalogs[family.key]
                            if skill.skill_name != pp.SKILL_NAME and
                            pp._effective_skill_status(home, settings, {}, pp.HARNESS_BY_NAME["ca"], skill)]
                if selected:
                    pending[family.key] = selected
        config["vibe_skills_pending"] = pending
        pp._write_settings(path, settings)
    for family, selected in pending.items():
        flags = {"original": [], "v2": ["-v2"], "linux": ["-linux"]}[family]
        subprocess.run([sys.argv[1], "pp", "enable", *flags, "-va", "--skill", ",".join(selected)], check=True)
    settings = pp._read_settings(path)
    config = settings.setdefault("programming_prompts", {})
    config["vibe_skills_initialized"] = True
    config.pop("vibe_skills_pending", None)
    pp._write_settings(path, settings)
PYVIBE
  msg "Rebuilding configured global instructions for every harness"
  run_as_target env HOME="$TARGET_HOME" PROGRAMMING_PROMPTS_DIR="$prompts_dir" \
    "$command_path" pp rebuild || { printf '1\n' >&2; return 1; }
  printf "0\n" >&2
  return 0
}

# acc_postflight - retire obsolete numbered wrappers and report skipped root
# steps after the selected components install.
acc_postflight() {
  retire_numbered_codex_local_wrappers || true
  acc_reapply_status_bar_tui_configs || true
  acc_configure_programming_prompts || return 1
  report_sudo_required || true
}

# Enable the optional standalone speech owner without a nested installer menu.
# Parameters: none.
# Returns: the linked installer's exit status.
configure_tts_announcements() {
  printf 'parameters=none\n' >&2
  local status=0
  ACC_INSTALL_TTS_ANNOUNCEMENTS=1 install_tts_announcements || status=$?
  printf '%s\n' "$status" >&2
  return "$status"
}

# Open the standalone per-harness voice picker only on an explicit configure action.
# Parameters: none.
# Returns: zero after configuration, or a failure when the owner is unavailable.
configure_tts_voices() {
  printf 'parameters=none\n' >&2
  local status=0
  ensure_linked_repository "TTS announcements" "$TTS_ANNOUNCEMENTS_DIR" "$TTS_ANNOUNCEMENTS_REPO_URL" || { printf '1\n' >&2; return 1; }
  if [[ -t 0 && -t 1 ]]; then
    run_as_target bash "$TTS_ANNOUNCEMENTS_DIR/install.sh" || status=$?
  else
    msg "Voice selection needs a terminal; run bash $TTS_ANNOUNCEMENTS_DIR/install.sh"
    status=1
  fi
  printf '%s\n' "$status" >&2
  return "$status"
}
