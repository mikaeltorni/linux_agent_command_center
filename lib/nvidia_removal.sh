# Validate both dedicated directories before removing either one.
# Parameters: none.
# Returns: zero after a safe purge, nonzero on unsafe paths or removal failure.
acc_purge_nvidia_data() {
  printf 'parameters=none\n' >&2
  local status=0
  if [[ "$TARGET_HOME" != /* || "$TARGET_HOME" == / ||
        "$NVIDIA_CODEX_HOME" != "$TARGET_HOME/.codex-nvidia" ||
        "$NVIDIA_CODEX_NPM_PREFIX" != "$TARGET_HOME/.local/codex-nvidia" ]]; then
    printf 'Refusing NVIDIA purge outside the default directories.\n' >&2
    status=1
  else
    run_as_target python3 - "$TARGET_HOME" <<'PY' || status=$?
import os
import shutil
import stat
import sys

# Pin the parent directories so replacing .local cannot redirect the purge.
flags = os.O_DIRECTORY | os.O_NOFOLLOW
home = os.open(sys.argv[1], flags)
targets = [(home, ".codex-nvidia")]
try:
    local = os.open(".local", flags, dir_fd=home)
except FileNotFoundError:
    pass
else:
    targets.append((local, "codex-nvidia"))
present = []
for parent, name in targets:
    try:
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        continue
    if not stat.S_ISDIR(info.st_mode):
        sys.exit(f"Refusing NVIDIA purge of non-directory or symlink: {name}")
    present.append((parent, name))
for parent, name in present:
    shutil.rmtree(name, dir_fd=parent)
PY
  fi
  printf '%s\n' "$status" >&2
  return "$status"
}
