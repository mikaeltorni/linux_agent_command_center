"""scripts/acc_rate_limit_windows.py — model slice.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterable, Mapping, Sequence




@dataclass(frozen=True)
class AgentWindow:
    """One on-screen ACC agent terminal.

    Attributes:
        window_id: Decimal X11 window id as reported by ``xdotool search``.
        pid: Process id owning the window.
        tmux_name: ACC tmux session the terminal is attached to.
        kind: ACC agent runtime kind parsed from ``tmux_name``.
        codex_instance: ``ACC_CODEX_INSTANCE`` pin, or "" for other harnesses.
    """

    window_id: str
    pid: int
    tmux_name: str
    kind: str
    codex_instance: str = ""


@dataclass(frozen=True)
class HiddenWindow:
    """One minimized terminal awaiting its rate-limit reset.

    Attributes:
        window_id: Decimal X11 window id that was minimized.
        tmux_name: ACC tmux session the window is attached to.
        kind: ACC agent runtime kind.
        codex_instance: Codex account pin, or "" for other harnesses.
        deadline: Reset moment in epoch seconds; ``0`` when the block is a
            credit exhaustion that no window reset will clear.
        hidden_at: Epoch seconds the window was minimized.
    """

    window_id: str
    tmux_name: str
    kind: str
    codex_instance: str = ""
    deadline: int = 0
    hidden_at: float = 0.0

    def as_payload(self) -> dict[str, Any]:
        """Return the JSON-serializable ledger form of this record."""
        return {
            "window_id": self.window_id,
            "tmux_name": self.tmux_name,
            "kind": self.kind,
            "codex_instance": self.codex_instance,
            "deadline": int(self.deadline),
            "hidden_at": float(self.hidden_at),
        }

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> "HiddenWindow | None":
        """Rebuild one record from the ledger, or None when it is unusable."""
        window_id = str(payload.get("window_id") or "").strip()
        tmux_name = str(payload.get("tmux_name") or "").strip()
        if not window_id or not tmux_name:
            return None
        try:
            deadline = int(float(payload.get("deadline") or 0))
        except (TypeError, ValueError):
            deadline = 0
        try:
            hidden_at = float(payload.get("hidden_at") or 0.0)
        except (TypeError, ValueError):
            hidden_at = 0.0
        return cls(
            window_id=window_id,
            tmux_name=tmux_name,
            kind=str(payload.get("kind") or "").strip().lower(),
            codex_instance=str(payload.get("codex_instance") or "").strip(),
            deadline=deadline,
            hidden_at=hidden_at,
        )
