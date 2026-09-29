"""Project naming, task text, and terminal-title context for the agent tracker."""

from __future__ import annotations

import re
import shlex
import subprocess
from pathlib import Path

from acc_logging_utils import get_logger

logger = get_logger(__name__)

COMMIT_TTS_MESSAGE_TEMPLATE = "{project_name} commit complete"
TEST_TTS_MESSAGE_TEMPLATE = "{project_name} test"


def default_project_root(path: str | None = "") -> str:
    """Return the primary checkout that owns ``path``.

    Git's common directory lives at ``<primary-checkout>/.git`` for both the
    primary checkout and every linked worktree. Resume launchers use that
    stable owner path so an old task worktree recorded in a transcript cannot
    become the next session's working root.

    Args:
        path: Existing directory inside a Git checkout. Defaults to the current
            directory and falls back to that resolved path outside Git.

    Returns:
        Absolute primary-checkout path, or the resolved input outside Git.
    """
    target = Path((path or "").strip() or Path.cwd()).expanduser().resolve()
    try:
        result = subprocess.run(
            ["git", "-C", str(target), "rev-parse", "--git-common-dir"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
            check=False,
        )
    except Exception as exc:
        logger.debug("default project lookup failed for %s: %s", target, exc)
        return str(target)
    common_text = (result.stdout or "").strip() if result.returncode == 0 else ""
    if not common_text:
        return str(target)
    common_dir = Path(common_text)
    if not common_dir.is_absolute():
        common_dir = target / common_dir
    common_dir = common_dir.resolve()
    if common_dir.name != ".git":
        logger.debug("default project lookup rejected non-checkout common dir=%s", common_dir)
        return str(target)
    project = common_dir.parent
    logger.debug("default project resolved input=%s project=%s", target, project)
    return str(project)


def human_project_name(path: str) -> str:
    """Convert a project path into a display name."""
    name = Path(path).name or path
    words = re.sub(r"[-_]+", " ", name).strip()
    return words[:1].upper() + words[1:] if words else "Project"


def project_folder_name(project_path: str = "") -> str:
    """Return the current project folder name for spoken context."""
    path_text = (project_path or "").strip()
    if not path_text:
        return "Project"
    try:
        name = Path(path_text).expanduser().name.strip()
    except Exception:
        name = ""
    if not name or name in {".", ".."}:
        name = Path(path_text).name.strip()
    return name or human_project_name(project_path)


def clean_title_prompt(prompt: str | None) -> str:
    """Normalize prompt text for user-visible titles and summary fallbacks.

    Collapses whitespace, strips a leading ``RAW:`` marker (legacy session
    list fallbacks), and strips one leading harness ``/goal`` token. Launch
    prompts must keep ``/goal`` for the agent; only titles, session summaries,
    and similar display surfaces should call this.

    Args:
        prompt: Raw task text, possibly ``None``.

    Returns:
        Cleaned prompt text, or an empty string for non-strings / empty input.
    """
    if not isinstance(prompt, str):
        return ""
    text = " ".join(prompt.split())
    if text.startswith("RAW:"):
        text = text[4:].lstrip()
        logger.debug("clean_title_prompt stripped RAW: marker")
    if text == "/goal" or text.startswith("/goal "):
        text = text[5:].lstrip()
        logger.debug("clean_title_prompt stripped leading /goal")
    return text


def normalize_task_description(task_description: str | None) -> str:
    """Normalize task text for titles and spoken completion announcements.

    Applies :func:`clean_title_prompt` so auto-``/goal`` launches never put a
    leading ``/goal`` or ``RAW:`` into Kitty/tmux AI description segments.
    """
    return clean_title_prompt(task_description)


def task_description_from_command(command: str) -> str:
    """Extract the likely user-facing prompt from a launcher command string."""
    try:
        parts = shlex.split(command)
    except ValueError:
        logger.debug("Unbalanced quotes in command; using raw text: %r", command)
        return normalize_task_description(command)
    if not parts:
        return ""
    executable = Path(parts[0]).name.lower()
    if executable in {"codex", "qwen", "api"} and len(parts) > 1:
        return normalize_task_description(" ".join(parts[1:]))
    return normalize_task_description(command)


def git_summary_for_project(project_path: str | None = "") -> str | None:
    """Return a compact Git branch label for Kitty titles and status."""
    if not project_path or str(project_path).strip() in {"", "."}:
        return None
    cwd = str(Path(project_path).expanduser().resolve())
    try:
        branch_result = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--abbrev-ref", "HEAD"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
            check=False,
        )
    except Exception as exc:
        logger.debug("git branch lookup failed for %s: %s", cwd, exc)
        return None
    branch = (branch_result.stdout or "").strip() if branch_result.returncode == 0 else ""
    if not branch:
        logger.debug("No git branch resolved for %s (rc=%s)", cwd, branch_result.returncode)
        return None
    return branch if branch != "HEAD" else "detached"


