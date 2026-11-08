#!/usr/bin/env bash
# Verify the desktop-wide GNOME idle counter responds to keyboard input.
set -euo pipefail
if [[ "${XDG_SESSION_TYPE:-x11}" != x11 ]] || ! command -v xdotool >/dev/null; then
  printf 'SKIP: X11 and xdotool are required\n'
  exit 77
fi
for attempt in {1..40}; do
  reading=$(gdbus call --session --dest org.gnome.Mutter.IdleMonitor --object-path /org/gnome/Mutter/IdleMonitor/Core --method org.gnome.Mutter.IdleMonitor.GetIdletime)
  before=$(printf '%s\n' "$reading" | sed -nE 's/^\(uint64 ([0-9]+),\)$/\1/p')
  [[ -n "$before" ]] || { printf 'Invalid idle reading: %s\n' "$reading"; exit 1; }
  if (( before >= 10000 )); then
    DISPLAY="${DISPLAY:-:0}" xdotool key Shift_L
    reading=$(gdbus call --session --dest org.gnome.Mutter.IdleMonitor --object-path /org/gnome/Mutter/IdleMonitor/Core --method org.gnome.Mutter.IdleMonitor.GetIdletime)
    after=$(printf '%s\n' "$reading" | sed -nE 's/^\(uint64 ([0-9]+),\)$/\1/p')
    [[ -n "$after" ]] || { printf 'Invalid idle reading: %s\n' "$reading"; exit 1; }
    printf 'GNOME idle milliseconds: before=%s after keyboard=%s\n' "$before" "$after"
    (( after < 2000 && after < before ))
    exit
  fi
  sleep 1
done
printf 'SKIP: desktop did not become idle long enough to isolate keyboard input\n'
exit 77
