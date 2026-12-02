"""ACC-owned GitHub star/fork activity tracking (the source of truth).

ACC polls the stargazers of every registered project's origin and records
starred, unstarred and forked events -- including the username of who removed
a star -- into ``$CODEX_AGENT_TRACKER_STATE_DIR/github_activity.json``.
phrase_automation and ACC's own activity snapshot both read this document, so
ACC stays the single source and consumers stay dependent on it.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from acc_daily_runtime import github_slug, write_activity_json

GITHUB_ACTIVITY_FILENAME = "github_activity.json"
GITHUB_ACTIVITY_SNAPSHOTS_FILENAME = "github_activity_snapshots.json"
POLL_SECONDS = 60.0
COMMAND_TIMEOUT_SECONDS = 20.0
ENTRY_LIMIT = 500
ACTIVITY_KINDS = ("starred", "unstarred", "forked")
REQUIRED_ENTRY_FIELDS = ("kind", "repository", "username", "occurred_at", "detected_at")


def actor_map(pages, actor_field, time_field):
    """Extract username to timestamp pairs from slurped GitHub API pages.

    Parameters: pages - decoded ``--slurp`` response; actor_field - key holding the actor object; time_field - key holding the event timestamp.
    Returns: username to ISO timestamp mapping.
    """
    print(f"pages={pages} actor_field={actor_field} time_field={time_field}")
    actors = {}
    if not isinstance(pages, list):
        print(actors)
        return actors
    for page in pages:
        if not isinstance(page, list):
            continue
        for value in page:
            if not isinstance(value, dict):
                continue
            actor = value.get(actor_field)
            username = actor.get("login") if isinstance(actor, dict) else None
            timestamp = value.get(time_field)
            if isinstance(username, str) and username and isinstance(timestamp, str) and timestamp:
                actors[username] = timestamp
    print(actors)
    return actors


def fetch_actor_snapshot(repo, runner=subprocess.run, timeout=COMMAND_TIMEOUT_SECONDS):
    """Fetch current star and fork actors for one local checkout's origin.

    Parameters: repo - checkout path; runner - subprocess runner; timeout - per-command seconds.
    Returns: ``{"slug": ..., "stars": {...}, "forks": {...}}`` or None on any failure.
    """
    print(f"repo={repo} runner={runner} timeout={timeout}")
    result = None
    try:
        path = Path(repo).expanduser().resolve(strict=False) if repo else None
    except (OSError, RuntimeError, TypeError, ValueError):
        path = None
    if path is None or not path.is_dir() or not (path / ".git").exists():
        print(result)
        return result
    slug = github_slug(path, runner)
    if not slug:
        print(result)
        return result
    try:
        stars_response = runner(
            ["gh", "api", "--paginate", "--slurp", "-H", "Accept: application/vnd.github.star+json", f"repos/{slug}/stargazers"],
            cwd=str(path), text=True, capture_output=True, check=False, timeout=timeout,
        )
        forks_response = runner(
            ["gh", "api", "--paginate", "--slurp", f"repos/{slug}/forks"],
            cwd=str(path), text=True, capture_output=True, check=False, timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        print(result)
        return result
    if stars_response.returncode != 0 or forks_response.returncode != 0:
        print(result)
        return result
    try:
        stars = actor_map(json.loads(stars_response.stdout or "[]"), "user", "starred_at")
        forks = actor_map(json.loads(forks_response.stdout or "[]"), "owner", "created_at")
    except (json.JSONDecodeError, TypeError, ValueError):
        print(result)
        return result
    result = {"slug": slug, "stars": stars, "forks": forks}
    print(result)
    return result


def valid_entry(item):
    """Accept one decoded activity record when every required field is present.

    Parameters: item - decoded JSON value.
    Returns: the entry dict when valid, else None.
    """
    print(f"item={item}")
    result = None
    if (isinstance(item, dict) and item.get("kind") in ACTIVITY_KINDS
            and all(isinstance(item.get(name), str) and item[name] for name in REQUIRED_ENTRY_FIELDS)):
        result = {name: item[name] for name in REQUIRED_ENTRY_FIELDS}
    print(result)
    return result


def entry_key(entry):
    """Return the dedupe key for one activity entry.

    Parameters: entry - validated activity record.
    Returns: (kind, repository, username, occurred_at) tuple, case-folded.
    """
    print(f"entry={entry}")
    result = (entry["kind"], entry["repository"].casefold(), entry["username"].casefold(), entry["occurred_at"])
    print(result)
    return result


def read_activity_document(path):
    """Read and validate the published activity document.

    Parameters: path - ``github_activity.json`` path.
    Returns: list of validated activity entries, oldest first.
    """
    print(f"path={path}")
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        document = {}
    raw = document.get("entries") if isinstance(document, dict) else None
    result = [entry for value in (raw if isinstance(raw, list) else []) for entry in (valid_entry(value),) if entry is not None]
    print(result)
    return result


def merge_activity_entries(*sources):
    """Union several raw or validated activity sources, deduped by entry key.

    ACC's own poller only sees removals that happen after its first baseline,
    so the legacy notes log is merged in: a star removed before ACC started
    polling stays visible as a -REDSTAR instead of disappearing.

    Parameters: *sources - decoded entry lists (raw dicts or valid entries).
    Returns: validated entries in first-seen order.
    """
    print(f"sources={sources}")
    seen = set()
    result = []
    for source in sources:
        for item in source if isinstance(source, (list, tuple)) else []:
            entry = valid_entry(item) if isinstance(item, dict) else None
            if entry is None:
                continue
            key = entry_key(entry)
            if key in seen:
                continue
            seen.add(key)
            result.append(entry)
    print(result)
    return result


def load_notes_activity(registry_path, notes_config_path):
    """Read the legacy notes document's raw github_activity list.

    Parameters: registry_path - ACC project metadata; notes_config_path - optional notes Git configuration.
    Returns: raw ``github_activity`` list from the resolved notes file, or an empty list.
    """
    print(f"registry_path={registry_path} notes_config_path={notes_config_path}")
    try:
        registry = json.loads(Path(registry_path).read_text(encoding="utf-8"))
        registry = registry if isinstance(registry, dict) else {}
    except (OSError, ValueError):
        registry = {}
    config = {}
    try:
        for line in Path(notes_config_path).read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                config[key.strip()] = value.strip()
    except OSError:
        pass
    notes_repo = Path(config["repo_dir"]).expanduser().resolve(strict=False) if config.get("mode") == "git" and config.get("repo_dir") and config.get("repo_slug") else None
    if notes_repo is not None and not (notes_repo / ".git").is_dir():
        notes_repo = None
    source = os.environ.get("PHRASE_AUTOMATION_NOTES_FILE") or registry.get("notes_source") or (notes_repo / "notes.json" if notes_repo else None)
    try:
        notes = json.loads(Path(source).read_text(encoding="utf-8")) if source else {}
        notes = notes if isinstance(notes, dict) else {}
    except (OSError, ValueError):
        notes = {}
    result = notes.get("github_activity", []) if isinstance(notes.get("github_activity"), list) else []
    print(result)
    return result


def read_snapshots(state_dir):
    """Read persisted actor baselines keyed by normalized repository slug.

    Parameters: state_dir - ACC state directory.
    Returns: slug to ``{"slug", "stars", "forks"}`` mapping.
    """
    print(f"state_dir={state_dir}")
    try:
        document = json.loads((Path(state_dir) / GITHUB_ACTIVITY_SNAPSHOTS_FILENAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        document = {}
    result = {}
    if isinstance(document, dict):
        for key, value in document.items():
            if not isinstance(key, str) or not isinstance(value, dict):
                continue
            stars = value.get("stars")
            forks = value.get("forks")
            slug = value.get("slug")
            if isinstance(slug, str) and slug and isinstance(stars, dict) and isinstance(forks, dict):
                result[key.casefold()] = {"slug": slug, "stars": dict(stars), "forks": dict(forks)}
    print(result)
    return result


def detect_events(previous, current, detected_at, first_sight):
    """Compute star/fork events between two actor snapshots of one repository.

    Parameters: previous - prior snapshot or None; current - current snapshot; detected_at - ISO detection instant; first_sight - True when no baseline exists.
    Returns: list of validated activity entries.
    """
    print(f"previous={previous} current={current} detected_at={detected_at} first_sight={first_sight}")
    events = []
    if first_sight or previous is None:
        # Baseline: record every current star without notifications-worthy gains.
        for username in sorted(current["stars"]):
            entry = valid_entry({
                "kind": "starred", "repository": current["slug"], "username": username,
                "occurred_at": current["stars"][username], "detected_at": detected_at,
            })
            if entry is not None:
                events.append(entry)
        print(events)
        return events
    previous_stars = previous.get("stars", {})
    previous_forks = previous.get("forks", {})
    for username in sorted(set(current["stars"]) - set(previous_stars)):
        entry = valid_entry({
            "kind": "starred", "repository": current["slug"], "username": username,
            "occurred_at": current["stars"][username], "detected_at": detected_at,
        })
        if entry is not None:
            events.append(entry)
    for username in sorted(set(previous_stars) - set(current["stars"])):
        # GitHub reports when a star was added, but a missing star has no
        # removal timestamp; use the detection instant.
        entry = valid_entry({
            "kind": "unstarred", "repository": current["slug"], "username": username,
            "occurred_at": detected_at, "detected_at": detected_at,
        })
        if entry is not None:
            events.append(entry)
    for username in sorted(set(current["forks"]) - set(previous_forks)):
        entry = valid_entry({
            "kind": "forked", "repository": current["slug"], "username": username,
            "occurred_at": current["forks"][username], "detected_at": detected_at,
        })
        if entry is not None:
            events.append(entry)
    print(events)
    return events


def registry_project_paths(registry_path):
    """Resolve visible registered project checkout paths for polling.

    Parameters: registry_path - ACC ``projects.json`` path.
    Returns: ordered unique existing directory paths.
    """
    print(f"registry_path={registry_path}")
    try:
        registry = json.loads(Path(registry_path).read_text(encoding="utf-8"))
        registry = registry if isinstance(registry, dict) else {}
    except (OSError, ValueError):
        registry = {}
    projects = registry.get("projects", [])
    projects = list(projects) if isinstance(projects, list) else []
    result = []
    for row in projects:
        if not isinstance(row, dict) or row.get("hidden"):
            continue
        path_value = row.get("path")
        if not isinstance(path_value, str) or not path_value.strip():
            continue
        try:
            path = Path(os.path.abspath(os.path.expanduser(path_value))).resolve(strict=False)
        except (OSError, RuntimeError, ValueError):
            continue
        if path.is_dir() and (path / ".git").exists() and path not in result:
            result.append(path)
    print(result)
    return result


def poll_once(project_paths, state_dir, runner=subprocess.run, now=None, legacy_entries=()):
    """Poll every project origin once and append detected events to the state file.

    Parameters: project_paths - checkout paths to poll; state_dir - ACC state directory; runner - subprocess runner; now - optional aware datetime for tests; legacy_entries - raw legacy notes entries to keep merged into the source.
    Returns: list of newly recorded activity entries.
    """
    print(f"project_paths={project_paths} state_dir={state_dir} runner={runner} now={now} legacy_entries={legacy_entries}")
    state = Path(state_dir)
    detected_at = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    snapshots = read_snapshots(state)
    entries = merge_activity_entries(read_activity_document(state / GITHUB_ACTIVITY_FILENAME), legacy_entries)
    seen = {entry_key(entry) for entry in entries}
    fresh = []
    for repo in project_paths if isinstance(project_paths, (list, tuple)) else []:
        current = fetch_actor_snapshot(repo, runner=runner)
        if current is None:
            continue
        key = current["slug"].casefold()
        previous = snapshots.get(key)
        events = detect_events(previous, current, detected_at, previous is None)
        snapshots[key] = current
        for entry in events:
            if entry_key(entry) not in seen:
                seen.add(entry_key(entry))
                entries.append(entry)
                fresh.append(entry)
    if len(entries) > ENTRY_LIMIT:
        entries = entries[-ENTRY_LIMIT:]
    write_activity_json(state / GITHUB_ACTIVITY_FILENAME, {
        "updated_at": detected_at,
        "entries": entries,
    })
    write_activity_json(state / GITHUB_ACTIVITY_SNAPSHOTS_FILENAME, snapshots)
    print(fresh)
    return fresh


@contextmanager
def background_github_activity_monitor(registry_path=None, state_dir=None, poll_seconds=POLL_SECONDS):
    """Run the ACC GitHub activity poller independently of the tracker monitor.

    Parameters: registry_path - optional projects registry; state_dir - optional ACC state directory; poll_seconds - interval between polls.
    Returns: context yielding the daemon worker until monitor shutdown.
    """
    print(f"registry_path={registry_path} state_dir={state_dir} poll_seconds={poll_seconds}")
    home = Path.home()
    config_root = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
    state = Path(state_dir or os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR", home / ".local/state/codex-agent-tracker"))
    registry = Path(registry_path or os.environ.get("ACC_PROJECTS_FILE", config_root / "agent-command-center/projects.json"))
    notes_config = Path(os.environ.get("PHRASE_AUTOMATION_NOTES_GIT_CONFIG", config_root / "phrase-automation/notes-git.conf"))
    interval = max(float(poll_seconds), 1.0)
    stop = threading.Event()
    def run():
        """Poll registered origins at a bounded interval until shutdown.

        Parameters: none.
        Returns: None when shutdown is requested.
        """
        print("parameters=none")
        while not stop.is_set():
            try:
                poll_once(registry_project_paths(registry), state, legacy_entries=load_notes_activity(registry, notes_config))
            except (OSError, ValueError, TypeError) as error:
                print(f"github activity poll unavailable: {error}")
            stop.wait(interval)
        print(None)
    worker = threading.Thread(target=run, name="acc-github-activity", daemon=True)
    worker.start()
    try:
        print(worker)
        yield worker
    finally:
        stop.set()
        worker.join(timeout=0.2)
    print(None)
