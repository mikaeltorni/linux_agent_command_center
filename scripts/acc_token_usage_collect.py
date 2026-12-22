"""scripts/acc_token_usage.py — collect slice.
"""
from __future__ import annotations
import sys

import os
from datetime import datetime, timezone
from pathlib import Path

import vibe_admin_usage




def collect_usage(
    home: Path | None = None,
    *,
    state_dir: Path | None = None,
) -> UsageSnapshot:
    """Walk native histories and publish retained workspace and harness totals.

    Thin wrapper delegating to _collect_usage_impl.
    Parameters: home, state_dir.
    Returns: the _collect_usage_impl result.
    """
    print(f"home={home}, state_dir={state_dir}", file=sys.stderr)
    _result = _collect_usage_impl(home, state_dir=state_dir)
    # The snapshot holds every retained increment; its full repr is tens of megabytes per refresh.
    print(f"increments={len(_result.increments)} daily={len(_result.daily)} "
          f"by_project={len(_result.by_project)}", file=sys.stderr)
    return _result

def _collect_usage_impl(
    home: Path | None = None,
    *,
    state_dir: Path | None = None,
) -> UsageSnapshot:
    """Walk native histories and publish retained workspace and harness totals.

    Parameters: home - optional isolated CLI history root; state_dir - tracker
        directory for retained and published usage.
    Returns: current token deltas and retained daily/project totals.
    """
    print(f"home={home} state_dir={state_dir}")
    root = resolve_usage_home(home)
    base = tracker_state_dir(state_dir)
    state_path = base / SOURCE_STATE_FILENAME
    ids_path = base / SOURCE_IDS_FILENAME
    sources = _read_source_state(state_path)
    identifiers = {
        key: value
        for key, value in _read_json_object(ids_path).items()
        if isinstance(key, str) and isinstance(value, str)
    }
    by_source: dict[str, tuple[TokenIncrement, ...]] = {}
    seen: set[Path] = set()

    def remember(path: Path, increments: tuple[TokenIncrement, ...], account: str) -> None:
        """Record a distinct token source and its latest project increments."""
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        if resolved in seen:
            return
        seen.add(resolved)
        identifier = str(resolved)
        identifiers.setdefault(identifier, account)
        if increments:
            by_source[identifier] = increments
            sources[identifier] = _increments_to_projects(increments)

    for cli_root in sorted(root.glob(".codex*")):
        harness = harness_kind_for_root(cli_root.name)
        if not harness:
            continue
        sessions = cli_root / "sessions"
        if not sessions.is_dir():
            continue
        for path in sessions.rglob("*.jsonl"):
            remember(
                path,
                _cached_file(path, lambda current=path, kind=harness: _codex_increments(current, kind)),
                cli_root.name,
            )

    for cli_root in sorted(root.glob(".claude*")):
        harness = harness_kind_for_root(cli_root.name) or "claude"
        projects = cli_root / "projects"
        if not projects.is_dir():
            continue
        for path in projects.rglob("*.jsonl"):
            remember(
                path,
                _cached_file(path, lambda current=path, kind=harness: _claude_increments(current, kind)),
                cli_root.name,
            )

    opencode_db = root / ".local" / "share" / "opencode" / "opencode.db"
    remember(opencode_db, _cached_file(opencode_db, lambda: _opencode_increments(opencode_db)), "opencode")

    gemini_files: set[Path] = set()
    for folder in ("tmp", "chats", "sessions"):
        gemini_root = root / ".gemini" / folder
        if gemini_root.is_dir():
            gemini_files.update(gemini_root.rglob("*.json"))
    for path in sorted(gemini_files):
        remember(path, _cached_file(path, lambda current=path: _gemini_increments(current)), "gemini")

    grok_log = root / ".grok" / "logs" / "unified.jsonl"
    remember(grok_log, _cached_file(grok_log, lambda: _grok_increments(grok_log)), ".grok")

    for path in (root / ".cline/data/sessions").rglob("*.messages.json"):
        remember(path, _cached_file(path, lambda current=path: _cline_increments(current)), ".cline")

    stale_streams = str((base / "antigravity").resolve()) + os.sep
    for stale in [key for key in sources if key.startswith(stale_streams) and key.endswith(".jsonl")]:
        sources.pop(stale, None)
        identifiers.pop(stale, None)
    for path in sorted((root / ".gemini" / "antigravity-cli" / "conversations").glob("*.db")):
        remember(path, _cached_file(path, lambda current=path: _antigravity_increments(current)), "antigravity")

    # Live Vibe rate rows come from the local session journals only; they feed
    # the increment stream (rates) but not the retained daily sources, which
    # the admin scrape owns workspace-wide.
    vibe_sessions = root / ".vibe" / "logs" / "session"
    if vibe_sessions.is_dir():
        for journal_dir in sorted(path for path in vibe_sessions.rglob("journal") if path.is_dir()):
            session_dir = journal_dir.parent
            vibe_rows = _vibe_session_increments(session_dir)
            if vibe_rows:
                by_source[str(session_dir)] = vibe_rows

    vibe_state, vibe_increments = _vibe_admin_increments(base)
    if vibe_increments:
        identifier = vibe_increments[0].source
        sources[identifier] = _increments_to_projects(vibe_increments)
        identifiers.setdefault(identifier, "vibe-admin")
    else:
        for stale in [key for key in sources if key.startswith(vibe_admin_usage.VIBE_SOURCE_PREFIX)]:
            sources.pop(stale, None)
            identifiers.pop(stale, None)

    unique_maps = _unique_project_maps(sources, identifiers)
    transcripts = _daily_from_projects(_merge_project_maps(maps for kind, maps in unique_maps if kind == "claude"))
    proxied = _proxy_claude_daily(root / ".pxpipe" / "events.jsonl", base / PROXY_STATE_FILENAME)
    residual = _proxy_residual(proxied, transcripts)
    if residual:
        unique_maps.append(("claude", {"": residual}))
    by_project = _merge_project_maps(projects for _, projects in unique_maps)
    daily = _daily_from_projects(by_project)
    daily_by_harness: dict[str, dict[str, int]] = {}
    for kind, projects in unique_maps:
        if not kind:
            continue
        counts = daily_by_harness.setdefault(kind, {})
        for day, count in _daily_from_projects(projects).items():
            counts[day] = counts.get(day, 0) + count
    increments = _unique_codex_copies(by_source)
    _write_json_object(state_path, sources)
    _write_json_object(ids_path, identifiers)
    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "token_metric": "processed",
        "daily": daily,
        "daily_by_harness": daily_by_harness,
        "by_project": by_project,
        "vibe_admin": {
            "enabled": vibe_admin_usage.scraping_enabled(),
            "login_required": vibe_admin_usage.needs_login(vibe_state),
            "fetched_day": vibe_state.get("fetched_day"),
            "error": vibe_state.get("error"),
        },
    }
    _write_json_object(base / DAILY_PAYLOAD_FILENAME, payload)
    logger.debug(
        "Published daily token usage days=%s projects=%s sources=%s increments=%s path=%s",
        len(daily),
        len(by_project),
        len(sources),
        len(increments),
        base / DAILY_PAYLOAD_FILENAME,
    )
    result = UsageSnapshot(increments=increments, daily=daily, by_project=by_project)
    print(f"increments={len(increments)} daily={daily} by_project={by_project}")
    return result


def scan_token_increments(home: Path | None = None, *, state_dir: Path | None = None) -> list[TokenIncrement]:
    """Walk CLI histories under ``home`` into timestamped token increments.

    Args:
        home: Directory containing ``.codex``, ``.claude``, and related trees.
        state_dir: ACC tracker state directory used to retain daily totals.

    Returns:
        Increments with harness ids already applied. Empty when nothing
        reported a counter.
    """
    return collect_usage(home, state_dir=state_dir).increments
