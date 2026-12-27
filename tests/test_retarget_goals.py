"""Native goal records follow the exact conversation through account switches."""

import sqlite3
from contextlib import closing

import pytest

import tracker_sessions as sessions
from codex_account_tools import create_instance, run_instance_command


SCHEMA = """
CREATE TABLE _sqlx_migrations (
    version BIGINT PRIMARY KEY, description TEXT NOT NULL,
    installed_on TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    success BOOLEAN NOT NULL, checksum BLOB NOT NULL, execution_time BIGINT NOT NULL
);
INSERT INTO _sqlx_migrations VALUES (1, 'thread goals', '2026-10-16', 1, X'01', 12);
CREATE TABLE thread_goals (
    thread_id TEXT PRIMARY KEY NOT NULL, goal_id TEXT NOT NULL,
    objective TEXT NOT NULL, status TEXT NOT NULL,
    token_budget INTEGER, tokens_used INTEGER NOT NULL DEFAULT 0,
    time_used_seconds INTEGER NOT NULL DEFAULT 0,
    created_at_ms INTEGER NOT NULL, updated_at_ms INTEGER NOT NULL
);
CREATE TABLE thread_goal_continuation_deferrals (
    thread_id TEXT PRIMARY KEY NOT NULL REFERENCES thread_goals(thread_id) ON DELETE CASCADE
);
"""
THREAD = "01a1412b-b273-7d53-afe8-435d0521fe0b"


def seed_goal(home, status="active"):
    """Create native SQLite state with independently specified goal fields.
    Parameters: home - isolated account home; status - native goal status.
    Returns: the inserted goal tuple.
    """
    print(f"home={home} status={status}")
    home.mkdir(parents=True, exist_ok=True)
    row = (THREAD, "original-goal", "Finish the prompt repair", status,
           900000, 314663, 3506, 1792143419894, 1792146926204)
    with closing(sqlite3.connect(home / "goals_1.sqlite")) as db, db:
        db.executescript(SCHEMA)
        db.execute("INSERT INTO thread_goals VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", row)
        db.execute("INSERT INTO thread_goal_continuation_deferrals VALUES (?)", (THREAD,))
        db.execute("INSERT INTO thread_goals SELECT 'unrelated', goal_id, objective, status, "
                   "token_budget, tokens_used, time_used_seconds, created_at_ms, updated_at_ms "
                   "FROM thread_goals WHERE thread_id = ?", (THREAD,))
    print(row)
    return row


def read_goal(home, thread_id=THREAD):
    """Read a native goal through SQLite as Codex does on resume.
    Parameters: home - account home; thread_id - native conversation id.
    Returns: the stored goal tuple, or None.
    """
    print(f"home={home} thread_id={thread_id}")
    path = home / "goals_1.sqlite"
    if not path.exists():
        print(None)
        return None
    with closing(sqlite3.connect(path)) as db:
        result = db.execute("SELECT * FROM thread_goals WHERE thread_id = ?", (thread_id,)).fetchone()
    print(result)
    return result


