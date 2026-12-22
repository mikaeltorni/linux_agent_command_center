#!/usr/bin/env python3
"""Install provider-specific desktop icons for ACC-owned Kitty windows.

Phrase Automation gives Notes-originated agent terminals its own
``kitty-agent-*`` classes.  Agent Command Center deliberately uses a separate
``kitty-acc-agent-*`` namespace so command-line session routing can receive the
same provider identity without rewriting or taking ownership of Notes windows.

GNOME and other freedesktop shells associate a window with an icon by matching
its ``WM_CLASS``/Wayland app id to a desktop entry's ``StartupWMClass``.  This
module generates those hidden desktop entries and compact SVG marks without an
external asset or package dependency.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from acc_logging_utils import get_logger

logger = get_logger(__name__)

WM_CLASS_PREFIX = "kitty-acc-agent-"
# Phrase Automation notes windows use a distinct prefix so ACC can tell a
# provider-branded notes terminal from a generic Kitty the user typed `ga` in.
PHRASE_WINDOW_CLASS_PREFIX = "kitty-agent-"
# Phrase notes windows brand by launcher key (ga/ca/cca/…). Keep this mapping
# here so ACC does not import Phrase Automation.
PHRASE_LAUNCHER_FOR_KIND = {
    "antigravity": "aa",
    "api": "oa",
    "claude": "cca",
    "cline": "cla",
    "codex": "ca",
    "grok": "ga",
    "nvidia": "na",
    "opencode": "oca",
    "openrouter": "oa",
    "qwen": "qa",
}
ICON_BACKGROUND = "#1b1d22"


@dataclass(frozen=True)
class ProviderIcon:
    """Describe one ACC session provider's desktop name, color, and SVG mark."""

    name: str
    color: str
    mark: str


_OPENAI_MARK = """<g fill="currentColor">
    <path d="M32 5.5a12.5 12.5 0 0 1 12.5 12.5v10.5a7.5 7.5 0 0 1-15 0V18a2.5 2.5 0 0 0-5 0v10.5a12.5 12.5 0 0 0 25 0V18A17.5 17.5 0 0 0 32 .5v5Z"/>
    <path d="M32 5.5a12.5 12.5 0 0 1 12.5 12.5v10.5a7.5 7.5 0 0 1-15 0V18a2.5 2.5 0 0 0-5 0v10.5a12.5 12.5 0 0 0 25 0V18A17.5 17.5 0 0 0 32 .5v5Z" transform="rotate(60 32 32)"/>
    <path d="M32 5.5a12.5 12.5 0 0 1 12.5 12.5v10.5a7.5 7.5 0 0 1-15 0V18a2.5 2.5 0 0 0-5 0v10.5a12.5 12.5 0 0 0 25 0V18A17.5 17.5 0 0 0 32 .5v5Z" transform="rotate(120 32 32)"/>
    <path d="M32 5.5a12.5 12.5 0 0 1 12.5 12.5v10.5a7.5 7.5 0 0 1-15 0V18a2.5 2.5 0 0 0-5 0v10.5a12.5 12.5 0 0 0 25 0V18A17.5 17.5 0 0 0 32 .5v5Z" transform="rotate(180 32 32)"/>
    <path d="M32 5.5a12.5 12.5 0 0 1 12.5 12.5v10.5a7.5 7.5 0 0 1-15 0V18a2.5 2.5 0 0 0-5 0v10.5a12.5 12.5 0 0 0 25 0V18A17.5 17.5 0 0 0 32 .5v5Z" transform="rotate(240 32 32)"/>
    <path d="M32 5.5a12.5 12.5 0 0 1 12.5 12.5v10.5a7.5 7.5 0 0 1-15 0V18a2.5 2.5 0 0 0-5 0v10.5a12.5 12.5 0 0 0 25 0V18A17.5 17.5 0 0 0 32 .5v5Z" transform="rotate(300 32 32)"/>
  </g>"""

