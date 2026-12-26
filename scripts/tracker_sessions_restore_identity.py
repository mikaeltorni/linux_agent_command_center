"""tracker_sessions.py — choose the native conversation a session restore resumes."""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


@dataclass(frozen=True)
class _RestoreRequest:
    """What one restore call asked for, with the saved facts that qualify it."""

    session_id: str
    root: Path | None
    kind: str
    tmux_name: str
    live: bool
    replace_live: bool
    automatic: bool
    login_recovery: bool
    stored_id: str
    resolver: Callable[[dict[str, Any]], str] | None
    validator: Callable[[dict[str, Any], str], bool] | None


@dataclass(frozen=True)
class _RestoreIdentity:
    """The registry row and native conversation ID a restore will use."""

    entry: dict[str, Any]
    runtime_id: str
    validated: bool = False


def _restore_identity(
    request: _RestoreRequest, entry: dict[str, Any], override_id: str,
) -> _RestoreIdentity | None:
    """Supply provider callbacks requested by the native recovery decision.
    Parameters: request - restore facts and callbacks; entry - saved launch; override_id - chosen conversation.
    Returns: the selected identity or None if recovery was refused.
    """
    print("request=<redacted> entry=<redacted> override_id=<redacted>", file=sys.stderr)
    command = list(entry.get("launch_command") or [])
    facts = dict(
        kind=request.kind, chosen=override_id, stored=request.stored_id,
        command=command, prompt=str(entry.get("copy_prompt") or ""),
        hook=str(entry.get("opencode_hook_session_id") or ""),
        automatic=request.automatic, login=request.login_recovery,
        provider=request.kind in LAUNCHER_MODEL_KINDS,
        validator=request.validator is not None, resolver=bool(request.resolver),
    )
    while True:
        action, *args = _lifecycle_call(None, "session_lifecycle", action="identity", **facts)
        if action == "explicit":
            facts["explicit"] = _explicit_resume_id(request.kind, command)
        elif action in ("checked", "verified"):
            facts[action] = bool(request.validator(entry, args[0]))
        elif action == "resolve":
            facts["candidate"] = str(request.resolver(entry) or "").strip()
        elif action == "reject":
            logger.warning("%s id=%s kind=%s", args[0], request.session_id, request.kind)
            result = None
            break
        elif action == "bind":
            runtime_id, validated, exclusive, preserve, refresh = args
            updated = update_runtime_session_id(
                request.session_id, runtime_id, root=request.root,
                require_unclaimed=exclusive, preserve_existing=preserve,
            )
            if refresh and updated is None:
                result = None if "candidate" not in facts else _RestoreIdentity(entry, "")
            else:
                result = _RestoreIdentity(updated if refresh else entry, runtime_id, validated)
            break
        elif action == "use":
            result = _RestoreIdentity(entry, *args)
            break
        else:
            raise RuntimeError("Unknown session recovery action")
    print("result=<redacted identity>" if result is not None else None, file=sys.stderr)
    return result
