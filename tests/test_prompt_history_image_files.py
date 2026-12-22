"""Exercise viewable image files returned by the public prompt-history JSON command."""

import base64
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
DATA = base64.b64encode(PNG).decode()


def _history(tmp_path: Path, entry: dict) -> dict:
    """Run the public JSON command for one registered session.

    Parameters: tmp_path - isolated state root; entry - session row without an id.
    Returns: decoded prompt-history payload.
    """
    print(f"tmp_path={tmp_path} kind={entry.get('kind')}")
    state = tmp_path / "state"
    (state / "sessions").mkdir(parents=True, exist_ok=True)
    (state / "sessions/registry.json").write_text(json.dumps({"sessions": {"one": {"id": "one", **entry}}}))
    executable = Path(__file__).resolve().parents[1] / "scripts/codex-agent-tracker"
    response = subprocess.run(
        [sys.executable, str(executable), "prompt-history", "--session-id", "one", "--json"],
        env={**os.environ, "ACC_TRACKER_STATE_DIR": str(state)}, capture_output=True, text=True,
    )
    assert response.returncode == 0, response.stderr
    result = json.loads(response.stdout)
    print(f"prompts={len(result['prompts'])}")
    return result


def _lines(path: Path, records: list[dict]) -> None:
    """Write one JSONL transcript.

    Parameters: path - transcript destination; records - native records.
    Returns: None.
    """
    print(f"path={path} records={len(records)}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(record) + "\n" for record in records))
    print(None)


def _session(tmp_path: Path, case: str) -> dict:
    """Create one native session whose first prompt has one image and second has none.

    Parameters: tmp_path - isolated provider root; case - transcript storage format.
    Returns: registry row for the session.
    """
    print(f"tmp_path={tmp_path} case={case}")
    home, image = tmp_path / "home", tmp_path / "shot.png"
    image.write_bytes(PNG)
    url = f"data:image/png;base64,{DATA}"
    kind, env = case.split("-")[0], {}
    if kind == "claude":
        env = {"CLAUDE_CONFIG_DIR": str(home)}
        block = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": DATA}}
        _lines(home / "projects/repo/run-1.jsonl", [
            {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": "look"}, block]}},
            {"type": "user", "message": {"role": "user", "content": "next"}}])
    elif kind == "codex":
        env = {"CODEX_HOME": str(home)}
        parts = [{"type": "input_text", "text": "look"}, {"type": "input_image", "image_url": url}]
        response = [{"type": "response_item", "payload": {"type": "message", "role": "user", "content": content}}
                    for content in (parts, [{"type": "input_text", "text": "next"}])]
        missing = str(tmp_path / "deleted-clipboard.png")
        event = [{"type": "event_msg", "payload": {"type": "user_message", "message": "look", "local_images": [
            missing if case == "codex-deleted" else str(image)]}},
            {"type": "event_msg", "payload": {"type": "user_message", "message": "next"}}]
        objective = json.dumps(f"look\n\nReferenced image files:\n- [Image #1]: {image}")
        goal = [{"type": "response_item", "payload": {
            "type": "message", "role": "user",
            "content": [{"type": "input_text", "text": "<codex_internal_context source=\"user_goal\">\n"
                         f"User set the goal: {objective}\n</codex_internal_context>"}],
            "internal_chat_message_metadata_passthrough": {"content_item_kinds": ["user.goal"]}}}]
        records = {"codex-response": response, "codex-event": event, "codex-goal": goal + event[1:],
                   "codex-deleted": [response[0], event[0], response[1], event[1]]}[case]
        _lines(home / "sessions/rollout-run-1.jsonl", records)
    elif kind == "grok":
        env = {"GROK_HOME": str(home)}
        def chunk(index: int, content: dict) -> dict:
            """Build one streamed user chunk.

            Parameters: index - prompt number; content - native content block.
            Returns: Grok update record.
            """
            print(f"index={index} type={content['type']}")
            result = {"params": {"update": {"sessionUpdate": "user_message_chunk", "content": content,
                                            "_meta": {"promptIndex": index}}}}
            print("record")
            return result
        _lines(home / "sessions/repo/run-1/updates.jsonl", [
            chunk(0, {"type": "text", "text": "look"}),
            chunk(0, {"type": "image", "data": DATA, "mimeType": "image/png"}),
            chunk(1, {"type": "text", "text": "next"})])
    elif kind == "vibe":
        env = {"VIBE_HOME": str(home)}
        for index, content in enumerate(([{"type": "text", "text": "look"}, {"type": "resource", "resource": {
                "blob": DATA, "mimeType": "image/png", "uri": "file:///gone.png"}}], [{"type": "text", "text": "next"}])):
            _lines(home / f"logs/session/unified/run-1/chunks/{index}.json", [
                {"source": "history", "turn_index": index, "message": {"role": "user", "content": content}}])
    elif kind == "cline":
        env = {"CLINE_HOME": str(home)}
        _lines(home / "data/sessions/run-1/run-1.messages.json", [{"messages": [
            {"role": "user", "content": [{"type": "text", "text": "look"},
                                         {"type": "image", "data": DATA, "mediaType": "image/png"}]},
            {"role": "user", "content": "next"}]}])
    elif kind == "antigravity":
        env = {"ANTIGRAVITY_HOME": str(home)}
        _lines(home / "brain/run-1/.system_generated/logs/transcript_full.jsonl", [
            {"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": f"<USER_REQUEST>{text}</USER_REQUEST>",
             "media": media}
            for text, media in (("look", [{"mime_type": "image/png", "uri": image.as_uri()}]), ("next", []))])
    elif kind == "opencode":
        env = {"XDG_DATA_HOME": str(home)}
        (home / "opencode").mkdir(parents=True)
        with sqlite3.connect(home / "opencode/opencode.db") as database:
            if case == "opencode-legacy":
                database.execute("CREATE TABLE message (id, session_id, time_created, data)")
                database.execute("CREATE TABLE part (message_id, time_created, data)")
                for index, parts in enumerate((
                        [{"type": "text", "text": "look"}, {"type": "file", "mime": "image/png", "url": url}],
                        [{"type": "text", "text": "next"}])):
                    database.execute("INSERT INTO message VALUES (?, 'run-1', ?, ?)",
                                     (str(index), index, json.dumps({"role": "user"})))
                    for part in parts:
                        database.execute("INSERT INTO part VALUES (?, ?, ?)", (str(index), index, json.dumps(part)))
            else:
                database.execute("CREATE TABLE session_message (id, session_id, type, seq, time_created, data)")
                database.execute("CREATE TABLE session_part (message_id, type, ordinal, time_created, data)")
                for index, data in enumerate((
                        {"text": "look", "files": [{"data": DATA, "mime": "image/png", "name": "clipboard"}]},
                        {"text": "next", "files": []})):
                    database.execute("INSERT INTO session_message VALUES (?, 'run-1', 'user', ?, ?, ?)",
                                     (str(index), index, index, json.dumps(data)))
    result = {"kind": kind, "runtime_session_id": "run-1", "launch_env": env}
    print(f"kind={kind}")
    return result


@pytest.mark.parametrize("case", [
    "claude", "codex-response", "codex-event", "codex-goal", "codex-deleted", "grok", "vibe", "cline",
    "antigravity", "opencode-v2", "opencode-legacy",
])
def test_history_returns_viewable_image_of_existing_session(tmp_path: Path, case: str) -> None:
    """Return the attached picture beside its own prompt in both JSON views.

    Parameters: tmp_path - isolated files; case - transcript storage format.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} case={case}")
    data = _history(tmp_path, _session(tmp_path, case))
    assert len(data["prompts"]) == 2, data
    assert "🖼 1" in data["prompts"][0], data
    first, second = data["prompt_images"]
    assert [Path(path).read_bytes() for path in first] == [PNG]
    assert second == []
    assert Path(first[0]).stat().st_mode & 0o077 == 0
    assert [turn.get("images", []) for turn in data["turns"] if turn["role"] == "user"] == [first, []]
    print(None)


def test_history_skips_missing_and_non_image_files(tmp_path: Path) -> None:
    """Keep prompt text when an attachment vanished or is not a picture.

    Parameters: tmp_path - isolated transcript directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    fake = tmp_path / "secret.png"
    fake.write_text("not a picture")
    _lines(tmp_path / "home/sessions/rollout-run-1.jsonl", [{"type": "event_msg", "payload": {
        "type": "user_message", "message": "look", "local_images": [str(fake), str(tmp_path / "gone.png")]}}])
    data = _history(tmp_path, {"kind": "codex", "runtime_session_id": "run-1",
                               "launch_env": {"CODEX_HOME": str(tmp_path / "home")}})
    assert data["prompts"] == ["look 🖼 1,2"]
    assert data["prompt_images"] == [[]]
    print(None)


def test_history_shows_launch_images_before_a_transcript_exists(tmp_path: Path) -> None:
    """Use the saved launch attachment paths while the provider has no transcript.

    Parameters: tmp_path - isolated image and state directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    image = tmp_path / "my shot.png"
    image.write_bytes(PNG)
    data = _history(tmp_path, {"kind": "codex", "copy_prompt": "look",
                               "launch_command": ["codex", "--image", str(image), "--", "look"], "launch_env": {
        "CODEX_HOME": str(tmp_path / "home")}})
    assert [Path(path).read_bytes() for path in data["prompt_images"][0]] == [PNG]
    print(None)


def test_claude_history_includes_prompts_sent_while_working(tmp_path: Path) -> None:
    """Show human messages queued mid-turn with their image, but not task notifications.

    Parameters: tmp_path - isolated Claude transcript.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    block = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": DATA}}
    queued = [
        {"type": "attachment", "attachment": {"type": "queued_command", "commandMode": mode, "prompt": prompt,
                                              "origin": {"kind": origin}}}
        for mode, origin, prompt in (
            ("prompt", "human", [{"type": "text", "text": "[Image #2] also this"}, block]),
            ("prompt", "human", "plain follow-up"),
            ("task-notification", "task-notification", "task finished"))]
    _lines(tmp_path / "home/projects/repo/run-1.jsonl", [
        {"type": "user", "message": {"role": "user", "content": "start"}}, *queued])
    data = _history(tmp_path, {"kind": "claude", "runtime_session_id": "run-1",
                               "launch_env": {"CLAUDE_CONFIG_DIR": str(tmp_path / "home")}})
    assert len(data["prompts"]) == 3
    assert data["prompts"][0] == "start" and data["prompts"][2] == "plain follow-up"
    assert "also this" in data["prompts"][1]
    assert [len(images) for images in data["prompt_images"]] == [0, 1, 0]
    assert [turn["text"] for turn in data["turns"] if turn["role"] == "user"] == data["prompts"]
    print(None)
