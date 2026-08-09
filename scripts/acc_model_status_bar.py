#!/usr/bin/env python3
"""Provider-grouped payload for the ACC model status bar dock indicator.

The tracker monitor already publishes per-agent lifecycle rows to
``agent_status_snapshot.json``. That document is keyed by tmux/note id and is
tuned for outline painting, so a desktop indicator would have to re-join it
against the session registry on every redraw. This module owns that join once
and publishes a small, provider-grouped document
(``model_status_bar.json``) that a GNOME Shell extension can read directly:

* one row per provider (Codex, Claude, Grok, Qwen, …) with the number of live
  and currently running agents plus the symbolic icon name to render, and
* one nested row per agent with its phase, summarized title, worktree path,
  git branch, model name, and tmux session name for the click-through menu.

Consumers:
    agent-command-center model-status [--json|--plain]
    ~/.local/share/gnome-shell/extensions/acc-model-status@local

The payload is written from the same monitor tick that writes the status
snapshot, so it costs one extra JSON write per tick and no extra subprocesses.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from acc_logging_utils import get_logger, log_call

logger = get_logger(__name__)

PAYLOAD_FILENAME = "model_status_bar.json"

# Phases published by agent_status_publisher. RUNNING means the agent is
# actively working on a turn; the others are live-but-idle states that still
# belong in the menu (the user wants to see what each terminal is doing).
RUNNING_PHASES = frozenset({"RUNNING"})
ATTENTION_PHASES = frozenset({"WAITING", "INTERRUPTED"})

# Provider metadata, ordered as the indicator renders it. ``icon`` is the
# symbolic icon base name shipped with the extension; ``label`` is the
# human-facing provider name used in the menu header and tooltips.
PROVIDERS: tuple[dict[str, str], ...] = (
    {"kind": "claude", "label": "Claude", "icon": "acc-provider-claude-symbolic"},
    {"kind": "codex", "label": "Codex", "icon": "acc-provider-codex-symbolic"},
    {"kind": "grok", "label": "Grok", "icon": "acc-provider-grok-symbolic"},
    {"kind": "qwen", "label": "Qwen", "icon": "acc-provider-qwen-symbolic"},
    {"kind": "openrouter", "label": "OpenRouter", "icon": "acc-provider-openrouter-symbolic"},
    {"kind": "nvidia", "label": "NVIDIA", "icon": "acc-provider-nvidia-symbolic"},
    {"kind": "opencode", "label": "OpenCode", "icon": "acc-provider-opencode-symbolic"},
    {"kind": "cline", "label": "Cline", "icon": "acc-provider-cline-symbolic"},
    {"kind": "api", "label": "API", "icon": "acc-provider-api-symbolic"},
)
_PROVIDER_BY_KIND = {entry["kind"]: entry for entry in PROVIDERS}
_PROVIDER_ORDER = {entry["kind"]: index for index, entry in enumerate(PROVIDERS)}
_UNKNOWN_ICON = "acc-provider-generic-symbolic"

MAX_TITLE_CHARS = 140


def provider_meta(kind: str) -> dict[str, str]:
    """Return icon/label metadata for an agent kind.

    Args:
        kind: Agent runtime kind (``claude``, ``codex``, …).

    Returns:
        Metadata dict with ``kind``, ``label``, and ``icon``. Unknown kinds get
        a generic icon and a title-cased label so new providers still appear.
    """
    key = (kind or "").strip().lower()
    known = _PROVIDER_BY_KIND.get(key)
    if known:
        return dict(known)
    return {"kind": key or "unknown", "label": (key or "unknown").title(), "icon": _UNKNOWN_ICON}


def payload_path(state_dir: Path | None = None) -> Path:
    """Return the published model-status-bar document path."""
    from agent_status_publisher import default_state_dir

    return (state_dir or default_state_dir()) / PAYLOAD_FILENAME


def git_branch(worktree: str) -> str:
    """Return the checked-out branch for a worktree path without running git.

    Reads ``.git`` (directory or worktree gitdir pointer file) and parses
    ``HEAD``. This keeps the monitor tick subprocess-free.

    Args:
        worktree: Absolute path of a repository or linked worktree.

    Returns:
        Branch name, a short detached-HEAD sha, or an empty string when the
        path is not a git checkout.
    """
    path = (worktree or "").strip()
    if not path:
        return ""
    try:
        git_path = Path(path) / ".git"
        if git_path.is_file():
            pointer = git_path.read_text(encoding="utf-8").strip()
            if not pointer.startswith("gitdir:"):
                return ""
            git_dir = Path(pointer.split(":", 1)[1].strip())
            if not git_dir.is_absolute():
                git_dir = (Path(path) / git_dir).resolve()
        elif git_path.is_dir():
            git_dir = git_path
        else:
            return ""
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
    except OSError as exc:
        logger.debug("git branch read failed worktree=%s: %s", path, exc)
        return ""
    if head.startswith("ref:"):
        return head.split("/", 2)[-1].strip()
    return head[:10]


def _row_as_dict(entry: Any) -> dict[str, Any]:
    """Normalize an AgentStatusEntry or snapshot row into a plain dict."""
    if isinstance(entry, dict):
        return dict(entry)
    as_dict = getattr(entry, "as_dict", None)
    if callable(as_dict):
        return dict(as_dict())
    return {}


def _registry_by_tmux(registry_rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Index session registry rows by their tmux session name."""
    indexed: dict[str, dict[str, Any]] = {}
    for row in registry_rows or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("tmux_name") or "").strip()
        if name:
            indexed[name] = row
    return indexed


