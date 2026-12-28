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

import sys
import json
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import acc_native
from acc_workspace_placement import candidate_notes_files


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
    Parameters: document - notes document; note_id - linked note identifier.
    Returns: ordered tag names.
    """
    print("document=<private> note_id=<private>", file=sys.stderr)
    wanted = (note_id or "").strip()
    if not wanted or not isinstance(document, Mapping):
        print("result=<private>", file=sys.stderr)
        return []
    result = list(_tag_index(document).get(wanted, ()))
    print("result=<private>", file=sys.stderr)
    return result


def tag_names_from_notes_file(notes_file: str, note_id: str) -> list[str]:
    """Return display names for one note from a notes JSON path.
    Parameters: notes_file - notes path; note_id - linked note identifier.
    Returns: ordered tag names.
    """
    print("notes_file=<private> note_id=<private>", file=sys.stderr)
    wanted = (note_id or "").strip()
    if not wanted:
        print("result=<private>", file=sys.stderr)
        return []
    by_note = _names_by_note(notes_file)
    print("result=<private>", file=sys.stderr)
    return list(by_note.get(wanted, ()))


def note_tags_for_entries(
    entries: Iterable[Any],
    *,
    notes_files: Sequence[str | Path] | None = None,
    registry_rows: Iterable[dict[str, Any]] | None = None,
) -> dict[str, "NoteTagsBanner"]:
    """Map Phrase Automation-linked outline ids to their tag banners.
    Parameters: entries - status rows; notes_files - explicit paths; registry_rows - session registry.
    Returns: banners by note identifier.
    """
    print("entries=<private> notes_files=<private> registry_rows=<private>", file=sys.stderr)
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
    print("result=<private>", file=sys.stderr)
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
        """Return the joined label shown in the tags box.
        Parameters: self - tag banner; now - unused clock value.
        Returns: joined names.
        """
        print(f"self=<private> now={now}", file=sys.stderr)
        del now
        print("result=<private>", file=sys.stderr)
        return " · ".join(name for name in self.names if str(name).strip())

    def fingerprint(self) -> str:
        """Return the stable identity used to skip redundant helper writes.
        Parameters: self - tag banner.
        Returns: text and color identity.
        """
        print("self=<private>", file=sys.stderr)
        r, g, b = self.rgb
        print("result=<private>", file=sys.stderr)
        return f"{self.text()}|{r:02x}{g:02x}{b:02x}"


def _row_mapping(entry: Any) -> Mapping[str, Any] | None:
    """Normalize a status row or object into a mapping.
    Parameters: entry - status row.
    Returns: status mapping or None.
    """
    print("entry=<private>", file=sys.stderr)
    if isinstance(entry, Mapping):
        print("result=<private>", file=sys.stderr)
        return entry
    as_dict = getattr(entry, "as_dict", None)
    if callable(as_dict):
        try:
            payload = as_dict()
        except Exception:
            print("result=<private>", file=sys.stderr)
            return None
        if isinstance(payload, Mapping):
            print("result=<private>", file=sys.stderr)
            return payload
    print("result=<private>", file=sys.stderr)
    return None


def _tag_index(document: Mapping[str, Any]) -> dict[str, tuple[str, ...]]:
    """Project only identifiers and catalog labels for native resolution.
    Parameters: document - decoded notes snapshot.
    Returns: ordered names by tagged note identifier.
    """
    print("document=<private>", file=sys.stderr)
    tags = document.get("tags")
    catalog = [
        (str(tag.get("id") or ""), str(tag.get("name") or ""))
        for tag in tags if isinstance(tag, dict)
    ] if isinstance(tags, list) else []
    notes = []
    for collection in NOTE_COLLECTIONS:
        rows = document.get(collection)
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict):
                    assigned = row.get("tags")
                    ids = [str(key or "") for key in assigned] if isinstance(assigned, list) else []
                    notes.append((str(row.get("id") or ""), ids))
    index = acc_native.call(None, "note_tag_index", catalog=catalog, notes=notes)
    result = {key: tuple(names) for key, names in index.items()}
    print("result=<private>", file=sys.stderr)
    return result


def _names_by_note(notes_file: str) -> dict[str, tuple[str, ...]]:
    """Return the cached note-id → names map for one document.
    Parameters: notes_file - notes path.
    Returns: names indexed by note identifier.
    """
    print("notes_file=<private>", file=sys.stderr)
    path = (notes_file or "").strip()
    if not path:
        print("result=<private>", file=sys.stderr)
        return {}
    try:
        mtime = os.stat(path).st_mtime
    except OSError:
        print("result=<private>", file=sys.stderr)
        return {}
    cached = _NOTES_CACHE.get(path)
    if cached is not None and cached[0] == mtime:
        print("result=<private>", file=sys.stderr)
        return cached[1]
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("result=<private>", file=sys.stderr)
        return {}
    if not isinstance(document, dict):
        print("result=<private>", file=sys.stderr)
        return {}
    by_note = _tag_index(document)
    _NOTES_CACHE[path] = (mtime, by_note)
    print("result=<private>", file=sys.stderr)
    return by_note


def _resolve_notes_files(
    entries: Iterable[Any],
    notes_files: Sequence[str | Path] | None,
    registry_rows: Iterable[dict[str, Any]] | None,
) -> list[str]:
    """Return unique notes-document paths in discovery order.
    Parameters: entries - status rows; notes_files - explicit paths; registry_rows - session registry.
    Returns: ordered unique paths.
    """
    print("entries=<private> notes_files=<private> registry_rows=<private>", file=sys.stderr)
    files: list[str] = []
    seen: set[str] = set()

    def _add(value: object) -> None:
        """Append a nonempty notes path once, preserving discovery order.
        Parameters: value - path candidate.
        Returns: None.
        """
        print("value=<private>", file=sys.stderr)
        text = str(value or "").strip()
        if not text or text in seen:
            print("None", file=sys.stderr)
            return
        seen.add(text)
        files.append(text)
        print(None, file=sys.stderr)

    if notes_files:
        for item in notes_files:
            _add(item)
        print("result=<private>", file=sys.stderr)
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
    print("result=<private>", file=sys.stderr)
    return files
