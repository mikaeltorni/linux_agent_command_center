// Agent Command Center provider lifecycle integration for OpenCode v1 and v2.
import { spawn } from "node:child_process"
import { once } from "node:events"
import { homedir } from "node:os"
import { join } from "node:path"

const ATTENTION_EVENTS = new Set(["form.created", "question.asked", "permission.asked", "permission.v2.asked"])
const ANSWERED_EVENTS = new Set([
  "form.replied", "form.cancelled", "question.replied", "question.rejected",
  "permission.replied", "permission.v2.replied",
])
// Subscribe only to low-frequency lifecycle events so streaming token deltas cannot overflow v2's volatile bus.
const V2_EVENT_TYPES = [
  "session.created", "session.deleted", "session.inbox.enqueued", "session.inbox.delivered",
  "session.inbox.cancelled", "session.execution.started", "session.execution.succeeded",
  "session.execution.failed", "session.execution.interrupted", "form.created", "form.replied",
  "form.cancelled", "permission.asked", "permission.replied", "message.updated", "session.status", "session.idle",
]
const MAX_CACHED_SESSIONS = 200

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
  if (code !== 0) throw Object.assign(new Error("Tracker command failed"), { code: signal ?? code })
  console.error("ACC OpenCode tracker complete result=undefined")
}

/**
 * Build tracker clarify command arguments from the OpenCode process environment.
 * Parameters: none.
 * Returns: CLI argument list for codex-agent-tracker clarify.
 */
function clarifyArgs() {
  console.error("ACC OpenCode clarifyArgs parameters=none")
  const args = [
    "clarify", "--voice", process.env.CLAUDE_CLARIFY_VOICE?.trim() || "af_jessica",
    "--codex-home", process.env.CODEX_HOME || join(homedir(), ".config/opencode"),
    "--project-name", process.env.ACC_AGENT_PROJECT_NAME || "", "--project-path", process.env.ACC_PROJECT_PATH || process.cwd(),
  ]
  console.error("ACC OpenCode clarifyArgs count=%s", args.length)
  return args
}

/**
 * Normalize an OpenCode v1 or v2 event into lifecycle fields.
 * Parameters: event - raw event from v1 hooks or v2 event.subscribe.
 * Returns: normalized event context object, or null when event has no type.
 */
function parseEvent(event) {
  console.error("ACC OpenCode parseEvent type=%s", event?.type)
  if (!event || !event.type) {
    console.error("ACC OpenCode parseEvent result=null")
    return null
  }
  const type = event.type
  const payload = event.properties ?? event.data ?? {}
  const message = type === "message.updated" ? (payload.info ?? payload.message) : undefined
  const session = message?.sessionID ?? payload.form?.sessionID ?? payload.sessionID ?? payload.session?.id ?? event.sessionID
  const inlineChild = Boolean(payload.parentID || payload.session?.parentID)
  const fallbackTurn = String(payload.executionID ?? payload.turnID ?? payload.messageID ?? event.id ?? `exec-${session}-${Date.now()}`)
  const attentionRequest = type === "form.created" ? payload.form?.id : payload.id
  const answeredRequest = (type === "form.replied" || type === "form.cancelled") ? payload.id : (payload.requestID ?? payload.id)
  const parsed = { type, payload, message, session, inlineChild, fallbackTurn, attentionRequest, answeredRequest }
  console.error("ACC OpenCode parseEvent type=%s hasSession=%s", parsed.type, Boolean(parsed.session))
  return parsed
}

/**
 * Query session metadata using OpenCode v2 ctx.session.get or v1 client.session.get.
 * Parameters: sessionSource - optional v2 session API and v1 client; sessionID - session id.
 * Returns: session record with optional parentID, or undefined when unavailable.
 */
async function fetchSessionInfo(sessionSource, sessionID) {
  console.error("ACC OpenCode fetchSessionInfo sessionID=%s", sessionID)
  let raw
  if (typeof sessionSource?.session?.get === "function") {
    raw = await sessionSource.session.get({ sessionID }).catch(() => undefined)
  } else if (typeof sessionSource?.client?.session?.get === "function") {
    raw = await sessionSource.client.session.get({ path: { id: sessionID } }).catch(() => undefined)
  }
  const info = raw?.data ?? raw
  console.error("ACC OpenCode fetchSessionInfo hasParent=%s", Boolean(info?.parentID))
  return info
}

/**
 * Track whether OpenCode sessions are child/subagent sessions with bounded caching.
 * Parameters: sessionSource - optional v2 session API and v1 client for fallback lookup.
 * Returns: hierarchy helper with remember, forget, and isChild methods.
 */
