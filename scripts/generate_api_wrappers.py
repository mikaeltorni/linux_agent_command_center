#!/usr/bin/env python3
"""
generate_api_wrappers.py — Generate FreeLLMAPI Codex wrapper scripts.

Components:
  - coding_model_rank_markdown(): Builds a documented coding-priority fallback list.
  - toml_string(): Escapes a Python string for TOML output.
  - generate_api_config(): Creates Codex config.toml for FreeLLMAPI.
  - generate_api_model_catalog(): Creates Codex metadata for the routed model.
  - generate_api_wrapper(): Creates the base `api` wrapper script.
  - generate_numbered_api_wrapper(): Creates optional `api1` ... wrappers.
  - write_wrappers(): Writes wrapper scripts and rank documentation.
  - main(): CLI entry point driven by environment variables.

The generated wrappers point Codex at a local Responses-API compatibility
proxy. The proxy forwards to FreeLLMAPI's `/v1/chat/completions` endpoint with
`model=auto`, leaving budget exhaustion and provider fallback decisions to
FreeLLMAPI itself.

Usage:
  TARGET_HOME=/home/mk FREELLMAPI_BASE_URL=http://localhost:3001/v1 \
    FREELLMAPI_MODEL=auto FREELLMAPI_TTS_VOICE=af_bella \
    python3 scripts/generate_api_wrappers.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys

from scripts.wrapper_template import validate_count


def log(level: str, message: str) -> None:
    """Write a leveled wrapper-generation diagnostic to stderr."""
    print(f"[{level.upper()}] {message}", file=sys.stderr)


CODING_MODEL_RANKS: tuple[str, ...] = (
    "Gemini 2.5 Pro",
    "GPT-4.1 (GitHub)",
    "Qwen3 Coder 480B (free)",
    "GLM-4.5 Air (free)",
    "GPT-OSS 120B (Groq)",
    "GPT-OSS 120B (free)",
    "GPT-OSS 120B (CF)",
    "Qwen3 235B",
    "Gemini 2.5 Flash",
    "Codestral",
    "Mistral Large 3",
    "Devstral",
    "Mistral Medium 3.5",
    "GLM-4.7 Flash (CF)",
    "Ling 2.6 Flash (free)",
    "Llama 4 Scout",
    "Llama 4 Scout (CF)",
    "MiniMax M2.5 (free)",
    "Qwen3-Next 80B (free)",
    "Trinity Large Preview (free)",
    "Nemotron 3 Super 120B (free)",
    "Hermes 3 405B (free)",
    "Magistral Medium",
    "Llama 3.3 70B (OR free)",
    "Llama 3.3 70B fp8-fast (CF)",
    "Llama 3.3 70B",
    "Qwen3 32B (Groq)",
    "Gemini 2.5 Flash-Lite",
    "GPT-OSS 20B (Groq)",
    "GPT-OSS 20B (free)",
    "Nemotron 3 Nano 30B (free)",
    "Llama 3.1 8B Instant",
)


def coding_model_rank_markdown() -> str:
    """Build Markdown documentation for the FreeLLMAPI coding fallback order.

    Returns:
        A Markdown string containing every model from the supplied fallback-chain
        screenshot, ordered by expected coding ability.
    """
    lines = [
        "# FreeLLMAPI Coding Fallback Rank",
        "",
        "Use this order in the FreeLLMAPI Fallback page when optimizing for coding ability.",
        "The Codex wrapper uses `model=auto`; FreeLLMAPI should advance down this chain when a higher-ranked model exhausts budget, rate limit, or fails.",
        "",
    ]
    lines.extend(f"{index}. {name}" for index, name in enumerate(CODING_MODEL_RANKS, start=1))
    lines.append("")
    return "\n".join(lines)


def toml_string(value: str) -> str:
    """Escape a string for simple TOML double-quoted output.

    Args:
        value: Raw string value.

    Returns:
        TOML-compatible double-quoted string content including the quotes.
    """
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def generate_api_config(proxy_base_url: str, model: str) -> str:
    """Generate Codex configuration for the FreeLLMAPI custom provider.

    Args:
        proxy_base_url: Local Responses-compatible proxy `/v1` endpoint.
        model: Model identifier to request; `auto` delegates routing to FreeLLMAPI.

    Returns:
        Complete `config.toml` content for `CODEX_HOME`.
    """
    base_url_toml = toml_string(proxy_base_url)
    model_toml = toml_string(model)
    return f"""model_provider = "freellmapi"