@pytest.fixture
def account_session(tmp_path, monkeypatch):
    """Seed a wrapped conversation and a second isolated account.
    Parameters: tmp_path - test directory; monkeypatch - isolated environment fixture.
    Returns: source home, target home and registered session.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("HOME", str(tmp_path))
    target = create_instance(open_login=False)
    source = tmp_path / ".codex"
    transcript = source / "sessions" / f"rollout-{THREAD}.jsonl"
    transcript.parent.mkdir(parents=True, exist_ok=True)
    transcript.write_text('{}\n')
    entry = sessions.record_session(
        kind="codex", project_path=str(tmp_path), project_name="test",
        summary="Prompt testing harness", tmux_name="acc-codex-test",
        launch_env={"CODEX_HOME": str(source), "ACC_CODEX_INSTANCE": "1"},
        runtime_session_id=THREAD,
    )
    result = source, tmp_path / ".codex-account-2", entry
    assert target["home"] == str(result[1])
    print(result)
    return result


@pytest.mark.parametrize("status", ["active", "paused", "blocked", "usage_limited", "budget_limited", "complete"])
@pytest.mark.parametrize("existing_target", [False, True])
def test_retarget_preserves_native_goal_before_reload(account_session, status, existing_target):
    """Preserve identity, budget, counters, status and deferral before interruption.
    Parameters: account_session - isolated homes and session; status - goal status;
        existing_target - whether the destination already contains goals.
    Returns: None.
    """
    print(f"account_session={account_session} status={status} existing_target={existing_target}")
    source, target, entry = account_session
    expected = seed_goal(source, status)
    if existing_target:
        seed_goal(target, "complete")
    reloads = []

    def reload(session_id):
        """Observe native goal state at the resume boundary.
        Parameters: session_id - registered conversation being resumed.
        Returns: True after assertions pass.
        """
        print(f"session_id={session_id}")
        assert read_goal(target) == expected
        reloads.append(session_id)
        print(True)
        return True

    assert run_instance_command(["retarget", "2", "--session", entry["id"]], reload_session_fn=reload) == 0
    assert reloads == [entry["id"]]
    assert read_goal(source) == expected
    assert bool(read_goal(target, "unrelated")) == existing_target
    with closing(sqlite3.connect(target / "goals_1.sqlite")) as db:
        assert db.execute("SELECT * FROM thread_goal_continuation_deferrals").fetchall() == [(THREAD,)]
        assert db.execute("SELECT checksum FROM _sqlx_migrations").fetchall() == [(b"\x01",)]
    assert not (source / "goals_1.sqlite").samefile(target / "goals_1.sqlite")
    assert sessions.get_session(entry["id"])["runtime_session_id"] == THREAD
    print(None)


def test_round_trip_replaces_stale_goal_and_preserves_deletion(account_session):
    """Use current source state on every switch instead of resurrecting stale goals.
    Parameters: account_session - isolated homes and registered conversation.
    Returns: None.
    """
    print(f"account_session={account_session}")
    source, target, entry = account_session
    expected = seed_goal(source)
    assert run_instance_command(["retarget", "2", "--session", entry["id"], "--no-reload"]) == 0
    assert read_goal(target) == expected
    with closing(sqlite3.connect(target / "goals_1.sqlite")) as db, db:
        db.execute("UPDATE thread_goals SET status='complete', tokens_used=400000 WHERE thread_id=?", (THREAD,))
        db.execute("DELETE FROM thread_goal_continuation_deferrals")
    expected = expected[:3] + ("complete", expected[4], 400000) + expected[6:]
    assert run_instance_command(["retarget", "1", "--session", entry["id"], "--no-reload"]) == 0
    assert read_goal(source) == expected
    with closing(sqlite3.connect(source / "goals_1.sqlite")) as db, db:
        assert db.execute("SELECT * FROM thread_goal_continuation_deferrals").fetchall() == []
        db.execute("DELETE FROM thread_goals WHERE thread_id=?", (THREAD,))
    assert run_instance_command(["retarget", "2", "--session", entry["id"], "--no-reload"]) == 0
    assert read_goal(target) is None
    assert read_goal(target, "unrelated") is None
    assert read_goal(source, "unrelated") is not None
    print(None)


@pytest.mark.parametrize("damage", ["corrupt", "schema"])
def test_goal_transfer_failure_leaves_running_session_unchanged(account_session, damage):
    """Reject unreadable or incompatible goal stores before resuming the pane.
    Parameters: account_session - isolated homes and session; damage - destination defect.
    Returns: None.
    """
    print(f"account_session={account_session} damage={damage}")
    source, target, entry = account_session
    expected = seed_goal(source)
    path = target / "goals_1.sqlite"
    if damage == "corrupt":
        path.write_bytes(b"not a sqlite database")
    else:
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE thread_goals (thread_id TEXT PRIMARY KEY)")
    before = path.read_bytes()
    assert run_instance_command(
        ["retarget", "2", "--session", entry["id"]],
        reload_session_fn=lambda _sid: pytest.fail("must validate before reload"),
    ) == 2
    assert sessions.get_session(entry["id"]) == entry
    assert read_goal(source) == expected
    assert path.read_bytes() == before
    print(None)


def test_committed_wal_goal_is_transferred(account_session):
    """Read committed WAL updates without copying database files or sidecars.
    Parameters: account_session - isolated homes and registered conversation.
    Returns: None.
    """
    print(f"account_session={account_session}")
    source, target, entry = account_session
    expected = seed_goal(source)
    with closing(sqlite3.connect(source / "goals_1.sqlite")) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("UPDATE thread_goals SET tokens_used=500000 WHERE thread_id=?", (THREAD,))
        db.commit()
        expected = expected[:5] + (500000,) + expected[6:]
        assert run_instance_command(["retarget", "2", "--session", entry["id"], "--no-reload"]) == 0
        assert read_goal(target) == expected
    print(None)


@pytest.mark.parametrize("source_store", [False, True])
def test_no_goal_does_not_resurrect_destination_goal(account_session, source_store):
    """Keep absence authoritative with or without a source database.
    Parameters: account_session - isolated homes and session; source_store - initialize source store.
    Returns: None.
    """
    print(f"account_session={account_session} source_store={source_store}")
    source, target, entry = account_session
    if source_store:
        seed_goal(source)
        with closing(sqlite3.connect(source / "goals_1.sqlite")) as db, db:
            db.execute("DELETE FROM thread_goal_continuation_deferrals")
            db.execute("DELETE FROM thread_goals WHERE thread_id=?", (THREAD,))
    seed_goal(target)
    unrelated = read_goal(target, "unrelated")
    assert run_instance_command(["retarget", "2", "--session", entry["id"], "--no-reload"]) == 0
    assert read_goal(target) is None
    assert read_goal(target, "unrelated") == unrelated
    print(None)


def test_unbudgeted_goal_same_account_and_failed_reload(account_session):
    """Keep null budgets and existing source state across no-op and failed reloads.
    Parameters: account_session - isolated homes and registered conversation.
    Returns: None.
    """
    print(f"account_session={account_session}")
    source, target, entry = account_session
    expected = seed_goal(source)
    with closing(sqlite3.connect(source / "goals_1.sqlite")) as db, db:
        db.execute("UPDATE thread_goals SET token_budget=NULL WHERE thread_id=?", (THREAD,))
    expected = expected[:4] + (None,) + expected[5:]
    assert run_instance_command(["retarget", "1", "--session", entry["id"], "--no-reload"]) == 0
    assert read_goal(source) == expected
    assert run_instance_command(
        ["retarget", "2", "--session", entry["id"]], reload_session_fn=lambda _sid: False,
    ) == 2
    assert sessions.get_session(entry["id"]) == entry
    assert read_goal(source) == expected
    assert read_goal(target) == expected
    print(None)


def test_retarget_keeps_failover_settings_on_source_account(account_session):
    """Do not publish CX1's old schedule on CX2 after a manual switch.

    Parameters: account_session - isolated homes and registered session.
    Returns: None.
    """
    print(f"account_session={account_session}")
    _, _, entry = account_session
    fields = {"codex_failover_target": 3, "cli_failover_on_5h": True,
              "codex_failover_forever": True, "codex_failover_off": True}
    with sessions.locked_registry() as registry:
        registry["sessions"][entry["id"]].update(fields)
    original = sessions.get_session(entry["id"])
    command = ["retarget", "2", "--session", entry["id"]]
    assert run_instance_command(command, reload_session_fn=lambda _: False) == 2
    assert sessions.get_session(entry["id"]) == original
    assert run_instance_command(command, reload_session_fn=lambda _: True) == 0
    moved = sessions.get_session(entry["id"])
    assert moved["launch_env"]["ACC_CODEX_INSTANCE"] == "2"
    assert moved["runtime_session_id"] == THREAD
    assert fields.keys().isdisjoint(moved)
    print(None)


@pytest.mark.parametrize("case", ["unsafe-id", "changed-id", "broken-link"])
def test_retarget_rejects_unconfirmed_rollout(account_session, case):
    """Reject ambiguous rollout paths before copying any native goal.
    Parameters: account_session - isolated homes and saved conversation; case - conflicting input.
    Returns: None.
    """
    print(f"account_session=<redacted> case={case}")
    source, target, entry = account_session
    seed_goal(source)
    destination = target / "sessions" / f"rollout-{THREAD}.jsonl"
    if case == "unsafe-id":
        sessions.patch_sessions([{"id": entry["id"], "set": {"runtime_session_id": "../thread"}}])
    if case == "broken-link":
        destination.parent.mkdir(exist_ok=True, parents=True)
        destination.symlink_to(target / "missing")
    before = sessions.get_session(entry["id"])
    with pytest.raises(ValueError):
        sessions.update_session_codex_home(
            entry["id"], home=str(target), instance_id=2,
            expected_runtime_id="changed" if case == "changed-id" else None,
        )
    assert sessions.get_session(entry["id"]) == before
    assert destination.is_symlink() == (case == "broken-link")
    assert not destination.exists()
    assert not (target / "goals_1.sqlite").exists()
    print(None)
