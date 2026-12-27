"""Public checks for ACC's shared daily activity snapshot."""
import json
import subprocess
from datetime import datetime
from types import SimpleNamespace
from pathlib import Path

from acc_activity_stats import publish_activity_snapshot


def test_publishes_workspace_and_project_activity_without_touching_notes(tmp_path, monkeypatch):
    """Aggregate visible project commits, stars and tokens without adding notes syncs.

    Parameters: tmp_path - isolated repositories, configuration and state; monkeypatch - isolated environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.delenv("KBW_NOTES_FILE", raising=False)
    project = tmp_path / "project"
    hidden = tmp_path / "hidden"
    notes = tmp_path / "notes"
    for path in (project, hidden, notes):
        (path / ".git").mkdir(parents=True)
    day = "2026-09-24"
    stamp = int(datetime.fromisoformat(day + "T12:00:00").timestamp())
    monkeypatch.setattr("acc_activity_stats.time", SimpleNamespace(time=lambda: stamp))
    document = {"github_activity": [
        {"kind": "starred", "repository": "owner/project", "username": "a", "occurred_at": "2026-09-24T12:00:00+00:00", "detected_at": "2026-09-24T12:00:00+00:00"},
        {"kind": "unstarred", "repository": "owner/project", "username": "b", "occurred_at": "2026-09-24T12:30:00+00:00", "detected_at": "2026-09-24T12:30:00+00:00"},
        {"kind": "starred", "repository": "owner/project", "username": "c", "occurred_at": "2026-09-24T13:00:00+00:00", "detected_at": "2026-09-24T13:00:00+00:00"},
        {"kind": "starred", "repository": "elsewhere/other", "username": "d", "occurred_at": "2026-09-24T13:30:00+00:00", "detected_at": "2026-09-24T13:30:00+00:00"},
    ], "private": {"preserve": True}}
    notes_file = notes / "notes.json"
    notes_file.write_text(json.dumps(document))
    original = notes_file.read_bytes()
    registry = tmp_path / "projects.json"
    registry.write_text(json.dumps({"notes_source": str(notes_file), "projects": [{"path": str(project)}, {"path": str(hidden), "hidden": True}]}))
    config = tmp_path / "notes.conf"
    config.write_text(f"mode=git\nrepo_dir={notes}\nrepo_slug=owner/notes\n")
    tokens = tmp_path / "daily_token_usage.json"
    tokens.write_text(json.dumps({"daily": {day: 300}, "by_project": {str(project): {day: 200}}}))
    output = tmp_path / "activity.json"
    def runner(args, **kwargs):
        """Return deterministic Git metadata for the isolated fixture.

        Parameters: args - Git command arguments; kwargs - subprocess options.
        Returns: a completed fake Git command.
        """
        print(f"args={args} kwargs={kwargs}")
        cwd = str(kwargs["cwd"])
        if args[1:3] == ["config", "--get"]:
            value = "person@example.com\n"
        elif args[1:3] == ["remote", "get-url"]:
            value = "https://github.com/owner/project.git\n" if cwd == str(project) else ""
        else:
            count = 2 if cwd == str(project) else 1 if cwd == str(notes) else 9
            value = "".join(f"{i}\t{stamp}\tperson@example.com\tperson@example.com\n" for i in range(count))
        result = subprocess.CompletedProcess(args, 0, stdout=value, stderr="")
        print(result)
        return result
    result = publish_activity_snapshot(registry, config, tokens, output, runner=runner, history_home=tmp_path)
    assert result["daily"]["commits"] == {day: 2}
    assert result["daily"]["stars"] == {day: 2}
    assert result["daily"]["minus_stars"] == {day: 1}
    assert result["daily"]["star_actors"] == {day: {"added": ["a", "c"], "removed": ["b"]}}
    assert result["daily"]["tokens"] == {day: 300}
    assert result["daily"]["runtime"][day]["estimated"] is True
    assert result["projects"][str(project)]["commits"] == {day: 2}
    assert result["projects"][str(project)]["stars"] == {day: 2}
    assert result["projects"][str(project)]["minus_stars"] == {day: 1}
    assert result["projects"][str(project)]["tokens"] == {day: 200}
    assert str(hidden) not in result["projects"]
    assert json.loads(output.read_text()) == result
    assert notes_file.read_bytes() == original
    print(None)


def test_acc_state_file_is_the_activity_source_and_same_user_cancels(tmp_path, monkeypatch):
    """Prefer ACC's own github_activity.json and net out a same-user star/unstar.

    Parameters: tmp_path - isolated repositories, configuration and state; monkeypatch - isolated environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.delenv("KBW_NOTES_FILE", raising=False)
    project = tmp_path / "project"
    notes = tmp_path / "notes"
    for path in (project, notes):
        (path / ".git").mkdir(parents=True)
    day = "2026-09-24"
    notes_file = notes / "notes.json"
    notes_file.write_text(json.dumps({"github_activity": [
        {"kind": "starred", "repository": "owner/project", "username": "legacy", "occurred_at": "2026-09-24T09:00:00+00:00", "detected_at": "2026-09-24T09:00:00+00:00"},
    ]}))
    (tmp_path / "github_activity.json").write_text(json.dumps({"entries": [
        {"kind": "starred", "repository": "owner/project", "username": "same", "occurred_at": "2026-09-24T10:00:00+00:00", "detected_at": "2026-09-24T10:00:00+00:00"},
        {"kind": "unstarred", "repository": "owner/project", "username": "same", "occurred_at": "2026-09-24T10:30:00+00:00", "detected_at": "2026-09-24T10:30:00+00:00"},
        {"kind": "starred", "repository": "owner/project", "username": "adder", "occurred_at": "2026-09-24T11:00:00+00:00", "detected_at": "2026-09-24T11:00:00+00:00"},
        {"kind": "unstarred", "repository": "owner/project", "username": "remover", "occurred_at": "2026-09-24T11:30:00+00:00", "detected_at": "2026-09-24T11:30:00+00:00"},
    ]}))
    registry = tmp_path / "projects.json"
    registry.write_text(json.dumps({"notes_source": str(notes_file), "projects": [{"path": str(project)}]}))
    config = tmp_path / "notes.conf"
    config.write_text("mode=none\n")
    tokens = tmp_path / "daily_token_usage.json"
    tokens.write_text(json.dumps({"daily": {}}))
    output = tmp_path / "activity.json"
    def runner(args, **kwargs):
        """Return deterministic Git metadata for the isolated fixture.

        Parameters: args - Git command arguments; kwargs - subprocess options.
        Returns: a completed fake Git command.
        """
        print(f"args={args} kwargs={kwargs}")
        cwd = str(kwargs["cwd"])
        if args[1:3] == ["config", "--get"]:
            value = "person@example.com\n"
        elif args[1:3] == ["remote", "get-url"]:
            value = "https://github.com/owner/project.git\n" if cwd == str(project) else ""
        else:
            value = ""
        result = subprocess.CompletedProcess(args, 0, stdout=value, stderr="")
        print(result)
        return result
    result = publish_activity_snapshot(registry, config, tokens, output, runner=runner, history_home=tmp_path)
    # same-user star+unstar cancels; adder and remover differ, so both show;
    # the legacy notes entry unions in even though ACC's own file is non-empty.
    assert result["daily"]["stars"] == {day: 2}
    assert result["daily"]["minus_stars"] == {day: 1}
    assert result["daily"]["star_actors"] == {day: {"added": ["adder", "legacy"], "removed": ["remover"]}}
    print(None)


