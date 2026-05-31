#!/usr/bin/env python3
"""
wrapper_template.py — Generate qwen wrapper bash script content.

Components:
  - log(level, msg): Timestamped logging helper (prints to stderr).
  - validate_count(count): Ensure wrapper count is at least 1.
  - generate_wrapper_body(index, codex_home, npm_prefix, model, local_provider, voice, reasoning_effort):
    Create the bash script content for a single qwen wrapper.

Each generated wrapper sets CODEX_* env vars then execs the real codex binary,
with agent tracking, LM Studio server management, and terminal follow-up support.

Usage:
    from scripts.wrapper_template import generate_wrapper_body
    
    body = generate_wrapper_body(
        index=1,
        codex_home="/home/mk/.codex-qwen",
        npm_prefix="/home/mk/.local/codex-qwen",
        model="unsloth/qwen3.6-35b-a3b",
        local_provider="lmstudio",
        voice="af_heart",
        reasoning_effort="high",
    )
"""

import sys


# ── Logging helper ───────────────────────────────────────────────────────────

def log(level: str, msg: str) -> None:
    """Print a timestamped log message to stderr.

    Args:
        level: Log level string (info, warn, error).
        msg: Message text.
    """
    print(f"[{level.upper()}] {msg}", file=sys.stderr)


# ── Validation ───────────────────────────────────────────────────────────────

def validate_count(count: int) -> int:
    """Ensure wrapper count is at least 1.

    Args:
        count: Requested number of wrappers.

    Returns:
        The validated count (minimum 1).
    """
    if count < 1:
        log("warn", f"Wrapper count {count} is less than 1, defaulting to 1")
        return 1
    return count


# ── Wrapper body generation ─────────────────────────────────────────────────

