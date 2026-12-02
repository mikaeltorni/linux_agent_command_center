// Agent Command Center provider lifecycle integration for OpenCode v1.
import { execFile } from "node:child_process"
import { homedir } from "node:os"
import { join } from "node:path"
import { promisify } from "node:util"

const run = promisify(execFile)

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
   * Parameters: action - tracker subcommand; turn - native message id; extra - command options.
   * Returns: a promise that settles after tracker dispatch.
   */
  function dispatch(action, turn, extra = []) {
    console.error("ACC OpenCode action=%s turn=%s optionCount=%s", action, turn, extra.length)
    pending = pending.then(() => run(tracker, [action, "--token", token, "--turn-id", turn, ...extra],
      { timeout: 5000 })).catch((error) => console.error("ACC OpenCode lifecycle dispatch failed: %s", error.code))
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
        active.set(sessionID, { id: turn, status: 0 })
        // Keep prompt content out of the plugin's diagnostic output.
        await dispatch("turn-start", turn, prompt ? [`--prompt=${prompt}`] : [])
      }
      console.error("ACC OpenCode message complete")
    },

    /**
     * Record matching assistant errors and end only an observed prompt in that session.
     * Parameters: event - native OpenCode session event.
     * Returns: None.
     */
    async event({ event }) {
      console.error("ACC OpenCode event type=%s", event.type)
      const message = event.type === "message.updated" ? event.properties?.info : undefined
      const session = message?.sessionID ?? event.properties?.sessionID
      const turn = active.get(session)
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
