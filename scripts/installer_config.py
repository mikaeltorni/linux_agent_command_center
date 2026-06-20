#!/usr/bin/env python3
"""Install-time config helpers for Agent Command Center.

Components:
  - copy_openrouter_key: Sync only OPENROUTER_API_KEY between env files.
  - configure_claude_notifications: Wire Claude's SessionStart AGENTS loader.
  - main: CLI subcommands used by lib/codex_agent_tracker.sh.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import re

try:
    from logging_utils import get_logger
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.logging_utils import get_logger

logger = get_logger(__name__)

# Canonical Claude attribution enforced in ~/.claude/settings.json so commits and
# PRs always credit Claude with Anthropic's noreply address and never leak a
# private auth email.
CLAUDE_ATTRIBUTION = {
    "commit": "Co-Authored-By: Claude <noreply@anthropic.com>",
    "pr": "Generated with Claude Code",
    "sessionUrl": False,
}


def _env_key(line: str) -> str:
    """Return the normalized variable name from one env-file line."""
    stripped = line.strip()
    key = stripped.split("=", 1)[0].strip() if "=" in stripped else ""
    if key.startswith("export "):
        key = key[len("export ") :].strip()
    return key


def copy_openrouter_key(source_env: Path, target_env: Path) -> bool:
    """Copy only OPENROUTER_API_KEY from ``source_env`` to ``target_env``."""
    if not source_env.is_file():
        logger.info("OpenRouter source env file does not exist: %s", source_env)
        return False

    key_line = ""
    for raw in source_env.read_text(encoding="utf-8").splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        if _env_key(stripped) == "OPENROUTER_API_KEY":
            key_line = stripped
            break

    if not key_line:
        logger.info("OPENROUTER_API_KEY was not present in %s", source_env)
        return False

    lines = []
    if target_env.exists():
        for raw in target_env.read_text(encoding="utf-8").splitlines():
            if _env_key(raw.strip()) != "OPENROUTER_API_KEY":
                lines.append(raw)
    lines.append(key_line)
    target_env.parent.mkdir(parents=True, exist_ok=True)
    target_env.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    target_env.chmod(0o600)
    logger.info("Copied OPENROUTER_API_KEY into %s", target_env)
    return True


def _read_settings(settings_file: Path) -> dict[str, Any]:
    """Read a Claude settings JSON object, returning an empty object on failure."""
    try:
        settings = json.loads(settings_file.read_text(encoding="utf-8"))
        if isinstance(settings, dict):
            return settings
        logger.warning("Ignoring non-object Claude settings file: %s", settings_file)
    except Exception as exc:
        logger.warning("Could not read Claude settings from %s: %s", settings_file, exc)
    return {}


def _remove_command(hooks: dict[str, Any], command: str) -> None:
    """Remove one retired generated hook command while preserving other hooks."""
    for event, entries in list(hooks.items()):
        if not isinstance(entries, list):
            continue
        kept_entries = []
        for entry in entries:
            if not isinstance(entry, dict):
                kept_entries.append(entry)
                continue
            entry_hooks = entry.get("hooks", [])
            if not isinstance(entry_hooks, list):
                kept_entries.append(entry)
                continue
            updated_entry = dict(entry)
            updated_entry["hooks"] = [
                hook
                for hook in entry_hooks
                if not (isinstance(hook, dict) and hook.get("command") == command)
            ]
            if updated_entry["hooks"]:
                kept_entries.append(updated_entry)
        hooks[event] = kept_entries


def _ensure_command(hooks: dict[str, Any], event: str, command: str, matcher: str = "") -> None:
    """Ensure one matcher entry under event carries command once."""
    entries = hooks.setdefault(event, [])
    if not isinstance(entries, list):
        entries = []
        hooks[event] = entries
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        entry_hooks = entry.get("hooks", [])
        if isinstance(entry_hooks, list) and any(
            isinstance(hook, dict) and hook.get("command") == command for hook in entry_hooks
        ):
            return
    for entry in entries:
        if isinstance(entry, dict) and entry.get("matcher", "") == matcher:
            entry.setdefault("hooks", []).append({"type": "command", "command": command})
            return
    entries.append({"matcher": matcher, "hooks": [{"type": "command", "command": command}]})


def configure_claude_notifications(settings_file: Path, agents_script: Path) -> None:
    """Wire Claude's SessionStart hook to load project AGENTS.md files."""
    agents_cmd = f"python3 {agents_script}"
    legacy_notify_cmd = f"python3 {settings_file.parent / 'notify_agent.py'}"
    settings = _read_settings(settings_file)
    hooks = settings.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        hooks = {}
        settings["hooks"] = hooks

    _remove_command(hooks, legacy_notify_cmd)
    _ensure_command(hooks, "SessionStart", agents_cmd)

    settings_file.parent.mkdir(parents=True, exist_ok=True)
    settings_file.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    logger.info("Configured Claude SessionStart hook in %s", settings_file)


