"""OpenCode hook coverage at the provider event boundary."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("first_status", [0, 7])
def test_opencode_turns_forward_once_with_the_process_run_token(tmp_path, first_status):
    """Check ordered OpenCode turns with verbose tracker diagnostics and quiet launches.

    Parameters: tmp_path - isolated commands and log; first_status - first tracker exit code.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} first_status={first_status}")
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for the OpenCode plugin contract")
    scripts = tmp_path / ".local/bin"
    scripts.mkdir(parents=True)
    tracker = scripts / "codex-agent-tracker"
    # The tracker can emit more than Node's default 1 MiB buffer before dispatch.
    tracker.write_text(
        '#!/bin/sh\n'
        'head -c 2097152 /dev/zero >&2 || exit 1\n'
        'status=0\n'
        f'test -e "$TTS_TEST_CALLS" || status={first_status}\n'
        'printf "%s\\n" "$*" >> "$TTS_TEST_CALLS"\n'
        'exit "$status"\n'
    )
    tracker.chmod(0o755)
    calls = tmp_path / "calls"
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
    result = subprocess.run([node, "--input-type=module", "-e", script, str(module)],
                            env={**os.environ, "HOME": str(tmp_path), "TTS_TEST_CALLS": str(calls)},
                            capture_output=True, text=True, timeout=15)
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


def test_opencode_v2_default_plugin_export_and_setup(tmp_path):
    """Verify acc-opencode-lifecycle.js exports OpenCode v2 {id, setup} object and processes events.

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
const def = mod.default
if (!def || typeof def !== 'object' || typeof def === 'function') {
  throw new Error('default export must be an object for OpenCode v2')
}
if (def.id !== 'acc-opencode-lifecycle' || typeof def.setup !== 'function') {
  throw new Error('default export must provide id and setup()')
}
process.env.ACC_RUN_ID = 'opencode-v2-1'
const events = [
  { type: 'message.updated', properties: { info: { id: 'msg-u1', role: 'user', sessionID: 'ses-1' } } },
  { type: 'session.status', properties: { sessionID: 'ses-1', status: { type: 'idle' } } },
]
const ctx = {
  event: {
    async *subscribe() {
      for (const item of events) yield item
    },
  },
}
const dispose = await def.setup(ctx)
if (typeof dispose !== 'function') throw new Error('setup() must return a cleanup function')
await new Promise((resolve) => setTimeout(resolve, 150))
dispose()
"""
    result = subprocess.run([node, "--input-type=module", "-e", script, str(module)],
                            env={**os.environ, "HOME": str(tmp_path), "TTS_TEST_CALLS": str(calls)},
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert calls.read_text().splitlines() == [
        "turn-start --token opencode-v2-1 --turn-id msg-u1",
        "turn-complete --token opencode-v2-1 --turn-id msg-u1 --status 0",
    ]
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
