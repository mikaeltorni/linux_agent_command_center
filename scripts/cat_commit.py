"""codex-agent-tracker — commit skill application and project root resolution.
"""
import os
import subprocess
import sys
from pathlib import Path




def apply_commit_skill(prompt: str) -> str:
    """Prefix commits so Codex/Qwen can auto-use the commit skill."""
    stripped = prompt.lstrip()
    lowered = stripped.lower()
    if (
        lowered.startswith(("/skill commit", "@commit"))
        or lowered in {"--add-skill=commit", "--add-skill commit"}
    ):
        return prompt
    if not stripped:
        # Bare commit-mode launch (e.g. `cac` with no prompt): run the commit
        # skill against the current repository with no extra instructions.
        return COMMIT_SKILL_PREFIX.strip()
    return f"{COMMIT_SKILL_PREFIX}{prompt}"


def apply_claude_commit_skill(prompt: str) -> str:
    """Build a Claude Code commit prompt that activates the commit skill.

    Claude Code does not support `/skill commit`; it activates skills by model
    invocation. A bare launch sends the standing commit instruction; a launch
    with a prompt appends that prompt as additional context.
    """
    stripped = prompt.strip()
    if not stripped:
        return CLAUDE_COMMIT_INSTRUCTION
    lowered = stripped.lower()
    if lowered.startswith(("/commit", "/skill commit", "@commit")):
        return prompt
    return f"{CLAUDE_COMMIT_INSTRUCTION}\n\nAdditional context: {prompt}"


def voice_label(agent_display: str = "", label: str = "", kind: str = "") -> str:
    """Return the short runtime name used for TTS announcements.

    Args:
        agent_display: Display label supplied by the runtime wrapper.
        label: Project/session label supplied by the wrapper.
        kind: Agent runtime kind.

    Returns:
        A compact spoken label. Project labels are intentionally ignored so
        announcements stay stable, short, and free of repeated "Agent" suffixes.
    """
    canonical = {
        "codex": "codex",
        "qwen": "Local",
        "api": "API",
        "claude": "claude",
        "cline": "cline",
        "grok": "grok",
        "openrouter": "OpenRouter",
        "nvidia": "NVIDIA",
    }
    if kind in canonical:
        return canonical[kind]

    display = (agent_display or "").strip()
    label = (label or "").strip()
    normalized = display or label
    if normalized == "Codex Agent":
        return "codex"
    if normalized.startswith("Local"):
        return "Local"
    return normalized


def resolve_project_root(cwd: str | None = None) -> str:
    """Resolve the project root for the current launch."""
    base = Path(cwd or os.getcwd()).expanduser()
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=base,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            return str(Path(result.stdout.strip()).resolve())
    except Exception:
        pass
    return str(base.resolve())


def is_git_project_root(project_path: str) -> bool:
    """Report whether ``project_path`` sits inside a git working tree.

    Args:
        project_path: Absolute path the agent would be launched from.

    Returns:
        True when git resolves a working tree for that path.
    """
    base = Path(project_path).expanduser()
    if not base.is_dir():
        return False
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=base,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
            check=False,
        )
    except Exception:
        return False
    return result.returncode == 0 and result.stdout.strip() == "true"


def require_git_project_root(project_path: str) -> None:
    """Refuse to launch an agent outside a git repository.

    Harnesses such as Claude Code only enable project features (slash commands,
    skills, trusted-workspace prompts) inside a trusted repository directory.
    Launching from ``$HOME`` silently degrades the session, so fail loudly with
    the remedy instead of starting a crippled agent.

    Args:
        project_path: Resolved project root for this launch.

    Raises:
        SystemExit: When the path is not inside a git working tree.
    """
    if is_git_project_root(project_path):
        return
    message = (
        f"refusing to launch outside a git repository path={project_path}; "
        "cd into the project checkout or worktree first"
    )
    append_log(message)
    print(f"agent-command-center: {message}", file=sys.stderr)
    raise SystemExit(2)


def resolve_resume_project_root(cwd: str | None = None) -> str:
    """Resolve a Codex-style resume to the repository's primary checkout.

    Args:
        cwd: Directory used to identify the repository. Defaults to the current
            process directory.

    Returns:
        The primary checkout for a Git worktree, or the normal project root
        outside linked-worktree repositories.
    """
    project_path = resolve_project_root(cwd)
    resume_path = default_project_root(project_path)
    if resume_path != project_path:
        append_log(
            "resume project normalized from linked worktree "
            f"project={human_project_name(resume_path)}"
        )
    return resume_path


def active_project_instance_number(state: dict, project_path: str, kind: str) -> int:
    """Return the next visible instance number for a project."""
    used = {
        int(agent.get("instance_number"))
        for agent in state.get("agents", {}).values()
        if agent.get("project_path") == project_path
        and agent.get("kind") == kind
        and str(agent.get("instance_number", "")).isdigit()
    }
    number = 1
    while number in used:
        number += 1
    return number
