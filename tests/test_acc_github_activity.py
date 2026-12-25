"""Checks of the native GitHub activity program and the readers of its log."""

import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from acc_github_activity import merge_activity_entries, read_activity_document
from rust_tools import tool_path

OLD = "2026-09-20T10:00:00Z"
FAKE = """#!/bin/sh
case "${0##*/} $*" in
"git remote get-url origin") cat .git/url ;;
"gh api "*/stargazers) cat .git/stars ;;
"gh api "*/forks) cat .git/forks ;;
*) exit 1 ;;
esac
"""


def event(kind: str, username: str, occurred_at: str = OLD, repository: str = "owner/project") -> dict:
    """Build one recorded event.

    Parameters: kind - event kind; username - GitHub user; occurred_at - time; repository - slug.
    Returns: the event.
    """
    print(f"kind={kind} username={username} occurred_at={occurred_at} repository={repository}")
    result = {"kind": kind, "repository": repository, "username": username, "occurred_at": occurred_at, "detected_at": OLD}
    print(result)
    return result


class Lab:
    """A private home with registered projects and stand-ins for `git` and `gh`."""

    def __init__(self, root: Path) -> None:
        """Create the home and one project.

        Parameters: root - empty test directory.
        Returns: None.
        """
        print(f"self={type(self).__name__} root={root}")
        self.home, self.state = root / "home", root / "state"
        self.log, self.baselines = self.state / "github_activity.json", self.state / "github_activity_snapshots.json"
        self.registry = self.home / ".config/agent-command-center/projects.json"
        for folder in (self.home / "bin", self.registry.parent, self.state):
            folder.mkdir(parents=True)
        for name in ("git", "gh"):
            program = self.home / "bin" / name
            program.write_text(FAKE, encoding="utf-8")
            program.chmod(0o755)
        self.env = {"HOME": str(self.home), "PATH": f"{self.home / 'bin'}:/usr/bin:/bin",
                    "ACC_TRACKER_STATE_DIR": str(self.state), "ACC_LOG_DIR": str(root / "log")}
        self.project = self.checkout("project")
        self.register({"path": str(self.project)})
        print(None)

    def checkout(self, name: str, url: str = "https://github.com/Owner/Project.git") -> Path:
        """Create a checkout without stars or forks.

        Parameters: name - directory name; url - origin address.
        Returns: the checkout.
        """
        print(f"self={type(self).__name__} name={name} url={url}")
        path = self.home / name
        (path / ".git").mkdir(parents=True)
        (path / ".git/url").write_text(url + "\n", encoding="utf-8")
        self.publish(path)
        print(path)
        return path

    def publish(self, path: Path, stars: dict | None = None, forks: dict | None = None) -> None:
        """Set what GitHub reports, one user per page.

        Parameters: path - checkout; stars, forks - time by user.
        Returns: None.
        """
        print(f"self={type(self).__name__} path={path} stars={stars} forks={forks}")
        for name, actor, when, users in (("stars", "user", "starred_at", stars), ("forks", "owner", "created_at", forks)):
            pages = [[{actor: {"login": user}, when: at}] for user, at in (users or {}).items()]
            (path / ".git" / name).write_text(json.dumps(pages), encoding="utf-8")
        print(None)

    def register(self, *rows: object, **fields: object) -> None:
        """Write the project registry.

        Parameters: rows - project rows; fields - other registry fields.
        Returns: None.
        """
        print(f"self={type(self).__name__} rows={rows} fields={fields}")
        self.registry.write_text(json.dumps({"projects": rows, **fields}), encoding="utf-8")
        print(None)

    def check(self, **environment: str) -> list[tuple[str, str]]:
        """Run one check.

        Parameters: environment - extra variables.
        Returns: kind and user of every recorded event.
        """
        print(f"self={type(self).__name__} environment={environment}")
        subprocess.run([tool_path("acc-github-activity"), "--once"], env=self.env | environment, check=True, capture_output=True, timeout=20)
        result = [(entry["kind"], entry["username"]) for entry in read_activity_document(self.log)]
        print(result)
        return result


@pytest.fixture
def lab(tmp_path):
    """Provide a private home.

    Parameters: tmp_path - test directory.
    Returns: the lab.
    """
    print(f"tmp_path={tmp_path}")
    result = Lab(tmp_path)
    print(result)
    return result


def test_records_new_stars_forks_and_who_removed_a_star(lab):
    """The first check saves the stars; later checks record the changes.

    Parameters: lab - private home.
    Returns: None.
    """
    print(f"lab={lab}")
    lab.publish(lab.project, {"alice": OLD}, {"early": OLD})
    assert lab.check() == [("starred", "alice")]
    lab.publish(lab.project, {"bob": OLD}, {"early": OLD, "carol": OLD})
    assert lab.check() == [("starred", "alice"), ("starred", "bob"), ("unstarred", "alice"), ("forked", "carol")]
    document = json.loads(lab.log.read_text(encoding="utf-8"))
    removal = document["entries"][2]
    assert removal["occurred_at"] == removal["detected_at"] == document["updated_at"]
    assert document["updated_at"].endswith("+00:00") and document["entries"][1]["occurred_at"] == OLD
    assert {entry["repository"] for entry in document["entries"]} == {"owner/project"}
    assert json.loads(lab.baselines.read_text(encoding="utf-8")) == {
        "owner/project": {"slug": "owner/project", "stars": {"bob": OLD}, "forks": {"early": OLD, "carol": OLD}}}
    assert lab.log.stat().st_mode & 0o777 == 0o600
    print(None)


