#!/usr/bin/env python3
"""Install and handle Vibe's native session identity hook for ACC."""

import json
import os
import re
import subprocess
from pathlib import Path
import sys
import tempfile
import time
import tomllib

from tracker_sessions import (
    BOOT_CONTINUATION_PROMPT,
    bind_vibe_runtime_session,
    get_session,
    persist_runtime_session_id_for_entry,
    state_dir,
)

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


def _pending_update(cache: dict) -> str:
    """Validate a version record before applying Vibe's dismissal field.

    Parameters: cache - decoded Vibe update cache section or legacy document.
    Returns: the cached version to dismiss, or an empty string.
    """
    print(f"cache={object.__repr__(cache)}", file=sys.stderr)
    version = cache.get("latest_version") if isinstance(cache, dict) else None
    result = version if (
        isinstance(version, str) and type(cache.get("stored_at_timestamp")) is int
        and version != cache.get("dismissed_version")
    ) else ""
    print(result, file=sys.stderr)
    return result


def _replace_update_cache(path: Path, original: str, updated: str) -> None:
    """Replace only the observed cache version using a same-directory atomic write.

    Parameters: path - native cache file; original - observed text; updated - validated replacement.
    Returns: None.
    """
    print(f"path={path} original={object.__repr__(original)} updated={object.__repr__(updated)}", file=sys.stderr)
    if updated != original and not path.is_symlink():
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as target:
                temporary = Path(target.name)
                target.write(updated)
            temporary.chmod(path.stat().st_mode & 0o777)
            if path.read_text(encoding="utf-8") == original:
                temporary.replace(path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    print(None, file=sys.stderr)


def _dismiss_update_toml(path: Path, original: str, document: dict, version: str) -> None:
    """Apply Vibe's dismissal to its generated TOML while preserving other sections.

    Parameters: path - cache file; original - native TOML text; document - parsed cache;
        version - cached release to dismiss.
    Returns: None after applying a verified edit or skipping an unrecognized layout.
    """
    print(f"path={path} original={object.__repr__(original)} document={object.__repr__(document)} version={version}", file=sys.stderr)
    section = re.search(r"(?m)^[ \t]*\[update_cache\][ \t]*(?:#[^\n]*)?\n", original)
    if section:
        rest = original[section.end():]
        following = re.search(r"(?m)^[ \t]*\[", rest)
        end = following.start() if following else len(rest)
        line = f"dismissed_version = {json.dumps(version)}"
        body, replacements = re.subn(r"(?m)^[ \t]*dismissed_version[ \t]*=[^\r\n]*",
                                     lambda _: line, rest[:end], count=1)
        if not replacements:
            body = line + "\n" + body
        candidate = original[:section.end()] + body + rest[end:]
        expected = {**document, "update_cache": {**document["update_cache"], "dismissed_version": version}}
        if tomllib.loads(candidate) == expected:
            _replace_update_cache(path, original, candidate)
    print(None, file=sys.stderr)


def dismiss_vibe_startup_update(home: Path) -> None:
    """Continue past a cached release notice before Vibe opens the interactive session.

    Parameters: home - Vibe home used by the managed launch.
    Returns: None after updating the native dismissal or when no usable notice exists.
    """
    print(f"home={home}", file=sys.stderr)
    try:
        path = home / "cache.toml"
        original = path.read_text(encoding="utf-8") if path.is_file() else ""
        document = tomllib.loads(original)
        cache = document.get("update_cache")
        if isinstance(cache, dict) and cache:
            version = _pending_update(cache)
            if version:
                _dismiss_update_toml(path, original, document, version)
        else:
            path = home / "update_cache.json"
            original = path.read_text(encoding="utf-8")
            cache = json.loads(original)
            version = _pending_update(cache)
            if version:
                updated = json.dumps({**cache, "dismissed_version": version}, ensure_ascii=False) + "\n"
                _replace_update_cache(path, original, updated)
    except (OSError, ValueError):
        pass  # The cache is optional and Vibe still owns its startup if the write is unavailable.
    print(None, file=sys.stderr)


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


def track_resumed_turn(entry: dict, runtime_id: str, transcript: Path) -> None:
    """Reconnect ACC tracking to an exact turn Vibe carried across reboot.

    Parameters: entry - saved ACC session; runtime_id - conversation reported by Vibe;
        transcript - the native conversation directory.
    Returns: None after forwarding or ignoring the native resume.
    """
    print(f"entry={object.__repr__(entry)} runtime_id={runtime_id} transcript={transcript}", file=sys.stderr)
    from agent_workflow_status import (
        finish_registered_workflow,
        read_workflow_completion,
        read_workflow_request,
        reopen_vibe_workflow,
        workflow_ended_during_shutdown,
        workflow_request_source,
    )
    from session_worktree import vibe_turn_recovery_state

    token = os.environ.get("CODEX_AGENT_RUN_ID", "").strip()
    plan = workflow_request_source(entry)
    if not token or plan is None or entry.get("runtime_session_id") != runtime_id:
        print(None, file=sys.stderr)
        return
    request = read_workflow_request(plan)
    turn_id = request.get("turn_id")
    requested_at = request.get("requested_at_ns", 0)
    boot_at = time.time_ns() - time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    if not turn_id or not 0 < requested_at < boot_at:
        print(None, file=sys.stderr)
        return
    try:
        receipt = transcript / "recovery-attempts.json"
        attempt = json.loads(receipt.read_bytes())
        attempted = (receipt.stat().st_mtime_ns >= boot_at and isinstance(attempt, dict)
                     and attempt.get("turnId") == turn_id)
    except (OSError, ValueError):
        attempted = False
    completion = read_workflow_completion(plan)
    has_saved_end = completion.get("requested_at_ns") == requested_at
    if not attempted or (has_saved_end and not workflow_ended_during_shutdown(completion, requested_at, boot_at)):
        print(None, file=sys.stderr)
        return
    state, completed_ns = vibe_turn_recovery_state(
        runtime_id, turn_id, "", boot_ns=boot_at, transcript_path=str(transcript),
    )
    if state == "complete" and boot_at <= completed_ns <= time.time_ns():
        finish_registered_workflow(entry, completed_ns / 1_000_000_000, state_dir())
    elif state == "open":
        if has_saved_end and not reopen_vibe_workflow(entry, requested_at, turn_id, completion, state_dir()):
            print(None, file=sys.stderr)
            return
        subprocess.run(
            [str(Path.home() / ".local/bin/codex-agent-tracker"), "turn-start",
             "--token", token, "--turn-id", turn_id],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, check=False, timeout=10,
        )
    print(None, file=sys.stderr)


def capture(payload: dict) -> None:
    """Forward root-agent turn events or record the native session and its transcript directory.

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
                turn_id = payload.get("turn_id")
                if isinstance(turn_id, str) and turn_id:
                    command += ["--turn-id", turn_id]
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
        transcript = payload.get("transcript_path")
        path = Path(transcript) if isinstance(transcript, str) else None
        if path is not None and path.is_absolute() and path.name == runtime_id:
            bind_vibe_runtime_session(entry, runtime_id, path)
            if payload.get("source") == "resume":
                track_resumed_turn(entry, runtime_id, path)
        else:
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


def block_unmatched_recovery(payload: dict) -> bool:
    """Keep ACC's automatic prompt bound to its saved Vibe conversation.

    Parameters: payload - decoded Vibe hook event.
    Returns: whether Vibe should deny the automatic prompt before inference.
    """
    print(f"payload={object.__repr__(payload)}", file=sys.stderr)
    if (payload.get("hook_event_name") != "pre_agent" or payload.get("parent_session_id")
            or payload.get("prompt") != BOOT_CONTINUATION_PROMPT):
        print(False, file=sys.stderr)
        return False
    acc_id = os.environ.get("ACC_VIBE_SESSION_ID", "").strip()
    if not acc_id:
        print(False, file=sys.stderr)
        return False
    try:
        entry = get_session(acc_id) or {}
    except (OSError, ValueError):
        entry = {}
    expected_id = entry.get("runtime_session_id")
    blocked = entry.get("kind") != "vibe" or not expected_id or payload.get("session_id") != expected_id
    print(blocked, file=sys.stderr)
    return blocked


def main(arguments: list[str]) -> int:
    """Install hooks, prepare a managed startup, or read a native event from standard input.

    Parameters: arguments - command-line arguments following the executable.
    Returns: zero on success or one for invalid input or installation failure.
    """
    print(f"arguments={arguments}", file=sys.stderr)
    try:
        if len(arguments) == 2 and arguments[0] in {"--install", "--prepare-launch"}:
            home = Path(arguments[1]).expanduser()
            install(home)
            if arguments[0] == "--prepare-launch":
                dismiss_vibe_startup_update(home)
        elif not arguments or arguments == ["--workflow-context"]:
            payload = json.load(sys.stdin)
            if not isinstance(payload, dict):
                raise ValueError("invalid hook payload")
            if block_unmatched_recovery(payload):
                if arguments:
                    print(json.dumps({
                        "decision": "deny",
                        "reason": "ACC stopped automatic continuation because Vibe did not reopen the saved conversation.",
                    }))
            elif arguments:
                context = workflow_startup_context(payload)
                if context:
                    print(json.dumps({"hook_specific_output": {"additional_context": context}}))
            else:
                capture(payload)
        else:
            raise ValueError("expected --install VIBE_HOME, --prepare-launch VIBE_HOME, --workflow-context, or a hook payload")
    except (OSError, ValueError, subprocess.TimeoutExpired, tomllib.TOMLDecodeError) as exc:
        print(f"Vibe hook: {exc}", file=sys.stderr)
        print(1, file=sys.stderr)
        return 1
    print(0, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
