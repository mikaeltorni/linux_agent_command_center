"""Read user and assistant turns from OpenCode's native SQLite session store."""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

from acc_logging_utils import get_logger
from session_prompt_text import text_content as _text_content

logger = get_logger(__name__)
_OPENCODE_GOAL_OBJECTIVE = re.compile(
    r"<untrusted_objective>\s*(.*?)\s*</untrusted_objective>",
    re.DOTALL,
)


def _timestamp_text(value: Any) -> str:
    """Normalize a transcript timestamp into UTC ISO text for optional turn metadata.

    Parameters: value - provider milliseconds, seconds or ISO timestamp.
    Returns: UTC ISO timestamp, or empty when the value is absent or invalid.
    """
    print(f"value_type={type(value).__name__}", file=sys.stderr)
    result = ""
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 10_000_000_000 else value
        from datetime import datetime, timezone

        if seconds > 0:
            result = datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat()
    elif isinstance(value, str) and value.strip():
        from datetime import datetime

        stamp = value.strip()
        try:
            result = datetime.fromisoformat(stamp.replace("Z", "+00:00")).isoformat()
        except ValueError:
            result = ""
    print(result, file=sys.stderr)
    return result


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


def _opencode_database_path(env: dict[str, Any]) -> Path:
    """Return the native OpenCode SQLite store path for one launch environment.

    Parameters: env - launch environment mapping possibly locating XDG_DATA_HOME.
    Returns: candidate path to opencode/opencode.db.
    """
    print(f"env_keys={sorted(env) if isinstance(env, dict) else type(env).__name__}", file=sys.stderr)
    data_home = Path(
        str(env.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    ).expanduser()
    result = data_home / "opencode" / "opencode.db"
    print(result, file=sys.stderr)
    return result


def _opencode_user_text(data: dict[str, Any]) -> str:
    """Extract user text and attachment mentions from one OpenCode v2 user message.

    Parameters: data - decoded session_message data payload for a user row.
    Returns: authored text with missing attachment mention tokens appended.
    """
    print(f"data_keys={sorted(data) if isinstance(data, dict) else type(data).__name__}", file=sys.stderr)
    text = str(data.get("text") or "").strip() if isinstance(data, dict) else ""
    if not text and isinstance(data, dict):
        text = _text_content(data.get("content"))
    files = data.get("files") if isinstance(data, dict) else None
    if isinstance(files, list) and files and not re.search(r"\[Image\s+\d+\]", text):
        mentions = []
        for index, item in enumerate(files, 1):
            if not isinstance(item, dict):
                continue
            mention = item.get("mention")
            mention_text = mention.get("text") if isinstance(mention, dict) else ""
            mime = str(item.get("mime") or item.get("mimeType") or "")
            if mention_text:
                mentions.append(str(mention_text))
            elif mime.startswith("image/") or re.search(
                r"\.(?:png|jpe?g|gif|webp|bmp)$", str(item.get("name") or ""), re.I,
            ):
                mentions.append(f"[Image {index}]")
        text = " ".join([text, *mentions]).strip()
    print(f"text=<redacted length={len(text)}>", file=sys.stderr)
    return text


def _opencode_synthetic_prompt(data: dict[str, Any]) -> str:
    """Extract a synthetic goal objective as a /goal prompt, ignoring other generated rows.

    Parameters: data - decoded session_message data payload for a synthetic row.
    Returns: /goal prompt text, or empty for non-goal generated content.
    """
    print(f"data_keys={sorted(data) if isinstance(data, dict) else type(data).__name__}", file=sys.stderr)
    result = ""
    if isinstance(data, dict):
        metadata = data.get("metadata")
        if isinstance(metadata, dict) and metadata.get("source") == "goal":
            match = _OPENCODE_GOAL_OBJECTIVE.search(str(data.get("text") or ""))
            if match:
                objective = match.group(1).strip()
                if objective:
                    result = objective if objective.startswith("/goal") else f"/goal {objective}"
    print(f"result=<redacted length={len(result)}>", file=sys.stderr)
    return result


def _opencode_v2_turns(
    runtime_id: str, env: dict[str, Any], *, include_metadata: bool = False,
) -> list[dict[str, str]] | None:
    """Read ordered turns from OpenCode v2 session_message and session_part tables.

    Parameters: runtime_id - exact OpenCode runtime session identifier;
        env - launch environment locating XDG_DATA_HOME/opencode/opencode.db;
        include_metadata - retain per-message timestamps when recorded.
    Returns: ordered user and agent turns, or None when v2 rows are unavailable.
    """
    print(f"runtime_id={runtime_id} env_keys={sorted(env) if isinstance(env, dict) else type(env).__name__} include_metadata={include_metadata}", file=sys.stderr)
    path = _opencode_database_path(env)
    if not path.is_file():
        print("turns=None", file=sys.stderr)
        return None
    turns: list[dict[str, str]] = []
    try:
        with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as database:
            rows = database.execute(
                "SELECT id, type, time_created, data FROM session_message "
                "WHERE session_id = ? "
                "ORDER BY COALESCE(seq, 0), time_created, rowid",
                (runtime_id,),
            ).fetchall()
            if not rows:
                print("turns=None", file=sys.stderr)
                return None
            for message_id, message_type, created_at, data_text in rows:
                try:
                    data = json.loads(data_text)
                except (TypeError, json.JSONDecodeError):
                    continue
                if not isinstance(data, dict):
                    continue
                role = ""
                text = ""
                if message_type == "user":
                    text = _opencode_user_text(data)
                    role = "user"
                elif message_type == "synthetic":
                    text = _opencode_synthetic_prompt(data)
                    role = "user"
                elif message_type == "assistant":
                    text = _text_content(data.get("content"))
                    role = "agent"
                    if not text:
                        try:
                            parts = database.execute(
                                "SELECT data FROM session_part "
                                "WHERE message_id = ? AND type = 'text' "
                                "ORDER BY ordinal, time_created, rowid",
                                (message_id,),
                            ).fetchall()
                        except sqlite3.Error:
                            parts = []
                        part_texts: list[str] = []
                        for (part_data,) in parts:
                            try:
                                part = json.loads(part_data)
                            except (TypeError, json.JSONDecodeError):
                                continue
                            if part_text := _open_code_history_text(part):
                                part_texts.append(part_text)
                        text = "\n".join(part_texts)
                if not text:
                    continue
                turn: dict[str, str] = {"role": role, "text": text}
                if include_metadata and (stamp := _timestamp_text(created_at)):
                    turn["at"] = stamp
                turns.append(turn)
    except (OSError, sqlite3.Error) as exc:
        logger.debug("opencode v2 history unavailable id=%s error=%s", runtime_id, exc)
        print("turns=None", file=sys.stderr)
        return None
    print(f"turns=<redacted count={len(turns)}>", file=sys.stderr)
    return turns


def opencode_prompts(runtime_id: str, env: dict[str, Any]) -> list[str]:
    """Read user prompts from OpenCode's native SQLite session store.

    Parameters: runtime_id - exact OpenCode runtime session identifier;
        env - launch environment locating XDG_DATA_HOME/opencode/opencode.db.
    Returns: chronological user prompt texts from v2 rows or legacy message/part rows.
    """
    print(f"runtime_id={runtime_id} env_keys={sorted(env) if isinstance(env, dict) else type(env).__name__}", file=sys.stderr)
    turns = _opencode_v2_turns(runtime_id, env, include_metadata=False)
    if turns is not None:
        prompts = [turn["text"] for turn in turns if turn["role"] == "user"]
        print(f"prompts=<redacted count={len(prompts)}>", file=sys.stderr)
        return prompts
    path = _opencode_database_path(env)
    prompts = []
    if not path.is_file():
        print(prompts, file=sys.stderr)
        return prompts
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
    print(f"prompts=<redacted count={len(prompts)}>", file=sys.stderr)
    return prompts


def opencode_conversation(
    runtime_id: str, env: dict[str, Any], *, include_metadata: bool = False,
) -> list[dict[str, str]]:
    """Read both human and assistant text from one OpenCode SQLite session.

    Parameters: runtime_id - exact OpenCode runtime session identifier;
        env - launch environment locating XDG_DATA_HOME/opencode/opencode.db;
        include_metadata - retain per-message timestamps when recorded.
    Returns: chronological user and agent turns from v2 rows or legacy message/part rows.
    """
    print(f"runtime_id={runtime_id} env_keys={sorted(env) if isinstance(env, dict) else type(env).__name__} include_metadata={include_metadata}", file=sys.stderr)
    turns = _opencode_v2_turns(runtime_id, env, include_metadata=include_metadata)
    if turns is not None:
        print(f"turns=<redacted count={len(turns)}>", file=sys.stderr)
        return turns
    path = _opencode_database_path(env)
    turns = []
    if not path.is_file():
        print(turns, file=sys.stderr)
        return turns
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
    print(f"turns=<redacted count={len(turns)}>", file=sys.stderr)
    return turns
