# Session tracking: run timers, quotas, and monitoring

How ACC follows each agent run, and what its status values mean.

[Back to the README](../README.md)

- [Track agent runs](#track-agent-runs)
- [Monitor tracked sessions](#monitor-tracked-sessions)
- [Quota colors and account labels](#quota-colors-and-account-labels)
- [Terminal history and diagnostics](#terminal-history-and-diagnostics)

## Track agent runs

Agent Command Center is the standalone runtime for project-aware Codex, Local/Qwen, Claude, and Cline agent sessions. It owns the tracker, tmux monitor, Local queue, per-harness programming-prompt lifecycle, and wrapper generators. User prompts stay first, normally as `/goal <user prompt>`, and an explicit instruction to read and apply every selected skill precedes the provider-native references by default; `-ns` skips ACC-selected skill prompt injection for one launch. Native programming-prompt files are opt-in through `acc pp`. Spoken announcements are delegated to the standalone [`agent-tts`](https://github.com/mikaeltorni/linux_codex_claude_code_tts_announcements) speech engine — the tracker decides *when* and *what* to announce (delegating finish-label summarization to the standalone [`kitty-terminal-description`](https://github.com/mikaeltorni/linux_kitty_terminal_description) CLI, which now owns OpenRouter summarization outright), and the engine performs all synthesis, playback, and the speed/volume/voice/silent tunables. The MT Stack workstation profile can install ACC and the optional speech integration.

Native provider `--help`/`--version` probes are deliberately outside that
lifecycle. ACC executes them without allocating a tracked session or emitting
start/finish speech, including when an installer or health check inherits the
environment of an already-running agent.

The Codex terminal run timer starts from the tracked turn's
`UserPromptSubmit`/`task_started` lifecycle event and ends at `Stop`/`task_complete`.
A Codex project becomes active only after a recorded task-start event;
restored output, pane redraws, and advancing `Working` counters cannot activate
it on their own. If a confirmed start lacks its timestamp, a stable provisional
clock starts at its first observation and survives redraws and monitor restarts.
For every harness, screen changes in a terminal's first 90 seconds do not count as
running unless a turn hook or live spinner confirms the work.
An advancing `Working` counter can then recover the precise turn start. Repeated reports for a tracked turn keep its first start time, including
when multiple Codex windows share one checkout. The watcher reads every
registered Codex account's session directory and binds each conversation by
its runtime session id, account home, and launcher feature key. Once that
identity is known, `task_started` immediately marks the turn RUNNING and starts
its timer; it does not wait for `turn_context` or the first response. Delayed
turn context preserves this same start time. For a fresh wrapped launch, ACC
can bind the conversation during that first scan when the selected account,
launch time and opening prompt or native goal identify exactly one launch.
The elapsed timer and workflow then start from the native event even if the
background session-ID capture is still pending. Commentary,
tool output, quiet periods, and queued drafts keep a confirmed turn RUNNING
with the same timer. Tracker recovery restores the native turn's original
start without replaying old prompts or announcements; reopening a historical
unfinished conversation alone does not restart its timer. Rollout copies in
another account's directory cannot fall back to matching by project, even if
an older tracker cached a binding for that copy.

For Grok, the `agent-command-center` tracker reads the exact runtime session's
active `goal/state.json` under its native home. The displayed goal timer starts
at that goal's `created_at`, so subagent stages, later monitoring observations,
and tracker restarts preserve the full goal duration. `GROK_HOME` in the session
environment takes precedence over its `CODEX_HOME`; otherwise ACC uses the
native Grok home. Inactive or unreadable goals keep the existing task-clock
fallback, and a goal alone cannot activate an idle terminal. Workflow estimates
continue to use the separate task clock. No new command or setting is required.

Account quota polling preserves a conversation's confirmed native turn and
original start time. A working native turn stays RUNNING even if the account
poller reports exhausted quota; a visible provider error or auto-continue
countdown still publishes RATE and pauses its displayed run timer. Work can
resume under the same native turn without another task-start event. On upgrade,
the tracker rechecks previously bound conversations once to recover turns that
older quota polling incorrectly ended, while respecting native completion and
abort records. `agent-command-center watch-sessions-once` scans and publishes
this state; `agent-command-center status` shows tracked active turns.
The saved detection checks and isolated runner are documented in
[tests/running_instance_detection_coverage.md](../tests/running_instance_detection_coverage.md).

For every harness, including Grok and Claude, typing an unsent follow-up while
a task runs keeps RUNNING and its original timer. After a confirmed task end,
that text becomes DRAFT and the run timer stops. A leftover spinner frame
cannot hide this draft. A Codex follow-up requires its own task-start event.

Only text you typed counts as a draft. Autocomplete suggestions and placeholder
hints, which agent consoles show as faint text in the input box, do not. If you
accept a suggestion into the input box, it becomes a draft. Three animated typing
dots mark a draft beside the terminal's window ID and above its taskbar
progress bar.

A current `Conversation interrupted` banner publishes `INTERRUPTED` in red
(`#ef4444`) across CLI status outlines, the taskbar badge and progress bar, and
Notes badges, with the run clock stopped and no completion glow. The detector
recognizes Codex's 5h/weekly quota, shortcuts and warning footers, so they cannot
hide the current banner. Unsent composer text and completion receipts do not
clear interruption. A matched native `turn_aborted` event keeps this stopped
state even when the pane capture fails or the banner is hidden. Only a newer
accepted task start releases that native interruption; pane-only banners also
become historical after resumed assistant output. The tracker and publisher
share the same hook-aware session owner, so a discovered process cannot replace
its native lifecycle record after restoration. Selected interrupted terminals
keep a visible red inner border alongside the teal focus indicator. Account
quotas and retry countdowns cannot replace the interrupted phase.

The monitor announces each interrupted turn through `agent-tts`, naming its
model, project and workspace: “GPT 6 point 1 Sol. Project Agent command center
was interrupted. Work has stopped.” It uses the session's configured voice.
Repeated captures, quota notices and tracker restarts do not repeat the same
announcement; a later interrupted turn rearms it even if no resumed frame was
sampled. Missing or failed speech delivery remains eligible for retry. A delayed
completion hook cannot announce an aborted turn as finished. Interruption speech
respects the global mute setting; `acc silent off` restores audible alerts.

Codex/CX completion speech waits while the conversation's native goal is active.
A Stop hook can end an intermediate turn before the next automatic goal turn;
`agent-command-center turn-complete --token RUN_ID --turn-id TURN_ID` suppresses
finish speech and workflow completion during that gap. Direct hook announcements
through `agent-command-center announce --event finish --voice VOICE --codex-home HOME
--feature-key SESSION_KEY` use the same goal check. The check follows the exact
thread and selected account, including after CX account switching. Suppressed
hooks leave completion deduplication available for the final turn. “All agents
finished” also stays silent between active-goal turns. Paused, completed and
missing goals retain normal turn-completion behavior.

## Monitor tracked sessions

`agent-command-center monitor` continuously tracks these sessions;
`agent-command-center watch-sessions-once` runs one scan and publishes status.
A fresh Codex window shows `INIT` in muted blue-gray (`#7f8ea3`) until its
native task-start event arrives. Blank panes, startup repaints and unconfirmed
spinner frames keep this state without starting a timer or signaling completion.
The task-start event switches the display to its run timer; confirmed finishes
retain `DONE`. Restored completion footers, drafts and blocked states keep their
normal status. The focused window continues to use its teal selection outline.
The saved startup regressions and runner are listed in
[tests/startup_init_coverage.md](../tests/startup_init_coverage.md).
While that exact Codex thread has an active goal in its selected account, the
elapsed display uses the goal's recorded active runtime across Working turns
and turns purple. Time while the computer is off is excluded. When native
accounting is unavailable, the display falls back to the current task clock.
Paused and completed goals use the current task's normal yellow timer. An active goal alone cannot activate an idle project. ACC publishes
one display start (`run_started_at`) to terminal banners, Linux Keyboard Workflows and
the optional taskbar model status menu, while `task_started_at` preserves the
turn clock for workflow estimates. Active window outlines stay yellow. Active
labels always show elapsed time; older payloads with an unknown start show
`--:--` instead of the lifecycle word RUNNING. Claude sessions use their visible
`/goal active` status for the same color, either on its own line or at the end
of a custom statusline row below the input box.
The taskbar model menu and `acc model-status` show dotted versions such as
`GPT-6.2 Sol`, including for previously tracked sessions. ACC's start, finish, and
voice announcements pronounce numeric dots as “point”.
Live spinner detection trims unused trailing tmux screen rows before reading
the last 15 footer lines. Compact Grok displays remain RUNNING while thinking,
calling tools, or waiting for a subagent, even in tall terminal windows. This
keeps the taskbar running count and shared elapsed timer active during quiet
work. Interior blank rows and the bounded footer window are preserved so old
transcript markers do not become current run evidence.

A Claude session also stays RUNNING while it shows `Waiting for N background
agents to finish`, even though its own turn has ended and its Stop hook has
fired. Text typed into the prompt box does not change this. The agent list below
the prompt box is not counted toward the 15 footer lines, so any number of agents
can be listed.

## Quota colors and account labels

**Quota colors.** ACC reserves pink (`#f472b6`) taskbar quota badges and
terminal borders for confirmed exhaustion across the window’s provider.
For Codex, every registered login must have an exhausted quota window or a
credit block. A missing or stale reading, a weekly reserve, or a fraction of
quota remaining cannot establish exhaustion. A single-login provider such
as Vibe is checked independently. Antigravity uses the selected model’s pool.

The account label and spoken alert still identify the affected login.
ACC keeps the internal `RATE` event for account limits, provider errors and
auto-continue retries. While another login has quota, idle windows keep
their ordinary phase. A pending retry displays `WAITING` and keeps its
countdown. A model-capacity error alone also displays `WAITING`.
Finished tasks keep `DONE` and ordinary stops keep `STOPPED`.

The saved reset deadline expires even when a detached pane freezes its
countdown. An idle expired wait becomes `DONE`, while a resumed turn returns
to its normal lifecycle state. The next submitted turn starts a fresh timer
after quota is available again. If its start timestamp is missing, the
provisional clock supplies time until the advancing `Working` counter recovers it.

A conversation bound to a native turn id ends on `Stop`, `task_complete`, or
`turn_aborted`; an old "Worked for" footer cannot end that active turn. Without
native turn evidence, the published phase can still become DONE from a final
"Worked for" footer when the Stop hook was missed, including restored footers
with a date such as `Sep 27 at 10:39 AM`.
Browsing older messages in a completed session keeps it DONE even when the
viewport changes; a tracked active turn continues to show RUNNING.
A freshly submitted turn still stays RUNNING while its new footer
appears. Completed turn events also clear older attention pulses, and Codex's
right-aligned warning count is treated as status chrome so it cannot make a
finished pane look active.

Codex launchers (`codex`, `codex1`–`codex9`, and the `ca`/`cx`/`cr`/`cac` families)
default to `tui.terminal_resize_reflow_max_rows=2147483647`, matching tmux's
maximum. A positive budget also lets Codex fetch older history pages automatically
(`0` disables that refill). Resume and resize retain history instead of a short
tail and an
“Earlier messages are available” banner. Explicit `-c` arguments still override
the default. Install with `bash install.sh --select codex_wrapper`. Already
running Codex processes pick this up on their next normal resume; use Ctrl+T
inside Codex to read their full transcript meanwhile. This does not recreate
deleted transcripts or expand tool output that the provider itself abbreviated.

## Terminal history and diagnostics

ACC sets tmux history to its maximum supported value, 2,147,483,647 lines,
before creating each agent pane. The limit is capacity, not preallocated memory;
actual memory use grows with retained output. Existing panes keep the capacity
assigned when they were created, and discarded rows cannot be recovered from tmux.

Background diagnostics use a separate memory policy. The ACC `monitor` and
Linux Keyboard Workflows `app` keep 2,000 lines in tmux while the shared
`tmux-background-output` recorder saves recent console output in bounded
compressed disk archives. Agent conversation panes retain their maximum history
limit. Before a background reload, the recorder saves the existing visible
screen and scrollback; startup after login applies the same policy. Archives
are private and rotate at 8 MiB per file. Each diagnostic directory retains the
newest output within 256 MiB, 64 files and seven days; older diagnostics expire
automatically. Busy monitors can fill the budget before seven days. Existing
oversized archives retain their newest complete gzip members from the final
8 MiB. Snapshot and live-output files can overlap around a reload.

`agent-command-center monitor` displays the session dashboard once per scan.
Its internal Python, worker-thread and child-process stdout goes to the null
device. The monitor suppresses routine Python and native status traces before they reach tmux. The dashboard uses a
preserved console stream. Log records, reported failures, worker crashes and
child-process stderr remain visible. This prevents repeated state and prompt dumps from saturating
the shared tmux server and delaying typing in agent panes. Automatic runtime
reloads preserve the dashboard console too. Other ACC commands keep their
normal output. The monitor takes no operands.

After updating the installed tracker, apply this behavior without interrupting
agent sessions:

```sh
systemctl --user restart agent-command-center-tmux.service
systemctl --user is-active agent-command-center-tmux.service
```

ACC archives are under `$ACC_TRACKER_STATE_DIR/scrollback/monitor`
(default `~/.local/state/codex-agent-tracker/scrollback/monitor`). Read the complete
retained dashboard and stderr output in a scrollable viewer:

```sh
gzip -cd ~/.local/state/codex-agent-tracker/scrollback/monitor/*.gz | less -R
```

The installer copies this shared helper from `linux_installation_scripts_functions`
into `~/.local/bin/tmux-background-output`. Its `start --target SESSION:WINDOW
--archive-dir DIR [--cwd DIR] -- COMMAND...` command manages dedicated background
windows; `record --file FILE` records raw stdin bytes for tmux's output pipe.
`prune --archive-dir DIR` immediately applies retention to recorder-owned
archives without altering running tmux panes:

```sh
tmux-background-output prune --archive-dir ~/.local/state/codex-agent-tracker/scrollback/monitor
```
Conversation launch/resume commands remain owned by the ACC dispatcher.

The shared launch/resume boundary also configures Local/Qwen, API, OpenRouter,
and NVIDIA Codex with the same maximum replay budget. Grok defaults to its native
scrollback renderer (`--minimal --no-alt-screen`); Claude uses its classic terminal renderer
with virtual scrolling disabled; OpenCode uses its normal full-screen v2 TUI (`--standalone --auto`)
with model/variant selection via `OPENCODE_CONFIG_CONTENT`. These native modes change the screen layout so terminal/tmux scrolling can
retain the output. Cline already defaults to console output. Explicit renderer
flags, Claude renderer environment overrides, and headless OpenCode subcommands
are preserved. Deploy with `bash install.sh --select agent_tracker`; running
harnesses adopt these startup defaults on their next normal launch/resume.
Provider-internal collapsed tool output and model context compaction are separate
from terminal retention; their saved transcripts remain the source for details.
