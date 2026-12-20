"""scripts/codex_account_instances.py — tts slice.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path




def shlex_quote(value: str) -> str:
    """Quote ``value`` for POSIX shells without importing shlex at call sites.

    Args:
        value: Path or token to embed in a shell command.

    Returns:
        A single-quoted string safe for ``bash -lc``.
    """
    return "'" + value.replace("'", "'\"'\"'") + "'"


def reconcile_tts_hooks():
    """Refresh enabled TTS integration through its installed owner.

    Parameters: none.
    Returns: zero when unavailable/disabled or successfully reconciled, otherwise the failure status.
    """
    print('parameters=none', file=sys.stderr)
    command = Path.home() / '.local/bin/tts-reconcile'
    status = 0
    if command.is_file() and os.access(command, os.X_OK):
        try:
            completed = subprocess.run([str(command)], check=False, timeout=30,
                                       stdout=subprocess.DEVNULL)
            status = completed.returncode
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f'TTS hook reconciliation failed: {exc}', file=sys.stderr)
            status = 1
        if status:
            print('TTS hooks could not be refreshed; run tts-reconcile to retry.', file=sys.stderr)
    print(status, file=sys.stderr)
    return status