def configure_claude_attribution(settings_file: Path) -> None:
    """Force Claude's commit/PR attribution to Anthropic's canonical values.

    Writes the ``attribution`` block (canonical co-author trailer, PR footer,
    and ``sessionUrl: false``) and keeps the deprecated ``includeCoAuthoredBy``
    flag enabled for older Claude Code versions. Unrelated keys are preserved,
    and an unreadable settings file is backed up before being rewritten so an
    invalid file is never silently destroyed.
    """
    if settings_file.exists():
        try:
            json.loads(settings_file.read_text(encoding="utf-8"))
        except Exception as exc:
            backup = settings_file.with_suffix(".json.invalid.bak")
            backup.write_text(settings_file.read_text(encoding="utf-8"), encoding="utf-8")
            logger.warning(
                "Claude settings %s was invalid (%s); backed up to %s before rewrite",
                settings_file,
                exc,
                backup,
            )

    settings = _read_settings(settings_file)
    settings["attribution"] = dict(CLAUDE_ATTRIBUTION)
    settings["includeCoAuthoredBy"] = True

    settings_file.parent.mkdir(parents=True, exist_ok=True)
    settings_file.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    logger.info("Configured Claude attribution in %s", settings_file)


def configure_codex_attribution(config_file: Path) -> str:
    """Disable OpenAI/Codex commit attribution in ``~/.codex/config.toml``.

    Sets the top-level ``commit_attribution = ""`` key and ensures the
    ``[features]`` table carries ``codex_git_commit = false``. Both edits are
    idempotent and preserve every other key, including unrelated entries under
    ``[features]``.

    Returns:
        The updated TOML text (also written to ``config_file``).
    """
    text = config_file.read_text(encoding="utf-8") if config_file.exists() else ""

    # Top-level commit_attribution = "" (replace in place, else insert at top so
    # it stays above the first table header and remains a top-level key).
    if re.search(r"(?m)^commit_attribution\s*=", text):
        text = re.sub(r"(?m)^commit_attribution\s*=.*$", 'commit_attribution = ""', text)
    else:
        text = 'commit_attribution = ""\n' + text

    text = _ensure_codex_git_commit_disabled(text)

    text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
    config_file.parent.mkdir(parents=True, exist_ok=True)
    config_file.write_text(text, encoding="utf-8")
    logger.info("Disabled Codex commit attribution in %s", config_file)
    return text


def _ensure_codex_git_commit_disabled(text: str) -> str:
    """Return ``text`` with ``codex_git_commit = false`` under ``[features]``.

    Adds the ``[features]`` table when absent and replaces or appends the
    ``codex_git_commit`` key inside it without disturbing other keys.
    """
    if "[features]" not in text:
        return text.rstrip() + "\n\n[features]\ncodex_git_commit = false\n"

    lines = text.splitlines()
    out: list[str] = []
    in_features = False
    saw_key = False

    for line in lines:
        if re.match(r"^\s*\[.*\]\s*$", line):
            if in_features and not saw_key:
                out.append("codex_git_commit = false")
                saw_key = True
            in_features = line.strip() == "[features]"

        if in_features and re.match(r"^\s*codex_git_commit\s*=", line):
            out.append("codex_git_commit = false")
            saw_key = True
            continue

        out.append(line)

    if in_features and not saw_key:
        out.append("codex_git_commit = false")

    return "\n".join(out).rstrip() + "\n"


def build_parser() -> argparse.ArgumentParser:
    """Create the installer config CLI parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)

    copy_key = subcommands.add_parser("copy-openrouter-key")
    copy_key.add_argument("source_env", type=Path)
    copy_key.add_argument("target_env", type=Path)

    claude = subcommands.add_parser("configure-claude-notifications")
    claude.add_argument("settings_file", type=Path)
    claude.add_argument("agents_script", type=Path)

    claude_attr = subcommands.add_parser("configure-claude-attribution")
    claude_attr.add_argument("settings_file", type=Path)

    codex_attr = subcommands.add_parser("configure-codex-attribution")
    codex_attr.add_argument("config_file", type=Path)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one installer config operation."""
    args = build_parser().parse_args(argv)
    if args.command == "copy-openrouter-key":
        copy_openrouter_key(args.source_env, args.target_env)
    elif args.command == "configure-claude-notifications":
        configure_claude_notifications(args.settings_file, args.agents_script)
    elif args.command == "configure-claude-attribution":
        configure_claude_attribution(args.settings_file)
    elif args.command == "configure-codex-attribution":
        configure_codex_attribution(args.config_file)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
