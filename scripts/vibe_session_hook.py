#!/usr/bin/env python3
"""Install and handle Vibe's native session identity hook for ACC."""

import json
import os
from pathlib import Path
import sys
import tempfile
import tomllib

from tracker_sessions import get_session, persist_runtime_session_id_for_entry

HOOK_NAME = "acc-session-id"
HOOK_COMMAND = '"$HOME/.local/bin/acc-vibe-hook" >/dev/null 2>&1'


def install(home: Path) -> None:
    """Register the ACC hook while preserving all existing user hooks.

    Parameters: home - Vibe configuration directory.
    Returns: None after installation or when already registered.
    """
    print(f"home={home}", file=sys.stderr)
    home.mkdir(parents=True, exist_ok=True)
    path = home / "hooks.toml"
    if path.is_symlink():
        raise ValueError(f"refusing to replace symlink {path}")
    original = path.read_text(encoding="utf-8") if path.exists() else ""
    config = tomllib.loads(original)
    hooks = config.get("hooks", [])
    if not isinstance(hooks, list):
        raise ValueError("Vibe hooks must be an array")
    for hook in hooks:
        if hook.get("name") == HOOK_NAME:
            if hook.get("type") != "session_start" or hook.get("command") != HOOK_COMMAND:
                raise ValueError(f"existing {HOOK_NAME} hook is not managed by ACC")
            print(None, file=sys.stderr)
            return
    stanza = ('\n[[hooks]]\nname = "acc-session-id"\ntype = "session_start"\n'
              "command = '\"$HOME/.local/bin/acc-vibe-hook\" >/dev/null 2>&1'\n")
    updated = original.rstrip() + "\n" + stanza
    tomllib.loads(updated)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    name = ""
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=home, delete=False) as target:
            name = target.name
            target.write(updated)
        os.chmod(name, mode)
        os.replace(name, path)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)
    print(None, file=sys.stderr)


def capture(payload: dict) -> None:
    """Record the native session ID on its own matching ACC tmux session.

    Parameters: payload - decoded Vibe lifecycle hook event.
    Returns: None after processing or ignoring the event.
    """
    print(f"payload={payload}", file=sys.stderr)
    if payload.get("hook_event_name") != "session_start" or payload.get("parent_session_id"):
        print(None, file=sys.stderr)
        return
    runtime_id = payload.get("session_id")
    if not isinstance(runtime_id, str) or not runtime_id.strip():
        print(None, file=sys.stderr)
        return
    acc_id = os.environ.get("ACC_VIBE_SESSION_ID", "").strip()
    entry = get_session(acc_id) if acc_id else None
    if entry and entry.get("kind") == "vibe":
        persist_runtime_session_id_for_entry(entry, runtime_id)
    print(None, file=sys.stderr)


def main(arguments: list[str]) -> int:
    """Dispatch installation or a native hook event from standard input.

    Parameters: arguments - command-line arguments following the executable.
    Returns: zero on success or one for invalid input or installation failure.
    """
    print(f"arguments={arguments}", file=sys.stderr)
    try:
        if len(arguments) == 2 and arguments[0] == "--install":
            install(Path(arguments[1]).expanduser())
        elif not arguments:
            payload = json.load(sys.stdin)
            if not isinstance(payload, dict):
                raise ValueError("invalid hook payload")
            capture(payload)
        else:
            raise ValueError("expected --install VIBE_HOME or a hook payload")
    except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:
        print(f"Vibe hook: {exc}", file=sys.stderr)
        print(1, file=sys.stderr)
        return 1
    print(0, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
