"""Tests for the continue command and the worker of acc-opencode-free."""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import subprocess
import time
from pathlib import Path

from rust_tools import tool_path

NOW = 1_800_000_000.0
PROGRAM = """#!/bin/sh
root=${0%/bin/tmux}
command=$1; name=
for word; do case $previous in -t) name=${word#=}; name=${name%%:*} ;; esac; previous=$word; done
[ -f "$root/panes/$name" ] || exit 1
case $command in
capture-pane) cat "$root/panes/$name" ;;
send-keys) [ ! -f "$root/refuse" ] || exit 1
  for word; do printf '%s\\037' "$word"; done >>"$root/keys"; printf '\\036' >>"$root/keys" ;;
esac
"""
SCHEMA = """
CREATE TABLE session_v2 (id TEXT PRIMARY KEY, model TEXT, time_created INTEGER);
CREATE TABLE session_message (
  id TEXT PRIMARY KEY, session_id TEXT, type TEXT, seq INTEGER,
  time_created INTEGER, time_updated INTEGER, data TEXT
);
"""


def make_db(tmp_path: Path) -> Path:
    """Create a minimal opencode.db with one session and one user message.
    Parameters: tmp_path - pytest fixture.
    Returns: database path.
    """
    print(f"tmp_path={tmp_path}")
    path = tmp_path / "opencode.db"
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    db.execute("INSERT INTO session_v2 (id, model, time_created) VALUES ('ses_1', '{}', 1)")
    db.execute(
        "INSERT INTO session_message (id, session_id, type, seq, time_created, data)"
        " VALUES ('m1', 'ses_1', 'user', 1, 100, ?)",
        (json.dumps({"time": {"created": 100}, "text": "continue this task please"}),),
    )
    db.commit()
    db.close()
    print(path)
    return path


def make_state_dir(tmp_path: Path, rows: list[dict]) -> Path:
    """Write a registry fixture into a fake tracker state dir.
    Parameters: tmp_path - pytest fixture; rows - registry rows.
    Returns: state dir path.
    """
    print(f"tmp_path={tmp_path} rows={len(rows)}")
    state_dir = tmp_path / "tracker-state"
    (state_dir / "sessions").mkdir(parents=True)
    (state_dir / "sessions" / "registry.json").write_text(
        json.dumps({"sessions": {row["tmux_name"]: row for row in rows}})
    )
    print(state_dir)
    return state_dir


ROW = {
    "kind": "opencode",
    "tmux_name": "acc-opencode-abc",
    "runtime_session_id": "ses_1",
}
NAME = ROW["tmux_name"]
DIALOG = "Free limit reached\nYou've used today's free messages. They reset at 2:40 PM."


class FakeTmux:
    """Terminals that exist only as files, beside a private tracker state."""

    def __init__(self, state_dir: Path) -> None:
        """Create the stand-in program.
        Parameters: state_dir - tracker state with a session registry.
        Returns: None.
        """
        print(f"self={type(self).__name__} state_dir={state_dir}")
        self.state, self.root = state_dir, state_dir / "fake-tmux"
        self.env = {**os.environ, "PATH": f"{self.root / 'bin'}:/usr/bin:/bin", "ACC_TRACKER_STATE_DIR": str(state_dir),
                    "ACC_LOG_DIR": str(self.root / "log"), "XDG_STATE_HOME": str(self.root / "xdg")}
        self.env.pop("ACC_OPENCODE_FREE_AUTOCONTINUE", None)
        for name in ("bin", "panes"):
            (self.root / name).mkdir(parents=True)
        program = self.root / "bin/tmux"
        program.write_text(PROGRAM, encoding="utf-8")
        program.chmod(0o755)
        print(None)

    def show(self, panes: dict[str, str]) -> None:
        """Set what each terminal shows.
        Parameters: panes - screen text by session name.
        Returns: None.
        """
        print(f"self={type(self).__name__} panes={panes}")
        for name, text in panes.items():
            (self.root / "panes" / name).write_text(text, encoding="utf-8")
        print(None)

    def check(self, now: float, *options: object) -> list[dict]:
        """Run one check.
        Parameters: now - epoch seconds; options - further arguments.
        Returns: the reported actions.
        """
        print(f"self={type(self).__name__} now={now} options={options}")
        result = json.loads(subprocess.run(
            [str(tool_path("acc-opencode-free")), "continue", "--now", str(now), *map(str, options)],
            env=self.env, capture_output=True, text=True, check=True, timeout=20).stdout)
        print(result)
        return result

    def sent(self) -> list[list[str]]:
        """List the keys sent so far.
        Parameters: none.
        Returns: arguments of each send-keys call.
        """
        print(f"self={type(self).__name__}")
        path = self.root / "keys"
        records = path.read_text(encoding="utf-8").split("\x1e")[:-1] if path.exists() else []
        result = [record.split("\x1f")[:-1] for record in records]
        print(result)
        return result


