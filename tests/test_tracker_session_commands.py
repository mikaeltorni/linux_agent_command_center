"""Public checks for native session registry commands."""

import json

import pytest

from test_tracker_commands import run


@pytest.mark.parametrize("program", ["standalone", "python"])
def test_sessions_list(tmp_path, program):
    """Print empty and descending TSV session lists with optional plain mode.
    Parameters: tmp_path - isolated tracker root; program - public tracker entrypoint.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program}")
    empty = run(tmp_path, "sessions", "list", program=program)
    assert empty.returncode == 0 and empty.stdout == "No agent sessions recorded yet.\n"
    plain_empty = run(tmp_path, "sessions", "list", "--plain", program=program)
    assert plain_empty.returncode == 0 and plain_empty.stdout == ""
    rows = {
        "a": {"id": "a", "summary": "Older", "project_path": "/repo/a", "last_opened_at": "2026-01-01T00:00:00+00:00",
              "kind": "codex", "tmux_name": "acc-a"},
        "b": {"id": "b", "summary": "Newer", "project_path": "/repo/b", "last_opened_at": "2026-02-01T00:00:00+00:00",
              "kind": "vibe", "tmux_name": "acc-b"},
    }
    registry = tmp_path / "sessions/registry.json"
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({"sessions": rows}))
    expected = (
        "Newer\t/repo/b\t2026-02-01T00:00:00+00:00\tvibe\tacc-b\tb\n"
        "Older\t/repo/a\t2026-01-01T00:00:00+00:00\tcodex\tacc-a\ta\n"
    )
    for options in ([], ["--plain"]):
        result = run(tmp_path, "sessions", "list", *options, program=program)
        assert result.returncode == 0, result.stderr
        assert result.stdout == expected
    assert run(tmp_path, "sessions", "list", "extra", program=program).returncode == 2
    print(None)


@pytest.mark.parametrize("program", ["standalone", "python"])
@pytest.mark.parametrize("field", ["summary", "project_path", "last_opened_at", "kind", "tmux_name", "id"])
@pytest.mark.parametrize("value,expected", [([], ""), ({}, ""), (["repo"], "['repo']"), ({"name": "repo"}, "{'name': 'repo'}")])
def test_sessions_list_plain_python_field_values(tmp_path, program, field, value, expected):
    """Render every plain field like Python str(value or "") for containers.
    Parameters: tmp_path - isolated tracker root; program - public tracker entrypoint; field - TSV field to replace; value - container fixture; expected - Python field text.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program} field={field} value={value!r} expected={expected!r}")
    row = {
        "id": "x", "summary": "Summary", "project_path": "/repo", "last_opened_at": "2026-01-01",
        "kind": "codex", "tmux_name": "acc-x",
    }
    row[field] = value
    registry = tmp_path / "sessions/registry.json"
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({"sessions": {"registry-key": row}}))
    fields = ["summary", "project_path", "last_opened_at", "kind", "tmux_name", "id"]
    expected_fields = ["Summary", "/repo", "2026-01-01", "codex", "acc-x", "x"]
    expected_fields[fields.index(field)] = expected
    result = run(tmp_path, "sessions", "list", "--plain", program=program)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "\t".join(expected_fields) + "\n"
    print(None)


