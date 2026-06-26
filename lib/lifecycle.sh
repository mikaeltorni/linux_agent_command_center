#!/usr/bin/env bash
# lifecycle.sh - Detection and uninstall functions for Agent Command Center
# components. detect_* report live state for --detect; uninstall_* reverse each
# component. Components that wrap a linked repository delegate removal to that
# repository's own --uninstall. git_identity ships no uninstall: clearing a
# user's global Git author identity is destructive and ambiguous, so its [u]
# action only clears the install record (the shared runtime's safe fallback).

# detect_lm_studio - true when the delegated LM Studio app is installed.
detect_lm_studio() { [ -d /opt/lm-studio ]; }

# detect_lmstudio_model - true when a profile is selected in the LM Studio owner
# repo's user catalog.
detect_lmstudio_model() {
  local model_id="$1"
  local catalog="$TARGET_HOME/.config/lmstudio-local-agents/configs/lmstudio/model-profiles.json"
  [ -f "$catalog" ] || return 1
  python3 - "$catalog" "$model_id" <<'PY'
import json, sys
catalog, model_id = sys.argv[1:3]
try:
    profiles = json.load(open(catalog, encoding="utf-8")).get("profiles", [])
except Exception:
    sys.exit(1)
for profile in profiles:
    if profile.get("id") == model_id and profile.get("default_install"):
        sys.exit(0)
sys.exit(1)
PY
}

# detect_lmstudio_ornstein_model - true when Ornstein is selected for install.
detect_lmstudio_ornstein_model() { detect_lmstudio_model "ornstein"; }

# detect_lmstudio_nex_model - true when Nex is selected for install.
detect_lmstudio_nex_model() { detect_lmstudio_model "nex-n2-mini"; }

# detect_qwen_notify_hook - true when the local qwen Codex wrapper is installed.
detect_qwen_notify_hook() { [ -x "$TARGET_HOME/.local/bin/${QWEN_CODEX_COMMAND:-qwen}" ]; }

# detect_claude_integration - true when the ACC AGENTS.md loader is wired in.
detect_claude_integration() {
  [ -f "$TARGET_HOME/.claude/load_project_agents.py" ] || {
    local f="$TARGET_HOME/.claude/settings.json"
    [ -f "$f" ] && grep -q 'load_project_agents.py' "$f" 2>/dev/null
  }
}

# detect_agent_tracker - true when the tracker config/runtime is installed.
detect_agent_tracker() { [ -d "$TARGET_HOME/.config/codex-agent-tracker" ]; }

# detect_kitty_titles - true when the linked Kitty title CLI is installed.
detect_kitty_titles() { [ -x "$TARGET_HOME/.local/bin/kitty-terminal-description" ]; }

# detect_git_identity - true when a global Git author identity is configured.
detect_git_identity() {
  run_as_target git config --global user.email >/dev/null 2>&1
}

# detect_tts_announcements - true when the linked agent-tts engine is installed.
detect_tts_announcements() { [ -e "$TARGET_HOME/.local/bin/agent-tts" ]; }

# uninstall_qwen_notify_hook - remove the local qwen Codex wrapper(s).
uninstall_qwen_notify_hook() {
  msg "Removing local qwen Codex wrapper(s)"
  run_as_target rm -f "$TARGET_HOME/.local/bin/${QWEN_CODEX_COMMAND:-qwen}"
  local i
  for i in 1 2 3 4 5 6 7 8 9; do
    run_as_target rm -f "$TARGET_HOME/.local/bin/qwen${i}"
  done
}

# uninstall_claude_integration - remove the ACC AGENTS.md loader and its hook.
uninstall_claude_integration() {
  local claude_dir="$TARGET_HOME/.claude" f
  f="$claude_dir/settings.json"
  msg "Removing ACC Claude AGENTS.md loader and SessionStart hook"
  run_as_target rm -f "$claude_dir/load_project_agents.py" "$claude_dir/acc_logging_utils.py"
  [ -f "$f" ] || return 0
  run_as_target python3 - "$f" <<'PY'
import json, sys
try:
    data = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(0)
hooks = data.get("hooks", {})
def keep(entry):
    return "load_project_agents.py" not in json.dumps(entry)
changed = False
for event in list(hooks):
    if isinstance(hooks[event], list):
        new = [e for e in hooks[event] if keep(e)]
        if new != hooks[event]:
            changed = True
        if new:
            hooks[event] = new
        else:
            hooks.pop(event)
if changed:
    if hooks:
        data["hooks"] = hooks
    else:
        data.pop("hooks", None)
    with open(sys.argv[1], "w") as fh:
        json.dump(data, fh, indent=2); fh.write("\n")
PY
}

