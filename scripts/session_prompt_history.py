"""Read user prompts from one ACC conversation and display them in a scrollable dialog.

Only the registry row's exact runtime id is used. The launch prompt is retained
when a provider has not written its transcript yet; unrelated recent sessions
are never used as a fallback.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path
from typing import Any, Iterable

from acc_logging_utils import get_logger
from session_worktree import _claude_session_files, _grok_session_files, _session_files
from tracker_sessions import ensure_gui_session_env

logger = get_logger(__name__)
CODEX_TRANSCRIPT_KINDS = frozenset({"codex", "qwen", "openrouter", "nvidia", "api"})


def _text_content(content: Any) -> str:
    """Return human text parts and ignore image and tool-result blocks."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, dict):
        if content.get("type") in {"text", "input_text"}:
            return str(content.get("text") or "").strip()
        return ""
    if not isinstance(content, list):
        return ""
    parts = [
        str(part.get("text") or "")
        for part in content
        if isinstance(part, dict) and part.get("type") in {"text", "input_text"}
    ]
    return "\n".join(part for part in parts if part).strip()


def _user_prompt(record: dict[str, Any], kind: str) -> str:
    """Extract one real user turn, leaving assistant and tool records out."""
    payload = record.get("payload")
    if kind in CODEX_TRANSCRIPT_KINDS:
        if record.get("type") == "event_msg" and isinstance(payload, dict):
            if payload.get("type") == "user_message":
                return _text_content(payload.get("message"))
        return ""
    if kind == "claude":
        message = record.get("message")
        if record.get("type") == "user" and isinstance(message, dict):
            if message.get("role") == "user" and not record.get("isMeta"):
                return _text_content(message.get("content"))
        return ""
    if kind == "grok":
        if record.get("role") == "user":
            return _text_content(record.get("content"))
        params = record.get("params")
        update = params.get("update") if isinstance(params, dict) else None
        if not isinstance(update, dict):
            return ""
        if update.get("sessionUpdate") in {"user_message", "user_message_chunk"}:
            return _text_content(update.get("content") or update.get("text"))
    return ""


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
                    text = _text_content(part)
                    if text:
                        current_parts.append(text)
            if current_parts:
                prompts.append("\n".join(current_parts))
    except (OSError, sqlite3.Error) as exc:
        logger.warning("opencode prompt history read failed id=%s error=%s", runtime_id, exc)
    return prompts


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


def prompts_for_session(entry: dict[str, Any]) -> list[str]:
    """Return all available human prompts for one ACC registry row, oldest first."""
    initial = str(entry.get("copy_prompt") or "").strip()
    kind = str(entry.get("kind") or "")
    runtime_id = str(entry.get("runtime_session_id") or "").strip()
    env = entry.get("launch_env") or {}
    if not isinstance(env, dict):
        env = {}
    valid_runtime_id = bool(runtime_id) and all(
        char.isalnum() or char in "-_" for char in runtime_id
    )
    if valid_runtime_id and kind == "cline":
        prompts = _cline_prompts(runtime_id, env)
    elif valid_runtime_id and kind == "opencode":
        prompts = _opencode_prompts(runtime_id, env)
    elif kind in CODEX_TRANSCRIPT_KINDS:
        event_prompts: list[str] = []
        response_prompts: list[str] = []
        typed_user_prompts: list[str] = []
        for record in _records(_transcript_files(entry)):
            if text := _user_prompt(record, kind):
                event_prompts.append(text)
            payload = record.get("payload")
            if (
                record.get("type") == "response_item"
                and isinstance(payload, dict)
                and payload.get("type") == "message"
                and payload.get("role") == "user"
            ):
                if text := _text_content(payload.get("content")):
                    metadata = payload.get("internal_chat_message_metadata_passthrough")
                    kinds = metadata.get("content_item_kinds") if isinstance(metadata, dict) else None
                    if isinstance(kinds, list):
                        # Codex marks injected AGENTS, skills and environment
                        # records as user-role messages. Only the user.* kinds
                        # represent prompts actually submitted by the person.
                        if any(isinstance(item, str) and item.startswith("user.") for item in kinds):
                            typed_user_prompts.append(text)
                    else:
                        response_prompts.append(text)
        # Native Codex emits both forms for the same turn. Local/Qwen can emit
        # only response_item user messages, so use those when events are absent.
        prompts = typed_user_prompts or event_prompts or response_prompts
    elif kind == "grok":
        prompts = []
        chunk_index: object = None
        chunks: list[str] = []
        for record in _records(_transcript_files(entry)):
            params = record.get("params")
            update = params.get("update") if isinstance(params, dict) else None
            if not isinstance(update, dict):
                update = {}
            if update.get("sessionUpdate") == "user_message_chunk":
                index = (update.get("_meta") or {}).get("promptIndex")
                content = update.get("content")
                if isinstance(content, dict) and content.get("type") == "text":
                    text = str(content.get("text") or "")
                else:
                    text = _user_prompt(record, kind)
                if index != chunk_index and chunks:
                    prompts.append("".join(chunks).strip())
                    chunks = []
                chunk_index = index
                if text:
                    chunks.append(text)
                continue
            if chunks:
                prompts.append("".join(chunks).strip())
                chunks = []
                chunk_index = None
            if text := _user_prompt(record, kind):
                prompts.append(text)
        if chunks:
            prompts.append("".join(chunks).strip())
    else:
        prompts = [
            prompt
            for record in _records(_transcript_files(entry))
            if (prompt := _user_prompt(record, kind))
        ]
    if initial:
        if not prompts:
            prompts = [initial]
        elif initial == prompts[0] or prompts[0].startswith(initial):
            prompts[0] = initial
        else:
            prompts.insert(0, initial)
    logger.info(
        "prompt history read session=%s kind=%s prompts=%s",
        entry.get("id") or "(unknown)", kind, len(prompts),
    )
    return prompts


def show_prompt_history_popup(title: str, prompts: list[str]) -> int:
    """Show a scrollable, read-only desktop popup without logging prompt text."""
    ensure_gui_session_env()
    if shutil.which("zenity") is None:
        logger.error("prompt history popup unavailable: zenity is missing")
        return 2
    body = "".join(f"{index}. {prompt}\n\n" for index, prompt in enumerate(prompts, 1))
    if not body:
        body = "No user prompts were found for this session.\n"
    else:
        body = body.rstrip() + "\n"
    argv = [
        "zenity", "--text-info", f"--title={title}",
        "--modal", "--ok-label=Close",
        "--width=900", "--height=650", "--font=Monospace 11",
    ]
    try:
        result = subprocess.run(
            argv, input=body, text=True, check=False,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        logger.error("prompt history popup failed: %s", exc)
        return 2
    if result.returncode == 1:
        logger.info("prompt history popup dismissed by Escape or window close")
        return 0
    logger.info("prompt history popup closed status=%s", result.returncode)
    return result.returncode