# Official Mistral AI color mark (https://mistral.ai/favicon.svg) — the same
# artwork the ACC taskbar shows for vibe CLI sessions — scaled from its 183
# unit box into the 64 unit mark box used by build_provider_icon_svg. The mark
# keeps its own palette, so the currentColor substitution is a no-op for it.
_MISTRAL_MARK = """<g transform="scale(0.349727)">
    <rect x="33" y="33" width="24" height="23" fill="#FFAF01"/>
    <rect x="33" y="56" width="47" height="24" fill="#FF8204"/>
    <rect x="33" y="80" width="118" height="23" fill="#FA500F"/>
    <rect x="127" y="103" width="24" height="24" fill="#E10500"/>
    <rect x="80" y="103" width="24" height="24" fill="#E10500"/>
    <rect x="33" y="103" width="24" height="24" fill="#E10500"/>
    <rect x="104" y="127" width="70" height="23" fill="#C4001D"/>
    <rect x="10" y="127" width="70" height="23" fill="#C4001D"/>
    <rect x="104" y="56" width="47" height="24" fill="#FF8204"/>
    <rect x="127" y="33" width="24" height="23" fill="#FFAF01"/>
  </g>"""

# Google Antigravity color arch mark — matching the ACC taskbar and AFK
# antigravity.svg artwork. Keeps its own palette so currentColor is a no-op.
_ANTIGRAVITY_MARK = """<defs>
    <clipPath id="ag-arch">
      <path d="M 32 4 C 41.5 4, 45.5 17, 50.2 34 C 53.8 46.5, 57.5 53, 59.4 55.8 C 60.6 57.6, 59.5 60, 57.2 60 C 53.6 60, 49.4 56.2, 45.2 49.2 C 41.4 42.8, 37.6 34.5, 32 34.5 C 26.4 34.5, 22.6 42.8, 18.8 49.2 C 14.6 56.2, 10.4 60, 6.8 60 C 4.5 60, 3.4 57.6, 4.6 55.8 C 6.5 53, 10.2 46.5, 13.8 34 C 18.5 17, 22.5 4, 32 4 Z"/>
    </clipPath>
    <radialGradient id="ag-green" cx="24%" cy="28%" r="36%">
      <stop offset="0%" stop-color="#34A853"/>
      <stop offset="55%" stop-color="#5BB956" stop-opacity="0.72"/>
      <stop offset="100%" stop-color="#34A853" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="ag-yellow" cx="44%" cy="9%" r="32%">
      <stop offset="0%" stop-color="#FBBC05"/>
      <stop offset="52%" stop-color="#F6B623" stop-opacity="0.78"/>
      <stop offset="100%" stop-color="#FBBC05" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="ag-red" cx="69%" cy="22%" r="34%">
      <stop offset="0%" stop-color="#EA4335"/>
      <stop offset="55%" stop-color="#E84E3B" stop-opacity="0.78"/>
      <stop offset="100%" stop-color="#EA4335" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="ag-blue-core" cx="50%" cy="54%" r="34%">
      <stop offset="0%" stop-color="#4285F4" stop-opacity="0.95"/>
      <stop offset="65%" stop-color="#4285F4" stop-opacity="0.55"/>
      <stop offset="100%" stop-color="#4285F4" stop-opacity="0"/>
    </radialGradient>
  </defs>
  <g clip-path="url(#ag-arch)">
    <rect width="64" height="64" fill="#4285F4"/>
    <rect width="64" height="64" fill="url(#ag-green)"/>
    <rect width="64" height="64" fill="url(#ag-yellow)"/>
    <rect width="64" height="64" fill="url(#ag-red)"/>
    <rect width="64" height="64" fill="url(#ag-blue-core)"/>
  </g>"""

