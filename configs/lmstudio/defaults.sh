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
# before passing to lms load via serve.env / lmstudio-boot.sh. The artifact
# metadata mirrors linux_lmstudio_local_agents, which owns model downloads and
# boot loading; Qwen4-35B-A3B is the default main coding model there.
LMSTUDIO_CODING_AGENT_MODEL="qwen4-35b-a3b"
LMSTUDIO_CODING_AGENT_DOWNLOAD_URL="https://huggingface.co/OS-Software/Qwen4-35B-A3B-Uncensored-Heretic-v3-GGUF/resolve/a31d2884817f3a887bf3df014d9ac4106a287b18/Qwen4-35B-A3B-Uncensored-Heretic-v3-GSQ-RCO-IQ3_S-00001-of-00002.gguf?download=true"
LMSTUDIO_CODING_AGENT_MODEL_PATH="OS-Software/Qwen4-35B-A3B-Uncensored-Heretic-v3-GGUF/Qwen4-35B-A3B-Uncensored-Heretic-v3-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
LMSTUDIO_CODING_AGENT_MODEL_SHA256="4cceb1c7df15d71fb6246a1f0330aad2e2bb323bdae1d5989252f045db42c116"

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
LMLA_BOOT_CONTEXT="${LMSTUDIO_CODING_AGENT_CONTEXT}"
LMLA_BOOT_GPU="${LMSTUDIO_CODING_AGENT_GPU}"
LMLA_BOOT_PARALLEL="${LMSTUDIO_CODING_AGENT_PARALLEL}"

# ── LM Studio — boot / daemon behaviour ──────────────────────────────────────
# Boot autoload is owned per-model by model-profiles.json (`default_startup`),
# not this flag. Qwen4-35B-A3B is the default main coding profile in the owner's
# catalog. Kept at 0 for clarity; no code path currently reads it.
ACC_LMSTUDIO_BOOT_PRELOAD="0"            # (inert) real control lives in default_startup
LMLA_DOWNLOAD_MODELS="1"         # set 0 only for offline/test installation
LMLA_DAEMON_SETTLE_SECONDS="8"   # wait after lms daemon up before loading
LMLA_ENABLE_LOCAL_SERVICE="1"
ACC_LMSTUDIO_RUN_INSTALLER_CLI_BUNDLE="1"
LMLA_CUDA_VISIBLE_DEVICES=""
LMLA_LLM_RUNTIME_ALIAS="llama.cpp-linux-x86_64-nvidia-cuda12-avx2@2.89.0"

# ── Local Codex — context window ─────────────────────────────────────────────
QWEN_CODEX_CONTEXT_WINDOW="131072"

# ── Local Codex — other defaults ─────────────────────────────────────────────
QWEN_CODEX_COMMAND="qwen"
# Isolated tracked launcher the dispatcher execs for the `qwen` kind. Kept
# distinct from the plain `qwen` front-end provisioned by linux_codex_claude_code_setup.
QWEN_CODEX_LAUNCHER_COMMAND="qwen-local"
QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT="114688"
QWEN_CODEX_REASONING_EFFORT="high"
QWEN_CODEX_LOCAL_PROVIDER="lmstudio"
QWEN_CODEX_TTS_VOICE="af_heart"
CODEX_TTS_VOICE="af_aoede"
# TTS speed/volume are owned by the agent-tts engine and resolve as: ATTS_* env
# var (if set) > `acc speed` / `acc volume` saved value > the built-in default
# (speed 1.5, volume 1000). Leave these unset so the acc speed/volume commands
# govern out of the box; assign a value here only to force a fixed install-wide
# override. The legacy ACC_TTS_* names are still honored.
# ATTS_SPEED="1.5"
# ATTS_VOLUME_PERCENT="1000"
QWEN_CODEX_TTS_MODEL_URL="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx"
QWEN_CODEX_TTS_VOICES_URL="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin"
# sha256 pins for the kokoro-onnx model-files-v1.0 release assets. Verified
# after every download (and against pre-existing files); a missing or
# mismatching pin fails the install closed. Never leave these empty.
QWEN_CODEX_TTS_MODEL_SHA256="7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5"
QWEN_CODEX_TTS_VOICES_SHA256="bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"
CODEX_TTS_MODEL_URL="${QWEN_CODEX_TTS_MODEL_URL}"
CODEX_TTS_VOICES_URL="${QWEN_CODEX_TTS_VOICES_URL}"
CODEX_TTS_MODEL_SHA256="${QWEN_CODEX_TTS_MODEL_SHA256}"
CODEX_TTS_VOICES_SHA256="${QWEN_CODEX_TTS_VOICES_SHA256}"

