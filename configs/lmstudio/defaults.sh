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
LMSTUDIO_CODING_AGENT_MODEL="unsloth/qwen3.6-35b-a3b"

# Autocomplete model key
LMSTUDIO_AUTOCOMPLETE_MODEL="qwen2.5-coder-1.5b-instruct"

# ── LM Studio — lms context / GPU / parallelism coding-agent ──────────────────
# Context window in tokens for the primary coding-agent model
LMSTUDIO_CODING_AGENT_CONTEXT="163840"

# GPU offload target for the coding agent: "max" | "off" | 0..1 float
LMSTUDIO_CODING_AGENT_GPU="max"

# Maximum parallel predictions for the coding agent (set 1 = single session)
LMSTUDIO_CODING_AGENT_PARALLEL="1"

# ── LM Studio — autocomplete context / GPU / parallelism ─────────────────────
LMSTUDIO_AUTOCOMPLETE_CONTEXT="32768"
LMSTUDIO_AUTOCOMPLETE_GPU="max"
LMSTUDIO_AUTOCOMPLETE_PARALLEL="8"

# ── LM Studio — lms load -c / --gpu / --parallel (preloaded on boot) ──────────
# Denormalised aliases for serve.env / lmstudio-boot.sh to avoid bash fallback
# indirection when parsed by defaults.py (which can't evaluate ${VAR:-fallback}).
LMSTUDIO_BOOT_CONTEXT="${LMSTUDIO_CODING_AGENT_CONTEXT}"
LMSTUDIO_BOOT_GPU="${LMSTUDIO_CODING_AGENT_GPU}"
LMSTUDIO_BOOT_PARALLEL="${LMSTUDIO_CODING_AGENT_PARALLEL}"

# ── LM Studio — boot / daemon behaviour ──────────────────────────────────────
LMSTUDIO_BOOT_PRELOAD="1"            # auto-load coding-agent model on boot
LMSTUDIO_DAEMON_SETTLE_SECONDS="8"   # wait after lms daemon up before loading
LMSTUDIO_ENABLE_LOCAL_SERVICE="1"
LMSTUDIO_RUN_INSTALLER_CLI_BUNDLE="1"
LMSTUDIO_CUDA_VISIBLE_DEVICES=""
LMSTUDIO_LLM_RUNTIME_ALIAS="llama.cpp-linux-x86_64-nvidia-cuda12-avx2@2.13.0"

# ── Local Codex — context window ─────────────────────────────────────────────
QWEN_CODEX_CONTEXT_WINDOW="163840"

# ── Local Codex — other defaults ─────────────────────────────────────────────
QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT="131072"
QWEN_CODEX_REASONING_EFFORT="high"
QWEN_CODEX_LOCAL_PROVIDER="lmstudio"
QWEN_CODEX_TTS_VOICE="af_heart"
CODEX_TTS_VOICE="af_bella"

# ── Wrappers ─────────────────────────────────────────────────────────────────
QWEN_CODEX_WAIT_FOR_FOLLOWUP="1"

# ── Kilo CLI settings ───────────────────────────────────────────────────────
KILO_TTS_VOICE="af_sarah"
KILO_AUTO_APPROVE="1"               # Enable autonomous mode (--auto) by default
KILO_AGENT_WAIT_FOR_FOLLOWUP="1"

# ── Workspace / command-center agent tracker ─────────────────────────────────
AGENT_COMMAND_CENTER_WORKSPACE_COUNT="8"
AGENT_COMMAND_CENTER_QWEN_PARALLELISM="1"
