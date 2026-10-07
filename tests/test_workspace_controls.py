"""Public ACC workspace controls exercised with isolated settings."""
import json
import os
import subprocess
from pathlib import Path

import pytest

import acc_workspace_placement as placement

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def settings(tmp_path, monkeypatch):
    """Isolate persisted ACC metadata and the environment override.

    Parameters: tmp_path - temporary directory; monkeypatch - environment fixture.
    Returns: the temporary settings file.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    path = tmp_path / "projects.json"
    monkeypatch.setenv("ACC_PROJECTS_FILE", str(path))
    monkeypatch.delenv("ACC_DEFAULT_WORKSPACE", raising=False)
    empty_notes = tmp_path / "empty-notes.json"
    empty_notes.write_text(json.dumps({"projects": []}))
    monkeypatch.setenv("PHRASE_AUTOMATION_NOTES_FILE", str(empty_notes))
    print(path)
    return path


def cli(*argv):
    """Run the real dispatcher without launching an agent or window.

    Parameters: argv - command arguments.
    Returns: the captured process result.
    """
    print(f"argv={argv}")
    result = subprocess.run([str(ROOT / "scripts/agent-command-center"), *argv],
                            capture_output=True, text=True, env=dict(os.environ))
    print(result)
    return result


def test_default_workspace_cli(settings):
    """Persist workspace choices across separate dispatcher processes.

    Parameters: settings - isolated settings file.
    Returns: None.
    """
    print(f"settings={settings}")
    assert "default_workspace=6" in cli("dws").stdout
    for number in ("1", "10", "4"):
        result = cli("dws", number)
        assert result.returncode == 0, result.stderr
        assert f"default_workspace={number}" in cli("dws").stdout
    print(None)


def test_default_workspace_rejections(settings, known_repo):
    """Reject bad operands without changing an existing selection.

    Parameters: settings - isolated settings file; known_repo - registered repository fixture.
    Returns: None.
    """
    print(f"settings={settings} known_repo={known_repo}")
    assert cli("projects", "add").returncode == 0
    assert cli("dws", "4").returncode == 0
    catalog = json.loads(cli("projects").stdout)
    for argv in (("dws", "0"), ("dws", "-1"), ("dws", "11"), ("dws", "12"),
                 ("dws", "bad"), ("dws", "2", "extra"), ("unknown-workspace-command",)):
        assert cli(*argv).returncode != 0
        assert "default_workspace=4" in cli("dws").stdout
        assert json.loads(cli("projects").stdout) == catalog
    print(None)


def test_default_workspace_environment(settings, monkeypatch):
    """Prefer an explicit environment choice over the persisted default.

    Parameters: settings - isolated settings file; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"settings={settings} monkeypatch={monkeypatch}")
    assert cli("dws", "4").returncode == 0
    monkeypatch.setenv("ACC_DEFAULT_WORKSPACE", "7")
    assert "default_workspace=7" in cli("dws").stdout
    monkeypatch.delenv("ACC_DEFAULT_WORKSPACE")
    assert "default_workspace=4" in cli("dws").stdout
    print(None)


def test_default_placement(settings, tmp_path):
    """Keep explicit assignments and inherit fallback monitor and tile.

    Parameters: settings - isolated settings file; tmp_path - fixture directory.
    Returns: None.
    """
    print(f"settings={settings} tmp_path={tmp_path}")
    assert cli("dws", "4").returncode == 0
    notes = tmp_path / "notes.json"
    notes.write_text(json.dumps({"projects": [{"path": "/projects/demo", "workspace": 2}],
                                 "workspace_placements": {"4": {"monitor": 3, "tile": "left"}}}))
    assert placement.resolve_project_placement("/projects/demo", notes_files=[notes]).workspace == 2
    fallback = placement.resolve_project_placement("/projects/unassigned", notes_files=[notes])
    assert (fallback.workspace, fallback.monitor, fallback.tile) == (4, 3, "left")
    assert placement.resolve_project_placement("/projects/unassigned", notes_files=[]).workspace == 4
    print(None)


