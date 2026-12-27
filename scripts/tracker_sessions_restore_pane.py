"""tracker_sessions.py — environment, command and pane for a restored session."""
from __future__ import annotations

import subprocess
import sys
from typing import Any


def _apply_native_restore_env(request: _RestoreRequest, runtime_id: str, path: str, env: dict[str, str]) -> None:
    """Point Antigravity and Vibe at the state their restored session owns.

    Parameters: request - restore request; runtime_id - chosen conversation; path - checkout to open;
        env - launch environment, updated in place.
    Returns: None.
    """
    print(f"request=<redacted> runtime_id=<redacted> path={path} env=<redacted>", file=sys.stderr)
    if request.kind == "antigravity":
        env["ACC_TRACKER_STATE_DIR"] = str(request.root or state_dir())
        env["ACC_ANTIGRAVITY_SESSION_ID"] = request.session_id if runtime_id else ""
    if request.kind == "vibe":
        vibe_home = vibe_home_at_project(
            env.get("VIBE_HOME") or env.get("CODEX_HOME") or "", path,
        )
        env["VIBE_HOME"] = env["CODEX_HOME"] = vibe_home
    print(None, file=sys.stderr)


def _confirmed_vibe_retry(request: _RestoreRequest, entry: dict[str, Any]) -> tuple[list[str], bool | None]:
    """Offer to rerun a Vibe transfer that never produced a conversation.

    Parameters: request - restore request; entry - saved registry row.
    Returns: the retry command, and the restore result when the restore ends here.
    """
    print("request=<redacted> entry=<redacted>", file=sys.stderr)
    retry_command = _saved_vibe_transfer_command(entry)
    if retry_command:
        if not _confirm_vibe_transfer_retry():
            print(([], False), file=sys.stderr)
            return [], False
        if tmux_has_session(request.tmux_name):
            print(([], True), file=sys.stderr)
            return [], True
        if get_session(request.session_id, root=request.root) != entry:
            print("Vibe transfer changed during retry confirmation", file=sys.stderr)
            print(([], False), file=sys.stderr)
            return [], False
    print("(<redacted command>, None)", file=sys.stderr)
    return retry_command, None


def _open_restored_pane(request: _RestoreRequest, path: str, inner: list[str]) -> tuple[int, bool | None]:
    """Respawn the live pane or create the session's tmux pane.

    Parameters: request - restore request; path - checkout to open; inner - tracker command to run.
    Returns: the tmux exit code, and the restore result when the restore ends here.
    """
    print(f"request=<redacted> path={path} inner=<redacted>", file=sys.stderr)
    if request.live:
        try:
            result = subprocess.run(
                ["tmux", "respawn-pane", "-k", "-t", f"={request.tmux_name}:0.0",
                 "-c", path, "bash", "-lc", build_persistent_shell_command(inner)],
                check=False, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                text=True,
            )
            rc = result.returncode
            if rc:
                print(f"session respawn failed rc={rc}", file=sys.stderr)
        except OSError as exc:
            print(f"session respawn failed errno={exc.errno}", file=sys.stderr)
            print((1, False), file=sys.stderr)
            return 1, False
    else:
        rc = create_tmux_agent_session(request.tmux_name, path, inner)
        if rc and request.automatic and request.kind == "codex" and tmux_has_session(request.tmux_name):
            # The other login entrypoint may have created the pane first.
            print((rc, True), file=sys.stderr)
            return rc, True
    print((rc, None), file=sys.stderr)
    return rc, None
