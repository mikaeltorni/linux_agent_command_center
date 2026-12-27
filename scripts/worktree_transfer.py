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
import sys

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib import error as url_error
from urllib import request as url_request

try:
    from acc_logging_utils import get_logger
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger

logger = get_logger(__name__)

# Same Qwen Flash default used by phrase_automation project_export compact.
DEFAULT_COMPACT_MODEL = "qwen/qwen3.7-flash"
OPENROUTER_ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
COMPACT_MAX_TOKENS = 8_192
COMPACT_TEMPERATURE = 0.0

COMPACT_SYSTEM_PROMPT = """
You compress a coding-agent chat transcript into short, actionable instructions
for a *new* model context window that will continue the same task in an
existing git worktree.

Rules:
- Preserve the task goal, decisions already made, files touched, remaining
  work, blockers, and any explicit user constraints.
- Drop greetings, tool noise, repeated file dumps, and dead ends that were
  superseded.
- Do not invent progress that the transcript does not support.
- Return only Markdown instructions the receiving agent can follow; no code
  fences around the whole document, no hidden reasoning, no preamble.
""".strip()

COMPACT_USER_PROMPT_TEMPLATE = (
    "Compress the following agent chat transcript into instructions for a "
    "new context window that will continue the work:\n\n{transcript}"
)

TRANSFER_WORKTREE_INSTRUCTION_TEMPLATE = (
    "You MUST continue this task inside the existing git worktree at {path}. "
    "Do not create a new worktree and do not switch to the main checkout; "
    "inspect the branch already checked out there and keep working in that "
    "directory."
)

GOAL_READ_INSTRUCTION = (
    "Before continuing, always read the instructions inside the goal."
)

TRANSFER_DECISION_INSTRUCTION = (
    "After reading the available transcript and inspecting the current "
    "worktree, decide whether any work remains. If the task is already "
    "complete, do not repeat it or make unnecessary edits. If you are "
    "materially unsure whether the task is complete or what action is still "
    "needed, ask the user one concise clarification question before changing "
    "anything; otherwise continue the remaining work."
)

TRANSFER_END_STATE_INSTRUCTION = (
    "Read the transcript through its final line before acting, while still "
    "using the whole history for context. Treat the source as interrupted only "
    "when its ending shows an unfinished action, pending tool call, error, or "
    "explicit incomplete status. A normal final response, completion summary, "
    "or clean handoff means the source ended normally."
)