PROVIDER_ICONS: dict[str, ProviderIcon] = {
    "antigravity": ProviderIcon("Google Antigravity", "#8ab4f8", _ANTIGRAVITY_MARK),
    "codex": ProviderIcon("Codex", "#10a37f", _OPENAI_MARK),
    "api": ProviderIcon(
        "API Agent",
        "#4fa6ff",
        '<g fill="none" stroke="currentColor" stroke-width="5" stroke-linecap="round"><path d="M12 20h40M12 32h40M12 44h40"/><circle cx="20" cy="20" r="4" fill="currentColor"/><circle cx="42" cy="32" r="4" fill="currentColor"/><circle cx="28" cy="44" r="4" fill="currentColor"/></g>',
    ),
    # Same Claude mark as assets/afk-icons/claude.svg (100 unit box), scaled into
    # the 64 unit mark box so the taskbar matches the CLI terminal logo.
    "claude": ProviderIcon(
        "Claude Code",
        "#d97757",
        '<g fill="currentColor" transform="scale(.64)"><path d="M46.38 36.48L44.80 6.50Q46.10 2.00 50.00 2.00Q53.90 2.00 55.20 6.50L53.62 36.48L67.25 9.73Q70.62 6.48 74.00 8.43Q77.38 10.38 76.25 14.93L59.90 40.10L85.07 23.75Q89.62 22.62 91.57 26.00Q93.52 29.38 90.27 32.75L63.52 46.38L93.50 44.80Q98.00 46.10 98.00 50.00Q98.00 53.90 93.50 55.20L63.52 53.62L90.27 67.25Q93.52 70.62 91.57 74.00Q89.62 77.38 85.07 76.25L59.90 59.90L76.25 85.07Q77.38 89.62 74.00 91.57Q70.62 93.52 67.25 90.27L53.62 63.52L55.20 93.50Q53.90 98.00 50.00 98.00Q46.10 98.00 44.80 93.50L46.38 63.52L32.75 90.27Q29.38 93.52 26.00 91.57Q22.62 89.62 23.75 85.07L40.10 59.90L14.93 76.25Q10.38 77.38 8.43 74.00Q6.48 70.62 9.73 67.25L36.48 53.62L6.50 55.20Q2.00 53.90 2.00 50.00Q2.00 46.10 6.50 44.80L36.48 46.38L9.73 32.75Q6.48 29.38 8.43 26.00Q10.38 22.62 14.93 23.75L40.10 40.10L23.75 14.93Q22.62 10.38 26.00 8.43Q29.38 6.48 32.75 9.73Z"/></g>',
    ),
    "cline": ProviderIcon(
        "Cline",
        "#9d7cd8",
        '<g fill="none" stroke="currentColor" stroke-width="6.5" stroke-linecap="round" stroke-linejoin="round"><path d="M23 18 9 32l14 14M41 18l14 14-14 14M36 15l-8 34"/></g>',
    ),
    "grok": ProviderIcon(
        "Grok",
        "#e6e6e6",
        '<g fill="none" stroke="currentColor" stroke-width="7" stroke-linecap="round"><path d="M16 16c10 0 18 8 32 32M48 16c-10 0-18 8-32 32"/></g>',
    ),
    "nvidia": ProviderIcon(
        "NVIDIA Codex",
        "#76b900",
        '<g fill="none" stroke="currentColor" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"><path d="M24 20a20 20 0 0 1 0 24c-9 0-16-5-16-12s7-12 16-12Z"/><path d="M24 14c14-4 30 3 32 18-10 12-26 15-38 8"/></g>',
    ),
    "opencode": ProviderIcon(
        "OpenCode",
        "#f2c94c",
        '<g fill="none" stroke="currentColor" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"><path d="M24 15 8 32l16 17M40 15l16 17-16 17"/><circle cx="32" cy="32" r="5" fill="currentColor" stroke="none"/></g>',
    ),
    "openrouter": ProviderIcon(
        "OpenRouter",
        "#8b9dff",
        '<g fill="none" stroke="currentColor" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"><path d="M6 20h12l10 12h10M6 44h12l10-12h10"/></g><path d="m40 20 18 12-18 12Z" fill="currentColor"/>',
    ),
    "qwen": ProviderIcon(
        "Qwen",
        "#615ced",
        '<path d="m32 4 22 18-22 38-22-38Z" fill="currentColor" opacity=".35"/><g fill="none" stroke="currentColor" stroke-width="5" stroke-linejoin="round" stroke-linecap="round"><path d="m32 4 22 18-22 38-22-38ZM10 22h44M32 4 22 22l10 38M32 4l10 18-10 38"/></g>',
    ),
    "vibe": ProviderIcon("Mistral Vibe", "#fa500f", _MISTRAL_MARK),
}


