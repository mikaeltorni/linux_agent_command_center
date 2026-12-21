#!/usr/bin/env python3
"""Bridge native Antigravity status updates to ACC turn and usage tracking."""

import os
import sys

# Antigravity can kill a refresh even during interpreter shutdown. Consume
# the whole input before acknowledging it, then keep imports, journal locks
# and tracker calls off the statusline's deadline. Hooks and the synchronous
# fallback still serialize lifecycle changes before returning to the CLI.
if __name__ == "__main__" and len(sys.argv) == 1 and os.environ.get("ACC_ANTIGRAVITY_RUN_ID"):
    import io

    sample = sys.stdin.read()
    if os.fork():
        os._exit(0)
    os.setsid()
    with open(os.devnull, "r+b") as sink:
        for fd in (0, 1, 2):
            os.dup2(sink.fileno(), fd)
    sys.stdin = io.StringIO(sample)
    del sample

from datetime import datetime, timezone
import fcntl
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time
from uuid import UUID, uuid4

ACTIVE = {"working", "tool_use"}
OPEN = ACTIVE | {"reviewing"}
CONTINUATION_PREFIX = "ag-resume-"


def antigravity_question_picker(pane_text: str) -> bool:
    """Identify a numbered question with live picker controls near the footer.

    Parameters: pane_text - current Antigravity terminal capture.
    Returns: whether the picker is waiting for a selection.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    tail = "\n".join(pane_text.rstrip().splitlines()[-4:])
    result = bool(
        re.search(r"^\s*Question\s+\d+/\d+:", pane_text, re.MULTILINE)
        and re.search(r"Navigate\s*·\s*enter Select\s*·\s*esc Skip(?:\s*·\s*ctrl\+r Review)?\s*$",
                      tail, re.MULTILINE | re.IGNORECASE)
    )
    print(result, file=sys.stderr)
    return result


def antigravity_footer_model(pane_text: str) -> str:
    """Read the selected model only from the last nonblank native status line.

    Parameters: pane_text - current Antigravity terminal capture including scrollback.
    Returns: catalog display label or an empty string when the footer is hidden.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    from agent_model_catalog import ANTIGRAVITY_MODELS

    footer = pane_text.rstrip().rpartition("\n")[2].strip()
    match = re.fullmatch(
        r"(?:\? for shortcuts\s+[\w-]+|accept-edits)\s*·\s*([^·]+?)(?:\s*·\s*[\w-]+)?",
        footer,
    )
    label = match[1].casefold() if match else ""
    result = next((spec.label for spec in ANTIGRAVITY_MODELS if spec.label.casefold() == label), "")
    print(result, file=sys.stderr)
    return result


def saved_conversation_exists(home, conversation):
    """Check that an exact native conversation can be selected on this machine.

    Parameters: home - Antigravity user's home directory; conversation - native conversation UUID.
    Returns: whether the provider's corresponding conversation database exists.
    """
    print(f"home={home} conversation={conversation}", file=sys.stderr)
    try:
        canonical = str(UUID(conversation))
    except (ValueError, TypeError, AttributeError):
        print(False, file=sys.stderr)
        return False
    result = conversation == canonical and (
        home / ".gemini" / "antigravity-cli" / "conversations" / f"{canonical}.db"
    ).is_file()
    print(result, file=sys.stderr)
    return result


def parse_status(payload):
    """Select the telemetry fields ACC consumes from native status JSON.

    Parameters: payload - decoded provider status object.
    Returns: conversation UUID and sanitized status row, or None before a conversation.
    """
    print(f"payload_is_object={isinstance(payload, dict)}", file=sys.stderr)
    try:
        conversation = str(UUID(payload["conversation_id"]))
    except (ValueError, KeyError, TypeError, AttributeError):
        print(None, file=sys.stderr)
        return None
    context = payload.get("context_window") or {}
    counts = [context.get(key) for key in ("total_input_tokens", "total_output_tokens")]
    total = sum(counts) if all(type(count) is int and count >= 0 for count in counts) else None
    state = "reviewing" if payload.get("tool_confirmation_pending") else payload.get("agent_state")
    row = {"at": time.time(), "state": state, "total": total, "cwd": payload.get("cwd", "")}
    print((conversation, row), file=sys.stderr)
    return conversation, row


