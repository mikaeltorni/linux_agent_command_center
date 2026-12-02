// Agent Command Center provider lifecycle integration for OpenCode v1.
import { execFile } from "node:child_process"
import { homedir } from "node:os"
import { join } from "node:path"
import { promisify } from "node:util"

const run = promisify(execFile)
const attentionEvents = new Set(["question.asked", "permission.asked", "permission.v2.asked"])
const answeredEvents = new Set(["question.replied", "question.rejected", "permission.replied", "permission.v2.replied"])

/**
 * Route foreground OpenCode turns for this ACC-launched process.
 * Parameters: client - OpenCode session client used to identify child sessions.
 * Returns: OpenCode hooks, or an empty object for untracked or quiet launches.
 */
export async function AccOpenCodeLifecycle({ client }) {
  console.error("ACC OpenCode lifecycle client=%s", typeof client)
  const token = process.env.CODEX_AGENT_RUN_ID ?? ""
  if (!token.startsWith("opencode-") ||
      /^(1|true|yes|y|on)$/i.test(process.env.ATTS_SUPPRESS_ANNOUNCEMENTS ?? "")) {
    console.error("ACC OpenCode lifecycle hooks=0")
    return {}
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

  const hooks = {
    /**
     * Bind a submitted prompt to its top-level OpenCode session.
     * Parameters: sessionID - provider session id; messageID - prompt id;
     *   output - normalized native prompt metadata.
     * Returns: None.
     */
    async "chat.message"({ sessionID, messageID }, output) {
      console.error("ACC OpenCode message sessionID=%s messageID=%s hasOutput=%s", sessionID, messageID, Boolean(output))
      const turn = messageID ?? output?.message?.id
      const result = await client.session.get({ path: { id: sessionID } }).catch(() => undefined)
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
    },

    /**
     * Forward attention and terminal outcomes for the matching foreground turn.
     * Parameters: event - native OpenCode session event.
     * Returns: None.
     */
    async event({ event }) {
      console.error("ACC OpenCode event type=%s", event.type)
      const message = event.type === "message.updated" ? event.properties?.info : undefined
      const session = message?.sessionID ?? event.properties?.sessionID
      const turn = active.get(session)
      const request = event.properties?.id
      if (turn && attentionEvents.has(event.type) && request && !turn.announced.has(request)) {
        turn.announced.add(request)
        void dispatch("turn-input", turn.id, ["waiting", `--request-id=${request}`])
        // Clarification playback runs independently of the ordered lifecycle queue.
        void run(tracker, ["clarify",
          "--voice", process.env.CLAUDE_CLARIFY_VOICE?.trim() || "af_jessica",
          "--codex-home", process.env.CODEX_HOME || join(homedir(), ".config/opencode"),
          "--project-name", process.env.CODEX_AGENT_PROJECT_NAME || "",
          "--project-path", process.env.CODEX_AGENT_PROJECT_PATH || process.cwd(),
        ], { timeout: 30000 }).catch((error) => console.error("ACC OpenCode clarification failed: %s", error.code))
      }
      const answered = event.properties?.requestID
      if (turn && answeredEvents.has(event.type) && turn.announced.has(answered)) {
        void dispatch("turn-input", turn.id, ["answered", `--request-id=${answered}`])
      }
      if (turn && message?.role === "assistant" && message.parentID === turn.id) {
        if (message.error || message.time?.completed) {
          turn.status = message.error ? 1 : 0
        }
      }
      if (turn && (event.type === "session.idle" ||
          (event.type === "session.status" && event.properties.status?.type === "idle"))) {
        active.delete(session)
        await dispatch("turn-complete", turn.id, ["--status", String(turn.status)])
      }
      console.error("ACC OpenCode event complete")
    },
  }
  console.error("ACC OpenCode lifecycle hooks=%j", Object.keys(hooks))
  return hooks
}
