"""Tests for Phrase Automation note-tag lookup used by ACC titlebar boxes.

Drives the shipped :mod:`agent_note_tags` helpers against temporary notes
documents only — never the live ``notes.json``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from agent_note_tags import (
    note_tag_display_names,
    note_tags_for_entries,
    tag_names_from_notes_file,
)


def _document(
    *,
    note_id: str = "note-1",
    tag_ids: list[str] | None = None,
    catalog: list[dict] | None = None,
    collection: str = "current_notes",
) -> dict:
    """Return a minimal notes document with extra unused fields preserved."""
    tags = catalog if catalog is not None else [
        {"id": "tag-a", "name": "urgent", "color": [200, 40, 40], "extra": "keep"},
        {"id": "tag-b", "name": "review", "color": [40, 120, 200]},
    ]
    return {
        "version": 99,
        "unrelated": {"keep": True},
        "tags": tags,
        collection: [
            {
                "id": note_id,
                "text": "do not log this note body",
                "tags": list(tag_ids if tag_ids is not None else ["tag-b", "tag-a"]),
                "agent_extra": "forward-compat",
            }
        ],
        "projects": [{"id": "p1", "name": "Demo", "label": "not-a-note-tag"}],
    }


def test_lookup_returns_catalog_names_in_assignment_order():
    """Ids on the note resolve through the catalog without reordering to it."""
    document = _document(tag_ids=["tag-b", "tag-a"])

    assert note_tag_display_names(document, "note-1") == ["review", "urgent"]


def test_lookup_is_empty_without_tags_or_note_id():
    """No box payload when the note has no tags, or the window is unlinked."""
    document = _document(tag_ids=[])

    assert note_tag_display_names(document, "note-1") == []
    assert note_tag_display_names(document, "") == []
    assert note_tag_display_names(document, "missing-note") == []
    assert note_tag_display_names(None, "note-1") == []


def test_lookup_skips_unknown_ids_and_blank_names():
    """Catalog holes do not invent labels; assignment order is still kept."""
    document = _document(
        tag_ids=["missing", "tag-a", "tag-b"],
        catalog=[
            {"id": "tag-a", "name": "urgent", "color": [1, 2, 3]},
            {"id": "tag-b", "name": "  ", "color": [4, 5, 6]},
        ],
    )

    assert note_tag_display_names(document, "note-1") == ["urgent"]


def test_lookup_finds_notes_in_in_progress_collection():
    """In-progress notes are the usual Phrase Automation-linked agent target."""
    document = _document(collection="in_progress_notes", tag_ids=["tag-a"])

    assert note_tag_display_names(document, "note-1") == ["urgent"]


def test_notes_file_lookup_tracks_mtime_edits(tmp_path: Path):
    """A later document mtime yields renamed/reordered names, then empty."""
    path = tmp_path / "notes.json"
    path.write_text(json.dumps(_document(tag_ids=["tag-b", "tag-a"])), encoding="utf-8")

    assert tag_names_from_notes_file(str(path), "note-1") == ["review", "urgent"]
    assert tag_names_from_notes_file(str(path), "") == []

    edited = _document(tag_ids=["tag-a", "tag-b"])
    edited["tags"][0]["name"] = "hot"
    path.write_text(json.dumps(edited), encoding="utf-8")
    later = path.stat().st_mtime + 1
    os.utime(path, (later, later))

    assert tag_names_from_notes_file(str(path), "note-1") == ["hot", "review"]

    emptied = _document(tag_ids=[])
    path.write_text(json.dumps(emptied), encoding="utf-8")
    latest = path.stat().st_mtime + 1
    os.utime(path, (latest, latest))

    assert tag_names_from_notes_file(str(path), "note-1") == []


def test_note_tags_for_entries_omit_unlinked_and_empty_notes(tmp_path: Path):
    """Only a Phrase Automation-linked note with names produces a banner."""
    path = tmp_path / "notes.json"
    path.write_text(json.dumps(_document(tag_ids=["tag-a"])), encoding="utf-8")

    banners = note_tags_for_entries(
        [
            {"note_id": "note-1", "tmux_name": "acc-one"},
            {"note_id": "note-1-empty", "tmux_name": "acc-empty"},
            {"tmux_name": "acc-unlinked"},
        ],
        notes_files=[path],
    )

    assert list(banners) == ["note-1"]
    assert banners["note-1"].names == ("urgent",)
    assert banners["note-1"].text() == "urgent"


def test_tag_index_preserves_first_note_and_last_valid_catalog_name(tmp_path: Path):
    """Check collection precedence and duplicate tags across the file cache.
    Parameters: tmp_path - isolated notes directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    document = _document(tag_ids=[])
    document["tags"].extend([{"id": "tag-a", "name": " new "}, {"id": "tag-a", "name": ""}])
    document["done_notes"] = [
        {"id": "note-1", "tags": ["tag-a"]},
        {"id": "other", "tags": ["tag-b", "tag-a", " tag-b "]},
    ]
    path = tmp_path / "synthetic.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    for note_id, expected in [("note-1", []), ("other", ["review", "new"])]:
        assert note_tag_display_names(document, note_id) == expected, note_id
        assert tag_names_from_notes_file(str(path), note_id) == expected, note_id
    print(None)
