#!/usr/bin/env bash
# qwen_terminal.sh — Terminal state restoration helpers for Codex provider wrappers
#
# Components:
#   - reset_qwen_terminal_modes(): Reset terminal to clean state (colors, cursor, mouse).
#   - drain_qwen_terminal_input(): Drain any pending terminal input.
#   - restore_qwen_terminal(): Full terminal restoration after agent run.

# ── Terminal mode reset ──────────────────────────────────────────────────────

# reset_qwen_terminal_modes — Reset terminal to clean state.
#   Sets normal attributes, shows cursor, disables mouse tracking modes,
#   disables bracketed paste (mode 2004), and resets keyboard protocol modes.
# Parameters: none.
# Returns: 0 after writing terminal reset sequences to stderr.
reset_qwen_terminal_modes() {
  printf '\033[0m\033[?25h\033[?1l\033[?7h\033[?12l\033[?1000l\033[?1002l\033[?1003l\033[?1004l\033[?1006l\033[?2004l\033[>4;0m\033[<u\033[<u\033[=0u' >&2
}

# ── Terminal input draining ──────────────────────────────────────────────────

# drain_qwen_terminal_input — Drain any pending terminal input.
#   Temporarily disables canonical mode and reads all available characters.
# Parameters: none.
# Returns: 0 after draining pending TTY bytes.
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
# Parameters: none.
# Returns: 0 after restoring TTY modes.
restore_qwen_terminal() {
  stty sane 2>/dev/null || true
  reset_qwen_terminal_modes
  drain_qwen_terminal_input
  stty sane 2>/dev/null || true
  printf '\r\n' >&2
}
