#!/usr/bin/env bash
# qwen_terminal.sh — Qwen agent terminal state management and follow-up input handling
#
# Components:
#   - reset_qwen_terminal_modes(): Reset terminal to clean state (colors, cursor, mouse).
#   - drain_qwen_terminal_input(): Drain any pending terminal input.
#   - restore_qwen_terminal(): Full terminal restoration after agent run.
#   - sanitize_qwen_followup(value): Strip ANSI escape sequences from follow-up text.
#   - consume_qwen_escape_sequence(): Consume a single CSI or OSC escape sequence.
#   - append_qwen_followup_char(ch): Append a character to the global $followup variable.
#   - read_qwen_followup(): Interactive follow-up input reader with escape handling.
#
# Dependencies:
#   - No external dependencies; pure bash terminal I/O.
#   - Requires global variable 'followup' for append/read operations.

# ── Terminal mode reset ──────────────────────────────────────────────────────

# reset_qwen_terminal_modes — Reset terminal to clean state.
#   Sets normal attributes, shows cursor, enables mouse tracking modes 0/1/2/3/4/6,
#   disables bracketed paste (mode 2004), and resets alternate screen.
reset_qwen_terminal_modes() {
  printf '\033[0m\033[?25h\033[?1l\033[?7h\033[?12l\033[?1000l\033[?1002l\033[?1003l\033[?1004l\033[?1006l\033[?2004l\033[>4;0m\033[<u\033[<u\033[=0u' >&2
}

# ── Terminal input draining ──────────────────────────────────────────────────

# drain_qwen_terminal_input — Drain any pending terminal input.
#   Temporarily disables canonical mode and reads all available characters.
drain_qwen_terminal_input() {
  local old_stty junk
  old_stty="$(stty -g 2>/dev/null || true)"
  stty -icanon min 0 time 0 2>/dev/null || true
  while IFS= read -r -s -n 1 -t 0.02 junk; do
    :
  done
  if [ -n "$old_stty" ]; then
    stty "$old_stty" 2>/dev/null || true
  fi
}

# ── Terminal restoration ─────────────────────────────────────────────────────

# restore_qwen_terminal — Full terminal restoration after agent run.
#   Restores sane terminal settings, resets modes, drains input, and prints newline.
restore_qwen_terminal() {
  stty sane 2>/dev/null || true
  reset_qwen_terminal_modes
  drain_qwen_terminal_input
  stty sane 2>/dev/null || true
  printf '\r\n' >&2
}

# ── Follow-up text sanitization ──────────────────────────────────────────────

# sanitize_qwen_followup VALUE — Strip ANSI escape sequences from follow-up text.
#   Removes CSI, OSC, and raw ESC sequences from the input string.
#   Args:
#     $1: Raw follow-up text potentially containing escape sequences.
#   Returns:
#     Sanitized text via stdout (no trailing newline).
sanitize_qwen_followup() {
  local value="$1"
  local esc=$'\033'
  local csi="${esc}["
  local osc="${esc}]"
  local csi_re='^[0-?]*[ -/]*[@-~](.*)$'
  while [[ "$value" == *"$csi"* ]]; do
    local prefix="${value%%"$csi"*}"
    local rest="${value#*"$csi"}"
    if [[ "$rest" =~ $csi_re ]]; then
      value="${prefix}${BASH_REMATCH[1]}"
    else
      value="$prefix"
    fi
  done
  while [[ "$value" == *"$osc"* ]]; do
    local prefix="${value%%"$osc"*}"
    local rest="${value#*"$osc"}"
    if [[ "$rest" == *$'\a'* ]]; then
      value="${prefix}${rest#*$'\a'}"
    elif [[ "$rest" == *"${esc}\\\\"* ]]; then
      value="${prefix}${rest#*"${esc}\\\\"}"
    else
      value="$prefix"
    fi
  done
  while [[ "$value" == *"$esc"* ]]; do
    local prefix="${value%%"$esc"*}"
    local rest="${value#*"$esc"}"
    if [ -n "$rest" ]; then
      rest="${rest#?}"
    fi
    value="${prefix}${rest}"
  done
  printf '%s' "$value"
}