# The Local/Qwen (qa) status line matches Codex's rich native default (tokens
# used, input/output totals, git branch, branch changes, ...), excluding only
# the 5-hour/weekly rate limits which the dedicated taskbar bar owns. Used as the
# fallback when the claude_code_status_bar field-selection file is unavailable.
QWEN_CODEX_STATUS_LINE=(
  "model-with-reasoning"
  "current-dir"
  "git-branch"
  "context-remaining"
  "branch-changes"
  "used-tokens"
  "total-input-tokens"
  "total-output-tokens"
)

# ── OpenRouter Codex (oa) — isolated Codex on OpenRouter ─────────────────────
# A second isolated Codex instance, modeled on the Local/Qwen one, that talks to
# the OpenRouter HTTP API instead of a local LM Studio server. `oa` is the
# user-facing tracking-aware agent; `openr` opens the same OpenRouter Codex home
# as a plain, un-tracked launcher.
#
# `oa` is standardized on `ca`/`qa`: it is a thin front-end that routes through
# the agent-command-center dispatcher (prompt joining, default `/goal`, `-l/-m/-h`
# reasoning selection), which then execs the isolated tracked launcher installed
# under OPENROUTER_CODEX_LAUNCHER_COMMAND. Keeping the front-end/launcher split
# means the multi-word/goal/effort logic lives in one place instead of being
# duplicated in this wrapper.
#
# The model is configurable at install time via OPENROUTER_CODEX_MODEL (the
# command-center model configurator writes it here); the OpenRouter API key is
# read at runtime from the OPENROUTER_API_KEY env var or the project repo `.env`
# (the same OpenRouter key file the Kitty title integration consumes).
OPENROUTER_CODEX_COMMAND="oa"
# Isolated tracked launcher the dispatcher execs for the `openrouter` kind. Kept
# distinct from the `oa` front-end so the front-end can route through the
# dispatcher without recursing back into itself.
OPENROUTER_CODEX_LAUNCHER_COMMAND="openrouter"
OPENROUTER_CODEX_PLAIN_COMMAND="openr"
OPENROUTER_CODEX_MODEL="${OPENROUTER_CODEX_MODEL:-stealth/ox-alpha}"
OPENROUTER_CODEX_PROVIDER="openrouter"

OPENROUTER_CODEX_PROVIDER_NAME="OpenRouter"
OPENROUTER_CODEX_BASE_URL="https://openrouter.ai/api/v1"
OPENROUTER_CODEX_ENV_KEY="OPENROUTER_API_KEY"
OPENROUTER_CODEX_CONTEXT_WINDOW="131072"
OPENROUTER_CODEX_AUTO_COMPACT_TOKEN_LIMIT="114688"
OPENROUTER_CODEX_REASONING_EFFORT="high"
# stealth/* models run on shared experimental capacity and answer long-context
# turns with 429 Too Many Requests far more often than paid slugs. Codex's stock
# retry budget (4/5) gives up within seconds and surfaces "exceeded retry limit",
# so raise both budgets and the idle timeout for this provider.
OPENROUTER_CODEX_REQUEST_MAX_RETRIES="${OPENROUTER_CODEX_REQUEST_MAX_RETRIES:-10}"
OPENROUTER_CODEX_STREAM_MAX_RETRIES="${OPENROUTER_CODEX_STREAM_MAX_RETRIES:-15}"
OPENROUTER_CODEX_STREAM_IDLE_TIMEOUT_MS="${OPENROUTER_CODEX_STREAM_IDLE_TIMEOUT_MS:-300000}"
# New, previously-unused energetic female voice reserved for the OpenRouter agent
# (the Kokoro voice registry in linux_codex_claude_code_tts_announcements maps the
# `openrouter` kind to this default).
OPENROUTER_CODEX_TTS_VOICE="af_jessica"

