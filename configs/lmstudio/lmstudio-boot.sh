#!/usr/bin/env bash
# Managed by Agent Command Center — starts llmster and the OpenAI-compatible server.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null || cd "$HOME/.config/lm-studio" && pwd)"
# shellcheck source=/dev/null
[ -f "$SCRIPT_DIR/defaults.sh" ] && . "$SCRIPT_DIR/defaults.sh"
# Optional editor autocomplete model owned by linux_programming_setup.
# shellcheck source=/dev/null
[ -f "$HOME/.config/linux-programming-setup/lmstudio/autocomplete.env" ] && \
  . "$HOME/.config/linux-programming-setup/lmstudio/autocomplete.env"

export PATH="${HOME}/.lmstudio/bin:${HOME}/.local/bin:/usr/bin:/bin"

ENV_FILE="${HOME}/.config/lm-studio/serve.env"
# shellcheck source=/dev/null
[ -f "$ENV_FILE" ] && . "$ENV_FILE"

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

lmstudio_model_key_exists() {
  local model="$1"
  "$LMS_CLI" ls --json 2>/dev/null | grep -Fq "\"modelKey\":\"${model}\""
}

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
