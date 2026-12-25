"""Prompt history checks for sessions that received a transfer."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

import session_prompt_history
import tracker_sessions
from acc_model_status_bar import _session_context_presentation
from test_session_prompt_history_common import _write, _write_vibe_session
from worktree_transfer import build_transfer_prompt

SOURCE_TMUX = "acc-claude-source"


def _handoff(extra: str = "", note: str = "") -> str:
    """Build a real transfer launch prompt.

    Parameters: extra - user instructions; note - original task note.
    Returns: the generated launch prompt.
    """
    print(f"extra={extra} note={note}", file=sys.stderr)
    result = build_transfer_prompt(
        worktree_path="/repo", user_prompt=extra, note_text=note,
        transcript_path="/repo/tmp/transfer-transcript-full-1.md", close_source=True,
    )
    print(result, file=sys.stderr)
    return result


def _source(home: Path) -> dict:
    """Write a two-prompt Vibe conversation and return its registry row.

    Parameters: home - isolated Vibe home.
    Returns: source registry row.
    """
    print(f"home={home}", file=sys.stderr)
    _write_vibe_session(home, "source-1", [
        {"message": {"role": "user", "content": [{"type": "text", "text": "Build it"}]},
         "source": "history", "turn_index": 0},
        {"message": {"role": "assistant", "content": [{"type": "text", "text": "Built"}]},
         "source": "history", "turn_index": 0},
        {"message": {"role": "user", "content": [{"type": "text", "text": "Now test it"}]},
         "source": "history", "turn_index": 1},
    ])
    result = {"id": "source", "kind": "vibe", "runtime_session_id": "source-1",
              "tmux_name": SOURCE_TMUX, "copy_prompt": "Build it",
              "launch_env": {"VIBE_HOME": str(home)}}
    print(result, file=sys.stderr)
    return result


def _receiver(tmp_path: Path, prompt: str, later: tuple[str, ...] = ()) -> dict:
    """Write a Codex receiver transcript and return its registry row.

    Parameters: tmp_path - isolated root; prompt - launch prompt; later - later user prompts.
    Returns: receiver registry row holding a source snapshot.
    """
    print(f"tmp_path={tmp_path} prompt={prompt} later={later}", file=sys.stderr)
    runtime_id = "11111111-2222-3333-4444-555555555555"
    home = tmp_path / "codex"
    records = [{"type": "event_msg", "timestamp": f"2026-12-01T10:0{index}:00Z",
                "payload": {"type": "user_message", "message": text}}
               for index, text in enumerate((prompt, *later))]
    _write(home / "sessions" / "2026" / "12" / "01" / f"rollout-2026-12-01T10-00-00-{runtime_id}.jsonl", records)
    result = {"id": "receiver", "kind": "codex", "runtime_session_id": runtime_id,
              "copy_prompt": prompt, "launch_env": {"CODEX_HOME": str(home)},
              "transfer_source": _source(tmp_path / "vibe")}
    print(result, file=sys.stderr)
    return result


@pytest.mark.parametrize("extra, note, later, expected", [
    ("", "", (), ["Build it", "Now test it"]),
    ("", "a note", (), ["Build it", "Now test it"]),
    ("Fix this.\n\nAnd that.", "a note", (), ["Build it", "Now test it", "Fix this.\n\nAnd that."]),
    ("Fix this", "", ("Thanks",), ["Build it", "Now test it", "Fix this", "Thanks"]),
])
def test_receiver_prompts_inherit_source_and_show_only_extra(tmp_path, extra, note, later, expected):
    """The hover prompts never contain the generated handoff.

    Parameters: tmp_path - isolated root; extra - instructions; note - task note;
        later - later prompts; expected - visible prompts.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} extra={extra} note={note} later={later} expected={expected}", file=sys.stderr)
    entry = _receiver(tmp_path, _handoff(extra, note), later)
    assert session_prompt_history.prompts_for_session(entry) == expected
    context = _session_context_presentation(entry, goal_active=False, refresh_prompt=True)["session_context"]
    assert context["text"] == " ".join(expected[-1].split())
    print(None, file=sys.stderr)