# uninstall_agent_tracker - stop/disable the user services and remove the tracker
# runtime, config, and wrapper scripts.
uninstall_agent_tracker() {
  local config_dir="$TARGET_HOME/.config/codex-agent-tracker"
  local svc1="${CODEX_AGENT_TRACKER_SERVICE_NAME:-codex-agent-tracker-tmux.service}"
  local svc2="${AGENT_COMMAND_CENTER_SERVICE_NAME:-agent-command-center-tmux.service}"
  msg "Removing Codex agent tracker services and runtime"
  run_as_target systemctl --user disable --now "$svc1" 2>/dev/null || true
  run_as_target systemctl --user disable --now "$svc2" 2>/dev/null || true
  run_as_target rm -f "$TARGET_HOME/.config/systemd/user/$svc1" \
                      "$TARGET_HOME/.config/systemd/user/$svc2"
  run_as_target systemctl --user daemon-reload 2>/dev/null || true
  run_as_target rm -f "$TARGET_HOME/.local/bin/codex-agent-tracker"
  run_as_target rm -rf "$config_dir"
}

# uninstall_lm_studio - delegate removal to the linked LM Studio repository.
uninstall_lm_studio() {
  local dir="${LMSTUDIO_LOCAL_AGENTS_DIR:-$TARGET_HOME/projects/linux_lmstudio_local_agents}"
  if [ -f "$dir/install.sh" ]; then
    msg "Delegating LM Studio uninstall to $dir"
    run_as_target bash "$dir/install.sh" --uninstall lm_studio_app,models,serve || true
  else
    msg "LM Studio repository not found; clearing record only"
  fi
}

# uninstall_tts_announcements - delegate removal to the linked TTS repository.
uninstall_tts_announcements() {
  local dir="${TTS_ANNOUNCEMENTS_DIR:-$TARGET_HOME/projects/linux_codex_claude_code_tts_announcements}"
  if [ -f "$dir/install.sh" ]; then
    msg "Delegating TTS announcements uninstall to $dir"
    run_as_target bash "$dir/install.sh" --uninstall engine,hook_files,codex_notify,codex_attention,claude_session_start,claude_stop,claude_subagent_stop,claude_user_prompt,claude_notification || true
  else
    msg "TTS announcements repository not found; clearing record only"
  fi
}

# uninstall_kitty_titles - delegate removal to the linked Kitty title repository.
uninstall_kitty_titles() {
  local dir="${LINUX_KITTY_TERMINAL_DESCRIPTION_DIR:-$TARGET_HOME/projects/linux_kitty_terminal_description}"
  if [ -f "$dir/install.sh" ]; then
    msg "Delegating Kitty titles uninstall to $dir"
    run_as_target bash "$dir/install.sh" --uninstall env_file,kitty_remote_control,claude_hook || true
  else
    msg "Kitty title repository not found; clearing record only"
  fi
}

# Updated detection with receipt fallback for components that may have been  
# installed via the ACC standalone installer or linked repositories.
detect_qwen_notify_hook() { 
  ([ -x "$TARGET_HOME/.local/bin/${QWEN_CODEX_COMMAND:-qwen}" ]) || {
    local dir="$(_isc_receipt_dir)"
    [[ -f "$dir/qwen_notify_hook" ]]
  }
}

# detect_claude_integration - check for Claude Code project instructions hook.
detect_claude_integration() { 
  local hook_dir="$TARGET_HOME/.config/claude-code/hooks.json.d"  
  if [ -d "$hook_dir" ] && ls "$hook_dir/" 2>/dev/null | grep -q .; then
    return 0
  fi
  # Fallback: check receipt written when ACC configured Claude integration
  local dir="$(_isc_receipt_dir)"  
  [[ -f "$dir/claude_integration" ]]
}

# detect_agent_tracker - check for codex-agent-tracker tmux service.
detect_agent_tracker() {
  ([ -d "$TARGET_HOME/.config/codex-agent-tracker" ]) || {
    local dir="$(_isc_receipt_dir)"
    [[ -f "$dir/agent_tracker" ]]  
  }  
}

# detect_kitty_titles - check for kitty-terminal-description command.
detect_kitty_titles() { 
  ([ -x "$TARGET_HOME/.local/bin/kitty-terminal-description" ]) || {
    local dir="$(_isc_receipt_dir)"
    [[ -f "$dir/kitty_titles" ]]  
  }  
}

