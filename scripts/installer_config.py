#!/usr/bin/env python3
"""Install-time config helpers for Agent Command Center.

Components:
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
    from acc_logging_utils import get_logger
    from toml_helpers import upsert_root_key
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger
    from scripts.toml_helpers import upsert_root_key

logger = get_logger(__name__)

# Claude attribution enforced in ~/.claude/settings.json. An empty commit value
# disables the co-author trailer.
CLAUDE_ATTRIBUTION = {
    "commit": "",
    "pr": "Generated with Claude Code",
    "sessionUrl": False,
}


def _read_settings(settings_file: Path) -> dict[str, Any]:
    """Read a Claude settings JSON object, returning an empty object on failure.

    Parameters: settings_file - path to the JSON settings file to read.
    Returns: parsed settings dictionary, or an empty dictionary on failure.
    """
    print(f"settings_file={settings_file}")
    result: dict[str, Any] = {}
    try:
        settings = json.loads(settings_file.read_text(encoding="utf-8"))
        if isinstance(settings, dict):
            result = settings
        else:
            logger.warning("Ignoring non-object Claude settings file: %s", settings_file)
    except Exception as exc:
        logger.warning("Could not read Claude settings from %s: %s", settings_file, exc)
    print(result)
    return result


def _remove_command(hooks: dict[str, Any], command: str) -> None:
    """Remove one retired generated hook command while preserving other hooks.

    Parameters: hooks - mutable Claude hooks mapping; command - exact hook command string to remove.
    Returns: None.
    """
    print(f"hooks={hooks}, command={command}")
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
    print(None)


def _ensure_command(hooks: dict[str, Any], event: str, command: str, matcher: str = "") -> None:
    """Ensure one matcher entry under event carries command once.

    Parameters: hooks - mutable Claude hooks mapping; event - lifecycle event name; command - command string to register; matcher - matcher string for the hook group.
    Returns: None.
    """
    print(f"hooks={hooks}, event={event}, command={command}, matcher={matcher}")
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
            print(None)
            return
    for entry in entries:
        if isinstance(entry, dict) and entry.get("matcher", "") == matcher:
            entry.setdefault("hooks", []).append({"type": "command", "command": command})
            print(None)
            return
    entries.append({"matcher": matcher, "hooks": [{"type": "command", "command": command}]})
    print(None)


def configure_claude_notifications(settings_file: Path, agents_script: Path) -> None:
    """Wire Claude's SessionStart hook to load project AGENTS.md files.

    Parameters: settings_file - path to Claude settings.json; agents_script - path to the AGENTS loader script.
    Returns: None.
    """
    print(f"settings_file={settings_file}, agents_script={agents_script}")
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
    print(None)


def configure_claude_attribution(settings_file: Path) -> None:
    """Disable Claude's commit co-author trailer.

    Writes the ``attribution`` block (empty commit trailer, PR footer, and
    ``sessionUrl: false``) and turns off the deprecated ``includeCoAuthoredBy``
    flag for older Claude Code versions. Unrelated keys are preserved,
    and an unreadable settings file is backed up before being rewritten so an
    invalid file is never silently destroyed.

    Parameters: settings_file - path to Claude settings.json.
    Returns: None.
    """
    print(f"settings_file={settings_file}")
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
    settings["includeCoAuthoredBy"] = False

    settings_file.parent.mkdir(parents=True, exist_ok=True)
    settings_file.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    logger.info("Configured Claude attribution in %s", settings_file)
    print(None)


def configure_codex_attribution(config_file: Path) -> str:
    """Disable OpenAI/Codex commit attribution in a Codex ``config.toml``.

    Removes any deprecated ``commit_attribution`` entry (whether top-level or
    inside a table such as ``[notice]``, which Codex CLI ignores with a startup
    warning) and ensures the ``[features]`` table carries
    ``codex_git_commit = false``. Both edits are idempotent and preserve every
    other key, including unrelated entries under ``[notice]`` and
    ``[features]``.

    Parameters: config_file - path to the Codex config.toml file.
    Returns: the updated TOML text (also written to ``config_file``).
    """
    print(f"config_file={config_file}")
    text = config_file.read_text(encoding="utf-8") if config_file.exists() else ""

    # Remove deprecated/unrecognized commit_attribution lines anywhere in the
    # file so Codex CLI does not emit startup warnings.
    text = re.sub(r"(?m)^[ \t]*commit_attribution[ \t]*=[^\n]*\n?", "", text)

    text = _ensure_codex_git_commit_disabled(text)

    text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
    config_file.parent.mkdir(parents=True, exist_ok=True)
    config_file.write_text(text, encoding="utf-8")
    logger.info("Disabled Codex commit attribution in %s", config_file)
    print(text)
    return text


def _ensure_codex_git_commit_disabled(text: str) -> str:
    """Return ``text`` with ``codex_git_commit = false`` under ``[features]``.

    Adds the ``[features]`` table when absent and replaces or appends the
    ``codex_git_commit`` key inside it without disturbing other keys.

    Parameters: text - TOML document text to update.
    Returns: updated TOML text with ``codex_git_commit = false`` under ``[features]``.
    """
    print(f"text={text}")
    if "[features]" not in text:
        result = text.rstrip() + "\n\n[features]\ncodex_git_commit = false\n"
        print(result)
        return result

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

    result = "\n".join(out).rstrip() + "\n"
    print(result)
    return result


def configure_vibe_attribution(config_file: Path) -> str:
    """Disable Mistral Vibe commit attribution in a Vibe ``config.toml``.

    Removes any stray ``include_commit_signature`` lines (including any placed
    under a table such as ``[[models]]``) and sets top-level
    ``include_commit_signature = false`` idempotently while preserving all
    other settings and tables.

    Parameters: config_file - path to the Vibe config.toml file.
    Returns: the updated TOML text (also written to ``config_file``).
    """
    print(f"config_file={config_file}")
    text = config_file.read_text(encoding="utf-8") if config_file.exists() else ""

    # Remove any existing include_commit_signature line (top-level or table-scoped)
    # before inserting the canonical top-level setting.
    text = re.sub(r"(?m)^[ \t]*include_commit_signature[ \t]*=[^\n]*\n?", "", text)
    text = upsert_root_key(text, "include_commit_signature", "false")
    text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"

    config_file.parent.mkdir(parents=True, exist_ok=True)
    config_file.write_text(text, encoding="utf-8")
    logger.info("Disabled Vibe commit attribution in %s", config_file)
    print(text)
    return text


def configure_cursor_attribution(config_file: Path) -> None:
    """Disable Cursor's commit co-author trailer in its ``cli-config.json``.

    Other settings, including pull request attribution, are preserved. An
    unreadable file is backed up before being rewritten.

    Parameters: config_file - path to the Cursor cli-config.json file.
    Returns: None.
    """
    print(f"config_file={config_file}")
    settings = _read_settings(config_file)
    if config_file.exists() and not settings:
        config_file.with_suffix(".json.invalid.bak").write_bytes(config_file.read_bytes())
    attribution = settings.get("attribution")
    if not isinstance(attribution, dict):
        attribution = settings["attribution"] = {}
    attribution["attributeCommitsToAgent"] = False
    config_file.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    logger.info("Disabled Cursor commit attribution in %s", config_file)
    print(None)


def build_parser() -> argparse.ArgumentParser:
    """Create the installer config CLI parser.

    Parameters: none.
    Returns: configured ArgumentParser with installer config subcommands.
    """
    print("parameters=none")
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)

    claude = subcommands.add_parser("configure-claude-notifications")
    claude.add_argument("settings_file", type=Path)
    claude.add_argument("agents_script", type=Path)

    claude_attr = subcommands.add_parser("configure-claude-attribution")
    claude_attr.add_argument("settings_file", type=Path)

    codex_attr = subcommands.add_parser("configure-codex-attribution")
    codex_attr.add_argument("config_file", type=Path)

    vibe_attr = subcommands.add_parser("configure-vibe-attribution")
    vibe_attr.add_argument("config_file", type=Path)

    cursor_attr = subcommands.add_parser("configure-cursor-attribution")
    cursor_attr.add_argument("config_file", type=Path)

    print(parser)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one installer config operation.

    Parameters: argv - optional CLI argument list; defaults to sys.argv[1:] when None.
    Returns: process exit code 0 on success.
    """
    print(f"argv={argv}")
    args = build_parser().parse_args(argv)
    if args.command == "configure-claude-notifications":
        configure_claude_notifications(args.settings_file, args.agents_script)
    elif args.command == "configure-claude-attribution":
        configure_claude_attribution(args.settings_file)
    elif args.command == "configure-codex-attribution":
        configure_codex_attribution(args.config_file)
    elif args.command == "configure-vibe-attribution":
        configure_vibe_attribution(args.config_file)
    elif args.command == "configure-cursor-attribution":
        configure_cursor_attribution(args.config_file)
    result = 0
    print(result)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
