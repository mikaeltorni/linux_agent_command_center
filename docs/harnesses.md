# Coding-agent harness guides: Claude Code, Antigravity, Vibe, OpenCode

Setup and behavior that is specific to one coding agent (a "harness").

[Back to the README](../README.md)

- [Claude Code authentication persistence](#claude-code-authentication-persistence)
- [Claude Code permission prompts](#claude-code-permission-prompts)
- [Google Antigravity](#google-antigravity)
- [Mistral Vibe](#mistral-vibe)
- [OpenCode usage limits and auto-continue](#opencode-usage-limits-and-auto-continue)

## Claude Code authentication persistence

Claude Code subscription OAuth access tokens can expire or become invalid
after several hours. ACC therefore supports Claude Code's official
long-lived-token flow as an opt-in fallback for `cca`, `ccr`, `ccra`, and other
ACC-launched Claude sessions. It is loaded only when the native Claude process
starts, including after a tmux session restore; the token is never copied into
the ACC environment file, session registry, command arguments, or logs.

After installing ACC, create the token with Claude Code and store it in the
private file managed by ACC:

    claude setup-token
    claude-auth-token setup
    claude-auth-token status

`claude-auth-token setup` prompts for the token without echoing it and writes
`~/.config/claude-code/oauth-token` with mode `600`. Remove the file to return
to normal subscription login:

    claude-auth-token remove

This is a local mitigation, not a guarantee against Anthropic revocation or
service outages. The normal Claude login flow remains unchanged when the file

## Claude Code permission prompts

When Claude Code asks for permission to run something, the session appears in
the **Awaiting answers** row above the bottom taskbar. Click its tile to focus
the terminal and answer there. The tile clears when the prompt closes, whether
you answer it or Claude Code blocks the request itself in an unattended session.
ACC announces that the project needs your input as soon as it detects the prompt.

Run `acc model-status --json` to check the session: a waiting one shows `ATTN`
with reason `awaiting-user-answer`.

## Google Antigravity

Install the `antigravity_cli` component from
[Linux CLI Setup](https://github.com/mikaeltorni/linux_codex_claude_code_setup),
then run `bash install.sh --select agent_tracker` in this checkout. On first
launch, follow Antigravity's Google sign-in and workspace trust prompts.

ACC starts `aa` and `ag` with Accept Edits and Always Proceed, including
access to files outside the workspace. Commands can run with your account's
permissions when the terminal sandbox is unavailable. Explicit permission
rules still apply. The matching native CLI settings in
`~/.gemini/antigravity-cli/settings.json` are `agentMode: accept-edits`,
`toolPermission: always-proceed`, and `allowNonWorkspaceAccess: true`.
Every ACC launch also passes `showFeedbackSurvey: false` for the session, so
Antigravity's "How's the CLI experience so far?" feedback prompt never appears
in ACC-tracked sessions.

ACC launches also set `AGY_CLI_HIDE_ACCOUNT_INFO=1` for the session, so the
header at the top of an Antigravity session never shows your signed-in email
or plan tier — Antigravity's built-in private mode for recordings and screen
sharing. Export `AGY_CLI_HIDE_ACCOUNT_INFO=0` before launching to show them
again for one run.

When native hooks are active, `aa` and `ag` send status updates to ACC in the
background. The Antigravity statusline can refresh while the tracker is busy.
Token counts and question indicators may appear a moment later.

If Antigravity reports that a background job is still running (`fullyIdle: false`),
ACC keeps the current workflow step and timer active between invocations.
For example, while a test suite runs in the background, the session stays
**RUNNING** and ACC waits for the final stop before announcing completion.
Cancellation and errors still end the turn immediately.

In Kitty, the top-right timer follows the native turn in that `aa` or `ag`
terminal. If you send a follow-up just after a turn finishes, the timer
counts from the new turn’s start even while ACC is processing the previous
finish. When the turn ends, the label switches back to an age such as
`4s ago`. Git counts stay beside the clock.

With speech enabled, tracked `aa` and `ag` sessions announce each completed
turn once. If the tracker is busy, the finish announcement can arrive after
the terminal shows the turn as done.

When Antigravity opens its question picker, ACC pauses the run timer and
shows **INPUT** above the bottom taskbar in **Awaiting answers**. Click the
tile to answer in the terminal. With speech enabled, ACC announces the
request once using the same clarification voice and mute settings as Vibe.
The indicator clears when the picker closes and work resumes. Run
`acc model-status --json` to see `ATTN` with reason `awaiting-user-answer`.

Antigravity completion announcements use Kokoro `af_alloy` by default. Change its
`antigravity` entry in `~/.config/agent-tts/voices.json` to choose another voice.

Use `aa -i "Describe this screenshot"` to attach a PNG or JPEG from the desktop
clipboard, or `ag --image screenshot.png "Describe this screenshot"` to attach a
local image. Place image flags before the prompt. `--image-clipboard` is an alias
for `-i`, and you can combine it with repeatable `--image FILE` options.

ACC attaches the images in Antigravity's interactive terminal and waits for them
to appear in the composer before submitting the prompt. With no prompt, the
images stay in the composer for you to review and submit. Use a vision-capable
model for image analysis.

```bash
aa
ag "Review the current changes"
aa --model MODEL --effort low "Review the current changes"
acc pp enable --aa --v2 --skill workflow
acc pp status --aa --skill v2:workflow --check
acc status
```

With workflow enabled, Antigravity starts it automatically. ACC puts the
plan format—and, when enabled, the concise GNOME Shell reload rule
(`"$HOME/.local/bin/gnome-shell-reload"` for `linux-configuration`) and the
harness-specific `cheap-model-delegation` rule (for `v2:cheap-model-delegation`,
routing simple or already-reasoned subtasks to each harness's cheapest
low-effort model)—near the start of `~/.gemini/config/AGENTS.md` (and other
harness global instruction files) so CLI truncation cannot hide them. Start a
new session to pick up changed instructions. [Workflow progress](workflow-status.md)
explains how ACC displays existing plans.

When you launch `aa "PROMPT"` or `ag "PROMPT"` in a terminal, ACC links the
original prompt to an In Progress note. Launches from Notes keep their existing
link. At login, Linux Keyboard Workflows uses that link to reopen the saved
Antigravity conversation without resending the prompt. Keep the note on the
In Progress list and off the bench for recovery. Bulk session restore can stay off.

Use `aa -nn "PROMPT"` or `ag -nn "PROMPT"` to skip note creation for one run.
Starting without a prompt creates no note. The `-ng` flag only suppresses
the goal prefix and still allows recovery.

`aa` and `ag` default to Gemini 4 Neon (Medium) with or without an initial
prompt. Use `--model MODEL` to override it. Like the other harnesses,
prompt launches run with the default `/goal` prefix so they start as goals
(`-ng` suppresses it for one run, `-g` forces it on). `aa neonh` and `ag -h`
select Gemini 4 Neon High. Use `--help` for launcher help.
`neon` and `hydo` accept `l`, `m`, `h`, and `xh` suffixes.
`carb`, `opus`, and `sonnet` accept `l`, `m`, and `h`. Orchestrator
presets are `orchn` (Neon), `orcha` (Argon), and `-orchestrator` (Carbon).
`opus` also answers to the `opus55`, `55`, `opus-5-5`, and
`claude-opus-5-5` aliases (with or without a leading dash, and with an
effort suffix, e.g. `aa opus55h`). Explicit `--model MODEL` and
`--effort LEVEL` also work.

The `AG1` badge, taskbar, rate-limit announcements and automatic handoffs
follow the model shown in each Antigravity terminal's footer. For example,
if you start with `aa opus` and switch to Gemini 4 Neon, an exhausted
Claude/GPT week no longer puts a reset countdown on that terminal.
ACC keeps the last recognized model while the footer is hidden. Until it
recognizes a footer, it uses the recorded session or launch model. Switching
in the terminal leaves the saved launch command intact.

**Quota countdown and auto-continue.** When an Antigravity terminal stops with
an `Individual quota reached ... Resets in ...` notice, ACC persists the reset
deadline in `antigravity_quota_continue.json`, displays an `AG1 · retry`
countdown in the terminal banner and taskbar, and sends a single continuation
prompt once the reset time passes and the composer is idle and empty (including
after a reboot). Starting a new turn manually clears the pending wait. Set
`ACC_ANTIGRAVITY_QUOTA_AUTOCONTINUE=0` to disable this behavior.

Press Alt+F1 in Kitty for active harness flags and the reasoning guide, or run
`acc help active` in a terminal. Ctrl+F1 opens the general command reference.
Run
`acc pp enable --aa --v2 --skill NAME` for additional Programming Prompts skills.
ACC installs a named lifecycle hook group on first tracked launch and supplies
the status-line command with a launch-local settings override. Antigravity's
cumulative input and output token counters feed ACC usage totals. Agent time uses
native invocation and stop events and excludes permission-review waits when
Antigravity reports them. This telemetry applies to tracked interactive runs.

## Mistral Vibe

`va` and `vx` open the native Mistral Vibe agent in the current project; run either without a prompt to complete Vibe's first-time sign-in. `va "fix the tests"` and `vx "fix the tests"` start tracked sessions with a prompt. `va1`–`va9` and `vx1`–`vx9` are numbered launch shortcuts for separate concurrent sessions using the same Vibe home and login. Use `acc sessions browse` to reopen a tracked session. Set `VIBE_HOME` to use another Vibe configuration and login, and use `--model ALIAS` or `VIBE_ACTIVE_MODEL` to select a configured model alias.

Vibe instances show their model in the AFK status and the taskbar model menu like other agents: ACC resolves it from `VIBE_ACTIVE_MODEL`/`--model` when selected, otherwise from the session transcript (`meta.json` or journal agent config) or the Vibe `active_model` default in `$VIBE_HOME/config.toml`, and maps known aliases (`-m5f`, `-m5n`, `-ml4`, `-53`, `-53f`) to labels such as `Mistral Large 4`. The reasoning effort is shown next to the model in the same places: ACC resolves it from a launch-time thinking override (`VIBE_MODELS__<alias>__THINKING` or `ACC_REASONING_EFFORT` in the launch environment), then the session transcript (`meta.json` config or the journal agent config's `reasoning_effort`), then the `thinking` default of the active model in `$VIBE_HOME/config.toml`.

Type in an idle `va` or `vx` console to see `DRAFT` in the taskbar and on
the console outline. One non-whitespace character is enough, including when
Vibe opens command or mention suggestions. Clearing or submitting the composer
clears the draft status. While Vibe is working, the console keeps its running
status and shows any remaining draft after the turn ends.

ACC starts and resumes Vibe without blocking on its startup update dialog. It
dismisses any cached release notice and sets `VIBE_ENABLE_UPDATE_CHECKS=false`
for the managed process. Run `vibe update` to check for and install releases
when you're ready.

Put the model and optional thinking flags before the prompt. The flags also
work with numbered launches such as `vx2`.

| Flag | Model | Thinking flags |
| --- | --- | --- |
| `-m5f` | Mistral 5 Flash (default) | `-l`, `-h`, `-max` |
| `-m5n` | Mistral 5 Nano | `-l`, `-h`, `-max` |
| `-ml4` | Mistral Large 4 | `-l`, `-m`, `-h` |
| `-53` | GLM-5.3 (Mistral Hosted) | `-l`, `-h`, `-max` |
| `-53f` | GLM-5.3 Flash (Mistral Hosted) | `-l`, `-h`, `-max` |

For example, `va -ml4 -m "review the patch"` or `vx2 -53f -max "fix the tests"`.
The long forms are `--low`, `--medium`, `--high`, and `--max`. A thinking flag
without a model flag applies to the default model (`-m5f`), so
`va -l "fix the tests"` runs Mistral 5 Flash with low thinking. A new `va` or `vx` session with no
model or thinking flag runs Mistral 5 Flash on high thinking, even if
`active_model` in `config.toml` names another model. Set `VIBE_ACTIVE_MODEL` or
pass a model flag to override it. Resumed sessions keep their own model. To set thinking
explicitly on another model, select one of the listed models by shortcut or
native alias. Omit the thinking flag to use Vibe's configured level. These
options apply to the launch.

Attach images with `va --image /tmp/screenshot.png "what is wrong here?"` or
`vx -i "explain the copied screenshot"`. The paths are sent as `@` mentions, so
vision-capable models (`-m5f`, `-m5n`, `-ml4`, `-53f`) receive the images natively; `-53` is
text-only.

The installer installs Vibe through the setup repository's `vibe_cli` component. ACC registers programming skills and global instructions in Vibe's native home; `acc pp enable -v2 -va --skill testing` enables a selected catalog skill. On upgrade, the installer initializes Vibe from Codex's selected catalog skills if Vibe has no prior skill choices; subsequent Vibe selections are preserved. Vibe handles ACC's default goal mode as `Goal:` prompt text; it does not provide Codex's native persistent goal state, so ACC tracks that `Goal:` prompt as the session's active goal (goal indicator and purple run timer). `-ng` disables that prefix and `-ns` disables Vibe skill loading for the launch while leaving global `AGENTS.md` instructions in place. Vibe's session-start hook records the native conversation ID for ACC restore; main-agent turn hooks update ACC activity on each prompt and response. On a failed turn, ACC reads the latest failed turn ID from Vibe's session journal before updating activity, so a delayed notification cannot end a newer turn.

When Vibe opens its interactive question picker, ACC announces that the project
needs your input through the same speech engine as Claude Code. The announcement
plays once while the picker remains open and follows the existing TTS mute
settings. The tracker uses the asking terminal's workspace when it can resolve
it. The session appears in **Awaiting answers** above the taskbar as soon
as the picker opens. Click its **INPUT** tile to focus the terminal. The tile
leaves the row as soon as you submit your answer, even while Vibe is still
generating a response.

If the turn has ended and the workflow still has open steps, the terminal strip shows
**Task pending** with the saved progress. Run `acc model-status --json` to
inspect the session's phase and workflow state.

Selecting workflow for Vibe adds a startup instruction to its global
`AGENTS.md`. When the assigned plan is missing or empty, the turn-start hook
supplies its path before the first model call. This includes follow-ups after
an idle period. Vibe should record Investigate before starting project work.
If ACC still cannot read task rows after 30 seconds, the next successful main
agent tool call triggers one reminder for that revision of the active task.
Refresh Vibe's global instructions with `acc pp rebuild -va`. To load the refreshed prompt
in an existing conversation, use `acc sessions reload SESSION_ID`.
When an assigned Vibe plan update is overdue, the next successful tool call in
the main agent adds one reminder for that plan revision. The managed workflow
policy tells Vibe to record observed evidence in the assigned plan and read it
back. The elapsed time next to Vibe's activity spinner measures the current turn.

## OpenCode usage limits and auto-continue

In ACC's wrapped OpenCode terminals, the bottom-right tmux status line shows
`Goal 0:12:34` for a goal or `Run 0:12:34` for ordinary work. It updates every
second. A detected input or quota wait shows `Paused` with the elapsed time.
When work ends, ACC restores the original status line. This requires a visible
tmux status line and doesn't change standalone OpenCode outside ACC.

For a bound OpenCode v2 session, ACC reads the current busy interval from
OpenCode's local database. A redraw or tracker restart keeps that start time.
A new busy interval after idle starts a new timer. The taskbar uses the same
clock and shows a preview of the current goal. ACC uses the runtime session ID
or the launch command's `--session` ID, so simultaneous sessions in one
project stay separate. When the native interval is unavailable, ACC falls back
to its existing hook and terminal observations. Inspect the published values
with `acc model-status --json` (`run_started_at`, `goal_active`, `session_context`).

**OpenCode free-tier tracking.** Without an OpenCode Go subscription, OpenCode
serves free models (`opencode/*-free`) under a **daily (24h) request limit** —
not the paid Go 5-hour rolling window (paid Go: 20% of the per-model monthly
allowance per 5h, 50% weekly, 100% monthly). The TUI's "You've used today's
free messages. They reset at …" reset epoch is stored locally in
`~/.local/share/opencode/opencode.db` on every `provider.free-limit` error as
`retryAfterMs`. The tracker recomputes this every 15 s in
the native program `acc-opencode-free` and publishes
`~/.local/state/agentic-cli-status/opencode_free.json`, which the
`agentic-cli-status` poller shows as the **`OC` taskbar segment**: `~NN`
(estimated percent of the daily request cap left, scaled to ~tokens from the
previous 24h window) plus the reset clock, with the details menu listing the
window kind (`daily-24h` vs the paid `rolling-5h`), requests used/cap, tokens
this/previous window and the ~tokens-left estimate. When free tier is detected
(`opencode/*-free` usage with no later successful `opencode-go` reply and no
`opencode-go` session in the last 6 hours), the subscription-era `opencode_go`
segment is superseded. Idle days keep the `OC` segment visible. The daily request cap
defaults to 200 (`OPENCODE_FREE_DAILY_REQUEST_CAP` to override).

**Free-limit auto-continue.** ACC checks tracked `oca` sessions every five
seconds by default. The shared OC usage estimate can reach zero while a
finished window still shows `DONE`. Only a session whose latest idle result
reports `provider.free-limit` gets the free-limit border and `RATE` tile.
The terminal retry countdown and negative taskbar clock use that error's
timestamp plus its `retryAfterMs`. Another rejection can supply a new deadline.
Resuming work or completing the turn clears the wait.

When the deadline passes, ACC checks that the limit is still visible, including
during compaction. It submits a matching draft once or restores the last user
prompt to an empty composer. A different draft delays the attempt until cleared.
The tracker records successful sends in `opencode_free_continue.json` per pane
and reset. Set `ACC_OPENCODE_FREE_AUTOCONTINUE=0` to disable the tracker worker.
A disabled worker or missing deadline leaves the limit visible without a retry
countdown.

To inspect due attempts without sending keys, run
`~/.local/bin/acc-opencode-free continue --dry-run`. Standalone forms are

```text
acc-opencode-free continue [--dry-run] [--db PATH] [--state-dir DIR]
acc-opencode-free continue --watch [--interval SECONDS] [--dry-run]
acc-opencode-free usage [--json] [--db PATH] [--state-home DIR] [--watch] [--interval SECONDS]
```

The standalone continuation command sends due prompts unless given
`--dry-run`. Use the default tracker worker or one standalone watcher at a time.
The continuation path overrides apply to single passes. The usage command
publishes the shared estimate or prints it with `--json`.