def test_default_storage_preserves_metadata(settings):
    """Preserve additive fields and refuse to overwrite corrupt settings.

    Parameters: settings - isolated settings file.
    Returns: None.
    """
    print(f"settings={settings}")
    settings.write_text(json.dumps({"future": {"keep": True}}))
    assert cli("dws", "4").returncode == 0
    assert json.loads(settings.read_text())["future"] == {"keep": True}
    settings.write_text("broken-json")
    assert cli("dws", "3").returncode != 0
    assert settings.read_text() == "broken-json"
    print(None)


@pytest.fixture
def known_repo(settings, tmp_path, monkeypatch):
    """Create a registered Git repository and isolated legacy catalog.

    Parameters: settings - isolated ACC metadata; tmp_path - temporary directory; monkeypatch - environment fixture.
    Returns: the repository and notes catalog paths.
    """
    print(f"settings={settings} tmp_path={tmp_path} monkeypatch={monkeypatch}")
    repo = tmp_path / "registered project"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "--allow-empty", "-qm", "fixture"], check=True)
    notes = tmp_path / "notes.json"
    notes.write_text(json.dumps({"projects": [{"id": "project-one", "name": "Example", "color": [10, 20, 30], "path": str(repo), "workspace": 2, "future": "kept"}], "current_notes": [{"id": "note-one", "text": "untouched"}], "workspace_placements": {"3": {"monitor": 2, "tile": "right"}}}))
    monkeypatch.setenv("PHRASE_AUTOMATION_NOTES_FILE", str(notes))
    monkeypatch.chdir(repo)
    result = (repo, notes)
    print(result)
    return result


def test_repo_workspace_cli(known_repo, monkeypatch, tmp_path):
    """Assign the canonical registered repository from each checkout path.

    Parameters: known_repo - repository/catalog fixture; monkeypatch - directory fixture; tmp_path - worktree parent.
    Returns: None.
    """
    print(f"known_repo={known_repo} monkeypatch={monkeypatch} tmp_path={tmp_path}")
    repo, notes = known_repo
    original = notes.read_bytes()
    assert "workspace=2" in cli("ws").stdout
    assert cli("ws", "3").returncode == 0
    assert "workspace=3" in cli("ws").stdout
    resolved = placement.resolve_project_placement(str(repo), notes_files=[notes])
    assert (resolved.workspace, resolved.monitor, resolved.tile) == (3, 2, "right")
    (repo / "src").mkdir()
    monkeypatch.chdir(repo / "src")
    assert cli("ws", "4").returncode == 0
    monkeypatch.chdir(repo)
    assert "workspace=4" in cli("ws").stdout
    worktree = tmp_path / "arbitrary-linked-checkout"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-qb", "task", str(worktree)], check=True)
    monkeypatch.chdir(worktree)
    assert cli("ws", "5").returncode == 0
    monkeypatch.chdir(repo)
    assert "workspace=5" in cli("ws").stdout
    assert cli("ws", "--clear").returncode == 0
    assert "workspace=6 (default)" in cli("ws").stdout
    assert placement.resolve_project_placement(str(repo), notes_files=[notes]).workspace == 6
    assert notes.read_bytes() == original
    print(None)


def test_repo_workspace_rejections(known_repo, monkeypatch, tmp_path):
    """Keep a populated assignment intact after malformed and unknown inputs.

    Parameters: known_repo - repository/catalog fixture; monkeypatch - directory fixture; tmp_path - unrelated repository parent.
    Returns: None.
    """
    print(f"known_repo={known_repo} monkeypatch={monkeypatch} tmp_path={tmp_path}")
    repo, notes = known_repo
    assert cli("projects", "add").returncode == 0
    assert cli("ws", "3").returncode == 0
    catalog = json.loads(cli("projects").stdout)
    for argv in (("ws", "0"), ("ws", "-1"), ("ws", "11"), ("ws", "12"), ("ws", "bad"), ("ws", "3", "extra"), ("ws", "3", "--clear")):
        assert cli(*argv).returncode != 0
        assert "workspace=3" in cli("ws").stdout
        assert json.loads(cli("projects").stdout) == catalog
    other = tmp_path / "unknown"
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    for directory in (other, tmp_path):
        monkeypatch.chdir(directory)
        result = cli("ws", "4")
        assert result.returncode != 0
        monkeypatch.chdir(repo)
        assert "workspace=3" in cli("ws").stdout
        assert json.loads(cli("projects").stdout) == catalog
    print(None)