def _clean_title(text: str) -> str:
    """Collapse whitespace and clip a title to the menu-safe length."""
    collapsed = " ".join((text or "").split())
    if len(collapsed) > MAX_TITLE_CHARS:
        return collapsed[: MAX_TITLE_CHARS - 1].rstrip() + "…"
    return collapsed


def agent_title(registry_entry: dict[str, Any], kind: str) -> str:
    """Return the human-facing title for one agent row.

    Prefers the OpenRouter-summarized registry ``summary`` (the same label the
    session browser shows), then the launch prompt, then the agent label.

    Args:
        registry_entry: Session registry row for the agent (may be empty).
        kind: Agent runtime kind, used for the last-resort placeholder.

    Returns:
        A single-line title, never empty.
    """
    entry = registry_entry or {}
    summary = _clean_title(str(entry.get("summary") or ""))
    if summary and summary != f"({kind})":
        return summary
    env = entry.get("launch_env") if isinstance(entry.get("launch_env"), dict) else {}
    label = _clean_title(str(env.get("CODEX_AGENT_LABEL") or ""))
    if label:
        return label
    project = _clean_title(str(entry.get("project_name") or ""))
    if project:
        return project
    return f"({kind or 'agent'})"


def _agent_row(
    row: dict[str, Any],
    registry_entry: dict[str, Any],
    *,
    worktree_for: Callable[[str], str] | None,
) -> dict[str, Any]:
    """Build one published agent row from a status row plus its registry entry."""
    kind = str(row.get("kind") or registry_entry.get("kind") or "").strip().lower()
    tmux_name = str(row.get("tmux_name") or "").strip()
    env = registry_entry.get("launch_env") if isinstance(registry_entry.get("launch_env"), dict) else {}
    worktree = ""
    if worktree_for is not None and tmux_name:
        worktree = (worktree_for(tmux_name) or "").strip()
    if not worktree:
        worktree = str(registry_entry.get("project_path") or "").strip()
    return {
        "key": str(row.get("key") or ""),
        "kind": kind,
        "phase": str(row.get("phase") or "").strip().upper(),
        "active_turn": bool(row.get("active_turn")),
        "title": agent_title(registry_entry, kind),
        "project": str(registry_entry.get("project_name") or "").strip(),
        "worktree": worktree,
        "branch": git_branch(worktree),
        "model": str(env.get("CODEX_AGENT_MODEL_NAME") or "").strip(),
        "instance": str(env.get("CODEX_AGENT_INSTANCE") or "").strip(),
        "tmux_name": tmux_name,
        "session_id": str(registry_entry.get("id") or ""),
        "last_activity_at": str(row.get("last_activity_at") or ""),
    }


