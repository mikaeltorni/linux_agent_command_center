"""Link agent sessions to Phrase Automation notes through the native library."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Mapping
from typing import Any

import acc_native
from acc_logging_utils import get_logger

KBW_IN_PROGRESS_NOTE_ID_ENV = "KBW_IN_PROGRESS_NOTE_ID"
KBW_NOTES_FILE_ENV = "KBW_NOTES_FILE"

logger = get_logger(__name__)


def _run(action: str, log: Callable[[str], None] | None = None, **fields: Any) -> Any:
    """Run one note operation.

    Parameters: action - operation name; log - receives the line for the tracker log;
        fields - operation arguments.
    Returns: the operation's value.
    """
    print(f"action={action} log={log is not None} fields={sorted(fields)}", file=sys.stderr)
    reply = acc_native.call(logger, "note_link", action=action, **fields)
    if log is not None and reply.get("log"):
        log(reply["log"])
    print(reply["value"], file=sys.stderr)
    return reply["value"]


def phrase_automation_linkage_from_env(
    env: Mapping[str, str | None] | None = None,
) -> tuple[str, str]:
    """Read the note link from environment variables.

    Parameters: env - variables, or None for this process.
    Returns: the note ID and notes file, empty when unset.
    """
    print(f"env={'<process>' if env is None else sorted(env)}", file=sys.stderr)
    mapping = os.environ if env is None else env
    result = (
        (mapping.get(KBW_IN_PROGRESS_NOTE_ID_ENV) or "").strip(),
        (mapping.get(KBW_NOTES_FILE_ENV) or "").strip(),
    )
    print(result, file=sys.stderr)
    return result


def phrase_automation_available() -> bool:
    """Tell whether Phrase Automation can be run.

    Parameters: none.
    Returns: True when it is installed or its source folder is configured.
    """
    print("parameters=none", file=sys.stderr)
    result = bool(_run("command"))
    print(result, file=sys.stderr)
    return result


def mark_phrase_automation_note_transferred(
    note_id: str,
    *,
    notes_file: str = "",
    harness: str = "",
    model: str = "",
    effort: str = "",
    codex_instance: int | None = None,
    worktree: str = "",
    log: Callable[[str], None] | None = None,
) -> bool:
    """Hand a note to another agent.

    Parameters: note_id - linked note; notes_file - its document; harness - new agent, or empty
        to only mark the transfer; model, effort, codex_instance, worktree - the new agent's
        settings, where empty clears them; log - tracker log.
    Returns: whether the note was changed.
    """
    print(f"note_id={note_id} notes_file={notes_file} harness={harness}", file=sys.stderr)
    result = _run(
        "transfer", log, note=note_id or "", notes_file=notes_file or "",
        harness=str(harness or ""), model=str(model or ""), effort=str(effort or ""),
        instance=int(codex_instance or 0), worktree=str(worktree or ""),
    )
    print(result, file=sys.stderr)
    return result


def maybe_mark_phrase_automation_note_done(
    agent: dict[str, Any], message: str | None, *, log: Callable[[str], None] | None = None
) -> bool:
    """Finish the linked note when the message is exactly "commit".

    Parameters: agent - tracked agent; message - submitted prompt; log - tracker log.
    Returns: whether the note was finished.
    """
    print(f"agent=<{len(agent)} fields> message=<{len(message or '')} characters>", file=sys.stderr)
    result = _run(
        "commit", log, message=message or "",
        note=agent.get("phrase_automation_note_id") or "",
        notes_file=agent.get("phrase_automation_notes_file") or "",
    )
    print(result, file=sys.stderr)
    return result


def add_phrase_automation_in_progress_note(
    text: str,
    *,
    harness: str | None = None,
    project_path: str | None = None,
    model: str | None = None,
    effort: str | None = None,
    log: Callable[[str], None] | None = None,
) -> tuple[str, str]:
    """Add a note for a new prompt.

    Parameters: text - prompt; harness, project_path, model, effort - launch settings;
        log - tracker log.
    Returns: the note ID and notes file, or two empty strings.
    """
    print(f"text=<{len(text or '')} characters> harness={harness}", file=sys.stderr)
    note_id, notes_file = _run(
        "add", log, text=text or "", harness=harness or "", project=str(project_path or ""),
        model=model or "", effort=effort or "",
    )
    print((note_id, notes_file), file=sys.stderr)
    return note_id, notes_file
