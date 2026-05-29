#!/usr/bin/env python3
"""
generate_api_wrappers.py — Generate FreeLLMAPI Codex wrapper scripts.

Components:
  - coding_model_rank_markdown(): Builds a documented coding-priority fallback list.
  - generate_api_wrapper(): Creates the base `api` wrapper script.
  - generate_numbered_api_wrapper(): Creates optional `api1` ... wrappers.
  - write_wrappers(): Writes wrapper scripts and rank documentation.
  - main(): CLI entry point driven by environment variables.

The generated wrappers point Codex's OSS OpenAI-compatible transport at a
FreeLLMAPI `/v1` endpoint and use `model=auto`, leaving budget exhaustion and
provider fallback decisions to FreeLLMAPI itself.

Usage:
  TARGET_HOME=/home/mk FREELLMAPI_BASE_URL=http://localhost:3001/v1 \
    FREELLMAPI_MODEL=auto FREELLMAPI_TTS_VOICE=af_bella \
    python3 scripts/generate_api_wrappers.py
"""

from __future__ import annotations

import os
from pathlib import Path
import sys

from scripts.wrapper_template import validate_count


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


def generate_api_wrapper(home: Path, base_url: str, model: str, voice: str, label: str = "API") -> str:
    """Generate the base FreeLLMAPI wrapper script.

    Args:
        home: Target user's home directory.
        base_url: FreeLLMAPI OpenAI-compatible `/v1` endpoint.
        model: Model identifier to request; `auto` delegates selection to FreeLLMAPI.
        voice: TTS voice id.
        label: Agent label shown in the tracker.

    Returns:
        Complete bash wrapper content.
    """
    codex_home = home / ".codex-api"
    return f"""#!/usr/bin/env bash
set -euo pipefail

export CODEX_HOME="${{CODEX_HOME:-{codex_home}}}"
export CODEX_AGENT_LABEL="${{CODEX_AGENT_LABEL:-{label}}}"
export CODEX_AGENT_DISPLAY="${{CODEX_AGENT_DISPLAY:-API}}"
export CODEX__TTS_VOICE="${{CODEX__TTS_VOICE:-{voice}}}"
export CODEX_OSS_BASE_URL="${{FREELLMAPI_BASE_URL:-{base_url}}}"
export OPENAI_BASE_URL="$CODEX_OSS_BASE_URL"
export OPENAI_API_KEY="${{FREELLMAPI_API_KEY:-${{OPENAI_API_KEY:-freellmapi}}}}"
export CODEX_AGENT_SKIP_TRACKER=1
tracker="$HOME/.local/bin/codex-agent-tracker"
agent_run_id="api-$$-$(date +%s)-${{RANDOM:-0}}"
tracking_active=0

start_agent_tracking() {{
  if [ -x "$tracker" ]; then
    "$tracker" start --quiet --token "$agent_run_id" --label "$CODEX_AGENT_LABEL" --kind api --pid "$$" --cwd "$PWD" --command "api $*" --voice "$CODEX__TTS_VOICE" --codex-home "$CODEX_HOME" --project-path "${{CODEX_AGENT_PROJECT_PATH:-}}" --project-name "${{CODEX_AGENT_PROJECT_NAME:-}}" --workspace "${{CODEX_AGENT_WORKSPACE:-}}" --instance-number "${{CODEX_AGENT_INSTANCE:-}}" --agent-display "$CODEX_AGENT_DISPLAY" --queue-id "${{CODEX_AGENT_QUEUE_ID:-}}" || true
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

trap 'status=$?; finish_agent_tracking "$status"; exit "$status"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

start_agent_tracking
set +e
"/{home}/.local/bin/codex" \
  -c sandbox_permissions="danger-full-access" \
  -c approval_policy="never" \
  -m "{model}" \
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

    for index in range(1, count + 1):
        path = bin_dir / f"api{index}"
        path.write_text(generate_numbered_api_wrapper(index, home, voice), encoding="utf-8")
        path.chmod(0o755)
        written.append(path)

    rank_path = codex_home / "fallback-chain-coding-rank.md"
    rank_path.write_text(coding_model_rank_markdown(), encoding="utf-8")
    written.append(rank_path)

    print(f"[INFO] Wrote FreeLLMAPI wrapper assets to {bin_dir} and {codex_home}", file=sys.stderr)
    return written


def main() -> int:
    """Generate FreeLLMAPI wrapper assets from environment variables.

    Returns:
        0 on success, non-zero on configuration or filesystem errors.
    """
    try:
        home = Path(os.environ["TARGET_HOME"])
    except KeyError as exc:
        print(f"Error: TARGET_HOME not set ({exc})", file=sys.stderr)
        return 1

    base_url = os.environ.get("FREELLMAPI_BASE_URL", "http://localhost:3001/v1")
    model = os.environ.get("FREELLMAPI_MODEL", "auto")
    voice = os.environ.get("FREELLMAPI_TTS_VOICE", os.environ.get("QWEN_CODEX_TTS_VOICE", "af_bella"))
    try:
        count = int(os.environ.get("FREELLMAPI_WRAPPER_COUNT", "10"))
    except ValueError as exc:
        print(f"Error: Invalid FREELLMAPI_WRAPPER_COUNT ({exc}), defaulting to 10.", file=sys.stderr)
        count = 10

    try:
        write_wrappers(home, home / ".local" / "bin", base_url, model, voice, validate_count(count))
        return 0
    except Exception as exc:
        print(f"Error writing FreeLLMAPI wrappers: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
