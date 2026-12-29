// Agent Command Center provider lifecycle integration for OpenCode v1 and v2.
import { spawn } from "node:child_process"
import { once } from "node:events"
import { homedir } from "node:os"
import { join } from "node:path"

/**
 * Wait for tracker status without buffering its potentially large diagnostics.
 * Parameters: tracker - installed command path; args - tracker arguments including private text;
 *   options - timeout and optional per-turn environment.
 * Returns: a promise that resolves on success or rejects with the failure code.
 */
async function run(tracker, args, options) {
  console.error("ACC OpenCode tracker=%s args=<redacted> options=timeout:%s env:<redacted>", tracker, options.timeout)
  const child = spawn(tracker, args, { ...options, stdio: "ignore" })
  const [code, signal] = await once(child, "close")
  if (code !== 0) {
    throw Object.assign(new Error("Tracker command failed"), { code: signal ?? code })
  }
  console.error("ACC OpenCode tracker complete result=undefined")
}

const attentionEvents = new Set(["question.asked", "permission.asked", "permission.v2.asked"])
const answeredEvents = new Set(["question.replied", "question.rejected", "permission.replied", "permission.v2.replied"])

/**
 * Build the shared tracker lifecycle handler for one tracked OpenCode process.
 * Parameters: client - optional OpenCode session client used to identify child sessions.
 * Returns: object with handleMessage and handleEvent callbacks, or null when untracked/quiet.
 */
function createLifecycleRuntime(client) {
  console.error("ACC OpenCode lifecycle client=%s", typeof client)
  const token = process.env.ACC_RUN_ID ?? ""
  if (!token.startsWith("opencode-") ||
      /^(1|true|yes|y|on)$/i.test(process.env.ATTS_SUPPRESS_ANNOUNCEMENTS ?? "")) {
    console.error("ACC OpenCode lifecycle hooks=0")
    return null
  }

  const tracker = join(homedir(), ".local/bin/codex-agent-tracker")
  const active = new Map()
  let pending = Promise.resolve()

  /**
   * Submit a tracker event in order while keeping provider execution fail-open.
   * Parameters: action - tracker subcommand; turn - native message id;
   *   extra - command options; session - optional native root association.
   * Returns: a promise that settles after tracker dispatch.
   */
  function dispatch(action, turn, extra = [], session = "") {
    console.error("ACC OpenCode action=%s turn=%s optionCount=%s session=%s", action, turn, extra.length, session)
    pending = pending.then(() => run(tracker, [action, "--token", token, "--turn-id", turn, ...extra],
      { timeout: 5000, env: { ...process.env, ACC_OPENCODE_RUNTIME_ID: session } })).catch((error) => console.error("ACC OpenCode lifecycle dispatch failed: %s", error.code))
    console.error("ACC OpenCode dispatch queued")
    return pending
  }

  /**
   * Bind a submitted prompt to its top-level OpenCode session.
   * Parameters: sessionID - provider session id; messageID - prompt id;
   *   output - normalized native prompt metadata.
   * Returns: None.
   */
  async function handleMessage({ sessionID, messageID }, output) {
    console.error("ACC OpenCode message sessionID=%s messageID=%s hasOutput=%s", sessionID, messageID, Boolean(output))
    const turn = messageID ?? output?.message?.id
    const result = client?.session?.get
      ? await client.session.get({ path: { id: sessionID } }).catch(() => undefined)
      : { data: { id: sessionID } }
    if (turn && result?.data && !result.data.parentID && active.get(sessionID)?.id !== turn) {
      let prompt = ""
      for (const part of output?.parts ?? []) {
        if (part.type === "text" && !part.synthetic && !part.ignored) {
          prompt += (prompt ? "\n" : "") + part.text
        }
      }
      active.set(sessionID, { id: turn, status: 0, announced: new Set() })
      // Keep prompt content out of the plugin's diagnostic output.
      await dispatch("turn-start", turn, prompt ? [`--prompt=${prompt}`] : [], sessionID)
    }
    console.error("ACC OpenCode message complete")
  }

  /**
   * Forward attention and terminal outcomes for the matching foreground turn.
   * Parameters: event - native OpenCode session event.
   * Returns: None.
   */
  async function handleEvent(event) {
    console.error("ACC OpenCode event type=%s", event?.type)
    if (!event || !event.type) return
    const payload = event.properties ?? event.data ?? {}
    const message = event.type === "message.updated" ? (payload.info ?? payload.message) : undefined
    const session = message?.sessionID ?? payload.sessionID ?? payload.session?.id ?? event.sessionID
    const isChild = Boolean(payload.parentID || payload.session?.parentID)
    if (message?.role === "user" && session && message.id && !isChild && active.get(session)?.id !== message.id) {
      active.set(session, { id: message.id, status: 0, announced: new Set() })
      await dispatch("turn-start", message.id, [], session)
    } else if (session && !isChild && !active.has(session) &&
        (event.type === "session.execution.started" ||
          (event.type === "session.status" && payload.status?.type === "busy"))) {
      const turnId = String(payload.executionID ?? payload.turnID ?? payload.messageID ?? event.id ?? `exec-${Date.now()}`)
      active.set(session, { id: turnId, status: 0, announced: new Set() })
      await dispatch("turn-start", turnId, [], session)
    }
    const turn = active.get(session)
    const request = payload.id
    if (turn && attentionEvents.has(event.type) && request && !turn.announced.has(request)) {
      turn.announced.add(request)
      void dispatch("turn-input", turn.id, ["waiting", `--request-id=${request}`])
      // Clarification playback runs independently of the ordered lifecycle queue.
      void run(tracker, ["clarify",
        "--voice", process.env.CLAUDE_CLARIFY_VOICE?.trim() || "af_jessica",
        "--codex-home", process.env.CODEX_HOME || join(homedir(), ".config/opencode"),
        "--project-name", process.env.ACC_AGENT_PROJECT_NAME || "",
        "--project-path", process.env.ACC_PROJECT_PATH || process.cwd(),
      ], { timeout: 30000 }).catch((error) => console.error("ACC OpenCode clarification failed: %s", error.code))
    }
    const answered = payload.requestID
    if (turn && answeredEvents.has(event.type) && turn.announced.has(answered)) {
      void dispatch("turn-input", turn.id, ["answered", `--request-id=${answered}`])
    }
    if (turn && message?.role === "assistant" && message.parentID === turn.id) {
      if (message.error || message.time?.completed) {
        turn.status = message.error ? 1 : 0
      }
    }
    if (turn && (event.type === "session.execution.failed" || event.type === "session.execution.interrupted")) {
      turn.status = 1
      active.delete(session)
      await dispatch("turn-complete", turn.id, ["--status", "1"])
    } else if (turn && event.type === "session.execution.succeeded") {
      turn.status = 0
      active.delete(session)
      await dispatch("turn-complete", turn.id, ["--status", "0"])
    } else if (turn && (event.type === "session.idle" ||
        (event.type === "session.status" && payload.status?.type === "idle"))) {
      active.delete(session)
      await dispatch("turn-complete", turn.id, ["--status", String(turn.status)])
    }
    console.error("ACC OpenCode event complete")
  }

  return { handleMessage, handleEvent }
}

