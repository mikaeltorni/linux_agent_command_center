"""The native registry operations never lose or damage a saved session."""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

import tracker_sessions as sessions

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
NOTE = sessions.KBW_IN_PROGRESS_NOTE_ID_ENV
SOURCE = sessions.ACC_TRANSFER_SOURCE_TMUX_ENV

NATIVE_WRITER = """
import pathlib, sys, tracker_sessions as s
root, name, count = pathlib.Path(sys.argv[1]), sys.argv[2], int(sys.argv[3])
for number in range(count):
    s.record_session(kind="codex", project_path="/repo", project_name="repo", summary="x" * 500,
                     tmux_name=f"acc-{name}-{number}", session_id=f"{name}-{number}", root=root)
    s.touch_last_opened("kept", root=root)
"""
PYTHON_WRITER = """
import pathlib, sys, tracker_sessions as s
root, name, count = pathlib.Path(sys.argv[1]), sys.argv[2], int(sys.argv[3])
for number in range(count):
    with s.locked_registry(root) as data:
        data["sessions"][f"{name}-{number}"] = {"id": f"{name}-{number}", "summary": "y" * 500}
"""


def start(code: str, root: Path, name: str, count: int) -> subprocess.Popen:
    """Start one registry writer in its own process.

    Parameters: code - writer program; root - state directory; name - row prefix; count - rows to write.
    Returns: the running process.
    """
    print(f"root={root} name={name} count={count}")
    result = subprocess.Popen([sys.executable, "-c", code, str(root), name, str(count)],
                              stderr=subprocess.DEVNULL, env={**os.environ, "PYTHONPATH": str(SCRIPTS)})
    print(f"pid={result.pid}")
    return result


def record(root: Path, name: str, **env: str) -> dict:
    """Record one session with chosen launch variables.

    Parameters: root - state directory; name - session ID and tmux name; env - launch variables.
    Returns: the saved row.
    """
    print(f"root={root} name={name} env={sorted(env)}")
    result = sessions.record_session(kind="codex", project_path="/repo", project_name="repo", summary=name,
                                     tmux_name=name, session_id=name, launch_env=env, root=root)
    print(f"result={result['id']}")
    return result


def test_native_and_python_writers_keep_every_row(tmp_path):
    """Four concurrent writers in both languages lose no row.

    Parameters: tmp_path - state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    record(tmp_path, "kept")
    writers = [start(NATIVE_WRITER, tmp_path, "n1", 60), start(NATIVE_WRITER, tmp_path, "n2", 60),
               start(PYTHON_WRITER, tmp_path, "p1", 60), start(PYTHON_WRITER, tmp_path, "p2", 60)]
    while any(writer.poll() is None for writer in writers):
        assert sessions.get_session("kept", root=tmp_path)["summary"] == "kept"
    assert [writer.returncode for writer in writers] == [0] * 4
    rows = json.loads(sessions.registry_path(tmp_path).read_text())["sessions"]
    assert set(rows) == {"kept"} | {f"{name}-{n}" for name in ("n1", "n2", "p1", "p2") for n in range(60)}
    print(None)


def test_killed_writer_leaves_a_whole_registry(tmp_path):
    """A writer killed at any moment leaves a readable file and a free lock.

    Parameters: tmp_path - state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    record(tmp_path, "kept")
    for attempt in range(8):
        writer = start(NATIVE_WRITER, tmp_path, f"k{attempt}", 100_000)
        first = f"k{attempt}-0"
        limit = time.monotonic() + 30
        while sessions.get_session(first, root=tmp_path) is None:
            assert time.monotonic() < limit and writer.poll() is None
        time.sleep(attempt * 0.007)
        writer.send_signal(signal.SIGKILL)
        writer.wait(timeout=10)
        rows = json.loads(sessions.registry_path(tmp_path).read_text())["sessions"]
        assert "kept" in rows and all(f"k{done}-0" in rows for done in range(attempt + 1))
        assert sessions.touch_last_opened("kept", root=tmp_path)
    print(None)


