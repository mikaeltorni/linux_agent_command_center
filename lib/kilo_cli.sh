#!/usr/bin/env bash
# kilo_cli.sh — Kilo CLI wrapper installation helpers.
#
# Components:
#   - install_kilo_programming_instructions(): Refresh Kilo instruction files
#     from programming_prompts while preserving provider configuration.
#   - install_kilo_cli_wrapper(): Install tracked Kilo CLI and ka helper
#     wrappers while preserving existing Kilo provider configuration.
#
# Sourced after installer helpers. Depends on: msg, run_as_target,
# prewarm_codex_agent_tracker_start_voices.
# Also depends on global variables: TARGET_HOME and KILO_TTS_VOICE.

# install_kilo_programming_instructions — Install shared programming guidance for Kilo.
#   Args:
#     (none) — uses PROGRAMMING_PROMPTS_DIR for the source of truth.
#   Returns:
#     0 after copying the programming guideline skill, or when the source is absent.
install_kilo_programming_instructions() {
  local prompts_dir="${PROGRAMMING_PROMPTS_DIR:-$TARGET_HOME/projects/programming_prompts}"
  local skill_source="$prompts_dir/plugins/general-programming-guidelines/skills/programming-guidelines/SKILL.md"
  local kilo_config_dir="${TARGET_HOME}/.config/kilo"
  local kilo_skill_dir="${TARGET_HOME}/.kilo/skills/programming-guidelines"

  if [ ! -f "$skill_source" ]; then
    msg "programming-guidelines skill not found at '$skill_source'; skipping Kilo instructions"
    return 0
  fi

  run_as_target install -D -m 0644 "$skill_source" "$kilo_config_dir/AGENTS.md"
  run_as_target install -D -m 0644 "$skill_source" "$kilo_skill_dir/SKILL.md"
}

# install_kilo_cli_wrapper — Install tracked Kilo CLI and ka helper wrappers.
#   Creates:
#     - ~/.local/bin/kilo: a transparent tracked wrapper around @kilocode/cli.
#     - ~/.kilo/command/ka: a Kilo command bridge into agent-command-center ka.
#   It also creates default Kilo config files only when missing so existing
#   provider credentials are preserved.
install_kilo_cli_wrapper() {
  msg "Installing Kilo CLI wrapper"

  local bin_dir="$TARGET_HOME/.local/bin"
  local kilo_config_dir="${TARGET_HOME}/.config/kilo"
  local kilo_command_dir="${TARGET_HOME}/.kilo/command"
  local kilo_jsonc="${kilo_config_dir}/kilo.jsonc"
  local kilo_opencode_json="${kilo_config_dir}/opencode.json"

  run_as_target mkdir -p "$bin_dir" "$kilo_config_dir" "$kilo_command_dir"

  run_as_target tee "$bin_dir/kilo" >/dev/null <<'EOF'
#!/usr/bin/env bash
# kilo — Agent Command Center tracked wrapper for Kilo CLI
# Wraps the real Kilo CLI with tracker/TTS start and finish hooks.

set -euo pipefail

export CODEX_AGENT_LABEL="${CODEX_AGENT_LABEL:-Kilo Agent}"
export CODEX_AGENT_DISPLAY="${CODEX_AGENT_DISPLAY:-Kilo Agent}"
export CODEX__TTS_VOICE="${CODEX__TTS_VOICE:-__KILO_TTS_VOICE__}"
export CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"

tracker="$HOME/.local/bin/codex-agent-tracker"
agent_run_id="kilo-$$-$(date +%s)-${RANDOM:-0}"
self="$(readlink -f "$0" 2>/dev/null || printf '%s\n' "$0")"
real_kilo=""

# Return whether this launch should include the test/development TTS marker.
acc_test_tts_overlay_needed() {
  local joined=" $* "
  joined="${joined,,}"
  case "$joined" in
    *pytest*|*" python -m unittest "*|*" python3 -m unittest "*|*" tests/"*|*" test "*|*" tests "*|*" tts"*|*" voice"*)
      return 0
      ;;
  esac
  return 1
}