TRANSFER_CLOSE_SOURCE_INSTRUCTION = (
    "After you have completed the takeover and any remaining work, make a "
    "shell tool call to `agent-command-center sessions close-transfer-source`. "
    "That target-free command is authorized by this receiver's transfer "
    "metadata and closes the old tmux session; do not substitute a raw tmux "
    "kill command."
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
    "aa": "antigravity",
    "ag": "antigravity",
    "va": "vibe",
    "vx": "vibe",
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
    close_source: bool = False,
) -> str:
    """Compose the prompt for an agent continuing inside ``worktree_path``.

    Parameters: worktree_path - target; user_prompt - instructions; transcript_path - history file;
        compact - summary label; note_text - task; close_source - include closure instructions.
    Returns: the assembled handoff prompt.
    """
    print(f"worktree_path=<redacted> user_prompt=<redacted> transcript_path=<redacted> "
          f"compact={compact} note_text=<redacted> close_source={close_source}", file=sys.stderr)
    path = str(worktree_path).strip()
    parts: list[str] = [
        TRANSFER_WORKTREE_INSTRUCTION_TEMPLATE.format(path=path),
        GOAL_READ_INSTRUCTION,
        TRANSFER_DECISION_INSTRUCTION,
        TRANSFER_END_STATE_INSTRUCTION,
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
    if close_source:
        parts.append(TRANSFER_CLOSE_SOURCE_INSTRUCTION)
    print("result=<redacted prompt>", file=sys.stderr)
    return "\n\n".join(parts)


def transfer_launch_allowed(
    *,
    user_prompt: str,
    compact: bool,
    transcript_available: bool,
    compact_text: str | None = None,
) -> tuple[bool, str]:
    """Return whether transfer launch may proceed.

    Parameters: user_prompt - instructions; compact - require summary when no instructions;
        transcript_available - history exists; compact_text - generated summary.
    Returns: approval and an empty string or refusal and its reason.
    """
    print(f"user_prompt=<redacted> compact={compact} transcript_available={transcript_available} "
          "compact_text=<redacted>", file=sys.stderr)
    free = (user_prompt or "").strip()
    if free:
        print((True, ""), file=sys.stderr)
        return True, ""
    if compact:
        if compact_text and str(compact_text).strip():
            print((True, ""), file=sys.stderr)
            return True, ""
        print((False, "compact_unavailable_without_prompt"), file=sys.stderr)
        return False, "compact_unavailable_without_prompt"
    if transcript_available:
        print((True, ""), file=sys.stderr)
        return True, ""
    print((False, "empty_prompt_without_transcript"), file=sys.stderr)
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
        """Run a command, returning None when the binary is missing or exec fails."""
        if not shutil.which(argv[0]):
            return None
        try:
            return subprocess.run(
                list(argv), check=False, capture_output=True, text=True
            )
        except OSError:
            return None

    run = runner or _run
    listed = run(
        [
            "tmux",
            "list-panes",
            "-s",
            "-t",
            session_id,
            "-F",
            "#{pane_id}\t#{session_name}:#{window_index}.#{pane_index}",
        ]
    )
    panes: list[tuple[str, str]] = []
    if listed is not None and listed.returncode == 0:
        for line in (listed.stdout or "").splitlines():
            pane_id, separator, label = line.partition("\t")
            if pane_id.strip():
                panes.append((pane_id.strip(), label.strip() if separator else pane_id.strip()))
    if not panes:
        panes = [(session_id, session_id)]

    captured: list[tuple[str, str, str]] = []
    for pane_id, label in panes:
        result = run(
            [
                "tmux",
                "capture-pane",
                "-p",
                "-J",
                "-S",
                "-",
                "-E",
                "-",
                "-t",
                pane_id,
            ]
        )
        if result is None or result.returncode != 0:
            logger.warning(
                "transfer capture failed session=%s pane=%s", session_id, pane_id
            )
            continue
        body = (result.stdout or "").strip("\n")
        if body.strip():
            captured.append((pane_id, label, body))
    if not captured:
        return None
    if len(captured) == 1:
        return captured[0][2]
    return "\n\n".join(
        f"## tmux pane {label} ({pane_id})\n\n{body}"
        for pane_id, label, body in captured
    )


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
    path: Path | None = None
    title = (
        "# Compacted chat transfer instructions"
        if compact
        else "# Chat transfer transcript"
    )
    content = f"{title}\n\n{body}\n"
    try:
        tmp_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=tmp_dir,
            prefix=f"{TRANSFER_TRANSCRIPT_PREFIX}-{kind}-{stamp}-",
            suffix=".md", delete=False,
        ) as transcript:
            path = Path(transcript.name)
            transcript.write(content)
    except OSError as exc:
        logger.warning("worktree_transfer write failed path=%s error=%s", path, exc)
        if path is not None:
            try:
                path.unlink(missing_ok=True)
            except OSError as cleanup_exc:
                logger.warning("worktree_transfer cleanup failed path=%s error=%s", path, cleanup_exc)
        return None
    assert path is not None
    return str(path.resolve())


def harness_kind(harness: str | None) -> str:
    """Map a launcher executable name to an ACC agent kind.

    Parameters: harness - launcher name.
    Returns: ACC agent kind, defaulting to codex.
    """
    print(f"harness={harness}", file=sys.stderr)
    key = (harness or "ca").strip().lower()
    result = HARNESS_TO_KIND.get(key, key or "codex")
    print(result, file=sys.stderr)
    return result


