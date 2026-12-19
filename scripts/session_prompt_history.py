"""Read one ACC conversation and show prompts with their per-turn model settings.

Only the registry row's exact runtime id is used. The launch prompt is retained
when a provider has not written its transcript yet; unrelated recent sessions
are never used as a fallback. Codex-family ``turn_context`` records preserve
model and effort changes made during a session.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11
    tomllib = None
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable

from acc_logging_utils import get_logger
from agent_model_catalog import strip_free_marker
from session_worktree import (
    _claude_session_files,
    _grok_session_files,
    _session_files,
    _vibe_json_records,
    _vibe_session_files,
)
from tracker_sessions import BOOT_CONTINUATION_PROMPT, ensure_gui_session_env

logger = get_logger(__name__)
CODEX_TRANSCRIPT_KINDS = frozenset({"codex", "qwen", "openrouter", "nvidia", "api"})


def _timestamp_text(value: Any) -> str:
    """Normalize a transcript timestamp to UTC, or return empty if unavailable."""
    try:
        if isinstance(value, (int, float)):
            seconds = value / 1000 if value > 10_000_000_000 else value
            parsed = datetime.fromtimestamp(seconds, timezone.utc)
        elif isinstance(value, str) and value.strip():
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        else:
            return ""
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    except (OverflowError, ValueError, OSError):
        return ""


def _metadata_text(value: Any) -> str:
    """Normalize one transcript metadata value to a safe single display line."""
    return " ".join(str(value or "").split())


def _text_content(content: Any) -> str:
    """Return human text parts and ignore image and tool-result blocks."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, dict):
        if content.get("type") in {"text", "input_text", "output_text"}:
            return str(content.get("text") or "").strip()
        return ""
    if not isinstance(content, list):
        return ""
    parts = [
        str(part.get("text") or "")
        for part in content
        if isinstance(part, dict) and part.get("type") in {"text", "input_text", "output_text"}
    ]
    return "\n".join(part for part in parts if part).strip()


_CODEX_LOCAL_IMAGE_TAG = re.compile(r'<image name=\[Image #\d+\] path=".*">', re.DOTALL)


def _codex_user_text(content: Any) -> str:
    """Read Codex user text without the framing around native image parts.

    Parameters: content - Codex user message content, including text and native images.
    Returns: user text and any visible image labels, preserving literal markup outside attachments.
    """
    print(f"content_type={type(content).__name__}", file=sys.stderr)
    if isinstance(content, list):
        framing = set()
        for index in range(1, len(content) - 1):
            opening, image, closing = content[index - 1:index + 2]
            if not all(isinstance(part, dict) for part in (opening, image, closing)):
                continue
            if (image.get("type") == "input_image"
                    and closing.get("type") == "input_text" and closing.get("text") == "</image>"
                    and opening.get("type") == "input_text"):
                tag = opening.get("text")
                if isinstance(tag, str) and (tag == "<image>" or _CODEX_LOCAL_IMAGE_TAG.fullmatch(tag)):
                    framing.update((index - 1, index + 1))
        content = [part for index, part in enumerate(content) if index not in framing]
    text = _text_content(content)
    print(f"text_length={len(text)}", file=sys.stderr)
    return text


def compact_context_images(text):
    """Replace image attachment references with numbered inline image markers.

    Matches the reference shapes a session context text can carry:
    ``image file: <path>`` (Codex goal objectives), ``<image …>…</image>``
    and standalone ``<image …>`` tags (Codex/Vibe image attachments),
    ``[Image #N]`` placeholders with an optional ``: <path>`` suffix (Codex
    user-message text and goal objectives), and ``@``-mentions of image files
    (Vibe prompts).

    Parameters: text - goal or prompt text containing optional image references.
    Returns: readable text with adjacent image references grouped in order.
    """
    print(f"text=<redacted length={len(text)}>")
    pattern = re.compile(
        r"(?i)\bimage\s+file:\s*(?:file://)?(?:/|~/)[^\s]*?\.(?:png|jpe?g|gif|webp|bmp)(?=\s|$|[A-Za-z])"
        r"|<image\b[^>]*>.*?</image\s*>"
        r"|<image\b[^>]*/?>"
        r"|\[Image\s+#(\d+)\](?::\s*(?:file://)?(?:/|~/)[^\s]*?\.(?:png|jpe?g|gif|webp|bmp)(?=\s|$|[A-Za-z]))?"
        r"|@(?:'[^']*?\.(?:png|jpe?g|gif|webp|bmp)'|(?:/|~/)[^\s]*?\.(?:png|jpe?g|gif|webp|bmp)(?=\s|$|[A-Za-z]))"
    )
    matches = list(pattern.finditer(text))
    parts = []
    previous_end = 0
    previous_marker = False
    for count, match in enumerate(matches, 1):
        number = int(match.group(1)) if match.group(1) else count
        between = text[previous_end:match.start()]
        if previous_marker and not between.strip():
            parts[-1] += f",{number}"
        else:
            parts.append(between)
            parts.append(f"🖼 {number}")
        previous_end = match.end()
        previous_marker = True
    tail = text[previous_end:]
    if matches and tail and not tail[0].isspace() and tail[0].isalnum():
        tail = " " + tail
    parts.append(tail)
    result = "".join(parts)
    print(f"result=<redacted length={len(result)}>")
    return result


_CODEX_CONTEXT = re.compile(
    r"(?:# AGENTS\.md instructions for [^\n]+\n+)?"
    r"(?:<INSTRUCTIONS>.*?</INSTRUCTIONS>\s*)?"
    r"(?:<environment_context>.*?</environment_context>\s*)?",
    re.DOTALL,
)
_CODEX_USER_GOAL = re.compile(
    r'<codex_internal_context source="user_goal">\n'
    r'User set the goal: (?P<objective>[^\n]+)\n'
    r'(?:User set goal status: [^\n]+\n)?'
    r'</codex_internal_context>'
)


def _codex_goal_prompt(text: str) -> str:
    """Decode a native, provenance-checked Codex goal objective for display.

    Parameters: text - extracted user.goal record text.
    Returns: the authored objective as a /goal prompt, or empty for a non-objective update.
    """
    print(f"text_length={len(text)}", file=sys.stderr)
    prompt = ""
    if match := _CODEX_USER_GOAL.fullmatch(text):
        try:
            objective = json.loads(match["objective"])
        except json.JSONDecodeError:
            objective = None
        if isinstance(objective, str) and objective.strip():
            prompt = f"/goal {objective.strip()}"
    print(f"prompt_length={len(prompt)}", file=sys.stderr)
    return prompt


