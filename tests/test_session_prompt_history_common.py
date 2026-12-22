"""Shared helpers, fixtures, and constants for the test_session_prompt_history test modules.

Split out of tests/test_session_prompt_history.py, which remains a thin facade re-exporting
these names alongside the per-area test modules.
"""

from __future__ import annotations
import json
import sqlite3
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock
import session_prompt_history

def _write(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8")


class _FakeGeometry:
    """Capture the max size hints a window receives.

    Parameters: none (constructor).
    Returns: instance with max_width and max_height attributes.
    """

    def __init__(self):
        """Initialize the hint fields to unset sentinels.

        Parameters: self - the geometry double.
        Returns: None.
        """
        print(f"self={self}")
        self.max_width = -1
        self.max_height = -1
        print(self)


def _write_vibe_session(vibe_home, session_id, chunk_entries, journal_records=()):
    """Write one fake Vibe session transcript with chunk and journal files.

    Parameters: vibe_home - fake VIBE_HOME root; session_id - runtime session id;
        chunk_entries - list of chunk entry dicts; journal_records - journal JSONL records.
    Returns: None.
    """
    print(f"vibe_home={vibe_home} session_id={session_id} chunk_entries={chunk_entries} journal_records={journal_records}")
    root = vibe_home / "logs" / "session" / "unified" / session_id
    (root / "chunks").mkdir(parents=True)
    (root / "chunks" / "aaaa.json").write_text(json.dumps(chunk_entries) + "\n", encoding="utf-8")
    if journal_records:
        (root / "journal").mkdir(parents=True)
        _write(root / "journal" / "0000000000000001.jsonl", journal_records)
    print(None)
