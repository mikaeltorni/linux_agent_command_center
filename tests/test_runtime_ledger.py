"""Public runtime ledger checkpoint and migration checks."""

import json
from datetime import datetime

from acc_daily_runtime import RUNTIME_FILENAME, RuntimeLedger


def test_checkpoint_ignores_out_of_order_samples_and_merges_coverage(tmp_path):
    """Preserve prior windows and save only at the checkpoint or a stop.
    Parameters: tmp_path - isolated runtime directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    path = tmp_path / RUNTIME_FILENAME
    path.write_text(json.dumps({"coverage": [[6, 9], [True, 5], [2, 6], [8, 8], None, ["4", 9]]}))
    ledger = RuntimeLedger(tmp_path)
    assert ledger.coverage == [(2, 9)]
    start = datetime(2026, 9, 23, 12).timestamp()
    ledger.observe(start, {"codex": 2})
    first = path.read_bytes()
    ledger.observe(start + 15, {"codex": 2})
    ledger.observe(start + 12, {})
    ledger.observe(start + 15, {})
    assert path.read_bytes() == first
    ledger.observe(start + 30, {"codex": 2})
    assert RuntimeLedger(tmp_path).daily == {"2026-09-23": {"codex": 60}}
    ledger.observe(start + 46, {"codex": 1})
    ledger.observe(start + 48.5, {})
    saved = RuntimeLedger(tmp_path)
    assert saved.daily == {"2026-09-23": {"codex": 62.5}}
    assert saved.coverage == [(2, 9), (start, start + 30), (start + 46, start + 48.5)]
    print(None)