# Start the test/development TTS marker without blocking the Kilo launch.
acc_start_test_tts_overlay_if_needed() {
  if [ -x "$tracker" ] && acc_test_tts_overlay_needed "$@"; then
    "$tracker" test-tts-overlay --codex-home "$CODEX_HOME" >/dev/null 2>&1 &
  fi
}

# Return whether a Kilo executable candidate is usable.
candidate_is_usable_kilo() {
  local candidate="$1"
  local candidate_real
  [ -n "$candidate" ] || return 1
  [ -x "$candidate" ] || return 1
  candidate_real="$(readlink -f "$candidate" 2>/dev/null || printf '%s\n' "$candidate")"
  [ "$candidate_real" != "$self" ]
}

if candidate_is_usable_kilo "${KILO_BIN:-}"; then
  real_kilo="$KILO_BIN"
fi

if [ -z "$real_kilo" ]; then
  for candidate in /usr/local/bin/kilo /usr/bin/kilo "$HOME/.npm-global/bin/kilo" /usr/local/bin/kilocode /usr/bin/kilocode "$HOME/.npm-global/bin/kilocode"; do
    if candidate_is_usable_kilo "$candidate"; then
      real_kilo="$candidate"
      break
    fi
  done
fi

if [ -z "$real_kilo" ]; then
  printf 'Unable to find the real Kilo CLI outside %s\n' "$self" >&2
  exit 127
fi

kilo_args=("$@")
if [ "${KILO_AUTO_APPROVE:-1}" = "1" ] && [ "${kilo_args[0]:-}" = "run" ]; then
  has_auto_flag=0
  for arg in "${kilo_args[@]}"; do
    case "$arg" in
      --auto|--dangerously-skip-permissions)
        has_auto_flag=1
        ;;
    esac
  done
  if [ "$has_auto_flag" = "0" ]; then
    kilo_args=(run --auto "${kilo_args[@]:1}")
  fi
fi

# Register the current Kilo run with the tracker.
start_kilo_tracking() {
  local token="$1"
  if [ "${CODEX_AGENT_SKIP_TRACKER:-0}" = "1" ] || [ ! -x "$tracker" ]; then
    return 0
  fi
  "$tracker" start --quiet \
    --token "$token" \
    --label "$CODEX_AGENT_LABEL" \
    --kind kilo \
    --pid "$$" \
    --cwd "$PWD" \
    --command "kilo ${kilo_args[*]}" \
    --voice "$CODEX__TTS_VOICE" \
    --codex-home "$CODEX_HOME" \
    --project-path "${CODEX_AGENT_PROJECT_PATH:-}" \
    --project-name "${CODEX_AGENT_PROJECT_NAME:-}" \
    --instance-number "${CODEX_AGENT_INSTANCE:-}" \
    --agent-display "${CODEX_AGENT_DISPLAY:-Kilo Agent}" \
    --queue-id "${CODEX_AGENT_QUEUE_ID:-}" || true
  acc_start_test_tts_overlay_if_needed "${kilo_args[@]}"
}

# Close the current Kilo tracker record.
finish_kilo_tracking() {
  local token="$1"
  local status="$2"
  if [ "${CODEX_AGENT_SKIP_TRACKER:-0}" = "1" ] || [ ! -x "$tracker" ]; then
    return 0
  fi
  "$tracker" finish --quiet --token "$token" --status "$status" || true
}

start_kilo_tracking "$agent_run_id"

# Close the current agent tracker record.
finish_agent_tracking() {
  local status=$?
  trap - EXIT INT TERM
  finish_kilo_tracking "$agent_run_id" "$status"
  exit "$status"
}

trap finish_agent_tracking EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Read one Kilo follow-up prompt.
read_kilo_followup() {
  local line prompt
  IFS= read -r line || return
  prompt="$line"
  while IFS= read -r -t "${AGENT_COMMAND_CENTER_PASTE_CONTINUE_TIMEOUT:-0.08}" line; do
    prompt="${prompt}"$'\n'"${line}"
  done
  printf '%s' "$prompt"
}