model = {model_toml}
model_catalog_json = "model-catalog.json"
approval_policy = "never"
sandbox_mode = "danger-full-access"
model_supports_reasoning_summaries = false

[model_providers.freellmapi]
name = "FreeLLMAPI"
base_url = {base_url_toml}
env_key = "FREELLMAPI_API_KEY"
wire_api = "responses"
requires_openai_auth = false
request_max_retries = 1
stream_max_retries = 1
stream_idle_timeout_ms = 300000

[history]
persistence = "save-all"
"""


def generate_api_model_catalog(model: str, context_window: int = 163840) -> str:
    """Generate Codex model metadata for the FreeLLMAPI routed model.

    Args:
        model: Model identifier requested from FreeLLMAPI.
        context_window: Conservative context window metadata for Codex.

    Returns:
        JSON text for Codex `model-catalog.json`.
    """
    entry = {
        "slug": model,
        "display_name": "FreeLLMAPI Auto" if model == "auto" else model,
        "description": "FreeLLMAPI routed model",
        "default_reasoning_level": "medium",
        "supported_reasoning_levels": [
            {"effort": "low", "description": "Fast responses with lighter reasoning"},
            {"effort": "medium", "description": "Balanced coding responses"},
            {"effort": "high", "description": "Deeper reasoning when the selected provider supports it"},
        ],
        "shell_type": "shell_command",
        "visibility": "list",
        "supported_in_api": True,
        "priority": 0,
        "additional_speed_tiers": [],
        "service_tiers": [],
        "availability_nux": None,
        "upgrade": None,
        "base_instructions": "",
        "supports_reasoning_summaries": False,
        "default_reasoning_summary": "none",
        "support_verbosity": False,
        "apply_patch_tool_type": "freeform",
        "web_search_tool_type": "text",
        "truncation_policy": {"mode": "tokens", "limit": 10000},
        "supports_parallel_tool_calls": True,
        "supports_streaming": True,
        "supports_function_calling": True,
        "supports_image_detail_original": False,
        "context_window": context_window,
        "max_context_window": context_window,
        "effective_context_window_percent": 95,
        "experimental_supported_tools": [],
        "input_modalities": ["text"],
        "supports_search_tool": False,
    }
    return json.dumps({"models": [entry]}, indent=2) + "\n"


def generate_api_wrapper(
    home: Path,
    base_url: str,
    model: str,
    voice: str,
    label: str = "API",
    proxy_host: str = "127.0.0.1",
    proxy_port: int = 3311,
) -> str:
    """Generate the base FreeLLMAPI wrapper script.

    Args:
        home: Target user's home directory.
        base_url: FreeLLMAPI OpenAI-compatible `/v1` endpoint.
        model: Model identifier to request; `auto` delegates selection to FreeLLMAPI.
        voice: TTS voice id.
        label: Agent label shown in the tracker.
        proxy_host: Local compatibility proxy bind host.
        proxy_port: Local compatibility proxy bind port.

    Returns:
        Complete bash wrapper content.
    """
    codex_home = home / ".codex-api"
    return f"""#!/usr/bin/env bash
set -euo pipefail

export CODEX_HOME="${{FREELLMAPI_CODEX_HOME:-{codex_home}}}"
export CODEX_AGENT_LABEL="${{CODEX_AGENT_LABEL:-{label}}}"
export CODEX_AGENT_DISPLAY="${{CODEX_AGENT_DISPLAY:-API}}"
export CODEX__TTS_VOICE="${{CODEX__TTS_VOICE:-{voice}}}"
export FREELLMAPI_API_KEY="${{FREELLMAPI_API_KEY:-${{OPENAI_API_KEY:-freellmapi-dev-key}}}}"
export FREELLMAPI_TARGET_BASE_URL="${{FREELLMAPI_BASE_URL:-{base_url}}}"
export FREELLMAPI_PROXY_HOST="${{FREELLMAPI_PROXY_HOST:-{proxy_host}}}"
export FREELLMAPI_PROXY_PORT="${{FREELLMAPI_PROXY_PORT:-{proxy_port}}}"
export FREELLMAPI_MODEL="${{FREELLMAPI_MODEL:-{model}}}"
export CODEX_AGENT_SKIP_TRACKER=1
tracker="$HOME/.local/bin/codex-agent-tracker"
proxy_script="$CODEX_HOME/freellmapi_responses_proxy.py"
agent_run_id="api-$$-$(date +%s)-${{RANDOM:-0}}"
tracking_active=0

