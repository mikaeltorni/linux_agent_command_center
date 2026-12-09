"""Collect ACC's shared, read-only daily workspace activity snapshot."""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import vibe_admin_usage
from acc_daily_runtime import (
    _token_day_counts,
    daily_harness_runtime_cells,
    daily_runtime_cells,
    github_slug,
    git_output,
    write_activity_json,
)
from acc_github_activity import GITHUB_ACTIVITY_FILENAME, merge_activity_entries, read_activity_document


ACTIVITY_FILENAME = "daily_activity.json"

# git_output and github_slug are shared with the GitHub activity poller via
# acc_daily_runtime (imported above) to avoid a circular import.


def commit_day_counts(repo, runner=subprocess.run, days=84):
    """Count the configured user's commits by local Git committer date.

    Parameters: repo - checkout path; runner - subprocess runner; days - history window.
    Returns: date-to-count mapping for commits attributed to the local identity.
    """
    print(f"repo={repo} runner={runner} days={days}")
    result = {}
    try:
        path = Path(repo).expanduser().resolve(strict=False) if repo else None
    except (OSError, RuntimeError, TypeError, ValueError):
        path = None
    if path is not None and path.is_dir() and (path / ".git").exists():
        identity = git_output(path, ["config", "--get", "user.email"], runner).casefold()
        if identity and "@" in identity and not any(char.isspace() for char in identity):
            output = git_output(path, ["log", f"--since={max(int(days), 1)}.days", "--date=short", "--format=%cd%x09%ae%x09%ce"], runner)
            for line in output.splitlines():
                fields = line.split("\t")
                if len(fields) == 3 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", fields[0]) and identity in (fields[1].casefold(), fields[2].casefold()):
                    result[fields[0]] = result.get(fields[0], 0) + 1
    print(result)
    return result


def star_user_day_nets(entries, repositories):
    """Net star changes per local day and GitHub username for selected repositories.

    Parameters: entries - decoded activity records; repositories - normalized GitHub slugs.
    Returns: day to case-folded-username to net change mapping (+1 starred, -1 unstarred).
    """
    print(f"entries={entries} repositories={repositories}")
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
    print(nets)
    return nets


def star_day_counts(entries, repositories):
    """Count days with net star gains, one per user who still holds the star.

    A user who starred and unstarred on the same day cancels out; a different
    remover keeps the day's minus star visible separately.

    Parameters: entries - decoded activity records; repositories - normalized GitHub slugs.
    Returns: star gainer count by local calendar date.
    """
    print(f"entries={entries} repositories={repositories}")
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
    print(f"entries={entries} repositories={repositories}")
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
    print(f"entries={entries} repositories={repositories}")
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
    print(result)
    return result


def publish_activity_snapshot(
    registry_path, notes_config_path, token_path, output_path, runner=subprocess.run, *, history_home=None,
):
    """Publish shared daily commit, star, token and runtime activity without changing notes.

    Parameters: registry_path - ACC project metadata; notes_config_path - optional notes Git configuration; token_path - ACC token snapshot; output_path - destination; runner - subprocess runner; history_home - optional isolated native log root.
    Returns: the atomically published workspace and per-project activity snapshot.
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
    source = os.environ.get("PHRASE_AUTOMATION_NOTES_FILE") or registry.get("notes_source") or (notes_repo / "notes.json" if notes_repo else None)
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
    project_paths = []
    aliases = {}
    for row in projects:
        if isinstance(row, dict) and not row.get("hidden") and isinstance(row.get("path"), str) and row["path"].strip():
            try:
                raw_path = os.path.abspath(os.path.expanduser(row["path"]))
                path = Path(raw_path).resolve(strict=False)
            except (OSError, RuntimeError, ValueError):
                continue
            aliases[raw_path] = str(path)
            if path not in project_paths:
                project_paths.append(path)
    paths = list(project_paths)
    if notes_repo and notes_repo not in paths:
        paths.append(notes_repo)
    by_project = {}
    all_commits = {}
    all_stars = {}
    all_minus_stars = {}
    all_star_actors = {}
    slugs = {}
    for repo in paths:
        counts = commit_day_counts(repo, runner=runner)
        for day, count in counts.items():
            all_commits[day] = all_commits.get(day, 0) + count
        if repo in project_paths:
            slugs[str(repo)] = github_slug(repo, runner) if repo.is_dir() and (repo / ".git").exists() else ""
            by_project[str(repo)] = {"commits": counts, "stars": {}, "minus_stars": {}, "star_actors": {}, "tokens": {}, "slug": slugs[str(repo)]}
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
    daily = {"commits": all_commits, "stars": all_stars, "minus_stars": all_minus_stars, "star_actors": all_star_actors, "tokens": clean_tokens}
    runtime = daily_runtime_cells(
        destination.parent, tokens=clean_tokens,
        tokens_by_harness=token_data.get("daily_by_harness"), history_home=history_home,
    )
    if runtime:
        daily["runtime"] = runtime
    harness_runtime = daily_harness_runtime_cells(
        destination.parent, tokens=clean_tokens,
        tokens_by_harness=token_data.get("daily_by_harness"), history_home=history_home,
    )
    if harness_runtime:
        daily["runtime_by_harness"] = harness_runtime
    raw_harness_tokens = token_data.get("daily_by_harness")
    clean_harness_tokens = {
        kind: counts
        for kind, counts in (
            (kind, _token_day_counts(days))
            for kind, days in (raw_harness_tokens.items() if isinstance(raw_harness_tokens, dict) else ())
        )
        if counts
    }
    if clean_harness_tokens:
        daily["tokens_by_harness"] = clean_harness_tokens
    result = {"updated_at": datetime.now(timezone.utc).isoformat(), "daily": daily, "projects": by_project, "aliases": aliases}
    write_activity_json(destination, result)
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
        state = Path(os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR", home / ".local/state/codex-agent-tracker"))
        registry = Path(os.environ.get("ACC_PROJECTS_FILE", config_root / "agent-command-center/projects.json"))
        notes_config = Path(os.environ.get("PHRASE_AUTOMATION_NOTES_GIT_CONFIG", home / ".config/phrase-automation/notes-git.conf"))
        while not stop.is_set():
            try:
                # Refresh the cached Vibe admin daily tokens (scrapes at most
                # once per local day) so the token graph includes Vibe usage.
                if vibe_admin_usage.scraping_enabled():
                    vibe_admin_usage.refresh_state(state)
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
