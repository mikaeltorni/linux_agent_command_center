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
    assert "default_workspace=unassigned" in cli("dws").stdout
    for number in ("1", "10", "4"):
        result = cli("dws", number)
        assert result.returncode == 0, result.stderr
        assert f"default_workspace={number}" in cli("dws").stdout
    print(None)


def test_default_workspace_rejections(settings):
    """Reject bad operands without changing an existing selection.

    Parameters: settings - isolated settings file.
    Returns: None.
    """
    print(f"settings={settings}")
    assert cli("dws", "4").returncode == 0
    for argv in (("dws", "0"), ("dws", "-1"), ("dws", "11"), ("dws", "12"),
                 ("dws", "bad"), ("dws", "2", "extra"), ("unknown-workspace-command",)):
        assert cli(*argv).returncode != 0
        assert "default_workspace=4" in cli("dws").stdout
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
