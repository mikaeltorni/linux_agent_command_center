#!/usr/bin/env python3
"""
update_codex_config.py — Idempotently write ~/.codex/config.toml with inline defaults.

Components:
  - _DEFAULTS: Inline dict of canonical default configuration values.
  - _get(key, fallback=""): Retrieve env var or default value.
  - build_config(home, provider, model, ctx, compact, effort, status_line, notify_script):
    Assemble supported canonical config sections.
  - write_config(cfg_path, home, ...): Main logic — read, modify, write with file locking.
  - main(): CLI entry point.

Uses toml_helpers for TOML string manipulation (replace_table_section, insert_notify_block).

Usage (called from install.sh):
  TARGET_HOME=/home/mk \
  CODEX_STATUS_LINE_TOML='[...]' \
  python3 scripts/update_codex_config.py
"""

import fcntl
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.toml_helpers import insert_notify_block, replace_table_section

LEGACY_HEADERLESS_QWEN_PROFILE_RE = re.compile(
    r"""(?ms)
\n?
oss_provider\ =\ "[^"]*"\n
model\ =\ "[^"]*"\n
model_context_window[ \t]*=[ \t]*[0-9]+\n
model_auto_compact_token_limit[ \t]*=[ \t]*[0-9]+\n
approval_policy\ =\ "never"\n
sandbox_mode\ =\ "danger-full-access"\n
model_reasoning_effort\ =\ "[^"]*"\n
model_reasoning_summary\ =\ "detailed"\n
model_supports_reasoning_summaries\ =\ false\n
model_catalog_json\ =\ "[^"]*"\n?
""",
    re.VERBOSE,
)

GENERATED_NOTIFY_BLOCK_RE = re.compile(
    r"""(?ms)
\n?\#\ BEGIN\ CODEX\ NOTIFY\ \(generated\)\n
notify\ =\ \[[^\n]*\]\n
\#\ END\ CODEX\ NOTIFY\ \(generated\)\n?
""",
    re.VERBOSE,
)

PROFILES_QWEN_SECTION_RE = re.compile(
    r"""(?ms)
\n?\[profiles\.qwen\]\n
.*?
(?=\n\[[^\]]+\]\n|\Z)
""",
    re.VERBOSE,
)


# ── Logging helper (simple, no external deps) ────────────────────────────────

def _log(level: str, msg: str) -> None:
    """Print a leveled log message to stderr.

    Args:
        level: Log level string (info, warn, error).
        msg: Message text.
    """
    print(f"[{level.upper()}] {msg}", file=sys.stderr)


# ── Defaults loading ────────────────────────────────────────────────────────

# ── Inline canonical defaults (previously from configs/lmstudio/defaults.sh) ──

_DEFAULTS: dict[str, str] = {
    "LMSTUDIO_CODING_AGENT_MODEL": "nex-n2-mini",
    "LMSTUDIO_AUTOCOMPLETE_MODEL": "qwen2.5-coder-1.5b-instruct",
    "LMSTUDIO_CODING_AGENT_CONTEXT": "131072",
    "QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT": "114688",
    "QWEN_CODEX_REASONING_EFFORT": "high",
    "QWEN_CODEX_LOCAL_PROVIDER": "lmstudio",
}


def _get(key: str, fallback: str = "", defaults: dict | None = None) -> str:
    """Return env[key] if set, else the default value.

    Args:
        key: Environment variable name to check first.
        fallback: Fallback string if env var is not set.
        defaults: Optional pre-loaded defaults dict from _DEFAULTS.

    Returns:
        The environment variable value or the fallback string.
    """
    val = os.environ.get(key)
    if val is not None:
        return val
    if defaults is not None:
        return defaults.get(key, fallback)
    return fallback


def _get_default(key: str, fallback_key: str, fallback: str, defaults: dict) -> str:
    """Return an environment value, then a named defaults.py value."""
    val = os.environ.get(key)
    if val is not None:
        return val
    return str(defaults.get(fallback_key, fallback))


def remove_legacy_generated_fragments(text: str) -> str:
    """Remove generated fragments from older broken config writers.

    Older installer revisions called replace_table_section() with a body-only
    table and the helper appended those keys without the [profiles.qwen] header.
    If the user's config already had another table above the insertion point,
    those generated keys were accidentally added to that unrelated table.
    """
    text = re.sub(r"(?m)^\(generated\)\n+", "", text)
    text = GENERATED_NOTIFY_BLOCK_RE.sub("\n", text)
    text = PROFILES_QWEN_SECTION_RE.sub("\n", text)
    return LEGACY_HEADERLESS_QWEN_PROFILE_RE.sub("\n", text)


# ── Config assembly ─────────────────────────────────────────────────────────