def _is_codex_internal_content(text: str) -> bool:
    """Recognize standalone Codex context records before selecting transcript provenance.

    Parameters: text - extracted user-role record.
    Returns: whether the record consists of generated context.
    """
    print(f"text_length={len(text)}", file=sys.stderr)
    stripped = text.strip()
    result = stripped.startswith("<codex_internal_context") or (
        stripped.endswith(("</INSTRUCTIONS>", "</environment_context>"))
        and _CODEX_CONTEXT.fullmatch(stripped) is not None
    )
    print(result, file=sys.stderr)
    return result


VIBE_GOAL_PREFIX = "Goal: "
IMAGE_CONTEXT_HEADER = (
    "The user-provided image attachments below are part of this task. Before solving it, "
    "inspect every path below with your image or file-reading tool:"
)


# Vibe persists the pre-agent hook result as a separate user text block.
_WORKFLOW_SUFFIX = re.compile(
    r"(?:^|\n+)(?:Use the assigned workflow path|Write the workflow tables now at your assigned path)"
    r" `/[^`\n]+\.md`\. "
    r"Start the selected workflow on (?:the first|every) task turn\. Selection is the invocation\. "
    r"[^\n]*`ACC_WORKFLOW_FILE` at startup\.[^\n]*resume its first unfinished action\."
    r"(?: During the turn, [^\n]*)?$"
)
_IMAGE_PATH_ENTRY = re.compile(r"""- (?:@(?:'[^'\n]+'|/\S+)|"(?:[^"\\]|\\.)+")""")


_CLINE_USER_INPUT = re.compile(r'<user_input mode="(?:act|plan)">(.*)</user_input>', re.DOTALL)
_LEGACY_SKILL_SUFFIX = re.compile(
    r"(?:^|\n\n)Read the instructions: (?:[$/]general-programming-guidelines"
    r"|load general-programming-guidelines|# General Programming Guidelines\b.*?)"
    r" v\d+\.\d+(?:\.\d+)?(?: with the skill tool)? — they are mandatory for this task\.$",
    re.DOTALL,
)
_LEGACY_SKILL_PREFIX = re.compile(
    r"^(?:[$/]general-programming-guidelines|Load and follow the general-programming-guidelines "
    r"skill with the skill tool before starting this task\.)\n\n"
)