@pytest.mark.parametrize("extra", ["", "Fix this"])
def test_receiver_history_mentions_transfer_separately(tmp_path, extra):
    """F8 history shows inherited turns, a transfer row, then the instructions.

    Parameters: tmp_path - isolated root; extra - optional instructions.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} extra={extra}", file=sys.stderr)
    rows = session_prompt_history.discussion_for_session(_receiver(tmp_path, _handoff(extra)))
    assert [row["text"] for row in rows if row["role"] == "user"] == (
        ["Build it", "Now test it"] + ([extra] if extra else []))
    index = next(i for i, row in enumerate(rows) if row["text"] == "Transferred from Vibe session")
    assert rows[index]["role"] == "work"
    assert rows[index - 1]["text"] == "Now test it"
    assert [row["text"] for row in rows[index + 1:]] == ([extra] if extra else [])
    assert "You MUST continue" not in json.dumps(rows)
    print(None, file=sys.stderr)


def test_chained_transfer_and_missing_source(tmp_path):
    """A second transfer keeps the whole chain; a lost source keeps the mention.

    Parameters: tmp_path - isolated root.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}", file=sys.stderr)
    first = _receiver(tmp_path, _handoff("First extra"))
    second = {"id": "second", "kind": "codex", "copy_prompt": _handoff("Second extra"),
              "launch_env": {"CODEX_HOME": str(tmp_path / "none")}, "transfer_source": first}
    assert session_prompt_history.prompts_for_session(second) == [
        "Build it", "Now test it", "First extra", "Second extra"]
    second.pop("transfer_source")
    assert session_prompt_history.prompts_for_session(second) == ["Second extra"]
    rows = session_prompt_history.discussion_for_session(second)
    assert [(row["role"], row["text"]) for row in rows] == [
        ("work", "Session transferred"), ("user", "Second extra")]
    print(None, file=sys.stderr)


def test_vibe_receiver_context_hides_handoff_and_source_goal(tmp_path):
    """A Vibe receiver previews inherited text without inheriting goal state.

    Parameters: tmp_path - isolated root.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}", file=sys.stderr)
    source = {"id": "source", "kind": "vibe", "copy_prompt": "Goal: ship it", "launch_env": {"VIBE_HOME": str(tmp_path)}}
    entry = {"id": "receiver", "kind": "vibe", "copy_prompt": _handoff(),
             "launch_env": {"VIBE_HOME": str(tmp_path)}, "transfer_source": source}
    assert session_prompt_history.vibe_prompt_context(entry) == (False, "ship it", 0)
    print(None, file=sys.stderr)


def test_registry_keeps_source_after_it_is_closed_and_receiver_rerecorded(tmp_path, monkeypatch):
    """The source row survives closure, late updates and receiver re-recording.

    Parameters: tmp_path - isolated root; monkeypatch - pytest patch fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}", file=sys.stderr)
    common = {"project_path": "/repo", "project_name": "repo", "summary": "s", "root": tmp_path}
    receiver = {**common, "kind": "codex", "tmux_name": "acc-codex-receiver", "session_id": "receiver",
                "launch_env": {tracker_sessions.ACC_TRANSFER_SOURCE_TMUX_ENV: SOURCE_TMUX}}
    tracker_sessions.record_session(**common, kind="claude", tmux_name=SOURCE_TMUX,
                                    session_id="source", copy_prompt="Build it")
    tracker_sessions.record_session(**receiver)
    assert tracker_sessions.get_session("receiver", root=tmp_path)["transfer_source"]["id"] == "source"
    with tracker_sessions.locked_registry(tmp_path) as data:
        data["sessions"]["source"]["runtime_session_id"] = "late-id"
    live = {SOURCE_TMUX}
    monkeypatch.setattr(tracker_sessions, "current_tmux_session_name", lambda: "acc-codex-receiver")
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", live.__contains__)
    monkeypatch.setattr(tracker_sessions, "kill_tmux_session", live.discard)
    assert tracker_sessions.close_transfer_source(root=tmp_path)[0]
    assert tracker_sessions.get_session("source", root=tmp_path) is None
    tracker_sessions.record_session(**receiver)
    saved = tracker_sessions.get_session("receiver", root=tmp_path)["transfer_source"]
    assert (saved["runtime_session_id"], saved["copy_prompt"]) == ("late-id", "Build it")
    print(None, file=sys.stderr)


def test_receiver_inherits_source_launch_images(tmp_path):
    """A source snapshot keeps the pictures attached at launch.

    Parameters: tmp_path - isolated root.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}", file=sys.stderr)
    image = str(tmp_path / "shot.png")
    source = _source(tmp_path / "home") | {"launch_command": ["vibe", "--image", image, "--", "Build it"]}
    entry = _receiver(tmp_path, _handoff("Fix this"))
    entry["launch_env"][tracker_sessions.ACC_TRANSFER_SOURCE_TMUX_ENV] = SOURCE_TMUX
    with tracker_sessions.locked_registry(tmp_path) as data:
        data["sessions"]["source"] = source
    saved = tracker_sessions.record_session(
        kind="codex", project_path="", project_name="", summary="", tmux_name="acc-codex-receiver",
        session_id="receiver", launch_env=entry["launch_env"], root=tmp_path,
    )
    entry["transfer_source"] = saved["transfer_source"]
    records = session_prompt_history.prompt_records_for_session(entry)
    assert records[0][1] == [image]
    assert records[-1] == ("Fix this", [])
    print(None, file=sys.stderr)