def project_git_context(project_path: str | None = "") -> str:
    """Return the visible project/Git context used in terminal titles."""
    label = human_project_name(project_path or "")
    git_summary = git_summary_for_project(project_path or "")
    if not git_summary:
        return label
    return f"{label} · {git_summary}"


def prompt_title_with_git_context(prompt: str, project_path: str | None = "") -> str:
    """Render a terminal title with the active Git context included."""
    raw_prompt = prompt.strip()
    normalized_prompt = normalize_task_description(raw_prompt) or ""
    display_prompt = normalized_prompt or raw_prompt[:40]
    if not raw_prompt:
        return project_git_context(project_path or "")
    context = project_git_context(project_path or "")
    max_title_length = 255
    if len(context) >= max_title_length - 4:
        return f"{context[:max_title_length - 3].rstrip()}..."

    available_prompt_chars = max(0, max_title_length - 4 - len(context))
    shortened_prompt = display_prompt[:available_prompt_chars].rstrip() + (
        "..." if len(display_prompt) > available_prompt_chars else ""
    )
    return f"{shortened_prompt} · {context}"

def git_branch_for_path(path: str | None = "") -> str | None:
    """Return the current Git branch for ``path`` ("git rev-parse --abbrev-ref HEAD").

    Args:
        path: A directory inside the worktree whose branch should be resolved.
            Defaults to the current working directory when empty.

    Returns:
        The branch name (e.g. ``master``/``title-proj-worktree``), or ``None``
        when ``path`` is not a Git checkout or the lookup fails.
    """
    target = (path or "").strip() or str(Path.cwd().resolve())
    cwd = str(Path(target).expanduser().resolve())
    try:
        result = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--abbrev-ref", "HEAD"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
            check=False,
        )
    except Exception as exc:
        logger.debug("git branch lookup failed for %s: %s", cwd, exc)
        return None
    if result.returncode != 0:
        return None
    branch = (result.stdout or "").strip()
    return branch or None


def git_repo_root_name(path: str | None = "") -> str | None:
    """Return the repository-root basename for ``path`` (no location, no spaces).

    Uses ``git rev-parse --git-common-dir`` from ``path``; the common dir always
    lives directly inside the actual repository root, so its parent's basename is
    the literal project name even from inside a linked worktree.

    Args:
        path: A directory inside the project. Defaults to the current working
            directory when empty.

    Returns:
        The repository-root basename (e.g. ``agent_command_center``), or
        ``None`` when ``path`` is not a Git checkout or the lookup fails.
    """
    target = (path or "").strip() or str(Path.cwd().resolve())
    cwd = str(Path(target).expanduser().resolve())
    try:
        result = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--git-common-dir"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
            check=False,
        )
    except Exception as exc:
        logger.debug("git common-dir lookup failed for %s: %s", cwd, exc)
        return None
    if result.returncode != 0:
        return None
    common = (result.stdout or "").strip()
    if not common:
        return None
    # ``--git-common-dir`` is absolute for linked worktrees but relative
    # (e.g. ``.git``) for the primary checkout; resolve it against the target
    # directory, not the current process working directory.
    root = (Path(cwd) / common).resolve().parent
    return root.name or None


