#!/usr/bin/env python3
"""
toml_helpers.py — Pure TOML string manipulation utilities.

Components:
  - replace_table_section(source, table, body): Replace or insert a TOML section.
  - upsert_root_key(source, key, value): Replace or insert a root-level key.
  - insert_notify_block(source, block): Insert/replace the notify hook block.

These are pure functions that operate on TOML strings without file I/O.

Usage:
    from scripts.toml_helpers import replace_table_section, insert_notify_block
    
    updated = replace_table_section(toml_text, "profiles.qwen", new_body)
    result = insert_notify_block(updated, notify_block)
"""

import re

try:
    from acc_logging_utils import get_logger
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger

logger = get_logger(__name__)


def replace_table_section(source: str, table: str, body: str) -> str:
    """Replace an existing TOML section or append it if missing.

    Args:
        source: The full TOML content as a string.
        table: Section header name (e.g. "profiles.qwen").
        body: New section body text (without the [table] header).

    Returns:
        Updated TOML string with the section replaced or appended.

    Example:
        >>> src = "[old]\\nkey = 1\\n\\n[tui]\\nval = true"
        >>> replace_table_section(src, "old", "new_key = 2")
        '[old]\\nnew_key = 2\\n\\n[tui]\\nval = true'
    """
    header = f"[{table}]"
    clean_body = body.strip()
    if clean_body.startswith(header):
        replacement = clean_body.rstrip() + "\n\n"
    else:
        replacement = f"{header}\n{clean_body.rstrip()}\n\n"
    pattern = re.compile(rf"(?ms)^(\[{re.escape(table)}\][ \t]*\n).*?(?=^\[|\Z)")
    if pattern.search(source):
        logger.debug("Replacing existing TOML section [%s]", table)
        return pattern.sub(replacement, source, count=1)
    logger.debug("Appending new TOML section [%s]", table)
    return source.rstrip() + "\n\n" + replacement


def upsert_root_key(source: str, key: str, value: str) -> str:
    """Replace or insert a root-level (pre-table) scalar key in TOML.

    Root-level keys must appear before the first ``[table]`` header to remain in
    the document's root table. Existing root occurrences are replaced in place;
    otherwise the key is appended to the end of the root region.

    Args:
        source: The full TOML content as a string.
        key: The bare key name (e.g. "approval_policy").
        value: The already-formatted TOML value (e.g. '"never"').

    Returns:
        Updated TOML string with the root-level key replaced or inserted.

    Example:
        >>> upsert_root_key('[tui]\\nstatus_line = []\\n', "approval_policy", '"never"')
        'approval_policy = "never"\\n\\n[tui]\\nstatus_line = []\\n'
    """
    line = f"{key} = {value}"
    first_table = re.search(r"(?m)^\[", source)
    if first_table:
        root, rest = source[: first_table.start()], source[first_table.start():]
    else:
        root, rest = source, ""

    key_pattern = re.compile(rf"(?m)^{re.escape(key)}[ \t]*=.*$")
    if key_pattern.search(root):
        logger.debug("Replacing existing root key %s", key)
        root = key_pattern.sub(line, root, count=1)
    else:
        logger.debug("Appending root key %s", key)
        stripped = root.strip()
        root = f"{line}\n" if not stripped else f"{stripped}\n{line}\n"

    if rest:
        return root.rstrip() + "\n\n" + rest
    return root.rstrip() + "\n"


def insert_notify_block(source: str, block: str) -> str:
    """Insert or replace a notify hook block delimited by BEGIN/END markers.

    Args:
        source: The full TOML content as a string.
        block: The new notify block to insert (should include BEGIN/END markers).

    Returns:
        Updated TOML string with the old notify block removed and the new one
        inserted at the top.

    Example:
        >>> src = "# BEGIN CODEX NOTIFY\\nnotify = [\"old\"]\\n# END CODEX NOTIFY\\n[tui]"
        >>> insert_notify_block(src, "# BEGIN CODEX NOTIFY\\nnotify = [\"new\"]\\n# END CODEX NOTIFY")
        '# BEGIN CODEX NOTIFY\\nnotify = ["new"]\\n# END CODEX NOTIFY\\n\\n[tui]'
    """
    source = re.sub(
        r"# BEGIN CODEX NOTIFY(?: \(generated\))?.*?# END CODEX NOTIFY(?: \(generated\))?\n?",
        "",
        source,
        flags=re.S,
    ).strip()
    if source:
        return block.rstrip() + "\n\n" + source + "\n"
    return block.rstrip() + "\n"
