"""Collect ACC's shared, read-only daily workspace activity snapshot."""
from __future__ import annotations
import sys

import json
import os
import subprocess
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from acc_native import native_path
from acc_daily_runtime import (
    _token_day_counts,
    daily_runtime_cells,
    github_slug,
    write_activity_json,
)
from acc_github_activity import GITHUB_ACTIVITY_FILENAME, merge_activity_entries, read_activity_document


ACTIVITY_FILENAME = "daily_activity.json"


def commit_day_counts(repo, runner=subprocess.run, days=84):
    """Read one checkout's daily activity through the shared local commit reader.
    Parameters: repo - checkout path; runner - subprocess runner; days - history window.
    Returns: date-to-count mapping for commits attributed to the local identity.
    """
    print(f"repo={repo} runner={runner} days={days}")
    from linux_codex_token_counter import commit_activity

    result = {}
    try:
        path = Path(repo).expanduser().resolve(strict=False) if repo else None
    except (OSError, RuntimeError, TypeError, ValueError):
        path = None
    if path is not None:
        result, _, _ = commit_activity([path], time.time(), max(int(days), 1) * 86400, runner)
    print(result)
    return result


def local_commit_roots(home, registered, excluded):
    """Add local checkouts without registering new projects or polling their remotes.
    Parameters: home - history home; registered - visible project roots; excluded - hidden and sync roots.
    Returns: distinct checkout paths for both local commit displays.
    """
    print(f"home={home} registered={registered} excluded={excluded}")
    roots = set(registered)
    for marker in (home / "projects").glob("*/.git"):
        if marker.parent.name.startswith("."):
            continue
        try:
            path = marker.parent.resolve()
        except (OSError, RuntimeError):
            continue
        if path not in excluded:
            roots.add(path)
    result = sorted(roots)
    print(result)
    return result


def star_user_day_nets(entries, repositories):
    """Net star changes per local day and GitHub username for selected repositories.

    Parameters: entries - decoded activity records; repositories - normalized GitHub slugs.
    Returns: day to case-folded-username to net change mapping (+1 starred, -1 unstarred).
    """
    print("entries=<activity> repositories=<projects>")
    nets = {}
    for item in entries if isinstance(entries, list) else []:
        required = ("kind", "repository", "username", "occurred_at", "detected_at")
        if not isinstance(item, dict) or not all(isinstance(item.get(name), str) and item[name] for name in required) or item["repository"].casefold() not in repositories:
            continue
        kind = item.get("kind")
        if kind not in ("starred", "unstarred"):
            continue
        try:
            instant = datetime.fromisoformat(str(item.get("occurred_at") or "").replace("Z", "+00:00"))
            if instant.tzinfo is None:
                instant = instant.replace(tzinfo=timezone.utc)
            day = instant.astimezone().date().isoformat()
            user = item["username"].casefold()
            day_nets = nets.setdefault(day, {})
            day_nets[user] = day_nets.get(user, 0) + (1 if kind == "starred" else -1)
        except ValueError:
            continue
    print("result=<star changes>")
    return nets


def star_day_counts(entries, repositories):
    """Count days with net star gains, one per user who still holds the star.

    A user who starred and unstarred on the same day cancels out; a different
    remover keeps the day's minus star visible separately.

    Parameters: entries - decoded activity records; repositories - normalized GitHub slugs.
    Returns: star gainer count by local calendar date.
    """
    print("entries=<activity> repositories=<projects>")
    result = {}
    for day, day_nets in star_user_day_nets(entries, repositories).items():
        gains = sum(1 for net in day_nets.values() if net > 0)
        if gains:
            result[day] = gains
    print(result)
    return result


def minus_star_day_counts(entries, repositories):
    """Count REDSTAR removals per local day, one per user whose star is gone.

    Parameters: entries - decoded activity records; repositories - normalized GitHub slugs.
    Returns: removal count by local calendar date.
    """
    print("entries=<activity> repositories=<projects>")
    result = {}
    for day, day_nets in star_user_day_nets(entries, repositories).items():
        removals = sum(1 for net in day_nets.values() if net < 0)
        if removals:
            result[day] = removals
    print(result)
    return result


def star_actor_days(entries, repositories):
    """Name the users who added and removed stars per local day.

    Parameters: entries - decoded activity records; repositories - normalized GitHub slugs.
    Returns: day to {"added": usernames, "removed": usernames} mapping.
    """
    print("entries=<activity> repositories=<projects>")
    names = {}
    for item in entries if isinstance(entries, list) else []:
        if not isinstance(item, dict) or item.get("kind") not in ("starred", "unstarred"):
            continue
        if item.get("repository", "").casefold() not in repositories:
            continue
        username = item.get("username")
        if not isinstance(username, str) or not username:
            continue
        try:
            instant = datetime.fromisoformat(str(item.get("occurred_at") or "").replace("Z", "+00:00"))
            if instant.tzinfo is None:
                instant = instant.replace(tzinfo=timezone.utc)
            day = instant.astimezone().date().isoformat()
        except ValueError:
            continue
        names.setdefault((day, username.casefold()), username)
    result = {}
    for day, day_nets in star_user_day_nets(entries, repositories).items():
        added = sorted(names[(day, user)] for user in day_nets if day_nets[user] > 0 and (day, user) in names)
        removed = sorted(names[(day, user)] for user in day_nets if day_nets[user] < 0 and (day, user) in names)
        if added or removed:
            result[day] = {"added": added, "removed": removed}
    print("result=<star actors>")
    return result


