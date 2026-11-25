#!/usr/bin/env python3
"""Install and handle Vibe's native session identity hook for ACC."""

import json
import os
import subprocess
from pathlib import Path
import sys
import tempfile
import tomllib

from tracker_sessions import get_session, persist_runtime_session_id_for_entry

HOOK_NAME = "acc-session-id"
WORKFLOW_HOOK = "acc-workflow-startup"
HOOK_TYPES = {
    HOOK_NAME: "session_start",
    "acc-turn-start": "pre_agent",
    "acc-turn-complete": "post_agent",
    "acc-turn-failed": "notification",
    WORKFLOW_HOOK: "pre_agent",
}
HOOK_MATCHES = {
    "acc-turn-start": "main",
    "acc-turn-complete": "main",
    "acc-turn-failed": "turn_failed",
    WORKFLOW_HOOK: "main",
}
HOOK_COMMAND = '"$HOME/.local/bin/acc-vibe-hook" >/dev/null 2>&1'
HOOK_COMMANDS = {WORKFLOW_HOOK: '"$HOME/.local/bin/acc-vibe-hook" --workflow-context 2>/dev/null'}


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
    present = set()
    for hook in hooks:
        if not isinstance(hook, dict):
            raise ValueError("invalid Vibe hook entry")
        name = hook.get("name")
        if name in HOOK_TYPES:
            if (hook.get("type") != HOOK_TYPES[name] or hook.get("command") != HOOK_COMMANDS.get(name, HOOK_COMMAND)
                    or (name in HOOK_MATCHES and hook.get("match") != HOOK_MATCHES[name])):
                raise ValueError(f"existing {name} hook is not managed by ACC")
            present.add(name)
    missing = [name for name in HOOK_TYPES if name not in present]
    if not missing:
        print(None, file=sys.stderr)
        return
    updated = original.rstrip() + "\n"
    for name in missing:
        matcher = f'match = "{HOOK_MATCHES[name]}"\n' if name in HOOK_MATCHES else ""
        command = HOOK_COMMANDS.get(name, HOOK_COMMAND)
        updated += (f'\n[[hooks]]\nname = "{name}"\ntype = "{HOOK_TYPES[name]}"\n'
                    + matcher + f"command = '{command}'\n")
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


def failed_turn_id(payload: dict) -> str:
    """Read the latest failed turn identity from Vibe's session journal.

    Parameters: payload - notification containing the session and transcript path.
    Returns: the failed turn ID, or an empty string when the evidence is unavailable.
    """
    print(f"payload={payload}", file=sys.stderr)
    session = payload.get("session_id")
    transcript = payload.get("transcript_path")
    result = ""
    if not isinstance(session, str) or not session or not isinstance(transcript, str) or not transcript:
        print(result, file=sys.stderr)
        return result
    try:
        files = sorted((Path(transcript) / "journal").glob("*.jsonl"), reverse=True)
        for path in files:
            for line in reversed(path.read_text(encoding="utf-8").splitlines()):
                record = json.loads(line)
                if record.get("type") != "projection_delta":
                    continue
                for delta in reversed(record.get("payload", {}).get("delta", [])):
                    if not isinstance(delta, dict):
                        continue
                    state = delta.get("state")
                    latest = state.get("latestTurn") if isinstance(state, dict) else None
                    if not isinstance(latest, dict):
                        continue
                    turn_id = latest.get("id")
                    if latest.get("sessionId") == session and latest.get("status") == "failed" and isinstance(turn_id, str):
                        result = turn_id.strip()
                    print(result, file=sys.stderr)
                    return result
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    print(result, file=sys.stderr)
    return result


def capture(payload: dict) -> None:
    """Forward root-agent turn events or record the native session identity.

    Parameters: payload - decoded Vibe lifecycle hook event.
    Returns: None after processing or ignoring the event.
    """
    print(f"payload={payload}", file=sys.stderr)
    if payload.get("parent_session_id"):
        print(None, file=sys.stderr)
        return
    event = payload.get("hook_event_name")
    if event in {"pre_agent", "post_agent", "notification"}:
        if event == "notification" and payload.get("notification_type") != "turn_failed":
            print(None, file=sys.stderr)
            return
        token = os.environ.get("CODEX_AGENT_RUN_ID", "").strip()
        if token:
            command = [str(Path.home() / ".local/bin/codex-agent-tracker")]
            if event == "pre_agent":
                command += ["turn-start", "--token", token, "--turn-id", str(payload.get("turn_id") or ""),
                            "--prompt", str(payload.get("prompt") or "")]
            elif event == "post_agent":
                command += ["turn-complete", "--token", token, "--status", "0"]
            else:
                turn_id = failed_turn_id(payload)
                if not turn_id:
                    print(None, file=sys.stderr)
                    return
                command += ["turn-complete", "--token", token, "--turn-id", turn_id, "--status", "1"]
            subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, check=False, timeout=10)
        print(None, file=sys.stderr)
        return
    if event != "session_start":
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


def workflow_startup_context(payload: dict) -> str:
    """Supply startup instructions while the assigned workflow awaits its tables.

    Parameters: payload - decoded Vibe lifecycle hook event.
    Returns: workflow startup context, or an empty string when it does not apply.
    """
    print(f"payload={payload}", file=sys.stderr)
    if payload.get("hook_event_name") != "pre_agent" or payload.get("parent_session_id"):
        print("", file=sys.stderr)
        return ""
    plan = Path(os.environ.get("ACC_WORKFLOW_FILE", ""))
    if not plan.is_absolute():
        print("", file=sys.stderr)
        return ""
    try:
        if plan.stat().st_size:
            print("", file=sys.stderr)
            return ""
    except FileNotFoundError:
        pass
    except OSError:
        print("", file=sys.stderr)
        return ""
    home = Path(os.environ.get("VIBE_HOME") or Path.home() / ".vibe").expanduser()
    try:
        instructions = (home / "AGENTS.md").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        print("", file=sys.stderr)
        return ""
    marker = "programming-prompts:vibe-workflow-startup"
    _, _, block = instructions.partition(f"<!-- {marker}:start -->")
    body, end, _ = block.partition(f"<!-- {marker}:end -->")
    startup = body.partition("\n\n")[2].strip()
    result = f"Write the workflow tables now at your assigned path `{plan}`. {startup}" if end and startup else ""
    print(result, file=sys.stderr)
    return result


def main(arguments: list[str]) -> int:
    """Install the hooks or handle a native lifecycle event from standard input.

    Parameters: arguments - command-line arguments following the executable.
    Returns: zero on success or one for invalid input or installation failure.
    """
    print(f"arguments={arguments}", file=sys.stderr)
    try:
        if len(arguments) == 2 and arguments[0] == "--install":
            install(Path(arguments[1]).expanduser())
        elif not arguments or arguments == ["--workflow-context"]:
            payload = json.load(sys.stdin)
            if not isinstance(payload, dict):
                raise ValueError("invalid hook payload")
            if arguments:
                context = workflow_startup_context(payload)
                if context:
                    print(json.dumps({"hook_specific_output": {"additional_context": context}}))
            else:
                capture(payload)
        else:
            raise ValueError("expected --install VIBE_HOME, --workflow-context, or a hook payload")
    except (OSError, ValueError, subprocess.TimeoutExpired, tomllib.TOMLDecodeError) as exc:
        print(f"Vibe hook: {exc}", file=sys.stderr)
        print(1, file=sys.stderr)
        return 1
    print(0, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