def lab(tmp_path: Path, pane: str = DIALOG, **shared: float) -> tuple[FakeTmux, Path]:
    """Prepare one blocked session.
    Parameters: tmp_path - pytest fixture; pane - its screen; shared - resets in the published reading.
    Returns: the terminals and the database.
    """
    print(f"tmp_path={tmp_path} pane={pane} shared={shared}")
    tmux = FakeTmux(make_state_dir(tmp_path, [ROW]))
    tmux.show({NAME: pane})
    reading = tmux.root / "xdg/agentic-cli-status/opencode_free.json"
    reading.parent.mkdir(parents=True)
    reading.write_text(json.dumps({"free_tier": True, **shared}), encoding="utf-8")
    result = tmux, make_db(tmp_path)
    print(result)
    return result


def test_sends_once_after_the_reset(tmp_path: Path) -> None:
    """After the reset the blocked pane gets its last prompt once.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    tmux, database = lab(tmp_path, last_reset_at=NOW - 60, resets_at=NOW + 86340)
    assert tmux.check(NOW, "--db", database) == [{"tmux_name": NAME, "resets_at": int(NOW - 60), "sent": True,
                                                  "dry_run": False, "prompt_length": 25}]
    target = ["send-keys", "-t", f"={NAME}:0.0"]
    keys = [[*target, "Escape"], [*target, "-l", "--", "continue this task please"], [*target, "Enter"]]
    assert tmux.sent() == keys
    assert tmux.check(NOW + 5, "--db", database) == []
    assert tmux.sent() == keys
    saved = json.loads((tmux.state / "opencode_free_continue.json").read_text())
    assert saved == {NAME: {"resets_at": int(NOW - 60), "sent_at": NOW}}
    print(None)


def test_leaves_other_situations_alone(tmp_path: Path) -> None:
    """A future or old reset, no dialog, a closed pane and another draft send nothing.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    cases = {
        "future": (DIALOG, {"resets_at": NOW + 3600}),
        "old": (DIALOG, {"resets_at": NOW - 86401}),
        "unknown": (DIALOG, {}),
        "idle": ("Build auto · deepseek · idle composer", {"resets_at": NOW - 60}),
        "draft": (DIALOG + "\n\n┃  my own text\n┃  Build auto · Free\n", {"resets_at": NOW - 60}),
    }
    for case, (pane, shared) in cases.items():
        folder = tmp_path / case
        folder.mkdir()
        tmux, database = lab(folder, pane, **shared)
        assert tmux.check(NOW, "--db", database) == [], case
        assert tmux.sent() == [], case
    tmux, database = lab(tmp_path, resets_at=NOW - 60)
    (tmux.root / "panes" / NAME).unlink()
    assert tmux.check(NOW, "--db", database) == []
    print(None)


