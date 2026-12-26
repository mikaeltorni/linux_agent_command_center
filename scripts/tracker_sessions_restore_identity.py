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


def _explicit_identity(request: _RestoreRequest, entry: dict[str, Any]) -> _RestoreIdentity | None:
    """Use the conversation named by the saved launch command.

    Parameters: request - restore request; entry - saved registry row.
    Returns: the identity, with an empty ID when none is named, or None when it is rejected.
    """
    print("request=<redacted> entry=<redacted>", file=sys.stderr)
    runtime_id = ""
    validated_stored_id = False
    explicit_id = _explicit_resume_id(request.kind, list(entry.get("launch_command") or []))
    if explicit_id:
        validated_stored_id = request.validator is not None and request.validator(entry, explicit_id)
        if not validated_stored_id and (request.login_recovery or request.validator is not None):
            logger.warning("session restore could not validate explicit session id=%s kind=%s", request.session_id, request.kind)
            print(False, file=sys.stderr)
            print(None, file=sys.stderr)
            return None
        runtime_id = explicit_id
        if runtime_id != request.stored_id:
            entry = update_runtime_session_id(
                request.session_id, runtime_id, root=request.root, require_unclaimed=request.kind in {"antigravity", "opencode"},
                preserve_existing=request.kind == "opencode",
            )
            if entry is None:
                print(False, file=sys.stderr)
                print(None, file=sys.stderr)
                return None
    print("result=<redacted identity>", file=sys.stderr)
    return _RestoreIdentity(entry, runtime_id, validated_stored_id)


def _stored_identity(request: _RestoreRequest, entry: dict[str, Any]) -> _RestoreIdentity:
    """Use the captured conversation when it is assigned or still valid.

    Parameters: request - restore request; entry - saved registry row.
    Returns: the identity, with an empty ID when the captured one is stale.
    """
    print("request=<redacted> entry=<redacted>", file=sys.stderr)
    runtime_id = ""
    assigned_id = assigned_runtime_session_id(entry)
    validated_stored_id = request.validator is not None and request.validator(entry, request.stored_id)
    if assigned_id == request.stored_id:
        runtime_id = request.stored_id
        if request.validator is not None and not validated_stored_id:
            logger.info(
                "session restore retaining assigned runtime id=%s acc=%s",
                request.stored_id,
                request.session_id,
            )
    elif validated_stored_id or (request.validator is None and not request.login_recovery):
        runtime_id = request.stored_id
    else:
        logger.info(
            "session restore ignoring stale runtime id=%s acc=%s",
            request.stored_id,
            request.session_id,
        )
    print("result=<redacted identity>", file=sys.stderr)
    return _RestoreIdentity(entry, runtime_id, validated_stored_id)


def _resolved_identity(request: _RestoreRequest, entry: dict[str, Any]) -> _RestoreIdentity:
    """Look up an uncaptured conversation through the dispatcher.

    Parameters: request - restore request; entry - saved registry row.
    Returns: the identity, with an empty ID when no candidate can be claimed.
    """
    print("request=<redacted> entry=<redacted>", file=sys.stderr)
    runtime_id = ""
    # Login can recover an uncaptured provider rollout when the dispatcher can
    # match its original prompt. Project-wide "latest" is only for manual use.
    original_prompt = str(entry.get("copy_prompt") or "")
    launch_command = entry.get("launch_command") or []
    matchable_provider_launch = (
        request.kind in LAUNCHER_MODEL_KINDS and bool(original_prompt) and bool(launch_command)
        and str(launch_command[-1]).startswith(original_prompt)
    )
    if request.resolver and (not request.login_recovery or matchable_provider_launch):
        candidate = str(request.resolver(entry) or "").strip()
        if candidate:
            if (request.validator is None and not request.login_recovery
                    or request.validator is not None and request.validator(entry, candidate)):
                updated_entry = update_runtime_session_id(
                    request.session_id, candidate, root=request.root, require_unclaimed=request.automatic,
                )
                if updated_entry is not None or not request.automatic:
                    runtime_id = candidate
                if request.automatic and updated_entry is not None:
                    entry = updated_entry
            else:
                logger.info(
                    "session restore ignoring resolver runtime id=%s acc=%s",
                    candidate,
                    request.session_id,
                )
    print("result=<redacted identity>", file=sys.stderr)
    return _RestoreIdentity(entry, runtime_id)


def _restore_identity(
    request: _RestoreRequest, entry: dict[str, Any], override_id: str,
) -> _RestoreIdentity | None:
    """Choose the conversation: override, launch command, captured ID, then lookup.

    Parameters: request - restore request; entry - saved registry row; override_id - ID the caller chose.
    Returns: the chosen identity, or None when the restore must stop.
    """
    print("request=<redacted> entry=<redacted> override_id=<redacted>", file=sys.stderr)
    kind = request.kind
    stored_id = request.stored_id
    identity: _RestoreIdentity | None = _RestoreIdentity(entry, override_id)
    if not override_id and (kind in {"cline", "claude"} or kind in {"antigravity", "opencode"} and not stored_id):
        identity = _explicit_identity(request, entry)
        if identity is None:
            print(None, file=sys.stderr)
            return None
    if not identity.runtime_id and stored_id:
        identity = _stored_identity(request, identity.entry)
    if identity.runtime_id:
        print("result=<redacted identity>", file=sys.stderr)
        return identity
    entry = identity.entry
    if kind == "opencode" and (stored_id or entry.get("opencode_hook_session_id")):
        logger.warning("session restore could not validate the native OpenCode session id=%s", request.session_id)
        print(False)
        print(None, file=sys.stderr)
        return None
    resolved = _resolved_identity(request, entry)
    print("result=<redacted identity>", file=sys.stderr)
    return _RestoreIdentity(resolved.entry, resolved.runtime_id, identity.validated)
