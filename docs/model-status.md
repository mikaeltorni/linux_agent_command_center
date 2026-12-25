# Model status, token totals, and taskbar menu

What the model-status command and optional taskbar menu report.

[Back to the README](../README.md)

- [Model status and taskbar tiles](#model-status-and-taskbar-tiles)
- [Vibe and Cursor token totals](#vibe-and-cursor-token-totals)
- [Super shortcut audit for the unread task cycle](#super-shortcut-audit-for-the-unread-task-cycle)

## Model status and taskbar tiles

If Vibe misses its end hook, ACC checks the saved result for the same session
and turn once the terminal settles. A confirmed finish restores the original
completion time so the unread taskbar tile pulses from green to white until
you focus it. A quiet prompt alone cannot trigger the pulse.

Claude Code tiles pulse the same way. ACC must first see Claude's live spinner,
then its finish line (for example, `✻ Cooked for 3m 56s · done 1:37 AM`; the verb
varies). A restored transcript or an interrupted turn does not pulse.

Like Codex, Antigravity shows the elapsed time above a finished taskbar tile
(for example, `8m ago`). ACC reads the end of the last turn from that launch's
native status history, even if the whole turn happened between tracker polls.
Idle token updates leave the finish time unchanged. While you type a draft,
the tile shows the last work age. Run `acc model-status --json` to inspect
the timestamps for each session.

The number beside each provider icon counts running turns. An idle terminal
stays in the menu, and its provider shows zero when all its terminals are idle.
In `model-status --json`, `lifecycle_observed_at` records when the tracker
observed the terminal states. `updated_at` also advances on workflow-only
updates, such as when a new prompt resets the taskbar progress.

When Codex, Local/Qwen, API, OpenRouter or NVIDIA shows a live footer such as
`◦ Resuming in 16m 18s • esc to interrupt`, ACC pauses the run timer even if
the auto-continue banner has scrolled away. The AFK dashboard, terminal and
`acc model-status` show a negative countdown such as `-16:18`. The session
leaves the running count until work resumes. Elapsed time excludes the
observed wait. The wait still counts when Codex lists queued follow-ups,
questions or approval requests below the countdown. Older countdowns above newer output and text typed into the
composer do not start a wait. OpenCode and other terminals keep their own
activity and provider signals.

Run `acc model-status --json` to inspect `run_active` and `queued_reset_at`.
ACC derives the deadline from Codex's pane countdown so workspace
limits remain accurate even when the account-wide usage window differs. ACC
keeps the earliest deadline observed while a detached pane's countdown is
frozen and uses the rate-limit poller's reset when it closely agrees. A session
queued while its account window was exhausted has no pane countdown of its own
yet, so ACC publishes the account window's reset deadline. Credit
blocks have no reset deadline and stay countdown-free. ACC
publishes this status for sessions without a Linux Keyboard Workflows note as well.

`model-status` (entrypoint `agent-command-center`) also publishes per-harness
estimated tokens-per-second, tokens-per-minute, and tokens-per-hour in
`harness_rates`. Tokens/s is the rolling 60-second token count divided by 60;
tokens/min and tokens/hour are totals from rolling 60s / 3600s windows. CLI
usage is often reported once per response, so assigning an entire response to
one second produced false throughput spikes. The panel now uses the same
one-minute average between reports and at response completion. These rates
sum all sessions of a harness, so simultaneous agents can raise the total.
ACC counts reported tokens from
local Codex, Claude, Grok (``~/.grok/logs/unified.jsonl`` ``inference_done``
loops), OpenCode, Gemini CLI, and Antigravity
(``~/.gemini/antigravity-cli/conversations/*.db``) histories itself; it does not
call Linux Keyboard Workflows. Numbered Codex accounts (`ca1` / `ca2`) share the Codex
row. The status menu and ``model-status`` plain text list only harnesses
with tokens in the last minute; idle 0 tok/s rows stay hidden. Codex rates
use generated ``output_tokens`` (which already includes reasoning), treat
reported zero-output records as zero, and use cumulative output deltas when a
record lacks last-turn output. They exclude cached prompt context and use
compact ``k``/``M`` labels. The same scan writes
`$ACC_TRACKER_STATE_DIR/daily_token_usage.json` (`daily` and
`by_project`) so Linux Keyboard Workflows's tokens-per-day graph can consume ACC's
totals, including retained sources after a history file disappears. Daily and
weekly graphs count **all processed tokens**: input (including reused cached
context) plus output. Codex uses deltas of cumulative `total_tokens`, while
Grok adds reported prompt tokens to completion and reasoning tokens. Cached
input is already included in their prompt counters and is counted once.
Claude totals combine transcripts with the pxpipe call log
(`~/.pxpipe/events.jsonl`), because Claude Code leaves some side calls out of its
transcripts and old transcripts may be gone. For each day ACC keeps the transcript
total and adds only the amount by which the proxy total exceeds it, so shared
calls count once. The added part has no project. Proxy totals are retained in
`$ACC_TRACKER_STATE_DIR/pxpipe_token_usage.json`; without pxpipe, only
transcripts are counted. Live tok/s rates still use transcripts only.
OpenCode usage appears automatically in the daily hover under `OPENCODE`,
including DeepSeek sessions. ACC reads `~/.local/share/opencode/opencode.db`
read-only and counts each assistant message ID once across the legacy
`message` and v2 `session_message` tables. It uses the reported total when
available, otherwise it adds input, output, reasoning, cache reads and cache
writes. Only dated message usage contributes to the graph, so session totals
can be higher. No browser login or extra command is needed.
Antigravity sums every model call's stored usage (uncached input + cache-read
input + output) across all native conversations, not only ACC launches; its
status-line context-window size is not a usage counter and is not counted.
These daily totals are separate from generated-token throughput; switching
between Claude and Codex therefore does not change the graph's token metric.
The publisher marks this as `token_metric: "processed"` and refreshes existing
per-source aggregates from available histories without discarding missing
sources or counting copied Codex sessions twice.

## Vibe and Cursor token totals

Vibe splits across two sources so the `vibe` row shows in the same harness
rate strip as Codex and Antigravity without double counting. Live rates come
from the local session journals: `acc-harness-rates` scans
`~/.vibe/logs/session/**/journal/*.jsonl` (marker-matched and mtime-cached,
`child-*` subagent sessions skipped) and converts each session's cumulative
`session.tokenUsage` counters into timestamped deltas — `outputTokens` deltas
for the tok/s row, `totalTokens` deltas as processed usage, dated by the
session's `updatedAt`. Those increments feed only the `harness_rates` rows,
never the daily graph. The daily graph uses Mistral workspace usage.

**Set up Vibe token totals** after running `bash install.sh`. From a desktop
terminal, run the following command as your normal user.

```bash
acc vibe-login
```

Sign in to Mistral in the new Chrome window. Wait until the workspace usage
page loads, then close that window and leave your other windows open. ACC
checks the saved login immediately and reports today's token count or an
error. The graph picks up the cache on its next scan. Mistral can delay
reporting usage or expire a session. Run `acc vibe-login` again if prompted.
See `acc help vibe-login` for the terminal reference.

The installer prepares `~/.local/share/agent-command-center/vibe-chrome`
with owner-only permissions. Chrome (or Chromium) reuses this profile across
restarts and reinstalls. ACC never reads cookies from your everyday browser.
The tracker checks `usage.costTimeseries` headlessly about every 5 minutes
and retries failures after 15 minutes, retaining previously fetched days.
The graph uses the refreshed workspace count in the same scan, replacing
the previous Vibe contribution even if the token collector is still running.
The browser window can stay
closed. You need access to the configured Mistral admin workspace. Set
`ACC_VIBE_ADMIN_WORKSPACE_ID` in both the terminal and tracker environment
to override the default `6b685734-9baf-462e-b0d0-4136b5dc5c63`.
Set `ACC_VIBE_ADMIN_USAGE=0` to disable collection.

Both Vibe login types are counted. Mistral reports calls made with an API-key
login as usage type `vibe`, and calls made with a subscription login as `usage`.
The `usage` type does not name the calling program, so any other billed API
calls in the same workspace are included in the Vibe total too.

ACC caches input, output and cached Vibe tokens by local date in
`$ACC_TRACKER_STATE_DIR/vibe_admin_usage.json`. The token collector
merges the `vibe-admin://` source into `daily_token_usage.json` and publishes
`daily_by_harness.vibe` and the `vibe_admin` status fields `enabled`,
`login_required`, `fetched_day` and `error`.

Use `python3 ~/.local/bin/vibe_admin_usage.py [--state-dir DIR]` to inspect
the cache. Add `--refresh [--force] [--days-back N]` to fetch usage manually.
The default history is 120 days. `--force` bypasses either refresh interval.

Cursor token rates are not published. The sibling taskbar poller already
scrapes Cursor spending-pool percents from `/api/usage-summary` and
`/api/dashboard/get-sand-usage-status` (included request units, not token
throughput). Timestamped `inputTokens`/`outputTokens` exist on
[cursor.com/dashboard/usage](https://cursor.com/dashboard/usage) and on the
unofficial `get-filtered-usage-events` API, but those need a logged-in
`WorkosCursorSessionToken` (or a saved Usage-tab payload) that this checkout
does not have. Provide that page or cookie to add Cursor later.

## Super shortcut audit for the unread task cycle

The desktop audit checked live custom shortcuts, GNOME/Mutter keybinding
schemas, installed extension schemas, and the sibling desktop hotkey owners.
`Super+Above_Tab` now runs `acc-window-select --next-unviewed`; Mutter maps
`Above_Tab` to the physical key above Tab regardless of keyboard layout.
The installer removes only the matching Super shortcut from GNOME's
`switch-group` array, retaining Alt+Above_Tab and other alternatives. It saves
that array once and restores the reserved shortcut on uninstall while preserving
subsequent user additions. Linux Keyboard Workflows passes the section key through
while either Super key is held, so this chord does not start its prefix capture.
The former Ctrl+Super+N assignment is replaced in the same custom-shortcut slot.
The remaining desktop assignments are:

| Shortcut | Existing action on the audited desktop |
| --- | --- |
| Super+S / Super+U / Super+T | ACC sessions / workspace send mode / tile focused application |
| Super+Z, X, C, A, Q, W, E, R | Select workspaces 1–8; Shift moves the window |
| Super+1–9 | GNOME dock application selection; Linux Keyboard Workflows uses Super+digits within Notes mode |
| Ctrl+Super+1–0 / Shift+Ctrl+Super+1–0 | ACC window badges 1–10 / 11–20 |
| Ctrl+Super+arrows | ACC window selection through the existing grid |
| Super+arrows / Shift+Super+arrows | Window placement / move to monitor or workspace |
| Ctrl+Super+C, W, X | Left, bottom, and top half tiling |
| Alt+Super+Z, X, C / Alt+Super+W, E | Move to monitor / pointer-driven move and resize |
| Super+N / Super+V, M | Focus active notification / show notification tray |
| Super+L, O, P, Space, Tab / Shift+Super+S | Lock, rotation lock, displays, input language, overview/application switching / screenshot |
| Super+less / Super+keypad 1, 3, 5, 7, 9 | Open and sort Kitty / quarter tiling and maximize |
| Super+key above Tab (Super+§ on Nordic layouts) | Next finished, unviewed task |
| Super+key left of Backspace (`<Super>dead_acute` on Nordic layouts) | Restore rate-limited agent terminals (`acc-rate-limit-windows show`); uses `<Super>` so `Shift+<AE12>` (`dead_grave`) backticks and triple backticks stay ungrabbed when NumLock or CapsLock is active |

The cycle uses actual workspace placement from the published window index,
which can differ from a taskbar project's configured workspace. It selects
only `DONE` completions that remain unread, using the taskbar's confirmed
`ready_completed_at` identity. Work-history updates and phase redraws preserve
the read decision; a later confirmed finish makes that terminal eligible again.
Terminals without a Notes id are matched by their tmux session name, or tracker
key when no tmux name exists, following the window publisher's identity order.
Successful cycling remembers that confirmed identity immediately, even before
the taskbar refreshes. If taskbar acknowledgement state is missing, historical
completions stay read; a finish first observed within 30 seconds can enter the
queue. Legacy payloads without a confirmed marker retain timestamp-based cycling.

Run `acc-window-select --next-unviewed` to use the same selection from a terminal.
The console entrypoint also accepts `<number>`, `--note-id <id>`,
`--move left|right|up|down`, and `--list`; these modes are mutually exclusive.
It returns 0 after activation, 1 for an empty queue or unavailable window/state,
and 2 for invalid arguments. The installer registers the binding live through
GSettings and removes it when the window selector is uninstalled.

The [confirmed-completion regression coverage](../tests/unviewed_confirmed_coverage.md)
documents the public CLI checks and their runner. X11 operations are simulated
so verification leaves desktop focus and user acknowledgement state untouched.
