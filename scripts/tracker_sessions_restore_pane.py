"""tracker_sessions.py — environment, command and pane for a restored session."""
from __future__ import annotations

import subprocess
import sys
from typing import Any


def _restore_placement(entry: dict[str, Any], *, current: bool = False, route: bool = False) -> dict[str, Any]:
    """Resolve the connected display and apply native placement options locally.
    Parameters: entry - saved session; current - attach in place; route - request project placement.
    Returns: arguments for the placement or terminal callback.
    """
    print(f"entry=<redacted> current={current} route={route}", file=sys.stderr)
    saved = entry.get("terminal_monitor")
    monitor = None
    if saved:
        ensure_gui_session_env()
        monitor = saved_monitor_target(saved)
    options = _lifecycle_call(
        None, "session_lifecycle", action="restore_runtime", task="placement",
        current=current, saved=bool(saved), monitor=monitor, route=route,
    )
    if options is None:
        print({}, file=sys.stderr)
        return {}
    options.update(project_path=str(entry.get("project_path") or ""), launch_env=dict(entry.get("launch_env") or {}))
    print("options=<redacted placement>", file=sys.stderr)
    return options


def _apply_native_restore_env(setup: dict[str, Any], path: str, env: dict[str, str]) -> None:
    """Apply provider overrides and expand the Vibe home against the restored checkout.
    Parameters: setup - native recovery plan; path - checkout to open; env - launch environment updated in place.
    Returns: None.
    """
    print(f"setup=<redacted> path={path} env=<redacted>", file=sys.stderr)
    env.update(setup["env"])
    if setup["vibe"]:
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


def _open_restored_pane(name: str, path: str, argv: list[str], replace: bool, accept_race: bool) -> tuple[int, bool | None]:
    """Execute the native pane plan and check for a concurrent login recovery.
    Parameters: name - tmux target; path - working directory; argv - replacement or inner command;
        replace - execute a respawn; accept_race - accept an existing pane after a failed creation.
    Returns: tmux status and an optional final restore result.
    """
    print(f"name=<redacted> path={path} argv=<redacted> replace={replace} accept_race={accept_race}", file=sys.stderr)
    if replace:
        try:
            result = subprocess.run(
                argv,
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
        rc = create_tmux_agent_session(name, path, argv)
        if rc and accept_race and tmux_has_session(name):
            # The other login entrypoint may have created the pane first.
            print((rc, True), file=sys.stderr)
            return rc, True
    print((rc, None), file=sys.stderr)
    return rc, None
