"""scripts/session_worktree.py — grok slice.
"""
from __future__ import annotations

import sys

import acc_native


def grok_recovery_turn_state(session_id: str, grok_home: str, requested_ns: int, boot_ns: int) -> tuple[str, int]:
    """Read the latest pre-boot turn of the exact Grok conversation.

    Parameters: session_id - native conversation id; grok_home - saved runtime home;
        requested_ns - ACC turn receipt time; boot_ns - current boot time.
    Returns: open, shutdown, interrupted or empty state, plus the end epoch in
        nanoseconds when interrupted and zero otherwise.
    """
    print(f"session_id={session_id} grok_home={grok_home} requested_ns={requested_ns} "
          f"boot_ns={boot_ns}", file=sys.stderr)
    state, ended_ns = acc_native.call(
        logger, "recovery", agent="grok", session=session_id, home=grok_home,
        requested_ns=int(requested_ns), boot_ns=int(boot_ns),
    )
    print((state, ended_ns), file=sys.stderr)
    return state, ended_ns