def _openrouter_api_key() -> str:
    """Return OPENROUTER_API_KEY from the environment or repo ``.env`` files."""
    key = (os.environ.get("OPENROUTER_API_KEY") or "").strip()
    if key:
        return key
    candidates = [
        Path.home() / "projects" / "linux_agent_command_center" / ".env",
        Path.home() / "projects" / "linux_keyboard_workflows" / ".env",
        Path.home() / "projects" / "agent_command_center" / ".env",
        Path.home() / "projects" / "phrase_automation" / ".env",
    ]
    for path in candidates:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            name, _, value = stripped.partition("=")
            if name.strip() == "OPENROUTER_API_KEY":
                value = value.strip().strip("'").strip('"')
                if value:
                    return value
    return ""


def compact_transcript_via_openrouter(
    transcript: str,
    *,
    model: str | None = None,
) -> str | None:
    """Compress a chat transcript with the shared OpenRouter Qwen Flash model.

    This is the production default for ``transfer --compact``. Injectable
    compactors in tests replace it entirely.

    Args:
        transcript: Full source pane transcript.
        model: Optional upstream model id; defaults to
            :data:`DEFAULT_COMPACT_MODEL` or ``OPENROUTER_TRANSFER_COMPACT_MODEL``.

    Returns:
        Compacted Markdown body, or ``None`` when the key is missing, the
        request fails, or the model returns empty text.
    """
    text = (transcript or "").strip()
    if not text:
        return None
    api_key = _openrouter_api_key()
    if not api_key:
        logger.warning("transfer compact skipped: no OPENROUTER_API_KEY")
        return None
    chosen = (
        (model or "").strip()
        or (os.environ.get("OPENROUTER_TRANSFER_COMPACT_MODEL") or "").strip()
        or DEFAULT_COMPACT_MODEL
    )
    payload = {
        "model": chosen,
        "temperature": COMPACT_TEMPERATURE,
        "max_tokens": COMPACT_MAX_TOKENS,
        "messages": [
            {"role": "system", "content": COMPACT_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": COMPACT_USER_PROMPT_TEMPLATE.format(transcript=text),
            },
        ],
    }
    data = json.dumps(payload).encode("utf-8")
    req = url_request.Request(OPENROUTER_ENDPOINT, data=data, method="POST")
    req.add_header("Authorization", f"Bearer {api_key}")
    req.add_header("Content-Type", "application/json")
    req.add_header("HTTP-Referer", "https://github.com/mikaeltorni/linux_agent_command_center")
    req.add_header("X-Title", "ACC worktree transfer compact")
    try:
        with url_request.urlopen(req, timeout=120) as response:
            body = response.read().decode("utf-8")
    except (url_error.URLError, url_error.HTTPError, TimeoutError, OSError) as exc:
        logger.warning("transfer compact openrouter failed: %s", exc)
        return None
    try:
        parsed = json.loads(body)
        content = (
            parsed["choices"][0]["message"]["content"]
            if parsed.get("choices")
            else ""
        )
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        logger.warning("transfer compact bad response: %s", exc)
        return None
    result = (content or "").strip()
    if not result:
        logger.warning("transfer compact empty model response")
        return None
    logger.info(
        "transfer compact ok model=%s chars_in=%s chars_out=%s",
        chosen,
        len(text),
        len(result),
    )
    return result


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
    close_source: bool = True,
    capturer: Callable[[str], str | None] | None = None,
    compactor: Callable[[str], str | None] | None = None,
) -> tuple[TransferPlan | None, str]:
    """Validate inputs, package transcript, and build a :class:`TransferPlan`.

    Thin wrapper delegating to _prepare_transfer_plan_impl.
    Parameters: worktree - target path; prompt - instructions; session_id - source tmux name;
        compact - request summary; harness - launcher; model - model choice; effort - reasoning level;
        note_id - linked note; notes_file - notes path; note_text - original task; dry_run - preview;
        close_source - authorize closure; capturer - history reader; compactor - summary provider.
    Returns: plan and empty reason, or None and a refusal reason.
    """
    print(f"worktree=<redacted> prompt=<redacted> session_id=<redacted> compact={compact} "
          f"harness={harness} model={model} effort={effort} note_id=<redacted> notes_file=<redacted> "
          f"note_text=<redacted> dry_run={dry_run} close_source={close_source} "
          "capturer=<redacted> compactor=<redacted>", file=sys.stderr)
    _result = _prepare_transfer_plan_impl(worktree=worktree, prompt=prompt, session_id=session_id, compact=compact, harness=harness, model=model, effort=effort, note_id=note_id, notes_file=notes_file, note_text=note_text, dry_run=dry_run, close_source=close_source, capturer=capturer, compactor=compactor)
    print("result=<redacted plan>", _result[1], file=sys.stderr)
    return _result