function createSessionHierarchy(sessionSource) {
  console.error("ACC OpenCode createSessionHierarchy hasSource=%s", Boolean(sessionSource))
  const knownChild = new Map()

  /**
   * Cache a session's parent relationship while bounding cache growth.
   * Parameters: sessionID - provider session id; isSubagent - true when parentID is set.
   * Returns: None.
   */
  function remember(sessionID, isSubagent) {
    console.error("ACC OpenCode remember sessionID=%s isSubagent=%s", sessionID, isSubagent)
    if (sessionID) {
      knownChild.delete(sessionID)
      knownChild.set(sessionID, Boolean(isSubagent))
      while (knownChild.size > MAX_CACHED_SESSIONS) knownChild.delete(knownChild.keys().next().value)
    }
    console.error("ACC OpenCode remember result=undefined")
  }

  /**
   * Drop cached hierarchy state when a session is deleted.
   * Parameters: sessionID - deleted session id.
   * Returns: None.
   */
  function forget(sessionID) {
    console.error("ACC OpenCode forget sessionID=%s", sessionID)
    knownChild.delete(sessionID)
    console.error("ACC OpenCode forget result=undefined")
  }

  /**
   * Determine whether a session is a child/subagent session.
   * Parameters: sessionID - provider session id; inlineChild - true when event payload carries parentID.
   * Returns: true when the session has a parentID, false otherwise.
   */
  async function isChild(sessionID, inlineChild = false) {
    console.error("ACC OpenCode isChild sessionID=%s inlineChild=%s", sessionID, inlineChild)
    let result = Boolean(inlineChild)
    if (result && sessionID) remember(sessionID, true)
    else if (sessionID) {
      if (knownChild.has(sessionID)) {
        result = knownChild.get(sessionID)
      } else {
        const info = await fetchSessionInfo(sessionSource, sessionID)
        result = Boolean(info?.parentID)
        if (info) remember(sessionID, result)
      }
    }
    console.error("ACC OpenCode isChild result=%s", result)
    return result
  }

  const helper = { remember, forget, isChild }
  console.error("ACC OpenCode createSessionHierarchy ready")
  return helper
}

/**
 * Forward attention and answered events for an active foreground turn.
 * Parameters: turn - active turn state; parsed - normalized event; actions - tracker dispatchers.
 * Returns: None.
 */
function handleAttention(turn, parsed, actions) {
  console.error("ACC OpenCode handleAttention type=%s hasTurn=%s", parsed.type, Boolean(turn))
  if (turn) {
    const request = parsed.attentionRequest
    if (ATTENTION_EVENTS.has(parsed.type) && request && !turn.announced.has(request)) {
      turn.announced.add(request)
      void actions.dispatch("turn-input", turn.id, ["waiting", `--request-id=${request}`])
      // Clarification playback runs independently of the ordered lifecycle queue.
      void actions.clarify()
    }
    const answered = parsed.answeredRequest
    if (ANSWERED_EVENTS.has(parsed.type) && answered && turn.announced.has(answered)) {
      void actions.dispatch("turn-input", turn.id, ["answered", `--request-id=${answered}`])
    }
  }
  console.error("ACC OpenCode handleAttention result=undefined")
}

/**
 * Remove one inbox item from per-session user queue and ignored-item tracking.
 * Parameters: state - mutable lifecycle maps; session - session id; inboxID - inbox entry id.
 * Returns: popped queued prompt object, or undefined when not queued.
 */
function consumeQueuedInbox(state, session, inboxID) {
  console.error("ACC OpenCode consumeQueuedInbox session=%s inboxID=%s", session, inboxID)
  const queued = state.queuedPrompts.get(inboxID)
  state.queuedPrompts.delete(inboxID)
  const queue = state.sessionQueue.get(session)
  if (queue) {
    const idx = queue.indexOf(inboxID)
    if (idx !== -1) queue.splice(idx, 1)
    if (!queue.length) state.sessionQueue.delete(session)
  }
  const ignored = state.ignoredBySession.get(session)
  if (ignored) {
    ignored.delete(inboxID)
    if (!ignored.size) state.ignoredBySession.delete(session)
  }
  console.error("ACC OpenCode consumeQueuedInbox hasQueued=%s", Boolean(queued))
  return queued
}

/**
 * Handle OpenCode v2 inbox events (enqueued, delivered, cancelled).
 * Parameters: parsed - normalized event; state - lifecycle maps; hierarchy - child-session detector;
 *   actions - startTurn and steerTurn callbacks.
 * Returns: true when the event type was handled as an inbox event.
 */
