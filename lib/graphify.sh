#!/usr/bin/env bash
# graphify.sh - Install the graphify knowledge-graph CLI and wire it into
# Claude Code only on the target machine.
#
# graphify (PyPI distribution name `graphifyy`) turns a repository into a
# persistent knowledge graph and exposes `graphify query/path/explain`, which
# Claude uses instead of blind grep/read sweeps. This component:
#   1. installs the CLI as an isolated uv tool (user-owned, no sudo),
#   2. registers the graphify skill with Claude Code only,
#   3. registers the user-level Claude Code PreToolUse hook-guard so the graph
#      is consulted in every project, not only in ones that opted in,
#   4. removes leftover skill/plugin/rule copies from Codex, the shared
#      ~/.agents/skills location Codex still loads, Cursor, and every other
#      non-Claude platform an earlier installer may have registered.
#
# Everything here is idempotent: re-running upgrades the tool, re-registers
# Claude, and sweeps leftover non-Claude copies.

# PyPI distribution name (the command it installs is `graphify`).
GRAPHIFY_PACKAGE="${GRAPHIFY_PACKAGE:-graphifyy}"
GRAPHIFY_BIN_NAME="${GRAPHIFY_BIN_NAME:-graphify}"

# Leftover user-home skill/plugin/rule paths relative to TARGET_HOME. Claude's
# ~/.claude/skills/graphify is intentionally absent. Codex still loads the
# shared agents skill dir, so that path is cleaned on every install.
GRAPHIFY_LEFTOVER_PATHS=(
  ".codex/skills/graphify"
  ".cursor/rules/graphify.mdc"
  ".cursor/skills/graphify"
  ".agents/skills/graphify"
  ".config/agents/skills/graphify"
  ".aider/graphify"
  ".codebuddy/skills/graphify"
  ".config/devin/skills/graphify"
  ".config/kilo/skills/graphify"
  ".config/kilo/command/graphify.md"
  ".config/opencode/skills/graphify"
  ".copilot/skills/graphify"
  ".factory/skills/graphify"
  ".gemini/config/skills/graphify"
  ".gemini/skills/graphify"
  ".hermes/skills/graphify"
  ".kimi/skills/graphify"
  ".kiro/skills/graphify"
  ".openclaw/skills/graphify"
  ".opencode/plugins/graphify.js"
  ".pi/agent/skills/graphify"
  ".trae/skills/graphify"
  ".trae-cn/skills/graphify"
  ".kilo/plugins/graphify.js"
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

# remove_graphify_non_claude_registration - delete leftover non-Claude copies.
#
# Older installers registered graphify under Codex, the shared agents skill
# dir Codex still loads, Cursor, and every other graphify --platform target.
# The shared CLI and Claude registration remain; sibling skill directories
# next to a leftover graphify folder are preserved. Safe to run repeatedly
# and also handles a symlink left by an older installer.
#
# Parameters: none (uses TARGET_HOME, GRAPHIFY_LEFTOVER_PATHS).
remove_graphify_non_claude_registration() {
  local removed=0 rel path
  for rel in "${GRAPHIFY_LEFTOVER_PATHS[@]}"; do
    path="$TARGET_HOME/$rel"
    if [ ! -e "$path" ] && [ ! -L "$path" ]; then
      continue
    fi
    msg "Removing leftover graphify registration at $path"
    if ! run_as_target find "$path" -depth -delete; then
      msg "Failed to remove leftover graphify registration at $path"
      return 1
    fi
    removed=$((removed + 1))
  done
  if [ "$removed" -eq 0 ]; then
    msg "No leftover non-Claude graphify registrations to remove"
  else
    msg "Removed $removed leftover non-Claude graphify registration(s)"
  fi
}

# register_graphify_platforms - register the graphify skill for Claude Code only.
#
# Non-Claude platforms are never passed to `graphify install --platform`;
# leftovers are swept by remove_graphify_non_claude_registration instead.
#
# Parameters: none (uses TARGET_HOME).
register_graphify_platforms() {
  local cli
  cli="$(_graphify_cli)"
  [ -x "$cli" ] || { msg "graphify CLI missing at $cli; cannot register Claude"; return 1; }

  if run_as_target env HOME="$TARGET_HOME" "$cli" install --platform claude >/dev/null 2>&1; then
    msg "graphify registered for claude"
  else
    msg "graphify registration failed for claude (continuing)"
  fi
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

# install_graphify - component entry point: leftover sweep, CLI, Claude-only
# registration, and the global Claude Code hook-guard.
#
# Parameters: none.
install_graphify() {
  remove_graphify_non_claude_registration || return 1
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
