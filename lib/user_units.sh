#!/usr/bin/env bash
# user_units.sh - Cheap systemd user-unit handling for the login refresh.
#
# Every `systemctl --user enable` and `daemon-reload` makes the user manager
# re-read all units (about 0.3 s each). The login refresh blocks the monitor, so
# it skips units that are already in place and reloads once at the end. Full
# installs keep reloading and enabling immediately.

# user_unit_is_current - tell whether the login refresh may skip enabling a unit.
#   Parameters: $1 - unit name; $2 - "--now" when the unit must also be running.
#   Returns: 0 only during a refresh when the unit is enabled (and running).
user_unit_is_current() {
  [ "${ACC_HARNESS_REFRESH_ONLY:-0}" = 1 ] || return 1
  run_as_target systemctl --user --quiet is-enabled "$1" 2>/dev/null || return 1
  [ "${2:-}" != --now ] || run_as_target systemctl --user --quiet is-active "$1" 2>/dev/null
}

# reload_systemd_daemon - reload the user manager, or defer it during a refresh.
#   Parameters: none. Returns: 0 always.
reload_systemd_daemon() {
  if [ "${ACC_HARNESS_REFRESH_ONLY:-0}" = 1 ]; then
    ACC_UNIT_RELOAD_PENDING=1
    return 0
  fi
  run_as_target systemctl --user daemon-reload || true
}

# flush_systemd_reload - perform the single reload deferred by a refresh.
#   Parameters: none. Returns: 0 always.
flush_systemd_reload() {
  [ "${ACC_UNIT_RELOAD_PENDING:-0}" = 1 ] || return 0
  ACC_UNIT_RELOAD_PENDING=0
  run_as_target systemctl --user daemon-reload || true
}