async function handleInboxEvent(parsed, state, hierarchy, actions) {
  console.error("ACC OpenCode handleInboxEvent type=%s", parsed.type)
  const { type, payload, session, inlineChild } = parsed
  if (!session || (type !== "session.inbox.enqueued" && type !== "session.inbox.delivered" && type !== "session.inbox.cancelled")) {
    console.error("ACC OpenCode handleInboxEvent handled=false")
    return false
  }
  const inboxID = payload.inboxID
  if (inboxID && type === "session.inbox.cancelled") {
    consumeQueuedInbox(state, session, inboxID)
  } else if (inboxID && type === "session.inbox.enqueued") {
    const item = payload.item
    if (!item || item.type !== "user") {
      const ignored = state.ignoredBySession.get(session) ?? new Set()
      ignored.add(inboxID)
      state.ignoredBySession.set(session, ignored)
    } else if (!(await hierarchy.isChild(session, inlineChild))) {
      const prompt = typeof item.payload?.text === "string" ? item.payload.text : ""
      if (!state.active.has(session)) await actions.startTurn(session, inboxID, prompt)
      else {
        state.queuedPrompts.set(inboxID, { sessionID: session, prompt })
        const queue = state.sessionQueue.get(session) ?? []
        queue.push(inboxID)
        state.sessionQueue.set(session, queue)
      }
    }
  } else if (inboxID) {
    const wasIgnored = state.ignoredBySession.get(session)?.has(inboxID) ?? false
    const queued = consumeQueuedInbox(state, session, inboxID)
    if (!wasIgnored && !(await hierarchy.isChild(session, inlineChild))) {
      const current = state.active.get(session)
      if (!current) await actions.startTurn(session, inboxID, queued?.prompt ?? "")
      else if (current.id !== inboxID && queued?.prompt) await actions.steerTurn(session, current.id, queued.prompt)
    }
  }
  console.error("ACC OpenCode handleInboxEvent handled=true")
  return true
}

/**
 * Handle OpenCode v2 execution start and terminal completion events.
 * Parameters: parsed - normalized event; state - lifecycle maps; hierarchy - child-session detector;
 *   actions - startTurn and completeTurn callbacks.
 * Returns: true when the event type was handled as an execution event.
 */
async function handleExecutionEvent(parsed, state, hierarchy, actions) {
  console.error("ACC OpenCode handleExecutionEvent type=%s", parsed.type)
  const { type, payload, session, inlineChild, fallbackTurn } = parsed
  let handled = Boolean(session)
  if (session && type === "session.execution.started") {
    if (!(await hierarchy.isChild(session, inlineChild)) && !state.active.has(session)) {
      const nextInbox = state.sessionQueue.get(session)?.[0] ?? ""
      if (nextInbox) {
        const queued = consumeQueuedInbox(state, session, nextInbox)
        await actions.startTurn(session, nextInbox, queued?.prompt ?? "")
      } else if (!(state.ignoredBySession.get(session)?.size)) {
        await actions.startTurn(session, fallbackTurn, "")
      }
    }
  } else if (session && type === "session.execution.succeeded") {
    await actions.completeTurn(session, 0)
  } else if (session && type === "session.execution.failed") {
    await actions.completeTurn(session, 1)
  } else if (session && type === "session.execution.interrupted") {
    if (payload.reason === "shutdown") state.active.delete(session)
    else await actions.completeTurn(session, 1)
  } else {
    handled = false
  }
  console.error("ACC OpenCode handleExecutionEvent handled=%s", handled)
  return handled
}

/**
 * Handle OpenCode v1 message/status/idle events and shared attention events.
 * Parameters: parsed - normalized event; state - lifecycle maps; hierarchy - child-session detector;
 *   actions - tracker turn and clarify actions.
 * Returns: None.
 */
async function handleLegacyAndAttention(parsed, state, hierarchy, actions) {
  console.error("ACC OpenCode handleLegacyAndAttention type=%s", parsed.type)
  const { type, payload, message, session, inlineChild, fallbackTurn } = parsed
  if (message?.role === "user" && session && message.id && state.active.get(session)?.id !== message.id) {
    if (!(await hierarchy.isChild(session, inlineChild))) await actions.startTurn(session, message.id, "")
  } else if (session && type === "session.status" && payload.status?.type === "busy" && !state.active.has(session)) {
    if (!(await hierarchy.isChild(session, inlineChild))) await actions.startTurn(session, fallbackTurn, "")
  }
  const turn = state.active.get(session)
  handleAttention(turn, parsed, actions)
  if (turn && message?.role === "assistant" && message.parentID === turn.id && (message.error || message.time?.completed)) {
    turn.status = message.error ? 1 : 0
  }
  if (turn && (type === "session.idle" || (type === "session.status" && payload.status?.type === "idle"))) {
    await actions.completeTurn(session, turn.status)
  }
  console.error("ACC OpenCode handleLegacyAndAttention complete")
}

