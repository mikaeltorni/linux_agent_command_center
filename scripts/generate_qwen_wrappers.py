#!/usr/bin/env python3
"""
generate_qwen_wrappers.py — Generate qwen1 … qwen{N} numbered wrapper scripts.

Components:
  - write_wrappers(home, bin_dir, codex_home, npm_prefix, model, local_provider, voice, reasoning_effort, count):
    Generate and write all wrappers to disk.
  - main(): CLI entry point — reads env vars and generates wrappers.

Each wrapper is written to ~/.local/bin/qwen{i} and is a bash script that
sets CODEX_* env vars then execs the real codex binary.

This script is invoked as:
  TARGET_HOME=/home/mk \
  QWEN_CODEX_HOME=${TARGET_HOME}/.codex-qwen \
  QWEN_CODEX_NPM_PREFIX=${TARGET_HOME}/.local/codex-qwen \
  QWEN_CODEX_LMSTUDIO_MODEL=nex-n2-mini \
  QWEN_CODEX_LOCAL_PROVIDER=lmstudio \
  QWEN_CODEX_WRAPPER_COUNT=10 \
  QWEN_CODEX_TTS_VOICE=af_heart \
  QWEN_CODEX_REASONING_EFFORT=high \
  python3 scripts/generate_qwen_wrappers.py
"""

import os
from pathlib import Path

from scripts.logging_utils import get_logger, log_leveled
from scripts.wrapper_template import generate_wrapper_body, validate_count

logger = get_logger(__name__)


# ── Logging helper ───────────────────────────────────────────────────────────

def log(level: str, message: str) -> None:
    """Record a leveled diagnostic message through the centralized logger.

    Args:
        level: Log level string ("info", "warn", or "error"); unknown levels
            fall back to ``INFO``.
        message: Message text to record under the repository ``.log/`` tree.
    """
    log_leveled(logger, level, message)


# ── Write wrappers ──────────────────────────────────────────────────────────

def write_wrappers(
    home: Path,
    bin_dir: Path,
    codex_home: str,
    npm_prefix: str,
    model: str,
    local_provider: str,
    voice: str,
    reasoning_effort: str,
    count: int,
) -> list[Path]:
    """Generate and write all qwen wrapper scripts to disk.

    Args:
        home: Target user's home directory.
        bin_dir: Directory to write wrappers to (e.g. ~/.local/bin).
        codex_home: Path to Codex config directory.
        npm_prefix: NPM prefix path for codex binary.
        model: Model identifier string.
        local_provider: OSS provider name.
        voice: TTS voice id.
        reasoning_effort: Reasoning effort level.
        count: Number of wrappers to generate.

    Returns:
        List of paths to the generated wrapper files.
    """
    bin_dir.mkdir(parents=True, exist_ok=True)
    written = []

    for i in range(1, count + 1):
        p = bin_dir / f"qwen{i}"
        body = generate_wrapper_body(i, codex_home, npm_prefix, model, local_provider, voice, reasoning_effort)
        p.write_text(body, encoding="utf-8")
        p.chmod(0o755)
        written.append(p)

    log("info", f"Wrote {len(written)} qwen wrappers to {bin_dir}")
    return written


# ── CLI entry point ─────────────────────────────────────────────────────────

def main() -> int:
    """CLI entry point for generate_qwen_wrappers.py.

    Reads TARGET_HOME, QWEN_CODEX_*, and CODEX_WRAPPER_COUNT from the
    environment, then generates numbered wrapper scripts.

    Returns:
        0 on success, non-zero on error.
    """
    # Required env vars
    required = {
        "TARGET_HOME": None,
        "QWEN_CODEX_HOME": None,
        "QWEN_CODEX_NPM_PREFIX": None,
        "QWEN_CODEX_LMSTUDIO_MODEL": None,
        "QWEN_CODEX_LOCAL_PROVIDER": None,
        "QWEN_CODEX_TTS_VOICE": None,
        "QWEN_CODEX_REASONING_EFFORT": None,
    }

    for key in required:
        if key not in os.environ:
            log("error", f"Required environment variable {key} is not set")
            return 1

    home = Path(os.environ["TARGET_HOME"])
    bin_dir = home / ".local" / "bin"
    codex_home = os.environ["QWEN_CODEX_HOME"]
    npm_prefix = os.environ["QWEN_CODEX_NPM_PREFIX"]
    model = os.environ["QWEN_CODEX_LMSTUDIO_MODEL"]
    local_provider = os.environ["QWEN_CODEX_LOCAL_PROVIDER"]
    voice = os.environ["QWEN_CODEX_TTS_VOICE"]
    reasoning_effort = os.environ["QWEN_CODEX_REASONING_EFFORT"]

    # Optional: wrapper count (default 10)
    try:
        count = int(os.environ.get("QWEN_CODEX_WRAPPER_COUNT", "10"))
    except ValueError as exc:
        log("warn", f"Invalid QWEN_CODEX_WRAPPER_COUNT ({exc}), defaulting to 10")
        count = 10

    count = validate_count(count)

    try:
        write_wrappers(
            home=home,
            bin_dir=bin_dir,
            codex_home=codex_home,
            npm_prefix=npm_prefix,
            model=model,
            local_provider=local_provider,
            voice=voice,
            reasoning_effort=reasoning_effort,
            count=count,
        )
        return 0
    except Exception as exc:
        log("error", f"Error writing wrappers: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