def window_class_for_kind(kind: str) -> str | None:
    """Return the ACC-owned Kitty class for a supported session kind.

    Parameters: kind - session kind such as ``codex`` or ``vibe``.
    Returns: the ``kitty-acc-agent-<kind>`` class, or None for an unknown kind.
    """
    print(f"kind={kind}", file=sys.stderr)
    normalized = (kind or "").strip().lower()
    if normalized not in PROVIDER_ICONS:
        print(None, file=sys.stderr)
        return None
    result = f"{WM_CLASS_PREFIX}{normalized}"
    print(result, file=sys.stderr)
    return result


def window_can_attach_in_place(kind: str, wm_class: str | None) -> bool:
    """Return whether an existing OS window already carries a provider icon.

    Phrase Automation notes windows use ``kitty-agent-<launcher>``. ACC-owned
    windows use ``kitty-acc-agent-<kind>``. A generic ``kitty`` class must not
    attach in place: command-line launches inherit a project's Phrase notes
    env vars, and attaching inside the launching Kitty leaves Grok (and the
    other providers) looking like a normal terminal.

    Parameters: kind - session kind being launched; wm_class - the existing window's WM_CLASS.
    Returns: True when the window already carries this kind's branded class.
    """
    print(f"kind={kind} wm_class={wm_class}", file=sys.stderr)
    cls = (wm_class or "").strip()
    if not cls:
        print(False, file=sys.stderr)
        return False
    expected_acc = window_class_for_kind(kind)
    if expected_acc and cls == expected_acc:
        print(True, file=sys.stderr)
        return True
    launcher = PHRASE_LAUNCHER_FOR_KIND.get((kind or "").strip().lower())
    result = bool(launcher) and cls == f"{PHRASE_WINDOW_CLASS_PREFIX}{launcher}"
    print(result, file=sys.stderr)
    return result


def _data_home() -> Path:
    """Return the current user's freedesktop data directory.

    Parameters: none.
    Returns: the ``XDG_DATA_HOME`` path, defaulting to ``~/.local/share``.
    """
    print("parameters=none", file=sys.stderr)
    result = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    print(result, file=sys.stderr)
    return result


def icon_directory(data_home: Path | None = None) -> Path:
    """Return the directory containing generated ACC window icons.

    Parameters: data_home - optional data-home override for tests.
    Returns: the ``agent-command-center/agent-icons`` directory path.
    """
    print(f"data_home={data_home}", file=sys.stderr)
    result = (data_home or _data_home()) / "agent-command-center" / "agent-icons"
    print(result, file=sys.stderr)
    return result


def applications_directory(data_home: Path | None = None) -> Path:
    """Return the freedesktop application-entry directory.

    Parameters: data_home - optional data-home override for tests.
    Returns: the ``applications`` directory path.
    """
    print(f"data_home={data_home}", file=sys.stderr)
    result = (data_home or _data_home()) / "applications"
    print(result, file=sys.stderr)
    return result