def publish_activity_snapshot(
    registry_path, notes_config_path, token_path, output_path, runner=subprocess.run, *, history_home=None,
):
    """Publish rolling local commits and daily activity without changing notes.

    Thin wrapper delegating to _publish_activity_snapshot_impl.
    Parameters: registry_path - projects, notes_config_path - sync settings, token_path - usage,
        output_path - snapshot destination, runner - Git runner, history_home - history root.
    Returns: the published activity snapshot.
    """
    print(f"registry_path={registry_path}, notes_config_path={notes_config_path}, token_path={token_path}, output_path={output_path}, runner={runner}, history_home={history_home}", file=sys.stderr)
    _result = _publish_activity_snapshot_impl(registry_path, notes_config_path, token_path, output_path, runner, history_home=history_home)
    print("result=<activity>", file=sys.stderr)
    return _result

def _publish_activity_snapshot_impl(
    registry_path, notes_config_path, token_path, output_path, runner=subprocess.run, *, history_home=None,
):
    """Publish rolling local commits and daily activity without changing notes.

    Parameters: registry_path - ACC project metadata; notes_config_path - optional notes Git configuration; token_path - ACC token snapshot; output_path - destination; runner - subprocess runner; history_home - optional isolated home for logs and local projects.
    Returns: the activity snapshot with commit roots, rolling count, calendar and visible projects.
    """
    print(f"registry_path={registry_path} notes_config_path={notes_config_path} token_path={token_path} output_path={output_path} runner={runner} history_home={history_home}")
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
    source = os.environ.get("KBW_NOTES_FILE") or registry.get("notes_source") or (notes_repo / "notes.json" if notes_repo else None)
    try:
        notes = json.loads(Path(source).read_text(encoding="utf-8")) if source else {}
        notes = notes if isinstance(notes, dict) else {}
    except (OSError, ValueError):
        notes = {}
    try:
        token_data = json.loads(Path(token_path).read_text(encoding="utf-8"))
        token_data = token_data if isinstance(token_data, dict) else {}
    except (OSError, ValueError):
        token_data = {}
    legacy = notes.get("projects") if isinstance(notes.get("projects"), list) else []
    projects = registry.get("projects", legacy)
    projects = list(projects) if isinstance(projects, list) else []
    if "projects" in registry and registry.get("notes_source"):
        known = {row.get("id") for row in projects if isinstance(row, dict) and row.get("id")}
        removed = set(registry.get("removed_projects", [])) if isinstance(registry.get("removed_projects"), list) else set()
        projects.extend(row for row in legacy if isinstance(row, dict) and row.get("id") and row["id"] not in known and row["id"] not in removed)
    excluded = {notes_repo}
    project_paths = []
    aliases = {}
    for row in projects:
        if isinstance(row, dict) and isinstance(row.get("path"), str) and row["path"].strip():
            try:
                raw_path = os.path.abspath(os.path.expanduser(row["path"]))
                path = Path(raw_path).resolve(strict=False)
            except (OSError, RuntimeError, ValueError):
                continue
            if row.get("hidden"):
                excluded.add(path)
                continue
            aliases[raw_path] = str(path)
            if path not in project_paths:
                project_paths.append(path)
    from linux_codex_token_counter import commit_activity

    paths = local_commit_roots(Path(history_home or Path.home()), project_paths, excluded)
    observed = int(time.time())
    all_commits, by_path, rolling = commit_activity(paths, observed, 84 * 86400, runner)
    by_project = {}
    slugs = {}
    for repo in project_paths:
        slugs[str(repo)] = github_slug(repo, runner) if repo.is_dir() and (repo / ".git").exists() else ""
        by_project[str(repo)] = {"commits": by_path[repo], "stars": {}, "minus_stars": {}, "star_actors": {}, "tokens": {}, "slug": slugs[str(repo)]}
    # ACC's own poller is the source of GitHub activity; the legacy notes log is
    # unioned in so removals that happened before the poller's first baseline
    # (which the GitHub API cannot report retroactively) stay visible.
    entries = merge_activity_entries(
        read_activity_document(Path(output_path).parent / GITHUB_ACTIVITY_FILENAME),
        notes.get("github_activity", []),
    )
    tracked_slugs = {slug for slug in slugs.values() if slug}
    for key, slug in slugs.items():
        if slug:
            by_project[key]["stars"] = star_day_counts(entries, {slug})
            by_project[key]["minus_stars"] = minus_star_day_counts(entries, {slug})
            by_project[key]["star_actors"] = star_actor_days(entries, {slug})
    all_stars = star_day_counts(entries, tracked_slugs)
    all_minus_stars = minus_star_day_counts(entries, tracked_slugs)
    all_star_actors = star_actor_days(entries, tracked_slugs)
    daily_tokens = token_data.get("daily") if isinstance(token_data.get("daily"), dict) else {}
    token_projects = token_data.get("by_project") if isinstance(token_data.get("by_project"), dict) else {}
    for key, project in by_project.items():
        for cwd, days_map in token_projects.items():
            if isinstance(cwd, str) and isinstance(days_map, dict) and (cwd == key or cwd.startswith(key + "/")):
                for day, amount in days_map.items():
                    if isinstance(day, str) and type(amount) is int and amount > 0:
                        project["tokens"][day] = project["tokens"].get(day, 0) + amount
    clean_tokens = {day: amount for day, amount in daily_tokens.items() if isinstance(day, str) and type(amount) is int and amount > 0}
    if not clean_tokens:
        for days_map in token_projects.values():
            if isinstance(days_map, dict):
                for day, amount in days_map.items():
                    if isinstance(day, str) and type(amount) is int and amount > 0:
                        clean_tokens[day] = clean_tokens.get(day, 0) + amount
    destination = Path(output_path)
    raw_harness_tokens = token_data.get("daily_by_harness")
    clean_harness_tokens = {
        kind: counts
        for kind, counts in (
            (kind, _token_day_counts(days))
            for kind, days in (raw_harness_tokens.items() if isinstance(raw_harness_tokens, dict) else ())
        )
        if counts
    }
    # The independent token collector may still hold the previous scan.
    # Replace only its Vibe contribution, leaving project attribution alone.
    refreshed = _token_day_counts(vibe_console_days(Path(token_path).parent))
    if refreshed:
        vibe = clean_harness_tokens.setdefault("vibe", {})
        for day, count in refreshed.items():
            other = max(0, clean_tokens.get(day, 0) - vibe.get(day, 0))
            clean_tokens[day] = other + count
            vibe[day] = count
    daily = {"commits": all_commits, "stars": all_stars, "minus_stars": all_minus_stars, "star_actors": all_star_actors, "tokens": clean_tokens}
    runtime, harness_runtime = daily_runtime_cells(
        destination.parent, tokens=clean_tokens,
        tokens_by_harness=clean_harness_tokens, history_home=history_home,
    )
    if runtime:
        daily["runtime"] = runtime
    if harness_runtime:
        daily["runtime_by_harness"] = harness_runtime
    if clean_harness_tokens:
        daily["tokens_by_harness"] = clean_harness_tokens
    result = {
        "updated_at": datetime.fromtimestamp(observed, timezone.utc).isoformat(),
        "daily": daily, "projects": by_project, "aliases": aliases,
        "commit_roots": [str(path) for path in paths], "commits_24h": rolling,
    }
    write_activity_json(destination, result)
    print("result=<activity>")
    return result


