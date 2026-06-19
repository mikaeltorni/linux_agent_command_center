#!/usr/bin/env bash
# defaults.sh — Single source of truth for LM Studio coding-agent defaults.
#
# Every other file in the repo sources this before writing configs, so
# changing a setting here takes effect everywhere.
#
# Usage (bash):
#   DEFAULTS_FILE="/path/to/agent_command_center/configs/lmstudio/defaults.sh"
#   # shellcheck source=/dev/null
#   source "$DEFAULTS_FILE"
#
# Usage (install.sh / lmstudio-boot.sh):
#   SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
#   source "$SCRIPT_DIR/configs/lmstudio/defaults.sh"

# ── LM Studio — model keys ───────────────────────────────────────────────────
# Coding-agent model (LM Studio API model key). Strip any @quant suffix
# before passing to lms load via serve.env / lmstudio-boot.sh.
LMSTUDIO_CODING_AGENT_MODEL="nex-n2-mini"
LMSTUDIO_CODING_AGENT_DOWNLOAD_URL="https://huggingface.co/sjakek/Nex-N2-mini-GGUF/resolve/4df5b2279b45ea798a3d0b56c5c66014cfd8b91f/Nex-N2-mini-UD-Q3_K_XL.gguf?download=true"
LMSTUDIO_CODING_AGENT_MODEL_PATH="sjakek/Nex-N2-mini-GGUF/Nex-N2-mini-UD-Q3_K_XL.gguf"
LMSTUDIO_CODING_AGENT_MODEL_SHA256="1b744f5358b0e080792fb8b113ec129ea49d2e4d61898d507d3848379fd8a40d"

# ── LM Studio — lms context / GPU / parallelism coding-agent ──────────────────
# Context window in tokens for the primary coding-agent model
LMSTUDIO_CODING_AGENT_CONTEXT="131072"

# GPU offload target for the coding agent: "max" | "off" | 0..1 float
LMSTUDIO_CODING_AGENT_GPU="max"

# Maximum parallel predictions for the coding agent (set 1 = single session)
LMSTUDIO_CODING_AGENT_PARALLEL="1"

# ── LM Studio — lms load -c / --gpu / --parallel (preloaded on boot) ──────────
# Denormalised aliases for serve.env / lmstudio-boot.sh to avoid bash fallback
# indirection when parsed by defaults.py (which can't evaluate ${VAR:-fallback}).
LMSTUDIO_BOOT_CONTEXT="${LMSTUDIO_CODING_AGENT_CONTEXT}"
LMSTUDIO_BOOT_GPU="${LMSTUDIO_CODING_AGENT_GPU}"
LMSTUDIO_BOOT_PARALLEL="${LMSTUDIO_CODING_AGENT_PARALLEL}"

# ── LM Studio — boot / daemon behaviour ──────────────────────────────────────
LMSTUDIO_BOOT_PRELOAD="1"            # auto-load coding-agent model on boot
LMSTUDIO_DOWNLOAD_MODELS="1"         # set 0 only for offline/test installation
LMSTUDIO_DAEMON_SETTLE_SECONDS="8"   # wait after lms daemon up before loading
LMSTUDIO_ENABLE_LOCAL_SERVICE="1"
LMSTUDIO_RUN_INSTALLER_CLI_BUNDLE="1"
LMSTUDIO_CUDA_VISIBLE_DEVICES=""
LMSTUDIO_LLM_RUNTIME_ALIAS="llama.cpp-linux-x86_64-nvidia-cuda-avx2@2.20.1"

# ── Local Codex — context window ─────────────────────────────────────────────
QWEN_CODEX_CONTEXT_WINDOW="131072"

# ── Local Codex — other defaults ─────────────────────────────────────────────
QWEN_CODEX_COMMAND="qwen"
QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT="114688"
QWEN_CODEX_REASONING_EFFORT="high"
QWEN_CODEX_LOCAL_PROVIDER="lmstudio"
QWEN_CODEX_TTS_VOICE="af_heart"
CODEX_TTS_VOICE="af_bella"
# TTS speed/volume resolve as: env var (if set) > `acc speed` / `acc volume`
# saved value > the tracker's built-in default (speed 1.5, volume 1000). Leave
# these unset so the acc speed/volume commands govern out of the box; assign a
# value here only to force a fixed install-wide override that wins over acc.
# AGENT_COMMAND_CENTER_TTS_SPEED="1.5"
# AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT="1000"
QWEN_CODEX_TTS_MODEL_URL="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx"
QWEN_CODEX_TTS_VOICES_URL="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin"
CODEX_TTS_MODEL_URL="${QWEN_CODEX_TTS_MODEL_URL}"
CODEX_TTS_VOICES_URL="${QWEN_CODEX_TTS_VOICES_URL}"

QWEN_CODEX_STATUS_LINE=(
  "model-with-reasoning"
  "current-dir"
  "context-remaining"
)

CODEX_STATUS_LINE=(
  "model-with-reasoning"
  "current-dir"
  "context-remaining"
  "five-hour-limit"
  "weekly-limit"
  "used-tokens"
  "total-input-tokens"
  "total-output-tokens"
)

# ── Wrappers ─────────────────────────────────────────────────────────────────
QWEN_CODEX_WAIT_FOR_FOLLOWUP="1"

# ── Kilo CLI settings ───────────────────────────────────────────────────────
KILO_TTS_VOICE="af_sarah"
KILO_AUTO_APPROVE="1"               # Enable autonomous mode (--auto) by default
KILO_AGENT_WAIT_FOR_FOLLOWUP="1"

# ── Command-center agent tracker ─────────────────────────────────────────────
AGENT_COMMAND_CENTER_QWEN_PARALLELISM="1"

agent_command_center_apply_target_defaults() {
  if [ -z "${TARGET_HOME:-}" ]; then
    printf 'TARGET_HOME must be set before applying Agent Command Center defaults.\n' >&2
    return 1
  fi

  QWEN_CODEX_HOME="${QWEN_CODEX_HOME:-$TARGET_HOME/.codex-qwen}"
  QWEN_CODEX_NPM_PREFIX="${QWEN_CODEX_NPM_PREFIX:-$TARGET_HOME/.local/codex-qwen}"
  QWEN_CODEX_LMSTUDIO_MODEL="${QWEN_CODEX_LMSTUDIO_MODEL:-${LMSTUDIO_CODING_AGENT_MODEL:-nex-n2-mini}}"
  LMSTUDIO_USER_SERVICE_NAME="${LMSTUDIO_USER_SERVICE_NAME:-lmstudio-serve.service}"
  LMSTUDIO_SERVER_START_EXTRA="${LMSTUDIO_SERVER_START_EXTRA:-}"
}