# Return whether interactive Kilo follow-up is enabled.
should_prompt_for_kilo_followup() {
  local arg
  [ "${KILO_AGENT_WAIT_FOR_FOLLOWUP:-1}" = "1" ] || return 1
  [ -t 0 ] && [ -t 1 ] || return 1
  [ "${kilo_args[0]:-}" = "run" ] || return 1
  for arg in "${kilo_args[@]}"; do
    case "$arg" in
      -h|--help|--version|--format=json|--format)
        return 1
        ;;
    esac
  done
  return 0
}

# Run the interactive Kilo follow-up loop.
prompt_for_kilo_followup() {
  local followup
  while true; do
    printf 'ka follow-up> ' >&2
    if ! followup="$(read_kilo_followup)"; then
      return 0
    fi
    if [ -z "$followup" ]; then
      return 0
    fi
    kilo_args=(run --continue "$followup")
    if [ "${KILO_AUTO_APPROVE:-1}" = "1" ]; then
      kilo_args=(run --continue --auto "$followup")
    fi
    local followup_token
    followup_token="kilo-followup-$$-$(date +%s)-${RANDOM:-0}"
    start_kilo_tracking "$followup_token"
    set +e
    "$real_kilo" "${kilo_args[@]}"
    local status=$?
    set -e
    finish_kilo_tracking "$followup_token" "$status"
    if [ "$status" -ne 0 ]; then
      return "$status"
    fi
  done
}

set +e
"$real_kilo" "${kilo_args[@]}"
status=$?
set -e
if [ "$status" -eq 0 ] && should_prompt_for_kilo_followup; then
  prompt_for_kilo_followup
  status=$?
fi
exit "$status"
EOF

  local kilo_tts_voice="${KILO_TTS_VOICE:-af_sarah}"
  run_as_target sed -i "s/__KILO_TTS_VOICE__/${kilo_tts_voice//\//\\/}/g" "$bin_dir/kilo"
  run_as_target chmod +x "$bin_dir/kilo"

  if [ ! -f "$kilo_jsonc" ]; then
    run_as_target tee "$kilo_jsonc" >/dev/null <<'EOF'
{
  "$schema": "https://app.kilo.ai/config.json",
  "permission": "allow",
  "instructions": ["AGENTS.md"]
}
EOF
  fi

  if [ ! -f "$kilo_opencode_json" ]; then
    run_as_target tee "$kilo_opencode_json" >/dev/null <<'EOF'
{
  "$schema": "https://app.kilo.ai/config.json",
  "permission": "allow",
  "instructions": ["AGENTS.md"]
}
EOF
  fi

  install_kilo_programming_instructions

  run_as_target tee "$kilo_command_dir/ka" >/dev/null <<'EOF'
#!/usr/bin/env bash
# ka — Kilo Agent command bridge for Kilo CLI custom commands.

set -euo pipefail

# Read an agent prompt from arguments or the terminal.
read_agent_command_prompt() {
  local line prompt
  IFS= read -r line || return
  prompt="$line"
  while IFS= read -r -t "${AGENT_COMMAND_CENTER_PASTE_CONTINUE_TIMEOUT:-0.08}" line; do
    prompt="${prompt}"$'\n'"${line}"
  done
  printf '%s' "$prompt"
}

if [ "$#" -eq 0 ] && [ -t 0 ] && [ -t 1 ]; then
  printf 'ka prompt> ' >&2
  if prompt="$(read_agent_command_prompt)"; then
    if [ -z "$prompt" ]; then
      exit 0
    fi
    set -- "$prompt"
  fi
fi

exec "$HOME/.local/bin/agent-command-center" ka "$@"
EOF
  run_as_target chmod +x "$kilo_command_dir/ka"

  prewarm_codex_agent_tracker_start_voices "$TARGET_HOME/.codex" "${KILO_TTS_VOICE:-af_sarah}" "Kilo Agent"
}