def test_dry_run_and_refused_keys_are_not_recorded(tmp_path: Path) -> None:
    """A preview sends nothing, and refused keys are tried again at the next check.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    tmux, database = lab(tmp_path, resets_at=NOW - 60)
    saved = tmux.state / "opencode_free_continue.json"
    action, = tmux.check(NOW, "--dry-run", "--db", database)
    assert action["dry_run"] is True and action["sent"] is False
    assert tmux.sent() == [] and not saved.exists()
    (tmux.root / "refuse").touch()
    assert [action["sent"] for action in tmux.check(NOW, "--db", database)] == [False]
    assert json.loads(saved.read_text()) == {}
    (tmux.root / "refuse").unlink()
    assert [action["sent"] for action in tmux.check(NOW, "--db", database)] == [True]
    print(None)


def test_unwritable_state_never_repeats_the_prompt(tmp_path: Path) -> None:
    """Without a record the prompt is not sent, because every check would repeat it.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    tmux, database = lab(tmp_path, resets_at=NOW - 60)
    (tmux.state / "opencode_free_continue.tmp").mkdir()
    assert [action["sent"] for action in tmux.check(NOW, "--db", database)] == [False]
    assert tmux.sent() == []
    print(None)


def test_session_selected_at_launch_is_used(tmp_path: Path) -> None:
    """Launch options name the conversation until the hook reports it.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    tmux, database = lab(tmp_path, resets_at=NOW - 60)
    cases = [(["--session", "ses_1"], [True]), (["--session=ses_1", "-s", "ses_1"], [True]),
             (["--prompt", "-s", "ses_1"], []), (["-s", "ses_1", "-s", "ses_2"], []), (["--", "-s", "ses_1"], [])]
    for options, expected in cases:
        row = {"kind": "OpenCode", "tmux_name": NAME, "launch_command": ["opencode", *options]}
        (tmux.state / "sessions/registry.json").write_text(json.dumps({"sessions": {NAME: row}}))
        (tmux.state / "opencode_free_continue.json").unlink(missing_ok=True)
        assert [action["sent"] for action in tmux.check(NOW, "--db", database)] == expected, options
    print(None)


def test_worker_publishes_and_continues_until_its_parent_ends(tmp_path: Path) -> None:
    """The background program does both jobs, obeys the switch and stops by itself.
    Parameters: tmp_path - pytest fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    for switch, expected in (("1", 3), ("0", 0)):
        folder = tmp_path / switch
        (folder / "data/opencode").mkdir(parents=True)
        tmux, database = lab(folder)
        refused = int(time.time() * 1000) - 60_000
        with contextlib.closing(sqlite3.connect(database)) as db:
            db.execute("ALTER TABLE session_v2 ADD COLUMN time_busy INTEGER")
            db.execute("ALTER TABLE session_v2 ADD COLUMN time_idle INTEGER")
            db.execute("UPDATE session_v2 SET time_busy=?, time_idle=?", (refused, refused))
            db.execute("INSERT INTO session_message (id, session_id, type, time_created, data) VALUES ('m2', 'ses_1', 'idle', ?, ?)",
                       (refused, json.dumps({"error": {"type": "provider.free-limit", "retryAfterMs": 1000}})))
            db.commit()
        database.rename(folder / "data/opencode/opencode.db")
        published = tmux.root / "xdg/agentic-cli-status/opencode_free.json"
        os.utime(published, (1, 1))
        env = {**tmux.env, "XDG_DATA_HOME": str(folder / "data"), "ACC_OPENCODE_FREE_AUTOCONTINUE": switch}
        pid_file = folder / "pid"
        parent = subprocess.Popen(["/bin/sh", "-c", '"$0" 2>/dev/null & echo $! >"$1"; wait',
                                   str(tool_path("acc-opencode-free")), str(pid_file)], env=env)
        try:
            # The sessions are checked before each publication.
            deadline = time.monotonic() + 10
            while published.stat().st_mtime == 1 and time.monotonic() < deadline:
                time.sleep(0.05)
            assert json.loads(published.read_text())["source"] == "opencode_free_local"
        finally:
            parent.kill()
            parent.wait()
        process = Path("/proc") / pid_file.read_text().strip()
        while process.exists() and "Z" not in (process / "stat").read_text().split()[2] and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not process.exists() or "Z" in (process / "stat").read_text().split()[2]
        assert len(tmux.sent()) == expected
    print(None)