def git_worktree_root_name(path: str | None = "") -> str | None:
    """Return the worktree-root basename for ``path``.

    Uses ``git rev-parse --show-toplevel`` which, for a linked worktree, returns
    the linked worktree directory (not the shared repository root).

    Args:
        path: A directory inside the worktree. Defaults to the current working
            directory when empty.

    Returns:
        The worktree-root basename, or ``None`` when ``path`` is not a Git
        checkout or the lookup fails.
    """
    target = (path or "").strip() or str(Path.cwd().resolve())
    cwd = str(Path(target).expanduser().resolve())
    try:
        result = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--show-toplevel"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
            check=False,
        )
    except Exception as exc:
        logger.debug("git worktree lookup failed for %s: %s", cwd, exc)
        return None
    if result.returncode != 0:
        return None
    top = (result.stdout or "").strip()
    if not top:
        return None
    return Path(top).resolve().name or None


def window_title_description(prompt: str) -> str:
    """Return the normalized, length-limited description shared by title lookup.

    This pure formatter lets focused actions exclude unrelated registry rows
    before reading transcripts or probing tmux for worktree context.
    """
    ai = normalize_task_description(prompt).strip() or (prompt or "").strip()
    if not ai:
        return "Agent"
    return ai[:120].rstrip() + "..." if len(ai) > 120 else ai


def build_window_title(
    prompt: str,
    project_path: str | None = "",
    worktree_path: str | None = None,
) -> str:
    """Build a Kitty window title: ``AI description - worktree``.

    The identity removed from the agent TUI status lines now lives in the Kitty
    window title so a running session stays identifiable. The project segment
    was deliberately dropped: worktree names already carry the repository name
    (``<repo>-wt-<task>``), so repeating the project only ate title width. The
    worktree name also *replaces* the branch segment: worktree directories are
    named after their branch here, so a separate branch segment only duplicated
    the worktree label.

    Parts:
        - AI description: the trimmed user prompt (<=120 chars).
        - worktree: the worktree-root basename (see :func:`git_worktree_root_name`),
          e.g. ``agent_command_center-wt-title-proj-worktree``. When the session
          is on the main checkout (worktree name equals the repository name) or
          no distinct worktree has been detected yet, the segment is the literal
          ``no worktree`` so titles never look like a false task worktree.

    Args:
        prompt: The user's task prompt (the "AI description").
        project_path: Project path used only as a fallback directory for the
            worktree lookup when ``worktree_path`` is not given. Retained as a
            positional compatibility surface for existing callers.
        worktree_path: Directory used for the worktree label lookup. Defaults to
            the current working directory.

    Returns:
        A ``" - "``-delimited title containing the description and worktree.
    """
    ai = window_title_description(prompt)
    # Prefer the supplied worktree/project path (a real directory inside the
    # worktree) for the Git lookups; fall back to the current directory only
    # when nothing was provided.
    wt = worktree_path or project_path or str(Path.cwd().resolve())
    worktree = git_worktree_root_name(wt) or Path(wt).expanduser().resolve().name or "main"
    # The repository name is no longer shown, but it is still needed to tell a
    # main-checkout session (worktree_root_name == repo name) from a real linked
    # worktree; that case gets an explicit placeholder instead of a label that
    # reads like a false worktree identity.
    project = git_repo_root_name(wt) or (project_folder_name(project_path) if project_path else worktree)
    if worktree == project:
        worktree = "no worktree"
    title = f"{ai} - {worktree}"
    logger.debug(
        "built window title ai=%r project=%r worktree=%r",
        ai,
        project,
        worktree,
    )
    return title


def completion_message_for_project(project_name: str) -> str:
    """Build a spoken completion message for code-commit launches."""
    project_label = project_name or "Agent Command Center"
    return COMMIT_TTS_MESSAGE_TEMPLATE.format(project_name=project_label)


def test_run_message_for_project(project_name: str) -> str:
    """Build a spoken announcement for a test-suite run.

    Args:
        project_name: Human-readable project name; falls back to the repo's
            default label when empty so the announcement is never blank.

    Returns:
        The spoken text, e.g. ``"Agent command center test"``.
    """
    project_label = project_name or "Agent Command Center"
    return TEST_TTS_MESSAGE_TEMPLATE.format(project_name=project_label)
