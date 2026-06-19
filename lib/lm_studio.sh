#!/usr/bin/env bash
# lm_studio.sh — LM Studio installation and local agent service management
#
# Components:
#   - install_lm_studio(): Download, extract, and configure the LM Studio
#     AppImage desktop application.
#   - configure_lm_studio_local_agents(): Configure LM Studio serve.env and boot script.
#   - restart_lmstudio_daemon(): Restart the llmster daemon.
#   - start_lmstudio_server(): Start the LMS server with retry logic for invalid passkey.
#
# Must be sourced after SCRIPT_DIR, CONFIG_DIR, TARGET_USER, TARGET_HOME are set.

ACC_LMSTUDIO_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ACC_LMSTUDIO_DIR="$(cd "$ACC_LMSTUDIO_LIB_DIR/.." && pwd)"
ACC_LMSTUDIO_CONFIG_DIR="$ACC_LMSTUDIO_DIR/configs/lmstudio"

if ! declare -F log >/dev/null 2>&1; then
  # Write a setup log message.
  log() {
    printf '[%s] %s\n' "$1" "$2" >&2
  }
fi

if ! declare -F timed_start >/dev/null 2>&1; then
  # Start a named setup timer.
  timed_start() {
    :
  }
fi

if ! declare -F timed_end >/dev/null 2>&1; then
  # Finish a named setup timer.
  timed_end() {
    :
  }
fi


# Install the LM Studio application and CLI.
install_lm_studio() {
  local lm_studio_version="${LM_STUDIO_VERSION:-0.4.16-2}"
  local installed_version_file="/opt/lm-studio/.agent-command-center-version"
  if need_cmd lm-studio \
    && [ -f "$installed_version_file" ] \
    && [ "$(cat "$installed_version_file")" = "$lm_studio_version" ]; then
    return
  fi

  if [ "$(id -u)" -ne 0 ]; then
    if declare -F note_sudo_required >/dev/null 2>&1; then
      note_sudo_required "install LM Studio to /opt/lm-studio and /usr/local/bin/lm-studio"
    else
      msg "SKIP (requires sudo): LM Studio install to /opt and /usr/local/bin"
    fi
    return 0
  fi

  msg "Installing LM Studio (${lm_studio_version})"
  apt_install curl unzip wget xdg-utils

  local tmpdir="/tmp/lm-studio-install"
  rm -rf "$tmpdir"
  mkdir -p "$tmpdir"

  local arch="x86_64"
  if [ "$(dpkg --print-architecture)" = "arm64" ]; then
    arch="aarch64"
  fi

  local url_arch="${arch}"
  if [ "${url_arch}" = "x86_64" ]; then
    url_arch="x64"
  fi
  local url="https://installers.lmstudio.ai/linux/${url_arch}/${lm_studio_version}/LM-Studio-${lm_studio_version}-${url_arch}.AppImage"
  msg "Downloading LM Studio from $url..."
  curl -fL "$url" -o "$tmpdir/LMStudio.AppImage"

  chmod +x "$tmpdir/LMStudio.AppImage"
  "$tmpdir/LMStudio.AppImage" --appimage-extract >/dev/null 2>&1 || true

  local install_dir="/opt/lm-studio"
  rm -rf "$install_dir"
  mkdir -p "$install_dir"

  if [ -d "$tmpdir/LMStudio.AppImage.extracted" ]; then
    cp -a "$tmpdir/LMStudio.AppImage.extracted/." "$install_dir/" 2>/dev/null || \
      cp -a "$tmpdir/LMStudio.AppImage.extracted/." "$install_dir/"
  elif [ -d "$tmpdir/pqTgzm" ]; then
    cp -a "$tmpdir/pqTgzm/." "$install_dir/"
  fi

  cat > /usr/local/bin/lm-studio <<'WRAPPER'
#!/bin/bash
exec /opt/lm-studio/LMStudio "$@"
WRAPPER
  chmod +x /usr/local/bin/lm-studio
  printf '%s\n' "$lm_studio_version" > "$installed_version_file"

  local desktop_file="/usr/share/applications/lm-studio.desktop"
  if [ ! -f "$desktop_file" ]; then
    cat > "$desktop_file" <<'DESKTOP'
[Desktop Entry]
Name=LM Studio
Comment=Local LLM runner and chat UI
Exec=/usr/local/bin/lm-studio
Icon=lm-studio
Type=Application
Categories=Development;Utility;
Terminal=false
DESKTOP
  fi

  rm -rf "$tmpdir"
  msg "LM Studio installed to $install_dir"
}


