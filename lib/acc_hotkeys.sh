#!/usr/bin/env bash
# acc_hotkeys.sh — Shared GNOME custom-keybinding registration for ACC.
#
# GNOME keeps custom shortcuts in one flat list of dconf paths, so every
# feature that wants a hotkey has to merge itself into that shared list
# without dropping the entries other features (and the user) already own.
# This helper owns that merge once; feature installers only name their slot.
#
# Components:
#   - acc_hotkey_register(slot, name, binding, command): add/update one slot.
#   - acc_hotkey_unregister(slot): remove one slot and reset its schema.
#   - acc_hotkey_key_path(slot): dconf path of a slot id.
#
# All functions are idempotent, run through run_as_target (root-optional
# installs), and no-op with a message when gsettings is unavailable.

ACC_HOTKEYS_GSETTINGS_SCHEMA="org.gnome.settings-daemon.plugins.media-keys"
ACC_HOTKEYS_KEY_PREFIX="/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings"

# acc_hotkey_key_path — dconf path for a slot id such as "acc-agent-sessions".
acc_hotkey_key_path() {
  printf '%s/%s/\n' "$ACC_HOTKEYS_KEY_PREFIX" "$1"
}

# acc_hotkey_list — print the currently registered custom-keybinding paths,
# one per line, with the surrounding GVariant quoting removed.
acc_hotkey_list() {
  local existing
  existing="$(run_as_target gsettings get "$ACC_HOTKEYS_GSETTINGS_SCHEMA" custom-keybindings 2>/dev/null || true)"
  [ -n "$existing" ] && [ "$existing" != "@as []" ] || return 0
  # printf adds the trailing newline `read` needs to emit the final entry;
  # without it the last registered shortcut would silently drop out of a merge.
  printf '%s\n' "$existing" | tr -d '[]' | tr ',' '\n' \
    | sed "s/^[[:space:]]*//;s/[[:space:]]*$//;s/'//g" | sed '/^$/d'
}

# acc_hotkey_register — register or update one ACC shortcut.
#
# Args:
#   $1: dconf path of the slot (see acc_hotkey_key_path).
#   $2: human-readable name shown in GNOME Settings.
#   $3: binding in GNOME syntax, e.g. '<Super>s' or 'section'.
#   $4: command line to run.
#
# Returns: 0 when the slot is registered, 1 when gsettings is missing.
acc_hotkey_register() {
  local key_path="$1" name="$2" binding="$3" command="$4"
  if ! command -v gsettings >/dev/null 2>&1; then
    msg "gsettings not available; skipped '$name' hotkey registration"
    return 1
  fi
  local custom merged="" found=""
  while IFS= read -r custom; do
    [ -n "$custom" ] || continue
    if [ "$custom" = "$key_path" ]; then
      found=1
      break
    fi
    merged="${merged:+$merged, }'$custom'"
  done < <(acc_hotkey_list)
  if [ -z "$found" ]; then
    merged="${merged:+$merged, }'$key_path'"
    run_as_target gsettings set "$ACC_HOTKEYS_GSETTINGS_SCHEMA" custom-keybindings "[$merged]"
  fi
  local schema="${ACC_HOTKEYS_GSETTINGS_SCHEMA}.custom-keybinding:${key_path}"
  run_as_target gsettings set "$schema" name "$name"
  run_as_target gsettings set "$schema" binding "$binding"
  run_as_target gsettings set "$schema" command "$command"
  msg "Registered $binding for $name"
}

# acc_hotkey_unregister — drop one ACC shortcut, preserving every other slot.
#
# Args:
#   $1: dconf path of the slot to remove.
acc_hotkey_unregister() {
  local key_path="$1"
  command -v gsettings >/dev/null 2>&1 || return 0
  local custom merged="" seen=""
  while IFS= read -r custom; do
    [ -n "$custom" ] || continue
    seen=1
    [ "$custom" = "$key_path" ] && continue
    merged="${merged:+$merged, }'$custom'"
  done < <(acc_hotkey_list)
  [ -n "$seen" ] || return 0
  run_as_target gsettings set "$ACC_HOTKEYS_GSETTINGS_SCHEMA" custom-keybindings "[$merged]"
  run_as_target gsettings reset-recursively \
    "${ACC_HOTKEYS_GSETTINGS_SCHEMA}.custom-keybinding:${key_path}" 2>/dev/null || true
}