/**
 * Route foreground OpenCode v1 turns for this ACC-launched process.
 * Parameters: ctx - OpenCode v1 plugin context with session client.
 * Returns: OpenCode v1 hooks, or an empty object for untracked or quiet launches.
 */
export async function AccOpenCodeLifecycle({ client } = {}) {
  console.error("ACC OpenCode v1 entrypoint client=%s", typeof client)
  const runtime = createLifecycleRuntime(client)
  if (!runtime) return {}
  const hooks = {
    "chat.message": runtime.handleMessage,
    event: async ({ event }) => runtime.handleEvent(event),
  }
  console.error("ACC OpenCode lifecycle hooks=%j", Object.keys(hooks))
  return hooks
}

/**
 * Register the ACC lifecycle event subscriber on OpenCode v2.
 * Parameters: ctx - OpenCode v2 plugin setup context with event.subscribe.
 * Returns: cleanup function that aborts the event subscription.
 */
async function setup(ctx) {
  console.error("ACC OpenCode v2 setup ctx=%s", typeof ctx)
  const runtime = createLifecycleRuntime(ctx?.client)
  if (!runtime || typeof ctx?.event?.subscribe !== "function") {
    return () => {}
  }
  const controller = new AbortController()
  ;(async () => {
    try {
      for await (const event of ctx.event.subscribe({ signal: controller.signal })) {
        await runtime.handleEvent(event)
      }
    } catch (_) {
      // Subscription tears down when the plugin is disposed; must never throw.
    }
  })()
  return () => controller.abort()
}

export default { id: "acc-opencode-lifecycle", server: AccOpenCodeLifecycle, setup }
