"""test_acc_model_status_bar checks: roundtrip scenarios (split from tests/test_acc_model_status_bar.py)."""

from __future__ import annotations
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from acc_model_status_bar import PAYLOAD_FILENAME, build_model_status_payload, empty_payload, format_agent_phase_label, git_branch, payload_path, provider_meta, publish_model_status, read_model_status_payload, registered_codex_instance_count, render_plain, write_model_status_payload
from agent_activity_age import format_run_timer

from test_acc_model_status_bar_common import (
    NOW,
    _codex_multi_worktree_rows,
    _notes_document,
    _registry_rows,
    _status_rows,
    _workspace_registry_rows,
    isolate_project_metadata,
)


def test_publish_and_read_round_trip(tmp_path):
    (tmp_path / "codex-instances.json").write_text(
        json.dumps({"instances": [{"id": 1}, {"id": 2}, {"id": 3}]})
    )
    rows = _status_rows()
    rows[-1]["codex_instance"] = "3"
    payload = publish_model_status(
        rows, _registry_rows(), now=NOW, state_dir=tmp_path, home=tmp_path
    )
    written = tmp_path / PAYLOAD_FILENAME

    assert written.exists()
    assert json.loads(written.read_text(encoding="utf-8")) == payload
    assert read_model_status_payload(written)["total_running"] == 1
    assert payload["codex_instance_count"] == 3
    assert payload["providers"][1]["agents"][0]["codex_instance"] == 3
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("with_note_ids", [True, False])
@pytest.mark.parametrize(
    ("session_id", "note_id", "window_id", "pointer"),
    [
        ("session-one", "note-one", 0x11, ["500", "400"]),
        ("session-two", "note-two", 0x22, ["1400", "400"]),
    ],
)
def test_published_menu_identity_selects_exact_window(
    tmp_path, monkeypatch, session_id, note_id, window_id, pointer, with_note_ids
):
    """A written menu row selects its own terminal across workspaces."""
    import acc_window_select
    from acc_window_index import IndexedWindow, publish_window_index
    from agent_status_publisher import AgentStatusEntry

    identities = [
        ("session-one", "note-one", "acc-one"),
        ("session-two", "note-two", "acc-two"),
    ]
    entries = [
        AgentStatusEntry(
            key=agent_note,
            phase="DONE",
            last_activity_at=NOW,
            kind="codex",
            tmux_name=tmux_name,
            note_id=agent_note if with_note_ids else "",
            ready_completed_at=NOW,
        )
        for _session, agent_note, tmux_name in identities
    ]
    registry = [
        {"id": agent_session, "tmux_name": tmux_name, "summary": "Same project"}
        for agent_session, _note, tmux_name in identities
    ]
    publish_model_status(entries, registry, now=NOW, state_dir=tmp_path, home=tmp_path)
    payload = read_model_status_payload(tmp_path / PAYLOAD_FILENAME)
    selected = next(
        agent for agent in payload["providers"][0]["agents"]
        if agent["session_id"] == session_id
    )
    expected_identity = note_id if with_note_ids else selected["tmux_name"]
    assert selected["note_id"] == expected_identity

    publish_window_index(
        [
            IndexedWindow(
                "note-one" if with_note_ids else "acc-one", 1, 0x11, 0, 100, 200, 800, 400
            ),
            IndexedWindow(
                "note-two" if with_note_ids else "acc-two", 1, 0x22, 3, 1000, 200, 800, 400
            ),
        ],
        tmp_path / "outline_window_index.json",
    )
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    calls = []

    def run(argv, **_kwargs):
        calls.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    assert acc_window_select.main(
        ["--note-id", selected["note_id"]],
        which=lambda _name: "/usr/bin/xdotool",
        run=run,
    ) == 0
    assert calls == [
        ["/usr/bin/xdotool", "windowactivate", "--sync", str(window_id)],
        ["/usr/bin/xdotool", "mousemove", "--sync", *pointer],
    ]


def test_payload_without_window_identity_is_not_selectable():
    """An unidentified agent cannot select an unrelated terminal."""
    payload = build_model_status_payload([{"kind": "codex", "phase": "DONE"}], [], now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["note_id"] == ""


def test_read_missing_or_corrupt_payload_returns_empty(tmp_path):
    missing = read_model_status_payload(tmp_path / "nope.json")
    corrupt_path = tmp_path / "bad.json"
    corrupt_path.write_text("{not json", encoding="utf-8")

    assert missing["providers"] == []
    assert read_model_status_payload(corrupt_path)["total_live"] == 0
    assert empty_payload(NOW)["updated_at"] == "2026-08-09T12:00:00+00:00"


def test_payload_path_defaults_to_state_dir(tmp_path):
    assert payload_path(tmp_path) == tmp_path / PAYLOAD_FILENAME


def test_write_payload_is_atomic_and_stable(tmp_path):
    target = tmp_path / "nested" / PAYLOAD_FILENAME
    payload = build_model_status_payload(_status_rows(), _registry_rows(), now=NOW)

    write_model_status_payload(payload, path=target)
    first = target.read_text(encoding="utf-8")
    write_model_status_payload(payload, path=target)

    assert first == target.read_text(encoding="utf-8")


def test_publisher_tick_writes_payload(tmp_path, monkeypatch):
    import agent_status_publisher as publisher

    state = {"agents": {}}
    monkeypatch.setattr(publisher, "build_agent_status_entries", lambda *a, **k: [])
    monkeypatch.setattr(publisher, "apply_outlines_from_entries", lambda *a, **k: None)

    publisher.publish_agent_status_tick(state, [], now=NOW, state_dir=tmp_path, apply_outlines=False)

    assert json.loads((tmp_path / PAYLOAD_FILENAME).read_text(encoding="utf-8"))["providers"] == []


def test_publisher_tick_survives_payload_failure(tmp_path, monkeypatch, caplog):
    import acc_model_status_bar
    import agent_status_publisher as publisher

    def boom(*_args, **_kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(acc_model_status_bar, "publish_model_status", boom)

    publisher.publish_model_status_bar([], [], now=NOW, state_dir=tmp_path)

    assert not (tmp_path / PAYLOAD_FILENAME).exists()