# Install LM Studio configuration assets.
install_lmstudio_config_assets() {
  local target_config_dir="$TARGET_HOME/.config/agent-command-center/configs/lmstudio"
  local asset mode

  run_as_target mkdir -p "$target_config_dir"
  for asset in defaults.sh defaults.py model-profiles.json README.md lmstudio-serve.service; do
    if [ -f "$ACC_LMSTUDIO_CONFIG_DIR/$asset" ]; then
      run_as_target install -D -m 0644 "$ACC_LMSTUDIO_CONFIG_DIR/$asset" "$target_config_dir/$asset"
    fi
  done
  if [ -f "$ACC_LMSTUDIO_CONFIG_DIR/lmstudio-boot.sh" ]; then
    mode="0755"
    run_as_target install -D -m "$mode" "$ACC_LMSTUDIO_CONFIG_DIR/lmstudio-boot.sh" "$target_config_dir/lmstudio-boot.sh"
  fi
  run_as_target install -D -m 0755 \
    "$ACC_LMSTUDIO_DIR/scripts/lmstudio_model_selector.py" \
    "$TARGET_HOME/.local/bin/lmstudio-model"
}

# Download configured LM Studio coding models.
download_lmstudio_coding_models() {
  if [ "${LMSTUDIO_DOWNLOAD_MODELS:-1}" != "1" ]; then
    return
  fi
  local catalog="$ACC_LMSTUDIO_CONFIG_DIR/model-profiles.json"
  while IFS=$'\t' read -r model_id download_url model_path sha256; do
    [ -n "$download_url" ] || continue
    local model_file="$TARGET_HOME/.lmstudio/models/$model_path"
    if printf '%s  %s\n' "$sha256" "$model_file" | sha256sum --check --status 2>/dev/null; then
      continue
    fi
    msg "Downloading LM Studio coding model: $model_id"
    run_as_target mkdir -p "$(dirname "$model_file")"
    local partial_file="${model_file}.part"
    run_as_target curl -L --fail --retry 8 --retry-delay 3 --continue-at - \
      "$download_url" --output "$partial_file"
    run_as_target bash -c \
      'printf "%s  %s\n" "$1" "$2" | sha256sum --check --status' \
      _ "$sha256" "$partial_file"
    run_as_target mv "$partial_file" "$model_file"
  done < <(python3 - "$catalog" <<'PY'
import json
import sys
with open(sys.argv[1], encoding="utf-8") as handle:
    for profile in json.load(handle)["profiles"]:
        print("\t".join(str(profile.get(key, "")) for key in
                        ("id", "download_url", "model_path", "sha256")))
PY
)
}

# Install model selection commands.
install_lmstudio_model_commands() {
  local catalog="$ACC_LMSTUDIO_CONFIG_DIR/model-profiles.json"
  while IFS=$'\t' read -r command_name profile_id model_key; do
    [ -n "$command_name" ] || continue
    run_as_target tee "$TARGET_HOME/.local/bin/$command_name" >/dev/null <<EOF
#!/usr/bin/env bash
set -euo pipefail
"$TARGET_HOME/.local/bin/lmstudio-model" "$profile_id" >/dev/null
export CODEX_AGENT_LMSTUDIO_MODEL="$model_key"
if [ "\$#" -eq 0 ]; then
  printf '%s\n' "$model_key"
  exit 0
fi
case "\${1:-}" in
  qa|qr|qac)
    exec "$TARGET_HOME/.local/bin/agent-command-center" "\$@"
    ;;
  *)
    exec "$TARGET_HOME/.local/bin/agent-command-center" "qa" "\$@"
    ;;