@pytest.mark.parametrize("content", ["", "{", "[]", '{"sessions": '])
def test_damaged_registry_is_reported_and_kept(tmp_path, content):
    """A registry that cannot be read is never replaced by a new one.

    Parameters: tmp_path - state directory; content - damaged document.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} content={content!r}")
    path = sessions.registry_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text(content)
    if content == "[]":
        assert sessions.get_session("any", root=tmp_path) is None
    else:
        with pytest.raises(RuntimeError):
            record(tmp_path, "new")
        with pytest.raises(RuntimeError):
            sessions.get_session("any", root=tmp_path)
    assert path.read_text() == content
    print(None)


def test_reads_and_misses_do_not_write(tmp_path):
    """Reading a row, or changing one that is absent, leaves the file alone.

    Parameters: tmp_path - state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    assert sessions.get_session("none", root=tmp_path / "new") is None
    assert not (tmp_path / "new").exists()
    record(tmp_path, "one", CODEX_AGENT_PROJECT_NAME="old name")
    before = sessions.registry_path(tmp_path).stat()
    assert sessions.get_session("one", root=tmp_path)["launch_env"]["ACC_AGENT_PROJECT_NAME"] == "old name"
    assert sessions.get_session("none", root=tmp_path) is None
    assert sessions.touch_last_opened("none", root=tmp_path) is None
    assert sessions.mark_transfer_source_session("none", root=tmp_path) is False
    assert sessions.restore_failed_transfer_source("none", root=tmp_path) is False
    after = sessions.registry_path(tmp_path).stat()
    assert (before.st_ino, before.st_mtime_ns) == (after.st_ino, after.st_mtime_ns)
    print(None)


def test_note_and_transfer_links_move_and_return(tmp_path):
    """A receiver takes the note and source snapshot; a failed one gives the note back.

    Parameters: tmp_path - state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    record(tmp_path, "source", **{NOTE: "note-1"})
    receiver = record(tmp_path, "receiver", **{NOTE: "note-1", SOURCE: "source"})
    assert receiver["session_tags"] == [sessions.TRANSFER_SESSION_TAG]
    assert receiver["transfer_source"]["id"] == "source" and "summary" not in receiver["transfer_source"]
    assert NOTE not in sessions.get_session("source", root=tmp_path)["launch_env"]
    for _ in range(2):
        assert sessions.mark_transfer_source_session("source", root=tmp_path) is True
    tags = sessions.get_session("source", root=tmp_path)["session_tags"]
    assert tags == [sessions.TRANSFERRED_SOURCE_SESSION_TAG]
    assert sessions.restore_failed_transfer_source("receiver", root=tmp_path) is True
    source = sessions.get_session("source", root=tmp_path)
    assert source["launch_env"] == {NOTE: "note-1"} and source["session_tags"] == []
    assert sessions.get_session("receiver", root=tmp_path)["launch_env"] == {}
    print(None)


def test_delete_keeps_the_receiver_history(tmp_path):
    """Deleting a source refreshes its snapshot in the receiver and leaves other rows.

    Parameters: tmp_path - state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    for name, env in (("source", {}), ("receiver", {SOURCE: "source"}), ("other", {})):
        record(tmp_path, name, **env)
    with sessions.locked_registry(tmp_path) as data:
        data["sessions"]["source"]["runtime_session_id"] = "late-id"
    assert sessions.delete_session("source", root=tmp_path) is True
    assert sessions.delete_session("source", root=tmp_path) is False
    assert {row["id"] for row in sessions.list_sessions(tmp_path)} == {"receiver", "other"}
    assert sessions.get_session("receiver", root=tmp_path)["transfer_source"]["runtime_session_id"] == "late-id"
    print(None)


