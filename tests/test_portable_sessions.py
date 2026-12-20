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
