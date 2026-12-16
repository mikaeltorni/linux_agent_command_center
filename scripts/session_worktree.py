#!/usr/bin/env python3
"""Resolve linked Git worktrees from recorded agent tool activity.

Codex, Claude, Grok, Vibe, and Antigravity expose different transcript shapes
while their native TUIs often keep the launch directory in status fields. This
module scans each provider's structured tool records, validates standard
linked-worktree roots across routed owner repositories, and retains the latest
selection plus the set of live worktrees used by each session for status
surfaces.
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from acc_logging_utils import get_logger, log_call
from agent_workflow_status import assigned_workflow_path

logger = get_logger(__name__)

_WORKDIR_JSON_RE = re.compile(r'"workdir"\s*:\s*"((?:\\.|[^"\\])*)"')
_WORKDIR_SOURCE_RE = re.compile(r"\bworkdir\s*:\s*['\"]([^'\"]+)['\"]")
_ABS_PATH_RE = re.compile(r"/[\w.][\w.@%+/-]*")

# Tail window per transcript file after the cold full scan. Active worktree
# targets repeat across tool records, so bounded refreshes stay cheap even for
# multi-megabyte transcripts.
_TAIL_BYTES = 262_144

# A tracker process performs one complete line-by-line scan per native session,
# then only inspects appended transcript tails. The selected linked worktree is
# sticky until another validated tool target appears or that worktree vanishes.
_SCANNED_SESSIONS: set[tuple[str, str, str, str]] = set()
_SESSION_WORKTREES: dict[tuple[str, str, str, str], str] = {}
_SESSION_ALL_WORKTREES: dict[tuple[str, str, str, str], set[str]] = {}


def _session_files(session_id: str, codex_home: str) -> list[Path]:
    """Return rollout files for ``session_id``, newest first."""
    if not session_id or not codex_home:
        return []
    root = Path(codex_home).expanduser() / "sessions"
    if not root.is_dir():
        return []
    try:
        files = list(root.rglob(f"*{session_id}.jsonl"))
        return sorted(files, key=lambda path: path.stat().st_mtime, reverse=True)
    except OSError as exc:
        logger.warning("session rollout scan failed id=%s: %s", session_id, exc)
        return []


def latest_codex_effort_checkpoint(session_id: str, codex_home: str) -> tuple[float, str] | None:
    """Read the latest native settings checkpoint owned by this conversation.

    Parameters: session_id - exact conversation ID; codex_home - saved account home.
    Returns: checkpoint epoch and observed effort label, or None without a match.
    """
    print(f"session_id={session_id} codex_home={codex_home}", file=sys.stderr)
    from agent_model_catalog import CODEX_STATUS_EFFORTS

    result = None
    if not re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", session_id):
        print(result, file=sys.stderr)
        return result
    paths = _session_files(session_id, codex_home)
    if len(paths) != 1:
        print(result, file=sys.stderr)
        return result
    try:
        with paths[0].open("rb") as stream:
            meta = json.loads(stream.readline())
            if meta.get("type") == "session_meta" and meta.get("payload", {}).get("id") == session_id:
                for line in stream:
                    if b'"thread_settings_applied"' not in line:
                        continue
                    try:
                        item = json.loads(line)
                        payload = item.get("payload") or {}
                        if (item.get("type") != "event_msg" or payload.get("type") != "thread_settings_applied"
                                or payload.get("thread_id") != session_id):
                            continue
                        effort = payload["thread_settings"]["reasoning_effort"]
                        if effort is None or effort == "none":
                            effort = "default"
                        timestamp = datetime.fromisoformat(item["timestamp"])
                        if effort in CODEX_STATUS_EFFORTS and timestamp.tzinfo is not None:
                            result = (timestamp.timestamp(), effort)
                    except (AttributeError, KeyError, TypeError, ValueError):
                        continue
    except (AttributeError, OSError, TypeError, ValueError):
        pass
    print(result, file=sys.stderr)
    return result


def latest_provider_rollout_turn(session_id: str, codex_home: str) -> tuple[str, float, str, int] | None:
    """Read the latest native turn boundary for a registered provider rollout.

    Parameters: session_id - exact conversation ID; codex_home - saved provider home.
    Returns: turn ID, start epoch in seconds, final event and end epoch in nanoseconds
        (zero while open), or None without a unique rollout.
    """
    print(f"session_id={session_id} codex_home={codex_home}", file=sys.stderr)
    paths = _session_files(session_id, codex_home) if re.fullmatch(
        r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", session_id
    ) else []
    result = read_provider_rollout_turn(paths[0], session_id) if len(paths) == 1 else None
    print(result, file=sys.stderr)
    return result


def read_provider_rollout_turn(path: Path, session_id: str) -> tuple[str, float, str, int] | None:
    """Read the latest native turn from a specific rollout with matching metadata.

    Parameters: path - exact native rollout path; session_id - expected conversation ID.
    Returns: turn ID, start epoch, final event and end epoch in nanoseconds, or None.
    """
    print(f"path={path} session_id={session_id}", file=sys.stderr)
    from agent_workflow_status import parse_native_workflow_event

    result = None
    try:
        with path.open(encoding="utf-8") as stream:
            meta = json.loads(stream.readline())
            if meta.get("type") != "session_meta" or (meta.get("payload") or {}).get("id") != session_id:
                print(result, file=sys.stderr)
                return result
            for line in stream:
                if not any(marker in line for marker in ('"task_started"', '"task_complete"', '"turn_aborted"', '"thread_rolled_back"')):
                    continue
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(item, dict) or item.get("type") != "event_msg":
                    continue
                payload = item.get("payload")
                if not isinstance(payload, dict):
                    continue
                if payload.get("type") == "thread_rolled_back":
                    result = None
                    continue
                if result and payload.get("type") in {"task_complete", "turn_aborted"} and not payload.get("turn_id"):
                    item["payload"] = {**payload, "turn_id": result[0]}
                event = parse_native_workflow_event(item)
                if event is None:
                    continue
                selector, turn_id, timestamp, _continued = event
                if selector == "task_started":
                    result = (turn_id, timestamp, selector, 0)
                elif result and result[0] == turn_id:
                    result = (turn_id, result[1], selector, int(timestamp * 1_000_000_000))
    except (OSError, ValueError, AttributeError):
        result = None
    print(result, file=sys.stderr)
    return result


def _decode_json_string(value: str) -> str:
    """Decode a JSON-escaped string captured from a rollout payload."""
    try:
        decoded = json.loads(f'"{value}"')
    except (TypeError, ValueError):
        return value
    return decoded if isinstance(decoded, str) else value


def _workdirs_from_value(value: Any) -> Iterable[str]:
    """Yield workdir values from structured or source-code tool payloads."""
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"workdir", "working_directory"} and isinstance(child, str):
                yield child
            yield from _workdirs_from_value(child)
        return
    if isinstance(value, list):
        for child in value:
            yield from _workdirs_from_value(child)
        return
    if not isinstance(value, str):
        return
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        parsed = None
    if parsed is not None and parsed != value:
        yield from _workdirs_from_value(parsed)
    for match in _WORKDIR_JSON_RE.finditer(value):
        yield _decode_json_string(match.group(1))
    for match in _WORKDIR_SOURCE_RE.finditer(value):
        yield match.group(1)


def _codex_tool_inputs(record: dict[str, Any]) -> Iterable[Any]:
    """Yield Codex executed tool inputs, excluding outputs and chat text.

    Live Codex records wrap ``exec_command`` / ``apply_patch`` in a
    ``custom_tool_call`` whose ``input`` is JavaScript source. ``workdir``
    often stays on the launch checkout while the ``cmd`` or patch file path
    names a linked worktree. Command stdout lives on separate
    ``custom_tool_call_output`` records and must not be scanned.

    Args:
        record: One JSONL rollout object (top-level or ``payload``-wrapped).

    Yields:
        Tool-input values (``input``, plus structured ``cmd`` / ``workdir``
        fields when present on the call object itself).
    """
    payload = record.get("payload")
    sources = []
    if isinstance(payload, dict):
        sources.append(payload)
    sources.append(record)
    for source in sources:
        if source.get("type") != "custom_tool_call":
            continue
        if "input" in source:
            yield source["input"]
        for key in ("cmd", "command", "workdir", "working_directory", "cwd"):
            if key in source:
                yield source[key]


def _rollout_workdirs(
    session_files: Iterable[Path], *, tail_only: bool = False
) -> Iterable[str]:
    """Yield Codex tool-input workdirs and absolute paths in transcript order.

    Only ``custom_tool_call`` inputs count: exec ``cmd`` text, apply-patch
    file paths, and explicit ``workdir`` / ``working_directory`` fields.
    Tool output (``custom_tool_call_output``, command stdout, ``git worktree
    list`` dumps) is ignored so listed trees cannot steal the title.

    Args:
        session_files: Rollout JSONL paths, newest first.
        tail_only: Read only each file's bounded tail after the cold full scan.
    """
    for path in reversed(list(session_files)):
        try:
            lines: Iterable[str]
            if tail_only:
                lines = _tail_lines(path)
            else:
                lines = path.open(encoding="utf-8")
            try:
                for line in lines:
                    try:
                        record = json.loads(line)
                    except (TypeError, ValueError):
                        continue
                    if not isinstance(record, dict):
                        continue
                    for value in _codex_tool_inputs(record):
                        yield from _workdirs_from_value(value)
                        yield from _absolute_paths_from_value(value)
            finally:
                close = getattr(lines, "close", None)
                if close is not None:
                    close()
        except OSError as exc:
            logger.warning("session rollout read failed path=%s: %s", path, exc)


def _path_is_dir(path: Path) -> bool:
    """Return whether ``path`` is a directory, treating permission errors as no."""
    try:
        return path.is_dir()
    except OSError as exc:
        logger.debug("directory probe failed path=%s: %s", path, exc)
        return False


def _git_marker_kind(marker: Path) -> str:
    """Return ``dir``, ``file``, or ``""`` for a ``.git`` marker.

    Unreadable markers (``/var/lib/docker/.git``) must not abort a scan.
    """
    try:
        if marker.is_dir():
            return "dir"
        if marker.is_file():
            return "file"
    except OSError as exc:
        logger.debug("git marker unreadable path=%s: %s", marker, exc)
    return ""


def linked_worktree_root(path: str | Path) -> str:
    """Return the linked Git worktree root containing ``path``, or ``""``.

    Unlike launch-repository-only validation, this deliberately accepts a
    linked worktree owned by a sibling repository. Setup-family routing often
    starts an agent from one project and moves implementation into the actual
    owner repository. Primary checkouts are rejected: standard Git linked
    worktrees have a ``.git`` file pointing into the common repository.

    Args:
        path: Absolute candidate directory or a file/directory beneath it.

    Returns:
        The resolved linked-worktree root, or an empty string for main
        checkouts, missing paths, unreadable paths, and non-Git paths.
    """
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        return ""
    # Tool inputs often name a file that does not exist yet. Walk to the first
    # existing directory, then locate the nearest Git marker without spawning
    # one ``git`` process per repeated transcript path.
    while not _path_is_dir(candidate) and candidate != candidate.parent:
        candidate = candidate.parent
    for root in (candidate, *candidate.parents):
        marker = root / ".git"
        kind = _git_marker_kind(marker)
        if kind == "dir":
            return ""
        if kind != "file":
            continue
        try:
            marker_text = marker.read_text(encoding="utf-8").strip()
            if not marker_text.startswith("gitdir:"):
                return ""
            gitdir_text = marker_text.removeprefix("gitdir:").strip()
            gitdir = Path(gitdir_text)
            if not gitdir.is_absolute():
                gitdir = marker.parent / gitdir
            # A linked worktree points directly to ``.git/worktrees/<name>``.
            # Submodules also use .git files, but point below ``modules`` and
            # must not become the session's outer worktree title.
            if gitdir.parent.name != "worktrees" or not _path_is_dir(gitdir):
                return ""
            return str(root.resolve())
        except OSError as exc:
            logger.debug("linked worktree marker failed path=%s: %s", marker, exc)
            continue
    return ""


def _session_cache_key(
    kind: str, session_id: str, project_path: str, provider_home: str
) -> tuple[str, str, str, str]:
    """Return the in-process cache key for one provider transcript."""
    return (
        (kind or "").strip().lower(),
        (session_id or "").strip(),
        str(Path(project_path).expanduser()),
        str(Path(provider_home).expanduser()) if provider_home else "",
    )


def _cached_worktree(key: tuple[str, str, str, str]) -> str:
    """Return a still-valid cached linked worktree for ``key``."""
    cached = _SESSION_WORKTREES.get(key, "")
    if cached and linked_worktree_root(cached):
        return cached
    _SESSION_WORKTREES.pop(key, None)
    return ""


def _remember_worktree(
    key: tuple[str, str, str, str], root: str, *, source: str
) -> str:
    """Cache ``root`` and log only genuine worktree-selection transitions."""
    previous = _SESSION_WORKTREES.get(key, "")
    _SESSION_WORKTREES[key] = root
    if previous != root:
        logger.info(
            "session worktree selected kind=%s id=%s source=%s root=%s",
            key[0],
            key[1],
            source,
            root,
        )
    return root


def _remember_all_worktrees(key: tuple[str, str, str, str], roots: Iterable[str]) -> None:
    """Retain validated tool targets across bounded transcript tail scans."""
    known = _SESSION_ALL_WORKTREES.setdefault(key, set())
    before = len(known)
    known.update(root for root in roots if linked_worktree_root(root))
    if len(known) != before:
        logger.info("session worktree set changed kind=%s id=%s count=%s", key[0], key[1], len(known))


def worktree_count_mark(count: int) -> str:
    """Return the session mark ``·N`` when at least two linked worktrees exist.

    Args:
        count: Distinct live linked-worktree roots for one session.

    Returns:
        ``·N`` with no space between the center dot and the integer when
        ``count >= 2``, otherwise an empty string.
    """
    if count < 2:
        return ""
    return f"·{count}"


def with_worktree_count_mark(text: str, count: int) -> str:
    """Append `` ·N`` to ``text`` when ``count`` is at least two.

    Args:
        text: Existing title or worktree identity.
        count: Distinct live linked-worktree roots for one session.

    Returns:
        ``text`` unchanged when there are fewer than two worktrees, otherwise
        ``text`` plus a space and :func:`worktree_count_mark`.
    """
    mark = worktree_count_mark(count)
    if not mark:
        return text
    return f"{text} {mark}"


_PROVIDER_TRANSCRIPT_KINDS = frozenset({"claude", "grok", "vibe", "antigravity"})
_SEQUENCED_PROVIDER_KINDS = frozenset({"claude", "vibe", "antigravity"})


def _provider_home_for_kind(kind: str, codex_home: str = "") -> str:
    """Return the transcript home used as the scan-cache key for ``kind``.

    Parameters: kind - ACC agent kind; codex_home - optional Codex or Vibe home override.
    Returns: resolved transcript home directory path, or codex_home when no provider-specific home applies.
    """
    print(f"kind={kind} codex_home={codex_home}", file=sys.stderr)
    normalized = (kind or "").strip().lower()
    if normalized == "claude":
        result = str(
            Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
        )
    elif normalized == "grok":
        result = str(Path(os.environ.get("GROK_HOME") or Path.home() / ".grok").expanduser())
    elif normalized == "vibe":
        result = str(
            Path(
                os.environ.get("VIBE_HOME") or codex_home or Path.home() / ".vibe"
            ).expanduser()
        )
    elif normalized == "antigravity":
        result = str(
            Path(
                os.environ.get("ANTIGRAVITY_HOME")
                or Path.home() / ".gemini" / "antigravity-cli"
            ).expanduser()
        )
    else:
        result = codex_home or ""
    print(result, file=sys.stderr)
    return result


def _resolved_project_path(project_path: str) -> str:
    """Return the expanded, resolved project path used as a cache key."""
    fallback = Path(project_path).expanduser()
    try:
        return str(fallback.resolve())
    except OSError:
        return str(fallback)


@log_call(logger)
def linked_worktrees_for_kind(
    kind: str, session_id: str, project_path: str, codex_home: str = ""
) -> list[str]:
    """Return every live linked worktree supported by a session's tool evidence.

    The latest-worktree resolver performs the transcript scan and owns its
    provider-specific validation. This view shares that scan and also includes
    a linked worktree used as the launch directory.

    Parameters: kind - ACC agent kind (codex, claude, grok, vibe, antigravity, ...);
        session_id - runtime session id recorded for the ACC launch;
        project_path - original repository root recorded for the ACC launch;
        codex_home - Codex or Vibe home override, unused for other kinds.
    Returns: sorted absolute linked-worktree roots, empty when the session never
        left a main checkout.
    """
    print(
        f"kind={kind} session_id={session_id} project_path={project_path} codex_home={codex_home}",
        file=sys.stderr,
    )
    normalized = (kind or "").strip().lower()
    latest_worktree_for_kind(normalized, session_id, project_path, codex_home)
    project = _resolved_project_path(project_path)
    cache_kind = normalized if normalized in _PROVIDER_TRANSCRIPT_KINDS else "codex"
    key = _session_cache_key(
        cache_kind,
        session_id,
        project,
        _provider_home_for_kind(normalized, codex_home),
    )
    roots = {root for root in _SESSION_ALL_WORKTREES.get(key, ()) if linked_worktree_root(root)}
    launch_root = linked_worktree_root(project)
    if launch_root:
        roots.add(launch_root)
    result = sorted(roots)
    print(result, file=sys.stderr)
    return result


def repository_name_for_worktree(root: str) -> str:
    """Return the owning repository basename for a linked worktree path.

    Reads the ``.git`` gitdir pointer so a sibling-repo worktree still names
    its owner checkout without spawning ``git``.

    Args:
        root: Absolute linked-worktree directory.

    Returns:
        The repository directory name, or the worktree basename when the
        gitdir pointer cannot be parsed.
    """
    candidate = Path(root).expanduser()
    marker = candidate / ".git"
    if marker.is_file():
        try:
            marker_text = marker.read_text(encoding="utf-8").strip()
        except OSError:
            return candidate.name
        if marker_text.startswith("gitdir:"):
            gitdir_text = marker_text.removeprefix("gitdir:").strip()
            gitdir = Path(gitdir_text)
            if not gitdir.is_absolute():
                gitdir = marker.parent / gitdir
            if gitdir.parent.name == "worktrees":
                return gitdir.parent.parent.parent.name
    return candidate.name


@log_call(logger)
def format_linked_worktree_list(roots: Iterable[str]) -> str:
    """Format each linked worktree as ``repo  worktree  path``.

    Args:
        roots: Absolute linked-worktree directories. Invalid paths are skipped
            so a one-worktree or empty input cannot invent extra rows.

    Returns:
        Newline-joined rows, or ``""`` when nothing is a live linked worktree.
    """
    lines: list[str] = []
    for raw in roots:
        root = linked_worktree_root(raw)
        if not root:
            continue
        repo = repository_name_for_worktree(root)
        name = Path(root).name
        lines.append(f"{repo}  {name}  {root}")
    return "\n".join(lines)


@log_call(logger)
def session_worktree_list_text(
    kind: str, session_id: str, project_path: str, codex_home: str = ""
) -> str:
    """Return the display list of linked worktrees for one session.

    Args:
        kind: ACC agent kind.
        session_id: Runtime session id recorded for the ACC launch.
        project_path: Original repository root recorded for the ACC launch.
        codex_home: Codex home for codex-style kinds.

    Returns:
        The :func:`format_linked_worktree_list` text for that session.
    """
    roots = linked_worktrees_for_kind(kind, session_id, project_path, codex_home)
    logger.info(
        "session worktree list kind=%s id=%s count=%s",
        kind,
        session_id,
        len(roots),
    )
    return format_linked_worktree_list(roots)


def _scan_tail_only(key: tuple[str, str, str, str]) -> bool:
    """Mark ``key`` scanned and report whether only appended tails are needed."""
    if key in _SCANNED_SESSIONS:
        return True
    _SCANNED_SESSIONS.add(key)
    return False


@log_call(logger)
def latest_worktree_for_session(
    session_id: str,
    project_path: str,
    codex_home: str,
) -> str:
    """Return the latest valid linked worktree used by a session.

    Codex often keeps tool ``workdir`` on the launch checkout while the exec
    ``cmd`` or apply-patch file path names a nested linked worktree. This
    scan honors those tool *inputs* and ignores command stdout. A later
    main-checkout ``workdir`` does not erase an earlier linked-worktree path.

    Args:
        session_id: Native Codex session UUID recorded by ACC.
        project_path: Original repository root recorded for the ACC launch.
        codex_home: Codex home containing the session rollout files.

    Returns:
        An absolute linked-worktree path, falling back to ``project_path`` when
        the transcript has no valid worktree or cannot be read.
    """
    fallback = Path(project_path).expanduser()
    try:
        fallback = fallback.resolve()
    except OSError:
        pass
    key = _session_cache_key("codex", session_id, str(fallback), codex_home)
    selected_other = ""
    found_roots: set[str] = set()
    session_files = _session_files(session_id, codex_home)
    # Runtime ids can reach the registry before their transcript file appears.
    # Preserve the cold full scan for the first lookup that has actual input.
    tail_only = _scan_tail_only(key) if session_files else False
    for raw_workdir in _rollout_workdirs(session_files, tail_only=tail_only):
        candidate = Path(raw_workdir).expanduser()
        if not candidate.is_absolute():
            candidate = fallback / candidate
        candidate_root = linked_worktree_root(candidate)
        if candidate_root:
            selected_other = candidate_root
            found_roots.add(candidate_root)
    _remember_all_worktrees(key, found_roots)
    if selected_other:
        return _remember_worktree(key, selected_other, source="codex-tool-input")
    cached = _cached_worktree(key)
    if cached:
        return cached
    return str(fallback)


def _tail_lines(path: Path, max_bytes: int = _TAIL_BYTES) -> list[str]:
    """Return the trailing lines of ``path`` bounded to ``max_bytes``."""
    try:
        size = path.stat().st_size
        with path.open("rb") as stream:
            if size > max_bytes:
                stream.seek(size - max_bytes)
                stream.readline()  # drop the partial first line
            data = stream.read(max_bytes)
    except OSError as exc:
        logger.warning("transcript tail read failed path=%s: %s", path, exc)
        return []
    return data.decode("utf-8", errors="replace").splitlines()


def _claude_session_files(session_id: str, claude_home: str = "") -> list[Path]:
    """Return Claude Code transcript files for ``session_id``, oldest first.

    Claude Code stores one JSONL transcript per session under
    ``~/.claude/projects/<cwd-slug>/<session-id>.jsonl`` (``CLAUDE_CONFIG_DIR``
    overrides the home). Every record carries the session's live ``cwd``.
    """
    if not session_id:
        return []
    home = Path(
        claude_home or os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"
    ).expanduser()
    root = home / "projects"
    if not root.is_dir():
        return []
    try:
        files = list(root.glob(f"*/{session_id}.jsonl"))
        return sorted(files, key=lambda path: path.stat().st_mtime)
    except OSError as exc:
        logger.warning("claude transcript scan failed id=%s: %s", session_id, exc)
        return []


def _grok_sessions_root(grok_home: str = "") -> Path:
    """Return the Grok ``sessions`` directory under ``GROK_HOME``."""
    home = Path(grok_home or os.environ.get("GROK_HOME") or Path.home() / ".grok").expanduser()
    return home / "sessions"


def grok_recovery_turn_state(session_id: str, grok_home: str, requested_ns: int, boot_ns: int) -> tuple[str, int]:
    """Read the latest pre-boot turn of the exact Grok conversation.

    Parameters: session_id - native conversation id; grok_home - saved runtime home;
        requested_ns - ACC turn receipt time; boot_ns - current boot time.
    Returns: open, shutdown, interrupted or empty state, plus the end epoch in
        nanoseconds when interrupted and zero otherwise.
    """
    print(f"session_id={session_id} grok_home={grok_home} requested_ns={requested_ns} "
          f"boot_ns={boot_ns}", file=sys.stderr)
    from acc_runtime_history import timed_records, timestamp

    result = ("", 0)
    if not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", session_id):
        print(result, file=sys.stderr)
        return result
    try:
        files = list(_grok_sessions_root(grok_home).glob(f"*/{session_id}/events.jsonl"))
        if len(files) != 1:
            print(result, file=sys.stderr)
            return result
        markers = (b'"turn_started"', b'"turn_ended"', b'"phase_changed"')
        started = None
        ended = {}
        waiting = False
        for record in timed_records(files[0], markers):
            event = record.get("type")
            if event == "turn_started":
                started = timestamp(record.get("ts")) if record.get("session_id") == session_id else None
                ended = {}
                waiting = False
            elif started is not None and not ended:
                if event == "phase_changed":
                    waiting = record.get("phase") == "permission_prompt"
                elif event == "turn_ended":
                    ended = record
    except OSError:
        print(result, file=sys.stderr)
        return result
    if started is not None and started * 1_000_000_000 < boot_ns and not waiting:
        if not ended:
            result = ("open", 0)
        else:
            ended_at = timestamp(ended.get("ts"))
            cancellation = ended.get("cancellation_context")
            if (ended_at is not None and started <= ended_at
                    and requested_ns <= ended_at * 1_000_000_000 < boot_ns):
                if (ended.get("outcome") == "cancelled" and isinstance(cancellation, dict)
                        and cancellation.get("trigger") == "shutdown"):
                    result = ("shutdown", 0)
                elif ended.get("outcome") == "interrupted":
                    result = ("interrupted", int(ended_at * 1_000_000_000))
    print(result, file=sys.stderr)
    return result


def _grok_parent_session_ids(session_id: str, grok_home: str = "") -> list[str]:
    """Return parent Grok session ids that list ``session_id`` as a subagent.

    Goal launches store plan-writer and other workers under
    ``<parent>/subagents/<child>/`` with ``meta.json`` naming
    ``parent_session_id``. ACC often binds the child id as
    ``runtime_session_id`` while implementer tool activity lives on the parent.

    Args:
        session_id: Candidate Grok runtime/session id (often a subagent).
        grok_home: Optional Grok home override (tests / alternate installs).

    Returns:
        Deduplicated parent session ids, oldest parent directory first when
        multiple parents are found (should be rare).
    """
    if not session_id:
        return []
    root = _grok_sessions_root(grok_home)
    if not root.is_dir():
        return []
    parents: list[str] = []
    seen: set[str] = set()
    try:
        # Layout: sessions/<urlencoded-cwd>/<parent>/subagents/<child>/meta.json
        for meta_path in root.glob(f"**/subagents/{session_id}/meta.json"):
            parent_id = ""
            try:
                payload = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, TypeError, ValueError) as exc:
                logger.debug(
                    "grok subagent meta read failed path=%s: %s", meta_path, exc
                )
                payload = None
            if isinstance(payload, dict):
                parent_id = str(payload.get("parent_session_id") or "").strip()
            if not parent_id:
                # ``.../<parent>/subagents/<child>/meta.json``
                parent_id = meta_path.parent.parent.parent.name
            if parent_id and parent_id != session_id and parent_id not in seen:
                seen.add(parent_id)
                parents.append(parent_id)
    except OSError as exc:
        logger.warning(
            "grok parent session scan failed id=%s: %s", session_id, exc
        )
    return parents


def _grok_related_session_ids(session_id: str, grok_home: str = "") -> list[str]:
    """Return ``session_id`` plus parent goal sessions that spawned it.

    Args:
        session_id: Bound ACC runtime session id for a Grok launch.
        grok_home: Optional Grok home override.

    Returns:
        Session ids to scan for structured tool worktree evidence, with the
        bound id first and each discovered parent afterward.
    """
    sid = (session_id or "").strip()
    if not sid:
        return []
    related = [sid]
    for parent_id in _grok_parent_session_ids(sid, grok_home):
        if parent_id not in related:
            related.append(parent_id)
    return related


def _grok_history_file(session_dir: Path) -> Path | None:
    """Return the preferred structured history file under ``session_dir``."""
    updates = session_dir / "updates.jsonl"
    if updates.is_file():
        return updates
    chat_history = session_dir / "chat_history.jsonl"
    if chat_history.is_file():
        return chat_history
    return None


def _grok_session_files(session_id: str, grok_home: str = "") -> list[Path]:
    """Return structured Grok history files for a session and its parents.

    Grok keeps per-session stores under
    ``~/.grok/sessions/<urlencoded-launch-dir>/<session-id>/``. Worktree paths
    appear inside tool-call payload text rather than in a dedicated cwd field.
    ``updates.jsonl`` is preferred because it distinguishes tool input from
    output; older sessions fall back to ``chat_history.jsonl``. Reading both
    would double-count every modern tool call.

    When ``session_id`` is a subagent (ACC often captures plan-writer ids),
    parent implementer transcripts are included so linked-worktree tool
    activity still drives title assignment.

    Args:
        session_id: Grok runtime session id recorded by ACC.
        grok_home: Optional Grok home override (tests / alternate installs).

    Returns:
        History files ordered by mtime ascending (oldest first).
    """
    if not session_id:
        return []
    root = _grok_sessions_root(grok_home)
    if not root.is_dir():
        return []
    files: list[Path] = []
    seen: set[Path] = set()
    try:
        for related_id in _grok_related_session_ids(session_id, grok_home):
            # Top-level only: ``sessions/<encoded-launch-dir>/<id>/``.
            # Nested ``.../subagents/<id>/`` holds metadata, not history.
            for session_dir in root.glob(f"*/{related_id}"):
                history = _grok_history_file(session_dir)
                if history is None or history in seen:
                    continue
                seen.add(history)
                files.append(history)
                if related_id != session_id:
                    logger.debug(
                        "grok worktree scan includes parent session id=%s parent=%s file=%s",
                        session_id,
                        related_id,
                        history,
                    )
        return sorted(files, key=lambda path: path.stat().st_mtime)
    except OSError as exc:
        logger.warning("grok session scan failed id=%s: %s", session_id, exc)
        return []


def _jsonl_records(files: Iterable[Path], *, tail_only: bool) -> Iterable[dict[str, Any]]:
    """Yield JSON-object records from ``files`` in provider order.

    Args:
        files: Provider transcript paths ordered oldest first.
        tail_only: Read bounded file tails after the process's cold full scan.
    """
    for path in files:
        try:
            lines: Iterable[str]
            if tail_only:
                lines = _tail_lines(path)
            else:
                lines = path.open(encoding="utf-8")
            try:
                for line in lines:
                    try:
                        record = json.loads(line)
                    except (TypeError, ValueError):
                        continue
                    if isinstance(record, dict):
                        yield record
            finally:
                close = getattr(lines, "close", None)
                if close is not None:
                    close()
        except OSError as exc:
            logger.warning("provider transcript read failed path=%s: %s", path, exc)


def _absolute_paths_from_value(value: Any) -> Iterable[str]:
    """Yield absolute paths embedded in a structured tool-input value."""
    if isinstance(value, dict):
        for child in value.values():
            yield from _absolute_paths_from_value(child)
        return
    if isinstance(value, list):
        for child in value:
            yield from _absolute_paths_from_value(child)
        return
    if not isinstance(value, str):
        return
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        parsed = None
    if parsed is not None and parsed != value:
        yield from _absolute_paths_from_value(parsed)
    for match in _ABS_PATH_RE.finditer(value):
        yield match.group(0)


def _claude_tool_inputs(record: dict[str, Any]) -> Iterable[Any]:
    """Yield only executed Claude tool inputs, excluding messages and outputs."""
    message = record.get("message")
    if not isinstance(message, dict) or message.get("role") != "assistant":
        return
    content = message.get("content")
    if not isinstance(content, list):
        return
    for item in content:
        if isinstance(item, dict) and item.get("type") == "tool_use":
            yield item.get("input")


def _grok_tool_inputs(record: dict[str, Any]) -> Iterable[Any]:
    """Yield Grok tool-call inputs while excluding streamed results/output."""
    tool_calls = record.get("tool_calls")
    if isinstance(tool_calls, list):
        for call in tool_calls:
            if isinstance(call, dict):
                yield call.get("arguments")

    params = record.get("params")
    update = params.get("update") if isinstance(params, dict) else record.get("update")
    if isinstance(update, dict) and update.get("sessionUpdate") == "tool_call":
        yield update.get("rawInput")


def _vibe_session_files(session_id: str, vibe_home: str = "") -> list[Path]:
    """Return Vibe transcript files for ``session_id``, oldest first.

    Vibe stores each session under
    ``$VIBE_HOME/logs/session/unified/<session-id>/`` (default ``~/.vibe``):
    ``journal/*.jsonl`` segments hold live action records and rotate away, so
    the persistent ``chunks/*.json`` message files are included as well.
    Journal segments are numbered and chunk files hash-named, so name order is
    a stable oldest-first approximation for both.

    Args:
        session_id: Vibe runtime session id recorded by ACC.
        vibe_home: Optional Vibe home override (tests / alternate installs).

    Returns:
        Journal and chunk file paths ordered by name ascending (oldest first).
    """
    if not session_id:
        return []
    home = Path(
        vibe_home or os.environ.get("VIBE_HOME") or Path.home() / ".vibe"
    ).expanduser()
    root = home / "logs" / "session" / "unified" / session_id
    if not root.is_dir():
        return []
    try:
        files = list((root / "journal").glob("*.jsonl")) + list((root / "chunks").glob("*.json"))
        return sorted(files, key=lambda path: (path.parent.name, path.name))
    except OSError as exc:
        logger.warning("vibe transcript scan failed id=%s: %s", session_id, exc)
        return []


def _vibe_json_records(files: Iterable[Path], *, tail_only: bool) -> Iterable[dict[str, Any]]:
    """Yield Vibe transcript entries from journal JSONL and chunk JSON files.

    Journal segments are line-delimited action records; chunk files hold one
    JSON array of ``{message: ...}`` entries (possibly pretty-printed), so each
    file is first parsed whole and falls back to line-delimited JSON.

    Args:
        files: Vibe transcript paths ordered oldest first.
        tail_only: Read bounded file tails after the process's cold full scan.

    Yields:
        Decoded journal records and chunk entries as dictionaries.
    """
    for path in files:
        try:
            text = _tail_text(path) if tail_only else path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            logger.warning("vibe transcript read failed path=%s: %s", path, exc)
            continue
        try:
            whole = json.loads(text)
        except (TypeError, ValueError):
            whole = None
        entries: Iterable[Any]
        if isinstance(whole, list):
            entries = whole
        elif isinstance(whole, dict):
            entries = [whole]
        else:
            entries = [line for line in text.splitlines() if line.strip()]
        for entry in entries:
            if isinstance(entry, str):
                try:
                    entry = json.loads(entry)
                except (TypeError, ValueError):
                    continue
            if isinstance(entry, dict):
                yield entry


_VIBE_NO_REPLAY_WORK = "Interrupted: nothing was left to resume after the restart"
_VIBE_RESTART_INTERRUPTION = "Interrupted after the app server restarted"
_VIBE_INTENTIONAL_STOPS = frozenset({"client interrupt", "approval cancel_turn", "token_limit", "price_limit"})


def vibe_projection_checkpoint(
    session_id: str, vibe_home: str, *, transcript_path: str = "", storage_root: str = "",
) -> tuple[Path, Path] | None:
    """Locate a saved Vibe generation after checking its native conversation identity.

    Parameters: session_id - exact native conversation; vibe_home - Vibe home for the default store;
        transcript_path - path reported by the native session; storage_root - explicit Vibe save directory.
    Returns: native transcript directory and projection file, or None without an exact saved generation.
    """
    print(f"session_id={session_id} vibe_home={vibe_home} transcript_path={transcript_path} "
          f"storage_root={storage_root}", file=sys.stderr)
    result = None
    if re.fullmatch(r"[a-fA-F0-9-]{36}", session_id):
        home = Path(vibe_home or Path.home() / ".vibe").expanduser()
        base = Path(storage_root).expanduser() if storage_root else home / "logs" / "session"
        root = Path(transcript_path) if transcript_path else base.absolute() / "unified" / session_id
        if root.is_absolute() and root.name == session_id:
            try:
                pointer = json.loads((root / "CURRENT").read_text(encoding="utf-8"))
                generation = pointer["generation"]
                if pointer["session_id"] == session_id and re.fullmatch(r"[0-9]+", generation):
                    projection = root / "generations" / generation / "projection-state.json"
                    if projection.is_file():
                        result = root, projection
            except (OSError, UnicodeError, ValueError, TypeError, KeyError):
                pass
    print(result, file=sys.stderr)
    return result


def vibe_turn_recovery_state(
    session_id: str, turn_id: str, vibe_home: str, *, boot_ns: int,
    shutdown_interrupted: bool = False, transcript_path: str = "", reopened_at_ns: int = 0,
    storage_root: str = "",
) -> tuple[str, int]:
    """Determine how to continue the exact turn in Vibe's saved projection.

    Parameters: session_id - exact native conversation; turn_id - last ACC turn;
        vibe_home - Vibe home used when no native directory was saved; boot_ns - current boot epoch
        in nanoseconds; shutdown_interrupted - ACC confirmed shutdown at the turn's end;
        transcript_path - exact native transcript directory reported by Vibe, if saved;
        reopened_at_ns - launch time when checking the outcome of Vibe's own recovery;
        storage_root - explicit Vibe save directory when no native path was reported.
    Returns: recovery state and native completion epoch in nanoseconds (zero if unavailable).
    """
    print(f"session_id={session_id} turn_id={turn_id} vibe_home={vibe_home} boot_ns={boot_ns} "
          f"shutdown_interrupted={shutdown_interrupted} transcript_path={transcript_path} "
          f"reopened_at_ns={reopened_at_ns} storage_root={storage_root}", file=sys.stderr)
    from agent_workflow_status import previous_shutdown_interrupted

    saved = vibe_projection_checkpoint(
        session_id, vibe_home, transcript_path=transcript_path, storage_root=storage_root,
    ) if turn_id else None
    if saved is None:
        print(("", 0), file=sys.stderr)
        return "", 0
    root, projection_path = saved
    try:
        checkpoint = json.loads(projection_path.read_text(encoding="utf-8"))
        projection = checkpoint["snapshot"]
        for record in _vibe_json_records(sorted((root / "journal").glob("*.jsonl")), tail_only=False):
            if record["sequence"] > checkpoint["snapshot_sequence"] and record["type"] == "projection_delta":
                for delta in record["payload"]["delta"]:
                    if isinstance(delta.get("state"), dict):
                        projection = delta["state"]
        turn = projection.get("latestTurn") or {}
        if (turn.get("id") != turn_id or turn.get("sessionId") != session_id
                or projection.get("activeCallbacks") or (projection.get("turnQueue") or {}).get("items")):
            print(("", 0), file=sys.stderr)
            return "", 0
        reason = turn.get("reason")
        status = turn.get("status")
        started_ms = turn.get("startedAt")
        started_before_boot = type(started_ms) is int and 0 < started_ms * 1_000_000 < boot_ns
        ended_ms = turn.get("completedAt")
        ended_ns = ended_ms * 1_000_000 if type(ended_ms) is int else 0
        interrupted = status == "interrupted"
        if reopened_at_ns:
            interrupted_on_reopen = (
                started_before_boot and ended_ns >= reopened_at_ns and interrupted
                and reason in {_VIBE_NO_REPLAY_WORK, _VIBE_RESTART_INTERRUPTION}
            )
            result = ("prompt", 0) if interrupted_on_reopen else ("", 0)
            print(result, file=sys.stderr)
            return result
        if status == "completed" and ended_ns > 0:
            result = ("complete", ended_ns)
            print(result, file=sys.stderr)
            return result
        if status == "in_progress" and started_before_boot and not ended_ns:
            print(("open", 0), file=sys.stderr)
            return "open", 0
        error = turn.get("error") or {}
        code = error.get("code")
        http_status = (error.get("details") or {}).get("httpStatus")
        if ended_ns >= boot_ns:
            print(("", 0), file=sys.stderr)
            return "", 0
        # The saved projection has the Harness error code before the app server
        # translates it for clients. A transport failure may have no HTTP response.
        shutdown_stream_failure = status == "failed" and (
            code in {"model_stream_incomplete", "incomplete_stream"}
            or (code == "model_stream_failed" and http_status is None)
        )
        interrupted_without_replay = interrupted and reason == _VIBE_NO_REPLAY_WORK
        shutdown_candidate = shutdown_stream_failure or (
            interrupted and reason not in _VIBE_INTENTIONAL_STOPS
        )
        if shutdown_candidate and not shutdown_interrupted and ended_ns > 0 and not interrupted_without_replay:
            shutdown_interrupted = previous_shutdown_interrupted(ended_ns, boot_ns)
        recoverable_end = interrupted_without_replay or (shutdown_candidate and shutdown_interrupted) or (
            status == "failed" and code == "model_stream_failed"
            and type(http_status) is int and (http_status == 408 or 500 <= http_status <= 599)
        )
        result = ("prompt", 0) if recoverable_end else ("", 0)
    except (OSError, UnicodeError, ValueError, TypeError, KeyError, AttributeError):
        result = ("", 0)
    print(result, file=sys.stderr)
    return result


def _tail_text(path: Path, max_bytes: int = _TAIL_BYTES) -> str:
    """Return the trailing text of ``path`` bounded to ``max_bytes``."""
    try:
        size = path.stat().st_size
        with path.open("rb") as stream:
            if size > max_bytes:
                stream.seek(size - max_bytes)
                stream.readline()  # drop the partial first line
            data = stream.read(max_bytes)
    except OSError as exc:
        logger.warning("transcript tail read failed path=%s: %s", path, exc)
        return ""
    return data.decode("utf-8", errors="replace")


def _vibe_tool_inputs(record: dict[str, Any]) -> Iterable[Any]:
    """Yield only executed Vibe tool-call inputs, excluding outputs and chat text.

    Journal action records wrap each executed call in ``payload.request.call``
    (``name`` plus structured ``arguments`` holding file paths and shell
    command text); chunk entries carry assistant ``tool_call`` content parts
    with the same ``arguments``. Tool results, hook payloads and plain
    assistant text are never scanned, mirroring the Grok input-only rule.

    Args:
        record: One Vibe journal record or chunk entry.

    Yields:
        Structured tool-call argument objects of executed tool actions.
    """
    payload = record.get("payload")
    if isinstance(payload, dict) and payload.get("kind") == "tool":
        request = payload.get("request")
        if isinstance(request, dict):
            call = request.get("call")
            if isinstance(call, dict):
                yield call
        return
    message = record.get("message")
    if not isinstance(message, dict):
        return
    content = message.get("content")
    if not isinstance(content, list):
        return
    for part in content:
        if isinstance(part, dict) and part.get("type") == "tool_call":
            arguments = part.get("arguments")
            if isinstance(arguments, dict):
                value = arguments.get("value")
                yield value if isinstance(value, dict) else arguments


def _record_linked_roots(values: Iterable[Any]) -> set[str]:
    """Return linked worktree roots referenced by one tool-action record."""
    roots: set[str] = set()
    for value in values:
        for raw_path in _absolute_paths_from_value(value):
            root = linked_worktree_root(raw_path)
            if root:
                roots.add(root)
    return roots


def _valid_antigravity_session_id(session_id: str) -> str:
    """Validate an Antigravity conversation id as a single safe path segment.

    Parameters: session_id - candidate Antigravity conversation identifier.
    Returns: stripped single-segment identifier, or empty string when invalid.
    """
    print(f"session_id={session_id}", file=sys.stderr)
    cleaned = (session_id or "").strip()
    if (
        not cleaned
        or cleaned in {".", ".."}
        or "/" in cleaned
        or "\\" in cleaned
        or Path(cleaned).name != cleaned
    ):
        result = ""
    else:
        result = cleaned
    print(result, file=sys.stderr)
    return result


def _antigravity_session_files(session_id: str, antigravity_home: str = "") -> list[Path]:
    """Return the Antigravity transcript log file for ``session_id``.

    Antigravity stores each session under
    ``~/.gemini/antigravity-cli/brain/<session-id>/.system_generated/logs/``.
    ``transcript_full.jsonl`` is preferred because ``transcript.jsonl`` can
    truncate large ``tool_calls`` payloads; ``transcript.jsonl`` is used only
    when the full file is absent.

    Parameters: session_id - Antigravity runtime conversation id;
        antigravity_home - optional Antigravity CLI home override.
    Returns: list containing the preferred transcript path, or empty list.
    """
    print(
        f"session_id={session_id} antigravity_home={antigravity_home}",
        file=sys.stderr,
    )
    safe_id = _valid_antigravity_session_id(session_id)
    if not safe_id:
        result: list[Path] = []
        print(result, file=sys.stderr)
        return result
    home = Path(antigravity_home or _provider_home_for_kind("antigravity")).expanduser()
    logs_dir = home / "brain" / safe_id / ".system_generated" / "logs"
    result = []
    for name in ("transcript_full.jsonl", "transcript.jsonl"):
        candidate = logs_dir / name
        try:
            if candidate.is_file():
                result = [candidate]
                break
        except OSError as exc:
            logger.warning("antigravity transcript probe failed path=%s: %s", candidate, exc)
    print(result, file=sys.stderr)
    return result


def _antigravity_tool_inputs(record: dict[str, Any]) -> list[str]:
    """Extract absolute paths from executed Antigravity tool-call arguments.

    Only ``PLANNER_RESPONSE`` records carry model-emitted ``tool_calls``.
    User prompts (``USER_INPUT``), system messages (``SYSTEM_MESSAGE``), tool
    outputs (``GENERIC``), ``thinking``, and plain assistant ``content`` are
    excluded so command output or chat text cannot claim an unrelated worktree.

    Parameters: record - decoded JSON object from an Antigravity transcript.
    Returns: deduplicated absolute paths referenced in executed tool-call args.
    """
    print(f"record={object.__repr__(record)}", file=sys.stderr)
    seen: dict[str, None] = {}
    if isinstance(record, dict) and record.get("type") == "PLANNER_RESPONSE":
        tool_calls = record.get("tool_calls")
        if isinstance(tool_calls, list):
            for call in tool_calls:
                if isinstance(call, dict) and "args" in call:
                    for path in _absolute_paths_from_value(call.get("args")):
                        seen.setdefault(path, None)
    result = list(seen)
    print(result, file=sys.stderr)
    return result


def _provider_worktree_evidence(
    kind: str,
    files: Iterable[Path],
    *,
    tail_only: bool,
    loader: Any = None,
) -> tuple[Counter[str], dict[str, int]]:
    """Count provider tool records per linked root and retain recency order.

    Parameters: kind - normalized provider kind; files - transcript file paths;
        tail_only - whether to scan only bounded file tails; loader - optional record loader.
    Returns: tuple of per-root hit counts and last-seen sequence index per root.
    """
    print(
        f"kind={kind} files={files} tail_only={tail_only} loader={loader}",
        file=sys.stderr,
    )
    counts: Counter[str] = Counter()
    last_seen: dict[str, int] = {}
    sequence = 0
    load = loader or _jsonl_records
    for record in load(files, tail_only=tail_only):
        sequence += 1
        if kind == "claude":
            values: list[Any] = list(_claude_tool_inputs(record))
            cwd = record.get("cwd")
            if isinstance(cwd, str):
                values.append(cwd)
        elif kind == "vibe":
            values = list(_vibe_tool_inputs(record))
        elif kind == "antigravity":
            values = _antigravity_tool_inputs(record)
        else:
            values = list(_grok_tool_inputs(record))
        for root in _record_linked_roots(values):
            counts[root] += 1
            last_seen[root] = sequence
    result = (counts, last_seen)
    print(result, file=sys.stderr)
    return result


def _dominant_root(counts: Counter[str], last_seen: dict[str, int]) -> str:
    """Return the most frequent linked root, resolving ties by latest record."""
    if not counts:
        return ""
    return max(counts, key=lambda root: (counts[root], last_seen.get(root, -1)))


def _latest_root(last_seen: dict[str, int]) -> str:
    """Return the linked root from the newest matching provider record."""
    if not last_seen:
        return ""
    return max(last_seen, key=last_seen.__getitem__)


@log_call(logger)
def latest_worktree_for_kind(
    kind: str,
    session_id: str,
    project_path: str,
    codex_home: str = "",
) -> str:
    """Return the latest valid linked worktree for any tracked agent kind.

    Codex-style agents resolve through rollout tool *inputs*: explicit
    ``workdir`` values, exec command text, and apply-patch / file-path
    arguments. Command stdout is ignored. Claude uses both per-record
    ``cwd`` and structured Bash/Read/Edit tool inputs because its TUI cwd
    may remain pinned to the launch checkout. Grok uses only structured
    tool-call inputs, never pasted chat text or command output. When ACC binds
    a Grok subagent id (plan-writer, etc.), parent implementer transcripts are
    scanned as well so goal sessions still publish linked worktrees.
    Antigravity scans ``PLANNER_RESPONSE`` ``tool_calls`` arguments from
    ``transcript_full.jsonl`` (falling back to ``transcript.jsonl``) and
    ignores chat text, thinking, and tool outputs. Every
    candidate must resolve to a live linked Git worktree, but it may belong to
    a sibling owner repository after setup-family routing.

    The first lookup scans every transcript line. Later calls in the same
    tracker process read bounded tails and retain the last selected worktree,
    avoiding repeated multi-megabyte scans without losing older evidence.

    Parameters: kind - ACC agent kind (codex, claude, grok, vibe, antigravity, ...);
        session_id - runtime session id recorded for the ACC launch;
        project_path - original repository root recorded for the ACC launch;
        codex_home - Codex or Vibe home override, unused for other kinds.
    Returns: an absolute worktree path, falling back to project_path when no
        valid worktree is found in the session's records.
    """
    print(
        f"kind={kind} session_id={session_id} project_path={project_path} codex_home={codex_home}",
        file=sys.stderr,
    )
    normalized = (kind or "").strip().lower()
    if normalized not in _PROVIDER_TRANSCRIPT_KINDS:
        result = latest_worktree_for_session(session_id, project_path, codex_home)
        print(result, file=sys.stderr)
        return result
    fallback = Path(project_path).expanduser()
    try:
        fallback = fallback.resolve()
    except OSError:
        pass
    provider_home = _provider_home_for_kind(normalized, codex_home)
    if normalized == "claude":
        files = _claude_session_files(session_id, provider_home)
    elif normalized == "vibe":
        files = _vibe_session_files(session_id, provider_home)
    elif normalized == "antigravity":
        files = _antigravity_session_files(session_id, provider_home)
    else:
        files = _grok_session_files(session_id, provider_home)
    key = _session_cache_key(normalized, session_id, str(fallback), provider_home)
    # Do not consume the cold full scan while a newly registered provider id
    # has no transcript file yet.
    tail_only = _scan_tail_only(key) if files else False
    counts, last_seen = _provider_worktree_evidence(
        normalized, files, tail_only=tail_only,
        loader=_vibe_json_records if normalized == "vibe" else None,
    )
    minimum_hits = 2 if normalized == "grok" else 1
    _remember_all_worktrees(key, (root for root, hits in counts.items() if hits >= minimum_hits))
    # Claude, Vibe, and Antigravity tool records are sequenced and
    # provider-owned, so the newest linked target represents a deliberate move.
    # Grok streams noisier tool updates and retains the repeated/dominant-root
    # requirement.
    selected = (
        _latest_root(last_seen)
        if normalized in _SEQUENCED_PROVIDER_KINDS
        else _dominant_root(counts, last_seen)
    )
    if selected and counts[selected] >= minimum_hits:
        source = f"{normalized}-structured-tool-log"
        if normalized == "grok":
            parents = _grok_parent_session_ids(session_id, provider_home)
            if parents:
                source = "grok-parent-structured-tool-log"
        result = _remember_worktree(
            key,
            selected,
            source=source,
        )
        print(result, file=sys.stderr)
        return result
    cached = _cached_worktree(key)
    if cached:
        print(cached, file=sys.stderr)
        return cached
    result = str(fallback)
    print(result, file=sys.stderr)
    return result


@lru_cache(maxsize=1024)
def _declared_review_worktrees(plan: Path, revision: tuple[int, int, int]) -> tuple[str, ...]:
    """Parse only the dedicated edited worktree section of an ACC plan.

    Parameters: plan - exact session plan or archive; revision - identity for cached reads.
    Returns: absolute checkout paths from plain or backticked bullets.
    """
    print(f"plan={plan} revision={revision}", file=sys.stderr)
    result = []
    reading = False
    try:
        for line in plan.read_text(encoding="utf-8").splitlines():
            if line.startswith("#"):
                reading = line.strip() == "## Edited worktrees"
            elif reading and (match := re.fullmatch(r"- (?:`(/[^`]+)`|(/[^`]+))", line.strip())):
                result.append(match[1] or match[2])
    except (OSError, UnicodeError):
        pass
    paths = tuple(result)
    print(paths, file=sys.stderr)
    return paths


_ANTIGRAVITY_EDIT_TOOLS = frozenset({"edit_file", "write_file"})


@lru_cache(maxsize=256)
def _antigravity_edited_paths(transcript: Path, revision: tuple[int, int, int]) -> tuple[str, ...]:
    """Extract target file paths edited via Antigravity write/edit tool calls.

    Parameters: transcript - Antigravity transcript JSONL file;
        revision - file stat identity (inode, mtime_ns, size) for cached reads.
    Returns: deduplicated absolute target paths passed to edit_file or write_file.
    """
    print(f"transcript={transcript} revision={revision}", file=sys.stderr)
    seen: dict[str, None] = {}
    try:
        with transcript.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                if '"PLANNER_RESPONSE"' not in line:
                    continue
                try:
                    record = json.loads(line)
                except (TypeError, ValueError):
                    continue
                if not isinstance(record, dict) or record.get("type") != "PLANNER_RESPONSE":
                    continue
                tool_calls = record.get("tool_calls")
                if not isinstance(tool_calls, list):
                    continue
                for call in tool_calls:
                    if not isinstance(call, dict) or call.get("name") not in _ANTIGRAVITY_EDIT_TOOLS:
                        continue
                    args = call.get("args")
                    if not isinstance(args, dict):
                        continue
                    for path in _absolute_paths_from_value(args.get("Path")):
                        seen.setdefault(path, None)
    except OSError as exc:
        logger.warning("antigravity edit transcript read failed path=%s: %s", transcript, exc)
    result = tuple(seen)
    print(result, file=sys.stderr)
    return result


def _antigravity_edited_worktrees(session_id: str, antigravity_home: str = "") -> tuple[str, ...]:
    """Resolve live linked Git worktrees edited by an Antigravity conversation.

    Parameters: session_id - Antigravity runtime conversation id;
        antigravity_home - optional Antigravity CLI home override.
    Returns: sorted live linked Git worktree roots with edit_file or write_file activity.
    """
    print(f"session_id={session_id} antigravity_home={antigravity_home}", file=sys.stderr)
    roots: set[str] = set()
    for transcript in _antigravity_session_files(session_id, antigravity_home):
        try:
            stat = transcript.stat()
        except OSError:
            continue
        paths = _antigravity_edited_paths(transcript, (stat.st_ino, stat.st_mtime_ns, stat.st_size))
        for raw_path in paths:
            root = linked_worktree_root(raw_path)
            if root:
                roots.add(root)
    result = tuple(sorted(roots))
    print(result, file=sys.stderr)
    return result


def workflow_review_worktrees(registry_row: dict[str, Any]) -> tuple[str, ...]:
    """Find the latest editing turn belonging to the registered session.

    Checks explicit ``## Edited worktrees`` declarations in the session plan
    and its archives first. For Antigravity sessions whose plan omits that
    section, falls back to linked Git worktrees targeted by ``edit_file`` or
    ``write_file`` in the session's own transcript.

    Parameters: registry_row - saved ACC session metadata.
    Returns: exact linked Git worktrees recorded for that turn, if still available.
    """
    print(f"registry_id={registry_row.get('id')}", file=sys.stderr)
    plan = assigned_workflow_path(registry_row)
    if plan is not None:
        archives = sorted(plan.parent.glob(f"{plan.stem}.*.previous.md"), reverse=True)
        for source in (plan, *archives):
            try:
                stat = source.stat()
            except OSError:
                continue
            paths = _declared_review_worktrees(source, (stat.st_ino, stat.st_mtime_ns, stat.st_size))
            if paths:
                result = tuple(sorted({path for path in paths if linked_worktree_root(path) == path}))
                print(result, file=sys.stderr)
                return result
    if str(registry_row.get("kind") or "").strip().lower() == "antigravity":
        runtime_id = str(registry_row.get("runtime_session_id") or "").strip()
        if runtime_id:
            result = _antigravity_edited_worktrees(runtime_id)
            print(result, file=sys.stderr)
            return result
    print((), file=sys.stderr)
    return ()