# ── Escape sequence consumption ──────────────────────────────────────────────

# consume_qwen_escape_sequence — Consume a single CSI or OSC escape sequence.
#   Reads characters until the sequence is complete (CSI ends with [@-~], OSC ends with BEL).
consume_qwen_escape_sequence() {
  local ch
  IFS= read -r -s -N 1 -t 0.02 ch || return 0
  case "$ch" in
    '[')
      while IFS= read -r -s -N 1 -t 0.02 ch; do
        case "$ch" in
          [@-~]) break ;;
        esac
      done
      ;;
    ']')
      while IFS= read -r -s -N 1 -t 0.02 ch; do
        if [ "$ch" = $'\a' ]; then
          break
        fi
        if [ "$ch" = $'\033' ]; then
          IFS= read -r -s -N 1 -t 0.02 ch || break
          [ "$ch" = "\\\\" ] && break
        fi
      done
      ;;
  esac
}

# ── Follow-up character handling ─────────────────────────────────────────────

# append_qwen_followup_char CH — Append a character to the global $followup variable.
#   Handles backspace, escape sequences (via consume_qwen_escape_sequence), tab, and printable chars.
#   Args:
#     $1: Character to append.
append_qwen_followup_char() {
  local ch="$1"
  case "$ch" in
    $'\177'|$'\b')
      if [ -n "$followup" ]; then
        followup="${followup%?}"
        printf '\b \b' >&2
      fi
      ;;
    $'\033')
      consume_qwen_escape_sequence
      ;;
    $'\t')
      followup="${followup} "
      printf ' ' >&2
      ;;
    *)
      if [[ "$ch" == [[:print:]] ]]; then
        followup="${followup}${ch}"
        printf '%s' "$ch" >&2
      fi
      ;;
  esac
}

# ── Interactive follow-up reader ─────────────────────────────────────────────

# read_qwen_followup — Time-limited interactive follow-up input reader.
#   Reads characters from stdin, handles escape sequences, backspace, and
#   pasted multi-line input, then returns the sanitized result via stdout.
#   Returns:
#     0 on success (follow-up text available), 1 if timeout with no input.
read_qwen_followup() {
  local old_stty ch next_ch followup read_status deadline now_seconds timeout_arg

  old_stty="$(stty -g 2>/dev/null || true)"
  followup=""
  deadline=$(( $(date +%s) + ${QWEN_CODEX_FOLLOWUP_TIMEOUT:-30} ))
  stty -echo -icanon min 1 time 0 2>/dev/null || true

  while true; do
    now_seconds=$(date +%s)
    if [ "$now_seconds" -ge "$deadline" ]; then
      read_status=1
      break
    fi
    timeout_arg=$(( deadline - now_seconds ))
    if ! IFS= read -r -s -N 1 -t "$timeout_arg" ch; then
      read_status=1
      break
    fi
    case "$ch" in
      $'\r'|$'\n')
        if IFS= read -r -s -N 1 -t "${QWEN_CODEX_PASTE_CONTINUE_TIMEOUT:-0.08}" next_ch; then
          followup="${followup}"$'\n'
          printf '\n' >&2
          case "$next_ch" in
            $'\r'|$'\n')
              followup="${followup}"$'\n'
              printf '\n' >&2
              ;;
            *)
              append_qwen_followup_char "$next_ch"
              ;;
          esac
          continue
        fi
        printf '\n' >&2
        break
        ;;
      *)
        append_qwen_followup_char "$ch"
        ;;
    esac
  done

  read_status="${read_status:-0}"
  if [ -n "$old_stty" ]; then
    stty "$old_stty" 2>/dev/null || true
  else
    stty sane 2>/dev/null || true
  fi

  if [ "$read_status" -ne 0 ] && [ -z "$followup" ]; then
    return "$read_status"
  fi
  sanitize_qwen_followup "$followup"
}