def vibe_console_days(state_dir: Path, *options: str) -> dict[str, Any]:
    """Read the Vibe tokens of the web console by day.

    Parameters: state_dir - tracker state directory; options - `--refresh` reads the console again when due.
    Returns: tokens by day, or none when the console is switched off or its reader fails.
    """
    print(f"state_dir={state_dir} options={options}")
    command = [str(native_path("acc-vibe-usage")), "--daily", *options, "--state-dir", str(state_dir)]
    try:
        # A read tries two pages of up to 45 seconds each. Status 1 still prints the saved days.
        done = subprocess.run(command, stdout=subprocess.PIPE, text=True, timeout=120)
        result = json.loads(done.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        print(f"Vibe usage unavailable: {error}")
        result = {}
    print(result)
    return result


@contextmanager
def background_activity_publisher():
    """Run the shared activity scan independently of the tracker monitor.

    Parameters: none.
    Returns: context yielding the daemon worker until monitor shutdown.
    """
    print("parameters=none")
    stop = threading.Event()
    def run():
        """Refresh the shared workspace snapshot at a bounded interval.

        Parameters: none.
        Returns: None when shutdown is requested.
        """
        print("parameters=none")
        home = Path.home()
        config_root = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
        state = Path(os.environ.get("ACC_TRACKER_STATE_DIR", home / ".local/state/codex-agent-tracker"))
        registry = Path(os.environ.get("ACC_PROJECTS_FILE", config_root / "agent-command-center/projects.json"))
        notes_config = Path(os.environ.get("KBW_NOTES_GIT_CONFIG", home / ".config/phrase-automation/notes-git.conf"))
        while not stop.is_set():
            try:
                # The usage cache throttles headless refreshes across scans.
                vibe_console_days(state, "--refresh")
            except Exception as error:
                print(f"vibe admin usage refresh unavailable: {error}")
            try:
                publish_activity_snapshot(registry, notes_config, state / "daily_token_usage.json", state / ACTIVITY_FILENAME)
            except (OSError, ValueError, TypeError) as error:
                print(f"activity scan unavailable: {error}")
            stop.wait(300.0)
        print(None)
    worker = threading.Thread(target=run, name="acc-daily-activity", daemon=True)
    worker.start()
    try:
        print(worker)
        yield worker
    finally:
        stop.set()
        worker.join(timeout=0.2)
    print(None)
