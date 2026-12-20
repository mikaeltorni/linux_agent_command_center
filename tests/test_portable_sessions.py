"""Public console transfer checks with isolated homes."""
import json
import sqlite3
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from portable_sessions import export_sessions


@pytest.fixture
def console(tmp_path, monkeypatch):
    """Populate only synthetic provider data.
    Parameters: tmp_path - isolated home, monkeypatch - environment overrides.
    Returns: tracker root and registry.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}", file=sys.stderr)
    monkeypatch.setenv("HOME", str(tmp_path))
    root = tmp_path / "tracker"
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(root))
    registry = root / "sessions/registry.json"
    registry.parent.mkdir(parents=True)
    rows = {}
    for kind, name in {
        "codex": ".codex-account-2/sessions/2026/rollout-demo-r1.jsonl",
        "claude": ".claude/projects/-project/r1.jsonl",
        "grok": ".grok/sessions/project/r1/updates.jsonl",
        "vibe": ".vibe/logs/session/unified/r1/chunks/demo.json",
        "cline": ".cline/data/sessions/r1/r1.messages.json",
        "antigravity": ".gemini/antigravity-cli/conversations/r1.db",
        "opencode": ".local/share/opencode/opencode.db",
    }.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if kind == "opencode":
            with sqlite3.connect(path) as db:
                db.executescript("""
                    CREATE TABLE project(id TEXT PRIMARY KEY, worktree TEXT);
                    INSERT INTO project VALUES ('demo', '/project');
                    CREATE TABLE session(id TEXT PRIMARY KEY, project_id TEXT);
                    INSERT INTO session VALUES ('r1','demo'), ('other','demo');
                    CREATE TABLE message(id TEXT PRIMARY KEY, session_id TEXT, data TEXT);
                    INSERT INTO message VALUES ('m','r1','hello'), ('x','other','private');
                    CREATE TABLE part(id TEXT PRIMARY KEY, session_id TEXT);
                    INSERT INTO part VALUES ('p','r1');
                """)
        else:
            path.write_text("demo")
        env = {"API_KEY": "private", "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note"}
        if kind == "codex":
            env["CODEX_HOME"] = str(tmp_path / ".codex-account-2")
        rows[kind] = dict(id=kind, kind=kind, runtime_session_id="r1", launch_env=env,
                          project_path=str(tmp_path / "projects/demo"), launch_command=["private"])
    registry.write_text(json.dumps({"sessions": rows}))
    (tmp_path / ".codex-account-2/auth.json").write_text("private")
    (tmp_path / ".claude/projects/-project/other.jsonl").write_text("private")
    result = root, registry
    print(result, file=sys.stderr)
    return result


def test_export(console):
    """Export provider history without unrelated conversations or account state.
    Parameters: console - isolated tracker paths.
    Returns: None
    """
    print(f"console={console}", file=sys.stderr)
    root, registry = console
    target = root / "export.zip"
    export_sessions(target)
    with zipfile.ZipFile(target) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert set(manifest["sessions"]) == set(json.loads(registry.read_text())["sessions"])
        assert manifest["sessions"]["codex"]["launch_env"]["PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID"] == "note"
        assert len(archive.namelist()) == 8
        assert all(b"private" not in archive.read(name) for name in archive.namelist())
        assert json.loads(archive.read("opencode.json"))["message"][0]["data"] == "hello"
        assert archive.read(".codex-account-2/sessions/2026/rollout-demo-r1.jsonl") == b"demo"
    with pytest.raises(FileExistsError):
        export_sessions(target)
    print(None, file=sys.stderr)


def test_versions(console, capsys):
    """Reject future formats and stale installations, flag compatible revisions.
    Parameters: console - isolated tracker paths, capsys - captured diagnostics.
    Returns: None
    """
    print(f"console={console} capsys={capsys}", file=sys.stderr)
    from portable_version import require_version, require_current

    root, _ = console
    target = root / "version.zip"
    export_sessions(target)
    with zipfile.ZipFile(target) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["format"] == 1 and manifest["revision"]
    require_version(dict(manifest, revision="different"))
    assert "pull" in capsys.readouterr().err.lower()
    with pytest.raises(ValueError, match="pull"):
        require_version(dict(manifest, format=2))
    (root / "scripts").mkdir()
    (root / "scripts/portable_version.py").write_text("newer")
    with pytest.raises(ValueError, match="Stale"):
        require_current(root)
    print(None, file=sys.stderr)


def test_usb_insertion(console, monkeypatch):
    """Cover mounted USB inheritance, duplicate polling and reattachment.
    Parameters: console - isolated tracker paths, monkeypatch - simulated device inventory.
    Returns: None
    """
    print(f"console={console} monkeypatch={monkeypatch}", file=sys.stderr)
    import portable_usb as usb

    root, _ = console
    drive = root / "stick"
    drive.mkdir()
    disk = {"tran": "usb", "children": [{"mountpoints": [None]}]}
    monkeypatch.setattr(usb, "devices", lambda: [disk])
    monkeypatch.setattr(usb, "mount_id", lambda path: "1")
    assert usb.poll(set()) == set()
    disk["children"][0]["mountpoints"] = [str(drive)]
    disk["tran"] = "nvme"
    assert usb.poll(set()) == set()
    disk["tran"] = "usb"
    seen = usb.poll(set())
    assert seen and usb.poll(seen) == seen
    saves = list(drive.glob("*.acc"))
    assert len(saves) == 1 and not zipfile.is_zipfile(saves[0])
    assert not list(drive.glob("*.tmp"))
    assert (root / "transfer.key").stat().st_mode & 0o777 == 0o600
    monkeypatch.setattr(usb, "mount_id", lambda path: "2")
    usb.poll(seen)
    assert len(list(drive.glob("*.acc"))) == 2
    print(None, file=sys.stderr)


@pytest.fixture
def dispatcher(console):
    """Load the real dispatcher against an isolated registry.
    Parameters: console - temporary tracker paths.
    Returns: dispatcher module.
    """
    print(f"console={console}", file=sys.stderr)
    from importlib.machinery import SourceFileLoader
    from importlib.util import module_from_spec, spec_from_loader
    loader = SourceFileLoader("transfer_tracker", str(Path(__file__).resolve().parents[1] / "scripts/codex-agent-tracker"))
    tracker = module_from_spec(spec_from_loader(loader.name, loader))
    sys.modules[loader.name] = tracker
    loader.exec_module(tracker)
    print(tracker, file=sys.stderr)
    return tracker


@pytest.mark.parametrize("command", ["save", "load"])
def test_mounted_commands(dispatcher, monkeypatch, capsys, command):
    """Require a mounted USB stick and expose both operations in help.
    Parameters: dispatcher - ACC module, monkeypatch - device stub, capsys - output, command - CLI name.
    Returns: None
    """
    print(f"dispatcher={dispatcher} monkeypatch={monkeypatch} capsys={capsys} command={command}", file=sys.stderr)
    import portable_usb
    monkeypatch.setattr(portable_usb, "devices", lambda: [])
    assert dispatcher.main([command]) == 1
    assert "mounted USB" in capsys.readouterr().err
    with pytest.raises(SystemExit) as error:
        dispatcher.main([command, "unexpected"])
    assert error.value.code == 2
    for topic in ([], ["env"], [command]):
        assert dispatcher.main(["help", *topic]) == 0
        text = capsys.readouterr().out
        assert command in text and "USB" in text, topic
    print(None, file=sys.stderr)


def test_console_roundtrip(dispatcher, console, monkeypatch, capsys):
    """Move a single encrypted save to a second user's home and resume by ID.
    Parameters: dispatcher - ACC module, console - fixture state, monkeypatch - simulated volume, capsys - terminal.
    Returns: None
    """
    print(f"dispatcher={dispatcher} console={console} monkeypatch={monkeypatch} capsys={capsys}", file=sys.stderr)
    import portable_usb
    import tracker_sessions
    import getpass

    root, _ = console
    drive = root / "stick"
    drive.mkdir()
    monkeypatch.setattr(portable_usb, "mounted", lambda: {(drive, "1")})
    monkeypatch.setattr(portable_usb, "mount_id", lambda path: "1")
    assert dispatcher.main(["load"]) == 1
    assert "No ACC saves" in capsys.readouterr().err
    assert dispatcher.main(["save"]) == 0
    code = (root / "transfer.key").read_text().strip()
    assert code not in str(capsys.readouterr())
    destination = root.parent / "other-user"
    monkeypatch.setenv("HOME", str(destination))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(destination / "state"))
    db = destination / ".local/share/opencode/opencode.db"
    db.parent.mkdir(parents=True)
    with sqlite3.connect(db) as local:
        local.executescript("""
            CREATE TABLE project(id TEXT PRIMARY KEY, worktree TEXT);
            CREATE TABLE session(id TEXT PRIMARY KEY, project_id TEXT);
            CREATE TABLE message(id TEXT PRIMARY KEY, session_id TEXT, data TEXT);
            CREATE TABLE part(id TEXT PRIMARY KEY, session_id TEXT);
        """)
    registry = destination / "state/sessions/registry.json"
    monkeypatch.setattr(getpass, "getpass", lambda prompt: "wrong")
    assert dispatcher.main(["load"]) == 1
    assert not registry.exists()
    monkeypatch.setattr(getpass, "getpass", lambda prompt: code)
    assert dispatcher.main(["load"]) == 0
    rows = json.loads(registry.read_text())["sessions"]
    assert len(rows) == 7
    row = rows["codex"]
    assert row["project_path"] == str(destination / "projects/demo")
    assert row["launch_env"]["CODEX_HOME"] == str(destination / ".codex-account-2")
    assert tracker_sessions.build_restore_command(row, runtime_session_id="r1")[-2:] == ["resume", "r1"]
    assert (destination / ".codex-account-2/sessions/2026/rollout-demo-r1.jsonl").read_text() == "demo"
    with sqlite3.connect(db) as local:
        assert local.execute("SELECT data FROM message").fetchall() == [("hello",)]
    print(None, file=sys.stderr)


def test_pick_snapshot(dispatcher, console, monkeypatch, capsys):
    """Select a historical save by UTC order, ignoring filesystem timestamps.
    Parameters: dispatcher - ACC module, console - fixture state, monkeypatch - inputs, capsys - terminal.
    Returns: None
    """
    print(f"dispatcher={dispatcher} console={console} monkeypatch={monkeypatch} capsys={capsys}", file=sys.stderr)
    import portable_usb

    root, registry = console
    drive = root / "stick"
    drive.mkdir()
    monkeypatch.setattr(portable_usb, "mounted", lambda: {(drive, "1")})
    monkeypatch.setattr(portable_usb, "mount_id", lambda path: "1")
    rows = json.loads(registry.read_text())["sessions"]
    for title in ("older", "newer"):
        registry.write_text(json.dumps({"sessions": {"codex": dict(rows["codex"], summary=title)}}))
        assert dispatcher.main(["save"]) == 0
    older, newer = sorted(drive.glob("*.acc"))
    older.touch()
    (drive / "ACC-fake.acc").write_text("ignore")
    registry.write_text('{"sessions": {}}')
    for answer in ("", "x", "0", "3", "2"):
        capsys.readouterr()
        monkeypatch.setattr("builtins.input", lambda prompt: answer)
        assert dispatcher.main(["load"]) == (0 if answer == "2" else 1), answer
        text = capsys.readouterr().out
        assert text.index(newer.name) < text.index(older.name)
        assert "ACC-fake" not in text
        local = json.loads(registry.read_text())["sessions"]
        if answer == "2":
            assert local["codex"]["summary"] == "older"
            backups = list((root / "backups/transfers").glob("*/incoming.acc"))
            assert len(backups) == 1 and backups[0].read_bytes() == older.read_bytes()
            assert json.loads(backups[0].with_name("registry.json").read_text()) == {"sessions": {}}
            assert backups[0].parent.stat().st_mode & 0o777 == 0o700
        else:
            assert local == {}
    print(None, file=sys.stderr)
