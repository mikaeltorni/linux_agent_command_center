"""scripts/rate_limit_timer.py — priority slice.
"""
from __future__ import annotations

from typing import Any, Mapping




def cx_priority_fallback(
    current: str, preferred: str, available: Mapping[str, tuple[str, int]],
    blocked: frozenset[str] | set[str] = frozenset(),
) -> str:
    """Choose the default CX fallback for an account with no manual destination.

    Parameters: current - console account tag; preferred - selected priority tag;
        available - ordered verified account mapping; blocked - ineligible destinations.
    Returns: the preferred alternate or the first other available CX tag, or empty.
    """
    print(f"current={current} preferred={preferred} available={available} blocked={blocked}")
    result = ""
    if preferred in available and current.startswith("CX"):
        if preferred != current and preferred not in blocked:
            result = preferred
        else:
            result = next(
                (tag for tag in available if tag.startswith("CX") and tag != current and tag not in blocked),
                "",
            )
    print(result)
    return result


def target_cli_tag(target: int | str) -> str:
    """Resolve a saved target to its full account badge.

    Parameters: target - legacy Codex number, full badge tag or zero for off.
    Returns: full badge tag or the empty string.
    """
    print(f"target={target}")
    result = f"CX{target}" if isinstance(target, int) and target else str(target or "")
    print(result)
    return result


def cli_banner_identity(identity: str, target: int | str, forever: bool) -> str:
    """Format the identity, optional failover target, and cycling mode.

    Parameters: identity - current console tag; target - destination tag or legacy
        Codex number, with zero meaning off; forever - whether repeat mode is on.
    Returns: the complete badge identity before any status text.
    """
    print(f"identity={identity} target={target} forever={forever}")
    destination = target_cli_tag(target)
    if destination == identity:
        destination = ""
    if identity.startswith("CX") and destination.startswith("CX"):
        destination = destination[2:]
    result = identity
    if destination:
        result += f"→{destination}"
    if forever:
        result += "∞"
    print(result)
    return result
