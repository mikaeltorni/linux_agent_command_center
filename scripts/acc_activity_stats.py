"""Collect ACC's shared, read-only daily workspace activity snapshot."""
from __future__ import annotations
import sys

import json
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from acc_native import call, native_path
from acc_daily_runtime import (
    _calendar_input,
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


def _events(entries):
    """Project records onto local dates and case-folded identities.
    Parameters: entries - decoded activity records.
    Returns: native event inputs without unrelated metadata.
    """
    print("entries=<activity>")
    events = []
    for item in entries if isinstance(entries, list) else ():
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) and item[k] for k in ("kind", "repository", "username", "occurred_at")):
            continue
        try:
            instant = datetime.fromisoformat(item["occurred_at"].replace("Z", "+00:00"))
            if instant.tzinfo is None:
                instant = instant.replace(tzinfo=timezone.utc)
            day = instant.astimezone().date().isoformat()
        except (ValueError, OverflowError):
            continue
        detected = item.get("detected_at")
        events.append(dict(repo=item["repository"].casefold(), day=day, name=item["username"],
                           user=item["username"].casefold(), kind=item["kind"],
                           detected=isinstance(detected, str) and bool(detected)))
    print("result=<events>")
    return events


def _origins(paths, runner):
    """Read independent local Git origins with bounded concurrency.
    Parameters: paths - visible checkouts; runner - bounded Git command runner.
    Returns: ordered checkout to origin mapping.
    """
    print(f"paths=<projects> runner={runner}")
    result = dict.fromkeys(map(str, paths), "")
    limit = 4
    if paths:
        with ThreadPoolExecutor(max_workers=min(limit, len(paths))) as pool:
            jobs = {pool.submit(github_slug, p, runner): p for p in paths if p.is_dir() and (p / ".git").exists()}
            for job in as_completed(jobs):
                path = jobs[job]
                result[str(path)] = job.result()
                print(f"path={path} found={bool(result[str(path)])}")
    print("result=<origins>")
    return result


def _star_fields(entries, repositories):
    """Calculate all public star fields for a selection.
    Parameters: entries - activity records; repositories - normalized slugs.
    Returns: daily actor, net and count fields.
    """
    print("entries=<activity> repositories=<origins>")
    result = call(None, "activity", action="stars", entries=_events(entries), repositories=list(repositories))
    print("result=<star fields>")
    return result


def star_user_day_nets(entries, repositories):
    """Net star changes per local day and GitHub username for selected repositories.

    Parameters: entries - decoded activity records; repositories - normalized GitHub slugs.
    Returns: day to case-folded-username to net change mapping (+1 starred, -1 unstarred).
    """
    print("entries=<activity> repositories=<projects>")
    result = _star_fields(entries, repositories)["nets"]
    print("result=<star calendar>")
    return result


def star_day_counts(entries, repositories):
    """Count days with net star gains, one per user who still holds the star.

    A user who starred and unstarred on the same day cancels out; a different
    remover keeps the day's minus star visible separately.

    Parameters: entries - decoded activity records; repositories - normalized GitHub slugs.
    Returns: star gainer count by local calendar date.
    """
    print("entries=<activity> repositories=<projects>")
    result = _star_fields(entries, repositories)["stars"]
    print("result=<star calendar>")
    return result


def minus_star_day_counts(entries, repositories):
    """Count REDSTAR removals per local day, one per user whose star is gone.

    Parameters: entries - decoded activity records; repositories - normalized GitHub slugs.
    Returns: removal count by local calendar date.
    """
    print("entries=<activity> repositories=<projects>")
    result = _star_fields(entries, repositories)["minus_stars"]
    print("result=<star calendar>")
    return result


def star_actor_days(entries, repositories):
    """Name the users who added and removed stars per local day.

    Parameters: entries - decoded activity records; repositories - normalized GitHub slugs.
    Returns: day to {"added": usernames, "removed": usernames} mapping.
    """
    print("entries=<activity> repositories=<projects>")
    result = _star_fields(entries, repositories)["star_actors"]
    print("result=<star calendar>")
    return result


def _document(path):
    """Load an optional read-only JSON object.
    Parameters: path - input location or None.
    Returns: decoded object or empty mapping.
    """
    print(f"path={path}")
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8")) if path else {}
    except (OSError, ValueError):
        data = {}
    result = data if isinstance(data, dict) else {}
    print("result=<document>")
    return result


def _sources(registry_path, notes_config_path, token_path):
    """Resolve visible projects, exclusions and activity sources.
    Parameters: registry_path - ACC projects; notes_config_path - sync settings; token_path - usage.
    Returns: notes, usage, visible paths, exclusions and aliases.
    """
    print(f"registry_path={registry_path} notes_config_path={notes_config_path} token_path={token_path}")
    registry = _document(registry_path)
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
    notes = _document(source)
    token_data = _document(token_path)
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
    print("result=<activity sources>")
    return notes, token_data, project_paths, excluded, aliases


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
    notes, token_data, project_paths, excluded, aliases = _sources(registry_path, notes_config_path, token_path)
    from linux_codex_token_counter import commit_activity

    paths = local_commit_roots(Path(history_home or Path.home()), project_paths, excluded)
    observed = int(time.time())
    all_commits, by_path, rolling = commit_activity(paths, observed, 84 * 86400, runner)
    slugs = _origins(project_paths, runner)
    # ACC's own poller is the source of GitHub activity; the legacy notes log is
    # unioned in so removals that happened before the poller's first baseline
    # (which the GitHub API cannot report retroactively) stay visible.
    entries = merge_activity_entries(
        read_activity_document(Path(output_path).parent / GITHUB_ACTIVITY_FILENAME),
        notes.get("github_activity", []),
    )
    destination = Path(output_path)
    usage = {key: token_data.get(key) for key in ("daily", "by_project", "daily_by_harness")}
    daily, projects, clean_harness_tokens = call(
        None, "activity", action="snapshot", entries=_events(entries), slugs=slugs,
        usage=_calendar_input(usage), refreshed=_calendar_input(vibe_console_days(Path(token_path).parent)),
    )
    by_project = {str(repo): dict(projects[str(repo)], commits=by_path[repo]) for repo in project_paths}
    daily["commits"] = all_commits
    runtime, harness_runtime = daily_runtime_cells(
        destination.parent, tokens=daily["tokens"],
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