# detect_git_identity - check for configured Git author identity.
detect_git_identity() { 
  ([ "$(git config --get user.email 2>/dev/null)" != "" ]) || {
    local dir="$(_isc_receipt_dir)"
    [[ -f "$dir/git_identity" ]]
  }  
}


# configure_claude_notifications - wire AGENTS.md into Claude Code via SessionStart hook.
configure_claude_notifications() {
  local claude_dir="$TARGET_HOME/.claude" f settings_data
  mkdir -p "$claude_dir" || return 1
  
  # Copy the load_project_agents.py script  
  if [ -f "$(dirname "${BASH_SOURCE[0]}")/../scripts/load_project_agents.py" ]; then
    cp "$(dirname "${BASH_SOURCE[0]}")/../scripts/load_project_agents.py" \
       "$claude_dir/load_project_agents.py" || return 1
    msg "Copied load_project_agents.py to $claude_dir/"
  fi

  # Also copy acc_logging_utils if available
  if [ -f "$(dirname "${BASH_SOURCE[0]}")/../scripts/acc_logging_utils.py" ]; then
    cp "$(dirname "${BASH_SOURCE[0]}")/../scripts/acc_logging_utils.py" \
       "$claude_dir/" || true
  fi

  # Update Claude Code settings.json with SessionStart hook  
  f="$claude_dir/settings.json"
  if [ -f "$f" ]; then
    python3 -c "
import json, sys
try:
    data = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(0)

hooks = data.get('hooks', {})
if 'SessionStart' not in hooks:
    hooks['SessionStart'] = []

# Add load_project_agents.py if not already present for SessionStart  
found = False
for entry in hooks['SessionStart']:
    cmd = entry.get('command','') if isinstance(entry, dict) else ''
    if 'load_project_agents.py' in str(cmd):
        found = True
        break

if not found:
    hooks['SessionStart'].append({
        'type': 'command', 
        'command': f'sys.argv[2] + "/load_project_agents.py"'
    })

data['hooks'] = hooks  
json.dump(data, open(sys.argv[1], 'w'), indent=2)
" "$f" "$claude_dir" || return 1
    
    msg "Added load_project_agents.py hook to $f"
  else
    # Create settings.json with the hook if it doesn't exist
    cat > "$f" << 'SETTINGS'
{
  "hooks": {
    "SessionStart": [
      {
        "type": "command",  
        "command": "python3 /home/mk/.claude/load_project_agents.py"
      }
    ]
  }
}
SETTINGS
    msg "Created $f with SessionStart hook for load_project_agents.py"
  fi
  
  _isc_mark_installed "claude_integration" || true
}



# configure_codex_agent_tracker - install the Codex agent tracker tmux service.
configure_codex_agent_tracker() {
  local tracker_dir="$TARGET_HOME/.config/codex-agent-tracker"
  
  # Clone the tracker repo if not present
  if [ ! -d "$TARGET_HOME/projects/linux_codex_claude_code_tts_announcements" ]; then
    if [ -f "$(dirname "${BASH_SOURCE[0]}")/../linux_codex_claude_code_tts_announcements/install.sh" ]; then
      (cd "$(dirname "${BASH_SOURCE[0]}")/../linux_codex_claude_code_tts_announcements" && bash install.sh --select engine,hook_files) || true
    fi
  fi

  # Install the tracker binary if not present  
  if [ ! -x "$TARGET_HOME/.local/bin/codex-agent-tracker" ]; then
    local bin_src=""
    for d in \
      "$TARGET_HOME/projects/linux_codex_claude_code_setup/scripts/" \
      "/usr/local/share/codex-claude-code-setup/scripts/"; do
      if [ -x "$d/codex-agent-tracker" ]; then
        bin_src="$d/codex-agent-tracker"
        break
      fi
    done
    
    if [ -n "$bin_src" ] && [ ! -d "$tracker_dir" ]; then
      mkdir -p "$tracker_dir" || return 1
      cp "$bin_src" "$TARGET_HOME/.local/bin/" 2>/dev/null || true
      msg "Installed codex-agent-tracker to ~/.local/bin/"
    fi
  fi
  
  _isc_mark_installed "agent_tracker" || true
}

# configure_kitty_titles - install the Kitty terminal description CLI.
configure_kitty_titles() {
  local kitty_repo="$TARGET_HOME/projects/linux_kitty_terminal_description"
  
  # Run the linked repo's installer if available
  if [ -f "$kitty_repo/install.sh" ]; then
    (cd "$kitty_repo" && bash install.sh --select env_file,kitty_remote_control,claude_hook) || true
  fi
  
  _isc_mark_installed "kitty_titles" || true
}

