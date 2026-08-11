#!/usr/bin/env bash
# graphify.sh - Install the graphify knowledge-graph CLI and wire it into
# Claude Code plus supported AI coding CLIs (excluding Codex and Cursor) on
# the target machine.
#
# graphify (PyPI distribution name `graphifyy`) turns a repository into a
# persistent knowledge graph and exposes `graphify query/path/explain`, which
# agents use instead of blind grep/read sweeps. This component:
#   1. installs the CLI as an isolated uv tool (user-owned, no sudo),
#   2. registers the graphify skill/plugin/rule for each detected supported
#      agent CLI (Claude Code is always included; Codex and Cursor excluded),
#   3. registers the user-level Claude Code PreToolUse hook-guard so the graph
#      is consulted in every project, not only in ones that opted in.
#
# Everything here is idempotent: re-running upgrades the tool and re-registers
# only what is missing.

# PyPI distribution name (the command it installs is `graphify`).
GRAPHIFY_PACKAGE="${GRAPHIFY_PACKAGE:-graphifyy}"
GRAPHIFY_BIN_NAME="${GRAPHIFY_BIN_NAME:-graphify}"

# Platforms graphify can register itself with, paired with the path that proves
# the corresponding CLI is present on this machine. "always" installs
# unconditionally. Format: "platform|marker-relative-to-TARGET_HOME".
GRAPHIFY_PLATFORM_MARKERS=(
  "claude|always"
  "gemini|.gemini"
  "opencode|.config/opencode"
  "kilo|.config/kilo"
  "aider|.aider"
  "copilot|.copilot"
  "claw|.openclaw"
  "droid|.factory"
  "trae|.trae"
  "hermes|.hermes"
  "kiro|.kiro"
  "pi|.pi"
  "codebuddy|.codebuddy"
  "antigravity|.antigravity"
  "kimi|.kimi"
  "amp|.amp"
  "agents|.agents"
  "devin|.config/devin"
)

# _graphify_cli - echo the absolute path of the installed graphify command.
#
# Parameters: none (uses TARGET_HOME).
_graphify_cli() {
  printf '%s\n' "$TARGET_HOME/.local/bin/$GRAPHIFY_BIN_NAME"
}

# install_graphify_cli - install/upgrade the graphify CLI as an isolated uv tool.
#
# uv is the project-standard Python installer; the tool lands in
# ~/.local/share/uv/tools and is symlinked into ~/.local/bin.
#
# Parameters: none (uses TARGET_HOME, GRAPHIFY_PACKAGE).
install_graphify_cli() {
  local target_path="$TARGET_HOME/.local/bin:${PATH:-}"
  if ! run_as_target env HOME="$TARGET_HOME" PATH="$target_path" uv --version >/dev/null 2>&1; then
    msg "uv not found; skipping graphify CLI install (install uv, then re-run)"
    return 1
  fi
  msg "Installing/upgrading $GRAPHIFY_PACKAGE as a uv tool for $TARGET_USER"
  run_as_target env HOME="$TARGET_HOME" PATH="$target_path" uv tool install --upgrade "$GRAPHIFY_PACKAGE" </dev/null 1>&2
}

# remove_graphify_codex_registration - remove the legacy Codex skill folder.
#
# Older versions registered graphify under ``~/.codex/skills``. The shared CLI
# is still required by Claude Code, so the CLI and Claude registration remain;
# this migration removes only the Codex registration and preserves all sibling
# skill directories. It is safe to run repeatedly and also handles a symlink
# left by an older installer.
#
# Parameters: none (uses TARGET_HOME).
remove_graphify_codex_registration() {
  local codex_skill_dir="$TARGET_HOME/.codex/skills/graphify"
  if [ ! -e "$codex_skill_dir" ] && [ ! -L "$codex_skill_dir" ]; then
    return 0
  fi

  msg "Removing obsolete graphify Codex registration"
  if ! run_as_target find "$codex_skill_dir" -depth -delete; then
    msg "Failed to remove graphify Codex registration"
    return 1
  fi
  msg "graphify Codex registration removed"
}

# remove_graphify_cursor_registration - remove any Cursor registration.
#
# Cursor is intentionally excluded from graphify: the rule file it used to
# install (``~/.cursor/rules/graphify.mdc``) and the optional skill folder are
# deleted, while every sibling rule/skill is preserved. The shared CLI and the
# Claude registration are untouched. Safe to run repeatedly.
#
# Parameters: none (uses TARGET_HOME).
remove_graphify_cursor_registration() {
  local removed=0 path
  for path in \
    "$TARGET_HOME/.cursor/rules/graphify.mdc" \
    "$TARGET_HOME/.cursor/skills/graphify"; do
    if [ -e "$path" ] || [ -L "$path" ]; then
      if ! run_as_target find "$path" -depth -delete; then
        msg "Failed to remove graphify Cursor registration at $path"
        return 1
      fi
      removed=$((removed + 1))
    fi
  done
  [ "$removed" -eq 0 ] || msg "graphify Cursor registration removed"
}

