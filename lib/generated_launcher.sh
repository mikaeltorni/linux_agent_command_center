#!/usr/bin/env bash
# generated_launcher.sh - Atomic, verified installation of generated launchers.
#
# The launchers this installer generates (`codex`, `grok`, ...) live in
# ~/.local/bin and shadow the real CLI on PATH. That makes a partial write worse
# than no write at all: a truncated launcher still resolves first, and because it
# is chmod'd executable every invocation dies with `Exec format error` instead of
# falling through to the real binary. Writing the body directly over the
# destination leaves exactly that state whenever the installer is interrupted
# between truncating the old file and finishing the new one — for example when
# the boot-time refresh service is killed mid-write.
#
# install_generated_launcher removes that window: the body is staged next to the
# destination, checked for content and shell validity, and only then renamed into
# place. rename(2) within one directory is atomic, so the destination is always
# either the previous launcher or the complete new one, never a fragment.

# install_generated_launcher - stage, verify, and atomically install a launcher.
#
# The launcher body is read from stdin, so callers keep using a here-document:
#
#   install_generated_launcher "$TARGET_HOME/.local/bin/codex" <<EOF
#   #!/usr/bin/env bash
#   ...
#   EOF
#
# Args:
#   $1 - absolute destination path of the generated launcher.
#   stdin - the complete launcher body.
# Returns:
#   0 when the launcher was installed; 1 when staging, verification, or the
#   rename failed, in which case the destination is left untouched.
install_generated_launcher() {
  local destination="$1"
  local directory="${destination%/*}"
  # Stage inside the destination directory so the final step is a same-filesystem
  # rename; a temporary elsewhere (e.g. /tmp) could only be copied back, which
  # would reintroduce the partial-write window this function exists to close.
  local staging="$destination.acc-install.$$"

  run_as_target mkdir -p "$directory"
  if ! run_as_target tee "$staging" >/dev/null; then
    msg "Failed to write generated launcher $destination (staging write failed)"
    run_as_target rm -f "$staging"
    return 1
  fi
  if ! run_as_target test -s "$staging"; then
    msg "Refusing to install empty generated launcher $destination"
    run_as_target rm -f "$staging"
    return 1
  fi
  # Reject a body that was cut short mid-script. An interrupted here-document
  # usually still parses, so this is a second line of defence rather than the
  # primary one, but it also catches a generator that emits broken syntax before
  # that syntax can replace a working launcher.
  if ! run_as_target bash -n "$staging" 2>/dev/null; then
    msg "Refusing to install malformed generated launcher $destination"
    run_as_target rm -f "$staging"
    return 1
  fi
  # chmod before the rename so the launcher is never briefly present-but-
  # unexecutable at its final path.
  run_as_target chmod 0755 "$staging"
  if ! run_as_target mv -f "$staging" "$destination"; then
    msg "Failed to install generated launcher $destination (rename failed)"
    run_as_target rm -f "$staging"
    return 1
  fi
  return 0
}