def configure_hooks(path):
    """Add ACC's named lifecycle hooks while retaining unrelated hook groups.

    Parameters: path - Antigravity's global hook configuration.
    Returns: None after the hook group is current.
    """
    print(f"path={path}", file=sys.stderr)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name("acc-hooks.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        config = json.loads(path.read_text()) if path.exists() else {}
        entry = {"command": '"$HOME/.local/bin/antigravity_status.py" --hook', "type": "command"}
        desired = {"PreInvocation": [entry], "Stop": [entry]}
        if config.get("acc-antigravity-lifecycle") != desired:
            config["acc-antigravity-lifecycle"] = desired
            with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as output:
                staged = Path(output.name)
                try:
                    json.dump(config, output, indent=2)
                    output.write("\n")
                    output.close()
                    staged.replace(path)
                finally:
                    staged.unlink(missing_ok=True)
    print(None, file=sys.stderr)


def parse_hook(payload):
    """Convert native invocation and stop events into timeline samples.

    Parameters: payload - decoded hook JSON.
    Returns: conversation and sample, or None for intermediate stops and unrelated events.
    """
    print(f"payload=<hook event={payload.get('hookEventName')}>", file=sys.stderr)
    event = payload.get("hookEventName")
    if event == "PreInvocation":
        state = "working"
    elif event == "Stop":
        if payload.get("error") or payload.get("terminationReason") in ("ERROR", "USER_CANCELED"):
            state = "error"
        elif payload.get("fullyIdle") is False:
            # The foreground invocation ended, but background work still owns this turn.
            print(None, file=sys.stderr)
            return None
        else:
            state = "idle"
    else:
        print(None, file=sys.stderr)
        return None
    result = parse_status({"conversation_id": payload.get("conversationId"), "cwd": payload.get("cwd"),
                           "agent_state": state})
    print(result, file=sys.stderr)
    return result


def launch_status_path(root, token):
    """Locate the native status sample for one tracker launch.

    Parameters: root - tracker state directory; token - exact tracker launch token.
    Returns: the launch-specific sample path alongside the native journals.
    """
    print(f"root={root} token=<redacted>", file=sys.stderr)
    path = root / "antigravity" / f"{sha256(token.encode()).hexdigest()}.launch"
    print(path, file=sys.stderr)
    return path


@lru_cache(maxsize=128)
def finished_turn(path, token, modified_ns):
    """Recover the last native turn boundary for an idle launch, including older journals.

    Parameters: path - conversation journal, token - exact launch identity,
        modified_ns - journal revision for cache invalidation.
    Returns: ISO start and finish times, or an empty mapping without a confirmed end.
    """
    print(f"path={path} token=<redacted> modified_ns={modified_ns}", file=sys.stderr)
    result = {}
    previous = {}
    with path.open("rb") as stream:
        for line in stream:
            try:
                row = json.loads(line)
            except ValueError:
                previous = {}
                continue
            if not isinstance(row, dict) or row.get("launch") != token:
                previous = {}
                continue
            if row.get("turn"):
                result = {}
            elif previous.get("turn") and row.get("state") in {"idle", "error"}:
                start = previous.get("started_at") or previous["at"]
                result = {
                    "started_at": datetime.fromtimestamp(start, timezone.utc).isoformat(),
                    "completed_at": datetime.fromtimestamp(row["at"], timezone.utc).isoformat(),
                }
            previous = row
    print(result, file=sys.stderr)
    return result


def read_launch_status(root, token, *, include_finish=False):
    """Read the latest native sample for a specific running instance.

    Parameters: root - tracker state directory, token - exact tracker launch token,
        include_finish - recover the last completed turn for an idle taskbar tile.
    Returns: a status object, or an empty dict when no valid sample is available.
    """
    print(f"root={root} token=<redacted> include_finish={include_finish}", file=sys.stderr)
    result = {}
    if token:
        try:
            row = json.loads(launch_status_path(root, token).read_text())
            if isinstance(row, dict) and isinstance(row.get("state"), str):
                result = row
                if include_finish and row["state"] in {"idle", "error"}:
                    journal = root / "antigravity" / f"{UUID(str(row['conversation']))}.jsonl"
                    result.update(finished_turn(journal, token, journal.stat().st_mtime_ns))
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            pass
    print(result, file=sys.stderr)
    return result


def submitted_prompts(conversation, after, through, offset=0):
    """Read explicit Antigravity submissions for a single conversation and time window.

    Parameters: conversation - canonical native UUID; after - exclusive start epoch;
        through - inclusive sample epoch; offset - bytes consumed in earlier samples.
    Returns: iterator of submitted texts and their end offsets in native history order.
    """
    print(f"conversation={conversation} after={after} through={through} offset={offset}", file=sys.stderr)
    history = Path.home() / ".gemini/antigravity-cli/history.jsonl"
    try:
        with history.open("rb") as stream:
            if offset <= os.fstat(stream.fileno()).st_size:
                stream.seek(offset)
            for line in stream:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(record, dict) or record.get("conversationId") != conversation:
                    continue
                timestamp = record.get("timestamp")
                text = record.get("display")
                if (type(timestamp) is int and after * 1000 < timestamp <= through * 1000
                        and isinstance(text, str) and text.strip() and "\0" not in text):
                    yield text, stream.tell()
    except OSError:
        pass
    print(None, file=sys.stderr)


def publish_status(root, conversation, row, token, tracker, *, hook=False, hooks_enabled=False):
    """Record changed samples and forward turn transitions for this ACC launch.

    Parameters: root - tracker state directory; conversation - native UUID; row - parsed sample;
        token - launch identity; tracker - executable; hook - lifecycle event flag;
        hooks_enabled - whether hooks own lifecycle transitions.
    Returns: None after processing the sample.
    """
    print(f"root={root}, conversation={conversation}, row=<redacted>, token=<redacted>, tracker={tracker}, hook={hook}, hooks_enabled={hooks_enabled}", file=sys.stderr)
    _result = _publish_status_impl(root, conversation, row, token, tracker, hook=hook, hooks_enabled=hooks_enabled)
    print(_result, file=sys.stderr)
    return _result


def is_antigravity_continuation(kind, turn_id):
    """Recognize automatic turn IDs created by this bridge.

    Parameters: kind - owning provider; turn_id - native hook identifier.
    Returns: whether the turn continues the previous task clock.
    """
    print(f"kind={kind} turn_id={turn_id}", file=sys.stderr)
    result = kind == "antigravity" and turn_id.startswith(CONTINUATION_PREFIX)
    print(result, file=sys.stderr)
    return result


def _invocation_start(previous, at, submitted):
    """Resume the same unfinished task across automatic native invocations.

    Parameters: previous - preceding same-launch sample; at - new invocation epoch;
        submitted - whether the user submitted new input.
    Returns: unique hook identity and the task clock origin.
    """
    print(f"previous=<redacted> at={at} submitted={submitted}", file=sys.stderr)
    turn = uuid4().hex
    start = at
    plan = Path(os.environ.get("ACC_WORKFLOW_FILE", ""))
    prior = previous.get("idle_run_start")
    if not submitted and prior and plan.is_absolute():
        from contextlib import redirect_stdout
        from io import StringIO
        from agent_workflow_status import read_workflow_progress, read_workflow_request

        # The hook's stdout is a JSON protocol. Only the exact prior turn
        # can lend its clock to the next invocation in this conversation.
        with redirect_stdout(StringIO()):
            request = read_workflow_request(plan)
            progress = read_workflow_progress(plan)
        if (request.get("turn_id") == previous.get("idle_turn")
                and any(status == "in_progress" for _, status in progress.tasks)):
            turn = CONTINUATION_PREFIX + turn
            start = prior
    result = turn, start
    print(result, file=sys.stderr)
    return result


def _publish_status_impl(root, conversation, row, token, tracker, *, hook=False, hooks_enabled=False):
    """Record changed samples and forward turn transitions for this ACC launch.

    Parameters: root - tracker state root; conversation - native UUID; row - parsed sample;
        token - ACC launch token; tracker - tracker executable; hook - native lifecycle event;
        hooks_enabled - whether hooks own lifecycle transitions.
    Returns: None after processing the sample.
    """
    print(f"root={root} conversation={conversation} row=<redacted> token=<redacted> tracker={tracker} hook={hook} hooks_enabled={hooks_enabled}", file=sys.stderr)
    directory = root / "antigravity"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / f"{conversation}.jsonl"
    row["launch"] = token
    with os.fdopen(os.open(path, os.O_CREAT | os.O_RDWR | os.O_APPEND, 0o600), "a+b") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(max(0, size - 8192))
        tail = stream.readlines()
        previous = json.loads(tail[-1]) if tail else {}
        same_launch = previous.get("launch") == token
        if row["total"] is None:
            row["total"] = previous.get("total")
        if hooks_enabled and not hook:
            old_state = previous.get("state") if same_launch else None
            if row["state"] == "reviewing" and previous.get("turn") and same_launch:
                pass
            elif old_state == "reviewing" and row["state"] in ACTIVE:
                pass
            else:
                row["state"] = old_state
        turn = previous.get("turn", "") if same_launch else ""
        owns_turn = hook or not hooks_enabled
        starting = owns_turn and row["state"] in OPEN and not turn
        stopping = owns_turn and row["state"] in {"idle", "error"} and bool(turn)
        # PreInvocation also fires for automatic continuations. During a turn,
        # even unchanged status samples can carry new submissions in history.
        since = previous.get("at") if turn else previous.get("idle_since", previous.get("at"))
        if not previous:
            # A new conversation in this window has no journal of its own yet.
            ended = read_launch_status(root, token, include_finish=True).get("completed_at")
            if ended:
                since = datetime.fromisoformat(ended).timestamp()
        prompts = []
        if since is not None and (starting or turn):
            offset = previous.get("history_offset", 0)
            for text, offset in submitted_prompts(conversation, since, row["at"], offset):
                prompts.append(text)
            row["history_offset"] = offset
        if (not prompts and same_launch
                and all(previous.get(key) == row[key] for key in ("state", "total", "cwd"))):
            print(None, file=sys.stderr)
            return
        start = previous.get("started_at") if same_launch else None
        if starting:
            turn, start = _invocation_start(previous if same_launch else {}, row["at"], bool(prompts))
        # The tracker treats additional starts with the same ID as steering.
        # Bound each CLI argument even for large pasted submissions.
        events = [["turn-start", "--prompt=" + text[:16000]] for text in prompts]
        if starting and not prompts:
            events.append(["turn-start"])
        if stopping:
            events.append(["turn-complete", "--status", str(int(row["state"] == "error"))])
        row["turn"] = "" if stopping else turn
        row["started_at"] = (start or row["at"]) if row["turn"] else None
        if not row["turn"]:
            if same_launch and row["state"] == "idle":
                row["idle_run_start"] = start or previous.get("idle_run_start")
                row["idle_turn"] = turn or previous.get("idle_turn")
            # Status refreshes between submission and PreInvocation must not
            # advance the boundary past the user's history entry.
            row["idle_since"] = row["at"] if stopping or since is None else since
        stream.write((json.dumps(row, separators=(",", ":")) + "\n").encode())
        stream.flush()
        _write_launch_status(launch_status_path(root, token), conversation, row)
        if events:
            _dispatch_events(stream, path.with_suffix(".dispatch"), events, tracker, token, turn)
    print(None, file=sys.stderr)


def _write_launch_status(sample_path, conversation, row):
    """Atomically expose the timer sample after its journal entry is readable.

    Parameters: sample_path - launch file; conversation - native UUID; row - sanitized sample.
    Returns: None.
    """
    print(f"sample_path={sample_path} conversation={conversation} row=<redacted>", file=sys.stderr)
    with tempfile.NamedTemporaryFile(mode="w", dir=sample_path.parent, delete=False) as output:
        staged = Path(output.name)
        try:
            started = (
                datetime.fromtimestamp(row["started_at"], timezone.utc).isoformat()
                if row["started_at"] is not None else ""
            )
            json.dump({"conversation": conversation, "state": row["state"], "started_at": started}, output)
            output.close()
            staged.replace(sample_path)
        finally:
            staged.unlink(missing_ok=True)
    print(None, file=sys.stderr)


def _await_predecessor(previous):
    """Keep ordered delivery alive if the CLI needs its hook response first.

    Parameters: previous - preceding tracker batch's lock file.
    Returns: True for the worker delivering events, False for a parent replying to the CLI.
    """
    print(f"previous={previous}", file=sys.stderr)
    try:
        fcntl.flock(previous, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        if __name__ == "__main__":
            if os.fork():
                print(False, file=sys.stderr)
                return False
            os.setsid()
            with open(os.devnull, "r+b") as sink:
                for fd in (0, 1, 2):
                    os.dup2(sink.fileno(), fd)
        fcntl.flock(previous, fcntl.LOCK_EX)
    print(True, file=sys.stderr)
    return True


def _dispatch_events(stream, path, events, tracker, token, turn):
    """Serialize tracker deliveries without lending the tracker the journal lock.

    Parameters: stream - locked journal; path - delivery lock path; events - ordered tracker arguments;
        tracker - tracker executable; token - launch identity; turn - native turn identity.
    Returns: None after forwarding or handing off delivery.
    """
    print(f"stream={stream} path={path} events=<redacted> tracker={tracker} token=<redacted> turn={turn}", file=sys.stderr)
    # Each batch waits on its predecessor's inode. Reserve our place while
    # still holding the journal, then let later hooks publish immediately.
    with path.open("a") as previous, tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as current:
        fcntl.flock(current, fcntl.LOCK_EX)
        os.replace(current.name, path)
        fcntl.flock(stream, fcntl.LOCK_UN)
        if not _await_predecessor(previous):
            print(None, file=sys.stderr)
            return
        for event in events:
            process = subprocess.Popen(
                [str(tracker), *event, "--token", token, "--turn-id", turn],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True, pass_fds=(current.fileno(),),
            )
            try:
                process.wait(timeout=3 if event is events[-1] else None)
            except subprocess.TimeoutExpired:
                # The child retains this batch's delivery lock until it exits.
                pass
    print(None, file=sys.stderr)



def bind_launch_conversation(root, session_id, conversation, token):
    """Bind the first native conversation reported by an ACC-wrapped launch.

    Parameters: root - tracker state directory; session_id - exact ACC bookmark ID;
        conversation - parsed native UUID; token - exact launch token.
    Returns: None after recording the identity if the bookmark is eligible.
    """
    print(f"root={root} session_id={session_id} conversation={conversation} token=<redacted>", file=sys.stderr)
    if session_id:
        previous = read_launch_status(root, token)
        if previous.get("conversation") != conversation:
            from tracker_sessions import get_session, update_runtime_session_id

            entry = get_session(session_id, root=root)
            if entry and entry.get("kind") == "antigravity" and not entry.get("runtime_session_id"):
                update_runtime_session_id(session_id, conversation, root=root, require_unclaimed=True)
    print(None, file=sys.stderr)


def main(arguments):
    """Read one status payload from Antigravity's session-local status command.

    Parameters: arguments - status, hook, or configuration flags.
    Returns: process status.
    """
    print(f"arguments={arguments}", file=sys.stderr)
    home = Path.home()
    if arguments == ["--configure-hooks"]:
        configure_hooks(home / ".gemini/config/hooks.json")
        print(0, file=sys.stderr)
        return 0
    hook = arguments == ["--hook"]
    hook_token = os.environ.get("ACC_ANTIGRAVITY_RUN_ID")
    token = hook_token if hook else hook_token or os.environ.get("ACC_RUN_ID")
    try:
        if token:
            payload = json.load(sys.stdin)
            parsed = parse_hook(payload) if hook else parse_status(payload)
            if parsed:
                state = Path(os.environ.get("ACC_TRACKER_STATE_DIR", home / ".local/state/codex-agent-tracker"))
                bind_launch_conversation(state, os.environ.get("ACC_ANTIGRAVITY_SESSION_ID"), parsed[0], token)
                publish_status(state, *parsed, token, home / ".local/bin/codex-agent-tracker",
                               hook=hook, hooks_enabled=bool(hook_token))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(type(error).__name__, file=sys.stderr)
    if hook:
        print("{}")
    print(0, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