def generate_wrapper_body(
    index: int,
    codex_home: str,
    npm_prefix: str,
    model: str,
    local_provider: str,
    voice: str,
    reasoning_effort: str,
) -> str:
    """Generate the bash script content for a single qwen wrapper.

    Args:
        index: Wrapper number (1-based).
        codex_home: Path to Codex config directory.
        npm_prefix: NPM prefix path for codex binary.
        model: Model identifier string.
        local_provider: OSS provider name.
        voice: TTS voice id.
        reasoning_effort: Reasoning effort level.

    Returns:
        The complete bash script content as a string.
    """
    # Use double backslashes for Python 3.12+ compatibility (AGENTS.md fix)
    return (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "\n"
        f'export CODEX_HOME="{codex_home}"\n'
        f'export CODEX_AGENT_LABEL="Local {index}"\n'
        f'export CODEX__TTS_VOICE="{voice}"\n'
        f'export CODEX_AGENT_LMSTUDIO_MODEL="{model}"\n'
        'tracker="$HOME/.local/bin/codex-agent-tracker"\n'
        f'agent_run_id="qwen{index}-$$-$(date +%s)-${{RANDOM:-0}}"\n'
        "tracking_active=0\n"
        "\n"
        "start_agent_tracking() {\n"
        '  if [ -x "$tracker" ]; then\n'
        '    "$tracker" start --quiet --token "$agent_run_id" \\\n'
        '      --label "$CODEX_AGENT_LABEL" --kind qwen --pid "$$" --cwd "$PWD" \\\n'
        f'      --command "qwen{index} $*" --voice "$CODEX__TTS_VOICE" \\\n'
        '      --codex-home "$CODEX_HOME" \\\n'
        '      --lmstudio-model "$CODEX_AGENT_LMSTUDIO_MODEL" \\\n'
        '      --project-path "${CODEX_AGENT_PROJECT_PATH:-}" \\\n'
        '      --project-name "${CODEX_AGENT_PROJECT_NAME:-}" \\\n'
        '      --workspace "${CODEX_AGENT_WORKSPACE:-}" \\\n'
        '      --instance-number "${CODEX_AGENT_INSTANCE:-}" \\\n'
        '      --agent-display "${CODEX_AGENT_DISPLAY:-Local}" \\\n'
        '      --queue-id "${CODEX_AGENT_QUEUE_ID:-}" || true\n'
        "    tracking_active=1\n"
        "  fi\n"
        "}\n"
        "\n"
        "finish_agent_tracking() {\n"
        '  local status="${1:-$?}"\n'
        "  trap - EXIT INT TERM\n"
        '  if [ "$tracking_active" = "1" ] && [ -x "$tracker" ]; then\n'
        '    "$tracker" finish --quiet --token "$agent_run_id" --status "$status" || true\n'
        "    tracking_active=0\n"
        "  fi\n"
        "}\n"
        "\n"
        "should_prompt_for_followup() {\n"
        "  local arg\n"
        '  for arg in "$@"; do\n'
        '    case "$arg" in\n'
        "      -h|--help|-V|--version)\n"
        "        return 1\n"
        "        ;;\n"
        "    esac\n"
        "  done\n"
        "  return 0\n"
        "}\n"
        "\n"
        'trap \'status=$?; finish_agent_tracking "$status"; exit "$status"\' EXIT\n'
        "trap ':' INT\n"
        "trap 'exit 143' TERM\n"
        "\n"
        "ensure_lmstudio_server() {\n"
        "  export PATH=\"$HOME/.lmstudio/bin:$HOME/.local/bin:$PATH\"\n"
        "  local lms_cli=\"$HOME/.lmstudio/bin/lms\"\n"
        '  if [ ! -x "$lms_cli" ]; then\n'
        '    lms_cli="$(command -v lms || true)"\n'
        "  fi\n"
        '  if [ -z "$lms_cli" ]; then\n'
        "    return 0\n"
        "  fi\n"
        '  if "$lms_cli" server status 2>/dev/null | grep -qi \'not running\'; then\n'
        '    systemctl --user start lmstudio-serve.service >/dev/null 2>&1 || "$lms_cli" server start >/dev/null 2>&1 || true\n'
        "  fi\n"
        "}\n"
        "\n"
        "ensure_lmstudio_server\n"
        "\n"
        "run_qwen_codex() {\n"
        "  start_agent_tracking\n"
        "  set +e\n"
        "  (\n"
        "    trap - INT\n"
        f'    exec "{npm_prefix}/bin/codex" \\\n'
        "      --oss \\\n"
        '      --local-provider "' + local_provider + '" \\\n'
        "      --profile qwen \\\n"
        '      -m "' + model + '" \\\n'
        f'      -c model_reasoning_effort="{reasoning_effort}" \\\n'
        "      --disable multi_agent \\\n"
        "      --yolo \\\n"
        '      "$@"\n'
        "  )\n"
        "  local status=$?\n"
        '  finish_agent_tracking "$status"\n'
        '  return "$status"\n'
        "}\n"
        "\n"
        "set +e\n"
        'run_qwen_codex "$@"\n'
        "status=$?\n"
        "set -e\n"
        "\n"
        "reset_qwen_terminal_modes() {\n"
        "  printf '\\033[0m\\033[?25h\\033[?1l\\033[?7h\\033[?12l\\033[?1000l\\033[?1002l\\033[?1003l\\033[?1004l\\033[?1006l\\033[?2004l\\033[>4;0m\\033[<u\\033[<u\\033[=0u' >&2\n"
        "}\n"
        "\n"
        "drain_qwen_terminal_input() {\n"
        "  local old_stty junk\n"
        '  old_stty="$(stty -g 2>/dev/null || true)"\n'
        '  stty -icanon min 0 time 0 2>/dev/null || true\n'
        '  while IFS= read -r -s -n 1 -t 0.02 junk; do\n'
        "    :\n"
        "  done\n"
        '  if [ -n "$old_stty" ]; then\n'
        '    stty "$old_stty" 2>/dev/null || true\n'
        "  fi\n"
        "}\n"
        "\n"
        "restore_qwen_terminal() {\n"
        '  stty sane 2>/dev/null || true\n'
        "  reset_qwen_terminal_modes\n"
        "  drain_qwen_terminal_input\n"
        '  stty sane 2>/dev/null || true\n'
        "  printf '\\r\\n' >&2\n"
        "}\n"
        "\n"
        "sanitize_qwen_followup() {\n"
        '  local value="$1"\n'
        "  local esc=$'\\033'\n"
        '  local csi="${esc}["\n'
        '  local osc="${esc}]"\n'
        "  local csi_re='^[0-?]*[ -/]*[@-~](.*)$'\n"
        '  while [[ "$value" == *\"$csi\"* ]]; do\n'
        '    local prefix="${value%%"$csi"*}"\n'
        '    local rest="${value#*"$csi"}"\n'
        '    if [[ "$rest" =~ $csi_re ]]; then\n'
        '      value="${prefix}${BASH_REMATCH[1]}"\n'
        "    else\n"
        '      value="$prefix"\n'
        "    fi\n"
        "  done\n"
        '  while [[ "$value" == *\"$osc\"* ]]; do\n'
        '    local prefix="${value%%"$osc"*}"\n'
        '    local rest="${value#*"$osc"}"\n'
        "    if [[ \"$rest\" == *$'\\a'* ]]; then\n"
        '      value="${prefix}${rest#*$\'\\a\'}"\n'
        '    elif [[ "$rest" == *"${esc}\\\\\\\\"* ]]; then\n'
        '      value="${prefix}${rest#*"${esc}\\\\\\\\"}"\n'
        "    else\n"
        '      value="$prefix"\n'
        "    fi\n"
        "  done\n"
        '  while [[ "$value" == *\"$esc\"* ]]; do\n'
        '    local prefix="${value%%"$esc"*}"\n'
        '    local rest="${value#*"$esc"}"\n'
        "    if [ -n \"$rest\" ]; then\n"
        '      rest="${rest#?}"\n'
        "    fi\n"
        '    value="${prefix}${rest}"\n'
        "  done\n"
        "  printf '%s' \"$value\"\n"
        "}\n"
        "\n"
        "consume_qwen_escape_sequence() {\n"
        "  local ch\n"
        '  IFS= read -r -s -N 1 -t 0.02 ch || return 0\n'
        '  case "$ch" in\n'
        "    '[')\n"
        '      while IFS= read -r -s -N 1 -t 0.02 ch; do\n'
        '        case "$ch" in\n'
        "          [@-~]) break ;;\n"
        "        esac\n"
        "      done\n"
        "      ;;\n"
        "    ']')\n"
        '      while IFS= read -r -s -N 1 -t 0.02 ch; do\n'
        "        if [ \"$ch\" = $'\\a' ]; then\n"
        "          break\n"
        "        fi\n"
        "        if [ \"$ch\" = $'\\033' ]; then\n"
        '          IFS= read -r -s -N 1 -t 0.02 ch || break\n'
        '          [ "$ch" = "\\\\" ] && break\n'
        "        fi\n"
        "      done\n"
        "      ;;\n"
        "  esac\n"
        "}\n"
        "\n"
        'append_qwen_followup_char() {\n'
        '  local ch="$1"\n'
        '  case "$ch" in\n'
        "    $'\\177'|$'\\b')\n"
        '      if [ -n "$followup" ]; then\n'
        '        followup="${followup%?}"\n'
        "        printf '\\b \\b' >&2\n"
        "      fi\n"
        "      ;;\n"
        "    $'\\033')\n"
        '      consume_qwen_escape_sequence\n'
        "      ;;\n"
        "    $'\\t')\n"
        '      followup="${followup} "\n'
        "      printf ' ' >&2\n"
        '      ;;\n'
        '    *)\n'
        '      if [[ "$ch" == [[:print:]] ]]; then\n'
        '        followup="${followup}${ch}"\n'
        '        printf \'%s\' "$ch" >&2\n'
        '      fi\n'
        '      ;;\n'
        '  esac\n'
        '}\n'
        '\n'
        'read_qwen_followup() {\n'
        '  local old_stty ch next_ch followup read_status deadline now_seconds timeout_arg\n'
        '  old_stty="$(stty -g 2>/dev/null || true)"\n'
        '  followup=""\n'
        '  deadline=$(( $(date +%s) + ${QWEN_CODEX_FOLLOWUP_TIMEOUT:-30} ))\n'
        '  stty -echo -icanon min 1 time 0 2>/dev/null || true\n'
        '  while true; do\n'
        '    now_seconds=$(date +%s)\n'
        '    if [ "$now_seconds" -ge "$deadline" ]; then\n'
        '      read_status=1\n'
        '      break\n'
        '    fi\n'
        '    timeout_arg=$(( deadline - now_seconds ))\n'
        '    if ! IFS= read -r -s -N 1 -t "$timeout_arg" ch; then\n'
        '      read_status=1\n'
        '      break\n'
        '    fi\n'
        '    case "$ch" in\n'
        "      $'\\r'|$'\\n')\n"
        '        if IFS= read -r -s -N 1 -t "${QWEN_CODEX_PASTE_CONTINUE_TIMEOUT:-0.08}" next_ch; then\n'
        '          followup="${followup}"$\'\\n\'\n'
        "          printf '\\n' >&2\n"
        '          case "$next_ch" in\n'
        "            $'\\r'|$'\\n')\n"
        '              followup="${followup}"$\'\\n\'\n'
        "              printf '\\n' >&2\n"
        '              ;;\n'
        '            *)\n'
        '              append_qwen_followup_char "$next_ch"\n'
        '              ;;\n'
        '          esac\n'
        '          continue\n'
        '        fi\n'
        "        printf '\\n' >&2\n"
        '        break\n'
        '        ;;\n'
        '      *)\n'
        '        append_qwen_followup_char "$ch"\n'
        '        ;;\n'
        '    esac\n'
        '  done\n'
        '  read_status="${read_status:-0}"\n'
        '  if [ -n "$old_stty" ]; then\n'
        '    stty "$old_stty" 2>/dev/null || true\n'
        '  else\n'
        '    stty sane 2>/dev/null || true\n'
        '  fi\n'
        '  if [ "$read_status" -ne 0 ] && [ -z "$followup" ]; then\n'
        '    return "$read_status"\n'
        '  fi\n'
        '  sanitize_qwen_followup "$followup"\n'
        '}\n'
        '\n'
        'if should_prompt_for_followup "$@" && [ "${QWEN_CODEX_WAIT_FOR_FOLLOWUP:-1}" = "1" ] && [ -n "${CODEX_AGENT_QUEUE_ID:-}" ] && [ -t 0 ] && [ -t 1 ] && [ -x "$tracker" ]; then\n'
        '  session_id="$("$tracker" latest-session-id --kind qwen --cwd "$PWD" --codex-home "$CODEX_HOME" 2>/dev/null || true)"\n'
        '  if [ -n "$session_id" ]; then\n'
        "    restore_qwen_terminal\n"
        "    printf '\\nType a prompt to continue this Local session. Empty input exits.\\n' >&2\n"
        "    printf 'qwen follow-up> ' >&2\n"
        '    if followup="$(read_qwen_followup)"; then\n'
        "      reset_qwen_terminal_modes\n"
        "      drain_qwen_terminal_input\n"
        '      if [ -n "$followup" ]; then\n'
        '        exec "$tracker" qr --session-id "$session_id" "$followup"\n'
        "      fi\n"
        "    fi\n"
        "  fi\n"
        "fi\n"
        "\n"
        'exit "$status"\n'
    )