@log_call(logger)
def build_model_status_payload(
    entries: Iterable[Any],
    registry_rows: Iterable[dict[str, Any]],
    *,
    now: datetime | None = None,
    worktree_for: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    """Group live agent status rows by provider for the dock indicator.

    Args:
        entries: ``AgentStatusEntry`` objects or published snapshot rows.
        registry_rows: ACC session registry rows (for titles and worktrees).
        now: Reference clock for ``updated_at``.
        worktree_for: Optional tmux-name → live pane cwd probe. When omitted the
            registry ``project_path`` is used (no subprocess in the monitor tick).

    Returns:
        A JSON-ready document with ``providers`` (each holding ``agents``),
        ``total_live``, and ``total_running``.
    """
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    registry = _registry_by_tmux(registry_rows)
    grouped: dict[str, list[dict[str, Any]]] = {}
    for entry in entries or []:
        row = _row_as_dict(entry)
        if not row:
            continue
        tmux_name = str(row.get("tmux_name") or "").strip()
        registry_entry = registry.get(tmux_name, {})
        agent = _agent_row(row, registry_entry, worktree_for=worktree_for)
        if not agent["kind"]:
            continue
        grouped.setdefault(agent["kind"], []).append(agent)

    providers: list[dict[str, Any]] = []
    total_live = 0
    total_running = 0
    for kind in sorted(grouped, key=lambda item: (_PROVIDER_ORDER.get(item, len(PROVIDERS)), item)):
        agents = sorted(
            grouped[kind],
            key=lambda agent: (agent["phase"] not in RUNNING_PHASES, agent["title"].lower()),
        )
        running = sum(1 for agent in agents if agent["phase"] in RUNNING_PHASES)
        attention = sum(1 for agent in agents if agent["phase"] in ATTENTION_PHASES)
        meta = provider_meta(kind)
        providers.append(
            {
                "kind": kind,
                "label": meta["label"],
                "icon": meta["icon"],
                "live": len(agents),
                "running": running,
                "attention": attention,
                "agents": agents,
            }
        )
        total_live += len(agents)
        total_running += running
    payload = {
        "updated_at": reference.astimezone(timezone.utc).isoformat(),
        "providers": providers,
        "total_live": total_live,
        "total_running": total_running,
    }
    logger.debug(
        "model status payload built providers=%s live=%s running=%s",
        len(providers),
        total_live,
        total_running,
    )
    return payload


def empty_payload(now: datetime | None = None) -> dict[str, Any]:
    """Return a well-formed payload with no providers (nothing running)."""
    reference = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return {
        "updated_at": reference.isoformat(),
        "providers": [],
        "total_live": 0,
        "total_running": 0,
    }


@log_call(logger)
def write_model_status_payload(
    payload: dict[str, Any],
    *,
    path: Path | None = None,
) -> Path:
    """Atomically publish the model status bar payload.

    Args:
        payload: Document from :func:`build_model_status_payload`.
        path: Destination path; defaults to the tracker state directory.

    Returns:
        The path written.
    """
    target = path or payload_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    document = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(document, encoding="utf-8")
    os.replace(tmp, target)
    # Debug only: the monitor tick republishes every second; avoid log spam.
    logger.debug("model status payload written path=%s", target)
    return target


def read_model_status_payload(path: Path | None = None) -> dict[str, Any]:
    """Load the published payload, returning an empty document when missing."""
    target = path or payload_path()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.debug("model status payload unreadable path=%s: %s", target, exc)
        return empty_payload()
    if not isinstance(raw, dict):
        return empty_payload()
    raw.setdefault("providers", [])
    raw.setdefault("total_live", 0)
    raw.setdefault("total_running", 0)
    return raw


@log_call(logger)
def publish_model_status(
    entries: Iterable[Any],
    registry_rows: Iterable[dict[str, Any]],
    *,
    now: datetime | None = None,
    state_dir: Path | None = None,
    worktree_for: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    """Build and write the dock indicator payload for one monitor tick.

    Args:
        entries: Status rows for live agent terminals.
        registry_rows: ACC session registry rows.
        now: Reference clock.
        state_dir: Tracker state directory owning the payload file.
        worktree_for: Optional live pane-cwd probe (unused by the monitor tick).

    Returns:
        The payload document that was written.
    """
    payload = build_model_status_payload(
        entries,
        registry_rows,
        now=now,
        worktree_for=worktree_for,
    )
    write_model_status_payload(payload, path=payload_path(state_dir))
    return payload


def render_plain(payload: dict[str, Any]) -> str:
    """Render a published payload as human-readable console text.

    Args:
        payload: Document from :func:`build_model_status_payload`.

    Returns:
        Multi-line text: one provider header per provider plus indented agent
        rows, or a single "no agents" line.
    """
    providers = payload.get("providers") or []
    if not providers:
        return "No agent terminals are running."
    lines: list[str] = []
    for provider in providers:
        lines.append(
            f"{provider.get('label', '?')}: {provider.get('running', 0)} running "
            f"/ {provider.get('live', 0)} live"
        )
        for agent in provider.get("agents") or []:
            branch = agent.get("branch") or ""
            where = agent.get("worktree") or ""
            suffix = f" [{branch}]" if branch else ""
            lines.append(f"  {agent.get('phase', '?'):<12} {agent.get('title', '')}")
            if where:
                lines.append(f"               {where}{suffix}")
    return "\n".join(lines)
