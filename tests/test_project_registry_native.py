"""Public Python/native differentials for the shared ACC project registry."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

import pytest

import acc_native
import acc_project_registry as registry

ROOT = Path(__file__).resolve().parents[1]
ACTIONS = {
    "path": registry.registry_path,
    "read": registry.read_registry,
    "validate_workspace": registry.validate_workspace,
    "default_workspace": registry.default_workspace,
    "set_default_workspace": registry.set_default_workspace,
    "project_rows": registry.project_rows,
    "save_workspace": registry.save_workspace,
    "repository_root": registry.repository_root,
    "legacy_project_rows": registry.legacy_project_rows,
    "repository_workspace": registry.repository_workspace,
    "validate_projects": registry.validate_projects,
    "validate_color": registry.validate_color,
    "catalog_source": registry.catalog_source,
    "register_project": registry.register_project,
    "merge_projects": registry.merge_projects,
}


def invoke(program: str, action: str, **fields: object) -> object:
    """Invoke one public registry action through Python or the proposed native operation.

    Parameters: program - python or native; action - public operation name; fields - operation operands.
    Returns: the operation result, or the caller's exception.
    """
    print(f"program={program} action={action} fields={sorted(fields)}", file=sys.stderr)
    if program == "native":
        result = acc_native.call(None, "project_registry", action=action, **fields)
    else:
        result = ACTIONS[action](**fields)
    if action == "path":
        result = str(result)
    print(f"result_type={type(result).__name__}", file=sys.stderr)
    return result


def project_row(identity: str, name: str, path: Path, workspace: int = 2) -> dict:
    """Build one synthetic valid project row.

    Parameters: identity - stable ID; name - display name; path - project path; workspace - optional workspace.
    Returns: a project dictionary.
    """
    print(f"identity={identity} name={name} path={path} workspace={workspace}", file=sys.stderr)
    result = {"id": identity, "name": name, "color": [1, 2, 3], "path": str(path), "workspace": workspace}
    print("result=<project row>", file=sys.stderr)
    return result


def save_override(program: str, root: Path, index: int) -> object:
    """Save one distinct workspace override for the locked-write concurrency check.

    Parameters: program - python or native; root - isolated directory; index - override number.
    Returns: the save result.
    """
    print(f"program={program} root={root} index={index}", file=sys.stderr)
    result = invoke(
        program,
        "save_workspace",
        project_path=str(root / f"repo-{index}"),
        workspace=index % 10 + 1,
    )
    print(f"result_type={type(result).__name__}", file=sys.stderr)
    return result


def cli(root: Path, *words: str) -> subprocess.CompletedProcess:
    """Run the public ACC dispatcher with isolated metadata and home directories.

    Parameters: root - isolated directory; words - CLI operands.
    Returns: the completed process.
    """
    print(f"root={root} words={words}", file=sys.stderr)
    env = dict(os.environ)
    env.update({
        "HOME": str(root),
        "ACC_PROJECTS_FILE": str(root / "projects.json"),
        "ACC_LOG_DIR": str(root / "log"),
        "KBW_NOTES_FILE": str(root / "notes.json"),
    })
    result = subprocess.run(
        [str(ROOT / "scripts/agent-command-center"), *words],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    print(f"status={result.returncode}", file=sys.stderr)
    return result


@pytest.fixture
def registry_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate the shared registry and its environment overrides.

    Parameters: tmp_path - isolated directory; monkeypatch - environment fixture.
    Returns: the registry path.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}", file=sys.stderr)
    path = tmp_path / "projects.json"
    monkeypatch.setenv("ACC_PROJECTS_FILE", str(path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("KBW_NOTES_FILE", str(tmp_path / "notes.json"))
    monkeypatch.delenv("ACC_DEFAULT_WORKSPACE", raising=False)
    print(path, file=sys.stderr)
    return path


@pytest.mark.parametrize("program", ["python", "native"])
def test_read_registry_missing_and_unknown_fields(program: str, registry_file: Path) -> None:
    """Read missing and populated documents without discarding unknown fields.

    Parameters: program - python or native; registry_file - isolated registry path.
    Returns: None.
    """
    print(f"program={program} registry_file={registry_file}", file=sys.stderr)
    assert invoke(program, "read") == {}
    document = {"future": [1, {"enabled": True}], "text": "Café"}
    registry_file.write_text(json.dumps(document), encoding="utf-8")
    assert invoke(program, "read") == document
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
@pytest.mark.parametrize(
    "source_kind, expected_ids",
    [("other", ["added", "removed"]), ("owner", ["shared", "added"])],
)
def test_project_rows_honors_source_isolation(
    program: str,
    source_kind: str,
    expected_ids: list[str],
    registry_file: Path,
    tmp_path: Path,
) -> None:
    """Keep unrelated notes catalogs out and merge only the owning catalog.

    Parameters: program - python or native; source_kind - owning or unrelated source;
        expected_ids - expected ordered IDs; registry_file - isolated registry; tmp_path - fixture root.
    Returns: None.
    """
    print(f"program={program} source_kind={source_kind} expected_ids={expected_ids}", file=sys.stderr)
    owner = tmp_path / "owner.json"
    other = tmp_path / "other.json"
    shared = project_row("shared", "Shared", tmp_path / "shared")
    added = project_row("added", "Added", tmp_path / "added")
    added["future"] = "kept"
    removed = project_row("removed", "Removed", tmp_path / "removed")
    legacy = [added, removed]
    registry_file.write_text(json.dumps({
        "notes_source": str(owner),
        "projects": [shared],
        "removed_projects": ["removed"],
    }), encoding="utf-8")
    source = str(owner if source_kind == "owner" else other)
    result = invoke(program, "project_rows", legacy=legacy, source=source)
    expected = [shared, added] if source_kind == "owner" else legacy
    assert [row["id"] for row in result] == expected_ids
    assert result == expected
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
@pytest.mark.parametrize(
    "value, valid",
    [(False, False), (True, False), (1, True), (1.0, False), ("2", False),
     (0, False), (10, True), (11, False), (None, False)],
)
def test_workspace_validation_requires_exact_integers(
    program: str,
    value: object,
    valid: bool,
) -> None:
    """Reject booleans, floats, strings and out-of-range workspaces exactly.

    Parameters: program - python or native; value - proposed workspace; valid - whether accepted.
    Returns: None.
    """
    print(f"program={program} value={value!r} valid={valid}", file=sys.stderr)
    if valid:
        assert invoke(program, "validate_workspace", workspace=value) == value
    else:
        with pytest.raises((ValueError, RuntimeError)) as caught:
            invoke(program, "validate_workspace", workspace=value)
        assert str(caught.value).endswith("workspace must be an integer from 1 through 10")
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
@pytest.mark.parametrize(
    "color, valid",
    [([1, 2, 3], True), ([True, 2, 3], False), ([1.0, 2, 3], False),
     ([1, 2], False), ([1, 2, 256], False), ("1,2,3", False)],
)
def test_color_validation_requires_exact_integer_channels(
    program: str,
    color: object,
    valid: bool,
) -> None:
    """Accept only three exact integer channels in the supported range.

    Parameters: program - python or native; color - proposed channels; valid - whether accepted.
    Returns: None.
    """
    print(f"program={program} color={color!r} valid={valid}", file=sys.stderr)
    if valid:
        assert invoke(program, "validate_color", color=color) is None
    else:
        with pytest.raises((ValueError, RuntimeError)) as caught:
            invoke(program, "validate_color", color=color)
        assert str(caught.value).endswith("color must contain three integer channels from 0 through 255")
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
def test_project_rows_rejects_boolean_workspace_override(program: str, registry_file: Path, tmp_path: Path) -> None:
    """Reject a boolean persisted override instead of treating it as workspace one.

    Parameters: program - python or native; registry_file - isolated registry; tmp_path - fixture root.
    Returns: None.
    """
    print(f"program={program} registry_file={registry_file}", file=sys.stderr)
    row = project_row("one", "One", tmp_path / "one")
    registry_file.write_text(json.dumps({
        "projects": [row],
        "workspace_overrides": {str(tmp_path / "one"): True},
    }), encoding="utf-8")
    with pytest.raises((ValueError, RuntimeError)) as caught:
        invoke(program, "project_rows", legacy=[], source=None)
    assert str(caught.value).endswith("workspace must be an integer from 1 through 10")
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
def test_locked_write_preserves_atomic_format_and_unknown_fields(program: str, registry_file: Path, tmp_path: Path) -> None:
    """Write indented UTF-8 JSON atomically while retaining unknown fields and mode.

    Parameters: program - python or native; registry_file - isolated registry; tmp_path - fixture root.
    Returns: None.
    """
    print(f"program={program} registry_file={registry_file}", file=sys.stderr)
    registry_file.write_text('{"future":{"text":"Café","flag":true},"default_workspace":2,"projects":[]}', encoding="utf-8")
    assert invoke(program, "set_default_workspace", workspace=4) == 4
    expected = {"future": {"text": "Café", "flag": True}, "default_workspace": 4, "projects": []}
    assert json.loads(registry_file.read_text(encoding="utf-8")) == expected
    assert registry_file.read_text(encoding="utf-8") == json.dumps(expected, ensure_ascii=False, indent=2) + "\n"
    assert stat.S_IMODE(registry_file.stat().st_mode) == 0o600
    assert {path.name for path in tmp_path.iterdir()} == {"projects.json", "projects.json.lock"}
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
def test_rejected_locked_write_leaves_bytes_unchanged(program: str, registry_file: Path) -> None:
    """Reject an invalid write before replacing the existing document.

    Parameters: program - python or native; registry_file - isolated registry.
    Returns: None.
    """
    print(f"program={program} registry_file={registry_file}", file=sys.stderr)
    registry_file.write_text('{"future":"kept","default_workspace":3}', encoding="utf-8")
    before = registry_file.read_bytes()
    with pytest.raises((ValueError, RuntimeError)) as caught:
        invoke(program, "set_default_workspace", workspace=True)
    assert str(caught.value).endswith("workspace must be an integer from 1 through 10")
    assert registry_file.read_bytes() == before
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
def test_concurrent_locked_writes_do_not_lose_updates(program: str, registry_file: Path, tmp_path: Path) -> None:
    """Serialize independent writers so every workspace override survives.

    Parameters: program - python or native; registry_file - isolated registry; tmp_path - fixture root.
    Returns: None.
    """
    print(f"program={program} registry_file={registry_file}", file=sys.stderr)
    registry_file.write_text("{}", encoding="utf-8")
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(partial(save_override, program, tmp_path), range(12)))
    overrides = json.loads(registry_file.read_text(encoding="utf-8"))["workspace_overrides"]
    assert overrides == {str(tmp_path / f"repo-{index}"): index % 10 + 1 for index in range(12)}
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
def test_three_way_merge_preserves_concurrent_fields_order_and_unknowns(
    program: str,
    registry_file: Path,
    tmp_path: Path,
) -> None:
    """Apply requested edits without replacing concurrent fields or metadata.

    Parameters: program - python or native; registry_file - isolated registry; tmp_path - fixture root.
    Returns: None.
    """
    print(f"program={program} registry_file={registry_file}", file=sys.stderr)
    first = project_row("one", "Web", tmp_path / "one")
    first["future"] = "kept"
    second = project_row("two", "Second", tmp_path / "two")
    before = [first, second]
    current = [{**first, "label": "NEW"}, {**second, "workspace": 4}]
    after = [{**second, "name": "Second renamed"}, {**first, "name": "Renamed"}]
    registry_file.write_text(json.dumps({"future": {"nested": True}, "projects": current}), encoding="utf-8")
    result = invoke(program, "merge_projects", before=before, after=after, legacy=before, source=None)
    expected = [
        {**second, "name": "Second renamed", "workspace": 4},
        {**first, "name": "Renamed", "label": "NEW"},
    ]
    assert result == expected
    document = json.loads(registry_file.read_text(encoding="utf-8"))
    assert document["projects"] == expected
    assert document["future"] == {"nested": True}
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
def test_three_way_merge_rejects_stale_same_field_edit(program: str, registry_file: Path, tmp_path: Path) -> None:
    """Reject a stale edit to a field changed concurrently and preserve the file.

    Parameters: program - python or native; registry_file - isolated registry; tmp_path - fixture root.
    Returns: None.
    """
    print(f"program={program} registry_file={registry_file}", file=sys.stderr)
    before = [project_row("one", "Web", tmp_path / "one")]
    current = [{**before[0], "name": "Concurrent", "label": "NEW"}]
    registry_file.write_text(json.dumps({"projects": current}), encoding="utf-8")
    snapshot = registry_file.read_bytes()
    with pytest.raises((ValueError, RuntimeError)) as caught:
        invoke(
            program,
            "merge_projects",
            before=before,
            after=[{**before[0], "name": "Stale"}],
            legacy=before,
            source=None,
        )
    assert str(caught.value).endswith("project changed concurrently; reopen the project menu")
    assert registry_file.read_bytes() == snapshot
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
def test_three_way_merge_updates_removed_ids(program: str, registry_file: Path, tmp_path: Path) -> None:
    """Add deleted IDs and forget reactivated IDs in the removal tombstones.

    Parameters: program - python or native; registry_file - isolated registry; tmp_path - fixture root.
    Returns: None.
    """
    print(f"program={program} registry_file={registry_file}", file=sys.stderr)
    keep = project_row("keep", "Keep", tmp_path / "keep")
    delete = project_row("delete", "Delete", tmp_path / "delete")
    reactivate = project_row("reactivate", "Reactivate", tmp_path / "reactivate")
    before = [keep, delete, reactivate]
    after = [keep, reactivate]
    registry_file.write_text(json.dumps({
        "projects": before,
        "removed_projects": ["reactivate", "old"],
    }), encoding="utf-8")
    result = invoke(program, "merge_projects", before=before, after=after, legacy=before, source=None)
    assert result == after
    document = json.loads(registry_file.read_text(encoding="utf-8"))
    assert document["removed_projects"] == ["delete", "old"]
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
def test_merge_from_unrelated_notes_source_is_a_no_op(program: str, registry_file: Path, tmp_path: Path) -> None:
    """Return the requested rows without adopting an unrelated notes catalog.

    Parameters: program - python or native; registry_file - isolated registry; tmp_path - fixture root.
    Returns: None.
    """
    print(f"program={program} registry_file={registry_file}", file=sys.stderr)
    owner = tmp_path / "owner.json"
    other = tmp_path / "other.json"
    before = [project_row("one", "Web", tmp_path / "one")]
    after = [{**before[0], "name": "Other edit"}]
    original = {"notes_source": str(owner), "projects": before, "future": "kept"}
    registry_file.write_text(json.dumps(original), encoding="utf-8")
    result = invoke(program, "merge_projects", before=before, after=after, legacy=before, source=str(other))
    assert result == after
    assert json.loads(registry_file.read_text(encoding="utf-8")) == original
    print(None)


def test_cli_workspace_behavior_and_rejections(registry_file: Path, tmp_path: Path) -> None:
    """Preserve public CLI output, persistence and rejection behavior.

    Parameters: registry_file - isolated registry; tmp_path - isolated CLI home.
    Returns: None.
    """
    print(f"registry_file={registry_file} tmp_path={tmp_path}", file=sys.stderr)
    registry_file.write_text('{"future":"kept"}', encoding="utf-8")
    shown = cli(tmp_path, "dws")
    assert shown.returncode == 0 and shown.stdout == "default_workspace=6\n"
    changed = cli(tmp_path, "dws", "4")
    assert changed.returncode == 0 and changed.stdout == "default_workspace=4\n"
    expected = {"future": "kept", "default_workspace": 4}
    assert registry_file.read_text(encoding="utf-8") == json.dumps(expected, ensure_ascii=False, indent=2) + "\n"
    snapshot = registry_file.read_bytes()
    for words in (("dws", "0"), ("dws", "true"), ("dws", "2", "extra")):
        rejected = cli(tmp_path, *words)
        assert rejected.returncode != 0
        assert registry_file.read_bytes() == snapshot
    listed = cli(tmp_path, "projects")
    assert listed.returncode == 0 and json.loads(listed.stdout) == []
    print(None)
