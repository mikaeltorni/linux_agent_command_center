"""Public Python/native differentials for runtime recovery helpers."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock

import pytest

import acc_native
import acc_runtime_history as history
import opencode_status
import session_worktree

SECOND = 1_000_000_000
BOOT_NS = 1002 * SECOND
OPENCODE_BOOT_NS = 1002 * 1_000_000
ACTIONS = {
    "claude_turn_can_continue": history.claude_turn_can_continue,
    "cline_local_session_exists": history.cline_local_session_exists,
    "vibe_projection_is_subagent": history.vibe_projection_is_subagent,
    "opencode_session_database": history.opencode_session_database,
    "opencode_recovery_turn_state": history.opencode_recovery_turn_state,
}


def invoke(program: str, action: str, **fields: object) -> object:
    """Invoke one helper through Python or its proposed native operation. Parameters: program - python or native; action - helper name; fields - operands. Returns: normalized result."""
    print(f"program={program} action={action} fields={sorted(fields)}", file=sys.stderr)
    if program == "python":
        result = ACTIONS[action](**fields)
    elif action == "claude_turn_can_continue":
        files = session_worktree._claude_session_files(fields["session_id"], fields["claude_home"])
        result = acc_native.call(None, "runtime_recovery", action=action, session_id=fields["session_id"],
            requested_ns=fields["requested_ns"], boot_ns=fields["boot_ns"], files=[str(path) for path in files])
    else:
        native_fields = {key: str(value) if isinstance(value, Path) else value for key, value in fields.items()}
        result = acc_native.call(None, "runtime_recovery", action=action, **native_fields)
        if action == "opencode_recovery_turn_state":
            result = tuple(result)
        elif action == "opencode_session_database":
            result = Path(result)
    print(f"result_type={type(result).__name__}", file=sys.stderr)
    return result


def write_jsonl(path: Path, rows: list[dict]) -> None:
    """Write synthetic JSONL records. Parameters: path - destination; rows - records. Returns: None."""
    print(f"path={path} rows={len(rows)}", file=sys.stderr)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    print(None, file=sys.stderr)


def claude_row(session_id: str, at: float = 1000.0, **changes: object) -> dict:
    """Build one Claude transcript row. Parameters: session_id - owning session; at - epoch seconds; changes - field overrides. Returns: row."""
    print(f"session_id={session_id} at={at} fields={sorted(changes)}", file=sys.stderr)
    result = {"sessionId": session_id, "timestamp": at, "type": "user", "message": {"content": []}}
    result.update(changes)
    print("result=<claude row>", file=sys.stderr)
    return result


def claude_scenario(scenario: str) -> list[dict]:
    """Build one reply/question scenario. Parameters: scenario - synthetic state name. Returns: transcript rows."""
    print(f"scenario={scenario}", file=sys.stderr)
    final = claude_row("session", type="assistant", message={"stop_reason": "end_turn", "content": []})
    question = claude_row("session", type="assistant", message={"content": [
        {"type": "tool_use", "name": "AskUserQuestion", "id": "q"}]})
    answer = claude_row("session", message={"content": [{"type": "tool_result", "tool_use_id": "q"}]})
    scenarios = {
        "open": [], "final": [final],
        "error_final": [claude_row("session", type="assistant", error={"message": "bad"},
            message={"stop_reason": "end_turn", "content": []})],
        "question": [question], "answered": [question, answer],
        "failed_answer": [question, claude_row("session", message={"content": [
            {"type": "tool_result", "tool_use_id": "q", "is_error": True}]})],
        "sidechain": [claude_row("session", type="assistant", isSidechain=True,
            message={"stop_reason": "end_turn", "content": []})],
        "other_session": [claude_row("other", type="assistant", message={"stop_reason": "end_turn", "content": []})],
        "duration_after_final": [final, claude_row("session", at=1000.5, subtype="turn_duration", message={})],
    }
    result = scenarios[scenario]
    print(f"result_rows={len(result)}", file=sys.stderr)
    return result


@pytest.mark.parametrize("program", ["python", "native"])
@pytest.mark.parametrize("kind,expected", [("missing", False), ("multiple", False), ("stem", False),
    ("malformed", True), ("unreadable", False)])
def test_claude_discovery_and_malformed_fallback(program: str, kind: str, expected: bool,
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Preserve discovery count, stem, malformed JSONL and read failures. Parameters: program - invocation kind; kind - discovery case; expected - oracle; tmp_path - isolated root; monkeypatch - discovery patch. Returns: None."""
    print(f"program={program} kind={kind} expected={expected}", file=sys.stderr)
    path = tmp_path / "session.jsonl"
    files = [] if kind == "missing" else [path]
    if kind == "multiple":
        files = [path, tmp_path / "other.jsonl"]
    elif kind == "stem":
        path = tmp_path / "other.jsonl"
        files = [path]
    elif kind == "malformed":
        path.write_text("{", encoding="utf-8")
    discovery = Mock(return_value=files)
    monkeypatch.setattr(session_worktree, "_claude_session_files", discovery)
    result = invoke(program, "claude_turn_can_continue", session_id="session", claude_home=str(tmp_path),
        requested_ns=1000 * SECOND, boot_ns=BOOT_NS)
    assert result is expected
    discovery.assert_called_once_with("session", str(tmp_path))
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
@pytest.mark.parametrize("scenario,expected", [("open", True), ("final", False), ("error_final", True),
    ("question", False), ("answered", True), ("failed_answer", False), ("sidechain", True),
    ("other_session", True), ("duration_after_final", False)])
