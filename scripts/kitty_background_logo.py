"""Give Python callers the native terminal logos of `src/logo/`."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import acc_native
from acc_logging_utils import get_logger
from agent_activity_age import TASK_COLORS
from kitty_outline import KittyOutlineTarget, resolve_kitty_targets_for_tmux

logger = get_logger("kitty_background_logo")

NEUTRAL_LOGO_COLOR = "e4e7ed"
BACKGROUND_LOGO_ENABLE_ENV = "ACC_KITTY_BACKGROUND_LOGO"
KITTEN = Path(__file__).resolve().with_name("kitty_background_logo_kitten.py")


@dataclass(frozen=True)
class BackgroundLogoStyle:
    """Harness and task category that choose a logo and its color."""

    kind: str = "generic"
    category: str = ""


def logo_color_for_category(category: str | None) -> str:
    """Choose the logo color of a task category.

    Parameters: category - task category or None.
    Returns: six hexadecimal digits.
    """
    print(f"category={category}", file=sys.stderr)
    result = TASK_COLORS.get(str(category or "").strip().lower(), NEUTRAL_LOGO_COLOR)
    print(result, file=sys.stderr)
    return result


def background_logo_enabled(env: Mapping[str, str]) -> bool:
    """Tell whether the user wants logos.

    Parameters: env - environment.
    Returns: False when the variable is 0, false, no or off.
    """
    print(f"env={type(env).__name__}", file=sys.stderr)
    result = env.get(BACKGROUND_LOGO_ENABLE_ENV, "1").strip().lower() not in {"0", "false", "no", "off"}
    print(result, file=sys.stderr)
    return result


class KittyBackgroundLogoSync:
    """Send logos to terminals and remember which ones they show."""

    def __init__(self, *, cache_dir: Path | None = None) -> None:
        """Start without known logos.

        Parameters: self - instance; cache_dir - picture folder or None for the default.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} cache_dir={cache_dir}", file=sys.stderr)
        self.applied: dict[str, str] = {}
        self._cache_dir = cache_dir
        print(None, file=sys.stderr)

    def sync(
        self,
        *,
        styles: Mapping[str, BackgroundLogoStyle] | None,
        targets: Sequence[KittyOutlineTarget] | None,
    ) -> dict[str, str]:
        """Send new or changed logos.

        Parameters: self - instance; styles - logo by terminal; targets - Kitty windows of the terminals.
        Returns: a fingerprint for each terminal that shows its logo.
        """
        print(f"self={object.__repr__(self)} styles={styles} targets={targets}", file=sys.stderr)
        if not background_logo_enabled(os.environ):
            self.applied = {}
            print({}, file=sys.stderr)
            return {}
        fields: dict[str, Any] = {
            "styles": {
                note: {"kind": style.kind, "color": logo_color_for_category(style.category)}
                for note, style in (styles or {}).items()
            },
            "targets": [
                {name: str(asdict(target)[name] or "").strip() for name in ("note_id", "listen_on", "window_id")}
                for target in targets or ()
            ],
            "applied": self.applied,
            "kitten": str(KITTEN),
            "cache_dir": None if self._cache_dir is None else str(self._cache_dir),
        }
        outcome = acc_native.call(logger, "logo_sync", **fields)
        self.applied = outcome["applied"]
        if outcome["failed"]:
            logger.warning("Logos were not shown: %s", outcome["failed"])
        result = dict(self.applied)
        print(result, file=sys.stderr)
        return result


def push_session_logo(registry_entry: Mapping[str, Any], *, category: str) -> bool:
    """Recolor the logo of one terminal at once.

    Parameters: registry_entry - saved session; category - its new task category.
    Returns: True when the terminal shows the logo.
    """
    print(f"tmux_name={registry_entry.get('tmux_name')} category={category}", file=sys.stderr)
    name = str(registry_entry.get("tmux_name") or "").strip()
    result = False
    if name and background_logo_enabled(os.environ):
        style = BackgroundLogoStyle(kind=str(registry_entry.get("kind") or ""), category=category)
        targets = resolve_kitty_targets_for_tmux({name: name})
        result = name in KittyBackgroundLogoSync().sync(styles={name: style}, targets=targets)
    print(result, file=sys.stderr)
    return result