esac
EOF
    run_as_target chmod 0755 "$TARGET_HOME/.local/bin/$command_name"
  done < <(python3 - "$catalog" <<'PY'
import json
import sys
with open(sys.argv[1], encoding="utf-8") as handle:
    for profile in json.load(handle)["profiles"]:
        print("\t".join((profile.get("command", ""), profile["id"], profile["model_key"])))
PY
)
}


# Configure LM Studio for local agent runtimes.
configure_lm_studio_local_agents() {
  timed_start "configure_lm_studio_local_agents"
  msg "Configuring LM Studio local agents (serve.env + boot context/parallel flags)"
  LMSTUDIO_DAEMON_SETTLE_SECONDS="${LMSTUDIO_DAEMON_SETTLE_SECONDS:-8}"
  local env_dir="$TARGET_HOME/.config/lm-studio"
  local env_file="$env_dir/serve.env"
  local boot_script
  boot_script="$(command -v lmstudio-boot.sh 2>/dev/null || true)"
  if [ -z "$boot_script" ]; then
    boot_script="$TARGET_HOME/.local/bin/lmstudio-boot.sh"
  fi
  download_lmstudio_coding_models
  install_lmstudio_config_assets
  install_lmstudio_model_commands
  run_as_target mkdir -p "$env_dir"
  # -c model-key strips any @quant suffix for the LM Studio API model ID; the
  #   quant is only relevant in the catalog for CLI display purposes.
  local lmstudio_model_no_quant="${QWEN_CODEX_LMSTUDIO_MODEL%%@*}"
  run_as_target tee "$env_file" >/dev/null <<EOF
# Generated by Agent Command Center — sourced by lmstudio-boot.sh
# LM Studio preload: coding agent
LMSTUDIO_BOOT_PRELOAD="${LMSTUDIO_BOOT_PRELOAD}"
LMSTUDIO_BOOT_LOAD_MODEL="${lmstudio_model_no_quant}"
LMSTUDIO_BOOT_CONTEXT="${LMSTUDIO_BOOT_CONTEXT}"
LMSTUDIO_BOOT_GPU="${LMSTUDIO_CODING_AGENT_GPU}"
LMSTUDIO_BOOT_PARALLEL="${LMSTUDIO_CODING_AGENT_PARALLEL}"
LMSTUDIO_BOOT_LOAD_EXTRA="${LMSTUDIO_BOOT_LOAD_EXTRA:-}"
LMSTUDIO_CUDA_VISIBLE_DEVICES="${LMSTUDIO_CUDA_VISIBLE_DEVICES:-}"
LMSTUDIO_LLM_RUNTIME_ALIAS="${LMSTUDIO_LLM_RUNTIME_ALIAS:-}"
# Extra flags forwarded to lms server start
LMSTUDIO_SERVER_START_EXTRA="${LMSTUDIO_SERVER_START_EXTRA:-}"
LMSTUDIO_DAEMON_SETTLE_SECONDS="${LMSTUDIO_DAEMON_SETTLE_SECONDS}"
EOF
  # Ensure lmstudio-boot.sh has proper context pass-through flags (idempotent)
  run_as_target mkdir -p "$(dirname "$boot_script")"
  run_as_target tee "$boot_script" >/dev/null <<'BOOTEOF'
#!/usr/bin/env bash
# Managed by Agent Command Center — starts llmster and the OpenAI-compatible server.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null || cd "$HOME/.local/bin" && pwd)"
CONFIG_DIR="${SCRIPT_DIR}/../configs"
export PATH="${HOME}/.lmstudio/bin:${HOME}/.local/bin:/usr/bin:/bin"
# Source canonical defaults (fallbacks when serve.env is absent)
# shellcheck source=/dev/null
[ -f "$HOME/.config/agent-command-center/configs/lmstudio/defaults.sh" ] && \
  . "$HOME/.config/agent-command-center/configs/lmstudio/defaults.sh"
# shellcheck source=/dev/null
[ -f "$HOME/.config/installation_scripts/configs/lmstudio/defaults.sh" ] && \
  . "$HOME/.config/installation_scripts/configs/lmstudio/defaults.sh"
[ -f "$CONFIG_DIR/lmstudio/defaults.sh" ] && \
  . "$CONFIG_DIR/lmstudio/defaults.sh"
# Optional editor autocomplete model owned by linux_programming_setup.
# shellcheck source=/dev/null
[ -f "$HOME/.config/linux-programming-setup/lmstudio/autocomplete.env" ] && \
  . "$HOME/.config/linux-programming-setup/lmstudio/autocomplete.env"
ENV_FILE="${HOME}/.config/lm-studio/serve.env"
# shellcheck source=/dev/null
[ -f "$ENV_FILE" ] && . "$ENV_FILE"
LMSTUDIO_DAEMON_SETTLE_SECONDS="${LMSTUDIO_DAEMON_SETTLE_SECONDS:-8}"
if [ -n "${LMSTUDIO_CUDA_VISIBLE_DEVICES:-}" ]; then
  export CUDA_VISIBLE_DEVICES="${LMSTUDIO_CUDA_VISIBLE_DEVICES}"
fi
LMS_CLI="${HOME}/.lmstudio/bin/lms"
if [ ! -x "$LMS_CLI" ]; then
  echo "lms not found in PATH (expected ${HOME}/.lmstudio/bin/lms)" >&2
  exit 1
fi
if [ -n "${LMSTUDIO_LLM_RUNTIME_ALIAS:-}" ]; then
  "$LMS_CLI" runtime select "${LMSTUDIO_LLM_RUNTIME_ALIAS}" >/dev/null 2>&1 || true
fi
if "$LMS_CLI" daemon status 2>&1 | grep -qi "Invalid passkey"; then
  pkill -u "$(id -un)" -f '(^|/)llmster( |$)' || true
  sleep 2
fi
# Restart the LM Studio daemon.
restart_lmstudio_daemon() {
  pkill -u "$(id -un)" -f '(^|/)llmster( |$)' || true
  sleep 2
  "$LMS_CLI" daemon up >/dev/null 2>&1 || true
  sleep "${LMSTUDIO_DAEMON_SETTLE_SECONDS}"
  if ! "$LMS_CLI" ps --json >/dev/null 2>&1; then
    echo "[boot] LM Studio headless daemon failed to start" >&2
    exit 1
  fi
}
# Start the LM Studio server with retry handling.
start_lmstudio_server() {
  local output
  output="$("$LMS_CLI" server start 2>&1)"
  local status=$?
  if [ "$status" -eq 0 ]; then
    return 0
  fi
  if printf '%s\n' "$output" | grep -qi "Invalid passkey"; then
    restart_lmstudio_daemon
    "$LMS_CLI" server start >/dev/null 2>&1
    return $?
  fi
  printf '%s\n' "$output" >&2
  return "$status"
}
# Return whether a model key exists in the catalog.
lmstudio_model_key_exists() {
  local model="$1"
  "$LMS_CLI" ls --json 2>/dev/null | grep -Fq "\"modelKey\":\"${model}\""
}
# Resolve a catalog key to an installed model key.
resolve_lmstudio_load_key() {
  local model="$1"
  local short_model="${model##*/}"
  if lmstudio_model_key_exists "$model"; then
    printf '%s\n' "$model"
  elif [ "$short_model" != "$model" ] && lmstudio_model_key_exists "$short_model"; then
    printf '%s\n' "$short_model"
  else
    printf '%s\n' "$model"
  fi
}
# Return whether a model is available locally.
model_is_available() {
  local model="$1"
  local short_model="${model##*/}"
  lmstudio_model_key_exists "$model" || {
    [ "$short_model" != "$model" ] && lmstudio_model_key_exists "$short_model"
  }
}
restart_lmstudio_daemon
for _ in 1 2 3 4 5; do
  if start_lmstudio_server; then
    break
  fi
  sleep 3
done
MODEL_SELECTOR="$HOME/.local/bin/lmstudio-model"
if [ "${LMSTUDIO_BOOT_PRELOAD}" = "1" ] && [ -x "$MODEL_SELECTOR" ]; then
  "$MODEL_SELECTOR" --restore >/dev/null
elif [ "${LMSTUDIO_BOOT_PRELOAD}" = "1" ] && [ -n "${LMSTUDIO_BOOT_LOAD_MODEL}" ]; then
  if model_is_available "${LMSTUDIO_BOOT_LOAD_MODEL}"; then
    load_key="$(resolve_lmstudio_load_key "${LMSTUDIO_BOOT_LOAD_MODEL}")"
    "$LMS_CLI" unload "${LMSTUDIO_BOOT_LOAD_MODEL}" >/dev/null 2>&1 || "$LMS_CLI" unload "${load_key}" >/dev/null 2>&1 || true
    # shellcheck disable=SC2086
    "$LMS_CLI" load \
      -c "${LMSTUDIO_BOOT_CONTEXT}" \
      --gpu "${LMSTUDIO_BOOT_GPU}" \
      --parallel "${LMSTUDIO_BOOT_PARALLEL}" \
      --identifier "${LMSTUDIO_BOOT_LOAD_MODEL}" \
      ${LMSTUDIO_BOOT_LOAD_EXTRA:-} \
      "${load_key}" \
      -y
    if ! "$LMS_CLI" ps --json 2>/dev/null | grep -Fq "\"identifier\":\"${LMSTUDIO_BOOT_LOAD_MODEL}\""; then
      echo "[boot] Required coding model did not remain loaded: ${LMSTUDIO_BOOT_LOAD_MODEL}" >&2
      exit 1
    fi
  else
    echo "[boot] Required coding model not found locally: ${LMSTUDIO_BOOT_LOAD_MODEL}" >&2
    exit 1
  fi
fi
# Autocomplete model (loaded after coding agent)
if [ -n "${LMSTUDIO_AUTOCOMPLETE_LOAD_MODEL:-}" ]; then
  if model_is_available "${LMSTUDIO_AUTOCOMPLETE_LOAD_MODEL}"; then
    echo "[boot] Loading autocomplete model: ${LMSTUDIO_AUTOCOMPLETE_LOAD_MODEL}"
    load_key="$(resolve_lmstudio_load_key "${LMSTUDIO_AUTOCOMPLETE_LOAD_MODEL}")"
    "$LMS_CLI" unload "${LMSTUDIO_AUTOCOMPLETE_LOAD_MODEL}" >/dev/null 2>&1 || "$LMS_CLI" unload "${load_key}" >/dev/null 2>&1 || true
    # shellcheck disable=SC2086
    "$LMS_CLI" load \
      -c "${LMSTUDIO_AUTOCOMPLETE_CONTEXT}" \
      --gpu "${LMSTUDIO_AUTOCOMPLETE_GPU}" \
      --parallel "${LMSTUDIO_AUTOCOMPLETE_PARALLEL}" \
      --identifier "${LMSTUDIO_AUTOCOMPLETE_LOAD_MODEL}" \
      ${LMSTUDIO_AUTOCOMPLETE_LOAD_EXTRA:-} \
      "${load_key}" \
      -y \
      || true
  else
    echo "[boot] Autocomplete model not found locally, skipping: ${LMSTUDIO_AUTOCOMPLETE_LOAD_MODEL}"
  fi
fi
for _ in 1 2 3 4 5; do
  if start_lmstudio_server; then
    exit 0
  fi
  sleep 3
done
echo "lms server start failed after retries" >&2
exit 1
BOOTEOF
  run_as_target chmod +x "$boot_script"
  run_as_target mkdir -p "$TARGET_HOME/.config/systemd/user"
  run_as_target tee "$TARGET_HOME/.config/systemd/user/$LMSTUDIO_USER_SERVICE_NAME" >/dev/null <<EOF
[Unit]
Description=LM Studio local OpenAI-compatible server
After=default.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$boot_script
ExecStop=-$TARGET_HOME/.lmstudio/bin/lms server stop
[Install]
WantedBy=default.target
EOF
  if ! reload_systemd_daemon; then
    log "warn" "systemctl daemon-reload failed, continuing anyway."
  fi
  if ! enable_systemd_service "$LMSTUDIO_USER_SERVICE_NAME"; then
    log "warn" "Failed to enable LM Studio user service, continuing anyway."
  fi
  if ! run_as_target systemctl --user start "$LMSTUDIO_USER_SERVICE_NAME"; then
    log "warn" "Failed to start LM Studio user service, continuing anyway."
  fi
  timed_end "configure_lm_studio_local_agents"
}
