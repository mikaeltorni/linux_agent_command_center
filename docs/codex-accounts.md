# Codex accounts: multiple logins, routing, and quota switching

Run several ChatGPT Codex logins side by side and choose which one new work uses.

[Back to the README](../README.md)

- [Add and use extra Codex accounts](#add-and-use-extra-codex-accounts)
- [Set the preferred CX account](#set-the-preferred-cx-account)
- [Automatic account switching](#automatic-account-switching)
- [Check rate limits on demand](#check-rate-limits-on-demand)

## Add and use extra Codex accounts

- Extra ChatGPT Codex logins are isolated homes, not extra wrappers:
  `acc ca instance create` (optional `--label trial`, or `--no-login`) opens
  the account's sign-in console for `~/.codex-account-N`. `acc ca instance
  login N` opens that console for any account that needs signing in again,
  for example after its ChatGPT token expires. The console only shows which
  account it is for. Nothing opens a browser until you press Enter there;
  Enter then runs `codex login`, which keeps its localhost callback alive until
  the browser sign-in returns. A failed sign-in offers Enter again, and the
  window closes three seconds after success. There is only ever one console
  per account: a repeat `login N` reports "already open". Two accounts never
  sign in at the same time, because each `codex login` uses the same
  localhost callback port, so a second console waits its turn. The status-bar
  poller requests this console automatically, once, when an account's
  debug console shows the ChatGPT sign-in screen:

  ```bash
  acc ca instance login 3     # open account 3's console, then press Enter in it
  acc ca instance create --label trial
  ```

  Headless Codex subcommands (`codex plugin list --json`, `login`, `logout`,
  `mcp`, `exec`, `review`, `completion`, `features`, `doctor`, `apply`,
  `app-server`, …) run directly through the `codex`/`qwen`/`openr`/`nvi`
  wrappers. Only a prompt or the TUI subcommands (`resume`, `fork`, `agents`,
  `cloud`) become tracked terminal sessions, so an installer that lists
  plugins for every Codex home no longer opens a window per call.
  `acc ca instance list`
  shows accounts available for selection; `acc ca instance remove N` drops extras completely (id 1 is the
  existing `~/.codex` and cannot be removed): the registry row, the
  `~/.codex-account-N` home (unless `--keep-home`), the selection and CX
  priority when they pointed at N, the login console files, and every session
  binding referencing N are all cleared. `acc ca instance move FROM TO`
  renumbers an extra account onto a free ID. For example, when ID 3 is free,
  `acc ca instance move 4 3` renames the CX4 home to `~/.codex-account-3`.
  The account selection, priority, session launch settings, failover targets,
  and login files follow the move. ACC also updates Codex's thread index so
  existing conversations and archived rollouts can still be opened. If that
  update fails, ACC reports the error before publishing the new account
  number. Launch with `ca2 "prompt"` (or
  `cx2`, `cr2` / `cac2`). A numbered fresh launch (`ca1`…`ca9` or `cx1`…`cx9`) changes the
  default reused by later plain `ca` / `cr` / `cac` and by `cx` when priority routing keeps that account. Numbered resume/commit
  commands override their own launch only. `ca1` is the original account.
  `ca3` works as soon as instance 3
  exists. `cat1`…`cat9` switch that default *without* launching anything (no
  flags, no prompt), so a script, benchmark, or bare `codex` run started
  afterwards bills the account you picked. `codex1`…`codex9` are the raw-CLI
  siblings of `ca1`…`ca9`: `codex2 resume --last` runs the tracked `codex` CLI
  on account 2 for that invocation only (it exports `ACC_CODEX_INSTANCE=2` and
  leaves the default alone), which is what a one-off command or a
  `codex`-calling script wants when you do not want to switch accounts
  globally.
  To protect the last of the weekly quota, run `acc cx-weekly-floor 5`.
  The floor is off by default. When CX2 or CX3 has 5% or less remaining,
  ACC rejects explicit launches and switches to that account, skips it when
  cycling destinations, and hides it in the account picker and AFK quota panel.
  The usage bar keeps the account visible with a red line through it.
  Running Codex consoles keep their top-left `CXn` identity badge even when
  their account is restricted, while restricted failover destinations stay
  hidden. When a scheduled Codex failover destination has reached its 5h
  failover reserve, ACC automatically redirects to another available Codex
  instance (preferring the priority account, else the lowest available ID)
  when one exists, or holds if no peer is available.
  At the weekly reset, the account becomes selectable again. CX1 is exempt
  from the weekly floor by default.
  ACC routes opted-in live panes on a restricted account and fresh bare
  `cx` launches whose default account is restricted to the eligible account
  (CX1 or CX3) with more measured weekly quota left. A live pane needs a
  saved auto-transfer destination to opt in. If neither account can run,
  existing panes stay in place unless a queued Codex turn qualifies for
  an earlier reset on an eligible account, as described below.
  Live switches retain the original pane, conversation, and goal.
  Every automatic switch waits until its route has stayed unchanged for
  2 seconds. Clicking a taskbar tile several times in a row (for example
  CX1 from no target to CX2 and on to CX3) therefore moves its consoles
  only to the final destination, 2 seconds after the last click; clicking
  back to no target inside that window cancels the switch.

  Run `acc cx-weekly-floor` to see the effective setting, or
  `acc cx-weekly-floor --clear` to remove it. `acc cx-weekly-floor 0` saves
  a disabled floor. `ACC_CODEX_WEEKLY_FLOOR_PERCENT` overrides the saved value
  with a number from 0 to 100. `ACC_CODEX_WEEKLY_FLOOR_INSTANCES` is a
  comma-separated list of account IDs and defaults to `2,3`. Environment
  overrides apply to the ACC process that receives them. Use the saved command
  setting for a persistent floor shared by desktop processes.

  New account homes inherit primary Codex configuration, instructions,
  and lifecycle hooks, but never credentials or session history.
  To switch a running pane, use `acc ca instance retarget N --tmux acc-…`
  or the Notes `§` then `¨` picker. This keeps the terminal attached and
  resumes the same conversation id. If the switch cuts off a running Codex turn,
  ACC tells the reopened conversation to continue it. Finished or manually
  interrupted turns stay idle, and an active goal resumes through Codex itself.
  Only that conversation's rollout is
  hard-linked between account homes, preserving future messages when switching
  back. Its native goal is copied through SQLite before the switch, preserving
  the goal id, objective, status, token budget, usage counters, and continuation
  deferral. Switching back uses the current account's goal state, including
  completion or deletion. Other conversations and credentials stay separate.
  For example, `acc ca instance retarget 2 --session SESSION_ID` resumes that
  conversation and its goal on account 2; add `--no-reload` to prepare the
  account switch without restarting the pane. Missing/conflicting transcripts,
  homes on different filesystems, or unreadable/incompatible goal databases
  fail before interrupting the agent.
  `ACC_CODEX_INSTANCE=2 ca "prompt"` still overrides one launch without
  changing the default. The registry is
  `~/.local/state/codex-agent-tracker/codex-instances.json` so the status bar
  can poll each account independently. Every wrapped Codex terminal shows its
  bound account as a purple `CXn` label in the top-left rate-limit banner.
  The label changes color when the account is rate limited; Codex itself shows
  its reset timer inside the terminal.

## Set the preferred CX account

- **CX routing priority.** Ctrl-click a `CX` taskbar tile to prefer it.
  The teal underline marks the preferred account in the taskbar and in every
  open console using that account. Ctrl-click the taskbar tile again to clear
  the preference. Shift-click is also supported. From a shell, `acc ca instance priority` prints the preferred
  account id (or `0`), `acc ca instance priority 2` prefers CX2, and
  `acc ca instance priority clear` clears the setting. The same forms work
  with `acc cx instance priority`.
  Bare `cx` prefers the chosen, verified account when the reset times are within
  five minutes. It uses available quota when only one account is ready.
  An explicit `cxN` or `ACC_CODEX_INSTANCE` still pins a launch.

## Automatic account switching

- **Automatic switching.** Set the route on the source account’s GNOME
  taskbar tile. The top-left console badge is read-only. Every console on
  that account follows the same published arrow and five-hour setting.
  Older per-window destinations, Off flags and repeat settings cannot
  override the tile. Clearing the arrow turns off automatic switching.

  ACC checks each pane for running work before applying the route. An open
  terminal alone never triggers a switch. For example, if CX2 points to CX1
  with early switching enabled and has 3% left, only a running CX2 turn can
  move to a ready CX1. Idle prompts, unsent drafts, completed or interrupted
  tasks and panes awaiting your answer stay in place. Window focus does not
  matter. A submitted Codex turn waiting to auto-continue can still move
  under the countdown rules below.

  When the CX1 tile points to CX3, the badge reads `CX1→3`.
  Once CX1 runs out of quota and CX3 has capacity, ACC resumes the running
  conversation in the same tmux pane on CX3. If the CX3 tile points to
  CX2, the badge then reads `CX3→2`. A manual retarget also picks up
  the new account’s schedule. The default login stays unchanged.

  The same badge shows other CLI identities, including Mistral Vibe
  (`va`, `VB1`). When quota runs out, the badge changes color and shows
  a reset countdown where the poller supplies one for that provider.

  **Left-click a quota tile** to cycle through other accounts on that
  CLI, such as CX1 to CX2 or CX3. A singleton CLI such as Vibe or Antigravity
  keeps its current schedule on plain click. **Alt+left-click** cycles other
  CLI providers for the tile, with weekly quota exhaustion as the trigger.
  **Super+Alt+left-click** cycles the same destinations and also allows 5h
  exhaustion. The small red `5h` next to the source name marks that setting.
  Both gestures clear the schedule after the last choice. **Right-click**
  opens usage details. Cross-provider destinations use a light tint and
  show the color Mistral mark for Vibe.
  The destination controls the badge background. Native Codex retargeting is
  dark teal, a transfer into Codex is blue, and a transfer into Vibe is amber.
  Off restores the charcoal background.

  **Ctrl+Shift+left-click a CX quota tile** to toggle early switching for
  its registered consoles. Use plain left-click first to choose the arrow.
  Without a CX arrow the toggle picks the first eligible alternative.
  A red `5h` marks the trigger. Toggle again to keep the arrow and return
  to normal exhaustion rules. Cycling the arrow also clears the trigger.

  Below 5% remaining in an active five-hour window, ACC interrupts a
  running turn by reloading the same conversation in its tmux pane on the
  destination. Exactly 5% does not trigger an early switch. A running
  command may need to be restarted. For automatic transfers, ACC leaves
  the pane in place if the destination has 5% or less remaining and either
  the CX route or the receiving account has five-hour protection enabled.
  This also protects CX3 when an exhausted CX1 sends work to it with
  CX1’s early switch turned off. Each subsequent switch follows the
  receiving account’s own taskbar setting. If there is no available
  destination, work already running can still exhaust its source account.

  **Pending Codex turns can move before reset.** For example, if CX1 has
  40 minutes left and its authorized CX2 has 10 minutes left, ACC switches
  the pane on the first status check that confirms a pending auto-continue
  countdown. It rechecks the countdown before switching. An idle window,
  a cancelled wait, or an account-wide quota warning alone cannot trigger
  this early move. The selected destination’s last blocking quota window must
  clear before both the source account reset and the pane countdown.
  ACC resumes the same conversation with “Continue the interrupted turn
  from where it stopped.” and enables native auto-continue for that launch.
  Codex handles the retry when the destination quota resets.

  The taskbar saves routes on matching account rows in the tracker’s
  `sessions/registry.json`. ACC reads the published account schedule
  after a restart. Older pollers without schedule fields use the registry
  destination and trigger directly.
  Codex-to-Codex switching still uses the source quota to retarget the
  running conversation in place with `acc ca instance retarget N --session
  SESSION_ID`. Automatic provider changes use the existing
  `acc transfer --source-session SESSION_ID --harness va` path to carry the
  tmux transcript into a new console in the same worktree. A provider with
  only monthly quota can still transfer immediately through **F6** or
  `acc transfer`. Use `--harness aa` or `--harness ag` for Antigravity,
  `--harness va` for Vibe, or `--harness ca --codex-instance N` to choose
  a Codex account. Antigravity sources use the selected model's quota pool.
  If context capture or the receiver launch fails, the source remains available.
  `instance` as the first `ca` word is reserved;
  quote a prompt that must start with that word.

## Check rate limits on demand

- For an on-demand check, `acc s` refreshes configured rate-limit harnesses through
  `agentic-cli-status --once --no-tmux-refresh`, then checks each registered ChatGPT Codex account
  independently. This reads local data and account metadata without waiting for
  the background console's slash-command captures. It starts a quiet, low-effort probe when either its 5h or weekly
  window is confirmed idle and skips the account when both windows are rolling.
  Both manual and automatic checks ignore an older idle timer for a window
  when a newer reading for that account shows usage before its reset.
  Accounts blocked by the weekly floor count as successful skips, so they
  do not cause login retries.
  A full window with an ambiguous reset time requires a second read-only check:
  precise account metadata is checked after 50 seconds, while minute-rounded
  pane clocks need about three minutes. Accounts already known to be idle start
  immediately. Missing, stale, or inconclusive account data defers that account
  and makes the command return a nonzero status. At graphical login the service
  retries failures after 60 seconds, up to five attempts in ten minutes. Probe
  panes close after one minute.
  `acc s -nn` runs the same refresh; probe turns do not create Linux Keyboard Workflows
  notes. The optional graphical-login startup uses the same checks.
  While the ACC tracker is running, it checks existing Codex usage observations
  every two seconds. Each account check reads the live tmux sessions once,
  however many sessions are saved. If a 5h or weekly window expires, the worker starts the next
  timer once it verifies the rollover and the account has no active or
  unverified work. Tracked Codex terminals can stay open after their turns
  finish. If ACC missed the completion, the worker can verify it in the Codex
  conversation log the pane is writing. The finished turn must belong to the
  current launch. A session that is starting or whose state is unknown still
  blocks the probe. The status poller's consoles and metadata readers, and Cursor's
  OpenAI extension bridge when it has no open conversation, also allow the
  probe. A fresh account reading can still show usage from the expired window.
  The status poller reads Codex metadata at a known reset and requests one
  five-second follow-up if the new full window could be sliding. ACC can
  confirm a sliding reset from that pair. Actual timing depends on the poll
  interval and the Codex request. Rounded pane readings still require about
  three minutes of observations. Stale or unverified data is
  deferred, and attempts are limited to once per account per ten minutes.
  `acc s --automatic` performs one check using the existing status snapshot.
  The background worker also checks Antigravity's two quota pools. It runs
  Hydrogen Low (`hydol`) for Gemini quota and Sonnet 5.5 Low (`sonnetl`) for
  Claude/GPT quota when a verified window needs starting. Each activation
  uses the signed-in desktop keyring and a temporary home and workspace.
  The probe agent has an empty instruction body and no tools or skills.
  It sends only a short one-turn request plus Antigravity's built-in context.
  Regular quota polling reads `agy usage --json` without a model turn.
  Attempts are limited to one per pool per ten minutes and deferred while
  a tracked Antigravity launch has active or unverified work.

  Each probe uses low reasoning, a short prompt and private Codex home with a
  minimal instruction, no project or global `AGENTS.md`, and no skill catalog.
  Plugins, hooks and additional agent capabilities are disabled for this run;
  ordinary launches keep their settings. The private home links to the selected
  account's file-based `auth.json`, so accounts using only a keyring are skipped
  until file-based login is available. Codex terminals retain the account label
  and rate-limit styling without a separate reset countdown.
