#!/usr/bin/env python3
"""Give Python callers the native ACC provider window icons and classes."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import acc_native
from acc_logging_utils import get_logger

logger = get_logger(__name__)

WM_CLASS_PREFIX = "kitty-acc-agent-"
PHRASE_WINDOW_CLASS_PREFIX = "kitty-agent-"
ICON_BACKGROUND = "#1b1d22"


@dataclass(frozen=True)
class ProviderIcon:
    """Describe one ACC session provider's desktop name, color, and SVG mark."""

    name: str
    color: str
    mark: str


PROVIDER_ICONS: dict[str, ProviderIcon] = {
    kind: ProviderIcon(**spec)
    for kind, spec in acc_native.call(logger, "window_icons", action="providers").items()
}


def window_class_for_kind(kind: str) -> str | None:
    """Return the ACC-owned Kitty class for a supported session kind.

    Parameters: kind - session kind such as ``codex`` or ``vibe``.
    Returns: the ``kitty-acc-agent-<kind>`` class, or None for an unknown kind.
    """
    print(f"kind={kind}", file=sys.stderr)
    result = acc_native.call(logger, "window_icons", action="class", kind=kind or "")
    print(result, file=sys.stderr)
    return result


def window_can_attach_in_place(kind: str, wm_class: str | None) -> bool:
    """Return whether an existing OS window carries this provider's brand.

    Parameters: kind - session kind being launched; wm_class - existing window's WM_CLASS.
    Returns: True when the window carries the matching ACC or Phrase Automation class.
    """
    print(f"kind={kind} wm_class={wm_class}", file=sys.stderr)
    result = acc_native.call(
        logger, "window_icons", action="attach", kind=kind or "", wm_class=wm_class
    )
    print(result, file=sys.stderr)
    return result


def icon_directory(data_home: Path | None = None) -> Path:
    """Return the directory containing generated ACC window icons.

    Parameters: data_home - optional data-home override for tests.
    Returns: the ``agent-command-center/agent-icons`` directory path.
    """
    print(f"data_home={data_home}", file=sys.stderr)
    result = Path(acc_native.call(
        logger, "window_icons", action="icon_directory",
        data_home=None if data_home is None else str(data_home),
    ))
    print(result, file=sys.stderr)
    return result


def applications_directory(data_home: Path | None = None) -> Path:
    """Return the freedesktop application-entry directory.

    Parameters: data_home - optional data-home override for tests.
    Returns: the ``applications`` directory path.
    """
    print(f"data_home={data_home}", file=sys.stderr)
    result = Path(acc_native.call(
        logger, "window_icons", action="applications_directory",
        data_home=None if data_home is None else str(data_home),
    ))
    print(result, file=sys.stderr)
    return result


def build_provider_icon_svg(kind: str) -> str:
    """Render the standalone provider icon SVG for ``kind``.

    Parameters: kind - provider key present in ``PROVIDER_ICONS``.
    Returns: the complete SVG document text with the provider mark embedded.
    """
    print(f"kind={kind}", file=sys.stderr)
    result = acc_native.call(logger, "window_icons", action="svg", kind=kind)
    if result is None:
        raise KeyError(kind)
    print(result, file=sys.stderr)
    return result


def build_desktop_entry(kind: str, icon_path: Path) -> str:
    """Render the hidden desktop entry binding ``kind`` to ``icon_path``.

    Parameters: kind - provider key present in ``PROVIDER_ICONS``; icon_path - installed SVG icon path.
    Returns: the ``.desktop`` entry text with ``StartupWMClass`` set to the kind's class.
    """
    print(f"kind={kind} icon_path={icon_path}", file=sys.stderr)
    result = acc_native.call(
        logger, "window_icons", action="desktop", kind=kind, icon_path=str(icon_path)
    )
    if result is None:
        raise KeyError(kind)
    print(result, file=sys.stderr)
    return result


def ensure_provider_window_icon(
    kind: str,
    *,
    data_home: Path | None = None,
) -> str | None:
    """Install ``kind``'s icon/desktop entry and return its Kitty class.

    Parameters: kind - session kind to brand; data_home - optional data-home override for tests.
    Returns: the installed class, or None when unsupported or unwritable.
    """
    print(f"kind={kind} data_home={data_home}", file=sys.stderr)
    result = acc_native.call(
        logger, "window_icons", action="ensure", kind=kind or "",
        data_home=None if data_home is None else str(data_home),
    )
    print(result, file=sys.stderr)
    return result


def install_all_provider_window_icons(*, data_home: Path | None = None) -> int:
    """Install every known provider icon and return the successful count.

    Parameters: data_home - optional data-home override for tests.
    Returns: the number of providers whose icon and desktop entry installed successfully.
    """
    print(f"data_home={data_home}", file=sys.stderr)
    result = acc_native.call(
        logger, "window_icons", action="install_all",
        data_home=None if data_home is None else str(data_home),
    )
    print(result, file=sys.stderr)
    return result


def main(argv: list[str] | None = None) -> int:
    """Install all icons through the native compatibility entrypoint.

    Parameters: argv - command-line arguments, only ``["--install-all"]`` is accepted.
    Returns: 0 when every provider installed, 2 on usage error, 1 on partial failure.
    """
    print(f"argv={argv}", file=sys.stderr)
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments != ["--install-all"]:
        print("usage: acc_window_icons.py --install-all", file=sys.stderr)
        print(2, file=sys.stderr)
        return 2
    installed = install_all_provider_window_icons()
    print(f"Installed {installed} Agent Command Center provider window icons")
    result = 0 if installed == len(PROVIDER_ICONS) else 1
    print(result, file=sys.stderr)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
