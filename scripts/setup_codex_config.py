#!/usr/bin/env python3
"""
setup_codex_config.py — Build a per-wrapper Codex agent config object as JSON.

Components:
  - log(level, msg): Leveled logging helper routed through logging_utils.
  - _DEFAULTS: Inline dict of canonical default configuration values.
  - _get_env_or_default(key, fallback_key): Retrieve env var or default value.
  - build_config(profile, home, codex_home, model, context, auto_compact, reasoning, local_provider, provider):
    Assemble the complete config dict with all required keys.
  - main(): CLI entry point — prints JSON to stdout.

Output JSON keys: model, model_context_window, model_auto_compact_token_limit,
model_reasoning_effort, oss_provider, profile, provider, model_catalog_json.

Usage (called from bash):
  python3 setup_codex_config.py [--profile qwen] [--output /path/to/output.json]
"""

import json
import os
from pathlib import Path

try:
    from logging_utils import get_logger, log_leveled
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.logging_utils import get_logger, log_leveled

logger = get_logger(__name__)


# ── Logging helper ───────────────────────────────────────────────────────────

def log(level: str, msg: str) -> None:
    """Record a leveled log message through the centralized logger.

    Args:
        level: Log level string ("info", "warn", or "error"); unknown levels
            fall back to ``INFO``.
        msg: Message text to record under the repository ``.log/`` tree.
    """
    log_leveled(logger, level, msg)


# ── Defaults loading ────────────────────────────────────────────────────────

# ── Inline canonical defaults (previously from configs/lmstudio/defaults.sh) ──

_DEFAULTS: dict[str, str] = {
    "LMSTUDIO_CODING_AGENT_MODEL": "nex-n2-mini",
    "LMSTUDIO_CODING_AGENT_CONTEXT": "131072",
    "QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT": "114688",
    "QWEN_CODEX_REASONING_EFFORT": "high",
    "QWEN_CODEX_LOCAL_PROVIDER": "lmstudio",
}


def _get_env_or_default(key: str, fallback_key: str, defaults: dict) -> str:
    """Return env[key] if set, else the inline default value for fallback_key.

    Args:
        key: Environment variable name to check first.
        fallback_key: Key in defaults dict to fall back to.
        defaults: Canonical inline defaults dict.

    Returns:
        The environment variable value or the default value, or empty string
        if neither is available.
    """
    val = os.environ.get(key)
    if val is not None:
        return val
    return defaults.get(fallback_key, "")


# ── Config assembly ─────────────────────────────────────────────────────────

def build_config(
    profile: str = "qwen",
    home: Path | None = None,
    codex_home: str | None = None,
    model: str | None = None,
    context: str | None = None,
    auto_compact: str | None = None,
    reasoning: str | None = None,
    local_provider: str | None = None,
    provider: str | None = None,
) -> dict:
    """Build a per-wrapper Codex agent config object.

    Sources values from environment variables first, then falls back to
    inline canonical defaults.

    Args:
        profile: Config profile name (e.g. "qwen").
        home: Target user's home directory. Defaults to Path.home().
        codex_home: Codex config directory path. Defaults to ~/.codex.
        model: Model identifier. Overridden by LMSTUDIO_MODEL env var.
        context: Context window size. Overridden by LMSTUDIO_BOOT_CONTEXT env var.
        auto_compact: Auto-compact token limit. Overridden by
            QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT env var.
        reasoning: Reasoning effort level. Overridden by QWEN_CODEX_REASONING_EFFORT env var.
        local_provider: OSS provider name. Overridden by QWEN_CODEX_LOCAL_PROVIDER env var.
        provider: Model provider. Defaults to local_provider or CODEX_MODEL_PROVIDER env var.

    Returns:
        A dict with keys: model, model_context_window, model_auto_compact_token_limit,
        model_reasoning_effort, oss_provider, profile, provider, model_catalog_json.

    Raises:
        ValueError: If context or auto_compact values cannot be converted to int.
    """
    if home is None:
        home = Path.home()
    if codex_home is None:
        codex_home = os.environ.get("CODEX_HOME", str(home / ".codex"))

    # _DEFAULTS is defined at module level (inline canonical defaults).

    model = model or _get_env_or_default("LMSTUDIO_MODEL", "LMSTUDIO_CODING_AGENT_MODEL", _DEFAULTS)
    context = context or _get_env_or_default("LMSTUDIO_BOOT_CONTEXT", "LMSTUDIO_CODING_AGENT_CONTEXT", _DEFAULTS)
    auto_compact = auto_compact or _get_env_or_default(
        "QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT", "QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT", _DEFAULTS
    )
    reasoning = reasoning or _get_env_or_default("QWEN_CODEX_REASONING_EFFORT", "QWEN_CODEX_REASONING_EFFORT", _DEFAULTS)
    local_provider = local_provider or _get_env_or_default(
        "QWEN_CODEX_LOCAL_PROVIDER", "QWEN_CODEX_LOCAL_PROVIDER", _DEFAULTS
    )
    provider = provider or os.environ.get("CODEX_MODEL_PROVIDER", local_provider)

    # Validate numeric fields
    try:
        context_val = int(context) if str(context).isnumeric() else context
    except ValueError:
        log("warn", f"Invalid context value '{context}', using as-is")
        context_val = context

    try:
        auto_compact_val = int(auto_compact) if str(auto_compact).isnumeric() else auto_compact
    except ValueError:
        log("warn", f"Invalid auto_compact value '{auto_compact}', using as-is")
        auto_compact_val = auto_compact

    return {
        "model": model,
        "model_context_window": context_val,
        "model_auto_compact_token_limit": auto_compact_val,
        "model_reasoning_effort": reasoning,
        "oss_provider": local_provider,
        "profile": profile,
        "provider": provider,
        "model_catalog_json": str(Path(codex_home) / "model-catalog.json"),
    }


# ── CLI entry point ─────────────────────────────────────────────────────────

def main() -> int:
    """CLI entry point for setup_codex_config.py.

    Builds the config dict and prints it as JSON to stdout.

    Returns:
        0 on success, non-zero on error.
    """
    try:
        cfg = build_config()
        print(json.dumps(cfg, indent=2))
        return 0
    except Exception as exc:
        log("error", f"Error building config: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