/**
 * Build ordered tracker command dispatchers for one active OpenCode run token.
 * Parameters: tracker - tracker executable path; token - ACC run token; state - mutable lifecycle maps.
 * Returns: action object with dispatch, startTurn, steerTurn, completeTurn, and clarify callbacks.
 */
function createTurnActions(tracker, token, state) {
  console.error("ACC OpenCode createTurnActions tracker=%s hasToken=%s", tracker, Boolean(token))
  let pending = Promise.resolve()

  /**
   * Submit a tracker event in order while keeping provider execution fail-open.
   * Parameters: action - tracker subcommand; turn - native message or execution id;
   *   extra - command options; session - optional native root association.
   * Returns: a promise that settles after tracker dispatch.
   */
  function dispatch(action, turn, extra = [], session = "") {
    console.error("ACC OpenCode action=%s turn=%s optionCount=%s session=%s", action, turn, extra.length, session)
    pending = pending.then(() => run(tracker, [action, "--token", token, "--turn-id", turn, ...extra],
      { timeout: 5000, env: { ...process.env, ACC_OPENCODE_RUNTIME_ID: session } }))
      .catch((error) => console.error("ACC OpenCode lifecycle dispatch failed: %s", error.code))
    console.error("ACC OpenCode dispatch queued")
    return pending
  }

  /**
   * Record and announce the start of a foreground turn.
   * Parameters: session - root session id; turnId - turn identifier; prompt - optional user text.
   * Returns: a promise that settles after tracker dispatch.
   */
  async function startTurn(session, turnId, prompt) {
    console.error("ACC OpenCode startTurn session=%s turnId=%s hasPrompt=%s", session, turnId, Boolean(prompt))
    state.active.set(session, { id: turnId, status: 0, announced: new Set() })
    await dispatch("turn-start", turnId, prompt ? [`--prompt=${prompt}`] : [], session)
    console.error("ACC OpenCode startTurn complete")
  }

  /**
   * Forward a steering follow-up prompt on an already active turn.
   * Parameters: session - root session id; turnId - active turn identifier; prompt - user text.
   * Returns: a promise that settles after tracker dispatch.
   */
  async function steerTurn(session, turnId, prompt) {
    console.error("ACC OpenCode steerTurn session=%s turnId=%s hasPrompt=%s", session, turnId, Boolean(prompt))
    await dispatch("turn-start", turnId, [`--prompt=${prompt}`], session)
    console.error("ACC OpenCode steerTurn complete")
  }

  /**
   * Finalize an active foreground turn and dispatch turn-complete once.
   * Parameters: session - root session id; status - zero on success, nonzero on failure/interrupt.
   * Returns: a promise that settles after tracker dispatch.
   */
  async function completeTurn(session, status) {
    console.error("ACC OpenCode completeTurn session=%s status=%s", session, status)
    const turn = state.active.get(session)
    if (turn) {
      state.active.delete(session)
      await dispatch("turn-complete", turn.id, ["--status", String(status)])
    }
    console.error("ACC OpenCode completeTurn complete")
  }

  /**
   * Trigger detached clarification speech for an active input request.
   * Parameters: none.
   * Returns: a promise that settles after clarify finishes or fails safely.
   */
  function clarify() {
    console.error("ACC OpenCode clarify parameters=none")
    const result = run(tracker, clarifyArgs(), { timeout: 30000 })
      .catch((error) => console.error("ACC OpenCode clarification failed: %s", error.code))
    console.error("ACC OpenCode clarify queued")
    return result
  }

  const actions = { dispatch, startTurn, steerTurn, completeTurn, clarify }
  console.error("ACC OpenCode createTurnActions ready")
  return actions
}

/**
 * Bind a submitted OpenCode v1 chat.message prompt to its top-level session.
 * Parameters: sessionSource - v1 client wrapper; state - lifecycle maps; actions - turn dispatchers;
 *   meta - sessionID and messageID; output - normalized prompt metadata.
 * Returns: None.
 */
