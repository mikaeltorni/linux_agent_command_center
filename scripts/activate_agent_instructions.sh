#!/usr/bin/env bash
# activate_agent_instructions.sh — Detect agent env vars and merge programming.md
#   into the project's AGENTS.md, auto-committing when changes occur.
#
# Components:
#   - detect_active_agents(): Check which of QA/CA/QR/CR/KA/FLA/FR/QWEN/CODEX are set.
#   - needs_merge(): Compare current AGENTS.md against a proposed merge.
#   - perform_merge(): Merge programming.md sections into AGENTS.md.
#   - auto_commit(): Stage and commit changes with a descriptive message.
#   - main(): Orchestrate the full activation flow.
#
# Usage:
#   export CODEX=1; bash scripts/activate_agent_instructions.sh
#   export QA=1 CA=1; bash scripts/activate_agent_instructions.sh

set -euo pipefail

# ── Resolve directories ──────────────────────────────────────────────────────

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -n "${PROJECT_PATH:-}" ]; then
  PROJECT_ROOT="$(cd "$PROJECT_PATH" && pwd)"
else
  PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
fi

# ── Source of truth: cloned repos (set by install.sh) ────────────────────────
# These are populated during installation from the target system's env vars.
PROGRAMMING_PROMPTS_DIR="${PROGRAMMING_PROMPTS_DIR:-${TARGET_HOME:-$HOME}/projects/programming_prompts}"
AGENT_COMMAND_CENTER_DIR="${AGENT_COMMAND_CENTER_DIR:-${TARGET_HOME:-$HOME}/projects/agent_command_center}"

# ── Resolve PROGRAMMING_MD (source of truth) ────────────────────────────────
# Priority: explicit env var > cloned programming_prompts > agent_command_center AGENTS.md > local AGENTS.md
PROGRAMMING_MD="${PROGRAMMING_MD:-${AGENT_COMMAND_CENTER_PROGRAMMING_MD:-}}"
if [ -z "$PROGRAMMING_MD" ] && [ -f "$PROGRAMMING_PROMPTS_DIR/programming.md" ]; then
  PROGRAMMING_MD="$PROGRAMMING_PROMPTS_DIR/programming.md"
elif [ -z "$PROGRAMMING_MD" ] && [ -f "$AGENT_COMMAND_CENTER_DIR/AGENTS.md" ]; then
  PROGRAMMING_MD="$AGENT_COMMAND_CENTER_DIR/AGENTS.md"
fi

AGENTS_MD="${AGENTS_MD:-$PROJECT_ROOT/AGENTS.md}"
PROGRAMMING_BLOCK_BEGIN="<!-- BEGIN programming.md auto-merge -->"
PROGRAMMING_BLOCK_END="<!-- END programming.md auto-merge -->"

# ── Agent env var mapping ────────────────────────────────────────────────────

declare -A AGENT_MAP=(
  [QA]="Quality Assurance"
  [CA]="Code Assistant"
  [QR]="Quick Review"
  [CR]="Code Review"
  [KA]="Kilo Agent"
  [FLA]="FreeLLMAPI Agent"
  [FR]="FreeLLMAPI Resume"
  [QWEN]="Qwen Agent"
  [CODEX]="Codex Agent"
)

# ── Logging helpers ──────────────────────────────────────────────────────────

log_info()  { printf "[activate] INFO:  %s\n" "$*"; }
log_warn()  { printf "[activate] WARN:  %s\n" "$*" >&2; }
log_error() { printf "[activate] ERROR: %s\n" "$*" >&2; }

# ── Detect active agents ─────────────────────────────────────────────────────

detect_active_agents() {
  local -a active=()
  for var in "${!AGENT_MAP[@]}"; do
    if [ "${!var:-}" = "1" ] || [ "${!var:-}" != "" ]; then
      active+=("$var")
    fi
  done
  printf '%s\n' "${active[@]}"
}

# ── Check if programming.md exists ───────────────────────────────────────────

check_programming_md() {
  if [ ! -f "$PROGRAMMING_MD" ]; then
    log_error "programming.md not found at $PROGRAMMING_MD"
    return 1
  fi
}

# ── Extract the Agent Environment Variable Activation section from programming.md ──

