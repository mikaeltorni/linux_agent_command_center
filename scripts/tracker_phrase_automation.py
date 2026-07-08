"""Phrase automation note linkage and commit-message mark-done integration."""

from __future__ import annotations

import os
import shutil
import subprocess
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


def resolve_pa_command() -> list[str]:
    """Return the argv prefix used to invoke phrase_automation mark-done."""
    pa = shutil.which("pa")
    if pa:
        return [pa]
    project_root = os.environ.get("PHRASE_AUTOMATION_PROJECT_DIR", "").strip()
    if project_root:
        candidate = os.path.join(project_root, "main.py")
        if os.path.isfile(candidate):
            return ["python3", candidate]
    return ["pa"]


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