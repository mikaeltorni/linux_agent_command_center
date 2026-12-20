"""Phrase automation note linkage and commit-message mark-done integration."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Mapping
from typing import Any, Callable

PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID_ENV = "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID"
PHRASE_AUTOMATION_NOTES_FILE_ENV = "PHRASE_AUTOMATION_NOTES_FILE"


def normalize_commit_message(text: str | None) -> str:
    """Return the user message text trimmed for exact commit matching."""
    return (text or "").strip()


def is_exact_commit_message(text: str | None) -> bool:
    """Return whether ``text`` is exactly the commit mark-done trigger."""
    return normalize_commit_message(text) == "commit"


def phrase_automation_linkage_from_env(
    env: Mapping[str, str] | None = None,
) -> tuple[str, str]:
    """Read phrase_automation linkage fields from an environment mapping."""
    mapping = os.environ if env is None else env
    return (
        (mapping.get(PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID_ENV) or "").strip(),
        (mapping.get(PHRASE_AUTOMATION_NOTES_FILE_ENV) or "").strip(),
    )


def phrase_automation_linkage_for_agent(agent: dict[str, Any]) -> tuple[str, str]:
    """Return stored phrase_automation linkage for a tracked agent record."""
    return (
        (agent.get("phrase_automation_note_id") or "").strip(),
        (agent.get("phrase_automation_notes_file") or "").strip(),
    )


def should_mark_phrase_automation_note_done(
    agent: dict[str, Any],
    message: str | None,
) -> bool:
    """Return whether a linked agent should mark its note done for ``message``."""
    if not is_exact_commit_message(message):
        return False
    note_id, _notes_file = phrase_automation_linkage_for_agent(agent)
    return bool(note_id)


def resolve_pa_command(*, require_available: bool = False) -> list[str]:
    """Resolve the installed Phrase Automation CLI or configured source launcher.
    Parameters: require_available - return no command if neither launcher exists.
    Returns: the argv prefix, empty when availability is required and unresolved.
    """
    print(f"require_available={require_available}", file=sys.stderr)
    pa = shutil.which("pa")
    project_root = os.environ.get("PHRASE_AUTOMATION_PROJECT_DIR", "").strip()
    if pa:
        command = [pa]
    elif project_root and os.path.isfile(candidate := os.path.join(project_root, "main.py")):
        command = ["python3", candidate]
    else:
        command = [] if require_available else ["pa"]
    print(command, file=sys.stderr)
    return command


def mark_phrase_automation_note_done(
    note_id: str,
    *,
    notes_file: str = "",
    done_max_entries: int | None = None,
    runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
    log: Callable[[str], None] | None = None,
) -> bool:
    """Invoke phrase_automation to move a linked in-progress note to done.

    Args:
        note_id: Stable in-progress note id to mark done.
        notes_file: Shared ``notes.json`` path; required for the CLI call.
        done_max_entries: Optional ``done_notes`` retention cap.
        runner: Injectable subprocess runner for tests.
        log: Optional append-only logger for tracker diagnostics.

    Returns:
        ``True`` when the CLI subprocess exits successfully; ``False`` otherwise.
    """
    normalized_id = (note_id or "").strip()
    normalized_notes = (notes_file or "").strip()
    if not normalized_id or not normalized_notes:
        if log is not None:
            log(
                "phrase_automation mark-done skipped "
                f"note_id={normalized_id!r} notes_file={normalized_notes!r}"
            )
        return False
    command = [
        *resolve_pa_command(),
        "mark-in-progress-done",
        "--id",
        normalized_id,
        "--notes-file",
        normalized_notes,
    ]
    if done_max_entries is not None and done_max_entries > 0:
        command.extend(["--done-max-entries", str(done_max_entries)])
    run = runner or (
        lambda argv: subprocess.run(
            argv,
            check=False,
            capture_output=True,
            text=True,
        )
    )
    try:
        result = run(command)
    except OSError as exc:
        if log is not None:
            log(f"phrase_automation mark-done failed note_id={normalized_id} error={exc}")
        return False
    if result.returncode != 0:
        if log is not None:
            stderr = (getattr(result, "stderr", "") or "").strip()
            log(
                "phrase_automation mark-done command failed "
                f"note_id={normalized_id} status={result.returncode} stderr={stderr}"
            )
        return False
    if log is not None:
        log(f"phrase_automation mark-done ok note_id={normalized_id}")
    return True


def mark_phrase_automation_note_transferred(
    note_id: str,
    *,
    notes_file: str = "",
    harness: str = "",
    model: str = "",
    effort: str = "",
    codex_instance: int | None = None,
    worktree: str = "",
    runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
    log: Callable[[str], None] | None = None,
) -> bool:
    """Mark transfer provenance and optionally retarget note ownership.

    Thin wrapper delegating to _mark_phrase_automation_note_transferred_impl.
    Parameters: note_id, notes_file, harness, model, effort, codex_instance, worktree, runner, log.
    Returns: the _mark_phrase_automation_note_transferred_impl result.
    """
    print(f"note_id={note_id}, notes_file={notes_file}, harness={harness}, model={model}, effort={effort}, codex_instance={codex_instance}, worktree={worktree}, runner={runner}, log={log}", file=sys.stderr)
    _result = _mark_phrase_automation_note_transferred_impl(note_id, notes_file=notes_file, harness=harness, model=model, effort=effort, codex_instance=codex_instance, worktree=worktree, runner=runner, log=log)
    print(_result, file=sys.stderr)
    return _result

def _mark_phrase_automation_note_transferred_impl(
    note_id: str,
    *,
    notes_file: str = "",
    harness: str = "",
    model: str = "",
    effort: str = "",
    codex_instance: int | None = None,
    worktree: str = "",
    runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
    log: Callable[[str], None] | None = None,
) -> bool:
    """Mark transfer provenance and optionally retarget note ownership.

    Args:
        note_id: Stable linked in-progress note id.
        notes_file: Exact shared notes document containing the note.
        harness: Receiving ACC harness; empty retains provenance-only behavior.
        model: Receiving model id, or empty to clear its override.
        effort: Receiving reasoning effort, or empty to clear its override.
        codex_instance: Positive receiving CX instance, or ``None``.
        worktree: Receiving worktree, or empty to clear its assignment.
        runner: Injectable subprocess runner for tests.
        log: Optional append-only tracker logger.

    Returns:
        ``True`` when Phrase Automation marked the note; otherwise ``False``.
    """
    normalized_id = (note_id or "").strip()
    normalized_notes = (notes_file or "").strip()
    if not normalized_id or not normalized_notes:
        if log is not None:
            log(
                "phrase_automation mark-transferred skipped "
                f"note_id={normalized_id!r} notes_file={normalized_notes!r}"
            )
        return False
    command = [
        *resolve_pa_command(),
        "mark-in-progress-transferred",
        "--id",
        normalized_id,
        "--notes-file",
        normalized_notes,
    ]
    normalized_harness = str(harness or "").strip()
    if normalized_harness:
        command.extend(
            [
                "--harness",
                normalized_harness,
                "--model",
                str(model or "").strip(),
                "--effort",
                str(effort or "").strip(),
                "--codex-instance",
                str(int(codex_instance or 0)),
                "--worktree",
                str(worktree or "").strip(),
            ]
        )
    run = runner or (
        lambda argv: subprocess.run(
            argv,
            check=False,
            capture_output=True,
            text=True,
        )
    )
    try:
        result = run(command)
    except OSError as exc:
        if log is not None:
            log(
                "phrase_automation mark-transferred failed "
                f"note_id={normalized_id} error={exc}"
            )
        return False
    if result.returncode != 0:
        if log is not None:
            stderr = (getattr(result, "stderr", "") or "").strip()
            log(
                "phrase_automation mark-transferred command failed "
                f"note_id={normalized_id} status={result.returncode} stderr={stderr}"
            )
        return False
    if log is not None:
        log(
            "phrase_automation mark-transferred ok "
            f"note_id={normalized_id} receiver={normalized_harness or '(unchanged)'}"
        )
    return True


def maybe_mark_phrase_automation_note_done(
    agent: dict[str, Any],
    message: str | None,
    *,
    runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
    log: Callable[[str], None] | None = None,
) -> bool:
    """Mark the linked in-progress note done when ``message`` is exactly ``commit``."""
    if not should_mark_phrase_automation_note_done(agent, message):
        return False
    note_id, notes_file = phrase_automation_linkage_for_agent(agent)
    return mark_phrase_automation_note_done(
        note_id,
        notes_file=notes_file,
        runner=runner,
        log=log,
    )


def parse_phrase_automation_reply(stdout: str) -> dict[str, Any]:
    """Read a JSON reply, allowing diagnostics before its final JSON line.

    Parameters: stdout - complete captured bridge stdout.
    Returns: the decoded reply object.
    """
    print(f"stdout={stdout}", file=sys.stderr)
    text = stdout.strip()
    try:
        payload = json.loads(text)
    except ValueError:
        # Current pa versions print function diagnostics before their final
        # machine reply. Never scan earlier objects or accept trailing garbage.
        payload = json.loads(text.splitlines()[-1] if text else "")
    if not isinstance(payload, dict):
        raise ValueError("non-object bridge reply")
    print(payload, file=sys.stderr)
    return payload


def require_phrase_automation_linkage(payload: dict[str, Any]) -> tuple[str, str]:
    """Require both string identities before accepting a bridge reply.

    Parameters: payload - parsed bridge reply.
    Returns: the accepted note id and exact notes document path.
    """
    print(f"payload={payload}", file=sys.stderr)
    note_id, notes_file = payload.get("note_id"), payload.get("notes_file")
    if not isinstance(note_id, str) or not isinstance(notes_file, str):
        raise ValueError("incomplete bridge linkage")
    result = note_id.strip(), notes_file.strip()
    if not all(result):
        raise ValueError("incomplete bridge linkage")
    print(result, file=sys.stderr)
    return result


def add_phrase_automation_in_progress_note(
    text: str,
    *,
    harness: str | None = None,
    project_path: str | None = None,
    model: str | None = None,
    effort: str | None = None,
    runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
    log: Callable[[str], None] | None = None,
) -> tuple[str, str]:
    """Register a fresh terminal prompt in phrase_automation.

    Parameters: text - original prompt; harness - launcher name; project_path - resolved working directory; model - effective model; effort - reasoning effort; runner - injectable bridge process runner; log - optional diagnostic callback.
    Returns: (note_id, notes_file) on success, otherwise two empty strings.
    """
    print(f"text={text} harness={harness} project_path={project_path} model={model} effort={effort} runner={runner} log={log}", file=sys.stderr)
    normalized_text = (text or "").strip()
    if not normalized_text:
        if log is not None:
            log("phrase_automation add-in-progress skipped: blank prompt")
        print(("", ""), file=sys.stderr)
        return "", ""
    command = [*resolve_pa_command(), "add-in-progress", "--text", normalized_text]
    for flag, value in (
        ("--harness", harness),
        ("--project-path", project_path),
        ("--model", model),
        ("--effort", effort),
    ):
        if value:
            command.extend([flag, value])
    run = runner or (
        lambda argv: subprocess.run(
            argv,
            check=False,
            capture_output=True,
            text=True,
        )
    )
    try:
        result = run(command)
    except OSError as exc:
        if log is not None:
            log(f"phrase_automation add-in-progress failed error={exc}")
        print(("", ""), file=sys.stderr)
        return "", ""
    if result.returncode != 0:
        if log is not None:
            log(
                "phrase_automation add-in-progress command failed "
                f"status={result.returncode} "
                f"stderr={(getattr(result, 'stderr', '') or '').strip()}"
            )
        print(("", ""), file=sys.stderr)
        return "", ""
    try:
        payload = parse_phrase_automation_reply(getattr(result, "stdout", "") or "")
        note_id, notes_file = require_phrase_automation_linkage(payload)
    except (TypeError, ValueError) as exc:
        if log is not None:
            log(f"phrase_automation add-in-progress returned invalid linkage error={exc}")
        print(("", ""), file=sys.stderr)
        return "", ""
    if log is not None:
        log(
            "phrase_automation add-in-progress ok "
            f"note_id={note_id} notes_file={notes_file}"
        )
    print((note_id, notes_file), file=sys.stderr)
    return note_id, notes_file