async function handleV1Message(sessionSource, state, actions, { sessionID, messageID }, output) {
  console.error("ACC OpenCode message sessionID=%s messageID=%s hasOutput=%s", sessionID, messageID, Boolean(output))
  const turn = messageID ?? output?.message?.id
  const hasLookup = typeof sessionSource?.client?.session?.get === "function"
  const info = hasLookup ? await fetchSessionInfo(sessionSource, sessionID) : { id: sessionID }
  if (turn && info && !info.parentID && state.active.get(sessionID)?.id !== turn) {
    let prompt = ""
    for (const part of output?.parts ?? []) {
      if (part.type === "text" && !part.synthetic && !part.ignored) prompt += (prompt ? "\n" : "") + part.text
    }
    await actions.startTurn(sessionID, turn, prompt)
  }
  console.error("ACC OpenCode message complete")
}

/**
 * Build the shared tracker lifecycle handler for one tracked OpenCode process.
 * Parameters: sessionSource - optional v2 session API and v1 client used to identify child sessions.
 * Returns: object with handleMessage and handleEvent callbacks, or null when untracked/quiet.
 */
function createLifecycleRuntime(sessionSource) {
  console.error("ACC OpenCode lifecycle source=%s", typeof sessionSource)
  const token = process.env.ACC_RUN_ID ?? ""
  if (!token.startsWith("opencode-") ||
      /^(1|true|yes|y|on)$/i.test(process.env.ATTS_SUPPRESS_ANNOUNCEMENTS ?? "")) {
    console.error("ACC OpenCode lifecycle hooks=0")
    return null
  }
  const tracker = join(homedir(), ".local/bin/codex-agent-tracker")
  const state = { active: new Map(), queuedPrompts: new Map(), sessionQueue: new Map(), ignoredBySession: new Map() }
  const hierarchy = createSessionHierarchy(sessionSource)
  const actions = createTurnActions(tracker, token, state)

  /**
   * Route one OpenCode v1 or v2 event to the matching lifecycle handler.
   * Parameters: event - native OpenCode session event.
   * Returns: None.
   */
  async function handleEvent(event) {
    console.error("ACC OpenCode event type=%s", event?.type)
    const parsed = parseEvent(event)
    if (parsed) {
      const { type, payload, session } = parsed
      if (type === "session.created" && session) {
        hierarchy.remember(session, Boolean(payload.parentID ?? payload.info?.parentID))
      } else if (type === "session.deleted" && session) {
        state.active.delete(session)
        state.sessionQueue.delete(session)
        state.ignoredBySession.delete(session)
        hierarchy.forget(session)
      } else if (!(await handleInboxEvent(parsed, state, hierarchy, actions)) &&
                 !(await handleExecutionEvent(parsed, state, hierarchy, actions))) {
        await handleLegacyAndAttention(parsed, state, hierarchy, actions)
      }
    }
    console.error("ACC OpenCode event complete")
  }

  const runtime = { handleMessage: (meta, output) => handleV1Message(sessionSource, state, actions, meta, output), handleEvent }
  console.error("ACC OpenCode lifecycle ready")
  return runtime
}

/**
 * Route foreground OpenCode v1 turns for this ACC-launched process.
 * Parameters: ctx - OpenCode v1 plugin context with session client.
 * Returns: OpenCode v1 hooks, or an empty object for untracked or quiet launches.
 */
export async function AccOpenCodeLifecycle({ client } = {}) {
  console.error("ACC OpenCode v1 entrypoint client=%s", typeof client)
  const runtime = createLifecycleRuntime({ client })
  if (!runtime) {
    console.error("ACC OpenCode v1 hooks=0")
    return {}
  }
  const hooks = { "chat.message": runtime.handleMessage, event: async ({ event }) => runtime.handleEvent(event) }
  console.error("ACC OpenCode lifecycle hooks=%j", Object.keys(hooks))
  return hooks
}

/**
 * Register the ACC lifecycle event subscriber on OpenCode v2.
 * Parameters: ctx - OpenCode v2 plugin setup context with event.subscribe and session.get.
 * Returns: cleanup function that aborts the event subscription.
 */
async function setup(ctx) {
  console.error("ACC OpenCode v2 setup ctx=%s", typeof ctx)
  const runtime = createLifecycleRuntime({ session: ctx?.session, client: ctx?.client })
  if (!runtime || typeof ctx?.event?.subscribe !== "function") {
    console.error("ACC OpenCode v2 setup subscribed=false")
    return () => {}
  }
  const controller = new AbortController()
  ;(async () => {
    try {
      for await (const event of ctx.event.subscribe({ types: V2_EVENT_TYPES, signal: controller.signal })) {
        await runtime.handleEvent(event)
      }
    } catch (_) {
      // Subscription tears down when the plugin is disposed; must never throw.
    }
  })()
  console.error("ACC OpenCode v2 setup subscribed=true")
  return () => controller.abort()
}

export default { id: "acc-opencode-lifecycle", server: AccOpenCodeLifecycle, setup }
