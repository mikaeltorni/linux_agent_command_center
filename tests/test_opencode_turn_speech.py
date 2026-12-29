"""OpenCode hook coverage at the provider event boundary."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _user_inbox(session_id: str, inbox_id: str, text: str, delivery: str = "steer") -> dict:
    """Build an OpenCode v2 session.inbox.enqueued user prompt event.

    Parameters: session_id - session id; inbox_id - inbox id; text - user prompt; delivery - steer or queue.
    Returns: event dict matching OpenCode v2 Session.Inbox.User schema.
    """
    print(f"session_id={session_id} inbox_id={inbox_id} delivery={delivery}")
    event = {
        "type": "session.inbox.enqueued",
        "data": {
            "sessionID": session_id,
            "inboxID": inbox_id,
            "item": {"type": "user", "payload": {"text": text}, "delivery": delivery},
        },
    }
    print(f"type={event['type']}")
    return event


V2_LIFECYCLE_CASES = [
    (
        "interactive_succeeded",
        [
            {"type": "session.created", "data": {"sessionID": "ses-1"}},
            _user_inbox("ses-1", "msg-1", "Fix speech"),
            {"type": "session.execution.started", "id": "evt-1", "data": {"sessionID": "ses-1"}},
            {"type": "session.inbox.delivered", "data": {"sessionID": "ses-1", "inboxID": "msg-1"}},
            {"type": "session.text.delta", "data": {"sessionID": "ses-1", "delta": "hi"}},
            {"type": "session.execution.succeeded", "data": {"sessionID": "ses-1"}},
        ],
        {"ses-1": {"id": "ses-1"}},
        [
            "turn-start --token opencode-v2-1 --turn-id msg-1 --prompt=Fix speech",
            "turn-complete --token opencode-v2-1 --turn-id msg-1 --status 0",
        ],
        ["ses-1", ""],
    ),
    (
        "startup_prompt_fallback_without_enqueued",
        [
            {"type": "session.execution.started", "id": "evt-boot", "data": {"sessionID": "ses-boot"}},
            {"type": "session.inbox.delivered", "data": {"sessionID": "ses-boot", "inboxID": "msg-boot"}},
            {"type": "session.execution.succeeded", "data": {"sessionID": "ses-boot"}},
        ],
        {"ses-boot": {"id": "ses-boot"}},
        [
            "turn-start --token opencode-v2-1 --turn-id evt-boot",
            "turn-complete --token opencode-v2-1 --turn-id evt-boot --status 0",
        ],
        ["ses-boot", ""],
    ),
    (
        "queued_followup_and_cancelled_prompt",
        [
            _user_inbox("ses-q", "msg-1", "First"),
            {"type": "session.execution.started", "id": "evt-1", "data": {"sessionID": "ses-q"}},
            {"type": "session.inbox.delivered", "data": {"sessionID": "ses-q", "inboxID": "msg-1"}},
            _user_inbox("ses-q", "msg-cancelled", "Drop me", "queue"),
            {"type": "session.inbox.cancelled", "data": {"sessionID": "ses-q", "inboxID": "msg-cancelled"}},
            _user_inbox("ses-q", "msg-2", "Second", "queue"),
            {"type": "session.execution.succeeded", "data": {"sessionID": "ses-q"}},
            {"type": "session.execution.started", "id": "evt-2", "data": {"sessionID": "ses-q"}},
            {"type": "session.inbox.delivered", "data": {"sessionID": "ses-q", "inboxID": "msg-2"}},
            {"type": "session.execution.succeeded", "data": {"sessionID": "ses-q"}},
        ],
        {"ses-q": {"id": "ses-q"}},
        [
            "turn-start --token opencode-v2-1 --turn-id msg-1 --prompt=First",
            "turn-complete --token opencode-v2-1 --turn-id msg-1 --status 0",
            "turn-start --token opencode-v2-1 --turn-id msg-2 --prompt=Second",
            "turn-complete --token opencode-v2-1 --turn-id msg-2 --status 0",
        ],
        ["ses-q", "", "ses-q", ""],
    ),
    (
        "steering_followup_keeps_active_turn_id",
        [
            _user_inbox("ses-s", "msg-1", "Start"),
            {"type": "session.execution.started", "id": "evt-s1", "data": {"sessionID": "ses-s"}},
            {"type": "session.inbox.delivered", "data": {"sessionID": "ses-s", "inboxID": "msg-1"}},
            _user_inbox("ses-s", "msg-steer", "Also check docs"),
            {"type": "session.inbox.delivered", "data": {"sessionID": "ses-s", "inboxID": "msg-steer"}},
            {"type": "session.execution.succeeded", "data": {"sessionID": "ses-s"}},
        ],
        {"ses-s": {"id": "ses-s"}},
        [
            "turn-start --token opencode-v2-1 --turn-id msg-1 --prompt=Start",
            "turn-start --token opencode-v2-1 --turn-id msg-1 --prompt=Also check docs",
            "turn-complete --token opencode-v2-1 --turn-id msg-1 --status 0",
        ],
        ["ses-s", "ses-s", ""],
    ),
    (
        "failed_and_interrupted_outcomes",
        [
            _user_inbox("ses-err", "msg-fail", "Fail"),
            {"type": "session.execution.failed", "data": {"sessionID": "ses-err", "error": {"name": "Err"}}},
            _user_inbox("ses-err", "msg-int", "Stop"),
            {"type": "session.execution.interrupted", "data": {"sessionID": "ses-err", "reason": "user"}},
            _user_inbox("ses-err", "msg-shut", "Reload"),
            {"type": "session.execution.interrupted", "data": {"sessionID": "ses-err", "reason": "shutdown"}},
        ],
        {"ses-err": {"id": "ses-err"}},
        [
            "turn-start --token opencode-v2-1 --turn-id msg-fail --prompt=Fail",
            "turn-complete --token opencode-v2-1 --turn-id msg-fail --status 1",
            "turn-start --token opencode-v2-1 --turn-id msg-int --prompt=Stop",
            "turn-complete --token opencode-v2-1 --turn-id msg-int --status 1",
            "turn-start --token opencode-v2-1 --turn-id msg-shut --prompt=Reload",
        ],
        ["ses-err", "", "ses-err", "", "ses-err"],
    ),
    (
        "child_sessions_non_user_inbox_and_malformed_events_ignored",
        [
            None,
            {},
            {"type": "session.execution.started", "data": {}},
            {"type": "session.created", "data": {"sessionID": "ses-child-evt", "parentID": "ses-root"}},
            _user_inbox("ses-child-evt", "msg-sub-1", "Subagent 1"),
            {"type": "session.execution.started", "id": "evt-sub-1", "data": {"sessionID": "ses-child-evt"}},
            {"type": "session.execution.succeeded", "data": {"sessionID": "ses-child-evt"}},
            _user_inbox("ses-child-lookup", "msg-sub-2", "Subagent 2"),
            {"type": "session.execution.started", "id": "evt-sub-2", "data": {"sessionID": "ses-child-lookup"}},
            {"type": "session.execution.succeeded", "data": {"sessionID": "ses-child-lookup"}},
            {
                "type": "session.inbox.enqueued",
                "data": {"sessionID": "ses-root", "inboxID": "msg-comp", "item": {"type": "compaction", "payload": {}}},
            },
            {"type": "session.execution.started", "id": "evt-comp", "data": {"sessionID": "ses-root"}},
            {"type": "session.inbox.delivered", "data": {"sessionID": "ses-root", "inboxID": "msg-comp"}},
            {"type": "session.execution.succeeded", "data": {"sessionID": "ses-root"}},
        ],
        {"ses-root": {"id": "ses-root"}, "ses-child-lookup": {"id": "ses-child-lookup", "parentID": "ses-root"}},
        [],
        [],
    ),
    (
        "legacy_v1_events_remain_supported_in_setup",
        [
            {"type": "message.updated", "properties": {"info": {"id": "msg-u1", "role": "user", "sessionID": "ses-v1"}}},
            {"type": "session.status", "properties": {"sessionID": "ses-v1", "status": {"type": "idle"}}},
        ],
        None,
        [
            "turn-start --token opencode-v2-1 --turn-id msg-u1",
            "turn-complete --token opencode-v2-1 --turn-id msg-u1 --status 0",
        ],
        ["ses-v1", ""],
    ),
]


def _install_fake_tracker(tmp_path: Path, first_status: int = 0, verbose: bool = False) -> tuple[Path, Path]:
    """Create an isolated fake codex-agent-tracker executable and call log.

    Parameters: tmp_path - isolated HOME root; first_status - exit code for the first invocation;
        verbose - emit >1 MiB on stderr to cover non-buffering subprocess handling.
    Returns: tuple of the call log path and runtime-id log path.
    """
    print(f"tmp_path={tmp_path} first_status={first_status} verbose={verbose}")
    scripts = tmp_path / ".local/bin"
    scripts.mkdir(parents=True, exist_ok=True)
    tracker = scripts / "codex-agent-tracker"
    noise = "head -c 2097152 /dev/zero >&2 || exit 1\n" if verbose else ""
    tracker.write_text(
        "#!/bin/sh\n"
        f"{noise}"
        "status=0\n"
        f'test -e "$TTS_TEST_CALLS" || status={first_status}\n'
        'printf "%s\\n" "$*" >> "$TTS_TEST_CALLS"\n'
        'printf "%s\\n" "${ACC_OPENCODE_RUNTIME_ID:-}" >> "$TTS_TEST_RUNTIMES"\n'
        'exit "$status"\n'
    )
    tracker.chmod(0o755)
    result = (tmp_path / "calls", tmp_path / "runtimes")
    print(result)
    return result


def _run_v2_plugin(tmp_path: Path, payload: dict) -> tuple[subprocess.CompletedProcess, list[str], list[str]]:
    """Run acc-opencode-lifecycle.js through the OpenCode v2 setup(ctx) contract.

    Parameters: tmp_path - isolated HOME root; payload - serialized run token, events and session map.
    Returns: completed Node process, recorded tracker command lines, and recorded runtime IDs.
    """
    print(f"tmp_path={tmp_path} event_count={len(payload.get('events', []))}")
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the OpenCode plugin contract")
    calls, runtimes = _install_fake_tracker(tmp_path)
    plugin = ROOT / "scripts/acc-opencode-lifecycle.js"
    module = tmp_path / "plugin.mjs"
    shutil.copyfile(plugin, module)
    script = """
