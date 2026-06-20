#!/usr/bin/env python3
"""
generate_codex_wrappers.py — Generate codex1 … codex{N} numbered wrapper scripts.

Components:
  - log(level, msg): Leveled logging helper routed through logging_utils.
  - validate_count(count): Shared wrapper-count guard imported from
    wrapper_template (kept single-sourced rather than duplicated here).
  - generate_wrapper(index, home, voice): Create a single wrapper script string.
  - write_wrappers(home, bin_dir, voice, count): Generate and write all wrappers.
  - main(): CLI entry point — reads env vars and generates wrappers.

Each wrapper is written to ~/.local/bin/codex{i} and is a bash script that
sets CODEX_* env vars then execs the main `codex` binary with --yolo.

Environment variables read (set by the bash installer before calling this script):
  TARGET_HOME          — e.g. /home/mk
  CODEX_WRAPPER_COUNT  — e.g. 10
  CODEX_TTS_VOICE      — e.g. af_bella
"""

import os
from pathlib import Path

try:
    from logging_utils import get_logger, log_leveled
    from wrapper_template import validate_count
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.logging_utils import get_logger, log_leveled
    from scripts.wrapper_template import validate_count

logger = get_logger(__name__)


# ── Logging helper ───────────────────────────────────────────────────────────

def log(level: str, msg: str) -> None:
    """Record a leveled log message through the centralized logger.

    Routes to the repository ``.log/`` directory (and stderr) via
    :mod:`logging_utils` instead of printing straight to stderr.

    Args:
        level: Log level string ("info", "warn", or "error"); unknown levels
            fall back to ``INFO``.
        msg: Message text to record.
    """
    log_leveled(logger, level, msg)


# ── Wrapper generation ───────────────────────────────────────────────────────

def generate_wrapper(index: int, home: Path, voice: str) -> str:
    """Generate the content for a single codex wrapper script.

    Args:
        index: Wrapper number (1-based).
        home: Target user's home directory.
        voice: TTS voice id to export.

    Returns:
        The bash script content as a string.
    """
    return f"""#!/usr/bin/env bash
set -euo pipefail

export CODEX_AGENT_LABEL="Codex {index}"
export CODEX__TTS_VOICE="{voice}"
exec "{home}/.local/bin/codex" --yolo "$@"
"""


def write_wrappers(home: Path, bin_dir: Path, voice: str, count: int) -> list[Path]:
    """Generate and write all codex wrapper scripts to disk.

    Args:
        home: Target user's home directory.
        bin_dir: Directory to write wrappers to (e.g. ~/.local/bin).
        voice: TTS voice id to export in each wrapper.
        count: Number of wrappers to generate.

    Returns:
        List of paths to the generated wrapper files.
    """
    bin_dir.mkdir(parents=True, exist_ok=True)
    written = []

    for i in range(1, count + 1):
        p = bin_dir / f"codex{i}"
        p.write_text(generate_wrapper(i, home, voice), encoding="utf-8")
        p.chmod(0o755)
        written.append(p)

    log("info", f"Wrote {len(written)} codex wrappers to {bin_dir}")
    return written


# ── CLI entry point ─────────────────────────────────────────────────────────

def main() -> int:
    """CLI entry point for generate_codex_wrappers.py.

    Reads TARGET_HOME, CODEX_WRAPPER_COUNT, and CODEX_TTS_VOICE from the
    environment, then generates numbered wrapper scripts.

    Returns:
        0 on success, non-zero on error.
    """
    try:
        home = Path(os.environ["TARGET_HOME"])
    except KeyError as exc:
        log("error", f"TARGET_HOME not set ({exc})")
        return 1

    bin_dir = home / ".local" / "bin"
    voice = os.environ.get("CODEX_TTS_VOICE", "")
    if not voice:
        log("warn", "CODEX_TTS_VOICE not set, using default 'af_heart'")
        voice = "af_heart"

    try:
        count = int(os.environ.get("CODEX_WRAPPER_COUNT", "10"))
    except ValueError as exc:
        log("warn", f"Invalid CODEX_WRAPPER_COUNT ({exc}), defaulting to 10")
        count = 10

    count = validate_count(count)

    try:
        write_wrappers(home, bin_dir, voice, count)
        return 0
    except Exception as exc:
        log("error", f"Error writing wrappers: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