@pytest.mark.parametrize("program", ["standalone", "python"])
@pytest.mark.parametrize("field", ["summary", "project_path", "last_opened_at", "kind", "tmux_name", "id"])
@pytest.mark.parametrize("encoded", [
    pytest.param(json.dumps(["a'b", 'a"b', 'a\'"b', "a\\b", "a\nb", "a\rb", "a\tb", "\x01"]), id="nested-quotes-backslashes-control"),
    pytest.param(json.dumps({"\u200b'": ["\u200b", "\u2028", "\u2029", "\u0085", "\u00a0", "\ue000", "\ufeff", "\u2ebf0", "\u1c89", "\U000e0001", "😀"]}), id="non-printable-unicode"),
    pytest.param(json.dumps([None, True, False, [], {}, ["x"], {"k": None}, {"empty": []}]), id="nested-scalars-and-empty-containers"),
    pytest.param(json.dumps([1.0, 1e15, 1e16, 1e20, 1e-4, 1e-5, 1e-6, 1.2345678901234567, -0.0]), id="nested-floats"),
    pytest.param("[1E20,1e20,1E-5,1e-5,1e+05,1e-06,1.0e0,-0.0]", id="raw-nested-exponents"),
    pytest.param("1E20", id="raw-positive-exponent"),
    pytest.param("1e-5", id="raw-negative-exponent"),
    pytest.param("1e+05", id="raw-positive-exponent-decimal"),
    pytest.param("1.0e0", id="raw-decimal-exponent"),
    pytest.param("-0", id="raw-integer-negative-zero"),
    pytest.param("[-0]", id="raw-nested-integer-negative-zero"),
    pytest.param("-0.0", id="raw-negative-zero"),
    pytest.param("123456789012345678901234567890", id="raw-large-integer"),
])
def test_sessions_list_plain_python_native_literals(tmp_path, program, field, encoded):
    """Differentially render raw JSON values using Python str(value or "").
    Parameters: tmp_path - isolated tracker root; program - public tracker entrypoint; field - TSV field to replace; encoded - raw JSON value fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program} field={field} encoded={encoded!r}")
    row = {
        "id": "x", "summary": "Summary", "project_path": "/repo", "last_opened_at": "2026-01-01",
        "kind": "codex", "tmux_name": "acc-x", field: "@@SESSION_VALUE@@",
    }
    registry = tmp_path / "sessions/registry.json"
    registry.parent.mkdir(parents=True)
    document = json.dumps({"sessions": {"registry-key": row}})
    registry.write_text(document.replace('"@@SESSION_VALUE@@"', encoded))
    value = json.loads(encoded)
    fields = ["summary", "project_path", "last_opened_at", "kind", "tmux_name", "id"]
    expected_fields = ["Summary", "/repo", "2026-01-01", "codex", "acc-x", "x"]
    expected_fields[fields.index(field)] = str(value or "")
    result = run(tmp_path, "sessions", "list", "--plain", program=program)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "\t".join(expected_fields) + "\n"
    print(None)


@pytest.mark.parametrize("version,message", [
    ("", "ACC_PYTHON_UNICODE_VERSION must be set"),
    ("17.0.0", "unsupported ACC_PYTHON_UNICODE_VERSION"),
])
def test_sessions_list_plain_version_input_errors(tmp_path, version, message):
    """Reject missing and unknown Unicode versions when containers need a table.
    Parameters: tmp_path - isolated tracker root; version - explicit or empty version input; message - expected error text.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} version={version!r} message={message!r}")
    row = {
        "id": "x", "summary": ["\u200b"], "project_path": "/repo", "last_opened_at": "2026-01-01",
        "kind": "codex", "tmux_name": "acc-x",
    }
    registry = tmp_path / "sessions/registry.json"
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({"sessions": {"registry-key": row}}))
    result = run(
        tmp_path, "sessions", "list", "--plain", program="standalone",
        env_overrides={"ACC_PYTHON_UNICODE_VERSION": version},
    )
    assert result.returncode == 1
    assert result.stdout == ""
    assert message in result.stderr
    print(None)


def test_sessions_list_plain_scalar_rows_need_no_version(tmp_path):
    """Preserve ordinary scalar output without selecting a Unicode table.
    Parameters: tmp_path - isolated tracker root.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    row = {
        "id": "x", "summary": "Summary", "project_path": "/repo", "last_opened_at": "2026-01-01",
        "kind": "codex", "tmux_name": "acc-x",
    }
    registry = tmp_path / "sessions/registry.json"
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({"sessions": {"registry-key": row}}))
    result = run(
        tmp_path, "sessions", "list", "--plain", program="standalone",
        env_overrides={"ACC_PYTHON_UNICODE_VERSION": ""},
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "Summary\t/repo\t2026-01-01\tcodex\tacc-x\tx\n"
    print(None)