def test_background_publisher_uses_acc_paths_without_blocking_monitor(tmp_path, monkeypatch):
    """Start activity publication on a worker using the configured ACC state.

    Parameters: tmp_path - isolated home and state; monkeypatch - temporary environment and collector.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import threading
    import acc_activity_stats
    called = threading.Event()
    paths = []
    def publish(registry_path, notes_config_path, token_path, output_path):
        """Record the collector paths and signal the test.

        Parameters: registry_path - projects; notes_config_path - notes configuration; token_path - daily tokens; output_path - activity snapshot.
        Returns: None.
        """
        print(f"registry_path={registry_path} notes_config_path={notes_config_path} token_path={token_path} output_path={output_path}")
        paths.append((registry_path, notes_config_path, token_path, output_path))
        called.set()
        print(None)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(acc_activity_stats, "publish_activity_snapshot", publish)
    with acc_activity_stats.background_activity_publisher():
        assert called.wait(2)
    assert paths[0][2] == tmp_path / "state/daily_token_usage.json"
    assert paths[0][3] == tmp_path / "state/daily_activity.json"
    print(None)


def test_commit_counts_ignore_unrelated_authors_and_missing_identity(tmp_path):
    """Match prior Notes attribution without counting unrelated Git history.

    Parameters: tmp_path - isolated fake checkout.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import time
    from acc_activity_stats import commit_day_counts
    stamp = int(time.time())
    (tmp_path / ".git").mkdir()
    def run(args, **kwargs):
        """Return configured identity and mixed-author commit rows.

        Parameters: args - Git arguments; kwargs - subprocess options.
        Returns: completed synthetic Git command.
        """
        print(f"args={args} kwargs={kwargs}")
        value = "Me@Example.com\n" if args[1] == "config" else f"a\t{stamp}\tme@example.com\tother@example.com\nb\t{stamp}\tother@example.com\tother@example.com\n"
        result = subprocess.CompletedProcess(args, 0, stdout=value, stderr="")
        print(result)
        return result
    assert commit_day_counts(tmp_path, runner=run) == {datetime.fromtimestamp(stamp).date().isoformat(): 1}
    assert commit_day_counts(tmp_path / "missing", runner=run) == {}
    print(None)