import { pathToFileURL } from 'node:url'
const mod = await import(pathToFileURL(process.argv[1]))
const def = mod.default
if (!def || typeof def !== 'object' || typeof def === 'function') throw new Error('default export must be an object')
if (def.id !== 'acc-opencode-lifecycle' || typeof def.setup !== 'function') throw new Error('missing id/setup()')
const cfg = JSON.parse(process.argv[2])
if (cfg.token) process.env.ACC_RUN_ID = cfg.token
else delete process.env.ACC_RUN_ID
if (cfg.suppress) process.env.ATTS_SUPPRESS_ANNOUNCEMENTS = '1'
if (cfg.projectName) process.env.ACC_AGENT_PROJECT_NAME = cfg.projectName
if (cfg.projectPath) process.env.ACC_PROJECT_PATH = cfg.projectPath
if (cfg.codexHome) process.env.CODEX_HOME = cfg.codexHome
if (cfg.clarifyVoice) process.env.CLAUDE_CLARIFY_VOICE = cfg.clarifyVoice
let subscribeOpts = null
let aborted = false
const ctx = {
  session: cfg.sessions ? {
    get: async ({ sessionID }) => {
      if (!(sessionID in cfg.sessions)) throw new Error('missing session')
      return cfg.sessions[sessionID]
    },
  } : undefined,
  event: {
    async *subscribe(opts) {
      subscribeOpts = opts ? { types: opts.types, hasSignal: Boolean(opts.signal) } : null
      opts?.signal?.addEventListener('abort', () => { aborted = true })
      for (const item of cfg.events) {
        if (item && item.type && subscribeOpts?.types && !subscribeOpts.types.includes(item.type)) continue
        yield item
      }
    },
  },
}
const dispose = await def.setup(ctx)
if (typeof dispose !== 'function') throw new Error('setup() must return a cleanup function')
await new Promise((resolve) => setTimeout(resolve, 250))
dispose()
process.stdout.write(JSON.stringify({ subscribeOpts, aborted }))
"""
    env = {**os.environ, "HOME": str(tmp_path), "TTS_TEST_CALLS": str(calls), "TTS_TEST_RUNTIMES": str(runtimes)}
    env.pop("ATTS_SUPPRESS_ANNOUNCEMENTS", None)
    completed = subprocess.run(
        [node, "--input-type=module", "-e", script, str(module), json.dumps(payload)],
        env=env, capture_output=True, text=True, timeout=15,
    )
    recorded = calls.read_text().splitlines() if calls.exists() else []
    runtime_ids = runtimes.read_text().splitlines() if runtimes.exists() else []
    result = (completed, recorded, runtime_ids)
    print(f"returncode={completed.returncode} call_count={len(recorded)}")
    return result


@pytest.mark.parametrize("first_status", [0, 7])
def test_opencode_turns_forward_once_with_the_process_run_token(tmp_path, first_status):
    """Check ordered OpenCode v1 turns with verbose tracker diagnostics and quiet launches.

    Parameters: tmp_path - isolated commands and log; first_status - first tracker exit code.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} first_status={first_status}")
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the OpenCode plugin contract")
    calls, runtimes = _install_fake_tracker(tmp_path, first_status=first_status, verbose=True)
    plugin = ROOT / "scripts/acc-opencode-lifecycle.js"
    assert plugin.is_file(), "OpenCode lifecycle plugin is missing"
    module = tmp_path / "plugin.mjs"
    shutil.copyfile(plugin, module)
    script = """
import { pathToFileURL } from 'node:url'
const { AccOpenCodeLifecycle } = await import(pathToFileURL(process.argv[1]))
const client = { session: { get: async ({ path }) =>
  ({ data: { id: path.id, parentID: path.id === 'child' ? 'root' : undefined } }) } }
const emit = (hooks, id, type, status) => hooks.event({
  event: { type, properties: { sessionID: id, status: { type: status } } }
})
for (const token of ['opencode-1', 'opencode-2']) {
  process.env.ACC_RUN_ID = token
  const hooks = await AccOpenCodeLifecycle({ client })
  await hooks['chat.message']({ sessionID: 'child', messageID: 'sub' })
  await emit(hooks, 'child', 'session.status', 'idle')
  await hooks['chat.message']({ sessionID: 'root', messageID: 'one' })
  await emit(hooks, 'root', 'session.status', 'busy')
  await emit(hooks, 'root', 'session.status', 'idle')
  await emit(hooks, 'root', 'session.idle')
  await hooks['chat.message']({ sessionID: 'root', messageID: 'two' })
  await emit(hooks, 'root', 'session.idle')
}
process.env.ATTS_SUPPRESS_ANNOUNCEMENTS = '1'
const quiet = await AccOpenCodeLifecycle({ client })
if (Object.keys(quiet).length) throw new Error('quiet runtime installed hooks')
"""
    env = {**os.environ, "HOME": str(tmp_path), "TTS_TEST_CALLS": str(calls), "TTS_TEST_RUNTIMES": str(runtimes)}
    env.pop("ATTS_SUPPRESS_ANNOUNCEMENTS", None)
    result = subprocess.run([node, "--input-type=module", "-e", script, str(module)],
                            env=env, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    failures = [line for line in result.stderr.splitlines() if "dispatch failed" in line]
    assert failures == ([f"ACC OpenCode lifecycle dispatch failed: {first_status}"] if first_status else [])
    assert calls.read_text().splitlines() == [
        f"{action} --token {token} --turn-id {message}" + (" --status 0" if action == "turn-complete" else "")
        for token in ("opencode-1", "opencode-2")
        for message in ("one", "two")
        for action in ("turn-start", "turn-complete")
    ]
    print(None)


@pytest.mark.parametrize(
    "case_name,events,sessions,expected_calls,expected_runtimes",
    V2_LIFECYCLE_CASES,
)
def test_opencode_v2_turn_lifecycle_and_outcomes(
    tmp_path, case_name, events, sessions, expected_calls, expected_runtimes,
):
    """Verify OpenCode v2 setup() handles native v2 turn events, child filtering and stream options.

    Parameters: tmp_path - isolated HOME; case_name - scenario label; events - ordered event stream;
        sessions - v2 ctx.session.get lookup table; expected_calls - tracker commands;
        expected_runtimes - ACC_OPENCODE_RUNTIME_ID per command.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} case_name={case_name} events={len(events)}")
    completed, recorded, runtime_ids = _run_v2_plugin(
        tmp_path, {"token": "opencode-v2-1", "events": events, "sessions": sessions},
    )
    assert completed.returncode == 0, f"{case_name}: {completed.stderr}"
    meta = json.loads(completed.stdout)
    assert meta["aborted"] is True, case_name
    assert meta["subscribeOpts"] is not None, case_name
    assert meta["subscribeOpts"]["hasSignal"] is True, case_name
    types = meta["subscribeOpts"]["types"]
    assert isinstance(types, list) and "session.execution.succeeded" in types, f"{case_name}: {types}"
    assert "session.text.delta" not in types, f"{case_name}: {types}"
    assert recorded == expected_calls, f"{case_name}: {recorded}"
    assert runtime_ids == expected_runtimes, f"{case_name}: {runtime_ids}"
    print(None)


@pytest.mark.parametrize(
    "case_name,token,suppress",
    [
        ("untracked_blank_token", "", False),
        ("non_opencode_token", "codex-1", False),
        ("suppressed_opencode_token", "opencode-quiet", True),
    ],
)
def test_opencode_v2_untracked_or_suppressed_skips_subscription(tmp_path, case_name, token, suppress):
    """Ensure OpenCode v2 setup() stays silent and skips subscribing when untracked or suppressed.

    Parameters: tmp_path - isolated HOME; case_name - scenario label; token - ACC_RUN_ID;
        suppress - whether ATTS_SUPPRESS_ANNOUNCEMENTS is set.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} case_name={case_name} token={token} suppress={suppress}")
    events = [
        {"type": "session.execution.started", "id": "evt-1", "data": {"sessionID": "ses-1"}},
        {"type": "session.execution.succeeded", "data": {"sessionID": "ses-1"}},
    ]
    completed, recorded, _ = _run_v2_plugin(
        tmp_path, {"token": token, "suppress": suppress, "events": events},
    )
    assert completed.returncode == 0, f"{case_name}: {completed.stderr}"
    meta = json.loads(completed.stdout)
    assert meta["subscribeOpts"] is None, case_name
    assert recorded == [], f"{case_name}: {recorded}"
    print(None)