start_agent_tracking() {{
  if [ -x "$tracker" ]; then
    "$tracker" start --quiet --token "$agent_run_id" --label "$CODEX_AGENT_LABEL" --kind api --pid "$$" --cwd "$PWD" --command "api $*" --voice "$CODEX__TTS_VOICE" --codex-home "$CODEX_HOME" --project-path "${{CODEX_AGENT_PROJECT_PATH:-}}" --project-name "${{CODEX_AGENT_PROJECT_NAME:-}}" --instance-number "${{CODEX_AGENT_INSTANCE:-}}" --agent-display "$CODEX_AGENT_DISPLAY" --queue-id "${{CODEX_AGENT_QUEUE_ID:-}}" || true
    tracking_active=1
  fi
}}

finish_agent_tracking() {{
  local status="${{1:-$?}}"
  trap - EXIT INT TERM
  if [ "$tracking_active" = "1" ] && [ -x "$tracker" ]; then
    "$tracker" finish --quiet --token "$agent_run_id" --status "$status" || true
    tracking_active=0
  fi
}}

ensure_freellmapi_proxy() {{
  local log_dir="${{AGENT_COMMAND_CENTER_LOG_DIR:-$HOME/projects/agent_command_center/.log}}"
  mkdir -p "$log_dir"
  if python3 - "$FREELLMAPI_PROXY_HOST" "$FREELLMAPI_PROXY_PORT" <<'PY' >/dev/null 2>&1
import sys
from urllib.request import urlopen
host, port = sys.argv[1], sys.argv[2]
urlopen(f"http://{{host}}:{{port}}/health", timeout=0.5).read()
PY
  then
    return 0
  fi
  if [ ! -f "$proxy_script" ]; then
    printf 'FreeLLMAPI compatibility proxy missing: %s\\n' "$proxy_script" >&2
    return 1
  fi
  if command -v setsid >/dev/null 2>&1; then
    setsid -f python3 "$proxy_script" --host "$FREELLMAPI_PROXY_HOST" --port "$FREELLMAPI_PROXY_PORT" \\
      >>"$log_dir/freellmapi-responses-proxy.log" 2>&1
  else
    nohup python3 "$proxy_script" --host "$FREELLMAPI_PROXY_HOST" --port "$FREELLMAPI_PROXY_PORT" \\
      >>"$log_dir/freellmapi-responses-proxy.log" 2>&1 &
  fi
  sleep 0.4
}}

ensure_freellmapi_backend() {{
  local backend_status
  backend_status="$(python3 - "$FREELLMAPI_TARGET_BASE_URL" "$FREELLMAPI_API_KEY" <<'PY'
import json
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen
base_url = sys.argv[1].rstrip("/")
api_key = sys.argv[2]
request = Request(
    f"{base_url}/chat/completions",
    data=json.dumps({{"model": "auto", "messages": [{{"role": "user", "content": "ping"}}], "max_tokens": 1}}).encode(),
    headers={{"content-type": "application/json", "authorization": f"Bearer {{api_key}}"}},
    method="POST",
)
try:
    urlopen(request, timeout=2).read()
    print("ok")
except HTTPError as exc:
    body = exc.read().decode("utf-8", errors="replace")
    if exc.code == 429 and "All models exhausted" in body:
        print("no_provider_keys")
    elif exc.code in (401, 403):
        print("bad_unified_key")
    else:
        print(f"http_error:{{exc.code}}:{{body}}")
except Exception as exc:
    print(f"unreachable:{{exc}}")
PY
)"
  case "$backend_status" in
    ok)
      return 0
      ;;
    no_provider_keys)
      cat >&2 <<EOF
FreeLLMAPI is running, but it has no usable provider keys yet.

Open http://localhost:5173, add at least one provider key on the Keys page,
copy the unified key from the Keys page header, and retry api.
EOF
      return 1
      ;;
    bad_unified_key)
      cat >&2 <<EOF
FreeLLMAPI rejected FREELLMAPI_API_KEY.

Open http://localhost:5173, copy the unified API key from the Keys page header,
then set FREELLMAPI_API_KEY to that value and retry api.
EOF
      return 1
      ;;
  esac
  cat >&2 <<EOF
FreeLLMAPI backend is not reachable at $FREELLMAPI_TARGET_BASE_URL.

Start FreeLLMAPI first:
  git clone https://github.com/tashfeenahmed/freellmapi.git "$HOME/projects/freellmapi"
  cd "$HOME/projects/freellmapi"
  npm install
  npm run dev