# register_graphify_platforms - register the graphify skill/plugin/rule for each
# supported agent CLI detected under TARGET_HOME.
#
# Only platforms whose config directory already exists are touched, so the
# installer never creates dotfile clutter for CLIs the user does not run.
# Claude Code is always registered because ACC owns it; Codex and Cursor are
# intentionally excluded and cleaned up by remove_graphify_codex_registration
# and remove_graphify_cursor_registration.
#
# Parameters: none (uses TARGET_HOME, GRAPHIFY_PLATFORM_MARKERS).
register_graphify_platforms() {
  local cli entry platform marker registered=0
  cli="$(_graphify_cli)"
  [ -x "$cli" ] || { msg "graphify CLI missing at $cli; cannot register platforms"; return 1; }

  for entry in "${GRAPHIFY_PLATFORM_MARKERS[@]}"; do
    platform="${entry%%|*}"
    marker="${entry##*|}"
    if [ "$marker" != "always" ] && [ ! -e "$TARGET_HOME/$marker" ]; then
      continue
    fi
    if run_as_target env HOME="$TARGET_HOME" "$cli" install --platform "$platform" >/dev/null 2>&1; then
      msg "graphify registered for $platform"
      registered=$((registered + 1))
    else
      msg "graphify registration failed for $platform (continuing)"
    fi
  done
  msg "graphify registered with $registered agent CLI(s)"
}

# register_graphify_claude_hooks - add the graphify PreToolUse hook-guard to the
# user-level Claude Code settings so every project consults the graph.
#
# The guard is a no-op (exit 0, no output) in repositories without a
# graphify-out/ graph, so it is safe to enable globally. Existing hooks are
# preserved and the edit is skipped when the commands are already present.
#
# Parameters: none (uses TARGET_HOME).
register_graphify_claude_hooks() {
  local settings="$TARGET_HOME/.claude/settings.json"
  local cli
  cli="$(_graphify_cli)"
  [ -f "$settings" ] || { msg "No $settings; skipping graphify Claude hook registration"; return 0; }

  msg "Registering graphify hook-guard in $settings"
  run_as_target env HOME="$TARGET_HOME" python3 - "$settings" "$cli" <<'PY' 1>&2
import json
import sys

settings_path, cli = sys.argv[1], sys.argv[2]
wanted = [
    ("Bash|Grep", f"{cli} hook-guard search"),
    ("Read|Glob", f"{cli} hook-guard read"),
]
with open(settings_path) as handle:
    data = json.load(handle)
entries = data.setdefault("hooks", {}).setdefault("PreToolUse", [])
existing = {
    hook.get("command")
    for entry in entries
    for hook in entry.get("hooks", [])
}
added = 0
for matcher, command in wanted:
    if command in existing:
        continue
    entries.append({"matcher": matcher, "hooks": [{"type": "command", "command": command}]})
    added += 1
if added:
    with open(settings_path, "w") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")
print(f"graphify Claude hooks added: {added}", file=sys.stderr)
PY
}

# install_graphify - component entry point: CLI, per-platform registration, and
# the global Claude Code hook-guard.
#
# Parameters: none.
install_graphify() {
  remove_graphify_codex_registration || return 1
  remove_graphify_cursor_registration || return 1
  install_graphify_cli || return 1
  register_graphify_platforms || true
  register_graphify_claude_hooks || true
  msg "graphify install finished; verify with '$(_graphify_cli) install --platform claude' output or 'graphify --version'"
}

# detect_graphify - report installed when the CLI exists and the Claude Code
# skill has been registered.
#
# Parameters: none (uses TARGET_HOME).
detect_graphify() {
  [ -x "$(_graphify_cli)" ] && [ -d "$TARGET_HOME/.claude/skills/graphify" ]
}

# uninstall_graphify - remove the uv tool and the registered agent skills.
#
# The Claude hook entries are dropped as well so no dangling command remains.
#
# Parameters: none (uses TARGET_HOME, GRAPHIFY_PACKAGE).
uninstall_graphify() {
  local settings="$TARGET_HOME/.claude/settings.json"
  local target_path="$TARGET_HOME/.local/bin:${PATH:-}"
  msg "Uninstalling graphify for $TARGET_USER"
  if run_as_target env HOME="$TARGET_HOME" PATH="$target_path" uv --version >/dev/null 2>&1; then
    run_as_target env HOME="$TARGET_HOME" PATH="$target_path" uv tool uninstall "$GRAPHIFY_PACKAGE" >/dev/null 2>&1 || true
  fi
  if [ -f "$settings" ]; then
    run_as_target env HOME="$TARGET_HOME" python3 - "$settings" <<'PY' 1>&2 || true
import json
import sys

settings_path = sys.argv[1]
with open(settings_path) as handle:
    data = json.load(handle)
entries = data.get("hooks", {}).get("PreToolUse", [])
kept = []
for entry in entries:
    hooks = [h for h in entry.get("hooks", []) if "graphify hook-guard" not in (h.get("command") or "")]
    if hooks:
        entry["hooks"] = hooks
        kept.append(entry)
if entries and not kept:
    data["hooks"].pop("PreToolUse", None)
elif entries:
    data["hooks"]["PreToolUse"] = kept
with open(settings_path, "w") as handle:
    json.dump(data, handle, indent=2)
    handle.write("\n")
PY
  fi
  _isc_clear_receipt "graphify" || true
  msg "graphify uninstall finished (per-CLI skill folders left in place)"
}
