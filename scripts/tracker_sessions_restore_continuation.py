"""tracker_sessions.py — continue interrupted turns when login reopens a session."""
from __future__ import annotations

import sys
import time
from dataclasses import dataclass

from session_worktree import vibe_projection_checkpoint


@dataclass(frozen=True)
class _BootContinuation:
    """The prompt that resumes a turn, or the Vibe turn to watch before prompting."""

    prompt: str = ""
    vibe_turn: str = ""
    boot_at: int = 0


def _login_conversation_is_unique(request: _RestoreRequest, identity: _RestoreIdentity) -> bool:
    """Check that no other session claims the conversation login would reopen.

    Parameters: request - restore request; identity - chosen conversation.
    Returns: whether login may reopen it.
    """
    if not identity.runtime_id:
        return False
    if request.kind in {"cline", "claude"}:
        return _explicit_resume_owns_login_restore(identity.entry, identity.runtime_id, request.root)
    return identity.runtime_id not in claimed_runtime_session_ids(
        str(identity.entry.get("project_path") or ""), request.kind,
        exclude_session_id=request.session_id, root=request.root,
    )


def _login_continuation(
    request: _RestoreRequest, identity: _RestoreIdentity, env: dict[str, str],
) -> _BootContinuation | None:
    """Plan how login continues the interrupted turn; may point env at Vibe's store.

    Parameters: request - restore request; identity - chosen conversation; env - launch environment, updated in place.
    Returns: the continuation, or None when the conversation is not safely owned.
    """
    if not _login_conversation_is_unique(request, identity):
        logger.warning("session login restore has no unique validated conversation id=%s kind=%s",
                       request.session_id, request.kind)
        print(False, file=sys.stderr)
        return None
    if request.kind == "vibe":
        saved = vibe_projection_checkpoint(
            identity.runtime_id, env.get("VIBE_HOME") or env.get("CODEX_HOME") or "",
            transcript_path=identity.entry.get("vibe_transcript_path") or "",
            storage_root=env.get("VIBE_SESSION_LOGGING__SAVE_DIR") or "",
        )
        if saved is not None:
            native_root, _ = saved
            if native_root.parent.name == "unified":
                env["VIBE_SESSION_LOGGING__SAVE_DIR"] = str(native_root.parent.parent)
    if not identity.validated and identity.runtime_id == request.stored_id:
        return _BootContinuation()
    boot_at = time.time_ns() - time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    prompt, vibe_turn = _boot_continuation(
        identity.entry, identity.runtime_id, boot_at, request.root or state_dir(),
    )
    return _BootContinuation(prompt, vibe_turn, boot_at)


def _deliver_continuation(
    request: _RestoreRequest, identity: _RestoreIdentity, continuation: _BootContinuation,
    env: dict[str, str], reopened_at_ns: int,
) -> None:
    """Send the continuation that the reopened CLI did not take on its command line.

    Parameters: request - restore request; identity - chosen conversation; continuation - planned prompt;
        env - launch environment; reopened_at_ns - when the pane was reopened.
    Returns: None.
    """
    if request.kind == "cline" and continuation.prompt:
        from agent_workflow_status import update_workflow_recovery, workflow_request_source

        # Cline 3 discards positional prompts on --id resume. Deliver the
        # prompt after its chat composer opens and retain the same workflow.
        submitted_at = time.time_ns()
        if _submit_boot_prompt(request.tmux_name, continuation.prompt):
            plan = workflow_request_source(identity.entry)
            if plan is not None:
                update_workflow_recovery(plan, boot_continuation_ns=submitted_at)
            logger.info("session boot continuation requested id=%s", request.session_id)
        else:
            logger.warning("Cline boot continuation did not reach a detached chat pane id=%s", request.session_id)
    elif continuation.vibe_turn:
        from session_worktree import vibe_turn_recovery_state

        submitted = _submit_boot_prompt(
            request.tmux_name, BOOT_CONTINUATION_PROMPT,
            vibe_interrupted=lambda: vibe_turn_recovery_state(
                identity.runtime_id, continuation.vibe_turn, env.get("VIBE_HOME") or env.get("CODEX_HOME") or "",
                boot_ns=continuation.boot_at, transcript_path=identity.entry.get("vibe_transcript_path") or "",
                reopened_at_ns=reopened_at_ns,
                storage_root=env.get("VIBE_SESSION_LOGGING__SAVE_DIR") or "",
            )[0] == "prompt",
        )
        if submitted:
            print(f"session boot continuation requested id={request.session_id} after Vibe ended its recovered turn",
                  file=sys.stderr)
    elif continuation.prompt:
        logger.info("session boot continuation requested id=%s", request.session_id)
