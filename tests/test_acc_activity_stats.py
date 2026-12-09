"""Public checks for ACC's shared daily activity snapshot."""
import json
import subprocess
from pathlib import Path

from acc_activity_stats import publish_activity_snapshot


def test_publishes_workspace_and_project_activity_without_touching_notes(tmp_path, monkeypatch):
    """Aggregate visible project and notes commits, stars and token totals.

    Parameters: tmp_path - isolated repositories, configuration and state; monkeypatch - isolated environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.delenv("PHRASE_AUTOMATION_NOTES_FILE", raising=False)
    project = tmp_path / "project"
    hidden = tmp_path / "hidden"
    notes = tmp_path / "notes"
    for path in (project, hidden, notes):
        (path / ".git").mkdir(parents=True)
    day = "2026-09-24"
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
            value = f"{day}\tperson@example.com\tperson@example.com\n" * count
        result = subprocess.CompletedProcess(args, 0, stdout=value, stderr="")
        print(result)
        return result
    result = publish_activity_snapshot(registry, config, tokens, output, runner=runner)
    assert result["daily"]["commits"] == {day: 3}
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
    monkeypatch.delenv("PHRASE_AUTOMATION_NOTES_FILE", raising=False)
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
    result = publish_activity_snapshot(registry, config, tokens, output, runner=runner)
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
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path / "state"))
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
    from acc_activity_stats import commit_day_counts
    (tmp_path / ".git").mkdir()
    def run(args, **kwargs):
        """Return configured identity and mixed-author commit rows.

        Parameters: args - Git arguments; kwargs - subprocess options.
        Returns: completed synthetic Git command.
        """
        print(f"args={args} kwargs={kwargs}")
        value = "Me@Example.com\n" if args[1] == "config" else "2026-09-24\tme@example.com\tother@example.com\n2026-09-24\tother@example.com\tother@example.com\n"
        result = subprocess.CompletedProcess(args, 0, stdout=value, stderr="")
        print(result)
        return result
    assert commit_day_counts(tmp_path, runner=run) == {"2026-09-24": 1}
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
            value = f"{day}\tperson@example.com\tperson@example.com\n"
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