extract_activation_section() {
  local in_section=0
  local -a lines=()
  while IFS= read -r line; do
    if [[ "$line" =~ ^##\ Agent\ Environment\ Variable ]]; then
      in_section=1
    fi
    if [ $in_section -eq 1 ]; then
      lines+=("$line")
    fi
  done < "$PROGRAMMING_MD"

  # If no section found, return the full file as fallback
  if [ ${#lines[@]} -eq 0 ]; then
    cat "$PROGRAMMING_MD"
  else
    printf '%s\n' "${lines[@]}"
  fi
}

build_programming_block() {
  cat "$PROGRAMMING_MD"
}

has_legacy_programming_markers() {
  [ -f "$AGENTS_MD" ] \
    && grep -qF "$PROGRAMMING_BLOCK_BEGIN" "$AGENTS_MD" \
    && grep -qF "$PROGRAMMING_BLOCK_END" "$AGENTS_MD"
}

has_main_programming_guidelines() {
  [ -f "$AGENTS_MD" ] && grep -q "## THE MAIN AGENTIC WORK LOOP" "$AGENTS_MD"
}

# ── Check if AGENTS.md needs merging ─────────────────────────────────────────

needs_merge() {
  # If AGENTS.md doesn't exist, merge is needed
  if [ ! -f "$AGENTS_MD" ]; then
    return 0
  fi

  if has_legacy_programming_markers; then
    log_info "Legacy programming.md merge markers found — cleanup required."
    return 0
  fi

  if ! has_main_programming_guidelines; then
    log_info "Main programming guidelines not found in AGENTS.md — merge required."
    return 0
  fi

  log_info "Main programming guidelines already present in AGENTS.md — no merge needed."
  return 1

  # Check if the activation section already exists in AGENTS.md
  if grep -q "## Agent Environment Variable Activation" "$AGENTS_MD"; then
    # Section exists — check if it matches programming.md version
    local current_hash proposed_hash
    current_hash=$(grep -A1000 "## Agent Environment Variable Activation" "$AGENTS_MD" | md5sum | awk '{print $1}')
    proposed_hash=$(extract_activation_section | md5sum | awk '{print $1}')

    if [ "$current_hash" = "$proposed_hash" ]; then
      log_info "AGENTS.md already up to date — no merge needed."
      return 1
    fi
    log_info "Activation section differs — merge required."
    return 0
  fi

  # Section doesn't exist — merge is needed
  log_info "Agent activation section not found in AGENTS.md — merge required."
  return 0
}

# ── Perform the merge ────────────────────────────────────────────────────────

perform_merge() {
  local agents_str="$1"
  local agent_label=""

  # Build a label from active agents for commit messages
  IFS=' ' read -ra agent_arr <<< "$agents_str"
  if [ ${#agent_arr[@]} -eq 1 ]; then
    agent_label="${agent_arr[0]}"
  else
    agent_label="$(IFS='+'; echo "${agent_arr[*]}")"
  fi

  # Extract the activation section from programming.md
  local activation_section
  activation_section=$(extract_activation_section)

  if [ ! -f "$AGENTS_MD" ]; then
    build_programming_block > "$AGENTS_MD"
    log_info "Created new AGENTS.md from programming.md."
  else
    # AGENTS.md exists — merge full programming.md when missing, otherwise
    # keep legacy projects current by updating only the activation section.

    if has_legacy_programming_markers; then
      local tmp_file
      tmp_file=$(mktemp)
      awk -v begin="$PROGRAMMING_BLOCK_BEGIN" -v end="$PROGRAMMING_BLOCK_END" '
        $0 == begin {
          while ((getline line < block_file) > 0) print line
          skip=1
          next
        }
        $0 == end {skip=0; next}
        !skip {print}
      ' block_file=<(build_programming_block) "$AGENTS_MD" > "$tmp_file"
      mv "$tmp_file" "$AGENTS_MD"
      log_info "Removed legacy programming.md markers from AGENTS.md."
    elif ! has_main_programming_guidelines; then
      local tmp_file
      tmp_file=$(mktemp)
      build_programming_block > "$tmp_file"
      printf '\n' >> "$tmp_file"
      cat "$AGENTS_MD" >> "$tmp_file"
      mv "$tmp_file" "$AGENTS_MD"
      log_info "Prepended programming.md block to AGENTS.md."
    elif grep -q "## Agent Environment Variable Activation" "$AGENTS_MD"; then
      # Remove old section and replace with new one
      local tmp_file
      tmp_file=$(mktemp)

      # Everything before the section
      awk '/^## Agent Environment Variable Activation/{found=1} found{next} !found' \
        "$AGENTS_MD" > "$tmp_file"

      # Append the new section
      printf '\n%s\n' "$activation_section" >> "$tmp_file"

      mv "$tmp_file" "$AGENTS_MD"
      log_info "Updated existing activation section in AGENTS.md."
    else
      # Section doesn't exist — append it
      printf '\n%s\n' "$activation_section" >> "$AGENTS_MD"
      log_info "Appended new activation section to AGENTS.md."
    fi
  fi

  auto_commit "$agent_label"
}

# ── Auto-commit changes ──────────────────────────────────────────────────────

auto_commit() {
  local agent_label="$1"
  cd "$PROJECT_ROOT"

  # Check if there are actual changes (working tree)
  local diff_output
  diff_output=$(git diff -- AGENTS.md 2>/dev/null || true)
  if [ -z "$diff_output" ]; then
    # No working-tree changes — check staged
    if ! git diff --cached --quiet -- AGENTS.md 2>/dev/null; then
      : # Staged changes exist, proceed
    else
      log_info "No changes detected in AGENTS.md — nothing to commit."
      return 0
    fi
  fi

  # Check if this is a git repo at all
  if [ ! -d "$PROJECT_ROOT/.git" ]; then
    log_warn "Not a git repository — skipping auto-commit."
    return 0
  fi

  # Stage and commit
  git add AGENTS.md
  local commit_output
  if ! commit_output=$(git commit -m "chore(agents): merge programming.md into AGENTS.md [agent: ${agent_label}]" --no-verify 2>&1); then
      log_warn "Git commit failed. AGENTS.md changes remain staged. Output: ${commit_output:-<no output>}"
      return 0
  fi

  log_info "Committed changes to AGENTS.md."
}

# ── Main entry point ────────────────────────────────────────────────────────

main() {
  log_info "Checking for agent environment variables..."

  # Check if any agent env var is set
  local active_agents
  active_agents=$(detect_active_agents)

  if [ -z "$active_agents" ]; then
    log_info "No agent environment variables (QA/CA/QR/CR/KA/FLA/FR/QWEN/CODEX) are set. Skipping activation."
    return 0
  fi

  log_info "Active agents: $active_agents"

  # Check programming.md exists
  if ! check_programming_md; then
    return 1
  fi

  # Determine if merge is needed
  if ! needs_merge; then
    return 0
  fi

  # Perform the merge
  perform_merge "$active_agents"

  log_info "Agent activation complete."
}

main "$@"