def _clean_history_prompt(text: str, kind: str) -> str:
    """Remove recognized launch and provider wrappers from one extracted user turn.

    Parameters: text - extracted transcript or launch text; kind - native harness.
    Returns: user text with internal formatting intact, or empty for an automatic turn.
    """
    print(f"text=<redacted length={len(text)}> kind={kind}", file=sys.stderr)
    text = text.strip()
    if kind == "cline" and (match := _CLINE_USER_INPUT.fullmatch(text)):
        text = match[1].strip()
    text = _WORKFLOW_SUFFIX.sub("", text).rstrip()
    # Only a final list of launch-generated path lines marks an image appendix.
    prefix = f"{IMAGE_CONTEXT_HEADER}\n"
    if text.startswith(prefix):
        before, paths = "", text.removeprefix(prefix)
    else:
        before, _, paths = text.rpartition(f"\n\n{prefix}")
    if paths and all(_IMAGE_PATH_ENTRY.fullmatch(line) for line in paths.splitlines()):
        text = before.rstrip()
    text = _LEGACY_SKILL_SUFFIX.sub("", text).rstrip()
    text = _LEGACY_SKILL_PREFIX.sub("", text)
    if (text == BOOT_CONTINUATION_PROMPT or _is_codex_internal_content(text)
            or (kind == "grok" and text.startswith("<system-reminder>") and text.endswith("</system-reminder>"))):
        text = ""
    print(f"text=<redacted length={len(text)}> kind={kind}", file=sys.stderr)
    return text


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
    """Locate only transcript files tied to the row's recorded runtime id.

    Parameters: entry - ACC registry row with kind, runtime id and launch env.
    Returns: provider transcript paths for that exact runtime id, possibly empty.
    """
    print(f"entry={object.__repr__(entry)}", file=sys.stderr)
    kind = str(entry.get("kind") or "")
    runtime_id = str(entry.get("runtime_session_id") or "").strip()
    result: list[Path] = []
    if not runtime_id or not all(char.isalnum() or char in "-_" for char in runtime_id):
        print(result, file=sys.stderr)
        return result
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
        result = list(reversed(files))
    elif kind == "claude":
        result = _claude_session_files(
            runtime_id,
            str(
                env.get("CLAUDE_CONFIG_DIR")
                or os.environ.get("CLAUDE_CONFIG_DIR")
                or ""
            ),
        )
    elif kind == "grok":
        result = _grok_session_files(
            runtime_id,
            str(env.get("GROK_HOME") or env.get("CODEX_HOME") or ""),
        )
    elif kind == "vibe":
        result = _vibe_session_files(
            runtime_id,
            str(env.get("VIBE_HOME") or env.get("CODEX_HOME") or ""),
        )
    print(result, file=sys.stderr)
    return result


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
    """Read user text parts from OpenCode's native SQLite session store.

    Parameters: runtime_id - exact OpenCode runtime session identifier;
        env - launch environment locating XDG_DATA_HOME/opencode/opencode.db.
    Returns: chronological user prompt texts from legacy message/part rows.
    """
    print(f"runtime_id={runtime_id} env_keys={sorted(env) if isinstance(env, dict) else type(env).__name__}", file=sys.stderr)
    data_home = Path(
        str(env.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    ).expanduser()
    path = data_home / "opencode" / "opencode.db"
    prompts: list[str] = []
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


def _opencode_conversation(
    runtime_id: str, env: dict[str, Any], *, include_metadata: bool = False,
) -> list[dict[str, str]]:
    """Read both human and assistant text from one OpenCode SQLite session.

    Parameters: runtime_id - exact OpenCode runtime session identifier;
        env - launch environment locating XDG_DATA_HOME/opencode/opencode.db;
        include_metadata - retain per-message timestamps when recorded.
    Returns: chronological user and agent turns from legacy message/part rows.
    """
    print(f"runtime_id={runtime_id} env_keys={sorted(env) if isinstance(env, dict) else type(env).__name__} include_metadata={include_metadata}", file=sys.stderr)
    data_home = Path(str(env.get("XDG_DATA_HOME") or Path.home() / ".local/share")).expanduser()
    path = data_home / "opencode" / "opencode.db"
    turns: list[dict[str, str]] = []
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


def _vibe_chat_records(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Read Vibe's user and assistant chunk records in native turn order.

    Parameters: entry - ACC registry row for one Vibe session.
    Returns: chat records ordered by turn index when recorded, otherwise file order.
    """
    print(f"entry={object.__repr__(entry)}", file=sys.stderr)
    records = [
        record for record in _vibe_json_records(_transcript_files(entry), tail_only=False)
        if isinstance(message := record.get("message"), dict)
        and message.get("role") in {"user", "assistant"}
    ]
    if all(type(record.get("turn_index")) is int for record in records):
        records.sort(key=lambda record: record["turn_index"])
    print(f"records={len(records)}", file=sys.stderr)
    return records


def _codex_work_intervals(entry: dict[str, Any]) -> list[tuple[datetime, datetime]]:
    """Pair native turn lifecycle events, excluding unconfirmed or malformed runs."""
    intervals: list[tuple[datetime, datetime]] = []
    started: datetime | None = None
    for record in _records(_transcript_files(entry)):
        if record.get("type") != "event_msg":
            continue
        payload = record.get("payload")
        event = payload.get("type") if isinstance(payload, dict) else None
        if event not in {"task_started", "task_complete"}:
            continue
        stamp = _timestamp_text(record.get("timestamp"))
        if not stamp:
            continue
        at = datetime.fromisoformat(stamp)
        if event == "task_started":
            started = at
        elif started is not None:
            if at >= started:
                intervals.append((started, at))
            started = None
    logger.debug("completed work intervals session=%s count=%d", entry.get("id") or "(unknown)", len(intervals))
    return intervals


def prompts_for_session(entry: dict[str, Any]) -> list[str]:
    """Return all available human prompts for one ACC registry row, oldest first.

    Parameters: entry - registered session identifying the provider and transcript.
    Returns: chronological human prompts with generated launch context removed.
    """
    print(f"entry={object.__repr__(entry)}", file=sys.stderr)
    kind = str(entry.get("kind") or "")
    initial = _clean_history_prompt(str(entry.get("copy_prompt") or ""), kind)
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
        prompts = [
            turn["text"]
            for turn in _codex_history_turns(_records(_transcript_files(entry)),
                                             include_metadata=False, include_agent=False)
        ]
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
    elif kind == "vibe":
        prompts = []
        for record in _vibe_chat_records(entry):
            message = record["message"]
            if message.get("role") == "user" and record.get("source") != "injection":
                if text := _text_content(message.get("content")):
                    prompts.append(text)
    else:
        prompts = [
            prompt
            for record in _records(_transcript_files(entry))
            if (prompt := _user_prompt(record, kind))
        ]
    prompts = [text for prompt in prompts if (text := _clean_history_prompt(prompt, kind))]
    if initial and (not prompts or prompts[0] != initial):
        prompts.insert(0, initial)
    logger.info(
        "prompt history read session=%s kind=%s prompts=%s",
        entry.get("id") or "(unknown)", kind, len(prompts),
    )
    print(f"prompts=<redacted count={len(prompts)}>", file=sys.stderr)
    return prompts


@lru_cache(maxsize=32)
def _vibe_journal_prompt(path: Path, modified_ns: int, size: int) -> tuple[str, int]:
    """Read the latest human prompt and image count from one journal segment.

    Parameters: path - journal segment; modified_ns - modification time for cache invalidation;
        size - file size for cache invalidation.
    Returns: prompt text and image count, or empty text and zero for a segment without a prompt.
    """
    print(f"path={path} modified_ns={modified_ns} size={size}")
    content = []
    for record in _records([path]):
        if record.get("type") != "core_input":
            continue
        command: Any = record
        for key in ("payload", "input", "command"):
            command = command.get(key) if isinstance(command, dict) else None
        if isinstance(command, dict) and command.get("type") == "user_message":
            blocks = command.get("content")
            if isinstance(blocks, list):
                content = [block for block in blocks if isinstance(block, dict)]
    images = 0
    for block in content:
        resource = block.get("resource")
        if block.get("type") == "image" or (
            block.get("type") == "resource" and isinstance(resource, dict)
            and str(resource.get("mimeType") or "").startswith("image/")
        ):
            images += 1
    result = _text_content(content), images
    print(result)
    return result


def vibe_prompt_context(entry: dict[str, Any]) -> tuple[bool, str, int]:
    """Read the latest Vibe prompt for session status, retaining native image counts.

    Parameters: entry - ACC registry row for the exact Vibe conversation.
    Returns: whether the prompt is a goal, its display text, and its number of native images.
    """
    print(f"entry={object.__repr__(entry)}")
    runtime_id = str(entry.get("runtime_session_id") or "").strip()
    saved_path = Path(str(entry.get("vibe_transcript_path") or ""))
    files = _transcript_files(entry)
    if saved_path.is_absolute() and saved_path.name == runtime_id:
        saved_journal = sorted((saved_path / "journal").glob("*.jsonl"))
        if saved_journal:
            files = saved_journal
    text, images = "", 0
    for path in reversed(files):
        if path.suffix != ".jsonl":
            continue
        try:
            stamp = path.stat()
        except OSError:
            continue
        text, images = _vibe_journal_prompt(path, stamp.st_mtime_ns, stamp.st_size)
        if text or images:
            break
    if not text and not images:
        prompts = prompts_for_session(entry)
        text = prompts[-1] if prompts else ""
    text = _clean_history_prompt(text, "vibe")
    is_goal = text.startswith(VIBE_GOAL_PREFIX)
    result = is_goal, text.removeprefix(VIBE_GOAL_PREFIX).strip(), images
    print(result)
    return result


def _vibe_transcript_roots(entry: dict[str, Any], env: dict[str, Any]) -> list[Path]:
    """List candidate transcript roots for one Vibe registry row, saved path first.

    Parameters: entry - ACC registry row for one vibe session; env - its launch_env mapping.
    Returns: absolute session directories named after the runtime id, possibly empty.
    """
    print(f"entry={object.__repr__(entry)} env={env}")
    runtime_id = str(entry.get("runtime_session_id") or "").strip()
    if not runtime_id or not all(char.isalnum() or char in "-_" for char in runtime_id):
        print([])
        return []
    roots: list[Path] = []
    saved = Path(str(entry.get("vibe_transcript_path") or ""))
    if saved.is_absolute() and saved.name == runtime_id:
        roots.append(saved)
    home = str(env.get("VIBE_HOME") or env.get("CODEX_HOME") or os.environ.get("VIBE_HOME") or Path.home() / ".vibe")
    roots.append(Path(home).expanduser() / "logs" / "session" / "unified" / runtime_id)
    print(roots)
    return roots


@lru_cache(maxsize=256)
def _vibe_meta_model(path: Path, modified_ns: int, size: int) -> str:
    """Read the active model recorded in one session's meta.json.

    Parameters: path - meta.json path; modified_ns - modification time for cache invalidation;
        size - file size for cache invalidation.
    Returns: the session's configured active model id, or "" when meta.json lacks one.
    """
    print(f"path={path} modified_ns={modified_ns} size={size}")
    result = ""
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
        config = meta.get("config") if isinstance(meta, dict) else None
        if isinstance(config, dict):
            result = str(config.get("active_model") or config.get("model_name") or "").strip()
    except (OSError, ValueError):
        result = ""
    print(result)
    return result


@lru_cache(maxsize=256)
def _vibe_meta_effort(path: Path, modified_ns: int, size: int) -> str:
    """Read the active thinking level recorded in one session's meta.json.

    Parameters: path - meta.json path; modified_ns - modification time for cache invalidation;
        size - file size for cache invalidation.
    Returns: the session's configured lowercase thinking level, or "" when meta.json lacks one.
    """
    print(f"path={path} modified_ns={modified_ns} size={size}")
    result = ""
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
        config = meta.get("config") if isinstance(meta, dict) else None
        if isinstance(config, dict):
            result = str(config.get("reasoning_effort") or config.get("thinking") or "").strip().lower()
    except (OSError, ValueError):
        result = ""
    print(result)
    return result


@lru_cache(maxsize=64)
def _vibe_config_model(path: Path, modified_ns: int, size: int) -> str:
    """Read the default active model from a Vibe config.toml.

    Parameters: path - config.toml path; modified_ns - modification time for cache invalidation;
        size - file size for cache invalidation.
    Returns: the configured active_model id, or "" when unset or unreadable.
    """
    print(f"path={path} modified_ns={modified_ns} size={size}")
    result = ""
    try:
        text = path.read_text(encoding="utf-8")
        if tomllib is not None:
            try:
                value = tomllib.loads(text).get("active_model")
                result = value.strip() if isinstance(value, str) else ""
            except Exception:
                result = ""
        if not result:
            match = re.search(r'^\s*active_model\s*=\s*"([^"]+)"', text, re.MULTILINE)
            result = match.group(1).strip() if match else ""
    except OSError:
        result = ""
    print(result)
    return result


@lru_cache(maxsize=64)
def _vibe_config_thinking(path: Path, modified_ns: int, size: int, active_model: str) -> str:
    """Read the default thinking level of the active model from a Vibe config.toml.

    Parameters: path - config.toml path; modified_ns - modification time for cache invalidation;
        size - file size for cache invalidation; active_model - resolved active model id or alias.
    Returns: the ``[[models]]`` entry thinking for ``active_model``, else the top-level
        ``thinking`` value, lowercase, or "" when unset or unreadable.
    """
    print(f"path={path} modified_ns={modified_ns} size={size} active_model={active_model}")
    result = ""
    try:
        text = path.read_text(encoding="utf-8")
        if tomllib is not None:
            try:
                document = tomllib.loads(text)
                models = document.get("models")
                wanted = active_model.strip().casefold()
                if isinstance(models, list) and wanted:
                    for model_entry in models:
                        if not isinstance(model_entry, dict):
                            continue
                        spellings = {str(model_entry.get(key) or "").casefold() for key in ("alias", "id", "name")}
                        thinking = model_entry.get("thinking")
                        if wanted in spellings and isinstance(thinking, str) and thinking.strip():
                            result = thinking.strip().lower()
                            break
                if not result:
                    top_level = document.get("thinking")
                    if isinstance(top_level, str) and top_level.strip():
                        result = top_level.strip().lower()
            except Exception:
                result = ""
        if not result:
            match = re.search(r'^\s*thinking\s*=\s*"([^"]+)"', text, re.MULTILINE)
            result = match.group(1).strip().lower() if match else ""
    except OSError:
        result = ""
    print(result)
    return result


def _vibe_journal_completion(roots: list[Path], field: str) -> str:
    """Scan session journals newest-first for one agent_config completion field.

    Parameters: roots - candidate session transcript roots from _vibe_transcript_roots;
        field - completion key to read, e.g. ``model`` or ``reasoning_effort``.
    Returns: the last recorded completion value in the newest segment that has one, or "".
    """
    print(f"roots={roots} field={field}")
    result = ""
    files: list[Path] = []
    for root in roots:
        journal = root / "journal"
        if journal.is_dir():
            files.extend(sorted(journal.glob("*.jsonl")))
    for path in reversed(files):
        found = ""
        for record in _records([path]):
            payload = record.get("payload")
            session_api = payload.get("session_api") if isinstance(payload, dict) else None
            agent_config = session_api.get("agent_config") if isinstance(session_api, dict) else None
            completion = agent_config.get("completion") if isinstance(agent_config, dict) else None
            value = completion.get(field) if isinstance(completion, dict) else None
            if isinstance(value, str) and value.strip():
                found = value.strip()
        if found:
            result = found
            break
    print(result)
    return result


def _vibe_journal_model(roots: list[Path]) -> str:
    """Scan session journals newest-first for the resolved completion model.

    Parameters: roots - candidate session transcript roots from _vibe_transcript_roots.
    Returns: the last agent_config completion model in the newest segment that has one, or "".
    """
    result = _vibe_journal_completion(roots, "model")
    print(result)
    return result


def _vibe_journal_effort(roots: list[Path]) -> str:
    """Scan session journals newest-first for the resolved completion reasoning effort.

    Parameters: roots - candidate session transcript roots from _vibe_transcript_roots.
    Returns: the last agent_config completion reasoning_effort in the newest segment that has one, or "".
    """
    result = _vibe_journal_completion(roots, "reasoning_effort")
    print(result)
    return result


def vibe_session_model(entry: dict[str, Any]) -> str:
    """Resolve the model one Vibe session actually runs, for status and taskbar display.

    Parameters: entry - ACC registry row for one vibe session.
    Returns: raw model id/alias from launch env, observed model, transcript, or Vibe config; "" when unknown.
    """
    print(f"entry={object.__repr__(entry)}")
    env = entry.get("launch_env") if isinstance(entry.get("launch_env"), dict) else {}
    for key in ("VIBE_ACTIVE_MODEL", "CODEX_AGENT_MODEL_NAME"):
        selected = str(env.get(key) or "").strip()
        if selected:
            print(selected)
            return selected
    observed = str(entry.get("observed_model") or "").strip()
    if observed:
        print(observed)
        return observed
    roots = _vibe_transcript_roots(entry, env)
    result = ""
    for root in roots:
        meta = root / "meta.json"
        try:
            stamp = meta.stat()
            result = _vibe_meta_model(meta, stamp.st_mtime_ns, stamp.st_size)
        except OSError:
            result = ""
        if result:
            break
    if not result:
        result = _vibe_journal_model(roots)
    if not result:
        home = str(env.get("VIBE_HOME") or env.get("CODEX_HOME") or os.environ.get("VIBE_HOME") or Path.home() / ".vibe")
        config = Path(home).expanduser() / "config.toml"
        try:
            stamp = config.stat()
            result = _vibe_config_model(config, stamp.st_mtime_ns, stamp.st_size)
        except OSError:
            result = ""
    print(result)
    return result


def vibe_session_effort(entry: dict[str, Any]) -> str:
    """Resolve the thinking level one Vibe session actually runs, for status and taskbar display.

    Parameters: entry - ACC registry row for one vibe session.
    Returns: lowercase effort from launch env, observed value, transcript meta or journal,
        or the Vibe config; "" when unknown.
    """
    print(f"entry={object.__repr__(entry)}")
    env = entry.get("launch_env") if isinstance(entry.get("launch_env"), dict) else {}
    for key in ("CODEX_AGENT_REASONING_EFFORT", "VIBE_REASONING_EFFORT", "VIBE_THINKING"):
        selected = str(env.get(key) or "").strip()
        if selected:
            result = selected.lower()
            print(result)
            return result
    thinking_keys = sorted(key for key in env if key.startswith("VIBE_MODELS__") and key.endswith("__THINKING"))
    for key in thinking_keys:
        selected = str(env.get(key) or "").strip()
        if selected:
            result = selected.lower()
            print(result)
            return result
    observed = str(entry.get("observed_reasoning_effort") or "").strip()
    if observed:
        result = observed.lower()
        print(result)
        return result
    roots = _vibe_transcript_roots(entry, env)
    result = ""
    for root in roots:
        meta = root / "meta.json"
        try:
            stamp = meta.stat()
            result = _vibe_meta_effort(meta, stamp.st_mtime_ns, stamp.st_size)
        except OSError:
            result = ""
        if result:
            break
    if not result:
        result = _vibe_journal_effort(roots)
    if not result:
        home = str(env.get("VIBE_HOME") or env.get("CODEX_HOME") or os.environ.get("VIBE_HOME") or Path.home() / ".vibe")
        config = Path(home).expanduser() / "config.toml"
        try:
            stamp = config.stat()
            result = _vibe_config_thinking(config, stamp.st_mtime_ns, stamp.st_size, vibe_session_model(entry))
        except OSError:
            result = ""
    result = result.strip().lower()
    print(result)
    return result


def vibe_goal_for_session(entry: dict[str, Any]) -> str:
    """Return the active goal objective of a Vibe session launched in goal mode.

    Parameters: entry - ACC registry row for one session.
    Returns: the objective after the ``Goal:`` prefix of the latest prompt, or an empty string when the session is not a goal-driven Vibe session.
    """
    print(f"entry={entry}")
    result = ""
    if str(entry.get("kind") or "").strip().lower() == "vibe":
        is_goal, text, _ = vibe_prompt_context(entry)
        if is_goal:
            result = text
    print(result)
    return result


def _codex_history_turns(
    records: Iterable[dict[str, Any]], *, include_metadata: bool, include_agent: bool,
) -> list[dict[str, str]]:
    """Select user and assistant history from the Codex transcript in record order.

    Parameters: records - parsed rollout records; include_metadata - attach turn
        timestamps, model and effort; include_agent - include assistant replies.
    Returns: ordered history turns before launch-prompt fallback and display cleaning.
    """
    print(f"records={records} include_metadata={include_metadata} include_agent={include_agent}",
          file=sys.stderr)
    turns: list[dict[str, str]] = []
    typed_users: list[tuple[int, str, str, str, str]] = []
    event_users: list[tuple[int, str, str, str, str]] = []
    plain_users: list[tuple[int, str, str, str, str]] = []
    goals: list[tuple[int, str, str, str, str]] = []
    agents: list[tuple[int, str, str, str, str, str]] = []
    current_model = ""
    current_effort = ""
    for index, record in enumerate(records):
        payload = record.get("payload")
        if record.get("type") == "turn_context":
            if include_metadata and isinstance(payload, dict):
                if "model" in payload:
                    current_model = strip_free_marker(_metadata_text(payload.get("model")))
                if "effort" in payload:
                    current_effort = _metadata_text(payload.get("effort"))
            continue
        if not isinstance(payload, dict):
            continue
        stamp = _timestamp_text(record.get("timestamp")) if include_metadata else ""
        if record.get("type") == "event_msg" and payload.get("type") == "user_message":
            if text := _text_content(payload.get("message")):
                if not _is_codex_internal_content(text):
                    event_users.append((index, text, stamp, current_model, current_effort))
        if record.get("type") != "response_item" or payload.get("type") != "message":
            continue
        role = payload.get("role")
        if role == "assistant" and include_agent:
            if text := _text_content(payload.get("content")):
                agents.append((
                    index, text, str(payload.get("phase") or ""), stamp,
                    current_model, current_effort,
                ))
        if role != "user":
            continue
        text = _codex_user_text(payload.get("content"))
        metadata = payload.get("internal_chat_message_metadata_passthrough")
        kinds = metadata.get("content_item_kinds") if isinstance(metadata, dict) else None
        if kinds == ["user.goal"]:
            if prompt := _codex_goal_prompt(text):
                goals.append((index, prompt, stamp, current_model, current_effort))
        elif text and not _is_codex_internal_content(text):
            if isinstance(kinds, list):
                if any(isinstance(item, str) and item.startswith("user.")
                       and item not in {"user.goal", "user.goal.omitted"} for item in kinds):
                    typed_users.append((index, text, stamp, current_model, current_effort))
            else:
                plain_users.append((index, text, stamp, current_model, current_effort))
    # Goal edits have their own provenance and coexist with legacy input
    # events. Ordinary Codex input can appear in both event and response form.
    users = (typed_users or event_users or plain_users) + goals
    ordered = [
        (index, "user", text, "", stamp, model, effort)
        for index, text, stamp, model, effort in users
    ]
    ordered.extend(
        (index, "agent", text, phase, stamp, model, effort)
        for index, text, phase, stamp, model, effort in agents
    )
    for _, role, text, phase, stamp, model, effort in sorted(ordered):
        turn = {"role": role, "text": text}
        if include_metadata:
            if phase:
                turn["phase"] = phase
            if stamp:
                turn["at"] = stamp
            if model:
                turn["model"] = model
            if effort:
                turn["effort"] = effort
        turns.append(turn)
    print(f"turns={len(turns)}", file=sys.stderr)
    return turns


def conversation_for_session(
    entry: dict[str, Any], *, include_metadata: bool = False,
) -> list[dict[str, str]]:
    """Return ordered, human-readable user and agent turns for one runtime id.

    Prompt extraction remains the compatibility path for providers without a
    transcript. Codex goal objectives with explicit user provenance are shown as
    /goal prompts. Tool calls, tool results, and injected context are omitted.
    Parameters: entry - exact registered session; include_metadata - retain per-turn
        timestamps, phases, model ids and reasoning effort when recorded.
    Returns: conversation turns with generated user-turn context removed.
    """
    print(f"entry={object.__repr__(entry)} include_metadata={include_metadata}", file=sys.stderr)
    kind = str(entry.get("kind") or "")
    records = list(_records(_transcript_files(entry))) if kind not in {"cline", "opencode", "vibe"} else []
    turns: list[dict[str, str]] = []
    if kind in CODEX_TRANSCRIPT_KINDS:
        turns = _codex_history_turns(records, include_metadata=include_metadata, include_agent=True)
    elif kind == "claude":
        seen_assistant_ids: set[str] = set()
        for record in records:
            role = record.get("type")
            if role == "user":
                text = _user_prompt(record, kind)
            elif role == "assistant":
                message = record.get("message")
                text = _text_content(message.get("content")) if isinstance(message, dict) else ""
                if not text:
                    continue
                identifier = str(message.get("id") or "") if isinstance(message, dict) else ""
                if identifier and identifier in seen_assistant_ids:
                    continue
                if identifier:
                    seen_assistant_ids.add(identifier)
            else:
                continue
            if text:
                turn = {"role": "agent" if role == "assistant" else "user", "text": text}
                if include_metadata and role == "assistant" and isinstance(message, dict):
                    if stop_reason := message.get("stop_reason"):
                        turn["phase"] = str(stop_reason)
                if include_metadata and (stamp := _timestamp_text(record.get("timestamp"))):
                    turn["at"] = stamp
                turns.append(turn)
    elif kind == "cline":
        runtime_id = str(entry.get("runtime_session_id") or "")
        env = entry.get("launch_env") or {}
        if runtime_id and isinstance(env, dict):
            home = Path(str(env.get("CLINE_HOME") or Path.home() / ".cline")).expanduser()
            path = home / "data" / "sessions" / runtime_id / f"{runtime_id}.messages.json"
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                messages = data.get("messages", []) if isinstance(data, dict) else []
                for message in messages if isinstance(messages, list) else []:
                    if isinstance(message, dict) and message.get("role") in {"user", "assistant"}:
                        if text := _text_content(message.get("content")):
                            turn = {"role": "agent" if message["role"] == "assistant" else "user", "text": text}
                            if include_metadata and (stamp := _timestamp_text(message.get("timestamp") or message.get("createdAt") or message.get("ts"))):
                                turn["at"] = stamp
                            turns.append(turn)
            except (OSError, json.JSONDecodeError) as error:
                logger.debug("cline conversation unavailable id=%s error=%s", runtime_id, error)
    elif kind == "opencode":
        runtime_id = str(entry.get("runtime_session_id") or "")
        env = entry.get("launch_env") or {}
        if runtime_id and isinstance(env, dict):
            turns = _opencode_conversation(runtime_id, env, include_metadata=include_metadata)
    elif kind == "grok":
        chunk_role = ""
        chunk_index: object = None
        chunks: list[str] = []
        chunk_stamp = ""

        def flush_chunks() -> None:
            """Emit buffered Grok stream chunks as one conversation turn."""
            if chunks:
                if text := "".join(chunks).strip():
                    turn = {"role": chunk_role, "text": text}
                    if include_metadata and chunk_stamp:
                        turn["at"] = chunk_stamp
                    turns.append(turn)
                chunks.clear()

        for record in records:
            params = record.get("params")
            update = params.get("update") if isinstance(params, dict) else None
            if not isinstance(update, dict):
                continue
            update_type = update.get("sessionUpdate")
            if update_type in {"user_message_chunk", "agent_message_chunk"}:
                role = "user" if update_type == "user_message_chunk" else "agent"
                index = (update.get("_meta") or {}).get("promptIndex")
                if role != chunk_role or index != chunk_index:
                    flush_chunks()
                    chunk_stamp = _timestamp_text(record.get("timestamp") or record.get("time")) if include_metadata else ""
                chunk_role, chunk_index = role, index
                content = update.get("content")
                if isinstance(content, dict) and content.get("type") == "text":
                    chunks.append(str(content.get("text") or ""))
                    if include_metadata:
                        chunk_stamp = _timestamp_text(record.get("timestamp") or record.get("time")) or chunk_stamp
                continue
            flush_chunks()
            chunk_role, chunk_index = "", None
            if update_type == "turn_completed" and turns and turns[-1]["role"] == "agent":
                if include_metadata:
                    turns[-1]["phase"] = "end_turn"
                continue
            if update_type in {"user_message", "agent_message"}:
                if text := _text_content(update.get("content") or update.get("text")):
                    turn = {"role": "user" if update_type == "user_message" else "agent", "text": text}
                    if include_metadata and (stamp := _timestamp_text(record.get("timestamp") or record.get("time"))):
                        turn["at"] = stamp
                    turns.append(turn)
        flush_chunks()
    elif kind == "vibe":
        for record in _vibe_chat_records(entry):
            message = record["message"]
            role = message.get("role")
            if role == "user" and record.get("source") == "injection":
                continue
            # _text_content keeps only text parts, so assistant reasoning and
            # tool_call parts never enter the printed history.
            if text := _text_content(message.get("content")):
                turns.append({"role": "agent" if role == "assistant" else "user", "text": text})
    else:
        turns = [{"role": "user", "text": text} for text in prompts_for_session(entry)]

    visible_turns = []
    for turn in turns:
        if turn["role"] != "user":
            visible_turns.append(turn)
        elif text := _clean_history_prompt(turn["text"], kind):
            visible_turns.append({**turn, "text": text})
    turns = visible_turns
    initial = _clean_history_prompt(str(entry.get("copy_prompt") or ""), kind)
    first_user = next((turn for turn in turns if turn["role"] == "user"), None)
    if initial and (first_user is None or first_user["text"] != initial):
        turns.insert(0, {"role": "user", "text": initial})
    logger.info("conversation read session=%s kind=%s turns=%d", entry.get("id") or "(unknown)", kind, len(turns))
    print(f"turns=<redacted count={len(turns)}>", file=sys.stderr)
    return turns


def discussion_for_session(entry: dict[str, Any]) -> list[dict[str, str]]:
    """Keep completed replies, turn times, model settings, and confirmed work.

    Model and effort values follow each recorded Codex-family turn context.
    """
    discussion: list[dict[str, str]] = []
    agent_messages: list[dict[str, str]] = []
    kind = str(entry.get("kind") or "")
    intervals = _codex_work_intervals(entry) if kind in CODEX_TRANSCRIPT_KINDS else []
    user_at = ""

    def work_summary(final_at: str, count: int) -> str:
        """Describe observed agent activity without inventing a missing duration."""
        count_text = f"{count} message{'s' if count != 1 else ''}"
        if user_at and final_at and intervals:
            started = datetime.fromisoformat(user_at)
            finished = datetime.fromisoformat(final_at)
            if finished >= started:
                seconds = sum(
                    (min(finished, end) - max(started, start)).total_seconds()
                    for start, end in intervals
                    if min(finished, end) > max(started, start)
                )
                if seconds > 0:
                    minutes = max(1, round(seconds / 60))
                    hours, remainder = divmod(minutes, 60)
                    duration = (
                        f"{hours}h {remainder} minute{'s' if remainder != 1 else ''}"
                        if hours and remainder else f"{hours}h" if hours
                        else f"{minutes} minute{'s' if minutes != 1 else ''}"
                    )
                    return f"Agent finished in {duration} with {count_text}"
        return f"Agent finished after {count_text}"

    def flush_agent_messages(*, next_user: bool) -> None:
        """Move a completed agent-message batch into the rendered discussion."""
        if agent_messages:
            final = agent_messages[-1]
            completed = (
                next_user or kind not in {"codex", "claude", "grok"}
                or final.get("phase") in {"final_answer", "end_turn"}
            )
            if completed:
                stamp = final.get("at", "")
                model_metadata = {
                    key: final[key] for key in ("model", "effort") if final.get(key)
                }
                discussion.append({"role": "work", "text": work_summary(stamp, len(agent_messages)),
                                   **model_metadata,
                                   **({"at": stamp} if stamp else {})})
                discussion.append({"role": "agent", "text": final["text"],
                                   **model_metadata, **({"at": stamp} if stamp else {})})
            agent_messages.clear()

    for turn in conversation_for_session(entry, include_metadata=True):
        if turn["role"] == "user":
            flush_agent_messages(next_user=True)
            stamp = turn.get("at", "")
            if not discussion and not stamp:
                stamp = _timestamp_text(entry.get("created_at"))
            model_metadata = {
                key: turn[key] for key in ("model", "effort") if turn.get(key)
            }
            discussion.append({"role": "user", "text": turn["text"],
                               **model_metadata, **({"at": stamp} if stamp else {})})
            user_at = stamp
        elif discussion:
            agent_messages.append(turn)
    flush_agent_messages(next_user=False)
    logger.info("discussion grouped session=%s rows=%d", entry.get("id") or "(unknown)", len(discussion))
    return discussion


def _popup_turn(turn: str | dict[str, str]) -> str:
    """Format one turn without an ordinal, with user text on the right."""
    if isinstance(turn, str):
        return f"{turn}\n\n"

    def model_effort_label() -> str:
        """Format model settings shared by prompt and completed-work rows."""
        metadata = []
        if model := _metadata_text(turn.get("model")):
            metadata.append(f"Model: {model}")
        if effort := _metadata_text(turn.get("effort")):
            metadata.append(f"Reasoning effort: {effort}")
        return " | ".join(metadata)

    if turn["role"] == "work":
        metadata = model_effort_label()
        suffix = f" | {metadata}" if metadata else ""
        return f"{turn['text']}{suffix}\n\n"
    user = turn["role"] == "user"
    indent = "\t" if user else ""
    content = turn["text"].replace("\n", "\n" + indent)
    if user:
        metadata = model_effort_label()
        if metadata:
            return f"{indent}{metadata}\n{indent}{content}\n\n"
    return f"{indent}{content}\n\n"


def _popup_message_layout(prompts: list[str | dict[str, str]]) -> tuple[str, list[int]]:
    """Build popup text and the character offset at which each turn starts."""
    chunks = [_popup_turn(turn) for turn in prompts]
    if not chunks:
        return "No user prompts were found for this session.\n", []

    starts = []
    offset = 0
    for chunk in chunks:
        starts.append(offset)
        offset += len(chunk)
    return "".join(chunks).rstrip() + "\n", starts


def _handle_history_navigation(
    key_name: str | None,
    control_down: bool,
    cursor_offset: int,
    message_starts: list[int],
    move_cursor: Callable[[int], None],
) -> bool:
    """Move to the adjacent turn for Ctrl+Up/Down, consuming both keys."""
    if not control_down or key_name not in {"Up", "Down"}:
        return False

    current_index = max(
        (index for index, offset in enumerate(message_starts) if offset <= cursor_offset),
        default=None,
    )
    if current_index is not None:
        target_index = current_index - 1 if key_name == "Up" else current_index + 1
        if 0 <= target_index < len(message_starts):
            move_cursor(message_starts[target_index])
    return True


def _popup_response_status(response: int, close_responses: Iterable[int]) -> int:
    """Treat dialog close and Escape responses as a successful dismissal."""
    return 0 if response in close_responses else int(response)


def _history_navigation_labels(
    total_lines: int,
    first_visible_line: int,
    last_visible_line: int,
) -> tuple[str, str]:
    """Describe logical transcript lines outside the visible text range."""
    total_lines = max(0, total_lines)
    if total_lines == 0:
        return "… 0 lines available above", "… 0 lines below"

    first_visible_line = min(max(0, first_visible_line), total_lines - 1)
    last_visible_line = min(
        max(first_visible_line, last_visible_line),
        total_lines - 1,
    )
    lines_above = first_visible_line
    lines_below = total_lines - last_visible_line - 1
    above_unit = "line" if lines_above == 1 else "lines"
    below_unit = "line" if lines_below == 1 else "lines"
    return (
        f"… {lines_above} {above_unit} available above",
        f"… {lines_below} {below_unit} below",
    )


def _update_prompt_history_navigation(
    text_view,
    adjustment,
    above_label,
    below_label,
) -> None:
    """Refresh sticky line counts from the text view's current scroll range."""
    buffer = text_view.get_buffer()
    total_lines = buffer.get_line_count()
    if total_lines <= 0:
        above_label.set_text("… 0 lines available above")
        below_label.set_text("… 0 lines below")
        return

    scroll_top = max(0, int(adjustment.get_value()))
    scroll_bottom = max(
        scroll_top,
        int(adjustment.get_value() + adjustment.get_page_size()) - 1,
    )
    first_iter, _ = text_view.get_line_at_y(scroll_top)
    last_iter, _ = text_view.get_line_at_y(scroll_bottom)
    above_text, below_text = _history_navigation_labels(
        total_lines,
        first_iter.get_line(),
        last_iter.get_line(),
    )
    above_label.set_text(above_text)
    below_label.set_text(below_text)


#: Maximum share of the screen (monitor work area) that the history popup may
#: cover. The popup is sized at this share of the focused window but hard-capped
#: at this share of the screen, so it never takes more than 3/4 of the screen;
#: taller content scrolls behind the always-visible right-edge scrollbar.
POPUP_SCREEN_SHARE = 0.75


def _screen_cap(screen_rect) -> tuple[int, int]:
    """Compute the hard maximum popup size from one monitor work area.

    Parameters: screen_rect - monitor work area exposing width and height.
    Returns: (max_width, max_height) at POPUP_SCREEN_SHARE of the work area.
    """
    print(f"screen_rect={screen_rect}")
    result = (
        max(1, int(screen_rect.width * POPUP_SCREEN_SHARE)),
        max(1, int(screen_rect.height * POPUP_SCREEN_SHARE)),
    )
    print(result)
    return result


def _popup_geometry(rect, screen_rect) -> tuple[int, int, int, int]:
    """Compute the popup size and top-left corner inside one reference rect.

    Parameters: rect - focused window frame extents exposing x, y, width, and height; screen_rect - monitor work area whose POPUP_SCREEN_SHARE share is the hard size cap.
    Returns: (width, height, popup_x, popup_y) at POPUP_SCREEN_SHARE of the rect, capped at POPUP_SCREEN_SHARE of screen_rect, centered within the rect.
    """
    print(f"rect={rect} screen_rect={screen_rect}")
    max_width, max_height = _screen_cap(screen_rect)
    width = min(max(1, int(rect.width * POPUP_SCREEN_SHARE)), max_width)
    height = min(max(1, int(rect.height * POPUP_SCREEN_SHARE)), max_height)
    popup_x = rect.x + (rect.width - width) // 2
    popup_y = rect.y + (rect.height - height) // 2
    result = (width, height, popup_x, popup_y)
    print(result)
    return result


def _run_history_popup(title: str, body: str, message_starts: list[int]) -> int:
    """Show conversation with live line counts and message navigation.

    Parameters: title - popup title; body - formatted conversation; message_starts - offsets of each conversation entry.
    Returns: normalized GTK dismissal status.
    """
    print(f"title={title} body={body} message_starts={message_starts}")
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, Gtk, Pango

    dialog = Gtk.Dialog(title=title, flags=Gtk.DialogFlags.MODAL)
    display = Gdk.Display.get_default()
    active_window = Gdk.Screen.get_default().get_active_window()
    rect = active_window.get_frame_extents() if active_window is not None else None
    monitor = display.get_monitor_at_window(active_window) if active_window is not None else None
    screen_rect = monitor.get_workarea() if monitor is not None else None
    if screen_rect is None or screen_rect.width <= 0 or screen_rect.height <= 0:
        screen_rect = display.get_primary_monitor().get_workarea()
    if rect is None or rect.width <= 0 or rect.height <= 0:
        rect = screen_rect
    width, height, popup_x, popup_y = _popup_geometry(rect, screen_rect)
    dialog.set_default_size(width, height)
    # Hard cap: even when the window manager or the content's minimum size would
    # enlarge the dialog, never let it exceed POPUP_SCREEN_SHARE of the screen.
    max_width, max_height = _screen_cap(screen_rect)
    hints = Gdk.Geometry()
    hints.max_width = max_width
    hints.max_height = max_height
    dialog.set_geometry_hints(None, hints)
    dialog.add_button("Close", Gtk.ResponseType.CLOSE)

    scrolled = Gtk.ScrolledWindow()
    # Vertical scrollbar always visible on the right edge, like a web page;
    # word wrap makes the horizontal scrollbar unnecessary.
    scrolled.set_policy(Gtk.PolicyType.ALWAYS, Gtk.PolicyType.AUTOMATIC)
    scrolled.set_shadow_type(Gtk.ShadowType.IN)
    text_view = Gtk.TextView()
    text_view.set_editable(False)
    text_view.set_cursor_visible(True)
    text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
    text_view.set_left_margin(12)
    text_view.set_right_margin(12)
    text_view.modify_font(Pango.FontDescription("Monospace 11"))
    buffer = text_view.get_buffer()
    buffer.set_text(body.rstrip("\n"))
    scrolled.add(text_view)

    above_label = Gtk.Label()
    above_label.set_xalign(0.0)
    above_label.set_margin_start(12)
    below_label = Gtk.Label()
    below_label.set_xalign(0.0)
    below_label.set_margin_start(12)
    content = dialog.get_content_area()
    content.pack_start(above_label, False, False, 0)
    content.pack_start(scrolled, True, True, 0)
    content.pack_start(below_label, False, False, 0)
    dialog.set_focus(text_view)

    adjustment = scrolled.get_vadjustment()

    def refresh(*_args) -> None:
        """Update the edge counters when scrolling or resizing the popup."""
        _update_prompt_history_navigation(
            text_view, adjustment, above_label, below_label,
        )

    adjustment.connect("value-changed", refresh)
    adjustment.connect("changed", refresh)
    text_view.connect("size-allocate", refresh)

    def move_cursor(offset: int) -> None:
        """Move the insertion point and scroll its turn into view."""
        target = buffer.get_iter_at_offset(offset)
        buffer.place_cursor(target)
        text_view.scroll_to_iter(target, 0.0, False, 0.0, 0.0)

    def on_key_press(_view: object, event: object) -> bool:
        """Handle message navigation before Gtk's default key binding."""
        return _handle_history_navigation(
            Gdk.keyval_name(event.keyval),
            bool(event.state & Gdk.ModifierType.CONTROL_MASK),
            buffer.get_iter_at_mark(buffer.get_insert()).get_offset(),
            message_starts,
            move_cursor,
        )

    text_view.connect("key-press-event", on_key_press)
    dialog.show_all()
    dialog.move(popup_x, popup_y)
    refresh()
    response = dialog.run()
    dialog.destroy()
    status = _popup_response_status(response, (
        Gtk.ResponseType.CLOSE,
        Gtk.ResponseType.DELETE_EVENT,
        Gtk.ResponseType.CANCEL,
        Gtk.ResponseType.NONE,
    ))
    print(status)
    return status


def show_prompt_history_popup(title: str, prompts: list[str | dict[str, str]]) -> int:
    """Show live line counts and Ctrl+Up/Down conversation navigation."""
    ensure_gui_session_env()
    body, message_starts = _popup_message_layout(prompts)
    try:
        status = _run_history_popup(title, body, message_starts)
    except Exception as exc:
        logger.error("prompt history popup failed: %s", exc)
        return 2
    logger.info("prompt history popup closed status=%s", status)
    return status