# Matches the Codex/Qwen rich default status line (see QWEN_CODEX_STATUS_LINE).
OPENROUTER_CODEX_STATUS_LINE=(
  "model-with-reasoning"
  "current-dir"
  "git-branch"
  "context-remaining"
  "branch-changes"
  "used-tokens"
  "total-input-tokens"
  "total-output-tokens"
)

# ── NVIDIA Codex (na) — isolated Codex on the NVIDIA build API ────────────────
# A third isolated Codex instance, modeled exactly on the OpenRouter one, that
# talks to the NVIDIA build HTTP API (integrate.api.nvidia.com, OpenAI-compatible)
# instead of OpenRouter. `na` is the user-facing tracking-aware agent; `nvi`
# opens the same NVIDIA Codex home as a plain, un-tracked launcher.
#
# Like `oa`, `na` is a thin front-end that routes through the agent-command-center
# dispatcher (prompt joining, default `/goal`, `-l/-m/-h` reasoning selection),
# which then execs the isolated tracked launcher installed under
# NVIDIA_CODEX_LAUNCHER_COMMAND. `nr` resumes the most recent NVIDIA session.
#
# The model is configurable via NVIDIA_CODEX_MODEL; the NVIDIA API key is read at
# runtime from the NVIDIA_API_KEY env var or the project repo `.env`.
NVIDIA_CODEX_COMMAND="na"
# Isolated tracked launcher the dispatcher execs for the `nvidia` kind. Kept
# distinct from the `na` front-end so the front-end can route through the
# dispatcher without recursing back into itself.
NVIDIA_CODEX_LAUNCHER_COMMAND="nvidia"
NVIDIA_CODEX_PLAIN_COMMAND="nvi"
# Default to deepseek-v4-pro (a healthy NVIDIA-hosted model). Switch any time via
# NVIDIA_CODEX_MODEL or the TUI `/model` picker.
NVIDIA_CODEX_MODEL="${NVIDIA_CODEX_MODEL:-deepseek-ai/deepseek-v4-pro}"
NVIDIA_CODEX_PROVIDER="nvidia"
NVIDIA_CODEX_PROVIDER_NAME="NVIDIA"
# Upstream NVIDIA build endpoint (Chat-Completions-only). Codex >=0.116 dropped
# `wire_api = "chat"` and speaks ONLY the Responses API, which NVIDIA 404s. So a
# local Responses->Chat proxy (src/nvidia_proxy, run as a user
# service) sits in front: Codex points at the proxy with wire_api="responses",
# and the proxy forwards to this upstream as Chat Completions.
NVIDIA_CODEX_BASE_URL="https://integrate.api.nvidia.com/v1"
NVIDIA_CODEX_ENV_KEY="NVIDIA_API_KEY"
NVIDIA_CODEX_WIRE_API="responses"
# Local Responses->Chat proxy the Codex config actually targets. The proxy
# forwards the NVIDIA API key bearer header, so the host must stay loopback
# (127.0.0.1, ::1, localhost); lib/nvidia_codex.sh and the proxy script both
# fail closed on any non-loopback value.
NVIDIA_CODEX_PROXY_HOST="127.0.0.1"
NVIDIA_CODEX_PROXY_PORT="11435"
NVIDIA_CODEX_PROXY_SERVICE="nvidia-responses-proxy.service"
NVIDIA_CODEX_PROVIDER_BASE_URL="http://${NVIDIA_CODEX_PROXY_HOST}:${NVIDIA_CODEX_PROXY_PORT}/v1"
# Full model context window (not the 16k max-output cap from the API snippet).
NVIDIA_CODEX_CONTEXT_WINDOW="131072"
NVIDIA_CODEX_AUTO_COMPACT_TOKEN_LIMIT="114688"
NVIDIA_CODEX_REASONING_EFFORT="high"
# Energetic, previously-unused female voice reserved for the NVIDIA agent (the
# Kokoro voice registry in linux_codex_claude_code_tts_announcements maps the
# `nvidia` kind to this default).
NVIDIA_CODEX_TTS_VOICE="af_sarah"

