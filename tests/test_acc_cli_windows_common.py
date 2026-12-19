"""Shared helpers, fixtures, and constants for the test_acc_cli_windows test modules.

Split out of tests/test_acc_cli_windows.py, which remains a thin facade re-exporting
these names alongside the per-area test modules.
"""

from __future__ import annotations
from acc_cli_windows import assign_in_progress_ids, identify_cli_windows

def _publish_display_ids(state_dir, rows):
    """Publish display-id rows into one temporary tracker state directory.

    Parameters: state_dir - temporary state directory; rows - window rows.
    Returns: None.
    """
    print(f"state_dir={state_dir} rows={rows}")
    from acc_cli_windows import cli_window_ids_path, publish_cli_window_ids

    publish_cli_window_ids(rows, cli_window_ids_path(state_dir))
    print(None)