def test_project_registration(known_repo, settings, monkeypatch, tmp_path):
    """Adopt legacy ids and register paths with stable project metadata.

    Parameters: known_repo - existing project fixture; settings - shared metadata; monkeypatch - directory fixture; tmp_path - repository parent.
    Returns: None.
    """
    print(f"known_repo={known_repo} settings={settings} monkeypatch={monkeypatch} tmp_path={tmp_path}")
    repo, notes = known_repo
    before = notes.read_bytes()
    rows = json.loads(cli("projects", "list").stdout)
    assert rows[0]["id"] == "project-one"
    assert rows[0]["future"] == "kept"
    assert not settings.exists()
    other = tmp_path / "second repo"
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    result = cli("projects", "add", str(other), "--name", "Second Project", "--color", "1,2,255", "--label", "SP")
    assert result.returncode == 0, result.stderr
    added = json.loads(result.stdout)
    assert (added["name"], added["color"], added["label"]) == ("Second Project", [1, 2, 255], "SP")
    assert added["path"] == str(other)
    assert json.loads(cli("projects", "add", str(other)).stdout)["id"] == added["id"]
    assert json.loads(cli("projects").stdout)[0] == rows[0]
    assert notes.read_bytes() == before
    monkeypatch.chdir(other)
    assert cli("ws", "7").returncode == 0
    assert "workspace=7" in cli("ws").stdout
    print(None)