# Matches the Codex/Qwen rich default status line (see QWEN_CODEX_STATUS_LINE).
NVIDIA_CODEX_STATUS_LINE=(
  "model-with-reasoning"
  "current-dir"
  "git-branch"
  "context-remaining"
  "branch-changes"
  "used-tokens"
  "total-input-tokens"
  "total-output-tokens"
)

# ── Wrappers ─────────────────────────────────────────────────────────────────
QWEN_CODEX_WAIT_FOR_FOLLOWUP="1"
OPENROUTER_CODEX_WAIT_FOR_FOLLOWUP="1"
NVIDIA_CODEX_WAIT_FOR_FOLLOWUP="1"

# ── Command-center agent tracker ─────────────────────────────────────────────
ACC_QWEN_PARALLELISM="1"

# agent_command_center_apply_target_defaults — Populate target-home defaults.
# Parameters: none; reads TARGET_HOME and LMSTUDIO_CODING_AGENT_MODEL from the shell.
# Returns: 0 when defaults are populated, or 1 if TARGET_HOME is empty.
agent_command_center_apply_target_defaults() {
  printf 'parameters=none\n' >&2
  if [ -z "${TARGET_HOME:-}" ]; then
    printf 'TARGET_HOME must be set before applying Agent Command Center defaults.\n' >&2
    printf '1\n' >&2
    return 1
  fi

  QWEN_CODEX_HOME="${QWEN_CODEX_HOME:-$TARGET_HOME/.codex-qwen}"
  QWEN_CODEX_NPM_PREFIX="${QWEN_CODEX_NPM_PREFIX:-$TARGET_HOME/.local/codex-qwen}"
  QWEN_CODEX_LMSTUDIO_MODEL="${QWEN_CODEX_LMSTUDIO_MODEL:-${LMSTUDIO_CODING_AGENT_MODEL:-qwen4-35b-a3b}}"
  OPENROUTER_CODEX_HOME="${OPENROUTER_CODEX_HOME:-$TARGET_HOME/.codex-openrouter}"
  OPENROUTER_CODEX_NPM_PREFIX="${OPENROUTER_CODEX_NPM_PREFIX:-$TARGET_HOME/.local/codex-openrouter}"
  NVIDIA_CODEX_HOME="${NVIDIA_CODEX_HOME:-$TARGET_HOME/.codex-nvidia}"
  NVIDIA_CODEX_NPM_PREFIX="${NVIDIA_CODEX_NPM_PREFIX:-$TARGET_HOME/.local/codex-nvidia}"
  LMLA_USER_SERVICE_NAME="${LMLA_USER_SERVICE_NAME:-lmstudio-serve.service}"
  LMLA_SERVER_START_EXTRA="${LMLA_SERVER_START_EXTRA:-}"
  printf '0\n' >&2
  return 0
}

# Initial programming policy selection, persisted by installer postflight.
ACC_PP_DEFAULT_SKILLS="${ACC_PP_DEFAULT_SKILLS:-v2:commits,v2:worktree,v2:workflow,v2:docs,v2:testing}"