@pytest.mark.parametrize("damage", ["no reply", "bad reply", "other host"])
def test_a_failed_check_is_not_taken_for_removed_stars(lab, damage):
    """Saved users stay when GitHub cannot be read.

    Parameters: lab - private home; damage - what fails.
    Returns: None.
    """
    print(f"lab={lab} damage={damage}")
    lab.publish(lab.project, {"alice": OLD})
    before = lab.check()
    saved = lab.baselines.read_text(encoding="utf-8")
    stars = lab.project / ".git/stars"
    if damage == "no reply":
        stars.unlink()
    elif damage == "bad reply":
        stars.write_text("{", encoding="utf-8")
    else:
        (lab.project / ".git/url").write_text("https://gitlab.com/owner/project.git\n", encoding="utf-8")
    assert lab.check() == before == [("starred", "alice")]
    assert lab.baselines.read_text(encoding="utf-8") == saved
    print(None)


def test_checks_only_visible_registered_checkouts(lab):
    """Hidden, missing, repeated and damaged rows are skipped.

    Parameters: lab - private home.
    Returns: None.
    """
    print(f"lab={lab}")
    hidden, plain = lab.checkout("hidden", "git@github.com:owner/hidden.git"), lab.home / "plain"
    plain.mkdir()
    lab.publish(hidden, {"mallory": OLD})
    lab.publish(lab.project, {"alice": OLD})
    lab.register({"path": "~/project"}, {"path": str(lab.project)}, {"path": str(hidden), "hidden": True}, {"path": str(plain)},
                 {"path": str(lab.home / "missing")}, {"path": ""}, {"path": 5}, 3)
    assert lab.check() == [("starred", "alice")]
    assert list(json.loads(lab.baselines.read_text(encoding="utf-8"))) == ["owner/project"]
    print(None)


@pytest.mark.parametrize("source", ["variable", "registry", "config"])
def test_keeps_the_removals_of_the_older_notes_file(lab, source):
    """Earlier events are taken over once, whichever setting names the file.

    Parameters: lab - private home; source - where the file is configured.
    Returns: None.
    """
    print(f"lab={lab} source={source}")
    notes = lab.home / "notes/notes.json"
    (notes.parent / ".git").mkdir(parents=True)
    notes.write_text(json.dumps({"github_activity": [event("unstarred", "yumi"), event("unstarred", "YUMI"), {"kind": "starred"}]}), encoding="utf-8")
    environment = {"KBW_NOTES_FILE": str(notes)} if source == "variable" else {}
    if source == "registry":
        lab.register({"path": str(lab.project)}, notes_source=str(notes))
    elif source == "config":
        config = lab.home / ".config/phrase-automation/notes-git.conf"
        config.parent.mkdir()
        config.write_text("# notes\nmode=git\nrepo_dir = ~/notes\nrepo_slug=owner/notes\n", encoding="utf-8")
    assert lab.check(**environment) == lab.check(**environment) == [("unstarred", "yumi")]
    print(None)


def test_keeps_the_newest_five_hundred_events(lab):
    """Old events are dropped first.

    Parameters: lab - private home.
    Returns: None.
    """
    print(f"lab={lab}")
    lab.log.write_text(json.dumps({"entries": [event("starred", f"user{n}") for n in range(500)]}), encoding="utf-8")
    lab.publish(lab.project, {"newest": OLD})
    recorded = lab.check()
    assert len(recorded) == 500
    assert (recorded[0], recorded[-1]) == (("starred", "user1"), ("starred", "newest"))
    print(None)


def test_background_program_checks_at_once_and_ends_with_its_parent(lab):
    """No program is left behind when the monitor dies.

    Parameters: lab - private home.
    Returns: None.
    """
    print(f"lab={lab}")
    lab.publish(lab.project, {"alice": OLD})
    parent = subprocess.Popen(["/bin/sh", "-c", '"$0" 2>/dev/null & echo $!; wait', tool_path("acc-github-activity")],
                              env=lab.env, stdout=subprocess.PIPE, text=True)
    child = Path("/proc") / parent.stdout.readline().strip()
    deadline = time.monotonic() + 10
    while not lab.baselines.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert lab.baselines.exists() and child.exists()
    parent.kill()
    parent.wait()
    # In a container without an init process an ended child stays as a zombie.
    while child.exists() and ") Z " not in (child / "stat").read_text() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not child.exists() or ") Z " in (child / "stat").read_text()
    print(None)


def test_wrong_arguments_are_refused(lab):
    """An unknown option changes nothing.

    Parameters: lab - private home.
    Returns: None.
    """
    print(f"lab={lab}")
    result = subprocess.run([tool_path("acc-github-activity"), "--twice"], env=lab.env, capture_output=True, text=True, timeout=20)
    assert result.returncode == 2 and "usage:" in result.stderr
    assert not lab.log.exists() and os.listdir(lab.state) == []
    print(None)


def test_readers_join_sources_without_repeats():
    """Invalid and repeated events are dropped.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    merged = merge_activity_entries([event("starred", "alice")], [event("unstarred", "yumi"), event("starred", "Alice"), {"kind": "starred"}, 3], None)
    assert [(entry["kind"], entry["username"]) for entry in merged] == [("starred", "alice"), ("unstarred", "yumi")]
    print(None)
