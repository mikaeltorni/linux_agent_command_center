"""scripts/session_prompt_history.py — history_text slice.
"""
from __future__ import annotations


import json
import os
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Callable, Iterable
from session_worktree import (
    _claude_session_files,
    _grok_session_files,
    _session_files,
    _vibe_json_records,
    _vibe_session_files,
)




def _open_code_history_text(part: Any) -> str:
    """Read an OpenCode text part that the native UI treats as visible.

    Parameters: part - a decoded OpenCode message part.
    Returns: visible part text or empty for synthetic and ignored parts.
    """
    print(f"part_type={type(part).__name__}", file=sys.stderr)
    text = ""
    if isinstance(part, dict) and not (part.get("synthetic") or part.get("ignored")):
        text = _text_content(part)
    print(f"text_length={len(text)}", file=sys.stderr)
    return text


_CLAUDE_GOAL_COMMAND = re.compile(
    r"<command-name>/goal</command-name>\s*<command-message>goal</command-message>"
    r"\s*<command-args>(.+)</command-args>", re.DOTALL,
)


def _user_prompt(record: dict[str, Any], kind: str) -> str:
    """Extract one real user turn, leaving assistant and tool records out.

    Parameters: record - native transcript item; kind - harness identifier.
    Returns: user text or an empty string for other records.
    """
    print(f"record=<private transcript item> kind={kind}", file=sys.stderr)
    result = ""
    if kind in CODEX_TRANSCRIPT_KINDS:
        payload = record.get("payload")
        if record.get("type") == "event_msg" and isinstance(payload, dict):
            if payload.get("type") == "user_message":
                result = _text_content(payload.get("message"))
    elif kind == "claude":
        message = record.get("message")
        if record.get("type") == "user" and isinstance(message, dict):
            if message.get("role") == "user" and not record.get("isMeta"):
                result = _text_content(message.get("content"))
                if record.get("rowSource") == "local":
                    if match := _CLAUDE_GOAL_COMMAND.fullmatch(result):
                        result = f"/goal {match[1]}"
                    elif result.startswith("<local-command-stdout>Goal set: ") and result.endswith("</local-command-stdout>"):
                        result = ""
    elif kind == "grok":
        if record.get("role") == "user":
            result = _text_content(record.get("content"))
        else:
            params = record.get("params")
            update = params.get("update") if isinstance(params, dict) else None
            if isinstance(update, dict) and update.get("sessionUpdate") in {"user_message", "user_message_chunk"}:
                result = _text_content(update.get("content") or update.get("text"))
    print(f"result_length={len(result)}", file=sys.stderr)
    return result


def _transcript_files(entry: dict[str, Any]) -> list[Path]:
    """Locate only transcript files tied to the row's recorded runtime id."""
    kind = str(entry.get("kind") or "")
    runtime_id = str(entry.get("runtime_session_id") or "").strip()
    if not runtime_id or not all(char.isalnum() or char in "-_" for char in runtime_id):
        return []
    env = entry.get("launch_env") or {}
    if not isinstance(env, dict):
        env = {}
    if kind in CODEX_TRANSCRIPT_KINDS:
        home = str(env.get("CODEX_HOME") or Path.home() / ".codex")
        files = [
            path
            for path in _session_files(runtime_id, home)
            if path.stem.endswith(f"-{runtime_id}")
        ]
        return list(reversed(files))
    if kind == "claude":
        return _claude_session_files(
            runtime_id,
            str(
                env.get("CLAUDE_CONFIG_DIR")
                or os.environ.get("CLAUDE_CONFIG_DIR")
                or ""
            ),
        )
    if kind == "grok":
        return _grok_session_files(
            runtime_id,
            str(env.get("GROK_HOME") or env.get("CODEX_HOME") or ""),
        )
    if kind == "vibe":
        return _vibe_session_files(
            runtime_id,
            str(env.get("VIBE_HOME") or env.get("CODEX_HOME") or ""),
        )
    return []