def build_provider_icon_svg(kind: str) -> str:
    """Render the standalone provider icon SVG for ``kind``.

    Parameters: kind - provider key present in ``PROVIDER_ICONS``.
    Returns: the complete SVG document text with the provider mark embedded.
    """
    print(f"kind={kind}", file=sys.stderr)
    spec = PROVIDER_ICONS[kind]
    mark = spec.mark.replace("currentColor", spec.color)
    result = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" '
        'width="64" height="64" role="img">\n'
        f"  <title>{spec.name} ACC terminal</title>\n"
        f'  <rect x="2" y="2" width="60" height="60" rx="14" fill="{ICON_BACKGROUND}"/>\n'
        f'  <g transform="translate(8 8) scale(.75)">{mark}</g>\n'
        "</svg>\n"
    )
    print(result, file=sys.stderr)
    return result


def build_desktop_entry(kind: str, icon_path: Path) -> str:
    """Render the hidden desktop entry binding ``kind`` to ``icon_path``.

    Parameters: kind - provider key present in ``PROVIDER_ICONS``; icon_path - installed SVG icon path.
    Returns: the ``.desktop`` entry text with ``StartupWMClass`` set to the kind's class.
    """
    print(f"kind={kind} icon_path={icon_path}", file=sys.stderr)
    spec = PROVIDER_ICONS[kind]
    wm_class = window_class_for_kind(kind)
    result = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={spec.name} (ACC)\n"
        "Comment=Agent Command Center terminal session\n"
        "Exec=kitty\n"
        "Terminal=false\n"
        "NoDisplay=true\n"
        f"Icon={icon_path}\n"
        f"StartupWMClass={wm_class}\n"
    )
    print(result, file=sys.stderr)
    return result


def _write_if_changed(path: Path, content: str) -> bool:
    """Write ``content`` atomically enough for idempotent user configuration.

    Parameters: path - destination file; content - exact text to store.
    Returns: True when the file was created or its content changed.
    """
    print(f"path={path} content={content}", file=sys.stderr)
    if path.is_file() and path.read_text(encoding="utf-8") == content:
        print(False, file=sys.stderr)
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    print(True, file=sys.stderr)
    return True


def ensure_provider_window_icon(
    kind: str,
    *,
    data_home: Path | None = None,
) -> str | None:
    """Install ``kind``'s icon/desktop entry and return its Kitty class.

    Failures are intentionally non-fatal: a session must still open when a
    home directory is read-only or a desktop shell ignores freedesktop entries.

    Parameters: kind - session kind to brand; data_home - optional data-home override for tests.
    Returns: the installed ``kitty-acc-agent-<kind>`` class, or None when unsupported or unwritable.
    """
    print(f"kind={kind} data_home={data_home}", file=sys.stderr)
    normalized = (kind or "").strip().lower()
    wm_class = window_class_for_kind(normalized)
    if wm_class is None:
        print(None, file=sys.stderr)
        return None
    icon_path = icon_directory(data_home) / f"{normalized}.svg"
    entry_path = applications_directory(data_home) / (
        f"agent-command-center-{normalized}.desktop"
    )
    try:
        changed = _write_if_changed(icon_path, build_provider_icon_svg(normalized))
        changed |= _write_if_changed(
            entry_path,
            build_desktop_entry(normalized, icon_path),
        )
    except OSError as exc:
        logger.warning("provider window icon install failed kind=%s: %s", normalized, exc)
        print(None, file=sys.stderr)
        return None
    if changed:
        logger.info("installed provider window icon kind=%s class=%s", normalized, wm_class)
    print(wm_class, file=sys.stderr)
    return wm_class


def install_all_provider_window_icons(*, data_home: Path | None = None) -> int:
    """Install every known provider icon and return the successful count.

    Parameters: data_home - optional data-home override for tests.
    Returns: the number of providers whose icon and desktop entry installed successfully.
    """
    print(f"data_home={data_home}", file=sys.stderr)
    installed = sum(
        ensure_provider_window_icon(kind, data_home=data_home) is not None
        for kind in PROVIDER_ICONS
    )
    print(installed, file=sys.stderr)
    return installed


def main(argv: list[str] | None = None) -> int:
    """Install all icons for the standalone installer's ``--install-all`` call.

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