def test_publishes_harness_runtime_tokens_and_repo_slug_for_hover_details(tmp_path):
    """Include per-harness runtime/tokens and each project's GitHub slug in the shared snapshot.

    Parameters: tmp_path - isolated repositories, configuration and state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from datetime import date, datetime, timedelta

    project = tmp_path / "project"
    (project / ".git").mkdir(parents=True)
    day = (date.today() - timedelta(days=1)).isoformat()
    at = datetime.fromisoformat(day + "T12:00:00").timestamp()
    registry = tmp_path / "projects.json"
    registry.write_text(json.dumps({"projects": [{"path": str(project)}]}))
    (tmp_path / "daily_agent_runtime.json").write_text(json.dumps({
        "first_observed_at": at, "coverage": [[at, at + 10]],
        "daily": {day: {"codex": 10.0}},
    }))
    tokens = tmp_path / "daily_token_usage.json"
    tokens.write_text(json.dumps({"daily": {day: 300}, "daily_by_harness": {"codex": {day: 300}, "vibe": {day: "bad"}}}))
    output = tmp_path / "activity.json"
    def runner(args, **kwargs):
        """Return deterministic Git metadata for the isolated fixture.

        Parameters: args - Git command arguments; kwargs - subprocess options.
        Returns: a completed fake Git command.
        """
        print(f"args={args} kwargs={kwargs}")
        if args[1:3] == ["config", "--get"]:
            value = "person@example.com\n"
        elif args[1:3] == ["remote", "get-url"]:
            value = "https://github.com/owner/project.git\n"
        else:
            value = f"abc\t{int(at)}\tperson@example.com\tperson@example.com\n"
        result = subprocess.CompletedProcess(args, 0, stdout=value, stderr="")
        print(result)
        return result
    result = publish_activity_snapshot(registry, tmp_path / "notes.conf", tokens, output, runner=runner, history_home=tmp_path / "home")
    assert result["projects"][str(project)]["slug"] == "owner/project"
    assert result["daily"]["tokens_by_harness"] == {"codex": {day: 300}}
    assert result["daily"]["runtime_by_harness"][day]["codex"]["seconds"] == 10
    assert result["daily"]["runtime_by_harness"][day]["codex"]["estimated"] is False
    assert json.loads(output.read_text()) == result
    print(None)


def test_afk_and_discord_local_commits(tmp_path, monkeypatch):
    """Match rolling local commits across both consumers without importing notes syncs.
    Parameters: tmp_path - isolated home and repositories; monkeypatch - environment overrides.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import os
    import sys
    import time
    from datetime import date
    import linux_codex_token_counter as collector

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("KBW_NOTES_FILE", raising=False)
    projects = tmp_path / "projects"
    registered = tmp_path / "outside"
    local, hidden, notes = (projects / name for name in ("local", "hidden", "notes"))
    now = int(time.time())
    for repo in [registered, local, hidden, notes]:
        subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
        git = ["git", "-C", repo]
        subprocess.run(git + ["config", "user.email", "me@example.org"], check=True)
        for age in [90000, 60]:
            if age == 60:
                subprocess.run(git + ["checkout", "-qb", "topic"], check=True)
            env = dict(os.environ, GIT_AUTHOR_NAME="Fixture", GIT_COMMITTER_NAME="Fixture",
                       GIT_AUTHOR_EMAIL="me@example.org", GIT_COMMITTER_EMAIL="me@example.org",
                       GIT_COMMITTER_DATE=f"@{now-age} +0000")
            subprocess.run(git + ["commit", "--allow-empty", "-qm", repo.name], check=True, env=env)
        subprocess.run(git + ["checkout", "-q", "main"], check=True)
    registry = tmp_path / "projects.json"
    registry.write_text(json.dumps({"projects": [{"path": str(registered)}, {"path": str(hidden), "hidden": True}]}))
    config = tmp_path / "notes.conf"
    config.write_text(f"mode=git\nrepo_dir={notes}\nrepo_slug=owner/notes\n")
    output = tmp_path / "daily_activity.json"
    result = publish_activity_snapshot(registry, config, tmp_path / "tokens", output, history_home=tmp_path)
    assert set(result["projects"]) == {str(registered)}
    assert result["daily"]["commits"] == {date.fromtimestamp(now-age).isoformat(): 2 for age in [90000, 60]}
    assert result["commits_24h"] == 2
    query = [sys.executable, collector.__file__, "--commit-activity", output, "--now", str(now)]
    assert json.loads(subprocess.check_output(query)) == {"commits": 2}
    print(None)