def _prepare_transfer_plan_impl(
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
    close_source: bool = True,
    capturer: Callable[[str], str | None] | None = None,
    compactor: Callable[[str], str | None] | None = None,
) -> tuple[TransferPlan | None, str]:
    """Validate inputs, package transcript, and build a :class:`TransferPlan`.

    Parameters: worktree - target path; prompt - instructions; session_id - source tmux name;
        compact - request summary; harness - launcher; model - model choice; effort - reasoning level;
        note_id - linked note; notes_file - notes path; note_text - original task; dry_run - preview;
        close_source - authorize closure; capturer - history reader; compactor - summary provider.
    Returns: plan and empty reason, or None and a refusal reason.
    """
    print(f"worktree=<redacted> prompt=<redacted> session_id=<redacted> compact={compact} "
          f"harness={harness} model={model} effort={effort} note_id=<redacted> notes_file=<redacted> "
          f"note_text=<redacted> dry_run={dry_run} close_source={close_source} "
          "capturer=<redacted> compactor=<redacted>", file=sys.stderr)
    wt = str(Path(worktree).expanduser().resolve()) if worktree else ""
    if not wt or not Path(wt).is_dir():
        print(None, "worktree_missing", file=sys.stderr)
        return None, "worktree_missing"
    transcript: str | None = None
    compact_body: str | None = None
    if session_id:
        capture = capturer or capture_session_transcript
        transcript = capture(session_id)
        # Always run compaction when requested and a transcript exists —
        # including when free-text is non-empty (user still wants compact
        # history packaged for the new context window).
        if compact and transcript:
            run_compact = compactor or compact_transcript_via_openrouter
            compact_body = run_compact(transcript)
    allowed, reason = transfer_launch_allowed(
        user_prompt=prompt,
        compact=compact,
        transcript_available=bool(transcript),
        compact_text=compact_body,
    )
    if not allowed:
        print(None, reason, file=sys.stderr)
        return None, reason
    transcript_path: str | None = None
    if transcript:
        # Prefer compacted body when compact mode produced one; otherwise write
        # the full transcript (compact off, or compact failed but free-text
        # allowed launch via transfer_launch_allowed).
        use_compact = bool(compact and compact_body)
        body = compact_body if use_compact else transcript
        transcript_path = write_transfer_transcript(
            wt, body, compact=use_compact
        )
        if transcript_path is None:
            print(None, "transcript_write_failed", file=sys.stderr)
            return None, "transcript_write_failed"
    composed = build_transfer_prompt(
        worktree_path=wt,
        user_prompt=prompt,
        transcript_path=transcript_path,
        compact=bool(compact and compact_body),
        note_text=note_text,
        close_source=bool(session_id) and close_source,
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
    print("<redacted plan>", "", file=sys.stderr)
    return plan, ""


__all__ = [
    "COMPACT_SYSTEM_PROMPT",
    "COMPACT_USER_PROMPT_TEMPLATE",
    "DEFAULT_COMPACT_MODEL",
    "GOAL_READ_INSTRUCTION",
    "TRANSFER_READ_HISTORY_INSTRUCTION",
    "TRANSFER_USER_INSTRUCTION_HEADER",
    "TRANSFER_WORKTREE_INSTRUCTION_TEMPLATE",
    "TransferPlan",
    "build_transfer_prompt",
    "capture_session_transcript",
    "compact_transcript_via_openrouter",
    "harness_kind",
    "prepare_transfer_plan",
    "transfer_launch_allowed",
    "write_transfer_transcript",
]