def test_projects_without_phrase(settings, tmp_path, monkeypatch):
    """Register and place a repository when no Phrase Automation store exists.

    Parameters: settings - shared metadata; tmp_path - repository directory; monkeypatch - environment and cwd fixture.
    Returns: None.
    """
    print(f"settings={settings} tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("PHRASE_AUTOMATION_NOTES_FILE", str(tmp_path / "missing-notes.json"))
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    assert cli("projects", "add").returncode == 0
    assert cli("ws", "7").returncode == 0
    assert placement.resolve_project_placement(str(tmp_path), notes_files=[]).workspace == 7
    assert not (tmp_path / "missing-notes.json").exists()
    print(None)


def test_project_registration_rejections(known_repo, settings, tmp_path):
    """Preserve the complete catalog after each malformed registration.

    Parameters: known_repo - registered repository; settings - metadata file; tmp_path - nonrepository path.
    Returns: None.
    """
    print(f"known_repo={known_repo} settings={settings} tmp_path={tmp_path}")
    repo, notes = known_repo
    assert cli("projects", "add").returncode == 0
    before = json.loads(cli("projects").stdout)
    for argv in (("projects", "add", str(tmp_path / "missing")), ("projects", "add", str(tmp_path)),
                 ("projects", "add", str(repo), "extra"), ("projects", "add", "--name"),
                 ("projects", "add", "--name", " "), ("projects", "add", "--color", "bad,2,3"),
                 ("projects", "add", "--color", "1,2"), ("projects", "add", "--color", "1,2,3,4"),
                 ("projects", "add", "--color=-1,2,3"), ("projects", "add", "--color", "1,2,256"),
                 ("projects", "list", "extra")):
        assert cli(*argv).returncode != 0, argv
        assert json.loads(cli("projects").stdout) == before
    stored = json.loads(settings.read_text())
    stored["projects"] = "broken"
    settings.write_text(json.dumps(stored))
    snapshot = settings.read_bytes()
    assert cli("projects", "add").returncode != 0
    assert settings.read_bytes() == snapshot
    print(None)


def test_project_capacity(settings, tmp_path, monkeypatch):
    """Retain the existing fifty-project capacity without partial writes.

    Parameters: settings - metadata file; tmp_path - repository parent; monkeypatch - current-directory fixture.
    Returns: None.
    """
    print(f"settings={settings} tmp_path={tmp_path} monkeypatch={monkeypatch}")
    rows = [{"id": str(i), "name": str(i), "color": [1, 2, 3]} for i in range(50)]
    settings.write_text(json.dumps({"projects": rows}))
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    assert cli("projects", "add").returncode != 0
    assert json.loads(cli("projects").stdout) == rows
    print(None)


def test_concurrent_registration(settings, tmp_path, monkeypatch):
    """Keep both additions from independent concurrent CLI processes.

    Parameters: settings - metadata file; tmp_path - repository parent; monkeypatch - notes-source fixture.
    Returns: None.
    """
    print(f"settings={settings} tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("PHRASE_AUTOMATION_NOTES_FILE", str(tmp_path / "absent.json"))
    repos = [tmp_path / name for name in ("first", "second")]
    for repo in repos:
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
    processes = [subprocess.Popen([str(ROOT / "scripts/agent-command-center"), "projects", "add", str(repo)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for repo in repos]
    for process in processes:
        out, err = process.communicate(timeout=20)
        assert process.returncode == 0, err
    assert {row["path"] for row in json.loads(cli("projects").stdout)} == {str(repo) for repo in repos}
    print(None)


def test_project_metadata_merge(settings):
    """Preserve concurrent metadata and reject stale edits to the same field.

    Parameters: settings - shared project metadata path.
    Returns: None.
    """
    print(f"settings={settings}")
    import acc_project_registry as shared
    before = [{"id": "one", "name": "Web", "color": [1, 2, 3], "future": "kept"}]
    settings.write_text(json.dumps({"projects": [{**before[0], "label": "NEW"}]}))
    shared.merge_projects(before, [{**before[0], "name": "Renamed"}], legacy=before, source=None)
    assert json.loads(cli("projects").stdout) == [{**before[0], "name": "Renamed", "label": "NEW"}]
    with pytest.raises(ValueError):
        shared.merge_projects(before, [{**before[0], "name": "Stale rename"}], legacy=before, source=None)
    assert json.loads(cli("projects").stdout)[0]["name"] == "Renamed"
    print(None)


def test_catalog_status_maps_update_without_notes(settings):
    """Refresh project workspace and tag maps from independent ACC metadata.

    Parameters: settings - shared project metadata file.
    Returns: None.
    """
    print(f"settings={settings}")
    from acc_model_status_bar import project_maps_for_registry
    row = {"id": "web", "name": "Web", "path": "/projects/web", "color": [1, 2, 3], "label": "WEB"}
    settings.write_text(json.dumps({"projects": [row], "workspace_overrides": {"/projects/web": 3}}))
    assert project_maps_for_registry([]) == ({"/projects/web": 3}, {"/projects/web": "WEB"})
    settings.write_text(json.dumps({"projects": [{**row, "label": "NEW"}], "workspace_overrides": {"/projects/web": 4}}))
    assert project_maps_for_registry([]) == ({"/projects/web": 4}, {"/projects/web": "NEW"})
    print(None)


def test_placement_trace_redacts_credentials(settings, capsys, caplog):
    """Keep provider credentials out of placement diagnostics.

    Parameters: settings - isolated metadata file; capsys - captured output fixture; caplog - captured diagnostic records.
    Returns: None.
    """
    print(f"settings={settings} capsys={capsys} caplog={caplog}")
    caplog.set_level("DEBUG", logger=placement.LOGGER_NAME)
    placement.resolve_project_placement("/projects/absent", launch_env={"OPENROUTER_API_KEY": "credential-sentinel"}, notes_files=[])
    captured = capsys.readouterr()
    assert "credential-sentinel" not in captured.out + captured.err
    assert "credential-sentinel" not in caplog.text
    print(None)