def test_patch_changes_only_rows_that_still_match(tmp_path):
    """A patch needs its expected values and never replaces a newer sample.

    Parameters: tmp_path - state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    record(tmp_path, "one", CODEX_AGENT_PROJECT_NAME="legacy")
    row = sessions.get_session("one", root=tmp_path)
    patch = {"id": "one", "expected": {"launch_env": row["launch_env"], "missing": None}, "newest": "at",
             "expected_env": {"ACC_AGENT_PROJECT_NAME": "legacy"}}
    assert sessions.patch_sessions([patch | {"set": {"at": 5, "value": "new"}}], tmp_path)[0]["value"] == "new"
    before = sessions.registry_path(tmp_path).read_bytes()
    for refused in ({"set": {"at": 4, "value": "old"}}, {"id": "none", "set": {"at": 9}},
                    {"expected": {"summary": "other"}, "set": {"at": 9}},
                    {"expected_env": {"ACC_AGENT_PROJECT_NAME": "other"}, "set": {"at": 9}}):
        assert sessions.patch_sessions([patch | refused], tmp_path) == []
    assert sessions.registry_path(tmp_path).read_bytes() == before
    print(None)


@pytest.mark.parametrize("command, owned", [
    (["opencode", "--session", "ses_1"], True), (["opencode", "-s=ses_1", "--session", "ses_1"], True),
    (["opencode", "--session=ses_1", "-s", "ses_2"], False), (["opencode", "--session", "--fork"], False),
    (["opencode", "--prompt", "--session", "ses_1"], False), (["opencode", "--", "--session", "ses_1"], False),
])
def test_binding_respects_requested_opencode_conversations(tmp_path, command, owned):
    """A conversation another OpenCode row asked to resume cannot be claimed.

    Parameters: tmp_path - state directory; command - the other row's command; owned - whether it names ses_1.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} command={command} owned={owned}")
    for name, argv in (("other", command), ("own", ["opencode"])):
        sessions.record_session(kind="opencode", project_path="/repo", project_name="repo", summary=name,
                                tmux_name=name, session_id=name, launch_command=argv, root=tmp_path)
    claimed = sessions.claimed_runtime_session_ids("/repo", "opencode", exclude_session_id="own", root=tmp_path)
    assert ("ses_1" in claimed) is owned
    saved = sessions.update_runtime_session_id("own", " ses_1 ", root=tmp_path, require_unclaimed=True)
    assert (saved is None) is owned
    print(None)


def test_legacy_environment_precedence():
    """Backfill renamed fields without replacing supplied values or copying private objects.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    original = object()
    env = {"CODEX_AGENT_PROJECT_NAME": "project", "ACC_DISPLAY": "current",
           "AGENT_COMMAND_CENTER_DISPLAY": "old", "CODEX_AGENT_MODEL": "",
           "AGENT_COMMAND_CENTER_MODEL": original, "ACC_MODEL": None,
           "CODEX_AGENT_NOTE": 0, "AGENT_COMMAND_CENTER_NOTE": "later"}
    result = sessions.normalize_legacy_launch_env(env)
    assert result == {**env, "ACC_AGENT_PROJECT_NAME": "project", "ACC_MODEL": original, "ACC_NOTE": "later"}
    assert "ACC_NOTE" not in env and env["ACC_MODEL"] is None
    assert sessions.normalize_legacy_launch_env(None) == {}
    print(None)


def test_opencode_binding_requires_exact_feature_and_runtime(tmp_path, monkeypatch):
    """Only the corresponding wrapped OpenCode process may publish its native ID.

    Parameters: tmp_path - registry root; monkeypatch - isolate the default state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    for kind in ("codex", "opencode"):
        entry = sessions.record_session(
            kind=kind, session_id=kind, project_path="/repo", project_name="repo",
            summary="test", tmux_name=kind, launch_env={"CODEX_AGENT_FEATURE_KEY": "owner"},
            runtime_session_id="  old  ", pre_launch_runtime_session_id="\tbefore\n",
        )
        assert (entry["runtime_session_id"], entry["pre_launch_runtime_session_id"]) == ("old", "before")
    path = sessions.registry_path(tmp_path)
    before = path.read_bytes()
    for attempt in [
        ("codex", "owner", "ses_A1"), ("opencode", "other", "ses_A1"),
        ("opencode", "", "ses_A1"), ("opencode", "owner", "ses_"),
        ("opencode", "owner", "ses_ä"), ("opencode", "owner", "ses_A1\n"),
    ]:
        assert sessions.bind_opencode_runtime_session(*attempt) is None, attempt
        assert path.read_bytes() == before, attempt
    sessions.bind_opencode_runtime_session("opencode", "owner", "ses_A1")
    row = sessions.get_session("opencode")
    assert row["runtime_session_id"] == row["opencode_hook_session_id"] == "ses_A1"
    assert sessions.update_runtime_session_id("opencode", "ses_B2") is None
    assert sessions.get_session("opencode") == row
    print(None)
