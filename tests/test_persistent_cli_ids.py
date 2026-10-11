"""Public numeric-ID regressions with isolated durable state."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from acc_cli_windows import assign_present_cli_window_ids, cli_window_ids_path, publish_cli_window_ids


def test_ids_survive_closure_reordering_and_100_sessions(tmp_path):
    """Keep IDs after closure and continue beyond one hundred closed windows.

    Parameters: tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    initial = assign_present_cli_window_ids(({"note_id": "old"}, {"note_id": "kept"}), state_dir=tmp_path)
    assert [row["display_id"] for row in initial] == [0, 1]
    assert assign_present_cli_window_ids((), state_dir=tmp_path) == ()
    for number in range(2, 102):
        rows = assign_present_cli_window_ids(({"note_id": f"closed-{number}"},), state_dir=tmp_path)
        assert rows[0]["display_id"] == number
        assert publish_cli_window_ids((), cli_window_ids_path(tmp_path))
    rows = assign_present_cli_window_ids(({"note_id": "new", "x": 0}, {"note_id": "kept", "x": 999}), state_dir=tmp_path)
    assert {row["instance_id"]: row["display_id"] for row in rows} == {"new": 102, "kept": 1}
    assert assign_present_cli_window_ids(({"note_id": "old", "phase": "DONE"},), state_dir=tmp_path)[0]["display_id"] == 0
    print(None)


def test_migration_preserves_published_ids_and_restart(tmp_path):
    """Import visible IDs and reopen durable storage in a fresh process.

    Parameters: tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import os
    import subprocess
    import sys

    assert publish_cli_window_ids(({"instance_id": "old", "display_id": 37},), cli_window_ids_path(tmp_path))
    rows = assign_present_cli_window_ids(({"note_id": "new"}, {"note_id": "old"}), state_dir=tmp_path)
    assert {row["instance_id"]: row["display_id"] for row in rows} == {"new": 38, "old": 37}
    script = 'from pathlib import Path; from acc_cli_windows import assign_present_cli_window_ids; import sys; rows=assign_present_cli_window_ids(({"note_id":"old"},{"note_id":"next"}),state_dir=Path(sys.argv[1])); assert [r["display_id"] for r in rows]==[37,39]'
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'scripts'))
    subprocess.run([sys.executable, '-c', script, str(tmp_path)], env=env, check=True)
    print(None)


def test_concurrent_allocation_is_unique(tmp_path):
    """Serialize competing writers and share the same ID for duplicate identity.

    Parameters: tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    with ThreadPoolExecutor(max_workers=8) as pool:
        batches = list(pool.map(lambda n: assign_present_cli_window_ids(({"note_id": f"session-{n}"}, {"note_id": "shared"}), state_dir=tmp_path), range(20)))
    ids = {row["instance_id"]: row["display_id"] for batch in batches for row in batch}
    assert len(ids) == len(set(ids.values())) == 21
    assert len({row["display_id"] for batch in batches for row in batch if row["instance_id"] == "shared"}) == 1
    print(None)


def test_invalid_identity_does_not_allocate(tmp_path):
    """Ignore unidentifiable windows without consuming an ID.

    Parameters: tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    assert assign_present_cli_window_ids(({}, None), state_dir=tmp_path) == ()
    assert assign_present_cli_window_ids(({"note_id": "valid"},), state_dir=tmp_path)[0]["display_id"] == 0
    print(None)


def test_default_outline_path_does_not_renumber_survivor():
    """Keep the on-screen ID when the other window closes.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    before = assign_present_cli_window_ids(({"note_id": "first"}, {"note_id": "survivor"}))
    assert [row["display_id"] for row in before] == [0, 1]
    after = assign_present_cli_window_ids(({"note_id": "survivor"},))
    assert after[0]["display_id"] == 1
    print(None)


def test_help_explains_permanent_ids():
    """Expose the permanent numeric-ID contract through terminal help.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import subprocess
    import sys

    result = subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / 'scripts/codex-agent-tracker'), 'help', 'w'], text=True, capture_output=True, check=True)
    assert 'never reused' in result.stdout
    assert 'cli_window_id_ledger.sqlite3' in result.stdout
    print(None)


def test_corrupt_ledger_does_not_recycle_ids(tmp_path):
    """Fail closed rather than reassign numbers when durable storage is damaged.

    Parameters: tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import sqlite3
    import pytest

    rows = assign_present_cli_window_ids(({"note_id": "first"},), state_dir=tmp_path)
    assert rows[0]['display_id'] == 0
    ledger = tmp_path / 'cli_window_id_ledger.sqlite3'
    ledger.write_bytes(b'broken database')
    with pytest.raises(sqlite3.DatabaseError):
        assign_present_cli_window_ids(({"note_id": "new"},), state_dir=tmp_path)
    assert ledger.read_bytes() == b'broken database'
    print(None)