def test_claude_reply_question_and_sidechain_states(program: str, scenario: str, expected: bool,
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Match final replies, errors, questions, answers and ignored rows. Parameters: program - invocation kind; scenario - transcript state; expected - oracle; tmp_path - isolated root; monkeypatch - discovery patch. Returns: None."""
    print(f"program={program} scenario={scenario} expected={expected}", file=sys.stderr)
    path = tmp_path / "session.jsonl"
    write_jsonl(path, claude_scenario(scenario))
    monkeypatch.setattr(session_worktree, "_claude_session_files", Mock(return_value=[path]))
    result = invoke(program, "claude_turn_can_continue", session_id="session", claude_home=str(tmp_path),
        requested_ns=1000 * SECOND, boot_ns=BOOT_NS)
    assert result is expected
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
@pytest.mark.parametrize("final,requested_offset,boot_offset,expected", [
    (True, 0, 1, False), (True, 1, 2, True), (False, 0, 0, False), (False, 0, 1, True)])
def test_claude_requested_and_boot_nanosecond_cutoffs(program: str, final: bool, requested_offset: int,
    boot_offset: int, expected: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Compare exact requested and boot nanosecond boundaries. Parameters: program - invocation kind; final - use a final reply; requested_offset - requested ns delta; boot_offset - boot ns delta; expected - oracle; tmp_path - isolated root; monkeypatch - discovery patch. Returns: None."""
    print(f"program={program} final={final} requested_offset={requested_offset} boot_offset={boot_offset}", file=sys.stderr)
    path = tmp_path / "session.jsonl"
    row = claude_row("session", type="assistant" if final else "user",
        message={"stop_reason": "end_turn" if final else None, "content": []})
    write_jsonl(path, [row])
    monkeypatch.setattr(session_worktree, "_claude_session_files", Mock(return_value=[path]))
    result = invoke(program, "claude_turn_can_continue", session_id="session", claude_home=str(tmp_path),
        requested_ns=1000 * SECOND + requested_offset, boot_ns=1000 * SECOND + boot_offset)
    assert result is expected
    print(None)


def cline_db(path: Path, row: int | None) -> None:
    """Create one Cline index. Parameters: path - database; row - optional subagent flag. Returns: None."""
    print(f"path={path} row={row}", file=sys.stderr)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE sessions(session_id TEXT, is_subagent INTEGER)")
        if row is not None:
            db.execute("INSERT INTO sessions VALUES ('session', ?)", (row,))
    print(None, file=sys.stderr)


@pytest.mark.parametrize("program", ["python", "native"])
@pytest.mark.parametrize("identity", ["", ".", "..", "a/b", "a\\b"])
def test_cline_rejects_invalid_identities(program: str, identity: str, tmp_path: Path) -> None:
    """Reject empty, traversal and separated Cline identities. Parameters: program - invocation kind; identity - invalid ID; tmp_path - isolated root. Returns: None."""
    print(f"program={program} identity={identity!r}", file=sys.stderr)
    assert invoke(program, "cline_local_session_exists", session_id=identity,
        database=tmp_path / "missing.db", sessions=tmp_path / "sessions") is False
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
@pytest.mark.parametrize("database_kind,manifest_kind,expected", [
    ("top", "missing", True), ("subagent", "valid", False), ("missing", "valid", True),
    ("missing", "wrong", False), ("missing", "subagent", False), ("missing", "parent", False),
    ("missing", "text_bool", False), ("missing", "zero_parent", True), ("malformed", "valid", True),
    ("malformed", "malformed", False)])
def test_cline_database_and_manifest_fallbacks(program: str, database_kind: str, manifest_kind: str,
    expected: bool, tmp_path: Path) -> None:
    """Match index short-circuiting and manifest type/fallback behavior. Parameters: program - invocation kind; database_kind - index state; manifest_kind - manifest state; expected - oracle; tmp_path - isolated root. Returns: None."""
    print(f"program={program} database={database_kind} manifest={manifest_kind} expected={expected}", file=sys.stderr)
    database = tmp_path / "sessions.db"
    if database_kind == "malformed":
        database.write_text("not sqlite", encoding="utf-8")
    else:
        cline_db(database, {"top": 0, "subagent": 1, "missing": None}[database_kind])
    manifest = tmp_path / "sessions" / "session" / "session.json"
    if manifest_kind != "missing":
        manifest.parent.mkdir(parents=True)
        data = {"session_id": "session"}
        if manifest_kind == "wrong":
            data["session_id"] = "other"
        elif manifest_kind == "subagent":
            data["is_subagent"] = True
        elif manifest_kind == "parent":
            data["parent_session_id"] = "parent"
        elif manifest_kind == "text_bool":
            data["is_subagent"] = "false"
        elif manifest_kind == "zero_parent":
            data["parent_session_id"] = 0
        manifest.write_text("{" if manifest_kind == "malformed" else json.dumps(data), encoding="utf-8")
    result = invoke(program, "cline_local_session_exists", session_id="session", database=database,
        sessions=tmp_path / "sessions")
    assert result is expected
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
def test_cline_database_is_read_only(program: str, tmp_path: Path) -> None:
    """Read a read-only Cline index without changing bytes or creating journals. Parameters: program - invocation kind; tmp_path - isolated root. Returns: None."""
    print(f"program={program}", file=sys.stderr)
    database = tmp_path / "sessions.db"
    cline_db(database, 0)
    before = database.read_bytes()
    database.chmod(0o444)
    try:
        assert invoke(program, "cline_local_session_exists", session_id="session", database=database,
            sessions=tmp_path / "sessions") is True
        assert database.read_bytes() == before
        assert not list(tmp_path.glob("sessions.db-*"))
    finally:
        database.chmod(0o644)
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
@pytest.mark.parametrize("data,expected", [
    ({}, False), ({"snapshot": {"session": {"parentSessionId": "parent"}}}, True),
    ({"snapshot": {"session": {"parentSessionId": ""}}}, False),
    ({"snapshot": {"session": {"parentSessionId": 0}}}, False),
    ({"snapshot": {"session": {"parentSessionId": []}}}, False),
    ({"snapshot": {"session": {"parentSessionId": [1]}}}, True),
    ({"snapshot": {"session": {"parentSessionId": {}}}}, False),
    ({"snapshot": {"session": {"parentSessionId": {"x": 1}}}}, True),
    ({"snapshot": []}, False), ([], False)])
def test_vibe_projection_truthiness_and_shapes(program: str, data: object, expected: bool) -> None:
    """Match Python truthiness for nested Vibe parent IDs and malformed shapes. Parameters: program - invocation kind; data - decoded JSON value; expected - oracle. Returns: None."""
    print(f"program={program} expected={expected} data_type={type(data).__name__}", file=sys.stderr)
    assert invoke(program, "vibe_projection_is_subagent", data=data) is expected
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
@pytest.mark.parametrize("configured", ["", "~/custom", "absolute", "~root", "~acc-no-such-user"])
def test_opencode_database_path_expansion(program: str, configured: str, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch) -> None:
    """Match default, absolute, current-user, other-user and unknown-user paths. Parameters: program - invocation kind; configured - data-home form; tmp_path - isolated root; monkeypatch - HOME patch. Returns: None."""
    print(f"program={program} configured={configured}", file=sys.stderr)
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    value = str(tmp_path / "data") if configured == "absolute" else configured
    if configured.startswith("~acc-"):
        with pytest.raises(RuntimeError) as caught:
            invoke(program, "opencode_session_database", data_home=value)
        assert str(caught.value).endswith("Could not determine home directory.")
        print(None)
        return
    result = invoke(program, "opencode_session_database", data_home=value)
    if not configured:
        expected = home / ".local/share/opencode/opencode.db"
    elif configured == "absolute":
        expected = tmp_path / "data/opencode/opencode.db"
    elif configured == "~root":
        expected = Path("/root/opencode/opencode.db")
    elif configured.startswith("~acc-"):
        expected = Path(configured) / "opencode/opencode.db"
    else:
        expected = home / "custom/opencode/opencode.db"
    assert result == expected
    print(None)


def message(identity: str = "reply", role: str = "assistant", created: object = 1000, **fields: object) -> dict:
    """Build one OpenCode message input. Parameters: identity - message ID; role - message role; created - SQLite time value; fields - JSON fields. Returns: message input."""
    print(f"identity={identity} role={role} created_type={type(created).__name__}", file=sys.stderr)
    result = {"id": identity, "session_id": "session", "time_created": created, "role": role}
    result.update(fields)
    print("result=<opencode message>", file=sys.stderr)
    return result


def part(**fields: object) -> dict:
    """Build one OpenCode tool-part input. Parameters: fields - tool/state overrides. Returns: part input."""
    print(f"fields={sorted(fields)}", file=sys.stderr)
    result = {"message_id": "reply", "tool": "search", "status": "completed",
        "providerExecuted": False, "interrupted": False}
    result.update(fields)
    print("result=<opencode part>", file=sys.stderr)
    return result


def create_opencode_db(path: Path, messages: list[dict], parts: list[dict]) -> None:
    """Create an isolated OpenCode message/part database. Parameters: path - database; messages - message inputs; parts - tool inputs. Returns: None."""
    print(f"path={path} messages={len(messages)} parts={len(parts)}", file=sys.stderr)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE message(id TEXT, session_id TEXT, time_created, data TEXT)")
        db.execute("CREATE TABLE part(session_id TEXT, message_id TEXT, data TEXT)")
        for row in messages:
            data = {"role": row["role"]}
            for key in ("parentID", "finish", "completed"):
                if key in row:
                    data[key if key != "completed" else "time"] = row[key] if key != "completed" else {"completed": row[key]}
            if "error" in row:
                data["error"] = {"name": row["error"]}
            db.execute("INSERT INTO message VALUES (?, ?, ?, ?)",
                (row["id"], row["session_id"], row["time_created"], json.dumps(data)))
        for row in parts:
            data = {"type": "tool", "tool": row["tool"],
                "state": {"status": row["status"], "metadata": {"interrupted": row["interrupted"]}},
                "metadata": {"providerExecuted": row["providerExecuted"]}}
            db.execute("INSERT INTO part VALUES ('session', ?, ?)", (row["message_id"], json.dumps(data)))
    print(None, file=sys.stderr)


def opencode_scenario(scenario: str) -> tuple[list[dict], list[dict]]:
    """Build one OpenCode recovery scenario. Parameters: scenario - state name. Returns: messages and tool parts."""
    print(f"scenario={scenario}", file=sys.stderr)
    user = message("turn", "user")
    reply = message()
    reply["parentID"] = "turn"
    messages = [user]
    parts: list[dict] = []
    if scenario == "latest_mismatch":
        messages.append(message("other", "user", 1001))
    elif scenario == "old_user":
        user["time_created"] = 0
    elif scenario == "no_reply":
        pass
    else:
        messages.append(reply)
    if scenario == "final":
        reply["finish"] = "end_turn"
    elif scenario == "error_finish":
        reply["finish"] = "error"
    elif scenario == "tool_calls":
        reply["finish"] = "tool-calls"
    elif scenario.startswith("aborted"):
        reply.update(error="MessageAbortedError", completed=1001)
    elif scenario == "created_real":
        reply["time_created"] = 1000.0
    elif scenario == "question":
        reply["finish"] = "end_turn"
        parts = [part(tool="question", status="pending")]
    elif scenario.startswith("provider"):
        reply.update(finish="end_turn", completed=1001)
        parts = [part(providerExecuted={"provider_executed": True, "provider_pending": False,
            "provider_text": "false"}[scenario])]
    elif scenario.startswith("tool_error"):
        reply.update(finish="end_turn", completed=1001)
        parts = [part(status="error", interrupted=scenario == "tool_error_interrupted")]
    elif scenario == "no_completed":
        reply.update(finish="end_turn", completed=None)
    elif scenario == "unknown_finish":
        reply.update(finish="unknown", completed=1001)
    print(f"result_messages={len(messages)} result_parts={len(parts)}", file=sys.stderr)
    return messages, parts


@pytest.mark.parametrize("program", ["python", "native"])
@pytest.mark.parametrize("scenario,expected", [
    ("latest_mismatch", ("", 0)), ("old_user", ("", 0)), ("no_reply", ("open", 0)),
    ("final", ("open", 0)), ("error_finish", ("", 0)), ("tool_calls", ("open", 0)),
    ("aborted", ("interrupted", 1001 * 1_000_000)), ("aborted_real_completed", ("", 0)),
    ("created_real", ("", 0)), ("question", ("", 0)), ("provider_executed", ("", 0)),
    ("provider_pending", ("open", 0)), ("provider_text", ("", 0)),
    ("tool_error_interrupted", ("", 0)), ("tool_error_clear", ("open", 0)),
    ("no_completed", ("open", 0)), ("unknown_finish", ("open", 0))])
def test_opencode_recovery_states_and_json_types(program: str, scenario: str, expected: tuple[str, int],
    tmp_path: Path) -> None:
    """Match latest-user, reply, tool, abort and exact-type recovery decisions. Parameters: program - invocation kind; scenario - database state; expected - oracle; tmp_path - isolated root. Returns: None."""
    print(f"program={program} scenario={scenario} expected={expected}", file=sys.stderr)
    if scenario == "aborted_real_completed":
        messages, parts = opencode_scenario("aborted")
        messages[1]["completed"] = 1001.0
    else:
        messages, parts = opencode_scenario(scenario)
    path = tmp_path / "opencode.db"
    create_opencode_db(path, messages, parts)
    result = invoke(program, "opencode_recovery_turn_state", path=path, session_id="session",
        turn_id="turn", boot_ns=OPENCODE_BOOT_NS)
    assert result == expected
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
@pytest.mark.parametrize("kind", ["empty", "missing", "malformed", "future_user", "aborted_boot"])
def test_opencode_recovery_empty_malformed_and_boot_cutoffs(program: str, kind: str, tmp_path: Path) -> None:
    """Match empty turns, unreadable databases and exact boot cutoffs. Parameters: program - invocation kind; kind - edge case; tmp_path - isolated root. Returns: None."""
    print(f"program={program} kind={kind}", file=sys.stderr)
    path = tmp_path / "opencode.db"
    turn_id = "" if kind == "empty" else "turn"
    boot_ns = OPENCODE_BOOT_NS
    if kind == "malformed":
        path.write_text("not sqlite", encoding="utf-8")
    elif kind in {"future_user", "aborted_boot"}:
        scenario = "aborted" if kind == "aborted_boot" else "no_reply"
        messages, parts = opencode_scenario(scenario)
        if kind == "future_user":
            messages[0]["time_created"] = 1002
        create_opencode_db(path, messages, parts)
        boot_ns = 1002 * 1_000_000 if kind == "future_user" else 1001 * 1_000_000
    result = invoke(program, "opencode_recovery_turn_state", path=path, session_id="session",
        turn_id=turn_id, boot_ns=boot_ns)
    assert result == ("", 0)
    print(None)


@pytest.mark.parametrize("program", ["python", "native"])
def test_opencode_recovery_database_is_read_only(program: str, tmp_path: Path) -> None:
    """Read OpenCode recovery state without changing a read-only database. Parameters: program - invocation kind; tmp_path - isolated root. Returns: None."""
    print(f"program={program}", file=sys.stderr)
    path = tmp_path / "opencode.db"
    messages, parts = opencode_scenario("final")
    create_opencode_db(path, messages, parts)
    before = path.read_bytes()
    path.chmod(0o444)
    try:
        assert invoke(program, "opencode_recovery_turn_state", path=path, session_id="session",
            turn_id="turn", boot_ns=OPENCODE_BOOT_NS) == ("open", 0)
        assert path.read_bytes() == before
        assert not list(tmp_path.glob("opencode.db-*"))
    finally:
        path.chmod(0o644)
    print(None)


def test_opencode_status_public_native_turn_compatibility(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the existing OpenCode status API on the recovery database path. Parameters: tmp_path - isolated data home; monkeypatch - HOME patch. Returns: None."""
    print(f"tmp_path={tmp_path}", file=sys.stderr)
    monkeypatch.setenv("HOME", str(tmp_path))
    directory = tmp_path / "opencode"
    directory.mkdir()
    with sqlite3.connect(directory / "opencode.db") as db:
        db.execute("CREATE TABLE session_v2(id TEXT PRIMARY KEY, time_busy INTEGER, time_idle INTEGER)")
        db.execute("INSERT INTO session_v2 VALUES ('ses', 1000000, NULL)")
    reg = {"runtime_session_id": "ses", "launch_env": {"XDG_DATA_HOME": str(tmp_path)}, "launch_command": []}
    now = datetime.fromtimestamp(1002, timezone.utc)
    result = opencode_status.native_turn(reg, now)
    assert result == (datetime.fromtimestamp(1000, timezone.utc), None)


@pytest.mark.parametrize("time_busy,time_idle,idle_outcome,tool_part,expected", [
    (1_000, None, None, None, ("open", 0)),
    (1_000, 900, "succeeded", None, ("open", 0)),
    (1_000, 1_001, "interrupted", None, ("interrupted", 1_001 * 1_000_000)),
    (1_000, 1_500, "interrupted", None, ("", 0)),
    (1_000, 1_001, "succeeded", None, ("", 0)),
    (1_000, None, None, ("question", "pending", False), ("", 0)),
    (OPENCODE_BOOT_NS // 1_000_000, None, None, None, ("", 0)),
])
def test_opencode_v2_recovery_turn_state(
    tmp_path: Path, time_busy: int, time_idle: int | None, idle_outcome: str | None,
    tool_part: tuple[str, str, bool] | None, expected: tuple[str, int],
) -> None:
    """Classify OpenCode v2 session_v2/session_message/session_part turns for boot recovery.

    Parameters: tmp_path - isolated database root; time_busy - busy start ms; time_idle - idle end ms;
        idle_outcome - v2 idle outcome; tool_part - optional (name, status, interrupted) tool row;
        expected - expected recovery state and end timestamp in ns.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} time_busy={time_busy} time_idle={time_idle} "
          f"idle_outcome={idle_outcome} tool_part={tool_part} expected={expected}", file=sys.stderr)
    path = tmp_path / "opencode.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE session_v2(id TEXT PRIMARY KEY, time_busy INTEGER, time_idle INTEGER, idle_outcome TEXT)")
        db.execute("CREATE TABLE session_message(id TEXT PRIMARY KEY, session_id TEXT, type TEXT, seq INTEGER, time_created INTEGER, data TEXT)")
        db.execute("CREATE TABLE session_part(message_id TEXT, session_id TEXT, ordinal INTEGER, type TEXT, time_created INTEGER, data TEXT)")
        db.execute("INSERT INTO session_v2 VALUES (?, ?, ?, ?)", ("ses-v2", time_busy, time_idle, idle_outcome))
        db.execute("INSERT INTO session_message VALUES (?, ?, ?, ?, ?, ?)",
                   ("msg-a1", "ses-v2", "assistant", 2, time_busy + 10, json.dumps({"time": {"created": time_busy + 10}})))
        if tool_part is not None:
            name, status, interrupted = tool_part
            db.execute("INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?)",
                       ("msg-a1", "ses-v2", 0, "tool", time_busy + 20, json.dumps({
                           "type": "tool", "name": name,
                           "state": {"status": status, "metadata": {"interrupted": interrupted}},
                       })))
    result = history.opencode_recovery_turn_state(path, "ses-v2", "exec-1", OPENCODE_BOOT_NS)
    assert result == expected
    print(None, file=sys.stderr)
    print(None)
