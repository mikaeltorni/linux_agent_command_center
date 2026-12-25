"""Readers of ACC's GitHub star and fork log.

The native program `acc-github-activity` writes `github_activity.json`.
"""
from __future__ import annotations

import json
from pathlib import Path

GITHUB_ACTIVITY_FILENAME = "github_activity.json"
ACTIVITY_KINDS = ("starred", "unstarred", "forked")
REQUIRED_ENTRY_FIELDS = ("kind", "repository", "username", "occurred_at", "detected_at")


def valid_entry(item):
    """Accept one decoded activity record when every required field is present.

    Parameters: item - decoded JSON value.
    Returns: the entry dict when valid, else None.
    """
    print(f"item={item}")
    result = None
    if (isinstance(item, dict) and item.get("kind") in ACTIVITY_KINDS
            and all(isinstance(item.get(name), str) and item[name] for name in REQUIRED_ENTRY_FIELDS)):
        result = {name: item[name] for name in REQUIRED_ENTRY_FIELDS}
    print(result)
    return result


def entry_key(entry):
    """Return the dedupe key for one activity entry.

    Parameters: entry - validated activity record.
    Returns: (kind, repository, username, occurred_at) tuple, case-folded.
    """
    print(f"entry={entry}")
    result = (entry["kind"], entry["repository"].casefold(), entry["username"].casefold(), entry["occurred_at"])
    print(result)
    return result


def read_activity_document(path):
    """Read and validate the published activity document.

    Parameters: path - ``github_activity.json`` path.
    Returns: list of validated activity entries, oldest first.
    """
    print(f"path={path}")
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        document = {}
    raw = document.get("entries") if isinstance(document, dict) else None
    result = [entry for value in (raw if isinstance(raw, list) else []) for entry in (valid_entry(value),) if entry is not None]
    print(result)
    return result


def merge_activity_entries(*sources):
    """Union several raw or validated activity sources, deduped by entry key.

    ACC's own poller only sees removals that happen after its first baseline,
    so the legacy notes log is merged in: a star removed before ACC started
    polling stays visible as a -REDSTAR instead of disappearing.

    Parameters: *sources - decoded entry lists (raw dicts or valid entries).
    Returns: validated entries in first-seen order.
    """
    print(f"sources={sources}")
    seen = set()
    result = []
    for source in sources:
        for item in source if isinstance(source, (list, tuple)) else []:
            entry = valid_entry(item) if isinstance(item, dict) else None
            if entry is None:
                continue
            key = entry_key(entry)
            if key in seen:
                continue
            seen.add(key)
            result.append(entry)
    print(result)
    return result