def test_vibe_refresh_reaches_hover_before_next_token_scan(tmp_path, monkeypatch):
    """Replace stale Vibe counts once while preserving other harnesses.
    Parameters: tmp_path - isolated tracker state; monkeypatch - collection switch.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")

    monkeypatch.delenv("KBW_NOTES_FILE", raising=False)
    day = "2026-12-16"
    tokens = tmp_path / "daily_token_usage.json"
    cache = tmp_path / "vibe_admin_usage.json"
    cache.write_text(json.dumps({"daily": {day: 6035524}}))
    for enabled, previous, expected in [("1", 0, 6035524), ("1", 500, 6035524),
                                        ("1", 6035524, 6035524), ("0", 0, 0)]:
        monkeypatch.setenv("ACC_VIBE_ADMIN_USAGE", enabled)
        counts = {"codex": {day: 800}}
        if previous:
            counts["vibe"] = {day: previous}
        tokens.write_text(json.dumps({"daily": {day: 800 + previous}, "daily_by_harness": counts}))
        activity = publish_activity_snapshot(tmp_path / "registry", tmp_path / "notes", tokens,
                                             tmp_path / "daily_activity.json", history_home=tmp_path)
        rows = {kind: days[day] for kind, days in activity["daily"]["tokens_by_harness"].items()}
        assert rows.get("vibe", 0) == expected, (enabled, previous)
        assert rows["codex"] == 800
        assert activity["daily"]["tokens"][day] == 800 + expected
        assert json.loads(tokens.read_text())["daily"][day] == 800 + previous
    print(None)


def test_parallel_origins_and_workspace_totals(tmp_path, monkeypatch):
    """Check isolated origin failures, cross-project netting and nested usage.
    Parameters: tmp_path - isolated workspace; monkeypatch - environment overrides.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from threading import Barrier

    monkeypatch.delenv("KBW_NOTES_FILE", raising=False)
    projects = [tmp_path / name for name in ("left", "right", "offline")]
    for path in projects:
        (path / ".git").mkdir(parents=True)
    ready = Barrier(len(projects), timeout=3)

    def runner(args, **kwargs):
        """Require concurrent origin reads and simulate a missing remote.
        Parameters: args - Git arguments; kwargs - subprocess options.
        Returns: simulated Git output.
        """
        print(f"args={args} kwargs={kwargs}")
        value = ""
        if args[1] == "remote":
            ready.wait()
            name = Path(kwargs["cwd"]).name
            if name == "offline":
                raise OSError("no origin")
            value = f"git@github.com:Owner/{name}.git"
        result = subprocess.CompletedProcess(args, 0, stdout=value, stderr="")
        print(result)
        return result

    instant = "2026-03-01T12:00:00+00:00"
    day = datetime.fromisoformat(instant).astimezone().date().isoformat()
    notes = tmp_path / "notes.json"
    notes.write_text(json.dumps({"github_activity": [
        dict(kind=kind, repository=f"owner/{name}", username=user, occurred_at=instant, detected_at=instant)
        for kind, name, user in [("starred", "left", "Alex"), ("unstarred", "right", "alex")]
    ]}))
    registry = tmp_path / "registry"
    registry.write_text(json.dumps({"projects": [{"path": str(p)} for p in projects], "notes_source": str(notes)}))
    tokens = tmp_path / "tokens"
    left = str(projects[0])
    tokens.write_text(json.dumps({"by_project": {
        left: {day: 7}, left + "/src": {day: 4}, left + "over": {day: 5}, "invalid": {day: True},
    }}))
    result = publish_activity_snapshot(registry, tmp_path / "config", tokens, tmp_path / "out", runner, history_home=tmp_path)
    assert result["daily"]["tokens"] == {day: 16}
    assert result["daily"]["star_actors"] == {}
    assert result["projects"][left]["tokens"] == {day: 11}
    assert result["projects"][left]["stars"] == {day: 1}
    assert result["projects"][str(projects[1])]["minus_stars"] == {day: 1}
    assert result["projects"][str(projects[2])]["slug"] == ""
    print(None)
