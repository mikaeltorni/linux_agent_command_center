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
