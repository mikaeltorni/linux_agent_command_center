"""Public checks for ACC's owned GitHub star/fork activity poller."""
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from acc_github_activity import (
    GITHUB_ACTIVITY_FILENAME,
    GITHUB_ACTIVITY_SNAPSHOTS_FILENAME,
    detect_events,
    poll_once,
    read_activity_document,
    registry_project_paths,
    valid_entry,
)


def _runner_factory(slug="owner/project", stars=None, forks=None):
    """Build a fake subprocess runner answering git remote and gh api calls.

    Parameters: slug - GitHub slug the origin resolves to; stars - username to starred_at map; forks - username to created_at map.
    Returns: runner callable producing CompletedProcess results.
    """
    print(f"slug={slug} stars={stars} forks={forks}")
    def runner(args, **kwargs):
        """Answer one git or gh command deterministically.

        Parameters: args - command arguments; kwargs - subprocess options.
        Returns: a completed fake command.
        """
        print(f"args={args} kwargs={kwargs}")
        if args[:2] == ["git", "remote"]:
            stdout = f"https://github.com/{slug}.git\n" if slug else ""
            result = subprocess.CompletedProcess(args, 0, stdout=stdout, stderr="")
        elif args[:2] == ["gh", "api"] and args[-1].endswith("/stargazers"):
            payload = [[{"user": {"login": user}, "starred_at": when} for user, when in (stars or {}).items()]]
            result = subprocess.CompletedProcess(args, 0, stdout=json.dumps(payload), stderr="")
        elif args[:2] == ["gh", "api"] and args[-1].endswith("/forks"):
            payload = [[{"owner": {"login": user}, "created_at": when} for user, when in (forks or {}).items()]]
            result = subprocess.CompletedProcess(args, 0, stdout=json.dumps(payload), stderr="")
        else:
            result = subprocess.CompletedProcess(args, 1, stdout="", stderr="")
        print(result)
        return result
    print(runner)
    return runner


def test_poll_records_stars_unstars_and_who_removed(tmp_path):
    """Detect a new star and a removed star with the remover's username.

    Parameters: tmp_path - isolated state and checkout.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    repo = tmp_path / "project"
    (repo / ".git").mkdir(parents=True)
    state = tmp_path / "state"
    now = datetime(2026, 9, 24, 12, 0, tzinfo=timezone.utc)
    first = poll_once([repo], state, runner=_runner_factory(stars={"alice": "2026-09-20T10:00:00+00:00"}), now=now)
    assert [entry["kind"] for entry in first] == ["starred"]
    assert first[0]["username"] == "alice"
    second = poll_once(
        [repo], state,
        runner=_runner_factory(stars={"bob": "2026-09-24T11:00:00+00:00"}),
        now=datetime(2026, 9, 24, 12, 30, tzinfo=timezone.utc),
    )
    by_kind = {}
    for entry in second:
        by_kind.setdefault(entry["kind"], []).append(entry["username"])
    assert by_kind == {"starred": ["bob"], "unstarred": ["alice"]}
    document = json.loads((state / GITHUB_ACTIVITY_FILENAME).read_text(encoding="utf-8"))
    assert len(document["entries"]) == 3
    assert read_activity_document(state / GITHUB_ACTIVITY_FILENAME) == document["entries"]
    assert (state / GITHUB_ACTIVITY_SNAPSHOTS_FILENAME).exists()
    print(None)


def test_poll_ignores_failed_fetches_and_dedupes(tmp_path):
    """Keep prior state when gh fails and never duplicate an event key.

    Parameters: tmp_path - isolated state and checkout.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    repo = tmp_path / "project"
    (repo / ".git").mkdir(parents=True)
    state = tmp_path / "state"
    now = datetime(2026, 9, 24, 12, 0, tzinfo=timezone.utc)
    poll_once([repo], state, runner=_runner_factory(stars={"alice": "2026-09-24T10:00:00+00:00"}), now=now)
    failing = _runner_factory(slug="")
    assert poll_once([repo], state, runner=failing, now=now) == []
    again = poll_once([repo], state, runner=_runner_factory(stars={"alice": "2026-09-24T10:00:00+00:00"}), now=now)
    assert again == []
    assert len(read_activity_document(state / GITHUB_ACTIVITY_FILENAME)) == 1
    print(None)


def test_merge_activity_entries_unions_and_dedupes_sources():
    """Union ACC state and legacy notes entries, dropping invalid and duplicate keys.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from acc_github_activity import merge_activity_entries
    acc_entries = [
        {"kind": "starred", "repository": "owner/project", "username": "alice", "occurred_at": "2026-09-24T10:00:00+00:00", "detected_at": "2026-09-24T10:00:00+00:00"},
    ]
    legacy = [
        {"kind": "unstarred", "repository": "owner/project", "username": "yumiaura", "occurred_at": "2026-11-24T06:43:17+00:00", "detected_at": "2026-11-24T06:43:17+00:00"},
        {"kind": "starred", "repository": "owner/project", "username": "alice", "occurred_at": "2026-09-24T10:00:00+00:00", "detected_at": "2026-09-24T10:00:00+00:00"},
        {"kind": "starred", "repository": "owner/project"},
    ]
    merged = merge_activity_entries(acc_entries, legacy)
    assert [(entry["kind"], entry["username"]) for entry in merged] == [
        ("starred", "alice"),
        ("unstarred", "yumiaura"),
    ]
    print(None)


def test_poll_keeps_legacy_removals_in_the_state_file(tmp_path):
    """Import legacy notes entries into ACC's own source file on every poll.

    Parameters: tmp_path - isolated state and checkout.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    repo = tmp_path / "project"
    (repo / ".git").mkdir(parents=True)
    state = tmp_path / "state"
    legacy = [
        {"kind": "unstarred", "repository": "mikaeltorni/programming_prompts", "username": "yumiaura", "occurred_at": "2026-11-24T06:43:17+00:00", "detected_at": "2026-11-24T06:43:17+00:00"},
    ]
    poll_once([repo], state, runner=_runner_factory(slug=""), now=datetime(2026, 12, 2, 0, 0, tzinfo=timezone.utc), legacy_entries=legacy)
    entries = read_activity_document(state / GITHUB_ACTIVITY_FILENAME)
    assert [(entry["kind"], entry["username"]) for entry in entries] == [("unstarred", "yumiaura")]
    print(None)


def test_registry_project_paths_skips_hidden_and_missing(tmp_path):
    """Resolve only visible, existing registered checkouts.

    Parameters: tmp_path - isolated registry and checkouts.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    visible = tmp_path / "visible"
    hidden = tmp_path / "hidden"
    for path in (visible, hidden):
        (path / ".git").mkdir(parents=True)
    registry = tmp_path / "projects.json"
    registry.write_text(json.dumps({"projects": [
        {"path": str(visible)},
        {"path": str(hidden), "hidden": True},
        {"path": str(tmp_path / "missing")},
        {"path": ""},
    ]}))
    assert registry_project_paths(registry) == [visible.resolve(strict=False)]
    print(None)


def test_detect_events_nets_same_user_star_and_unstar():
    """A user who stars and unstars yields no net event pair for that user.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    detected = "2026-09-24T12:00:00+00:00"
    current = {"slug": "owner/project", "stars": {}, "forks": {}}
    previous = {"slug": "owner/project", "stars": {"alice": "2026-09-24T10:00:00+00:00"}, "forks": {}}
    events = detect_events(previous, current, detected, False)
    assert [(entry["kind"], entry["username"]) for entry in events] == [("unstarred", "alice")]
    assert valid_entry({"kind": "starred", "repository": "owner/project"}) is None
    print(None)
