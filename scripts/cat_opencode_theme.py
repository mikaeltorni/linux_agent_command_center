"""Allow Kitty backgrounds through OpenCode's full-screen terminal surface."""

import json
import sys
from pathlib import Path

from kitty_background_logo import background_logo_enabled

_THEME_NAME = "acc-kitty"
_COLORS = {
    "primary": "#6cb6ff",
    "secondary": "#be93fd",
    "accent": "#ffba66",
    "error": "#ff7272",
    "warning": "#ffbf68",
    "success": "#73df98",
    "info": "#70caff",
    "text": "#e4e7ed",
    "textMuted": "#999ba1",
    "background": "none",
    "backgroundPanel": "#191b20",
    "backgroundElement": "#272a30",
    "border": "#484a52",
    "borderActive": "#6cb6ff",
    "borderSubtle": "#2a2b31",
    "backgroundMenu": "#191b20",
    "diffContextBg": "#191b20",
    "selectedListItemText": "#191b20",
    "diffAdded": "#73df98",
    "diffHighlightAdded": "#73df98",
    "markdownCode": "#73df98",
    "syntaxString": "#73df98",
    "diffRemoved": "#ff7272",
    "diffHighlightRemoved": "#ff7272",
    "diffContext": "#999ba1",
    "diffLineNumber": "#999ba1",
    "syntaxComment": "#999ba1",
    "markdownHorizontalRule": "#999ba1",
    "diffHunkHeader": "#be93fd",
    "syntaxKeyword": "#be93fd",
    "diffAddedBg": "#113424",
    "diffAddedLineNumberBg": "#113424",
    "diffRemovedBg": "#461d25",
    "diffRemovedLineNumberBg": "#461d25",
    "markdownText": "#e4e7ed",
    "markdownHeading": "#e4e7ed",
    "markdownStrong": "#e4e7ed",
    "markdownCodeBlock": "#e4e7ed",
    "syntaxVariable": "#e4e7ed",
    "syntaxPunctuation": "#e4e7ed",
    "markdownLinkText": "#70caff",
    "markdownListEnumeration": "#70caff",
    "markdownImageText": "#70caff",
    "syntaxType": "#70caff",
    "syntaxOperator": "#70caff",
    "markdownLink": "#6cb6ff",
    "markdownListItem": "#6cb6ff",
    "markdownImage": "#6cb6ff",
    "syntaxFunction": "#6cb6ff",
    "markdownBlockQuote": "#ffbf68",
    "markdownEmph": "#ffbf68",
    "syntaxNumber": "#ffbf68",
}


def _theme_defaults_available(saved: object, overrides: object) -> bool:
    """Respect explicit selections, including a locked light or dark mode.

    Parameters: saved - parsed cli.json; overrides - parsed child CLI overrides.
    Returns: whether both settings allow an ACC theme default.
    """
    print("saved=<redacted config> overrides=<redacted config>", file=sys.stderr)
    result = all(isinstance(item, dict) and "theme" not in item for item in (saved, overrides))
    print(result, file=sys.stderr)
    return result


def apply_console_theme(env: dict[str, str]) -> None:
    """Select a transparent background for this standalone OpenCode child.

    Parameters: env - mutable child environment after session restoration.
    Returns: None. Unreadable settings leave the native launch unchanged.
    """
    print("env=<redacted environment>", file=sys.stderr)
    if not background_logo_enabled(env):
        print(None, file=sys.stderr)
        return
    home = Path(env.get("HOME") or Path.home())
    config = Path(env.get("XDG_CONFIG_HOME") or home / ".config") / "opencode"
    directory = Path(env.get("OPENCODE_CONFIG_DIR") or config)
    theme = directory / "themes" / f"{_THEME_NAME}.json"
    try:
        settings = directory / "cli.json"
        saved = json.loads(settings.read_text(encoding="utf-8")) if settings.exists() else {}
        overrides = json.loads(env.get("OPENCODE_CLI_CONFIG_CONTENT") or "{}")
        if _theme_defaults_available(saved, overrides):
            theme.parent.mkdir(parents=True, exist_ok=True)
            try:
                with theme.open("x", encoding="utf-8") as handle:
                    json.dump({"theme": _COLORS}, handle, indent=2)
            except FileExistsError:
                if json.loads(theme.read_text(encoding="utf-8")) != {"theme": _COLORS}:
                    print(None, file=sys.stderr)
                    return
            overrides["theme"] = {"name": _THEME_NAME}
            env["OPENCODE_CLI_CONFIG_CONTENT"] = json.dumps(overrides)
    except (OSError, ValueError):
        # A read-only home or non-JSON native config must never block launch.
        pass
    print(None, file=sys.stderr)
