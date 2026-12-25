"""Resolve Phrase Automation note-tag display names for ACC titlebar boxes.

Agent Command Center only *reads* notes documents. The live store is never
written here: callers pass a temporary path in tests, and the tracker looks
up the same files it already uses for project maps.

Resolution is a pure function of one document plus a note id: the note's
``tags`` ids are mapped through the document ``tags`` catalog in assignment
order. An empty list means the titlebar box must not be shown.

A fingerprint of that list is published over the outline helper's ``TAGS``
protocol (see :mod:`kitty_outline`) so unchanged names are not re-sent every
poll. Notes files are re-read on mtime, matching the project-map cache.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from acc_logging_utils import get_logger
from acc_workspace_placement import candidate_notes_files

logger = get_logger("agent_note_tags")

# Same collections the notes store owns. Extra or unknown collections are
# ignored so a newer checkout cannot break this reader.
NOTE_COLLECTIONS = (
    "current_notes",
    "in_progress_notes",
    "scheduled_notes",
    "blocked_notes",
    "used_notes",
    "done_notes",
)

# Light text on the shared dark banner fill (same as the workspace number).
TAGS_RGB = (0xE8, 0xEC, 0xF4)
NOTES_FILE_ENV = "KBW_NOTES_FILE"

# path -> (mtime, note_id -> ordered display names)
_NOTES_CACHE: dict[str, tuple[float, dict[str, tuple[str, ...]]]] = {}


def note_tag_display_names(
    document: Mapping[str, Any] | None, note_id: str
) -> list[str]:
    """Return catalog display names for one note, in assignment order.

    Args:
        document: A Phrase Automation notes JSON object, or ``None``.
        note_id: Stable note id linked to the ACC window. Empty or unknown
            ids yield no names.

    Returns:
        Display names for tags assigned to the note. Unknown catalog ids and
        blank names are skipped. An empty list means the tags box must hide.
    """
    wanted = (note_id or "").strip()
    if not wanted or not isinstance(document, Mapping):
        return []
    catalog: dict[str, str] = {}
    raw_catalog = document.get("tags")
    if isinstance(raw_catalog, list):
        for entry in raw_catalog:
            if not isinstance(entry, dict):
                continue
            tag_id = str(entry.get("id") or "").strip()
            name = str(entry.get("name") or "").strip()
            if tag_id and name:
                catalog[tag_id] = name
    if not catalog:
        return []
    note = _note_in_document(document, wanted)
    if note is None:
        return []
    assigned = note.get("tags")
    if not isinstance(assigned, list):
        return []
    names: list[str] = []
    seen: set[str] = set()
    for raw_id in assigned:
        tag_id = str(raw_id or "").strip()
        if not tag_id or tag_id in seen:
            continue
        seen.add(tag_id)
        name = catalog.get(tag_id, "")
        if name:
            names.append(name)
    return names


def tag_names_from_notes_file(notes_file: str, note_id: str) -> list[str]:
    """Return display names for one note from a notes JSON path.

    The document is cached per path and invalidated by mtime so a Phrase
    Automation tag edit is visible on the next tracker tick. This function
    never writes the file.

    Args:
        notes_file: Absolute path of a notes document.
        note_id: Stable note id to resolve.

    Returns:
        Ordered display names, or an empty list when the note is missing,
        untagged, or the file cannot be read.
    """
    wanted = (note_id or "").strip()
    if not wanted:
        return []
    by_note = _names_by_note(notes_file)
    return list(by_note.get(wanted, ()))


def note_tags_for_entries(
    entries: Iterable[Any],
    *,
    notes_files: Sequence[str | Path] | None = None,
    registry_rows: Iterable[dict[str, Any]] | None = None,
) -> dict[str, "NoteTagsBanner"]:
    """Map Phrase Automation-linked outline ids to their tag banners.

    Windows without a note id, and notes whose ``tags`` list is empty, are
    omitted so the helper hides the box instead of reserving chrome.

    Args:
        entries: Published status rows (dict-like) with optional ``note_id``
            and ``project_path``.
        notes_files: Explicit documents to read (tests). When omitted, the
            registry, process environment, and project-path candidates are
            searched — the same discovery used for project maps.
        registry_rows: ACC session registry rows whose launch env may name a
            notes file.

    Returns:
        outline id → banner for every linked note that currently has names.
    """
    files = _resolve_notes_files(entries, notes_files, registry_rows)
    banners: dict[str, NoteTagsBanner] = {}
    for entry in entries or ():
        row = _row_mapping(entry)
        if row is None:
            continue
        note_id = str(row.get("note_id") or "").strip()
        if not note_id:
            continue
        names: list[str] = []
        for path in files:
            names = tag_names_from_notes_file(path, note_id)
            if names:
                break
        if not names:
            continue
        banners[note_id] = NoteTagsBanner(names=tuple(names))
    logger.debug("note tags banners count=%s", len(banners))
    return banners


@dataclass(frozen=True)
class NoteTagsBanner:
    """One tags box pinned left of the terminal's ``N ago`` label.

    Attributes:
        names: Catalog display names in the note's assignment order.
        rgb: Text color on the shared dark banner fill.
    """

    names: tuple[str, ...]
    rgb: tuple[int, int, int] = TAGS_RGB

    def text(self, now: float | None = None) -> str:
        """Return the joined label shown in the tags box."""
        del now
        return " · ".join(name for name in self.names if str(name).strip())

    def fingerprint(self) -> str:
        """Return the stable identity used to skip redundant helper writes."""
        r, g, b = self.rgb
        return f"{self.text()}|{r:02x}{g:02x}{b:02x}"


def _row_mapping(entry: Any) -> Mapping[str, Any] | None:
    """Normalize a status row or object into a mapping."""
    if isinstance(entry, Mapping):
        return entry
    as_dict = getattr(entry, "as_dict", None)
    if callable(as_dict):
        try:
            payload = as_dict()
        except Exception:
            return None
        if isinstance(payload, Mapping):
            return payload
    return None


def _note_in_document(
    document: Mapping[str, Any], note_id: str
) -> Mapping[str, Any] | None:
    """Return the first note dict matching ``note_id`` across collections."""
    for collection in NOTE_COLLECTIONS:
        rows = document.get(collection)
        if not isinstance(rows, list):
            continue
        for note in rows:
            if isinstance(note, dict) and str(note.get("id") or "").strip() == note_id:
                return note
    return None


def _names_by_note(notes_file: str) -> dict[str, tuple[str, ...]]:
    """Return the cached note-id → names map for one document."""
    path = (notes_file or "").strip()
    if not path:
        return {}
    try:
        mtime = os.stat(path).st_mtime
    except OSError as exc:
        logger.debug("notes document unavailable path=%s: %s", path, exc)
        return {}
    cached = _NOTES_CACHE.get(path)
    if cached is not None and cached[0] == mtime:
        return cached[1]
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.debug("notes document unreadable path=%s: %s", path, exc)
        return {}
    if not isinstance(document, dict):
        return {}
    by_note: dict[str, tuple[str, ...]] = {}
    catalog_ready = isinstance(document.get("tags"), list)
    if catalog_ready:
        for collection in NOTE_COLLECTIONS:
            rows = document.get(collection)
            if not isinstance(rows, list):
                continue
            for note in rows:
                if not isinstance(note, dict):
                    continue
                note_id = str(note.get("id") or "").strip()
                if not note_id or note_id in by_note:
                    continue
                names = tuple(note_tag_display_names(document, note_id))
                if names:
                    by_note[note_id] = names
    _NOTES_CACHE[path] = (mtime, by_note)
    logger.info("notes tags refreshed path=%s tagged=%s", path, len(by_note))
    return by_note


def _resolve_notes_files(
    entries: Iterable[Any],
    notes_files: Sequence[str | Path] | None,
    registry_rows: Iterable[dict[str, Any]] | None,
) -> list[str]:
    """Return unique notes-document paths in discovery order."""
    files: list[str] = []
    seen: set[str] = set()

    def _add(value: object) -> None:
        """Append a nonempty notes path once, preserving discovery order."""
        text = str(value or "").strip()
        if not text or text in seen:
            return
        seen.add(text)
        files.append(text)

    if notes_files:
        for item in notes_files:
            _add(item)
        return files
    _add(os.environ.get(NOTES_FILE_ENV))
    for row in registry_rows or ():
        if not isinstance(row, dict):
            continue
        env = row.get("launch_env")
        if isinstance(env, dict):
            _add(env.get(NOTES_FILE_ENV))
    rows = list(registry_rows or ())
    for entry in entries or ():
        mapping = _row_mapping(entry)
        if mapping is None:
            continue
        project_path = str(mapping.get("project_path") or "").strip()
        launch_env = mapping.get("launch_env")
        env = launch_env if isinstance(launch_env, Mapping) else None
        for candidate in candidate_notes_files(
            project_path, launch_env=env, registry_rows=rows
        ):
            _add(candidate)
        rows = []  # the registry adds nothing new after its first pass
    if not files:
        for candidate in candidate_notes_files("", registry_rows=registry_rows or ()):
            _add(candidate)
    return files