def _cline_prompts(runtime_id: str, env: dict[str, Any]) -> list[str]:
    """Read Cline's per-session messages document, excluding tool messages."""
    home = Path(str(env.get("CLINE_HOME") or Path.home() / ".cline")).expanduser()
    path = home / "data" / "sessions" / runtime_id / f"{runtime_id}.messages.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.debug("cline prompt history unavailable id=%s error=%s", runtime_id, exc)
        return []
    messages = data.get("messages") if isinstance(data, dict) else []
    if not isinstance(messages, list):
        return []
    return [
        text
        for message in messages
        if isinstance(message, dict) and message.get("role") == "user"
        if (text := _text_content(message.get("content")))
    ]


def _opencode_prompts(runtime_id: str, env: dict[str, Any]) -> list[str]:
    """Read user text parts from OpenCode's native SQLite session store."""
    data_home = Path(
        str(env.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    ).expanduser()
    path = data_home / "opencode" / "opencode.db"
    if not path.is_file():
        return []
    prompts: list[str] = []
    try:
        with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as database:
            rows = database.execute(
                "SELECT m.id, m.data, p.data FROM message AS m "
                "JOIN part AS p ON p.message_id = m.id "
                "WHERE m.session_id = ? "
                "ORDER BY m.time_created, m.rowid, p.time_created, p.rowid",
                (runtime_id,),
            )
            current_id = ""
            current_parts: list[str] = []
            for message_id, message_data, part_data in rows:
                if message_id != current_id:
                    if current_parts:
                        prompts.append("\n".join(current_parts))
                    current_id, current_parts = message_id, []
                try:
                    message = json.loads(message_data)
                    part = json.loads(part_data)
                except (TypeError, json.JSONDecodeError):
                    continue
                if isinstance(message, dict) and message.get("role") == "user":
                    text = _open_code_history_text(part)
                    if text:
                        current_parts.append(text)
            if current_parts:
                prompts.append("\n".join(current_parts))
    except (OSError, sqlite3.Error) as exc:
        logger.warning("opencode prompt history read failed id=%s error=%s", runtime_id, exc)
    return prompts


def _opencode_conversation(
    runtime_id: str, env: dict[str, Any], *, include_metadata: bool = False,
) -> list[dict[str, str]]:
    """Read both human and assistant text from one OpenCode SQLite session."""
    data_home = Path(str(env.get("XDG_DATA_HOME") or Path.home() / ".local/share")).expanduser()
    path = data_home / "opencode" / "opencode.db"
    if not path.is_file():
        return []
    turns: list[dict[str, str]] = []
    try:
        with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as database:
            rows = database.execute(
                "SELECT m.id, m.data, p.data, m.time_created FROM message AS m "
                "JOIN part AS p ON p.message_id = m.id WHERE m.session_id = ? "
                "ORDER BY m.time_created, m.rowid, p.time_created, p.rowid",
                (runtime_id,),
            )
            current_id = ""
            for message_id, message_data, part_data, created_at in rows:
                try:
                    message = json.loads(message_data)
                    part = json.loads(part_data)
                except (TypeError, json.JSONDecodeError):
                    continue
                role = message.get("role") if isinstance(message, dict) else None
                if role not in {"user", "assistant"}:
                    continue
                text = _open_code_history_text(part)
                if not text:
                    continue
                if message_id == current_id and turns:
                    turns[-1]["text"] += "\n" + text
                else:
                    turn = {"role": "agent" if role == "assistant" else "user", "text": text}
                    if include_metadata and (stamp := _timestamp_text(created_at)):
                        turn["at"] = stamp
                    turns.append(turn)
                    current_id = message_id
    except (OSError, sqlite3.Error) as error:
        logger.warning("opencode conversation read failed id=%s error=%s", runtime_id, error)
    return turns


def _records(files: Iterable[Path]) -> Iterable[dict[str, Any]]:
    """Stream complete JSONL files without retaining assistant text in memory."""
    for path in files:
        try:
            with path.open("r", encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(record, dict):
                        yield record
        except OSError as exc:
            logger.warning("prompt history transcript read failed path=%s error=%s", path, exc)
