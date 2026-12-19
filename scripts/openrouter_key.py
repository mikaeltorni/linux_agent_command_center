"""Dynamic OpenRouter API key lookup for optional window naming and categorization.

Checks the environment and project ``.env`` files fresh on every attempt so
adding or removing ``OPENROUTER_API_KEY`` takes effect immediately without
restarting ACC or spawning the title helper when no key is configured.
Key values are never printed or logged.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

TITLE_PENDING_SUMMARY = "Task"


@dataclass(frozen=True)
class OpenRouterKeySource:
    """Safe metadata describing whether an OpenRouter API key is available."""

    configured: bool
    env_file: Path | None = None


def _read_env_file_has_key(path: Path, key_name: str = "OPENROUTER_API_KEY") -> bool:
    """Check whether an env file defines a non-empty value for ``key_name``.

    Parameters: path - candidate env file path; key_name - environment variable name to check.
    Returns: True when the file contains a non-empty assignment for key_name, otherwise False.
    """
    print(f"path={path} key_name={key_name}", file=sys.stderr)
    found = False
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        print(found, file=sys.stderr)
        return found
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        cleaned_name = name.strip()
        if cleaned_name.startswith("export "):
            cleaned_name = cleaned_name[len("export ") :].strip()
        if cleaned_name == key_name:
            found = bool(value.strip().strip('"').strip("'"))
    print(found, file=sys.stderr)
    return found


def default_openrouter_env_files(
    environ: Mapping[str, str] | None = None,
) -> tuple[Path, ...]:
    """Return ordered candidate env files checked for ``OPENROUTER_API_KEY``.

    Parameters: environ - optional environment mapping; defaults to os.environ.
    Returns: deduplicated tuple of candidate env file paths.
    """
    print(
        f"environ={'<provided>' if environ is not None else None}",
        file=sys.stderr,
    )
    env = os.environ if environ is None else environ
    explicit = str(env.get("OPENROUTER_ENV_FILE") or "").strip()
    if explicit:
        result = (Path(explicit).expanduser(),)
        print(result, file=sys.stderr)
        return result

    candidates: list[Path] = []
    acc_env = str(env.get("ACC_OPENROUTER_ENV_FILE") or "").strip()
    if acc_env:
        candidates.append(Path(acc_env).expanduser())

    repo_env = Path(__file__).resolve().parent.parent / ".env"
    candidates.append(repo_env)
    candidates.append(Path.home() / "projects" / "linux_agent_command_center" / ".env")

    xdg_config = str(env.get("XDG_CONFIG_HOME") or "").strip()
    config_root = Path(xdg_config).expanduser() if xdg_config else Path.home() / ".config"
    candidates.append(config_root / "linux-kitty-terminal-description" / "openrouter.env")

    unique: list[Path] = []
    seen: set[Path] = set()
    for path in candidates:
        if path not in seen:
            seen.add(path)
            unique.append(path)
    result = tuple(unique)
    print(result, file=sys.stderr)
    return result


def resolve_openrouter_key_source(
    environ: Mapping[str, str] | None = None,
) -> OpenRouterKeySource:
    """Inspect environment and ``.env`` files fresh to see if OpenRouter is configured.

    Parameters: environ - optional environment mapping; defaults to os.environ.
    Returns: OpenRouterKeySource with configured flag and matched env_file (if file-backed).
    """
    print(
        f"environ={'<provided>' if environ is not None else None}",
        file=sys.stderr,
    )
    env = os.environ if environ is None else environ
    if str(env.get("OPENROUTER_API_KEY") or "").strip():
        result = OpenRouterKeySource(configured=True, env_file=None)
        print(result, file=sys.stderr)
        return result
    for path in default_openrouter_env_files(env):
        if _read_env_file_has_key(path):
            result = OpenRouterKeySource(configured=True, env_file=path)
            print(result, file=sys.stderr)
            return result
    result = OpenRouterKeySource(configured=False, env_file=None)
    print(result, file=sys.stderr)
    return result


def has_openrouter_api_key(environ: Mapping[str, str] | None = None) -> bool:
    """Return whether an OpenRouter API key is currently configured.

    Parameters: environ - optional environment mapping; defaults to os.environ.
    Returns: True when OPENROUTER_API_KEY is available in env or a readable .env file.
    """
    print(
        f"environ={'<provided>' if environ is not None else None}",
        file=sys.stderr,
    )
    result = resolve_openrouter_key_source(environ).configured
    print(result, file=sys.stderr)
    return result


def openrouter_subprocess_env(
    base_env: Mapping[str, str] | None = None,
) -> tuple[bool, dict[str, str]]:
    """Build a child-process environment pointing ``kitty-terminal-description`` at the active key file.

    Parameters: base_env - optional base environment mapping; defaults to os.environ.
    Returns: tuple of (configured, child_env) without exposing or logging key values.
    """
    print(
        f"base_env={'<provided>' if base_env is not None else None}",
        file=sys.stderr,
    )
    env = dict(os.environ if base_env is None else base_env)
    source = resolve_openrouter_key_source(env)
    if source.configured and source.env_file is not None:
        env["OPENROUTER_ENV_FILE"] = str(source.env_file)
    result = (source.configured, env)
    print(
        f"configured={source.configured} env_file={source.env_file}",
        file=sys.stderr,
    )
    return result


def fallback_session_label(
    kind: str = "",
    environ: Mapping[str, str] | None = None,
) -> str:
    """Return the fallback session/window label based on whether OpenRouter is configured.

    When OpenRouter is configured, preserves the neutral ``Task`` placeholder while
    AI summarization is pending or temporarily unavailable. When OpenRouter is not
    configured, names the session with the agent kind (for example ``(codex)``).

    Parameters: kind - runtime agent kind; environ - optional environment mapping.
    Returns: fallback label string.
    """
    print(
        f"kind={kind} environ={'<provided>' if environ is not None else None}",
        file=sys.stderr,
    )
    if has_openrouter_api_key(environ):
        result = TITLE_PENDING_SUMMARY
    else:
        cleaned = str(kind or "").strip()
        result = f"({cleaned})" if cleaned else TITLE_PENDING_SUMMARY
    print(result, file=sys.stderr)
    return result
