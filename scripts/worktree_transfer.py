"""Standalone worktree-transfer launch helpers for Agent Command Center.

Owns the parameterized ``transfer`` CLI core: capture an optional source
session transcript, optionally compact it, write a temporary markdown file
under the chosen worktree, compose continue instructions, and launch a
harness in that existing worktree (not a freshly created handoff worktree).

Pure builders are unit-tested without launching agents; the command handler
performs I/O and launch.

Components:
    build_transfer_prompt — worktree + free-text / read-history instructions
    transfer_launch_allowed — fail-closed compact+empty-prompt rules
    cmd-facing helpers for transcript capture and dry-run printing
"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

try:
    from acc_logging_utils import get_logger
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger

logger = get_logger(__name__)

TRANSFER_WORKTREE_INSTRUCTION_TEMPLATE = (
    "You MUST continue this task inside the existing git worktree at {path}. "
    "Do not create a new worktree and do not switch to the main checkout; "
    "inspect the branch already checked out there and keep working in that "
    "directory."
)

GOAL_READ_INSTRUCTION = (
    "Before continuing, always read the instructions inside the goal."
)

TRANSFER_READ_HISTORY_INSTRUCTION = (
    "No extra free-text instructions were provided. Read the captured chat "
    "history (see the transcript file path below when present) and continue "
    "the work from where it left off."
)

TRANSFER_USER_INSTRUCTION_HEADER = (
    "Additional instructions from the user for this continue:"
)

TRANSFER_TRANSCRIPT_SUBDIR = "tmp"
TRANSFER_TRANSCRIPT_PREFIX = "transfer-transcript"

HARNESS_TO_KIND = {
    "ca": "codex",
    "cr": "codex",
    "cac": "codex",
    "cca": "claude",
    "ccr": "claude",
    "ccc": "claude",
    "ga": "grok",
    "gr": "grok",
    "gac": "grok",
    "oa": "openrouter",
    "na": "nvidia",
    "nr": "nvidia",
    "cla": "cline",
    "clr": "cline",
    "qa": "qwen",
    "qr": "qwen",
    "qac": "qwen",
    "oca": "opencode",
    "ocr": "opencode",
}


def build_transfer_prompt(
    *,
    worktree_path: str,
    user_prompt: str = "",
    transcript_path: str | None = None,
    compact: bool = False,
    note_text: str = "",
) -> str:
    """Compose the prompt for an agent continuing inside ``worktree_path``.

    Args:
        worktree_path: Absolute path of the existing worktree.
        user_prompt: Optional free-text continue instructions.
        transcript_path: Optional markdown path for full/compacted chat.
        compact: When True, label the transcript as compacted instructions.
        note_text: Original task note text when known.

    Returns:
        Prompt string including worktree mandate and free-text or
        read-history fallback.
    """
    path = str(worktree_path).strip()
    parts: list[str] = [
        TRANSFER_WORKTREE_INSTRUCTION_TEMPLATE.format(path=path),
        GOAL_READ_INSTRUCTION,
    ]
    free = (user_prompt or "").strip()
    if free:
        parts.append(f"{TRANSFER_USER_INSTRUCTION_HEADER}\n{free}")
    else:
        parts.append(TRANSFER_READ_HISTORY_INSTRUCTION)
    if transcript_path:
        label = (
            "Compacted chat-history instructions file"
            if compact
            else "Chat transcript file"
        )
        parts.append(f"{label}: {transcript_path}")
    note = (note_text or "").strip()
    if note:
        parts.append(f"Original task note: {note}")
    return "\n\n".join(parts)


def transfer_launch_allowed(
    *,
    user_prompt: str,
    compact: bool,
    transcript_available: bool,
    compact_text: str | None = None,
) -> tuple[bool, str]:
    """Return whether transfer launch may proceed.

    Args:
        user_prompt: Free-text from the caller.
        compact: Whether compact mode is requested.
        transcript_available: Whether a source transcript exists.
        compact_text: Compaction body when compact mode produced one.

    Returns:
        ``(True, "")`` or ``(False, reason)``.
    """
    free = (user_prompt or "").strip()
    if free:
        return True, ""
    if compact:
        if compact_text and str(compact_text).strip():
            return True, ""
        return False, "compact_unavailable_without_prompt"
    if transcript_available:
        return True, ""
    return False, "empty_prompt_without_transcript"


def capture_session_transcript(
    session_id: str,
    *,
    runner: Callable[[Sequence[str]], subprocess.CompletedProcess | None] | None = None,
) -> str | None:
    """Capture full tmux scrollback for ``session_id``.

    Args:
        session_id: tmux session name of the source agent.
        runner: Injectable subprocess runner.

    Returns:
        Trimmed transcript text, or ``None`` when unavailable.
    """
    def _run(argv: Sequence[str]) -> subprocess.CompletedProcess | None:
        if not shutil.which(argv[0]):
            return None
        try:
            return subprocess.run(
                list(argv), check=False, capture_output=True, text=True
            )
        except OSError:
            return None

    run = runner or _run
    result = run(["tmux", "capture-pane", "-p", "-S", "-", "-t", session_id])
    if result is None or result.returncode != 0:
        return None
    transcript = (result.stdout or "").strip("\n")
    return transcript if transcript.strip() else None


def write_transfer_transcript(
    launch_cwd: str,
    body: str,
    *,
    compact: bool = False,
    now: datetime | None = None,
) -> str | None:
    """Write transcript/instructions markdown under ``launch_cwd/tmp/``.

    Args:
        launch_cwd: Worktree (or launch) directory.
        body: Full transcript or compacted instructions.
        compact: When True, use a compact filename/header.
        now: Optional clock for deterministic names in tests.

    Returns:
        Absolute path of the written file, or ``None`` on failure.
    """
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    kind = "compact" if compact else "full"
    tmp_dir = Path(launch_cwd) / TRANSFER_TRANSCRIPT_SUBDIR
    path = tmp_dir / f"{TRANSFER_TRANSCRIPT_PREFIX}-{kind}-{stamp}.md"
    title = (
        "# Compacted chat transfer instructions"
        if compact
        else "# Chat transfer transcript"
    )
    content = f"{title}\n\n{body}\n"
    try:
        tmp_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except OSError as exc:
        logger.warning("worktree_transfer write failed path=%s error=%s", path, exc)
        return None
    return str(path.resolve())


def harness_kind(harness: str | None) -> str:
    """Map a launcher executable name to an ACC agent kind.

    Args:
        harness: Launcher name such as ``ca`` / ``cca`` / ``ga``.

    Returns:
        Kind string used by ACC launch wrappers (default ``codex``).
    """
    key = (harness or "ca").strip().lower()
    return HARNESS_TO_KIND.get(key, key or "codex")


@dataclass(frozen=True)
class TransferPlan:
    """Resolved transfer launch plan after validation.

    Attributes:
        worktree: Absolute worktree path.
        prompt: Fully composed agent prompt.
        harness: Launcher executable name.
        kind: ACC agent kind.
        model: Optional model flag/id.
        effort: Optional effort flag.
        note_id: Optional phrase-automation note id.
        notes_file: Optional notes document path.
        transcript_path: Optional written transcript markdown path.
        dry_run: When True, do not launch.
    """

    worktree: str
    prompt: str
    harness: str
    kind: str
    model: str | None
    effort: str | None
    note_id: str | None
    notes_file: str | None
    transcript_path: str | None
    dry_run: bool


def prepare_transfer_plan(
    *,
    worktree: str,
    prompt: str = "",
    session_id: str | None = None,
    compact: bool = False,
    harness: str | None = None,
    model: str | None = None,
    effort: str | None = None,
    note_id: str | None = None,
    notes_file: str | None = None,
    note_text: str = "",
    dry_run: bool = False,
    capturer: Callable[[str], str | None] | None = None,
    compactor: Callable[[str], str | None] | None = None,
) -> tuple[TransferPlan | None, str]:
    """Validate inputs, package transcript, and build a :class:`TransferPlan`.

    Args:
        worktree: Existing worktree directory (must exist).
        prompt: Free-text continue instructions.
        session_id: Optional source tmux session for transcript capture.
        compact: Request compaction of the captured transcript.
        harness: Launcher executable (default ``ca``).
        model: Optional model flag.
        effort: Optional effort flag.
        note_id: Optional note linkage id.
        notes_file: Optional notes file path for linkage.
        note_text: Original task text.
        dry_run: Skip launch when True.
        capturer: Injectable transcript capturer.
        compactor: Injectable compaction function.

    Returns:
        ``(plan, "")`` on success, or ``(None, reason)`` on failure.
    """
    wt = str(Path(worktree).expanduser().resolve()) if worktree else ""
    if not wt or not Path(wt).is_dir():
        return None, "worktree_missing"
    transcript: str | None = None
    compact_body: str | None = None
    if session_id:
        capture = capturer or capture_session_transcript
        transcript = capture(session_id)
        if compact and transcript:
            if compactor is not None:
                compact_body = compactor(transcript)
            # Without a compactor, compact mode requires free-text or fails.
    allowed, reason = transfer_launch_allowed(
        user_prompt=prompt,
        compact=compact,
        transcript_available=bool(transcript),
        compact_text=compact_body,
    )
    if not allowed:
        return None, reason
    transcript_path: str | None = None
    if transcript:
        body = compact_body if (compact and compact_body) else transcript
        transcript_path = write_transfer_transcript(
            wt, body, compact=bool(compact and compact_body)
        )
        if transcript_path is None:
            return None, "transcript_write_failed"
    composed = build_transfer_prompt(
        worktree_path=wt,
        user_prompt=prompt,
        transcript_path=transcript_path,
        compact=bool(compact and compact_body),
        note_text=note_text,
    )
    launcher = (harness or "ca").strip() or "ca"
    plan = TransferPlan(
        worktree=wt,
        prompt=composed,
        harness=launcher,
        kind=harness_kind(launcher),
        model=(model or None),
        effort=(effort or None),
        note_id=(note_id or None),
        notes_file=(notes_file or None),
        transcript_path=transcript_path,
        dry_run=bool(dry_run),
    )
    logger.info(
        "transfer plan worktree=%s harness=%s compact=%s dry_run=%s",
        wt,
        launcher,
        compact,
        dry_run,
    )
    return plan, ""


__all__ = [
    "GOAL_READ_INSTRUCTION",
    "TRANSFER_READ_HISTORY_INSTRUCTION",
    "TRANSFER_USER_INSTRUCTION_HEADER",
    "TRANSFER_WORKTREE_INSTRUCTION_TEMPLATE",
    "TransferPlan",
    "build_transfer_prompt",
    "capture_session_transcript",
    "harness_kind",
    "prepare_transfer_plan",
    "transfer_launch_allowed",
    "write_transfer_transcript",
]