def test_opencode_v2_attention_forms_and_permissions_trigger_clarify(tmp_path):
    """Verify OpenCode v2 form and permission events dispatch turn-input and clarify speech once.

    Parameters: tmp_path - isolated HOME and fake tracker command.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    events = [
        _user_inbox("ses-attn", "msg-attn", "Ask me"),
        {"type": "form.created", "data": {"form": {"id": "frm-1", "sessionID": "ses-attn", "title": "Choose"}}},
        {"type": "form.created", "data": {"form": {"id": "frm-1", "sessionID": "ses-attn", "title": "Choose"}}},
        {"type": "form.replied", "data": {"id": "frm-1", "sessionID": "ses-attn", "answer": {"a": "b"}}},
        {"type": "form.created", "data": {"form": {"id": "frm-2", "sessionID": "ses-attn", "title": "Confirm"}}},
        {"type": "form.cancelled", "data": {"id": "frm-2", "sessionID": "ses-attn"}},
        {"type": "permission.asked", "data": {"id": "per-1", "sessionID": "ses-attn", "action": "bash"}},
        {"type": "permission.replied", "data": {"sessionID": "ses-attn", "requestID": "per-1", "reply": "once"}},
        {"type": "session.execution.succeeded", "data": {"sessionID": "ses-attn"}},
    ]
    completed, recorded, _ = _run_v2_plugin(
        tmp_path,
        {
            "token": "opencode-v2-attn",
            "events": events,
            "sessions": {"ses-attn": {"id": "ses-attn"}},
            "projectName": "Demo",
            "projectPath": "/tmp/demo",
            "codexHome": "/tmp/opencode-home",
            "clarifyVoice": "af_jessica",
        },
    )
    assert completed.returncode == 0, completed.stderr
    lifecycle = [line for line in recorded if not line.startswith("clarify ")]
    clarifies = [line for line in recorded if line.startswith("clarify ")]
    assert lifecycle == [
        "turn-start --token opencode-v2-attn --turn-id msg-attn --prompt=Ask me",
        "turn-input --token opencode-v2-attn --turn-id msg-attn waiting --request-id=frm-1",
        "turn-input --token opencode-v2-attn --turn-id msg-attn answered --request-id=frm-1",
        "turn-input --token opencode-v2-attn --turn-id msg-attn waiting --request-id=frm-2",
        "turn-input --token opencode-v2-attn --turn-id msg-attn answered --request-id=frm-2",
        "turn-input --token opencode-v2-attn --turn-id msg-attn waiting --request-id=per-1",
        "turn-input --token opencode-v2-attn --turn-id msg-attn answered --request-id=per-1",
        "turn-complete --token opencode-v2-attn --turn-id msg-attn --status 0",
    ]
    expected_clarify = (
        "clarify --voice af_jessica --codex-home /tmp/opencode-home "
        "--project-name Demo --project-path /tmp/demo"
    )
    assert clarifies == [expected_clarify, expected_clarify, expected_clarify]
    print(None)


def test_opencode_v2_execution_events_dispatch_turn_lifecycle(tmp_path):
    """Verify OpenCode v2 execution and status events under event.data drive turn-start and turn-complete.

    Parameters: tmp_path - isolated tracker commands and call log.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the OpenCode plugin contract")
    scripts = tmp_path / ".local/bin"
    scripts.mkdir(parents=True)
    tracker = scripts / "codex-agent-tracker"
    tracker.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$TTS_TEST_CALLS"\n')
    tracker.chmod(0o755)
    calls = tmp_path / "calls"
    plugin = ROOT / "scripts/acc-opencode-lifecycle.js"
    module = tmp_path / "plugin.mjs"
    shutil.copyfile(plugin, module)
    script = """
import { pathToFileURL } from 'node:url'
const mod = await import(pathToFileURL(process.argv[1]))
process.env.ACC_RUN_ID = 'opencode-v2-exec'
const events = [
  { id: 'ev-1', type: 'session.execution.started', data: { sessionID: 'ses-child', parentID: 'ses-root' } },
  { id: 'ev-2', type: 'session.execution.started', data: { sessionID: 'ses-root', executionID: 'exec-1' } },
  { id: 'ev-3', type: 'session.execution.succeeded', data: { sessionID: 'ses-root', executionID: 'exec-1' } },
  { id: 'ev-4', type: 'session.status', data: { sessionID: 'ses-root', status: { type: 'idle' } } },
  { id: 'ev-5', type: 'session.status', data: { sessionID: 'ses-root', status: { type: 'busy' } } },
  { id: 'ev-6', type: 'session.execution.interrupted', data: { sessionID: 'ses-root' } },
]
const ctx = {
  event: {
    async *subscribe() {
      for (const item of events) yield item
    },
  },
}
const dispose = await mod.default.setup(ctx)
await new Promise((resolve) => setTimeout(resolve, 150))
dispose()
"""
    result = subprocess.run([node, "--input-type=module", "-e", script, str(module)],
                            env={**os.environ, "HOME": str(tmp_path), "TTS_TEST_CALLS": str(calls)},
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert calls.read_text().splitlines() == [
        "turn-start --token opencode-v2-exec --turn-id exec-1",
        "turn-complete --token opencode-v2-exec --turn-id exec-1 --status 0",
        "turn-start --token opencode-v2-exec --turn-id ev-5",
        "turn-complete --token opencode-v2-exec --turn-id ev-5 --status 1",
    ]
    print(None)