Then open http://localhost:3001, add provider keys, and retry api.
EOF
  return 1
}}

trap 'status=$?; finish_agent_tracking "$status"; exit "$status"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

ensure_freellmapi_proxy
ensure_freellmapi_backend
start_agent_tracking
set +e
exec "{home}/.local/bin/codex" \\
  -c sandbox_permissions="danger-full-access" \\
  -c approval_policy="never" \\
  -m "{model}" \\
  "$@"
status=$?
set -e
finish_agent_tracking "$status"
exit "$status"
"""


def generate_numbered_api_wrapper(index: int, home: Path, voice: str) -> str:
    """Generate a numbered API wrapper that delegates to the base `api` command.

    Args:
        index: Wrapper number.
        home: Target user's home directory.
        voice: TTS voice id.

    Returns:
        Complete bash wrapper content.
    """
    return f"""#!/usr/bin/env bash
set -euo pipefail

export CODEX_AGENT_LABEL="API {index}"
export CODEX_AGENT_DISPLAY="API"
export CODEX__TTS_VOICE="{voice}"
exec "{home}/.local/bin/api" "$@"
"""


def write_wrappers(home: Path, bin_dir: Path, base_url: str, model: str, voice: str, count: int) -> list[Path]:
    """Write FreeLLMAPI wrappers and rank documentation.

    Args:
        home: Target user's home directory.
        bin_dir: Directory for executable wrappers.
        base_url: FreeLLMAPI endpoint.
        model: Model identifier.
        voice: TTS voice id.
        count: Number of numbered wrappers to generate.

    Returns:
        Paths written by this function.
    """
    bin_dir.mkdir(parents=True, exist_ok=True)
    codex_home = home / ".codex-api"
    codex_home.mkdir(parents=True, exist_ok=True)

    written: list[Path] = []
    api_path = bin_dir / "api"
    api_path.write_text(generate_api_wrapper(home, base_url, model, voice), encoding="utf-8")
    api_path.chmod(0o755)
    written.append(api_path)

    config_path = codex_home / "config.toml"
    proxy_base_url = os.environ.get("FREELLMAPI_PROXY_BASE_URL", "http://127.0.0.1:3311/v1")
    config_path.write_text(generate_api_config(proxy_base_url, model), encoding="utf-8")
    written.append(config_path)

    catalog_path = codex_home / "model-catalog.json"
    catalog_path.write_text(generate_api_model_catalog(model), encoding="utf-8")
    written.append(catalog_path)

    proxy_source = Path(__file__).resolve().with_name("freellmapi_responses_proxy.py")
    proxy_target = codex_home / "freellmapi_responses_proxy.py"
    proxy_target.write_text(proxy_source.read_text(encoding="utf-8"), encoding="utf-8")
    proxy_target.chmod(0o755)
    written.append(proxy_target)

    for index in range(1, count + 1):
        path = bin_dir / f"api{index}"
        path.write_text(generate_numbered_api_wrapper(index, home, voice), encoding="utf-8")
        path.chmod(0o755)
        written.append(path)

    rank_path = codex_home / "fallback-chain-coding-rank.md"
    rank_path.write_text(coding_model_rank_markdown(), encoding="utf-8")
    written.append(rank_path)

    log("info", f"Wrote FreeLLMAPI wrapper assets to {bin_dir} and {codex_home}")
    return written


def main() -> int:
    """Generate FreeLLMAPI wrapper assets from environment variables.

    Returns:
        0 on success, non-zero on configuration or filesystem errors.
    """
    try:
        home = Path(os.environ["TARGET_HOME"])
    except KeyError as exc:
        log("error", f"TARGET_HOME not set ({exc})")
        return 1

    base_url = os.environ.get("FREELLMAPI_BASE_URL", "http://localhost:3001/v1")
    model = os.environ.get("FREELLMAPI_MODEL", "auto")
    voice = os.environ.get("FREELLMAPI_TTS_VOICE", os.environ.get("QWEN_CODEX_TTS_VOICE", "af_bella"))
    try:
        count = int(os.environ.get("FREELLMAPI_WRAPPER_COUNT", "10"))
    except ValueError as exc:
        log("warn", f"Invalid FREELLMAPI_WRAPPER_COUNT ({exc}), defaulting to 10")
        count = 10

    try:
        write_wrappers(home, home / ".local" / "bin", base_url, model, voice, validate_count(count))
        return 0
    except Exception as exc:
        log("error", f"Error writing FreeLLMAPI wrappers: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
