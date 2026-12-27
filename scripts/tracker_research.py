#!/usr/bin/env python3
"""
tracker_research.py — Supergoal repository-context research helpers.

Self-contained network/parse helpers (standard library only) used to gather a
repository's "supergoal" context for prompt injection: GitHub slug normalization,
local git remote resolution, GitHub API/README fetches, README goal-line
extraction, and a DuckDuckGo fallback search.
"""

import html as html_module
import sys
import json
import re
from pathlib import Path
from urllib import error, parse, request

DEFAULT_GITHUB_REPOSITORY = "mikaeltorni/linux_agent_command_center"


class RequestWithHeaders(request.Request):
    def __init__(self, url: str, headers: dict[str, str]) -> None:
        """Initialize a request and merge the supplied headers."""
        super().__init__(url)
        self.headers.update(headers)


def normalize_github_slug(value: str | None) -> str | None:
    """Normalize a GitHub repository reference to owner/name form."""
    if not value:
        return None
    candidate = value.strip()
    if not candidate:
        return None
    match = re.search(r"[\w.-]+/(?P<repo>[\w.-]+)/?", candidate)
    if match:
        candidate = match.group("repo")
    elif "://" in candidate and "/" in candidate:
        parts = parse.urlsplit(candidate).path.split("/")
        parts = [part for part in parts if part]
        candidate = "/".join(parts[:2])
    return candidate.replace(".git", "").strip("/") or None


def _looks_like_repo_arg(value: str) -> bool:
    """Return whether a value resembles a repository argument.
    Parameters: value - possible supergoal operand.
    Returns: whether the token resembles a repository slug.
    """
    print("value=<private operand>", file=sys.stderr)
    if not value.strip() or value.startswith("-"):
        print(False, file=sys.stderr)
        return False
    candidate = value.strip()
    result = "/" in candidate and all(not char.isspace() for char in candidate)
    print(result, file=sys.stderr)
    return result


def _read_git_config_value(key: str) -> str | None:
    """Read one value from the local Git configuration."""
    config = Path.cwd() / ".git" / "config"
    try:
        raw = config.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    for line in raw.splitlines():
        if line.strip().lower().startswith(f"{key}.url"):
            return line.split("=", 1)[1].strip()
    return None


def resolve_repo_slug(repo_arg: str | None = None) -> str | None:
    """Resolve the repository slug used for supergoal research."""
    normalized = normalize_github_slug(repo_arg)
    if normalized:
        return normalized
    remote_url = _read_git_config_value("remote.origin.url")
    return normalize_github_slug(remote_url)


def _http_json(url: str, timeout: float = 8.0) -> dict | None:
    """Fetch and decode a JSON document over HTTP."""
    try:
        headers = {"User-Agent": "agent-command-center"}
        with request.urlopen(RequestWithHeaders(url, headers), timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
            return payload if isinstance(payload, dict) else None
    except (error.URLError, TimeoutError, json.JSONDecodeError):
        return None


def _readme_for_repo(repo: str) -> str | None:
    """Fetch the preferred README text for a GitHub repository."""
    try:
        headers = {
            "Accept": "application/vnd.github.raw+text",
            "User-Agent": "agent-command-center",
        }
        with request.urlopen(RequestWithHeaders(
            f"https://raw.githubusercontent.com/{parse.quote(repo, safe='')}/README.md",
            headers,
        ), timeout=8.0) as response:
            return response.read().decode("utf-8", "replace")[:6000]
    except (error.URLError, TimeoutError):
        return None


def _supergoal_lines_from_readme(readme: str | None) -> list[str]:
    """Extract likely project-goal lines from README text."""
    if not readme:
        return []
    matches: list[str] = []
    for line in readme.splitlines():
        stripped = " ".join(line.strip().split())
        if len(stripped) > 220:
            continue
        lower = stripped.lower()
        if any(term in lower for term in ("supergoal", "super goal", "purpose", "mission")):
            matches.append(stripped)
    return matches[:6] or readme.splitlines()[:3]


def _duckduckgo_supergoal_results(repo: str, timeout: float = 8.0) -> list[str]:
    """Search DuckDuckGo for repository goal context."""
    queries = (
        f"{repo} supergoal",
        f"what is the {repo} repository goal",
        f"{repo} purpose README",
    )
    results: list[str] = []
    for query in queries:
        encoded_query = parse.quote(query)
        url = f"https://lite.duckduckgo.com/lite/?q={encoded_query}"
        try:
            with request.urlopen(RequestWithHeaders(url, {"User-Agent": "agent-command-center"}), timeout=timeout) as response:
                html = response.read().decode("utf-8", "replace")
        except (error.URLError, TimeoutError):
            continue
        plain = re.sub(r"<(script|style).*?</\1>", "\n", html, flags=re.S | re.I)
        plain = re.sub(r"<[^>]+>", "\n", plain)
        plain = html_module.unescape(parse.unquote(html_module.unescape(plain))).replace("\xa0", " ")
        for line in plain.splitlines():
            stripped = " ".join(line.strip().split())
            if len(stripped) < 24 or len(stripped) > 180:
                continue
            results.append(f"Search result: {stripped}")
        if results:
            break
    return results[:5]


def fetch_supergoal_research(repo_arg: str | None = "") -> str:
    """Collect repository goal context from primary and search sources."""
    repo = normalize_github_slug(repo_arg) or resolve_repo_slug() or DEFAULT_GITHUB_REPOSITORY
    if not repo:
        return ""

    lines: list[str] = [f"Repository target: `{repo}`"]
    metadata = _http_json(f"https://api.github.com/repos/{parse.quote(repo, safe='')}")
    readme = None
    if metadata:
        description = metadata.get("description") or ""
        homepage = metadata.get("homepage") or metadata.get("html_url") or ""
        if description:
            lines.append(f"GitHub description: {description}")
        if homepage:
            lines.append(f"Repository URL: {homepage}")
        readme = _readme_for_repo(repo)
    lines.extend(_supergoal_lines_from_readme(readme))
    if not any(line.startswith("GitHub ") or line.startswith("Repository") for line in lines[1:]):
        lines.extend(_duckduckgo_supergoal_results(repo))
    return "\n".join(lines)