def build_config(
    home: Path,
    provider: str = "",
    model: str = "",
    ctx: str = "0",
    compact: str = "0",
    effort: str = "high",
    status_line: str | None = None,
    notify_script: str | None = None,
) -> dict:
    """Assemble all canonical config sections for ~/.codex/config.toml.

    Args:
        home: Target user's home directory.
        provider: OSS provider name (e.g. "lmstudio").
        model: Model identifier string.
        ctx: Context window size as integer or numeric string.
        compact: Auto-compact token limit.
        effort: Reasoning effort level ("low", "medium", "high").
        status_line: TOML array string for [tui] status_line. Defaults to a
            sensible list of tokens.
        notify_script: Path to the notify_agent.py script.

    Returns:
        A dict with the supported TOML section bodies.
    """
    if status_line is None:
        status_line = (
            '["model-with-reasoning","current-dir","context-remaining","five-hour-limit","weekly-limit",'
            '"used-tokens","total-input-tokens","total-output-tokens"]'
        )
    if notify_script is None:
        notify_script = str(home / ".codex" / "notify_agent.py")

    tui = (
        "[tui]\n"
        f"status_line = {status_line}\n"
    )
    notify_block = (
        "# BEGIN CODEX NOTIFY (generated)\n"
        f"notify = {json.dumps(['python3', notify_script])}\n"
        "# END CODEX NOTIFY (generated)\n"
    )

    return {
        "notify_block": notify_block,
        "tui": tui,
    }


# ── Main write logic ────────────────────────────────────────────────────────

def write_config(
    cfg_path: str | Path,
    home: Path,
    provider: str = "",
    model: str = "",
    ctx: str = "0",
    compact: str = "0",
    effort: str = "high",
    status_line: str | None = None,
    notify_script: str | None = None,
) -> Path:
    """Read, modify, and write ~/.codex/config.toml idempotently.

    Uses file locking (fcntl.flock) to prevent concurrent writes. Creates a
    temporary file and atomically replaces the original on success.

    Args:
        cfg_path: Path to config.toml.
        home: Target user's home directory.
        provider, model, ctx, compact, effort: Config parameters.
        status_line: TOML array string for [tui] status_line.
        notify_script: Path to the notify_agent.py script.

    Returns:
        The path to the written config file.

    Raises:
        OSError: If file operations fail (permissions, disk full, etc.).
    """
    cfg_path = Path(cfg_path)
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = cfg_path.with_suffix(cfg_path.suffix + ".lock")

    config = build_config(
        home=home,
        provider=provider,
        model=model,
        ctx=ctx,
        compact=compact,
        effort=effort,
        status_line=status_line,
        notify_script=notify_script,
    )

    with lock_path.open("w", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            text = cfg_path.read_text("utf-8") if cfg_path.exists() else ""
            text = remove_legacy_generated_fragments(text)

            # Upsert root-level Codex notify hook before any table headers.
            text = insert_notify_block(text, config["notify_block"])

            # Upsert [tui] status_line
            text = replace_table_section(text, "tui", config["tui"])

            # Final safety: collapse triple+ newlines
            text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"

            tmp = cfg_path.with_name(cfg_path.name + f".tmp.{os.getpid()}")
            tmp.write_text(text, "utf-8")
            os.replace(tmp, cfg_path)
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)

    _log("info", f"{cfg_path} ({cfg_path.stat().st_size} bytes)")
    return cfg_path


# ── CLI entry point ─────────────────────────────────────────────────────────

def main() -> int:
    """CLI entry point for update_codex_config.py.

    Reads configuration from environment variables and the canonical defaults
    file, then writes ~/.codex/config.toml idempotently.

    Environment variables (all optional except TARGET_HOME):
        TARGET_HOME          — Home directory of target user (required).
        LMSTUDIO_MODEL       — Model identifier.
        LMSTUDIO_CONTEXT     — Context window size.
        LMSTUDIO_AUTOCOMPACT — Auto-compact token limit.
        CODEX_REASONING_EFFORT — Reasoning effort level.
        CODEX_LOCAL_PROVIDER   — OSS provider name.
        CODEX_STATUS_LINE_TOML — TOML array for [tui] status_line.

    Returns:
        0 on success, 1 on error.
    """
    # _DEFAULTS is defined at module level (inline canonical defaults).

    home_str = os.environ.get("TARGET_HOME")
    if not home_str:
        _log("error", "TARGET_HOME environment variable is required")
        return 1

    home = Path(home_str)
    model = _get_default("LMSTUDIO_MODEL", "LMSTUDIO_CODING_AGENT_MODEL", "", _DEFAULTS)
    ctx = _get_default("LMSTUDIO_CONTEXT", "LMSTUDIO_CODING_AGENT_CONTEXT", "0", _DEFAULTS)
    compact = _get_default("LMSTUDIO_AUTOCOMPACT", "QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT", "0", _DEFAULTS)
    effort = _get_default("CODEX_REASONING_EFFORT", "QWEN_CODEX_REASONING_EFFORT", "high", _DEFAULTS)
    provider = _get_default("CODEX_LOCAL_PROVIDER", "QWEN_CODEX_LOCAL_PROVIDER", "", _DEFAULTS)
    status_line = os.environ.get("CODEX_STATUS_LINE_TOML")
    notify_script = str(home / ".codex" / "notify_agent.py")

    try:
        write_config(
            cfg_path=home / ".codex" / "config.toml",
            home=home,
            provider=provider,
            model=model,
            ctx=ctx,
            compact=compact,
            effort=effort,
            status_line=status_line,
            notify_script=notify_script,
        )
        return 0
    except Exception as exc:
        _log("error", f"Error writing config: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
