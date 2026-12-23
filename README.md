# Agent Command Center — Linux coding-agent workspace

This repository is part of [Mt_stack](https://github.com/mikaeltorni/mt_stack), a collection of independent Linux setup projects.

[![Last commit](https://img.shields.io/github/last-commit/mikaeltorni/linux_agent_command_center)](https://github.com/mikaeltorni/linux_agent_command_center/commits/master)
[![Commit activity](https://img.shields.io/github/commit-activity/m/mikaeltorni/linux_agent_command_center)](https://github.com/mikaeltorni/linux_agent_command_center/graphs/commit-activity)
[![Issues](https://img.shields.io/github/issues/mikaeltorni/linux_agent_command_center)](https://github.com/mikaeltorni/linux_agent_command_center/issues)

ACC reads Codex usage and local commits through the [Linux Codex Token Counter Dependency](https://github.com/mikaeltorni/linux_codex_token_counter_dep)
in the tracker runtime. The installer reuses collectors that provide both queries
and upgrades older token-only installations.
On a clean install it installs only the collector's `token_counter` component
through the dependency's installer. A sibling checkout, a checkout in
`~/projects`, or `CODEX_TOKEN_COUNTER_DIR` works offline. An authorized
clone is available once the dependency repository is published. ACC discovers
numbered Codex homes and retains their totals with other provider usage.
Tests find the dependency checkout in the same places: `CODEX_TOKEN_COUNTER_DIR`,
a sibling checkout, then `~/projects`. Run them with `.venv/bin/python -m pytest -q`.
The Kitty logo artwork tests render with `/usr/bin/python3` and are skipped when
it lacks `python3-gi` or `librsvg2-common`.

Agent Command Center is a Linux coding-agent workspace for launching, tracking, and resuming tmux sessions across projects and providers.

The Mt_stack workstation profile prepares [Linux CLI Setup](https://github.com/mikaeltorni/linux_codex_claude_code_setup)
and installs tmux if the tracker needs it. Speech is available through the
optional [TTS Announcements](https://github.com/mikaeltorni/linux_codex_claude_code_tts_announcements) integration.

[Installation](#installation) · [Session commands](#usage) · [Configuration](#configuration) · [FAQ](#frequently-asked-questions) · [License and disclaimer](#disclaimer)

## Currently supported harnesses

The harness instances that are currently maintained and actively tested are
**Claude Code**, **Codex**, **Google Antigravity**, **Mistral Vibe**, and
**OpenCode**.

Contributions are always welcome to broaden this support further.

Other harnesses (such as Grok, Qwen/Local, OpenRouter, NVIDIA, Cline, and API)
are still implemented in the codebase, but they are outdated and might not work
properly: the author does not currently have subscriptions for them, so they
cannot be verified and maintained.

## Linux coding-agent workspace features

- Launch providers such as Codex CLI, Claude Code, Cline and OpenCode through
  project-aware commands.
- Follow active sessions in a tmux monitor, with optional GNOME and Kitty status
  displays.
- Reopen tracked sessions from the session list and resume work in the same project.

```mermaid
flowchart LR
    accTitle: ACC session lifecycle
    accDescr: A project launcher starts a native coding agent in tmux. ACC tracks the session in the monitor and lets the user reopen it later.
    A["Launch an agent from a project"] --> B["Track the tmux session"]
    B --> C["List and reopen a saved session"]
```

## Inspect the coding-agent installer

Clone Agent Command Center and list its installer components:

```bash
git clone https://github.com/mikaeltorni/linux_agent_command_center.git
cd linux_agent_command_center
bash install.sh --list-components
```

The component list identifies session tracking, command wrappers, and optional
integrations. The [Linux CLI Setup installer](https://github.com/mikaeltorni/linux_codex_claude_code_setup)
owns installation of the native provider CLIs.

The `qwen3_8_27b_model` component is optional and off by default. Select it with
`bash install.sh --select qwen3_8_27b_model`, or enable it in the standalone or
master component menu. It delegates Qwen3.8-27B model installation to
`linux_lmstudio_local_agents`, where the model is also not installed or loaded
at startup by default. In the model configurator, press `A` to add Hugging Face
URLs or `owner/model@quant` entries. Model downloads and runtime
group/environment behavior remain centralized in the owner repository. A
standalone ACC checkout clones that public owner on first model
configuration/install when no sibling checkout exists. This component controls
the LM Studio model; the separate Qwen Codex CLI harness remains available.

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
[tests/running_instance_detection_coverage.md](tests/running_instance_detection_coverage.md).

For every harness, including Grok and Claude, typing an unsent follow-up while
a task runs keeps RUNNING and its original timer. After a confirmed task end,
that text becomes DRAFT and the run timer stops. A leftover spinner frame
cannot hide this draft. A Codex follow-up requires its own task-start event.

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

`agent-command-center monitor` continuously tracks these sessions;
`agent-command-center watch-sessions-once` runs one scan and publishes status.
A fresh Codex window shows `INIT` in muted blue-gray (`#7f8ea3`) until its
native task-start event arrives. Blank panes, startup repaints and unconfirmed
spinner frames keep this state without starting a timer or signaling completion.
The task-start event switches the display to its run timer; confirmed finishes
retain `DONE`. Restored completion footers, drafts and blocked states keep their
normal status. The focused window continues to use its teal selection outline.
The saved startup regressions and runner are listed in
[tests/startup_init_coverage.md](tests/startup_init_coverage.md).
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
device; the dashboard uses a preserved console stream, and stderr warnings
remain visible. This prevents repeated state and prompt dumps from saturating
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

## Requirements

- **Tested on:** Ubuntu 24.04.5 LTS (x86_64) with GNOME Shell 46 on X11 — the workstation VM used for verification.
- Ubuntu 24.04 LTS with GNOME, tmux, Python >= 3.12 (`pyproject.toml`), and a systemd user session

## Repository dependencies

### Claude authentication persistence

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
does not exist.

Agent Command Center installs and runs **standalone**; the sibling repositories
below only enhance it and never block installation when absent.

- **Installer support:** the maintained MIT library is included in
  `.installer-support/`, with its license and verifiable source manifest.
  Framework discovery works offline without a private checkout or credentials.
- **Required setup preflight:**
  [`linux_codex_claude_code_setup`](https://github.com/mikaeltorni/linux_codex_claude_code_setup) —
  cloned and installed before any ACC component; it owns all three CLIs and consumes
  the content-only `programming_prompts` marketplaces. ACC excludes that
  installer's `Models` section so it cannot override model choices made in the
  Codex/Claude/Cline setup menu.
- **Optional integration:**
  [`linux_kitty_terminal_description`](https://github.com/mikaeltorni/linux_kitty_terminal_description) —
  when present, ACC transfers its `OPENROUTER_API_KEY` and wires Kitty
  prompt-title summaries.
- **Speech engine (optional, opt-in):**
  [`linux_codex_claude_code_tts_announcements`](https://github.com/mikaeltorni/linux_codex_claude_code_tts_announcements) —
  ships the standalone `agent-tts` engine the tracker delegates *all* speech to.
  ACC installs it through its optional `tts_announcements` component; when the
  engine is absent the tracker stays fully functional but silent, so TTS is a
  soft dependency, never a hard one. (That repository's notify *hooks* in turn
  call back into `codex-agent-tracker` for announcement orchestration.)
- **Window focus indicator (required for the teal selection outline):**
  `linux_window_selection_indicator` installs a lightweight GNOME Shell
  extension that highlights the focused application window, whether it is an
  ACC terminal, browser, editor, or another normal window. The master setup
  chain now clones and installs this repository directly; ACC retains its
  standalone dependency install for users who run ACC by itself. Its installer
  owns the extension and ACC retains all agent state and colored Kitty outlines.
  The currently focused in-progress Kitty window uses the same teal for its ACC
  border; other agent terminals retain their phase or rate-limit colors. The
  selector reads GNOME focus directly and never enters Linux Keyboard Workflows's note
  display or ACC's agent-status payload.

See the [MT Stack linked projects](https://github.com/mikaeltorni/mt_stack#linked-public-projects) for the other workstation components.

## Technology Stack

- Bash for setup, systemd user-service generation, and wrapper entrypoints.
- Python 3.12+ for tracker state, prompt activation, wrapper generation, model catalogs, and notifications.
- tmux for the live monitor and Local queue worker.
- systemd user services for persistent startup.
- LM Studio CLI integration for Local model service startup and throughput stats.

## Project Structure

```text
linux_agent_command_center/
├── configs/
│   └── lmstudio/                  # LM Studio defaults, boot assets, and service docs
├── lib/
│   ├── codex_agent_tracker.sh      # Shared setup helper used by standalone and installation_scripts
│   ├── codex_main_runtime.sh       # Reuses the local fork main binary for NVIDIA
│   ├── pxpipe_proxy.sh              # Optional Claude token-saving proxy component
│   ├── qwen_terminal.sh            # Qwen terminal restoration and follow-up input helpers
│   └── qwen_codex.sh               # Qwen/Codex wrapper installation and model catalog helpers
├── scripts/
│   ├── codex-agent-tracker         # Main tracker CLI
│   ├── agent-command-center        # Thin command wrapper for codex-agent-tracker
│   ├── programming_prompts.py    # per-harness native prompt lifecycle
│   ├── agent_model_catalog.py      # Codex and Claude model flags
│   ├── acc_help.py                 # `acc help` complete parameter reference
│   ├── install_standalone.sh       # Standalone installer entrypoint
│   ├── generate_model_catalog.py
│   └── wrapper_template.py
├── tests/
│   └── test_*.py
├── utilities/
│   └── nuke_codex.sh       # Complete Codex removal utility
├── AGENTS.md
└── README.md
```

## Installation

ACC is developed for Ubuntu 24.04 LTS with GNOME. The tracker uses tmux and the
desktop menus use the distribution's Python and GTK bindings. Window placement
and focus features depend on the GNOME session and the linked desktop helpers.

### Google Antigravity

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

Press Alt+F1 in Kitty for active harness flags and the reasoning guide, or run
`acc help active` in a terminal. Ctrl+F1 opens the general command reference.
Run
`acc pp enable --aa --v2 --skill NAME` for additional Programming Prompts skills.
ACC installs a named lifecycle hook group on first tracked launch and supplies
the status-line command with a launch-local settings override. Antigravity's
cumulative input and output token counters feed ACC usage totals. Agent time uses
native invocation and stop events and excludes permission-review waits when
Antigravity reports them. This telemetry applies to tracked interactive runs.

### Via Mt_stack

From a Mt_stack checkout with ACC support in the workstation profile, preview
the selection and then apply it as the desktop user:

```bash
bash install.sh --workstation --fetch --select linux_agent_command_center --dry-run
bash install.sh --workstation --fetch --select linux_agent_command_center
```

With the public project checkouts already in place, use `--offline` instead of `--fetch`. Use the same
`--projects-dir` value for both commands if you keep the checkouts in a custom
directory. Workstation profiles with dependency staging prepare Linux CLI
Setup, the window selection indicator, and Programming Prompts. With an
earlier profile, place those three checkouts alongside ACC under the same
projects directory before applying the selection. The workstation profile
with Node.js dependency routing supplies Node.js 22 and npm through Linux
Installations Setup before it runs ACC. With an earlier profile, prepare
the runtime as described below.

### Standalone Install

ACC launches, tracks, resumes, and transfers sessions independently of Phrase
Automation. Notes integration is available when Linux Keyboard Workflows is installed.
The default CLI setup requires Node.js 22 and npm for Cline. Check the active
runtime with `node --version` and `npm --version`. If needed, use the
`nodejs` component in your [Linux Installations Setup checkout](https://github.com/mikaeltorni/linux_installations_setup)
with `sudo bash ~/projects/linux_installations_setup/install.sh --select nodejs`.
The native installers need network access for missing packages and sources.

For a direct install, prepare the CLI setup, focused-window indicator and
Programming Prompts checkouts first. These examples use the default
`~/projects` location.

```bash
mkdir -p ~/projects
git clone https://github.com/mikaeltorni/linux_codex_claude_code_setup.git ~/projects/linux_codex_claude_code_setup
git clone https://github.com/mikaeltorni/linux_window_selection_indicator.git ~/projects/linux_window_selection_indicator
git clone https://github.com/mikaeltorni/programming_prompts.git ~/projects/programming_prompts
git clone https://github.com/mikaeltorni/linux_agent_command_center.git ~/projects/linux_agent_command_center
cd ~/projects/linux_agent_command_center
bash install.sh --list-components
bash install.sh --default
"$HOME/.local/bin/agent-command-center" help
"$HOME/.local/bin/agent-command-center" sessions list
```

ACC looks for these three owners alongside its checkout, then falls back to
`~/projects`. To use different locations, set `CODEX_CLAUDE_SETUP_DIR`,
`WINDOW_SELECTION_INDICATOR_DIR`, and `PROGRAMMING_PROMPTS_DIR` to their paths.
Open a new shell after install to use the `acc` shortcut.

The installer checks for `python3`, `python3-gi`, and
`gir1.2-gtk-3.0` for the desktop transfer menu and prompt history. ACC uses
the distribution's Python to load those GTK bindings, including when a hotkey
comes from Linux Keyboard Workflows's virtual environment. An unprivileged install
reports the package command if any of the system packages are missing.

The standalone installer:

- Reuses the enabled focus outline when available. Otherwise, it delegates
  installation of the `outline` component to the window selection indicator.
- Clones and runs `linux_codex_claude_code_setup` first, installing Codex,
  Claude Code, and its other configured components. The general programming
  prompt is excluded from this automatic preflight. The standalone installer
  builds the local Codex fork's committed `main` revision and installs the
  same CLI and code-mode host into Qwen, OpenRouter, and NVIDIA prefixes. Build progress
  is shown when the fork revision changes.
- Installs runtime packages including `tmux`, `ffmpeg`, `xdotool`, and
  `libglib2.0-bin` (which provides `gdbus` for monitor routing).
- Copies `codex-agent-tracker`, `agent-command-center`, `programming_prompts.py`,
  `agent_model_catalog.py`, `acc_help.py`, and tracker helper modules to
  `~/.local/bin`. (OpenRouter summarization is no longer bundled here — it lives
  in `linux_kitty_terminal_description` and is reached through its CLI.)
- Installs the linked [`linux_kitty_terminal_description`](https://github.com/mikaeltorni/linux_kitty_terminal_description) repository through its recommended (default-on) `kitty_titles` component — cloning it on demand into `~/projects/linux_kitty_terminal_description` and transferring `OPENROUTER_API_KEY` from this repo's `.env` into that tool's private env file when present. Both the component and the OpenRouter key are **optional**: without `OPENROUTER_API_KEY`, ACC makes no OpenRouter API calls, skips AI naming and categorization, names sessions with the agent kind (such as `(codex)` or `(claude)`), and keeps the taskbar logo in its default white color.
- Creates `agent-command-center-tmux.service` as a systemd user service.
- Optional graphical-login startup for `acc s` is off by default. Select
  `bash install.sh --select agent_tracker,rate_limit_startup` to install and
  enable `acc-rate-limit-startup.service`; it runs the account and harness
  refresh from the ACC checkout after the graphical session starts.
- Enables `acc-harness-refresh.service`, a non-destructive boot refresh that
  regenerates every installed ACC front-end and provider launcher from the
  current checkout before the monitor starts. This keeps generated commands
  such as `oa` synchronized after updates and reboots. The monitor waits for
  this refresh, so it copies sibling modules in one step, reloads systemd at
  most once, and leaves units that are already enabled and running alone.
  NVIDIA's login refresh regenerates configuration and launchers using the
  installed runtime; native Codex builds remain part of explicit installation.
  Run `bash install.sh --refresh-harnesses` to apply this refresh manually,
  followed by `systemctl --user restart agent-command-center-tmux.service` to
  reload the monitor and overlays.
- For unexpected terminal closures, check the kernel journal for OOM kills of
  the shared tmux server. Background diagnostic panes can consume gigabytes
  under unlimited history. See the [7 October closure investigation](docs/terminal-closures-2026-10-07.md)
  for preserved evidence, overlay recovery, and the limits of the current
  background-buffer mitigation.
- Adds shell helpers: `ca`, `cap`, `cca`, `cla`, `qa`, `oa`, `na`, `cr`, `ccr`, `clr`,
  `qr`, `nr`, `cac`, `ccc`, `clac`, `qac`, `fr`, and `acc`.
- Installs the isolated **OpenRouter Codex** launchers `oa` (tracking-aware,
  with the reserved energetic-female voice and follow-up) and `openr` (plain,
  un-tracked). Both
  point an isolated `~/.codex-openrouter` Codex home at the OpenRouter HTTP API
  with a configurable model (`OPENROUTER_CODEX_MODEL`, default
  `stealth/ox-alpha`) and read `OPENROUTER_API_KEY` from the primary checkout's
  `.env` (the same key file `kitty_titles` consumes) or the environment. The
  installer prints a note reminding you to add `OPENROUTER_API_KEY` to that
  `.env` before the agent can reach OpenRouter.

  Credential paths baked into generated launchers always resolve to the
  **primary checkout** via `lib/repo_paths.sh`, even when `install.sh` runs from
  a linked task worktree. Without that, removing the worktree left `oa`/`na`
  failing with `OPENROUTER_API_KEY is not set`. Override per run with
  `OPENROUTER_CODEX_ENV_FILE` / `NVIDIA_CODEX_ENV_FILE`.
- Installs the isolated **NVIDIA Codex** launchers, modeled exactly on the
  OpenRouter ones: `na` (tracking-aware front-end, start), `nr` (resume the most
  recent NVIDIA session), `nvidia` (the primary tracked launcher `na`/`nr` route
  through — analogous to `codex`), and `nvi` (plain, un-tracked). All point an
  isolated `~/.codex-nvidia` Codex home at the NVIDIA build HTTP API
  (`https://integrate.api.nvidia.com/v1`, OpenAI-compatible) with a configurable
  model (`NVIDIA_CODEX_MODEL`, default `deepseek-ai/deepseek-v4-pro`) and read `NVIDIA_API_KEY`
  from this repo's `.env` or the environment. The installer prints a note
  reminding you to add `NVIDIA_API_KEY` to that `.env` before the agent can reach
  NVIDIA.
  - **Responses→Chat proxy**: recent Codex (>= 0.116) dropped `wire_api = "chat"`
    and speaks only the OpenAI *Responses* API, while the NVIDIA build endpoint
    speaks only *Chat Completions* (`/v1/responses` returns 404). So the NVIDIA
    config points at a small local translating proxy
    (`scripts/nvidia_responses_proxy.py`, run as the `nvidia-responses-proxy`
    systemd **user** service on `127.0.0.1:11435`, dependency-free stdlib) with
    `wire_api = "responses"`; the proxy converts each request to Chat Completions
    against the real NVIDIA endpoint and streams the responses back. The `na`/`nvi`
    launchers start the service on demand if it is not already running.
- Writes `~/.config/codex-agent-tracker/env` and appends a `.bashrc` source hook.
- Removes retired `codex1..codex10` and `qwen1..qwen10` wrappers, and generates optional numbered API wrappers `api1..api10`.
- Installs the linked [`linux_codex_claude_code_tts_announcements`](https://github.com/mikaeltorni/linux_codex_claude_code_tts_announcements) repository through its optional `tts_announcements` component (off until selected), providing the `agent-tts` speech engine the tracker delegates to plus the notify hooks.

### Optional OpenRouter setup

An OpenRouter API key (`OPENROUTER_API_KEY`) is **optional**. It enables:

- AI window and session naming (`kitty_titles` / `linux_kitty_terminal_description`)
- Automatic task categorization and category-colored taskbar logos / idle clocks
- Workflow code-action summaries
- The optional `oa` / `openr` OpenRouter Codex agent

If you do not want to configure or pay for OpenRouter, leave `OPENROUTER_API_KEY`
unset (or skip creating `.env`):

- ACC checks `.env` on every window-naming attempt and skips all OpenRouter API
  calls and helper subprocesses when no key is configured, avoiding extra
  overhead.
- Window naming and task categorization are disabled.
- Sessions and windows are named with the agent kind (for example `(codex)` or
  `(claude)`).
- No task category is stored, so the taskbar provider logo stays in its default
  white color.

You can add (or remove) the key at any time without reinstalling or restarting
ACC:

```bash
install -m 0600 /dev/null ~/projects/linux_agent_command_center/.env
printf 'OPENROUTER_API_KEY=sk-or-your-key-here\n' >> ~/projects/linux_agent_command_center/.env
```

Replace the path above with your primary ACC checkout path if cloned elsewhere.
`.env` is listed in `.gitignore` and must stay private outside version control.
As soon as `OPENROUTER_API_KEY` is present in `.env`, the next window-naming
attempt picks it up automatically.

TTS can be selected in the installer menu or installed explicitly:

```bash
bash install.sh --select tts_announcements
bash install.sh --configure-component tts_announcements  # terminal voice picker
bash install.sh --uninstall tts_announcements             # disable managed hooks
```

The configuration action detects installed harnesses and opens the standalone
TTS owner's arrow-key voice picker. Its editable `TTS_VOICES` array lives near
the top of that repository's `install.sh`; saved per-family choices live in
`~/.config/agent-tts/voices.json`. Ordinary installation calls the owner with
`--prepare-speech`, installing the speech owner's hash-locked CPU runtime and
verified Kokoro model/voice assets before reusing choices without prompting.
On Ubuntu, missing `ffmpeg` or `libportaudio2` is reported as a separate
`sudo apt-get install -y ffmpeg libportaudio2` step; user-level setup never
runs sudo for those packages. The existing
`ACC_INSTALL_TTS_ANNOUNCEMENTS=1` environment opt-in remains
supported. No existing voice fallback is changed when no choice has been saved.

ACC keeps its existing tracking, title updates, task summaries, lifecycle
ownership, mute/speed/volume settings, and duplicate-announcement handling.
When its tracker executable is absent, standalone notify hooks can call the
same `agent-tts` engine directly. An installed tracker failure does not replay
speech through that fallback. The fast `tts-reconcile` path continues to reuse
the prepared runtime without builds or downloads.

Once TTS integration is enabled, every `acc ca instance create` and installed
harness refresh runs `tts-reconcile`. This replaces duplicate managed entries
and preserves user hooks, saved voices and event settings. Existing Codex
accounts, Local/Qwen, API, OpenRouter and NVIDIA homes receive start, finish
and attention hooks. Claude Code, Cline and Grok use their own configuration.
Removing the optional component disables reconciliation and removes managed
TTS hooks. ACC installs a separate OpenCode lifecycle plugin as part of the
tracker so tracked OpenCode turns also use the shared speech engine.

The standalone installer delegates Codex and Claude Code to their standalone
setup repository. LM Studio serving and Local/Qwen remain separate ACC
components.

Local/Qwen wrappers use Codex's profile-file layout. The shared config lives in
`~/.codex-qwen/config.toml`, while the `qwen` profile passed by `--profile qwen`
lives in `~/.codex-qwen/qwen.config.toml`.
The Local/Qwen profile disables Codex's `multi_agent`, `apps`, and
`enable_mcp_apps` features because LM Studio's Responses endpoint rejects those
custom tool types with `tools.N.type`.
The installer uses `high` reasoning effort for this local Qwen profile so
short commands do not get stuck on underpowered reasoning defaults.

## Usage

Every flag, harness, model, runtime, management command, and environment
variable is printed by the built-in reference:

```bash
acc help              # complete parameter reference
acc help overview     # compact reference for currently verified harnesses
acc help ca           # narrow it to one command
acc help claude       # narrow it to one runtime
acc help dws          # default workspace: query, set, range, and environment override
acc help ws           # current repository: query, assign, clear, and registration prerequisite
acc kitty-guide --pid PID       # compact models/efforts/options tooltip for a Kitty console prompt
acc kitty-guide --command cx1   # compact tooltip for one launcher command from live configuration
acc help projects     # list/add usage, path default, name/label/color options, and examples
```

Top-level `acc` subcommands (full operand lists via `acc help <command>`):

| Command | Purpose |
| --- | --- |
| `sessions browse` / `sessions list` / `sessions attach` / `sessions rename` | List, browse, attach to, or rename wrapped agent tmux sessions. |
| `sessions worktrees` / `sessions reload` / `sessions prune` / `sessions prune-greeting` | Linked-worktree listing, session reload, and session pruning. |
| `w` | Window-id readiness probe (exit 0 when the given CLI window ids are done). |
| `projects` | List/add registered project usage with name/label/color options. |
| `ws` / `dws` | Current-repository workspace assignment / default-workspace query and override. |
| `transfer` / `transfer-menu` / `transfer-window` / `transfer-stopped` / `copy-window` / `close-transfer-source` | Session and window transfer workflows between agents. |
| `prompt-history` | Popup with this ACC session's conversation history. |
| `status` / `monitor` / `watch-sessions-once` | Tracker status, continuous monitoring, one-shot session watch. |
| `model-status` / `record-model` | Model status readout; persist an observed model for a pane. |
| `voice` / `announce` / `clarify` / `title` / `silent` / `speed` / `volume` | TTS announcements, prompt summarization/title, mute and playback controls. |
| `pp` / `configure` (alias `config`) | Programming-prompts enable/disable/report and the prompt-version menu. |
| `request-shutdown` (`rs`) / `cancel-shutdown` / `reset` | Idle-agent shutdown request/cancel and tracker reset. |
| `queue` / `queue-worker` / `retry` / `cancel` / `clear-done` / `latest-session-id` / `set-child-pid` / `turn-start` / `turn-input` / `turn-complete` | Queue and turn lifecycle (mostly internal hooks). |
| `lmstudio-log` / `lmstudio-status` | LM Studio log/status inspection. |
| `sg` | Repository supergoal web search. |
| `help` | Complete parameter reference. |

The launcher wrappers (`ca`/`cx`, `aa`/`ag`, `va`/`vx`, `oa`, `na`/`nr`, `cca`, `cla`, `ga`/`gr`/`gra`/`cra`, `cr`/`ccr`/`ccra`/`clr`/`clra`, `qa`/`qr`/`qra`/`qac`, `cac`/`ccc`/`clac`, `gac`, `oca`/`ocr`/`ocac`, numbered `…1`–`…9` variants) are `add_help=False` agent launchers; each starts its tracked CLI in the ACC tmux session.

In Kitty, press **Ctrl+F1** (either Ctrl key) to open the compact reference in
a borderless, translucent overlay styled like Linux Keyboard Workflows, but running
independently. Use the arrow keys or Page Up/Down to scroll; press Escape or
Ctrl+F1 to close it. The `kitty_command_help` installer component installs the
shortcut; reload the Kitty configuration or start a new Kitty instance to pick
it up. The overlay uses GTK 3 and Python GI, installed with the tracker.

The compact reference reads the current `agentic-cli-status` poller snapshot
and lists only harnesses whose enabled monitor has successfully reported fresh
usage. The status bar lists individual Codex logins when authenticated and
reporting usage. Unavailable, disabled, and stale monitors are omitted; if poller state is
missing or expired the overlay reports that availability is unavailable.
Enable additional supported monitors in the status-bar installer. `acc help`
and `acc help <command>` remain complete terminal references.

Management help includes the live parser's accepted operands and nested
subcommand options, with examples where available. Use `acc projects add --help`
for argparse's registration usage alone. `AGENTS.md` requires terminal help and
saved help checks to stay current whenever the command interface changes.

### Mistral Vibe

`va` and `vx` open the native Mistral Vibe agent in the current project; run either without a prompt to complete Vibe's first-time sign-in. `va "fix the tests"` and `vx "fix the tests"` start tracked sessions with a prompt. `va1`–`va9` and `vx1`–`vx9` are numbered launch shortcuts for separate concurrent sessions using the same Vibe home and login. Use `acc sessions browse` to reopen a tracked session. Set `VIBE_HOME` to use another Vibe configuration and login, and use `--model ALIAS` or `VIBE_ACTIVE_MODEL` to select a configured model alias.

Vibe instances show their model in the AFK status and the taskbar model menu like other agents: ACC resolves it from `VIBE_ACTIVE_MODEL`/`--model` when selected, otherwise from the session transcript (`meta.json` or journal agent config) or the Vibe `active_model` default in `$VIBE_HOME/config.toml`, and maps known aliases (`-ml4`, `-53`, `-53f`) to labels such as `Mistral Large 4`. The reasoning effort is shown next to the model in the same places: ACC resolves it from a launch-time thinking override (`VIBE_MODELS__<alias>__THINKING` or `ACC_REASONING_EFFORT` in the launch environment), then the session transcript (`meta.json` config or the journal agent config's `reasoning_effort`), then the `thinking` default of the active model in `$VIBE_HOME/config.toml`.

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
| `-ml4` | Mistral Large 4 | `-l`, `-m`, `-h` |
| `-53` | GLM-5.3 (Mistral Hosted) | `-l`, `-h`, `-max` |
| `-53f` | GLM-5.3 Flash (Mistral Hosted) | `-l`, `-h`, `-max` |

For example, `va -ml4 -m "review the patch"` or `vx2 -53f -max "fix the tests"`.
The long forms are `--low`, `--medium`, `--high`, and `--max`. A thinking flag
without a model flag applies to Vibe's default model (`-ml4`), so
`va -l "fix the tests"` runs Mistral Large 4 with low thinking. To set thinking
explicitly on another model, select one of the listed models by shortcut or
native alias. Omit the thinking flag to use Vibe's configured level. These
options apply to the launch.

Attach images with `va --image /tmp/screenshot.png "what is wrong here?"` or
`vx -i "explain the copied screenshot"`. The paths are sent as `@` mentions, so
vision-capable models (`-ml4`, `-53f`) receive the images natively; `-53` is
text-only.

The installer installs Vibe through the setup repository's `vibe_cli` component. ACC registers programming skills and global instructions in Vibe's native home; `acc pp enable -v2 -va --skill testing` enables a selected catalog skill. On upgrade, the installer initializes Vibe from Codex's selected catalog skills if Vibe has no prior skill choices; subsequent Vibe selections are preserved. Vibe handles ACC's default goal mode as `Goal:` prompt text; it does not provide Codex's native persistent goal state, so ACC tracks that `Goal:` prompt as the session's active goal (goal indicator and purple run timer). `-ng` disables that prefix and `-ns` disables Vibe skill loading for the launch while leaving global `AGENTS.md` instructions in place. Vibe's session-start hook records the native conversation ID for ACC restore; main-agent turn hooks update ACC activity on each prompt and response. On a failed turn, ACC reads the latest failed turn ID from Vibe's session journal before updating activity, so a delayed notification cannot end a newer turn.

When Vibe opens its interactive question picker, ACC announces that the project
needs your input through the same speech engine as Claude Code. The announcement
plays once while the picker remains open and follows the existing TTS mute
settings. The tracker uses the asking terminal's workspace when it can resolve
it. The bottom taskbar shows the session in its **Awaiting answers** row. Click
its tile to focus the terminal and answer there.

The **Awaiting answers** row reflects Vibe's live question picker. If the turn
has ended and the workflow still has open steps, the terminal strip shows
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

### CLI window ids and `acc w`

Every outlined CLI session receives a permanent numeric id, starting at 0,
including the current window and windows whose turn has already settled.
Closing, moving, or finishing a window does not change its id or recycle it.
New sessions receive increasing ids even after 100 closed sessions; reopening
the same tracked instance keeps its original id across tracker restarts.

Allocations are cached in `cli_window_id_ledger.sqlite3` in the tracker state
directory (normally `~/.local/state/codex-agent-tracker/`). The ledger retains
closed instances independently of the current-window list in
`cli_window_ids.json`. Keep the ledger when backing up or moving tracker state;
deleting it removes the numbering history. Concurrent helpers share one
transactional allocator. Damaged storage raises an error rather than silently
reusing ids. On upgrade, currently published ids are preserved; old closed
sessions from before this change have no recoverable numeric allocation.

That id is painted as a white number immediately to the right of the identity
tag (`CX`, `GK`, and the same family), lined up with the tag and without a
black box. The separate workspace-position badge still follows window layout.
`acc w` still
waits only for windows that are in progress. Finished instances are recorded
in `ACC_CLI_WINDOW_DONE` in the tracker env file. `ACC_CLI_WINDOW_ENV_FILE`
overrides the file path.

The public entrypoint is `acc w` (`agent-command-center w`). It prints the
published details for each targeted window, including the time estimate when
one is available, waits until those instances are recorded done, and exits 0
so a chained command can run:

```bash
acc w 2,4 && next-command
acc w all
acc w WS1-8
```

`2,4` waits for display ids 2 and 4. `all` waits for every in-progress window.
`WS1-8` waits for windows on workspaces 1 through 8; workspace 1 is desktop 0,
and the end of the range can be however many workspaces exist. When no
in-progress window matches, the command prints `no instances detected that are
in progress with these ids, or at all` and exits non-zero without waiting.

```bash
ca "prompt for OpenAI Codex"  # auto-/goal; without selectors, defaults to GPT-6.3 Astra with medium reasoning
ca -sol "run with GPT-6.2 Sol"
ca -gpt-6.2-sol "run with GPT-6.2 Sol"
ca -astra "run with GPT-6.3 Astra"
ca -gpt-6.3-astra "run with GPT-6.3 Astra"
ca -62astra "run with GPT-6.2 Astra"
ca -gpt-6.2-astra "run with GPT-6.2 Astra"
ca -pers "work through the migration in Persistent mode"
ca -astra -pers "work through the migration in Persistent mode"
ca solxh "GPT-6.2 Sol with extra-high reasoning"
ca astramax "GPT-6.3 Astra with max reasoning"
ca 61solxh "legacy GPT-6.1 Sol with extra-high reasoning"
ca -61sol "run with legacy GPT-6.1 Sol"
ca -gpt-6.1-sol "run with legacy GPT-6.1 Sol (max reasoning)"
ca -6astra "run with legacy GPT-6 Astra"
ca -gpt-6-astra "run with legacy GPT-6 Astra"
# The older -gpt-6-sol spelling also selects GPT-6.1 Sol.
ca -gpt-6.1-terra "run with GPT-6.1 Terra"
ca -terra "short alias for GPT-6.1 Terra"
ca -terrah "run GPT-6.1 Terra with high reasoning"
ca -terramax "run GPT-6.1 Terra with max reasoning"
ca -gpt-6-luna "run with GPT-6 Luna (alternate model; max supported)"
ca -luna "short alias for GPT-6 Luna"
ca -6 "shortest alias for GPT-6 Astra"
ca ls                      # list supported Codex models
ca -m "prompt with medium reasoning"  # -l/-low/--low, -m/-medium/--medium, -h/-high/--high, or -xh/-xhigh/--xhigh; default: -m
ca -g "ask the repo /goal question"
ca "fix upload retries" -t "uPLOAD retry fix"  # uses "UPLOAD retry fix" as the title without AI summarization
ga --image /tmp/screenshot.png "inspect this screenshot before fixing the issue"
ca -i "inspect the image I copied"
cca "review this change"    # Opus 5.6, medium effort
cca -sonnet "review this change"  # Sonnet 5.6, medium effort
cca -opus-5 "run with Claude Opus 5"
cca -sonnet-5 "run with Claude Sonnet 5"
cca -fable-5 "run with Claude Fable 5"
cca -mythos-5 "run with Claude Mythos 5"  # Project Glasswing access required
cca ls                     # list supported Claude Code models
cca -r -g -h "keep working recursively with Claude"
cla "run this task with Cline"
ga "run with Grok 4.6 (default)"
ga -comp "run with Grok Composer 2.5"
ga -grok47 "run with Grok 4.7"
ga -grok "run with Grok 4.7 (alias)"
ga -grok46 "run with Grok 4.6 (explicit)"
ga -grok45 "run with Grok 4.5"
ga -grok-4.5 "run with Grok 4.5 (alias)"
ga ls                      # list supported Grok models
ga -g "run this task as a Grok goal"
gr                         # open Grok's interactive recent-session picker
gr grokh                   # open the same picker with high reasoning
gr "continue this work"   # continue the newest Grok session in this project
gra                        # compatibility alias for the Grok TUI session picker
gac "commit the current repository with Grok"
cla -h --model "provider/model" "run Cline with high thinking"
clr "continue the newest Cline session for this project"
clr --id SESSION_ID "continue a specific Cline session"
clac "commit the current repository with Cline"
ccr "resume the latest Claude session"
ca -sg "start editing all of the code"
agent-command-center sg mikaeltorni/linux_agent_command_center
qa "prompt for the Local/Qwen queue"
qa -g "ask the repo /goal question with Local/Qwen"
qa -sg "research the repo goal, then queue Local/Qwen"
cr "resume Codex with a follow-up"
cr -xh "resume with extra-high reasoning"
qr                         # open Qwen's full resume picker
qr -g "resume Local/Qwen with a /goal follow-up"
acc
```

Run `qwen-local --help` or `qwen-local --version` to inspect the installed
Local/Qwen CLI before selecting a model in LM Studio. Launches use the selected
LM Studio profile. For a one-off model choice, run
`qwen-local exec --model MODEL "prompt"` with an available LM Studio model.
Install models through LM Studio before launching.

Combined model/effort selectors are composed from `ModelSpec` aliases and
`ReasoningEffort` suffixes in `scripts/agent_model_catalog.py`; there is no
separate list of combined commands. Model-specific supported effort tiers
live on `ModelSpec.efforts`, with provider defaults for unspecified support.

Use a bare selector or a single-dash selector before the prompt; for example,
`ca solh "fix the bug"` or `ca -solm "fix the bug"`. Suffixes are `l`, `m`,
`h`, `xh`, `max`, and `ultra`. Separate flags such as `-sol -h` and explicit
`--model ID` still work. Conflicting effort selections are rejected. Words
after the first prompt token or `--` stay literal, except for a trailing `-t`
title on commands that generate a prompt summary.

All launch, resume, all-repository resume, and commit frontends share this
model and effort selector syntax, including numbered `caN`, `cxN`, `crN`, and
`cacN` commands. Select a model available to the runtime/provider:

| Harness | Example | Model selection |
| --- | --- | --- |
| Codex | `ca solh "task"`, `cr solm "continue"` | Codex catalog |
| Claude | `cca opush "task"`, `ccra opush` | Claude catalog |
| Grok | `ga grokm "task"`, `gr grokh` | Grok catalog |
| OpenRouter | `oa solh "task"`, `ora solm`, `oac solh` | Existing Codex-style catalog flags or explicit provider id |
| NVIDIA | `na solh "task"`, `nr solm`, `nra solm`, `nac solh` | Existing Codex-style catalog flags or explicit provider id |
| Local/Qwen | `qa localh "task"`, `qr localm "continue"` | `QWEN_CODEX_LMSTUDIO_MODEL`; explicit model/effort survives queueing |
| Cline | `cla clineh "task"`, `clr clineh`, `clra clineh` | `CLINE_MODEL` or native configured default |
| OpenCode | `oca "task"`, `oca -d\|-l\|-h\|-m "task"`, `ocr opencodemax` | Defaults to `opencode/deepseek-v4.1-flash-free` at `high` variant (`-deepseek-flash` / `-dsf` / `-flash`, **verified public GitHub repositories only**) or `OPENCODE_MODEL`; launched via normal `opencode --standalone --auto` with `OPENCODE_CONFIG_CONTENT` (`model#variant` + `agents`) and OpenCode v2 lifecycle plugin; `-d`=default, `-l`=low, `-h`=high, `-m`/`-max`/`-xh`=max |

Fresh OpenCode goals (for example `oca -g "review this change"`) create a native
session with the selected model and variant before the full TUI processes
`/goal`. If session creation fails, ACC stops the launch. `ocr` continues
the existing session. In a wrapped tmux launch, ACC checks the full OpenCode
editor twice and sends Enter once if the original goal is still waiting unchanged.
An empty or edited draft is left alone.

**Reopening OpenCode after a reboot.** Keep the linked note in **In Progress**
and off the bench. At login, Linux Keyboard Workflows reopens the saved
conversation even when bulk restore is off. ACC records the native ID when
`oca` creates a goal. For older bookmarks it can recover the ID from the
saved `--session` argument. ACC checks the original project and OpenCode
database and skips missing or conflicting conversations at login.

To reopen a window yourself, find the ACC ID with `acc sessions list --plain`
and run `acc sessions attach SESSION_ID`. Optional `acc sessions restore`
recreates detached panes for the configured harnesses. Reopening a rate-limited
goal preserves its history without resubmitting the original prompt or
resetting the provider's limit.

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
`scripts/opencode_free_usage.py` and publishes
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
`python3 scripts/opencode_free_continue.py --dry-run`. Standalone forms are

```text
python3 scripts/opencode_free_continue.py [--dry-run] [--db PATH] [--state-dir DIR]
python3 scripts/opencode_free_continue.py --watch [--interval SECONDS] [--dry-run]
python3 scripts/opencode_free_usage.py [--json] [--db PATH] [--state-home DIR] [--watch] [--interval SECONDS]
```

The standalone continuation command sends due prompts unless given
`--dry-run`. Use the default tracker worker or one standalone watcher at a time.
The continuation path overrides apply to single passes. The usage command
publishes the shared estimate or prints it with `--json`.

Local, Cline and OpenCode use configured-model aliases; add named models to
their catalog to expose additional combined selectors automatically. Free
OpenCode models (`opencode/deepseek-v4.1-flash-free` and other `opencode/*-free`
models) train on code and are strictly enforced fail-closed to verified `PUBLIC`
GitHub repositories (via `git` + `gh repo view`); non-Git directories, local-only
repositories, private/internal repositories, non-GitHub remotes, and offline/failed
visibility checks are refused at both the launcher and final exec boundaries. ACC
clamps effort to model support and omits it for nonreasoning models such as
Grok Composer. GPT-6.2 Sol and GPT-6.2 Astra support ultra. GPT-6.3 Astra
and legacy GPT-6.1 Sol support fixed effort up to max. OpenCode retains its
native high/max variants. The runtime/provider must offer the selected model. Provider wrappers apply
their default model through config, allowing an explicit model selection to
override it without duplicating native `--model` arguments.

Use `-pers` before the prompt with `ca`, `cx`, `cr`, `cra`, or `cac`,
including their supported numbered account forms, to enable Codex Persistent
mode. It selects GPT-6.3 Astra for that launch when the model is omitted.
Use it on a Codex account with GPT-6.3 Astra access. Choose either `-pers`
or a fixed reasoning flag for the launch.

To add a Codex model, add its ID, label, aliases, and effort count to
`scripts/codex_model_definitions.py`; other harnesses use `ModelSpec` entries
in `scripts/agent_model_catalog.py`. Its aliases and exact id immediately gain combined
selectors and appear in `acc help`; generated shell commands need no changes.
`HarnessSelectors` owns each runtime's native flags and effort mapping, and
`ReasoningEffort` owns standalone flags, suffixes, transfer aliases and help
descriptions. Restart/deploy the tracker after changing these definitions.

Verify the cumulative selector checks from the project root with
`ACC_CODEX_INSTANCE=1 python3 -m pytest -q tests/test_chained_selectors.py tests/test_agent_models.py tests/test_acc_help.py`.
See [the coverage inventory](tests/chained_selectors_coverage.md) for the
installed-runtime invocation and fixture-isolation repeat.

Codex-family resumes scoped to the current repository (`cr`, `qr`, and the
OpenRouter/NVIDIA equivalents) explicitly use that repository's primary
checkout. A saved session cwd from an older linked worktree is ignored, so the
native session/current-directory chooser does not reopen and restored ACC tmux
sessions do not become pinned to an old task branch. Cross-repository `--all`
pickers remain interactive because the selected session may belong to another
project.

Reopening a saved ACC conversation removes the original prompt's `--` separator
and initial `--image` / `-i` attachments from the native resume command. The
conversation history retains those attachments; model and configuration flags
remain selected. To reload an exited agent in its existing tmux pane, use
`agent-command-center sessions reload <id>`. The reload retains the saved
conversation ID and account.

Shortcuts:

Place model and reasoning shortcut flags immediately after the command name and
before quoted prompts because the remaining words are treated as the AI prompt.
Use `--` if a literal prompt must start with an option-looking word.

- On title-generating launch commands (`ca`/`cx`, `oa`, `na`, `cca`, `cla`,
  `ga`, `qa`, and `oca`) and OpenCode follow-up command `ocr`, put `-t` at the
  end of the prompt. For example, `ca "fix upload retries" -t "uPLOAD retry fix"`
  uses `UPLOAD retry fix` as the title and skips AI summarization. All
  text after `-t` forms the title; its first letter is capitalized and the
  remaining casing is preserved. A trailing `-t` with no title text keeps AI
  summarization enabled. Other resume and commit commands leave `-t` in the
  prompt.

- `ca/cx/cr -l`, `-m`, `-h`, and `-xh` pass Codex reasoning effort separately from the prompt. Each effort also accepts its spelled-out `-low`/`--low`, `-medium`/`--medium`, `-high`/`--high`, and `-xhigh`/`--xhigh` aliases; provider-specific `max` and `ultra` options follow the same pattern where supported.
- Codex model aliases compose with effort suffixes. For GPT-6.1 Terra, `-terra` selects the model and `-terrah` selects it with high reasoning; `-terral`, `-terram`, `-terraxh`, and `-terramax` select the other supported tiers. The compatibility `-terraultra` spelling clamps to Terra's maximum tier.
- `cx` and `cx1`…`cx9` are aliases for `ca` and `ca1`…`ca9`; they use the same shared dispatcher, model shortcuts, reasoning flags, and prompt handling. For example, `cx1 -6 -l "hi"` launches on Codex account 1 with GPT-6 Astra and low reasoning effort. Bare `cx` starts with the latest account selected by `caN` or `cxN` and applies the optional CX priority below.
- `cap "prompt"` applies the same default `/goal` prefix as `ca`, copies the final
  prompt to the desktop clipboard, and shows a confirmation notification without
  starting an agent. Use `cap -ng "prompt"` when Cursor or another client should
  receive the prompt without the `/goal` prefix.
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
  every two seconds. If a 5h or weekly window expires, the worker starts the next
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
- Outlined agent terminals show positive Git counts before the top-right
  clock, for example `↑2 ↓3 · 5m ago`. Mint `↑2` counts unpublished commits from
  the session's recorded edited worktrees. When an earlier part of a task has
  already been published, the arrow still counts the remaining task commits.
  Inherited history and merge commits are excluded. Amber `↓3` counts commits
  the current checkout is missing from the main checkout's branch. Zero and
  unavailable counts are hidden.
- The snapshot publishes the current checkout as `worktree_path`, the session's
  edited checkouts as `review_worktrees`, and the two counts as
  `worktree_unpushed` and `worktree_behind` (integers or `null`). The installed
  `worktree_behind.py` module provides `compute_unpushed_commits(path)` for session
  review and `compute_behind_count(path)` for the checkout's lag. Both use local
  Git, and the tracker refreshes them in the background. Launch normally with
  `ca`, `cx`, or another ACC harness.
- For new sessions, the title generator returns a task category in the same
  request as the title. ACC keeps it with the original session even if another
  task in the project has the same title. The panel logo and Kitty idle clock
  share these colors via the status publisher's `category` and panel
  `category_color` fields.

  | Category | Color |
  | --- | --- |
  | 🟢 Feature | Green `#4ADE80` |
  | 🔴 Bugfix | Red `#F87171` |
  | 🔵 Documentation | Blue `#60A5FA` |
  | 🟠 Configuration, including new models | Amber `#FBBF24` |
  | 🩵 General question | Cyan `#22D3EE` |
  | 🟣 Refactoring | Violet `#C084FC` |
  | 🩷 Testing | Pink `#F472B6` |
  | 🟦 Prompt Engineering (`prompt`) | Teal `#2DD4BF` |
  | ⚪ Other | Silver `#CBD5E1` |

  Prompt Engineering applies when the AI’s entire task is to write, refine,
  or evaluate an AI prompt. For example, `ca "Rewrite the system prompt to cite sources"`
  fits this category. Building a prompt editor counts as Feature.

  Older labels, explicit `-t` titles and unavailable categories retain the
  neutral styling. Active, goal and reset clocks keep their lifecycle colors.
- Every outlined agent terminal also renders a faint harness logo centered
  behind its console text, using Kitty's per-window background image. The
  bundled icons cover Codex, Claude, Cline, Grok, Local/Qwen, OpenRouter,
  NVIDIA, OpenCode, Mistral Vibe, Antigravity and API harnesses, with
  `generic` for unknown kinds. The Claude mark is a symmetric
  burst of twelve equal rays, shared by the terminal logo and the window icon.
  The logo is tinted with the same
  `TASK_COLORS` task-category color as the panel logo, falling back to
  neutral `#E4E7ED` when a session has no category. Opacity defaults to
  `0.16`; set `ACC_KITTY_BACKGROUND_LOGO_OPACITY` to a
  value in `(0, 1]`, or set `ACC_KITTY_BACKGROUND_LOGO=0`
  (also `false`, `no`, or `off`) to disable the logos. The status publisher
  sends a cached logo when the window, harness, category or opacity changes.
  An F2 rename or `acc sessions rename` recolors its own terminal's logo as soon
  as the category is resolved, without waiting for the publisher.
  When you press **Super+T** from fullscreen or drag a window edge, Kitty
  fits the artwork to half the shorter side of the console without waiting
  for the next tracker update. In a single-window Kitty process, ACC shortens
  the default resize delay from 100 ms to 10 ms and preserves custom delays.
  The window title bar is outside the console. On Kitty 0.32 the centered
  layout applies to the Kitty process. ACC sets the logo image only on
  the matched window and leaves `kitty.conf` unchanged.
  Rerun `bash install.sh` after updating. Both installers copy the SVGs
  and fallback PNGs from `assets/afk-icons/` into
  `~/.local/share/acc-afk-icons/`. Vector rendering uses system Python
  with GdkPixbuf and librsvg. Without the SVG loader, ACC uses the smaller
  PNGs. Tinted PNGs are cached in
  `~/.local/state/codex-agent-tracker/kitty-background-logos/`.
- OpenCode v2 paints an opaque screen by default. For standalone launches
  through `oca "review the changes"`, `ocr`, `ocac` and restored sessions,
  ACC selects the transparent `acc-kitty` theme for the child process.
  Prompt boxes stay opaque. The theme is available under
  `~/.config/opencode/themes/acc-kitty.json` by default, respecting
  `XDG_CONFIG_HOME` and `OPENCODE_CONFIG_DIR`. ACC preserves an explicit
  theme in `cli.json` or `OPENCODE_CLI_CONFIG_CONTENT`, which can hide the
  logo. It also leaves settings alone if they cannot be read as JSON.
  Running OpenCode sessions keep their theme until you select `acc-kitty`
  with `/themes` or relaunch. Setting
  `ACC_KITTY_BACKGROUND_LOGO=0` disables the automatic
  theme selection. See `acc help oca` and `acc help env`.
- Every outlined agent terminal also shows a `5m ago` label at the
  **top-right** of its titlebar, in the same style the notes app uses for its
  row ages. It measures when the session's **worktree files last changed** —
  the newest modification time among the files `git status` reports as dirty,
  otherwise the `HEAD` commit time — so a terminal that is merely open or
  redrawing never looks fresher than the work in it. Sessions whose worktree
  cannot be read fall back to terminal activity, including new Codex quota
  notices in the pane. It is right-aligned but
  reserves the window controls' width, so it never sits under the
  minimize/maximize/close buttons; set `ACC_OUTLINE_BUTTON_ZONE_PX` when a
  theme's control cluster is wider or narrower than the default 132 px. Both
  instants ship with the instance data (`last_change_at` / `last_change_ago`
  and `last_activity_at` / `last_activity_ago` in
  `~/.local/state/codex-agent-tracker/agent_status_snapshot.json`), the probe
  is cached per worktree (`ACC_WORKTREE_CHANGE_TTL_SECONDS`, default 15 s) and
  runs `git --no-optional-locks` so it never disturbs your own git commands,
  and the X11 helper re-renders the label from that instant on its own poll.
  While Codex is queued to auto-continue at its usage reset, this same corner
  shows a yellow-green negative countdown such as `-4:01:42` instead of age.
  It works for note-less `cx1` and `cx2` sessions because ACC owns the pane
  state and publishes the reset instant; no Linux Keyboard Workflows note is needed.
- Every outlined agent terminal also carries a **workspace number badge** in
  its own small box at the **top-left**, just left of the identity marker. The
  terminals of one workspace are numbered row by row exactly as they sit on
  screen — `1 2 3` across the top row, `4 5 6` across the next — and each
  workspace starts again at `1`. Numbering follows the **monitor layout** the
  helper reads from X11 (Xinerama): one head is numbered out completely before
  the next, heads taken left-most first and then top to bottom, so a portrait
  monitor reads `1 2 3 4` straight down instead of interleaving with the
  screens beside it. The X11 outline helper recomputes the numbers from live
  geometry on its own poll (shared rule in `scripts/acc_window_grid.py`), so
  retiling a terminal, dragging it, or sending it to another workspace or
  monitor renumbers the badges immediately.
- **`Ctrl+Super+<number>` focuses the badge you press.** `Ctrl+Super+1`…`9`
  and `Ctrl+Super+0` select terminals 1–10 of the current workspace, and the
  `Shift` variants (`Shift+Ctrl+Super+1`…`0`) reach 11–20 — the keyboard side
  of the same per-workspace numbering, so the pressed number is always the
  window you see. The helper publishes its live numbering to
  `~/.local/state/codex-agent-tracker/outline_window_index.json`; the shortcut
  runs `acc-window-select <number>` (`scripts/acc_window_select.py`), which
  resolves that file and activates the window with `xdotool windowactivate
  --sync`. Run `acc-window-select --list` to print the current numbering.
  The agent status menu uses `acc-window-select --note-id <id>` to resolve an
  exact published agent across workspaces, activate it, and center the pointer
  without acknowledging its completion.
  The installer disables GNOME's conflicting "open a new window of dash app
  N" (`Ctrl+Super+<number>`) bindings and restores them on uninstall.
- **`Super+the key above Tab` (Super+§ on Nordic keyboards) focuses a finished, unviewed task.** The shared
  `acc-window-select --next-unviewed` command reads the taskbar's completion
  acknowledgements and the outline helper's window index. After activation, the
  pointer moves to the center of the selected window. Focusing marks that
  completion viewed through the taskbar; a small selector acknowledgement file
  prevents repeat selection before its refresh. You can type another prompt
  in the focused terminal. Tasks on the current workspace are selected by
  ascending published badge number, matching the existing monitor and position
  ordering. Once this workspace is clear, the next press activates the lowest
  unread badge on the next workspace with pending completions, wrapping after
  the last workspace. Empty workspaces are skipped. With no eligible task
  anywhere, nothing moves (exit status 1). The cycle also enters the queue
  when the desktop or overview has focus. Running agents and input-waiting
  agents are skipped.
- **`Ctrl+Super+<arrow>` moves the selection one terminal at a time.** From the
  focused agent terminal, `Left`/`Right` step along its row and `Up`/`Down` to
  the nearest terminal in the row above or below — on `5` of a `1 2 3` / `4 5 6`
  workspace, `Left` selects `4` and `Up` selects `2`. The step runs on the same
  published boxes and the same grid rule as the badges (`acc-window-select
  --move left|right|up|down`), so arrow movement always matches the numbers you
  see. A step off the edge of one monitor continues to the nearest terminal on
  the head in that direction, so the arrows follow the screens as they are
  physically arranged; a step with nothing that way changes nothing, and
  pressing an arrow while some
  other window is focused enters the grid at terminal `1`. `Ctrl+Super+<arrow>`
  was picked because it is free on this desktop: plain `Super+<arrow>` is mutter
  tiling plus the maximize row from `linux_monitor_window_hotkeys`, and
  `Shift+Super+<arrow>` is GNOME's move-to-monitor/workspace used by
  `linux_workspaces_setup`.
- **Ready (DONE) CLI windows** pulse green until selected: a bright two-pixel
  core with an outward falloff cycles from dim green (`#1b793b`) to vivid
  green (`#48ff80`) every 1.6 seconds. The entire gradient changes brightness
  in its pixels, giving the core more than twice the green-channel brightness
  at the peak; a small color blend alone can look like a steady line.
  The glow stays green throughout and
  returns to the normal DONE outline after acknowledgement. For managed DONE
  windows, Kitty's native border is suppressed so a second green line cannot
  remain beside the pulse. The green core remains visible throughout the cycle.
  The helper paints the gradient directly because the desktop compositor
  ignores opacity changes on these child borders. A completion on
  another workspace waits until its window is visible; restarting the tracker
  preserves confirmed unread completions and already selected ones.
  The glow requires a native completion event or a final footer after an
  observed run: “Worked for” in Codex, or Claude Code's finish line such as
  “✻ Cooked for 3m 56s · done 1:37 AM”. Session startup, restoring an idle transcript, and
  temporary quiet/redraw gaps cannot trigger it.
  Each completion gets one glow. Selecting the window changes it to a short
  green pulse just inside the teal focus outline, then clears it after eight
  seconds. Transient tracker redraws that omit the completion timestamp do
  not shorten an already-started pulse. A completion that arrives while the
  window is selected gets the same short pulse. Clicking away ends it early;
  returning does not replay it. An old completion restored later does not
  start a glow. Running, blocked, and attention states retain their existing
  colors, and the focused window retains its teal selection cue. This applies through the
  `agent-command-center` tracker without a new command or setting.
- The **focused** window has a teal, translucent outline from the separate
  `linux_window_selection_indicator` GNOME Shell extension. It follows focus
  on every normal application window, including ACC agent terminals. ACC also
  colors the focused in-progress terminal's own phase border teal to match;
  other terminal borders continue to show their phase or rate-limit colors.
- Fresh `ca`, `oa`, `na`, `cca`, `cla`, `ga`, `qa`, `oca`, `va`, `aa`, and `ag`
  launches accept repeatable `--image FILE` options and `-i`/`--image-clipboard` before the prompt.
  The clipboard option reads a PNG or JPEG image and saves it under
  `~/.local/state/codex-agent-tracker/clipboard-images/` with private file
  permissions, so queued launches keep the image after the clipboard changes.
  One `-i` attaches exactly one saved image from the clipboard; the prompt
  remains text even when it contains commas or multiple words. Codex-derived
  runtimes submit the prompt text before its image attachments and show image
  labels after the text on the same logical line, for example
  `/goal inspect this screenshot [Image #1]`. Terminal-width wrapping still
  applies; image labels no longer form a separate block ahead of `/goal`.
  These saved images remain there until you remove them. Codex-derived runtimes
  accept native image arguments. Antigravity attaches them in its interactive
  composer before sending the prompt. Vibe receives the paths as `@` mentions,
  which become native attachments with a vision-capable model (`-ml4`, `-53f`);
  ACC declares `supports_images` on the model overlay. The other harnesses receive
  the validated absolute paths with instructions to use their image or file
  reader. Missing paths or a clipboard without a PNG/JPEG image fail before any
  agent starts. Attached images are summarized as visible `🖼 N` markers in
  `prompt-history` (including `prompt-history --json`), status/taskbar session
  context, and AFK cards for every harness; native image blocks and launch
  appendices are numbered once, adjacent markers group as `🖼 1,2`, and bounded
  previews retain a trailing marker instead of clipping it away.
- `ca -<model>` and `cca -<model>` select an exact upstream model for that
  launch. Run `ca ls` or `cca ls` to print every supported flag and exact
  model ID. Bare `cca -opus`, `-sonnet`, and `-haiku` shorthands always target
  Opus 5.6, Sonnet 5.6, and Haiku 4.5 respectively. Fresh `cca` launches use
  medium effort. With no model flag, `CLAUDE_MODEL` takes precedence over
  Claude settings, then ACC falls back to Opus 5.6. Use `-opus-5.6` or
  `-sonnet-5.6` to select the version explicitly and `-h` for high effort.
- `ga` defaults to Grok 4.6 (`grok-4.6`). `ga -comp` selects Grok Composer
  2.5 (`grok-composer-2.5-fast`). `ga -grok47`, `ga -grok`, and
  `ga -grok-4.7` select Grok 4.7 (`grok-4.7`). `ga -grok46` /
  `ga -grok-4.6` explicitly select Grok 4.6. `ga -grok45` and
  `ga -grok-4.5` select Grok 4.5 (`grok-4.5`). These flags work on `gr`,
  `gra`, and `gac`. Run `ga ls` to print every supported flag and exact model
  ID.
- Auto-`/goal` is **on by default**: `ca`, `cca`, `ga`, `qa` (and their
  resume variants) prefix every prompt with `/goal` without needing `-g`.
  Pass `-ng/--no-goal` to skip it for a single prompt
  (e.g. `agent-command-center ca -ng just answer this`), or turn the default
  off entirely with `agent-command-center goal-default off`
  (`on`/`toggle`/`status` are also accepted). The setting persists across
  reboots and applies to the very next launch — no restart needed. Commit-mode
  aliases never auto-prefix; they only add `/goal` when `-g` is given.
- Place `-ns` before the prompt to omit ACC's skill-filter override for one
  launch. Native global instructions still load from the instance home. Change
  their selection with `acc pp disable` or `acc pp configure`. `-ns` does not
  disable the default `/goal` prefix, so combine it with `-ng` to omit both.
- V2 `commits`, `worktree`, `workflow`, `docs`, and `testing` are enabled by
  default after installation. Installer postflight disables the retired generic
  programming prompt across all harnesses and registered Codex accounts. Selecting
  `workflow` in the generated global instructions explicitly enables its ordered
  workflow; `docs` supplies its documentation phase.
  For ACC agent terminals using X11 (including XWayland), a slim segmented
  progress bar sits beneath the window controls at the upper right, with the
  current phase below it. Completed blocks use green, blue, purple, teal and amber
  phase colors in every state: the current action keeps its phase color and only
  flashes toward white on the three-second cycle, and remaining actions show the
  same phase hue dimmed toward the bar background.
  Wider gaps separate phases, medium gaps separate features, and each feature's
  3.1 tests, 3.2 code, 3.3 testing and 3.4 commit actions get separate cells.
  When a test run fails, the commit step becomes debugging and three steps
  follow it: 3.4 debug, 3.5 code, 3.6 testing, 3.7 commit. Each further failure
  adds three more, and the bar gains matching cells. The panel marks the failed
  run `✗ Testing`. Step names come from their position, so plans saved with only
  three steps still show 3.3 as the commit. The caption
  identifies the current numbered substep, for example
  `4.2 Write code · 1 out of 6`. Internal feature identifiers such as `F1`
  stay in the plan. Feature numbers advance after the three startup phases.
  The second feature uses `5.1`, `5.2`, and so on. Numbers follow each feature's
  first appearance in the plan, including skipped features, and documentation
  uses the next number after the last feature. Counts measure completed code
  actions across the planned features; skipped actions are excluded.
  ACC gives each wrapped session its own workflow plan under
  `~/.local/state/codex-agent-tracker/workflow/`, or the configured tracker
  state directory. Request, lock and completion files stay beside that plan. The initial
  plan has a five-row `## Tasks` table and `## Microsteps` with
  `Step`, `Phase`, `Feature`, `Stage`, `Action`, `Status`, and `Evidence`.
  The outer order is 1 Investigate, 2 Plan, 3 Establish worktree, 4 Write code,
  and 5 Write documentation. Within Write code, each feature finishes 3.1 saved
  checks and baseline, 3.2 implementation, 3.3 cumulative checks, then 3.4 commit
  and required delivery before the next feature begins. Documentation follows
  all feature cycles, with separate `Write documentation` microsteps for
  writing/verifying the README and committing/delivering it. Both use `-` for
  Feature and Stage. The panel lists these actions in Todo/Completed and names
  the current docs action in its caption, including `Commit documentation`.
  The documentation phase stays unfinished until the docs commit is delivered;
  explicit skipped steps keep their skip explanation. These stored outer phase and `3.1`, `3.2`, ... stage IDs
  stay the same for every feature; the UI derives sequential display numbers
  without rewriting the plan. Non-code rows use `-` for Feature and Stage; a feature
  label on such a row is accepted and ignored, so the step stays visible. Agents update
  this same file at every transition. Retained four-phase plans, legacy five-column
  microsteps, and phase-only plans retain their earlier captions.
  When ACC has an assigned source and is waiting for a tracked request, it shows
  a charcoal strip and `Awaiting plan`.
  Actual agent-written rows replace it with measured progress as soon as they
  are readable. Switching session sources refreshes the display immediately.

  Submit a prompt in a wrapped agent terminal such as `ca`. When the agent
  is idle, ACC archives the preceding plan as a sibling `*.previous.md` file
  and reserves a fresh Markdown file at the same `ACC_WORKFLOW_FILE` path.
  The next display frame shows `Investigate · Awaiting plan` until
  the agent writes its workflow tables. This includes a new `/goal`, a
  question, or an explicit `continue`, `cont` or `resume` prompt. A resume
  can bring unfinished actions and evidence into the new plan from the archive.
  Automatic goal continuations and reboot recovery reuse the current plan.

  In Antigravity (`aa` or `ag`), this also works when you start a new
  conversation in the same window. ACC matches submissions in
  `~/.gemini/antigravity-cli/history.jsonl` by conversation ID and time.
  For example, submit `/goal Add a search box` after the previous run ends
  to get a fresh plan. Send `Include keyboard navigation` while it runs to
  add a follow-up to that plan. When Antigravity resumes an in-progress
  plan in the same conversation without a new submission, ACC keeps the
  original clock and skips the repeated “started” announcement. After a
  confirmed finish with a completed plan, the next invocation archives
  that plan and resets the count even if no prompt text arrived.

  Submitting a follow-up during active work keeps the current file and
  displays `Updating plan` with the existing task counts. ACC records the
  incoming text in the existing file, and the agent updates the relevant rows.
  The Kitty overlay and taskbar read those updates as they are saved. Questions
  can also show `Question` or `Question answered` without changing measured
  task counts. Left-click anywhere in a Kitty workflow box with details to
  hide its Stages explanations, Todo and Completed lists, skipped stages, and
  skill names during
  or after a run. The compact box keeps the live progress strip, current
  headline, any time estimate, and a small down arrow. Click it again to
  reopen the latest details.
  A completed response with unfinished task steps shows
  `Task pending` and the next action; it does not mark those steps skipped or
  complete.
  The prompt hook, native scanner and independent observer share session-owned
  checkpoints. Changed plans/checkpoints refresh on the next terminal frame,
  and taskbar publication rechecks them before writing. Other sessions remain
  independent. Claude prompts reach ACC only through the installed prompt hook.
  If a Claude plan has no `.request.json` after a new prompt, refresh the hooks
  with `bash install.sh --sync-harnesses` in `linux_codex_claude_code_tts_announcements`.
  Regression checks:
  `python3 -m pytest tests/test_workflow_turn_plans.py tests/test_native_workflow_start.py tests/test_workflow_feature_cycle.py tests/test_workflow_debug_loop.py -q`.
  The progress strip uses equal-width blocks: one for each phase, and one teal
  Write code block for each requested feature. A plan with one feature has five
  blocks; a plan with two features has six, two of them teal. Repeated setup
  rows do not add blocks. Tests (`3.1`), implementation (`3.2`), testing
  (`3.3`), commit (`3.4`) and any debug loop share their feature's teal block.
  Kitty divides that block into one small section per listed step. The gaps fit inside
  the block width. Each section follows its feature's own step status, and only
  the active section pulses. Plans without numbered steps keep a solid
  block. Skipped actions appear dimmed and do not count toward progress.

  While a stage is `in_progress`, its phase-colored segment flashes toward
  white on a three-second wave. The overlay animates it automatically; the
  caption and other segments stay steady. Completed stages keep the full phase
  hue, and pending or skipped stages keep a dimmed phase hue. Initial
  `Awaiting plan` indicators do not pulse. A follow-up awaiting its plan update
  uses the active pulse.

  The expanded Kitty hover panel includes a `Stages:` section listing each
  consolidated stage with a status marker (`✓` complete, `▶` in progress, `○`
  pending, `⊘` skipped), its label, and a short description of what the stage
  does, for example:

  ```text
  Stages:
  ✓ Investigate · Inspect code and logs; reproduce the issue
  ✓ Plan · Choose the change, scope and verification checks
  ✓ Establish worktree · Create an isolated task checkout
  ▶ Write code · ✓ Tests · ▶ Implementation · ○ Commit
  ○ Write documentation · Update, verify and commit the README
  ```

  Each marker on the Write code line summarizes that step across all
  features. The numbered headline still identifies the current feature
  and step, for example `4.2 Write code · 1 out of 3`.
  Stage lines wrap to the panel width with a hanging indent for continuation
  lines, while the compact collapsed box shows only the live headline.

  Once the agent has finished writing its plan (the outer `Plan` phase is
  `complete` and each feature has its test, code and commit rows), the panel
  adds a short description for every code step. It uses the same
  `kitty-terminal-description describe` service and model as the whole-goal
  title summary, including its existing `OPENROUTER_SUMMARY_MODEL` setting.
  Requests run in the background. Test (`.1`) and commit (`.3`) rows do not
  receive separate descriptions. The current feature's code description
  appears directly below the status caption, including while its tests run.
  For work spanning repositories, use `repository/feature` in each Feature
  cell and name the files or components being changed in its `3.2` Action.
  The outline displays the repository and full action in the active, Todo,
  and Completed sections. Those descriptions are available as soon as the
  plan is ready and wrap to fit narrow terminals.
  Description rows use whole feature numbers (`3`, `4`, etc.); the status
  caption keeps its substep number (`3.1`, `3.2`, and so on). When timing history
  is available, the running description has its own `~3m left` suffix to the
  right. This approximates remaining active work through that feature's commit
  and delivery, excluding later features and final documentation. It sums
  measured stage costs when enough history exists, otherwise apportions the
  workflow forecast using measured pace and the current-action residual.
  Feature timing uses this shared workflow model. The heading retains the whole
  workflow estimate. Pending and completed descriptions keep their existing
  grouping without forecast suffixes. Unreached features appear under `Todo:`. As code rows become complete, they move into
  `Completed:` with their whole feature numbers and descriptions. A blank
  line separates each populated list from the preceding section. Empty lists
  and their headings are hidden. After the whole workflow finishes, the
  populated `Completed:` list replaces the redundant `Complete` caption;
  without available descriptions, that status caption remains. For example:

  ```text
  3.1 Write tests · 0 out of 6 · ~7m left
  3 · linux_agent_command_center · Update scripts/kitty_outline_helper.py · ~3m left

  Todo:
  4 · linux_hotkey_setup · Update the tmux restore keybinding
  ```

  Once both features finish:

  ```text
  Completed:
  3 · linux_agent_command_center · Update scripts/kitty_outline_helper.py
  4 · linux_hotkey_setup · Update the tmux restore keybinding

  prompt_engineering, skill2, skill3
  ```

  For Codex and the Local/Qwen, OpenRouter, NVIDIA and API Codex runtimes,
  the panel lists skill directories observed in successful explicit reads of
  `SKILL.md`, without a heading. The list appears at the bottom after one blank
  line, below completed features when present. Status and task text determine
  the panel width; skill names wrap within that width instead of widening it.
  Oversized individual names wrap too. Names appear once in first-read
  order across the whole native session, including later prompts and tracker
  restarts. Sessions without observed reads show no skill list.

  Detection uses tool-call arguments and command exit status, without matching
  instruction text. Recognized readers are `cat`, `head`, `tail`, non-editing
  `sed`, `bat`, `less` and `more`, including static `tools.exec_command` calls
  inside Codex code-mode events. Claude Code, Cline, Grok and OpenCode also
  report successful native file reads from the recorded session. Listed names
  come from the file's parent directory. Mentions, directory listings, searches
  and failed reads do not count. Instructions already embedded in the conversation have no separate
  file-read evidence; observed reads do not prove that the agent followed them.

  Session observations and incremental transcript cursors are saved under
  `$ACC_TRACKER_STATE_DIR/session-skills/`. Exact native runtime ids and
  account homes keep sessions separate. The status snapshot and
  `acc model-status --json` include `loaded_skills`; the window details printed
  by `acc w 1` include `skills=prompt_engineering,skill2,skill3`. These details
  share the saved session observations with the terminal panel. Offline checks:
  `python3 -m pytest tests/test_session_skills.py tests/test_session_skill_panel.py -q`.

  Generated descriptions for unqualified features and their request claims are cached in
  `$ACC_TRACKER_STATE_DIR/workflow-summary-cache.sqlite3` (by default
  `~/.local/state/codex-agent-tracker/workflow-summary-cache.sqlite3`). Plans
  stay untouched. Each session/feature/code-text revision is requested once,
  including across helper restarts and concurrent readers. Changing a code
  row's action text requests an updated description for that feature;
  whitespace-only edits, progress, evidence, test rows and commit rows reuse
  existing results. Missing, incomplete or stale plans never trigger generation.
  Failed or interrupted requests are not automatically repeated for unchanged
  text; unavailable descriptions leave the progress caption usable.
  Restored windows retain their own cached descriptions while other windows
  refresh. A focused follow-up with another full test/code/commit cycle for the
  same feature keeps its number and uses its latest code-row description.
  No workflow skill changes or additional launch commands are needed. The
  existing summary service and its OpenRouter credentials must be configured.
  Offline checks: `python3 -m pytest tests/test_workflow_code_summaries.py
  tests/test_workflow_restored_summaries.py tests/test_workflow_description_groups.py -q`.

  The top-right workflow panel sits below the first terminal text line so the
  goal remains visible. After every resize, the panel uses at most 75% of the
  console's width and 75% of its height, measured inside the window frame.
  The panel wraps text, fits whole rows below its top edge, and restores rows
  as the console grows. Under `Skipped:`, the panel names explicitly skipped
  phases and combines repeated skips by stage or action, such as
  `Write tests ×4`. `Todo:` previews the next three entries. `Completed:`
  previews up to three distinct entries, choosing the latest finished features
  before README actions, and counts repeated labels. Counts indicate when the panel omits more entries. Open
  the session's `ACC_WORKFLOW_FILE` for every action and its saved evidence,
  including the reasons for explicit skips. Task completion follows the saved
  plan. ACC records response completion separately. Without a plan, a
  non-question turn can still show `Skipped (not reported):` to identify
  missing evidence. Existing
  task rows and their counts remain intact across response
  boundaries. Session-owned `.request.json` and `.completion.json` checkpoints
  sit beside the assigned plan; the tracker does not rewrite the plan.
  Existing open tmux windows receive the update after runtime refresh:

  ```bash
  bash install.sh --refresh-harnesses
  systemctl --user restart agent-command-center-tmux.service
  acc model-status --json
  ```

  This refresh preserves native prompt instructions. In the public JSON,
  `workflow.interaction` contains `mode` (`task`, `continue`, `question`),
  `state` (`active` or `complete`) and a display `label`. `workflow.task_complete`
  distinguishes task completion from an answered question.
  `workflow.skipped_text` carries the same skip summary when there is an
  explanation. Regression checks:
  `python3 -m pytest tests/test_workflow_skipped_stages.py -q`.

  Selected global workflow instructions require agents to report Investigate
  first, then write and read back the plan. Set up an editing checkout after
  planning when codebase edits require isolation. See [AGENTS.md](AGENTS.md).
  An unfinished plan for an active turn shows `Plan update overdue` after
  15 minutes without a plan update. The caption keeps the last reported
  counts and clears the notice when the plan is saved or the turn ends.
  Check native delivery with `acc pp status --skill v2:workflow --check`, then
  check that the affected agent's assigned plan exists and advances. Use
  `acc pp rebuild` for missing or stale native content, and start a fresh agent
  to load the refreshed instructions.

  Terminal rendering is owned by `scripts/kitty_outline_helper.py`, using the
  shared `OutlineFrameHost.set_workflow_project` source path. After changing
  that helper, deploy with `bash install.sh --instructions-only`; this installs
  the runtime and restarts `agent-command-center-tmux.service` in place.
  Regression checks and exact runners are documented in
  [workflow launch indicator coverage](tests/workflow_launch_indicator_coverage.md)
  and [native instruction coverage](tests/workflow_instruction_delivery_coverage.md).
  [Feature-cycle display coverage](tests/workflow_progress_coverage.md) records
  the exact reader, caption, feature-grouping, menu and mocked X11 checks and
  their runner. Fixtures use temporary homes and mocked displays.
  Pulse timing and frame repainting are covered by
  `python -m pytest tests/test_workflow_indicator_pulse.py tests/test_kitty_outline.py`.

  The workflow caption also shows approximate remaining **active agent work**,
  for example `3.2 Write code · 1 out of 6 · ~13m left`. This runs
  automatically in the ACC monitor (`agent-command-center monitor`), through
  `scripts/agent_status_publisher.py`; `scripts/agent_task_estimation.py` owns
  history and calculation. It starts with median measured seconds per actionable
  microstep from completed tasks, preferring the same project, harness, raw model
  and reasoning effort. With fewer than three matching project samples, it uses
  the same model/effort across projects; it never borrows another known model or
  effort. Unknown effort forms its own cohort. Until enough structured-task
  history exists, older completed private phase-only plans provide median
  whole-task durations, scaled by the current plan's unfinished fraction. These two kinds of history
  have separate units and are never mixed. Actions have different costs, so
  this is a rough forecast rather than a promised finish time.

  Stage history separates tests (`Write code/3.1`), implementation
  (`Write code/3.2`), test runs (`Write code/test`), debugging
  (`Write code/debug`), commit/delivery (`Write code/3.3`) and documentation.
  Commits keep the `3.3` key so samples saved before the testing step still count.
  Each owner needs three independently completed workflows on matching
  harness/model/effort selectors; project matching follows the existing fallback.
  Multiple actions of the same owner in one workflow contribute one median
  duration. The stage forecast sums the typical (median) cost of each remaining
  action; the upper quartile and maximum measured costs describe the
  conservative historical spread reported as the estimate's upper bound.
  A stage can supply a forecast even when ACC missed the starts of those
  workflows and has no whole-task samples. For stages without enough matching
  observations, ACC uses the average-action rate. If only verified stages
  are available, each observed workflow contributes one typical action cost
  to that fallback. Fast tests alone cannot lower a measured implementation cost.

  Live pace compares completed active time with the measured costs of the
  same observed stages. When any completed owner lacks a sufficient profile,
  that span cannot shrink known future stage costs. Current-action elapsed
  time still updates its residual. An overlong implementation action renews
  its own tail and other upcoming implementation actions, preserving the
  measured costs of delivery and documentation. A feature's forecast sums its
  remaining stage contributions through delivery. Sparse stage evidence stays
  low confidence even when the whole-task history is large.

  ACC keeps calibration and live timing observations in
  `$ACC_TRACKER_STATE_DIR/task_time_history.sqlite3`, normally
  `~/.local/state/codex-agent-tracker/task_time_history.sqlite3`. It retains up
  to 2,000 completed samples and 2,000 stage-action records. The database is
  local ACC state. Estimates are never added to `notes.json` or committed to
  the notes repository. A background worker also imports completed Vibe
  workflows. The workflow checkpoint must identify the latest completed turn
  in that same native session. ACC subtracts recorded input waits and clips
  time to the request and final plan edit. It excludes child sessions and
  matches the provider model ID and reasoning level recorded by Vibe.
  For example, the Mistral Large 4 picker alias and its provider ID share
  timing history, while High and Low keep separate histories.

  Completed Claude workflows are imported from the session transcript's finished
  turn durations, minus recorded question and quota waits. The task counts only
  when every main reply inside it used one model and one effort. Subagent replies
  are ignored. A running Claude session is matched by the model and effort of its
  latest reply, so `opus` and `opus[1m]` launches share the history of the model
  they resolve to. Before the first reply, the launch selectors apply.

  Live measurement tolerates up to 90 seconds between monitor updates, because a
  loaded monitor can publish almost a minute apart. Longer active gaps still
  discard the affected pending records.

  The worker imports confirmed native Codex-family turn start/end pairs for each
  completed private plan, bounded by its current prompt checkpoint and final
  plan edit. Without a checkpoint it retains the legacy conversation-launch
  lower bound. Earlier turns in a resumed conversation cannot supply timing or
  model/effort context for a newly imported task. If the current interval is
  unconfirmed, older completed turns cannot substitute for it. Existing timing
  measurements remain intact because older samples lack reliable live/import
  provenance; legacy selector-label enrichment remains supported. Idle gaps,
  overlapping/replayed evidence and later follow-up turns do not inflate the
  sample. New live observations learn completed tasks across harnesses when
  enough of the run was observed; revised scopes and missed active intervals
  reset or disqualify partial measurements. Transcript scanning stays outside
  the responsive lifecycle worker.

  The additive `stage_samples` table records an action only when its start
  and finish were observed with a stable scope, stage layout and selectors.
  Timing accumulates active intervals and excludes observed pauses. A late
  observer skips its partial first action but can learn later complete actions.
  Multi-action progress jumps are not divided into invented stage durations.
  Stage records remain unverified until the workflow finishes. Active gaps,
  backwards progress and scope/selector/stage changes discard affected pending
  records. Repeated finishes and timer frames cannot create extra task votes.
  Legacy samples and forecasts are preserved; their missing stage labels are
  not reconstructed from final plans. This learner starts collecting fresh
  stage evidence when deployed and needs new completed tasks before activation.

  Estimates evolve every second while an agent runs. Completed actions adjust
  the historical rate toward the task's measured pace, with two historical
  actions tempering noisy initial throughput. A long current action uses
  residuals from longer measured stage durations when ready, otherwise from
  historical average action durations, when at least three longer samples remain. Beyond that evidence, the unfinished action's elapsed time
  supplies a measured lower bound that adjusts the renewed duration. ACC widens
  the historical spread and retains low confidence in diagnostic metadata. This
  avoids treating an exhausted forecast as imminent completion;
  action averages remain proxies for actions of different complexity. A monitor
  that joins late can adapt from newly observed completed actions, without
  attributing unknown earlier time to those actions or training whole-task totals.

  ACC also saves the baseline and the corrected forecast originally shown at
  each progress count in the local SQLite `forecasts` table. When the complete interval from prediction to finish is
  observed, completion supplies its actual remaining active time. This can
  learn from a monitor that joined late, without measuring the earlier prefix.
  For average-action forecasts, zero-progress, first-third, middle, last-third
  and final-action outcomes calibrate later estimates separately, preventing quick late work from
  shortening early implementation forecasts. At least three matching independent
  tasks are required. Each task gets one median residual-error vote, and the
  correction uses the upper quartile of those votes to favor a more conservative
  completion estimate. This empirical preference does not guarantee 75% coverage.
  Whole-task and microstep forecast errors keep separate units. Stage forecasts
  learn typical costs directly; they do not apply an additional average-step
  correction that would mix cheap delivery with expensive implementation. Their
  predictions and outcomes still enter the forecast audit trail.
  Correction is normalized by the original historical rate,
  so improving the timing median does not also apply the same drift twice.
  Repeated polling and incomplete tasks cannot manufacture completed outcomes.
  Model/effort or scope changes and missed active intervals discard affected
  pending forecasts. A new observed suffix may then train its own outcome;
  unknown earlier timing never enters a whole-task completion sample.
  Up to 2,000 forecast rows are retained alongside the bounded timing samples.
  Existing history is preserved through additive local database changes.
  New forecast rows retain `predicted_seconds` and `total_steps`, so future
  audits can compare the displayed prediction with `actual_seconds`. Repeated
  timer frames do not overwrite the original forecast. Legacy rows lack the
  displayed prediction: they can measure baseline error, but cannot establish
  how accurate the old on-screen estimates were. Legacy outcomes are regrouped
  only when the same completed microstep sample establishes their plan size;
  unknown middle-stage outcomes are retained without mixing into the new groups.
  The [2026-10-13 history audit](tests/estimate_accuracy_audit.md) records the
  observed learning, limitations, baseline failures and isolated history replay.

  The remaining-time clock pauses while the agent is idle or waiting; rate
  limits and human review can make actual wall-clock completion later.
  When neither task nor stage history is sufficient, ACC can forecast from
  active time spent on actions completed during this run. For example, one
  action taking 60 seconds with three still pending gives `~3m left`. This
  low-confidence estimate has `history_kind: "live pace"` and resets after
  a missed active interval. Until ACC has timing evidence, the AFK card
  shows `~est`. A queued retry keeps its separate reset countdown.
  Numeric forecasts show only `~9m left` or `~1h 5m left`,
  without learning, overdue or recalibration messages. The timer, workflow
  caption and active feature rows also filter these phrases from legacy labels.
  Missing plans hide estimates, and
  phase-only current plans keep their existing phase caption. Per-session
  `task_time_estimate` metadata in `agent_status_snapshot.json` and
  `model_status_bar.json` includes remaining/total active seconds, historical
  spread, sample count, matching basis, measured pace multiplier, completed
  calibration task count, calibration multiplier, upper-quartile calibration
  target, current `feature_estimates` and tail/confidence evidence.
  Stage forecasts identify `history_kind: "workflow stages"`; `stage_sample_counts`
  reports independent matching task counts by owner. Optional `action_estimates`
  contains each remaining action's raw seconds, owner, feature and
  `stage_measured` flag before any display rounding. Stage-learning forecasts
  have a neutral `calibration_multiplier` and zero residual-error
  `calibration_sample_count`; their learning evidence is in `stage_sample_counts`.
  These are empirical forecasts, with no LLM calls and no guaranteed finish time.
  Notes, terminal timers and the taskbar consume the same updated metadata;
  `workflow_estimates` indexes the lifecycle snapshot by exact plan path for
  the Kitty caption reader.

  The [October 15 displayed-estimate audit](tests/estimate_accuracy_2026-10-15.md)
  scores 21 ordinary completed workflow scopes from the latest completed day:
  20/21 last predictions were within five minutes and 15/21 within two minutes;
  first predictions were within five minutes in 13/21. The exceptional ongoing
  programming-prompts task had no completed outcome and did not enter these
  scores. There were no completed October 15 forecasts at the audit cutoff.
  Early estimates remain rough, and most stage profiles still need more
  independent tasks. The audit supports keeping the current coefficients;
  display cleanup changes only labels, preserving learning, tail renewal and
  structured status/confidence/sample counts.

  The [December 19 recorded-forecast audit](tests/estimate_accuracy_2026-12-19.md)
  scored 1,733 usable forecast outcomes over 458 completed tasks from the live
  local history. Displayed forecasts were systematically long: median
  predicted/actual was 1.47 overall (1.53 for stage forecasts) and 70% of
  forecasts overestimated remaining work, because the stage path summed
  per-owner upper quartiles that compound across a multi-action plan. Point
  forecasts now use typical per-stage medians while the reported upper bound
  keeps the quartile spread. Replaying 939 verified stage progress points
  reduced median relative error from 62% to 40% and moved median
  predicted/actual from 1.53 to 0.91. Forecasts recorded before the repair stay
  in the database; the audit script reports them alongside the replay.

  `scripts/evaluate_task_estimation.py` re-scores recorded forecasts read-only
  and prints the cohort metrics and the stage replay, as text or JSON:

  ```bash
  python3 scripts/evaluate_task_estimation.py \
    --state-dir ~/.local/state/codex-agent-tracker
  python3 scripts/evaluate_task_estimation.py --json \
    --state-dir ~/.local/state/codex-agent-tracker
  ```

  Estimation regression checks, legacy-history checks, consumer checks and
  isolated installation checks use the existing test environment:

  ```bash
  env -u ACC_CODEX_INSTANCE \
    ISC_COMPONENT_LIB_DIR="$HOME/projects/linux_installation_scripts_functions" \
    PROGRAMMING_PROMPTS_DIR="$PWD/tmp/pytest-uninstalled-prompts" \
    .venv/bin/python -m pytest \
    tests/test_task_backfill_windows.py tests/test_sparse_task_estimation.py tests/test_claude_task_estimation.py \
    tests/test_quiet_task_estimates.py tests/test_stage_task_estimation.py \
    tests/test_evaluate_task_estimation.py \
    tests/test_estimate_accuracy.py tests/test_workflow_feature_estimates.py \
    tests/test_adaptive_task_estimation.py tests/test_reasoning_effort_estimation.py \
    tests/test_task_time_estimation.py tests/test_timer_estimates.py \
    tests/test_workflow_feature_cycle.py tests/test_workflow_progress.py \
    tests/test_workflow_bootstrap_indicator.py tests/test_workflow_launch_indicator.py \
    tests/test_workflow_instruction_delivery.py \
    tests/test_agent_status_publisher.py tests/test_acc_model_status_bar.py \
    tests/test_kitty_outline.py tests/test_session_prompt_history.py \
    tests/test_standalone_install.py tests/test_agent_work_history.py
  ```

  The stage regressions replay independently measured 30-second tests,
  300-second implementation, 60-second delivery and 30-second documentation.
  They verify a 420-second initial forecast, 390 seconds after tests, and
  810 seconds for a held-out two-feature plan. Variable implementation
  durations (300, 600 and 1500 seconds) forecast the typical median 600
  (720 seconds initial) while the upper bound still covers the upper-quartile
  sum (at least 1170 seconds). They also reject unknown timing, prevent
  repeated features from becoming independent votes, preserve pause handling,
  and exercise publisher/panel integration. The evaluator checks cover forecast
  outcome metrics, stage replay, read-only access and clean JSON output.
  These checks prove the implemented rules, not improved accuracy on future
  real sessions; fresh displayed-forecast outcomes are still needed for that.

  Run from the ACC project root. Clearing the inherited account selection only
  for this command keeps fixtures independent of the launching agent's login.
  Installation fixtures need the existing shared installer helper directory;
  their temporary target has no programming-prompts checkout. Coverage inventories
  are `tests/task_time_estimation_coverage.md` and
  `tests/adaptive_task_estimation_coverage.md`.

  The optional ACC taskbar menu uses the same plan to put colored segments
  behind each task's text, matching the terminal workflow bar. Completed
  phases retain their color, the active phase flashes toward white, and
  pending phases appear dimmed. Legacy plans keep their original phase order.
  `agent-command-center model-status --json` exposes one entry per phase in
  `workflow.segments` with `phase`, `status`, `label` and `description`. The
  code description includes the individual step markers for numbered plans.
  Its optional `steps` object maps each measured step ID to its status,
  for example `{"3.1":"complete","3.2":"in_progress","3.3":"pending","3.4":"pending"}`.
  A debug loop adds `3.5` and later IDs; order them by number, not as text.
  Read `workflow.label` for the live caption and `workflow.completed`,
  `workflow.total` and `workflow.fraction` for action progress.
  The task badge shows a compact count before its live timer, for example `[1/4] 2:05`,
  without the phase name. If the last tracker snapshot still shows the
  previous finish, ACC uses the new turn's timestamp once it has measured
  progress. The next live tracker clock takes precedence.
  `workflow.phase_completed` and `workflow.phase_total`
  measure the active phase's actionable microsteps; legacy phase-only plans
  use completed/enabled phase counts. Missing, empty or malformed plans show an
  “Awaiting plan” track immediately, even before a worktree exists; they omit
  the bracketed count because no measured actions are available.
  Progress updates while the menu is open without replacing its click targets.
  The background status publisher collects optional harness token rates in a
  separate low-priority process (`harness_rate_worker.py`), which ends with the
  monitor. A history scan therefore does not slow a native task-start clock,
  completion update or the task menu JSON. Rates are absent until the collector
  has its first result, then refresh independently about every five seconds;
  synchronous standalone `publish_model_status` calls retain their token scan.
  A confirmed finish removes the fill in the same update that applies the
  existing green unread-completion glow; quiet-pane DONE estimates do not
  prematurely discard progress. `acc model-status --json` exposes each task's
  `workflow` label, completed/total counts, fraction and `available` flag.
  Awaiting plans have zero counters and `available: false`; confirmed finishes
  expose `null` to preserve the completion glow unless a skipped-stage
  explanation remains available in `workflow.skipped_text`. Deploy the taskbar consumer from its owning repository with
  `bash install.sh --select model_status_bar`. Edited GNOME extension code loads
  at the next login on Wayland; the terminal overlay only needs the tracker
  restart below.

  Use `acc pp status` to inspect every discovered skill, `acc pp enable` or `acc pp disable` to update all
  skills in the ORIGINAL source tree, and `acc pp enable -v2` to update every
  current skill under `programming_prompt_rewritten_with_evals/prompts/programming-skills/`.
  Use `acc pp enable --both -ca` to enable ORIGINAL and V2 together, or select
  individual skills with `acc pp enable -v2 --skill srp,logging -ca`.
  ORIGINAL and V2 are independent and every operation reports per-skill state
  for every harness. Selectors such as `acc pp disable -ca -cca` still limit
  the operation to Codex and Claude.
  Codex selection covers registered account homes and the shared `.agents/skills`
  directory as well as the primary home. The standalone setup installer
  registers on-demand skills such as `$ssh-vm` under
  `~/.agents/skills/programming-prompts/`. New Codex launches can use those
  skills with Original programming policies disabled. Claude and Grok skill
  selections also register native skills in the custom homes selected by
  `CLAUDE_CONFIG_DIR` and `GROK_HOME`. Local/Qwen applies the same
  saved-selection filter as the Codex launcher when starting a queued turn
  or resuming directly. Its existing `-ns` option bypasses that launch filter.
  After updating the workflow/worktree
  sources in `programming_prompts`, run `acc pp rebuild` to refresh every saved
  selection across all harnesses and registered Codex accounts; verify with
  `acc pp status --skill v2:workflow,v2:worktree --check`. No harness flag means
  all harnesses. Notes launches can also supply checkout guidance and an
  assigned checkout. Follow the selected workflow's startup order and reuse an
  assigned checkout. Native policy snapshots load on the next normal launch
  or resume.

  For Claude Code (`cca`), enabling `workflow` or `v2:workflow` also inserts a
  top-of-file `claude-workflow-startup` policy into `~/.claude/CLAUDE.md` (and
  `$CLAUDE_CONFIG_DIR/CLAUDE.md` when set). Claude's installed `SessionStart`
  hook (`~/.claude/load_project_agents.py`) reads the managed global policy
  list from `CLAUDE.md` and prints a concise plain-text startup summary
  (including workflow and worktree contracts when selected) into Claude's
  system turn, keeping startup instructions sharp even when `pxpipe` compresses
  large user-message reminders; `cca -ns` exports `ACC_CLAUDE_NO_SKILLS=1` to
  suppress that reminder for one launch. For per-project `AGENTS.md`, the hook
  injects `AGENTS.md` whenever a project also ships `CLAUDE.md` (or
  `.claude/CLAUDE.md`) without an `@AGENTS.md` import, and emits a concise
  path pointer without duplicating large files when Claude Code loads
  `AGENTS.md` natively (set `ACC_CLAUDE_FORCE_AGENTS_HOOK=1` to force full
  stdout injection on older Claude Code releases).

  Reapplication refreshes an owned skill
  copy when it matches its prior managed block; user-modified copies are preserved.
  New `acc ca instance create` homes inherit every valid user-installed native
  skill from the primary Codex home while leaving Codex's per-account `.system`
  catalog and any existing account-specific skill untouched.
  Skills are copied into a harness only when they are applied, so an edited
  `SKILL.md` in the checkout does not reach a live agent until it is reapplied.
  `acc pp status --skill commits --check` answers whether a skill is in use
  right now: it prints one machine-readable line per skill
  (`commits in-use harnesses=ca,cca`) and exits `0` when every selected skill is
  applied, `1` when one is idle, and `2` on an invalid selector. Add harness
  flags to narrow the question, as in
  `acc pp status --skill commits,srp --check -ca`.
  `acc pp configure` opens an arrow-key menu: use ↑/↓ to select a harness, `1`
  to toggle ORIGINAL, `2` to toggle V2, and `q` to exit. If the selected source
  is missing, ACC prints a warning containing the expected path and the exact
  uppercase `PROGRAMMING_PROMPTS_DIR` override; it does not change files. New
  `SKILL.md` files below a discovered source root appear automatically. A
  custom skill can be registered in the persistent settings file described
  below.
  The per-harness environment controls are `ACC_PP_CA`, `ACC_PP_CCA`,
  `ACC_PP_CLA`, `ACC_PP_QA`, `ACC_PP_OA`, `ACC_PP_NA`, `ACC_PP_OCA`, and
  `ACC_PP_GA` for ORIGINAL, plus `ACC_PP_V2_<HARNESS>` for V2. Values can be
  `enable`/`disable` or boolean `1`/`0`. The equivalent
  `ACC_PP_<HARNESS>` and `ACC_PP_V2_<HARNESS>`
  names are accepted as compatibility aliases. For Codex-derived harnesses,
  an explicit disabled state also filters globally discovered programming
  skills at launch, so plugin files outside the harness home cannot re-enable
  the prompt. Selected policies are assembled into the native global instruction
  file whenever `acc pp enable`, `acc pp disable`, or the configuration menu
  changes a selection. Launch prompts contain the user task without automatic
  skill lists. `acc pp rebuild` reapplies saved choices to every harness and
  registered Codex account without changing selection. Installer defaults are
  recorded in ACC settings and initialize an unconfigured setup.

- `ca/cr/qa/qr -g` forces a `/goal` prefix even when the default is off, and
  `-ng` forces it off even when the default is on (the two are mutually
  exclusive). Use them before prompt text, for example
  `agent-command-center qa -g improve project direction`.
- `cca` launches Claude Code and `ccr` resumes it. Claude effort shortcuts are
  `-l`, `-m`, `-h`, and `-xh`; `-r/--recursive` invokes Claude's bundled
  `/loop` skill. Both commands also support `-g` and `-sg/--supergoal`.
- Commit-mode aliases (`cac` for Codex, `ccc` for Claude Code, `clac` for
  Cline, `gac` for Grok, and `qac` for Local Qwen) activate the commit workflow, surface the
  project Git summary in Kitty titles when available, and announce `<project>
  commit complete` on finish. Prompt title summaries are delegated entirely to
  [`linux_kitty_terminal_description`](https://github.com/mikaeltorni/linux_kitty_terminal_description)
  via the `kitty-terminal-description` CLI; when it is absent the title falls
  back to the raw prompt. Bare `cac` uses the shared
  Codex default (GPT-6.3 Astra) at low reasoning, and `ccc` uses Claude Haiku 4.5;
  Cline keeps its configured provider/model unless `clac --model ...` overrides
  it.
- `ca/cr/qa/qr -sg/--supergoal "prompt"` searches the current Git remote (or this repo's default) for its supergoal, prefixes the prompt with `/goal`, and includes that research in the launch prompt. Use `<owner/repo>` or a GitHub URL before the prompt when you want another repository, for example `agent-command-center qa -sg mikaeltorni/linux_agent_command_center improve project direction`. For a print-only lookup, use `agent-command-center sg <repo>`.
- Fresh `ca`, `oa`, `na`, `cca`, `cla`, `ga`, `qa`, and `oca` terminal
  launches register the original prompt in Linux Keyboard Workflows's in-progress
  notes with project, harness, model, and effort metadata. Resume and
  commit-only variants do not create duplicates. If Linux Keyboard Workflows is
  unavailable, the agent still launches and the tracker logs an unlinked
  fallback.

If no repository is supplied, these options default to the current Git remote; outside a git checkout they use `mikaeltorni/linux_agent_command_center`.

Shell metacharacters such as semicolons must be quoted or escaped when a
prompt is supplied on the command line. Otherwise, the shell interprets them
before `ca` or `qa` receives the prompt:

```bash
qa "fix this; then run tests"
qa fix this\; then run tests
```

Alternatively, run the command without arguments and enter the prompt at its
interactive prompt, where semicolons can be typed normally:

```text
$ qa
qa prompt> fix this; then run tests
```

Useful status commands:

```bash
agent-command-center status
agent-command-center model-status        # per-provider running/live agents and tok/s
agent-command-center model-status --json # payload the dock indicator renders
agent-command-center queue list
agent-command-center lmstudio-status
acc rs                                  # close Discord; shut down after agents finish
acc rs -np                              # skip private repository pushes
acc rs -dc                              # leave Discord running
acc rs -np -dc                          # skip pushes and leave Discord running
acc request-shutdown                    # long form of the same command
codex-agents-shutdown-when-done          # legacy shortcut
codex-agents-cancel-shutdown
```

`acc rs` uses `pkill` to close the current user's Discord processes immediately and arms the
shutdown until all tracked agents finish. `-dc` (or `--dont-close-discord`)
leaves Discord running. An armed request survives an ACC tracker service
restart during the same boot. If no tracked agents are running, the command
asks for interactive confirmation before proceeding.

Before the shutdown countdown, ACC scans checkouts and linked worktrees under
`~/projects` and pushes all local branches to each verified private GitHub
`origin`. Public GitHub repositories and local-only repositories with no
remotes are skipped. Archived worktree copies pointing to a missing Git directory
are also skipped. The scan does not follow directory symlinks. It requires
Git, an authenticated `gh` CLI, and one verifiable GitHub push URL per checkout.
ACC pushes committed branches from dirty private checkouts; uncommitted changes
remain local and are not included in the backup. ACC continues with other verified
private repositories if one checkout fails, and cancels shutdown if any required
backup cannot be verified. A rejected older branch counts as backed up when its
corresponding remote branch already contains
it; ACC never force-pushes. `-np` (or `--no-push`) skips this backup entirely;
it can be combined with `-dc`. The guarded shutdown still uses its audible,
cancellable countdown.

The optional ACC model-status taskbar menu shows each agent's numbered
identity immediately after its harness icon: Codex `CX1`, `CX2`, … from the
registered ChatGPT accounts, and `GK1`, `CC1`, `QA1`, `OA1`, `NA1`, `OC1`,
`CL1`, or `AP1` for the other live kinds even when only one of that kind is
open. The names use the same blue-to-purple account colors as the rate-limit
taskbar. The JSON output includes each Codex agent's `codex_instance` and the
registered `codex_instance_count` used for that color gradient.
Each agent row also publishes its `note_id`, so the menu can select that exact
terminal across workspaces with `acc-window-select --note-id <id>`. For sessions
without a note, this matches the outline helper's tmux-name or status-key
identity. This uses the same window activation and pointer-centering functions
as Super+§ while letting you choose the agent individually.
Each agent row includes `last_worked_at` for work history and
`ready_completed_at` for a confirmed finished turn (empty without completion
proof). The optional taskbar indicator uses the confirmed identity to keep
opened turns acknowledged through transient RUNNING states and history
updates. If its saved state is missing, old completions start acknowledged;
only a confirmed finish within 30 seconds can create an initial unread mark.
Saved unread turns continue glowing until selected across Shell reloads.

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

Vibe splits across two sources so the `vibe` row shows in the same harness
rate strip as Codex and Antigravity without double counting. Live rates come
from the local session journals: `acc_token_usage` scans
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

### Super shortcut audit for the unread task cycle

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

The [confirmed-completion regression coverage](tests/unviewed_confirmed_coverage.md)
documents the public CLI checks and their runner. X11 operations are simulated
so verification leaves desktop focus and user acknowledgement state untouched.

### Rate-limit announcements

`agent-command-center monitor` automatically queues one spoken announcement
per harness instance (the CX account for Codex) when its first auto-continue countdown,
account quota block, or explicit rate-limit/HTTP 429 error is detected.
`agent-command-center watch-sessions-once` performs the same check during one
scan. All tracked harness families share this path, including providers that
report a throttle without publishing an account countdown.

The message names the harness instance and known reset time, for example:
“Codex instance 2 rate limited. Reset in 4 hours and 15 minutes at thirteen
thirty-seven.” The tracker log records the same local reset time in 24-hour
digital form, such as `13:37`; speech uses natural clock wording, including
“oh” for single-digit minutes and “midnight” or “noon” when appropriate.
Other harnesses use names such as “Claude instance 1” and “OpenRouter instance
1”. Reset timing is included only when known, rounded up to whole minutes.
Rate-limit speech omits project and workspace announcements. Speech uses the
session's configured
voice and the existing `agent-tts` engine and mute settings, and is queued
asynchronously so it cannot hold up tracking. Other announcement types retain
their configured workspace behavior.

All sessions on one harness instance share a persistent announcement record:
opening another terminal, countdown ticks and tracker restarts do not repeat
the same announcement. Each CX account remains independent. A fresh timed
block after the saved reset can announce even if an earlier terminal has closed.
Otherwise, recovery rearms the instance only when all its observed sessions
are running or done, every previously blocked session is present, captures
are available and the account quota is unblocked. A healthy sibling, missing
pane, unsent draft or interruption cannot rearm an instance on its own. Missing or stale status
snapshots preserve the deduplication state; existing session records migrate
without replaying their announcements. Quiet account probes,
drafts, ordinary task prose, capacity notices and unrelated server failures
do not trigger rate-limit speech. The public command regressions and their
runner are documented in
[tests/rate_limit_announcements_coverage.md](tests/rate_limit_announcements_coverage.md).

### Finish announcements

ACC delegates speech to `agent-tts`. On X11, start, finish, and input-request
announcements use the agent terminal's current workspace, numbered from 1.
For tmux agents, the engine resolves the terminal attached to that agent's
session instead of trusting a stale inherited `WINDOWID` or desktop focus.
Tracker-generated announcements pass the tracked process's terminal context
so the monitor's own workspace cannot be substituted. Moving a terminal is
reflected in later announcements; detached or unresolvable terminals and
sessions attached on multiple workspaces announce "on an unknown workspace".

The public orchestration commands are
`agent-command-center announce --event <event> --voice <voice> --project-name <name>`
(where `<event>` is `start` or `finish`) and
`agent-command-center clarify --voice <voice> --project-name <name>`.
`ATTS_ANNOUNCE_WORKSPACE=0` disables the workspace suffix.

A tracked turn has one start and one finish claim. For Codex-family sessions,
a prompt hook or a matching native rollout can claim the start. A native
completion gives the Stop hook up to 10 seconds, then the tracker can
announce the finish for that account even while other agents are running.
Late and duplicate hooks share those claims. The account home and
conversation isolate direct hook announcements in the same project.
Independent turns can use identical wording and still play in sequence.

`agent-command-center turn-complete` and `agent-command-center announce --event finish`
use the same completion handler for a tracked turn. A direct announcement
matches the inherited run token and, when recorded, the launch feature key.
The `finish` command retires a wrapper when its process exits. The OpenCode
plugin forwards submitted prompt text and the native message ID so the tracker
can associate workflow progress and speech with that turn. It also records the
exact OpenCode conversation for reopening from the ACC session picker, even
when that conversation predates the current wrapper. It reports an
unsuccessful completion on idle after a matching assistant error. OpenCode
questions and permission requests use the same project-based clarification
speech as other tracked harnesses. While an OpenCode request remains
unanswered, ACC shows `ATTN` with the awaiting-user-answer reason in
`acc model-status --json` and the session displays. The native plugin uses
the internal `turn-input waiting|answered --token TOKEN --turn-id ID
--request-id ID` command to update that state. OpenCode subagents and quiet
probes are excluded. Vibe uses its native agent hooks.

When the last running agent completes, ACC plays one announcement, such as
“All agents finished with Project widget done with testing.” The tracker uses
the last agent's completion message, cached feature title, or usual fallback
wording. If the status publisher sees a tracked completion first, it gives the
end hook up to 10 seconds to deliver the announcement, then uses the same
wording itself. A late hook for that turn does not replay the message.

If a rate limit stops the last running agent, ACC includes the reason in the
same announcement, for example, “All agents finished. Codex instance 2 rate
limited. Reset in 2 minutes.” When other agents are still running, the limit
keeps its own announcement.

When a provider reports that the selected model is at capacity, ACC keeps
the session pending and holds the “All agents finished” announcement until
the capacity wait clears and no work remains.

When the running count reaches zero without a known completion or rate-limit
reason, ACC says “All agents finished.” A new tracked turn or an in-flight
terminal indicator can arm the next announcement. A pending answer can hold
the cycle open for the turn that was already running. A parked question, idle
startup, terminal redraw, or completed goal stays quiet. A hook-confirmed
in-flight turn stays active through transient completed footers until a turn
end, stop, interrupt, or rate-limit wait. After reboot, ACC starts the
announcement count from current activity. While the tracker records a turn
start, the status display can update and completion speech waits for the
saved turn state. A live Vibe spinner or an already tracked question can keep
that count above zero while the tracker reconnects to the resumed turn. The
standalone `agent-tts` engine coalesces repeated global playback requests and
honors silent mode.

### Silent mode

`acc silent` mutes every TTS announcement across ACC harnesses and per-turn
hooks. The same setting applies to Codex account shortcuts `cx1`–`cx9`; they do
not keep separate mute flags. Start, follow-up, finish, clarification, rate-limit,
and warning speech all receive this shared setting, including detached
announcements from the tracker monitor. Switching state speaks its own confirmation line
— "silent mode enabled / unmuted" — that always plays, even while muted, so the
toggle is audible. The confirmation omits the terminal workspace suffix.

```bash
acc silent on      # mute all announcements
acc silent off     # restore announcements
acc silent toggle  # flip the current state (default action)
acc silent status  # print "on" or "off"
agent-command-center silent status  # same, through the dispatcher directly
codex-agents-silent toggle           # same, via the shell helper
```

These commands delegate to the `agent-tts` engine, which owns the toggle. The
state uses ACC's shared state directory, `~/.local/state/codex-agent-tracker`
by default, and is stored in its `silent` file. Every speech call receives the
same directory as the mute command, so a standalone `agent-tts` setting cannot
accidentally override ACC mute. The directory follows
`ACC_TRACKER_STATE_DIR`; `ATTS_STATE_DIR` can override the engine state
directory. The `ATTS_SILENT` environment variable (legacy `ACC_SILENT` still
honored) overrides the persisted flag for a single invocation
(`ATTS_SILENT=1 …` mutes, `ATTS_SILENT=0 …` forces sound). While muted, voice
clips are still synthesized and cached — only playback is skipped — so the first
announcement after unmuting has no extra latency.

The optional agent taskbar status always shows a bell at its far left, even
when no agent windows are open. Click it to mute or unmute announcements across
all instances, using the same shared setting as `acc silent toggle` (or
`acc silent on` / `acc silent off`). A slashed bell means muted; a regular bell
means announcements are enabled. It updates during normal status polling,
including while its menu is open. The per-invocation environment overrides above
still apply. `acc model-status --json` exposes the effective setting as
`announcements_muted`.

### TTS speed

`agent-command-center speed` reads or updates the shared Kokoro speech-speed
multiplier. The default is `1.5`; setting a value persists across daemon and
per-turn hooks.

```bash
agent-command-center speed          # print the current speed
agent-command-center speed 1.25     # set speech speed to 1.25x
acc speed 1.25                      # same, via the shell helper
codex-agents-speed                  # print the current speed
```

These commands delegate to the `agent-tts` engine; the state persists to
`~/.local/state/agent-tts/tts-speed`. `ATTS_SPEED` (legacy
`ACC_TTS_SPEED`) overrides it for a single invocation.

### TTS volume

`agent-command-center volume` reads or updates the shared Kokoro playback volume
percentage. The default is `1000%`; ACC converts the percentage to ffmpeg dB gain
for the generated voice clip.

```bash
agent-command-center volume         # print the current volume
agent-command-center volume 1000    # set voice volume to 1000%
agent-command-center volume 1000%   # same
acc volume 1000                     # same, via the shell helper
codex-agents-volume                 # print the current volume
```

These commands delegate to the `agent-tts` engine; the state persists to
`~/.local/state/agent-tts/tts-volume`.

To force a fixed volume for the running tmux service, set `ATTS_VOLUME_PERCENT`
(legacy `ACC_TTS_VOLUME_PERCENT` still honored) before rerunning
the installer and restart the tracker service; otherwise source the generated
`.config/codex-agent-tracker/env` file in new shells and use `acc volume` to
persist a per-user override.

## Architecture

`scripts/codex-agent-tracker` is the main CLI. It records live agent state in `~/.local/state/codex-agent-tracker/state.json`, watches Codex session logs, updates queue state, and renders the tmux monitor.

`scripts/agent_command_center_activation.py` owns prompt instruction lookup.
Agent launches do not modify project `AGENTS.md` files or plugin caches.

`lib/codex_agent_tracker.sh` is the shared installation boundary. The standalone installer calls `configure_codex_agent_tracker()` from this file, which keeps service generation and shell-helper creation single-sourced. Both installation paths deploy the Python modules through `lib/install_tracker_modules.sh`; add a new importable script to its list once. Split scripts load their `<name>_*.py` siblings through `scripts/sibling_loader.py`.

Kitty prompt-title generation lives in the sibling [`linux_kitty_terminal_description`](https://github.com/mikaeltorni/linux_kitty_terminal_description) repository. ACC installs and uses it when available, checks `OPENROUTER_API_KEY` dynamically from this repository's private `.env` (or `OPENROUTER_API_KEY` / `OPENROUTER_ENV_FILE` / `~/.config/linux-kitty-terminal-description/openrouter.env`) on every attempt, and skips calling the helper or API when no key is configured. Without `OPENROUTER_API_KEY`, categorization is disabled (keeping the taskbar logo default white) and sessions/windows are named with the agent kind (such as `(codex)` or `(claude)`). When `OPENROUTER_API_KEY` is configured, ACC uses the neutral title `Task` while a summary is pending or if summarization fails. Adding `OPENROUTER_API_KEY` to `.env` later enables naming and categorization on the next attempt without restarting. The title monitor promotes a session-scoped summary while preserving a manually chosen title. The original prompt remains available for copying. Successful initialization titles are cached for the runtime session and reused by finish TTS; session scoping prevents concurrent agents in the same project from crossing their announcements.

Launchers start the agent while automatic titles resolve in the background.
The terminal shows `Task` while a summary is pending.
A supplied title such as `ca -luna -l "fix upload retries" -t "Upload retries"`
is available immediately. The title helper retries an upstream HTTP 429 once
after one second. Missing credentials, billing errors, malformed replies, and
a repeated throttle leave the neutral title in place.

Local/Qwen starts as soon as the queue reserves an available slot. Set
`ACC_QWEN_HANDOFF_DELAY` to add a handoff delay in seconds.
It defaults to zero. See `acc help env` for the runtime settings.

Fresh terminal launches retain their linked Linux Keyboard Workflows In Progress note
when its CLI prints diagnostics before its final JSON reply. A failed process
or invalid final reply leaves the launch usable without retrying note creation.
Use `acc sessions list --plain` to inspect registered sessions; the rename
command below replaces an existing session's description without restarting it.

Terminal titles read `AI description - worktree`. The repository name is not a
separate segment: worktree directories are already named `<repo>-wt-<task>`,
and a main-checkout session shows the literal `no worktree`. When that session
has established two or more distinct linked Git worktrees (typically by
editing across sibling repositories), the Kitty title appends `·N` beside the
worktree identity — for example `·2`. A session with fewer than two linked
worktrees has no mark. The GNOME agent status taskbar does not show this mark.

To rename the AI summary, focus a tracked CLI window on the X11 desktop and
press **F2**. The inline editor opens with the current summary and the caret
at the end. Press **Shift+F2** to start with an empty draft. Edit the draft
with the same hotkeys as a console line: Left/Right, Home/End, **Ctrl+Left**,
**Ctrl+Right** (or **Alt+b**/**Alt+f**) to jump over a word, **Ctrl+a**/**Ctrl+e**
for the start/end, **Ctrl+u**/**Ctrl+k** to kill to the start/end, **Ctrl+w**
to delete the previous word, plus Backspace and Delete. Hold **Shift** with any
movement key to select text — **Ctrl+Shift+Left**/**Ctrl+Shift+Right** select
whole words, **Ctrl+Shift+Home**/**End** (or **Ctrl+Shift+a**/**e**) select to
the start/end — then type or press Backspace/Delete to paint over
the selection. **Enter** saves the replacement; **Esc** cancels and
keeps the original summary. An empty draft also leaves the summary unchanged.
Editing keys are captured by the editor while it is open. The saved summary
updates the window title and the linked Linux Keyboard Workflows In Progress entry,
preserving the task text and worktree identity. In Notes, **F2** edits the AI
summary only for a selected In Progress task with a registered ACC session.

While the inline editor is open, the banner shows the changeable task
categories with their hotkeys directly below the rename line —
**Alt+1 feature**, **Alt+2 bugfix**, **Alt+3 docs**, **Alt+4 query**,
**Alt+5 config**, **Alt+6 refactor**, **Alt+7 test**, **Alt+8 prompt**,
**Alt+9 other** (pressing the same Alt+number again clears the pick), plus
**performance** as a bare tenth entry — only Alt+1..Alt+9 exist, so the tenth
category has no hotkey and is picked via `--category`, a title word, or the
AI — plus a
note that when none is selected the AI picks the category automatically from
the new title and this session's prompt history. After **Enter** saves, the
chosen category flashes for a moment at the window's top-left corner, e.g.
`Category: bugfix (Alt+2)` or `Category: feature (AI picked from the new
title and session context)`.

From the GNOME ACC taskbar, hover a registered agent's instance tile and
press **F2**. The title becomes an editable field in the same hover card,
with the current title selected. Below the field the reconfiguring component
lists the same categories with their **Alt+1..Alt+9** hotkeys on the first
nine and **performance** as a bare tenth entry, plus a hint
that the AI picks one from the new title and the session context when none is
selected. Type the new title, optionally press an Alt+number, then **Enter**
to save, or **Esc** to cancel. The chosen category — manual or AI — flashes
briefly at the top-left of the hover card.

Hold **Super** over the tile to show the full first and latest user prompts
from console history above the normal details. A one-prompt session shows its
prompt once. The preview preserves the user’s line breaks and inline image
labels such as `[Image #1]`. Both the preview and console history omit native
attachment wrappers and paths, ACC image-reading instructions, workflow setup,
and provider-generated context. A smaller grey line like `... 1 ...` shows how
many prompts are skipped. Adjacent prompts are separated by `...`. Scroll over
the tile to read long prompts, and release **Super** to return to the ordinary
hover card.

The same console keys can act on the hovered registered agent even when
another window has focus. This works with or without **Super** held. **F2**
renames and **Shift+F2** starts an empty title. With Linux Keyboard Workflows running,
the other instance-scoped keys open their usual review, copy, transfer,
history, account, directory, and note actions. **F7** opens the desktop-wide
STOPPED Codex batch picker.

Clicking the top-right activity-age/Git-status box (when the session has unpushed,
unreviewed commits) and pressing **F3** both use the exact linked worktrees that the
selected session recorded editing. A session can have worktrees in several repositories.
With the managed workflow enabled, the agent adds an `## Edited worktrees`
section to its assigned workflow file after its first project edit and records
each edited checkout's absolute Git root as a Markdown bullet. Paths can be plain
text or enclosed in backticks. Use the linked checkout's root, such as
`/home/me/projects/.worktrees/app/app_fix-menu`. ACC skips primary checkouts
and missing paths. A read-only follow-up or a list with no valid linked roots
keeps the previous editing turn visible.

ACC lists the newest valid turn first in `review_worktrees`. As background Git
checks finish, ACC appends earlier worktrees from the same session that still
have unpublished commits. Each checkout appears once. The first path sets the
current checkout and terminal title even if the CLI stays in its launch directory.
The ↑ badge counts unique unpublished commits across those paths. Completing
another step or merging locally does not clear it.

Subagents keep their own plans in `<workflow file without .md>.agents/*.md`.
ACC adds their numbered code rows to the parent's progress display and
includes their `## Edited worktrees` in the review list. A subagent's rows replace
the parent's rows with the same Feature key. Background task notices and subagent
messages continue the current plan. When a new user request archives the parent
plan, finished subagent plans are archived with it and unfinished ones stay visible.

For Antigravity sessions whose workflow plan omits
`## Edited worktrees`, ACC falls back to linked Git worktrees targeted by
`edit_file` or `write_file` in that session's transcript (still excluding
read-only activity and primary checkouts). Other older sessions without
recorded edits, and changes made directly in a shared primary checkout, have no
automatic session review.
The outgoing badge excludes unpublished history inherited when the task branch
was created.

The same operation is available from the shared CLI:

```bash
acc sessions rename [--category CATEGORY] SESSION_ID "New summary"
acc help sessions
```

`SESSION_ID` is the stable ACC session id; quote multi-word summaries. Blank
summaries and unknown ids are rejected. Summaries are limited to 180 characters.
`--category` accepts one of `feature`, `bugfix`, `docs`, `query`, `config`,
`refactor`, `test`, `prompt`, `other`, `performance` (the F2 editors map the
first nine to Alt+1..Alt+9).
Without `--category`, a category word named in the new title wins (so
"largest bugfix ever" is a bugfix); otherwise a custom prompt classifies the
new title together with the session's recent prompts through the
`kitty-terminal-description generate-json` helper (a local keyword fallback
covers offline runs). On success the command prints `category=` and
`category_source=` (`manual`, `title`, `ai` or `fallback`) on stdout so the
taskbar popup and the console banner can flash the choice, pushes the new
title and category into the taskbar payload immediately (the periodic
publisher would otherwise pick it up on its next tick), and stores the
category beside the session's feature label for the status bar.

`agent-command-center sessions worktrees` prints every repository identity
together with its linked worktree name and path for the focused Kitty window's
session. Linux Keyboard Workflows's `§tw` (`§` then `T` then `W`, so it does not
prefix-clash with `§tn`) shows that same focused-session list in the Phrase §
overlay. `--all` lists every recorded session.

The worktree segment of a live title prefers a pane already rooted in a linked
worktree, then validated structured tool activity from that provider's session
log. This lets an agent launched from a main checkout show the linked worktree
where its tools actually operate, including a worktree in a routed sibling
repository, without treating pasted paths or tool output as worktree evidence.
For Vibe (`child-*` projection sessions) and Claude (`<session_id>/subagents/*.jsonl`),
linked worktree discovery also follows child subagent transcripts so multi-repo
work delegated to subagents is published with the parent session.
Sessions launched directly inside a linked worktree, including context-transfer
receivers, retain that assignment when their pane later returns to the main
checkout for deployment.

Kitty launches initialize titles without `--title`, which would freeze the
desktop title at launch. The live rescan updates the tab, terminal, and native
OS window title through a silent Kitty helper, including windows already open
with an older fixed title; no terminal restart is required.

`linux_lmstudio_local_agents` owns the LM Studio AppImage, model registry,
downloads, boot script, and serving service. ACC retains an optional delegated
`lm_studio` component for standalone fallback and exposes
`qwen3_8_27b_model` as a separate opt-in component. The Qwen model component is
off by default, so default installs do not download model weights.

`configs/lmstudio/defaults.sh` is the source of truth for Agent Command Center
defaults, including Local/Qwen homes, Codex status-line entries, TTS URLs, LM
Studio model settings.

`lib/qwen_codex.sh` owns only the Qwen/Local Codex wrapper installation, model
catalog generation, and Qwen config regeneration. Global Codex/Claude/Cline CLIs and
Programming-skill source installation remains outside ACC; `acc pp` owns the
explicit native skill lifecycle for ACC harness homes and discovers the current
source checkout contents at runtime.
The generated base `qwen` wrapper embeds the shared terminal reset helpers and
restores terminal modes before returning to the shell, including Codex/Kitty
keyboard protocol cleanup, so queued QA completions do not leave the console in
an encoded-key state.

Model-catalog generation uses `configs/lmstudio/defaults.py` from this repository. Installer-checkout defaults are kept only as a compatibility fallback for older layouts.

## Environment variables

All environment variables owned by this repository use the `ACC_` prefix.
They were renamed from the legacy `AGENT_COMMAND_CENTER_*` and `CODEX_AGENT_*`
names to `ACC_*` (for example `AGENT_COMMAND_CENTER_SESSIONS` → `ACC_SESSIONS`,
`CODEX_AGENT_TRACKER_STATE_DIR` → `ACC_TRACKER_STATE_DIR`). Before the installer
writes `~/.config/codex-agent-tracker/env` (sourced from `~/.bashrc`), it prints
a notice when a variable already exists in the current environment, `~/.bashrc`,
`~/.profile`, `~/.zshrc`, `/etc/environment`, the systemd user environment, or
the existing env file (see `acc_env_notices` in `lib/codex_agent_tracker.sh` and
the `ACC_SESSIONS*` notices in `lib/agent_sessions.sh`).

The table below lists the owned variables; the most common shell overrides are
also summarized under [Configuration](#configuration).

| Variable | Meaning | Default | Where read/written |
| --- | --- | --- | --- |
| `ACC_DIR` | ACC checkout the installed wrappers/services run from | installer `SCRIPT_DIR` | `scripts/install_standalone.sh`, `lib/codex_agent_tracker.sh` |
| `ACC_COMMAND` | command-center binary name | `agent-command-center` | `lib/codex_agent_tracker.sh` |
| `ACC_SERVICE_NAME` | ACC systemd user unit | `agent-command-center-tmux.service` | `lib/codex_agent_tracker.sh`; written to tracker `env` file |
| `ACC_STATE_DIR` | ACC state directory | `ACC_TRACKER_STATE_DIR` | `lib/codex_agent_tracker.sh`; written to tracker `env` file |
| `ACC_TMUX_SESSION` / `ACC_TRACKER_TMUX_SESSION` | ACC tmux session / tracker tmux session | `agent_command_center` / `codex_agents` | `lib/codex_agent_tracker.sh`; written to tracker `env` file |
| `ACC_TRACKER_COMMAND` / `ACC_TRACKER_SERVICE_NAME` | tracker binary / user unit name | `codex-agent-tracker` / `codex-agent-tracker-tmux.service` | `lib/codex_agent_tracker.sh`; written to tracker `env` file |
| `ACC_TRACKER_STATE_DIR` | tracker state root (sessions, workflow, history) | `~/.local/state/codex-agent-tracker` | `scripts/codex-agent-tracker`, `lib/*`, `scripts/*.py`; written to tracker `env` file |
| `ACC_TRACKER_STATUS_COMMAND` / `ACC_TRACKER_MONITOR_COMMAND` / `ACC_TRACKER_RESTART_COMMAND` | shell commands baked into the tracker env file | `codex-agents-status` / `tmux attach …` / `systemctl --user restart …` | written to tracker `env` file in `lib/codex_agent_tracker.sh` |
| `ACC_TRACKER_LIB` / `ACC_TRACKER_NO_AUDIO` | tracker lib path / audio disable flag | per install | `lib/codex_agent_tracker.sh`, `scripts/codex-agent-tracker` |
| `ACC_HARNESS_REFRESH_SERVICE_NAME` | boot unit that rebuilds harnesses | `acc-harness-refresh.service` | `lib/codex_agent_tracker.sh`, `lib/agent_sessions.sh` |
| `ACC_QWEN_PARALLELISM` | concurrent Local/Qwen turns | `1` | `lib/codex_agent_tracker.sh`; written to tracker `env` file |
| `ACC_QWEN_HANDOFF_DELAY` | delay before Qwen handoff | — | `lib/qwen_codex.sh` |
| `ACC_SESSIONS` / `ACC_SESSIONS_RESTORE_ON_BOOT` | session wrap on/off; restore at boot | `1` / `0` | `lib/agent_sessions.sh`, `lib/codex_agent_tracker.sh`; written to tracker `env` file |
| `ACC_SESSION_RUN` / `ACC_RAW_LAUNCH` / `ACC_SKIP_TRACKER` | launch-mode flags for wrappers | `0` | `lib/*_wrapper.sh`, `scripts/*.py` |
| `ACC_TTS_SPEED` / `ACC_TTS_VOLUME_PERCENT` | default Kokoro speed / volume (ATTS_* wins) | `1.5` / `1000` | `lib/codex_agent_tracker.sh`; written to tracker `env` file when overridden |
| `ACC_TTS_*` | other TTS knobs (voice etc.) | per engine | `lib/*`, `scripts/cat_tts.py` |
| `ACC_ANNOUNCE_DEDUP_SECONDS` / `ACC_ANNOUNCE_WORKSPACE` | announcement de-dup window / workspace announcements | — | `scripts/agent_status_publisher*.py` |
| `ACC_INSTALL_LMSTUDIO` / `ACC_INSTALL_TTS_ANNOUNCEMENTS` | installer component toggles | `0` | `installer/components.sh`, `scripts/install_standalone.sh` |
| `ACC_KITTY_BACKGROUND_LOGO` / `ACC_KITTY_BACKGROUND_LOGO_OPACITY` | Kitty console background logos | `1` / `0.16` | `scripts/kitty_background_logo*.py` |
| `ACC_USE_EXTERNAL_KITTY_DESCRIPTION` | use kitty-terminal-description for titles | `1` | `lib/*`, `scripts/*` |
| `ACC_LOG_DIR` / `ACC_ACTIVATION_SCRIPT` / `ACC_MONITOR_COMMAND` / `ACC_TMUX_KEEPALIVE_SECONDS` / `ACC_PASTE_CONTINUE_TIMEOUT` | logging dir / activation script / monitor cmd / keepalive / paste timeout | per install / `10` / `0.08` | `lib/*`, `scripts/*` |
| `ACC_RUN_ID` / `ACC_FEATURE_KEY` / `ACC_LABEL` / `ACC_INSTANCE` / `ACC_DISPLAY` | per-launch tracker metadata passed through the launch env | per launch | `lib/*_wrapper.sh`, `scripts/cat_launch_meta.py`, `scripts/codex-agent-tracker` |
| `ACC_MODEL_NAME` / `ACC_MODEL_EXPLICIT` / `ACC_LMSTUDIO_MODEL` / `ACC_QWEN_CONSOLE_MODEL` / `ACC_REASONING_EFFORT` | model selection for tracked launches | per provider | `lib/codex_wrapper.sh`, `lib/qwen_codex.sh`, `lib/*_codex.sh`, `scripts/*.py` |
| `ACC_AGENT_PROJECT_NAME` / `ACC_PROJECT_PATH` | project name/path passed to the tracker | per launch | `lib/*_wrapper.sh`, `scripts/cat_launch_meta.py` (renamed from `CODEX_AGENT_PROJECT_NAME` to avoid colliding with the existing `ACC_PROJECT_NAME` checkout variable) |
| `ACC_QUEUE_ID` / `ACC_FOLLOWUP_CHAIN` / `ACC_COMPLETION_MESSAGE` / `ACC_TERMINAL_DEVICE` / `ACC_SELECTED_SESSION_FILE` / `ACC_WORKSPACE` | queue/follow-up/completion/terminal metadata for tracked launches | per launch | `lib/*_wrapper.sh`, `scripts/*.py` |
| `ACC_PP_<HARNESS>` / `ACC_PP_V2_<HARNESS>` / `ACC_PP_CA` / `ACC_PP_DEFAULT_SKILLS` | per-harness prompt-action overrides / default skill set | see [Configuration](#configuration) | `scripts/programming_prompts_*.py`, `lib/codex_agent_tracker.sh` |

Cross-repository variables ACC reads or writes are named with their owning
repository's prefix, so this checkout never collides with the owner:

| Variable | Owner | Purpose |
| --- | --- | --- |
| `KBW_NOTES_FILE` / `KBW_IN_PROGRESS_NOTE_ID` / `KBW_STARTUP_RESTORE` / `KBW_PROJECT_DIR` / `KBW_NOTES_GIT_CONFIG` | `linux_keyboard_workflows` | phrase-automation notes linkage (notes file, in-progress note id, startup restore flag, project dir, notes-git config) passed to tracked launches |
| `LMLA_ADD_MODELS` / `LMLA_MAIN_MODEL` / `LMLA_USER_SERVICE_NAME` / `LMLA_BIN_DIR` / `LMLA_DOWNLOAD_MODELS` / `LMLA_ENABLE_LOCAL_SERVICE` / `LMLA_BOOT_CONTEXT` / `LMLA_BOOT_GPU` / `LMLA_BOOT_PARALLEL` / `LMLA_DAEMON_SETTLE_SECONDS` / `LMLA_SERVER_START_EXTRA` / `LMLA_CUDA_VISIBLE_DEVICES` / `LMLA_LLM_RUNTIME_ALIAS` | `linux_lmstudio_local_agents` | LM Studio local-agent serving knobs; `configs/lmstudio/defaults.sh` here mirrors the same names that repo defines |
| `ACC_LMSTUDIO_LOCAL_AGENTS_DIR` / `ACC_LMSTUDIO_LOCAL_AGENTS_REPO_URL` | this repo | location/clone URL of the `linux_lmstudio_local_agents` checkout ACC delegates the optional model component to |
| `ACC_CATALOG_LMSTUDIO_MODEL` | this repo | internal env pass from `lib/qwen_codex.sh` to `scripts/generate_model_catalog.py` (renamed from `LMSTUDIO_MODEL`; `ACC_LMSTUDIO_MODEL` is a separate per-launch var) |

Names that are deliberately **not** env vars and keep their spelling:
`LMSTUDIO_CODING_AGENT_*` / `LMSTUDIO_CONTEXT` / `LMSTUDIO_AUTOCOMPACT` are
Codex `config.toml` keys, `LMSTUDIO_AUTOCOMPLETE_*` are keys of
`linux_programming_setup`'s `configs/lmstudio/autocomplete.env` product file,
and `PHRASE_AUTOMATION_ROOT` is a path constant to the separate
`phrase_automation` repo.

## Configuration

Common environment overrides:

| Variable | Default | Purpose |
| --- | --- | --- |
| `ACC_TMUX_SESSION` | `agent_command_center` | tmux session name |
| `ACC_TRACKER_TMUX_SESSION` | — | tmux session used by the tracker service (separate from the ACC session) |
| `ACC_TRACKER_STATE_DIR` | `~/.local/state/codex-agent-tracker` | tracker state root (workflow plans, scrollback, history DBs) |
| `ACC_STATE_DIR` / `ACC_SERVICE_NAME` | `~/.local/state/agent-command-center` / tracker service unit | ACC service state and unit name |
| `ACC_CLI_WINDOW_ENV_FILE` | tracker `env` file | per-window env file read for `ACC_CLI_WINDOW_*` markers |
| `ACC_QWEN_PARALLELISM` | `1` | concurrent Local/Qwen turns |
| `ACC_TTS_SPEED` | `1.5` | default Kokoro speech speed before `acc speed` persists a value |
| `ACC_TTS_VOLUME_PERCENT` | `1000` | default Kokoro voice volume before `acc volume` persists a value |
| `ACC_TRACKER_STATE_DIR` | `~/.local/state/codex-agent-tracker` | tracker state/log directory |
| `ACC_PROJECT_DIR` | current checkout root | current Git checkout (or current directory outside Git), refreshed before each Bash prompt |
| `ACC_PROJECT_NAME` | current checkout name | basename used to form the project-specific ACC variable |
| `ACC_<PROJECT>_DIR` | set after visiting a project | project-specific path shorthand, such as `ACC_INSTALLATION_SCRIPTS_DIR` |
| `ACC_PROJECT_SHORTCUT` | empty when unconfigured | current directory shortcut from the configured directory bindings, such as `kwad` |
| `ACC_PROJECT_SHORTCUTS_FILE` | `~/projects/linux_keyboard_workflows/default.json` | JSON directory bindings such as `cpa`. Falls back to the former automation registry if the new checkout is absent. |
| `ACC_CODEX_INSTANCE` | `1` | ChatGPT Codex account instance for `ca`/`cx`/`cr`/`cac` and bare `codex` (`ca2` or `cx2` sets this to 2; `1` is `~/.codex`) |
| `ACC_USE_EXTERNAL_KITTY_DESCRIPTION` | `1` | use `kitty-terminal-description` for prompt title summaries when installed |
| `ACC_KITTY_BACKGROUND_LOGO` | `1` | enable faint per-harness background logos in outlined Kitty agent consoles (`0`, `false`, `no`, or `off` disables) |
| `ACC_KITTY_BACKGROUND_LOGO_OPACITY` | `0.16` | faint logo opacity in `(0, 1]` for Kitty console backgrounds |
| `PROGRAMMING_PROMPTS_DIR` | `~/projects/programming_prompts` | source tree used by `acc pp`; skills are discovered below the configured family roots |
| `ACC_WORKFLOW_FILE` | per wrapped session | stable path to the current plan in tracker state, refreshed for idle prompts and updated in place for active follow-ups |
| `ACC_PP_DEFAULT_SKILLS` | `v2:commits,v2:worktree,v2:workflow,v2:docs,v2:testing,v2:srp,v2:commenting,v2:logging,v2:debug` | evidence-backed V2 policies enabled after provider setup across ACC harnesses; manually selected skills remain intact |
| `ACC_PP_<HARNESS>` | unset | ORIGINAL per-harness prompt action override; use `CA`, `CCA`, `CLA`, `QA`, `OA`, `NA`, `OCA`, or `GA` |
| `ACC_PP_V2_<HARNESS>` | unset | V2 per-harness prompt action override using the same harness suffixes |
| `LMSTUDIO_CODING_AGENT_MODEL` | `qwen3.8-27b` | Local/Qwen coding model key used when the optional model component is selected |
| `LMLA_DOWNLOAD_MODELS` | `1` | allow downloads of selected catalog models when the optional model component runs (owned by `linux_lmstudio_local_agents`) |
| `LMLA_DAEMON_SETTLE_SECONDS` | `8` | wait after `lms daemon up` before loading models (owned by `linux_lmstudio_local_agents`) |
| `LMLA_LLM_RUNTIME_ALIAS` | CUDA llama.cpp runtime alias | optional LM Studio runtime selection (owned by `linux_lmstudio_local_agents`) |
| `QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT` | `86016` | Local/Qwen token count that triggers automatic context compaction |
| `QWEN_CODEX_PICKER_HANDOFF_TIMEOUT` | `120` | seconds `qr` waits for a resume-picker selection before leaving Qwen in control |
| `CLAUDE_MODEL` | `~/.claude/settings.json` model | Exact Claude model forwarded as `--model` and persisted across tracked tmux launches |
| `CODEX_TTS_VOICE` | `af_aoede` | Codex launch metadata voice override (energetic female; distinct from every other harness voice) |
| `GROK_TTS_VOICE` | `af_kore` | Grok launch metadata voice override (energetic female; distinct from Local/Qwen `af_heart`) |
| `GROK_CODEX_MODEL` | `grok-4.6` (when unset) | Exact Grok model forwarded by `ga`, resume aliases, and bare `grok` when no model flag overrides it |
| `NVIDIA_CODEX_MODEL` | `deepseek-ai/deepseek-v4-pro` | NVIDIA Codex (`na`/`nvi`) model on the NVIDIA build API |
| `OPENROUTER_API_KEY` | — | Optional OpenRouter API key (read dynamically from this repo's private `.env` or environment on every naming attempt; when unset, no API calls are made, sessions use agent-kind names such as `(codex)`, and the taskbar logo stays default white) |
| `ACC_OPENROUTER_ENV_FILE` | `<primary checkout>/.env` | Private `.env` path checked dynamically on every window-naming attempt for optional `OPENROUTER_API_KEY` |
| `NVIDIA_API_KEY` | — | NVIDIA build API key (from this repo's `.env` or the environment) |
| `NVIDIA_CODEX_TTS_VOICE` | `af_sarah` | NVIDIA agent launch metadata voice override |

ACC exposes the current project path directly in interactive shells. From a
project or one of its subdirectories, use `echo "$ACC_PROJECT_DIR"` to print
the checkout root or `cd "$ACC_PROJECT_DIR"` to return to it. ACC also keeps a
project-specific variable after you visit that project, so the installation
scripts checkout can be reused with `cd "$ACC_INSTALLATION_SCRIPTS_DIR"`.
Names are derived from the directory name, uppercased, and prefixed with
`ACC_`; for example, `webar-demo` becomes `ACC_WEBAR_DEMO_DIR`. These variables
are owned by ACC and do not replace Linux Keyboard Workflows's environment variables.
When the current directory matches a configured directory binding, use
`echo "$ACC_PROJECT_SHORTCUT"` to print its shortcut—for example, `kwad` for
`webar-demo`. ACC reads the existing directory-binding JSON when available and
leaves the variable empty when no binding matches.

Wrapped launches handed off from Linux Keyboard Workflows persist its in-progress
note id and notes-file identity in the ACC session registry. Recreated tmux
sessions therefore retain the same interface link across tracker restarts and
reboots. Fresh wrapped Claude launches also receive a provider-native
`--session-id` before the process starts; this keeps concurrent same-project
conversations bound to their own registry rows instead of racing for Claude's
newest transcript during later reopens.

An existing wrapped session can be continued in a new agent without stopping
the source. Run `agent-command-center sessions browse` in a terminal, highlight
the source with Up/Down, and press `t`; or pass its stable registry id/tmux name
directly with `agent-command-center transfer --source-session ID`. ACC derives
the active worktree from the selected pane and keeps the old tmux session alive
while it launches the receiving context. The receiver gets a persisted,
target-specific authorization and is instructed to call
`agent-command-center sessions close-transfer-source` after takeover. That
command accepts no session argument, refuses to close the caller, and removes
only the source named by the receiver's own registry metadata.

The browser's `t` action opens the same receiver picker used by
`agent-command-center transfer-menu --source-session ID`. Up/Down select the
agent, ordinary typing adds optional transfer instructions, Left/Right edit
that text, and Enter confirms. Choosing Codex opens an Up/Down stage for the
registered `CX1`, `CX2`, … accounts (including login/label status). Providers
with a shared ACC model catalog then open an Up/Down model stage; the current
configured model is highlighted when it matches a catalog row. A final
Up/Down reasoning stage shows only the effort levels supported by that
provider/model pair and highlights the provider default; models such as Grok
Composer that expose no reasoning control skip it. Escape walks back one
stage. Provider, model, and effort rows come from ACC's shared catalogs, so
supported choices do not drift between entry points. The direct `transfer`
command accepts the equivalent `--codex-instance N`, `--model MODEL`, and
`--effort LEVEL` overrides.

Linux Keyboard Workflows's global **F6** key calls
`agent-command-center transfer-window --title TITLE`. Pass the exact title
published by a registered session, or use `transfer-window --session-id ID`
to select a registered session directly. The blue desktop overlay uses the same
palette as the Codex account picker and lists available destinations
from other harnesses using the current usage-poller snapshot. For example, a
Codex window can offer Mistral Vibe and Google Antigravity. A Vibe or
Antigravity window can offer separate CX1 and CX2 rows for the corresponding
Codex logins. Use this menu when you want to open the receiver immediately.

The optional instructions field at the top has focus when the menu opens.
Type a handoff or leave it blank. Use **↑ / ↓** to highlight a destination
while editing. Press **Enter** or **keypad Enter** to confirm the highlighted
row. The menu closes before the receiver starts. **Esc** cancels. Clicking
away keeps the menu open with your draft and selection intact.

Use the dropdowns or the same shortcuts as Notes inside the menu.

| Keys | Action |
| --- | --- |
| `Ctrl+V` | Paste text into the instructions, replacing any selection. |
| `Ctrl+A`, `Shift+Home` / `Shift+End`, `Shift+←` / `Shift+→`, `Ctrl+Shift+←` / `Ctrl+Shift+→` | Select all, to either end, by character, or by word. |
| `Ctrl+C` / `Ctrl+X` | Copy or cut the selected text. |
| `Ctrl+Shift+V` | Attach the PNG or JPEG image on the clipboard. Repeat for more images. |
| `Alt+K` / `Alt+L` | Select the previous or next model for the highlighted destination. |
| `Alt+,` / `Alt+.` | Lower or raise reasoning effort by one supported level, stopping at either end. |
| `Alt+M` / `Alt+E` | Cycle forward through models or effort levels. |

Switching CX accounts keeps your choices. Changing models keeps a compatible
effort or selects the new model's default. Models without adjustable reasoning
show **Not applicable**. These choices apply only to this transfer.

Attached images appear as thumbnails under the instructions; click one to
remove it. The receiver gets them the same way as `--image` files. If the
clipboard has no usable image, the menu says why and stays open. Clicking a
destination or dropdown leaves the text shortcuts working.

To check these keys with real input, run
`DISPLAY=:N /usr/bin/python3 tests/check_transfer_input.py` on a disposable X
display such as Xvfb. It needs `xdotool` and `xclip`, and replaces that
display's clipboard.

For example, press **F6**, type the next step, highlight CX2, choose GPT-6.1
Sol and Max, then press **Enter** to open the receiver's console.

Each measured usage window shows
the percentage remaining on a red-to-green scale, with red at 0%, yellow at
50%, and green at 100%. The menu accepts one activation at a time. After a
transfer, close the receiver console before transferring again from the same
source. Linked Linux Keyboard Workflows notes follow the receiver's harness,
model, effort, CX account, and worktree when the optional Notes bridge is available.

`agent-command-center transfer-stopped` opens a CX destination picker and then
starts transfers together for each live Codex session pinned to a secondary
account (`CX2`–`CX9`) whose published phase is `STOPPED`. It uses the same
Up/Down, Enter, and Esc controls as the individual transfer picker; Esc cancels.
When the global hotkey finds no eligible windows, ACC shows a desktop notice.
The batch uses the same
transcript and worktree transfer path as an individual transfer, checking all
phases again immediately before launching. Sessions already tagged as
transferred and sessions on the selected destination are skipped. If an existing
session on the destination shows a usage-limit wait, the batch refuses to start.
The source remains available until its receiver closes it through the normal
transfer workflow. The picker confirms each receiving
tmux session exists, then brings the last receiver terminal into view on its
project workspace, or on the source window's workspace when the project has no
saved assignment. Other receivers remain available through Super+S. A launch
that produces no receiver, no attached terminal, or a Codex usage-limit wait is
reported as a failure. A failed receiver stays available for diagnosis; the
source keeps its ACC note link and can be transferred again.
When a receiver closes its old source, that handoff does not announce the old
agent's task as newly finished.

Linux Keyboard Workflows's global **F5**, then **Enter**, copies the focused registered
ACC session's **F6 handoff prompt**, including the current transcript-file path,
worktree instructions, and selected skills, for pasting into Cursor. It uses the
same transfer builder, not the original launch text or a shell command. Clipboard
export omits the receiver's source-closing instruction; no terminal is opened,
closed, or relaunched, and no note is marked transferred. A notification confirms
the clipboard write. The bridge is `agent-command-center copy-window --title TITLE` or
`agent-command-center copy-window --session-id ID`. The shared CLI also supports `agent-command-center transfer --source-session ID --copy`.

Run `agent-command-center prompt-history` from a wrapped ACC console to open a
wide, scrollable popup with each user turn and its last completed agent reply.

Use `agent-command-center prompt-history --session-id ID` to select a registry
session explicitly, or `agent-command-center prompt-history --title "WINDOW TITLE"`
to select a console by its published title. Title lookup checks live tmux titles
before reconstructing them from session metadata, so the focused F8 shortcut can
still resolve a console whose displayed worktree label is older than its transcript.
When multiple live consoles share a title, use the session ID. Add `--json` to
any of these forms for the title, chronological prompts, and discussion turns
instead of the popup.

The popup shows attached images as thumbnails below their prompt; click one to
open it in the default image viewer. Existing sessions work too, as long as the
image is still in the transcript or its file still exists. Otherwise only the
`[Image #1]` marker remains. `--json` lists image files per prompt in
`prompt_images` and per user turn in `images`. The files are private copies in
`~/.local/state/codex-agent-tracker/prompt-images/`.

F8 and `prompt-history --json` show the launch prompt once. Codex image
references, Claude Code goal confirmations, and replayed Vibe messages do
not add extra entries. Sending the same text again creates a separate turn.
Claude Code background task notifications, local command output (such as `/usage`),
and interrupt markers are left out, so the last prompt is always one the user sent.

ACC commands save their compiled modules in `__pycache__` next to the installed
scripts, so the hover preview and Kitty guide start faster after the first run.
Python recompiles a module when its source file changes.

Codex objectives recorded as user goal updates appear as `/goal` prompts in
chronological order. When Codex omits the launch objective from its transcript,
ACC can still show the original prompt saved in the session registry. Hold
Super over the session's bottom-bar tile to preview the first and latest prompts.

A transferred session inherits the prompts and replies of its source, including
earlier transfers in the chain. The generated handoff prompt is never shown in
the Super preview, F8, or `prompt-history`. The conversation history has a separate
`Transferred from <agent> session` row instead, and any extra instructions
given with the transfer appear after it as a normal user message. ACC saves the
source's history location on the receiver, so inherited prompts remain after the
source session is closed. Receivers whose source was closed before this was
added show `Session transferred` and only their own prompts.

The popup takes at most three quarters (75%) of the screen: it uses 75% of the
focused window’s width and height and is centered over it, leaving about 12.5%
on each edge, and when no active window is available it uses 75% of the primary
monitor’s work area. A window geometry hint hard-caps it at 75% of the active
monitor’s work area, so even a window frame larger than the screen — or a manual
resize — can never push the popup past 3/4 of the screen. Taller
content scrolls inside the popup behind an always-visible vertical scrollbar on
its right edge, like a web page. Linux Keyboard Workflows’s F8 history overlay uses
the same focused-window centering and adjusts its page length to fit.
Codex-family turns show the model and reasoning effort recorded for that prompt;
these values follow model or effort changes made during the session. JSON `turns`
include the per-turn `model` and `effort` fields when the transcript records them.
An “Agent finished in …” line between them repeats the model and effort recorded
for the completed reply, and shows the sum of completed Codex work intervals
recorded by native turn lifecycle events, excluding idle time, plus the number
of agent messages. When those intervals are unavailable
(including for other providers), it shows the count alone. JSON turns carry
recorded UTC timestamps for dated prompts, finish lines, and replies; the
focused Linux Keyboard Workflows overlay displays them in local time.
The popup keeps live counters for logical transcript lines above and below
the visible region; each counter reaches zero at its end of the history.
`--session-id ID` selects a registered session explicitly, and `--title TITLE`
selects the exact published Kitty title. Focused-title lookup first compares the
published task description, then checks only matching sessions' worktree titles;
the changing `·N` worktree-count suffix does not prevent a match. Add `--json` to
print the title,
prompt array, and ordered `user`/`agent` turns for desktop overlays without
opening a dialog. Codex-based, Claude, Grok, Cline, and OpenCode
transcript readers include follow-up prompts when the provider has written them;
the original launch prompt remains available while a transcript is pending.
Sessions never borrow prompts from a
different runtime id. Press **Esc** or the **Close** button to dismiss the popup.
Within the popup, **Ctrl+Up** and **Ctrl+Down** jump directly to the previous or
next message; unmodified arrow keys continue moving line by line.

Every receiving session is stored with ACC's reserved `context-transfer`
session tag and appears as `[#context-transfer]` in the session browser. Once
the receiver tmux is live, the old source also gains ACC's reserved `trasfered`
tag and appears as `[#trasfered]` until it is closed. These markers are generated
from transfer authorization metadata and are not user-supplied project or note
tags. When the source is linked to a Phrase
Automation note, ACC carries that exact linkage into the receiver and invokes
Linux Keyboard Workflows's internal transfer marker; the note's reserved
`context-transfer` provenance tag is not exposed through its user tag menu.

### Per-project workspace, monitor, and tile routing

Every project tagged in Linux Keyboard Workflows's Projects menu carries a desktop
workspace, and a workspace can additionally be pinned to a monitor (Left Ctrl +
Left Alt + `1`–`6`) and a half-screen tile. ACC reads its shared project catalog
and Phrase's workspace placement settings for every tracked launch. An agent
started from the command line (`ca`, `cca`, `cla`, and the other harnesses), or
an ACC-owned window reopened from Super+S, uses the project's workspace,
monitor, and tile regardless of where the command was issued. For example,
launching an ACC task from workspace 2 routes its new terminal to ACC's assigned
workspace 5. When that workspace has no monitor override, new launches use
GNOME's primary monitor (monitor 2 on this desktop), rather than the screen
holding the focused window. For a fresh session, an explicit workspace monitor
takes priority over the primary display.
The primary monitor is detected from GNOME's logical display order; if the
session bus or display information is unavailable, ACC leaves the monitor
unchanged and still applies the workspace assignment. Existing windows keep
their workspace and monitor.

ACC remembers each attached agent terminal's actual monitor automatically,
including moves made by dragging the window or using monitor hotkeys. Reopen
that session with **Super+S**, Notes **Ctrl+Shift+R**, Notes **Enter**, or
`acc sessions attach SESSION_ID` and its
terminal returns to the remembered connected display. This preference wins
over the workspace monitor; the project's workspace and tile still apply.
Display identity is saved in `sessions/registry.json` under the tracker state
directory, so monitor renumbering and uniquely identifiable panels moving to
another connector retain the preference. A disconnected or unreadable display
uses the configured workspace monitor, then the primary display. No manual
save command is needed. Notes reopening uses the same saved display resolver,
so its final batch placement keeps the saved monitor instead of overriding it
with the workspace's default monitor. Display discovery also works when the
launcher runs inside a Python virtual environment without GNOME bindings.

If a Vibe context transfer closes before ACC records a Vibe conversation ID,
reopen its bookmark with **Super+S** or `acc sessions attach SESSION_ID`.
Choose **Retry transfer** to open the saved prompt in the original worktree.
Vibe may ask whether you trust that folder before it starts a conversation.
Once Vibe reports a conversation ID, subsequent opens resume that conversation.
Unstarted transfers require a manual retry after login.

After graphical login following a reboot, Linux Keyboard Workflows automatically
reopens saved sessions for unbenched **In Progress** tasks, including sessions
whose tmux panes disappeared. Recovery runs once per boot in the background
and starts eligible attaches concurrently. Each saved session gets at most one
window, and startup skips already attached windows. Automatic startup reopening
returns each session to its remembered monitor, including GNOME monitor 1. A
session whose remembered monitor is missing or unknown avoids monitor 1 and uses
the primary display or another connected monitor. If no alternative can be
verified, the window is not reopened automatically. ACC keeps the remembered
monitor while that display is absent or windows are still being restored after
standby. Manual reopening also uses the
remembered monitor. Historical and ambiguous bookmarks are not launched; a
note without an identifiable saved conversation remains available for explicit
recovery. When Notes reopens sessions through `acc sessions attach SESSION_ID`
at login, skipped restores report a nonzero exit status without opening an
error dialog. Each ACC attach reports its window IDs after mapping and placement.
Once the concurrent attaches finish and placement is confirmed, Notes applies
the Super+T grid in one background request across the restored windows'
workspaces and monitors. A terminal whose exact position the AFK watcher saved
stays out of that grid and returns to its own position instead. An X11 terminal for a session hidden in the ACC taskbar
starts minimized in Kitty and stays out of that grid. Each minimized console's
ACC border, badges, and workflow panel disappear with its window. Open its
workspace recovery menu in the taskbar and Ctrl-click its tile to show the
terminal and its overlays again.

### Optional background pane recovery

`acc sessions restore` restores missing detached tmux panes for eligible saved
conversations. It never opens terminal windows. This applies to every harness,
including Antigravity. Notes handles In Progress windows independently.

Set `ACC_SESSIONS_RESTORE_ON_BOOT` in
`~/.config/codex-agent-tracker/env`. The default `0` disables bulk recovery.
Use `1` for all harnesses or a comma-separated list of harness names to
limit recovery. For example, to recover only Codex and Vibe panes at login, set

```sh
export ACC_SESSIONS_RESTORE_ON_BOOT=codex,vibe
```

The login service waits for the harness refresh, which preserves this setting
and atomically replaces `agent-command-center` and `codex-agent-tracker`
so both commands remain executable during the refresh.
An unknown name or a legacy `harness:SESSION_ID` pin disables the entire
selection. Replace any old pin with `0` to keep bulk recovery off. To open a
saved session yourself, find its full ACC ID with `acc sessions list --plain`
and run `acc sessions attach SESSION_ID`. Login recovery skips missing or
conflicting native conversation IDs.

Both login paths start recreated Codex panes on the account underlined in
the taskbar. Ctrl-click a CX tile or run `acc ca instance priority N` to choose
that account. ACC preserves each exact conversation and its native goal when
it switches accounts. A missing or conflicting conversation prevents an
automatic account switch and skips that startup restore. With the priority
cleared (`acc ca instance priority clear`), login uses each session's saved
account.

ACC checks the model-and-reasoning status line every two seconds in tracked
Codex, Local/Qwen, OpenRouter, NVIDIA, and API panes. This poll runs independently
of dashboard refreshes. Changes from native effort hotkeys or the model picker
are saved per session, including changes made between prompts. ACC reapplies
the saved setting after reboot when Notes, **Super+S**,
`acc sessions attach SESSION_ID`, or opt-in `acc sessions restore` reopens
the session. If the exact conversation in the saved account has
a newer native settings checkpoint, ACC applies that effort instead. For
continuous sampling, keep `model-with-reasoning` in the Codex TUI status line.

When either login path restores a missing non-Codex pane, ACC can continue a
turn recorded before the reboot. It requires the exact saved conversation ID
and that session's workflow checkpoint. Local, OpenRouter, NVIDIA, and API
can also recover an uncaptured conversation ID when exactly one native
rollout matches the recorded launch. Sessions without a unique identity stay
available for manual recovery. For these providers, ACC also checks the latest
native turn before sending a continuation. A completed turn or a cancellation
outside shutdown keeps the session idle even if ACC missed the end event.
An eligible interrupted turn gets a short continuation prompt in the saved
conversation and keeps its existing workflow plan. An abort recorded during
shutdown remains eligible after reboot. When the live shutdown marker is
missing, ACC checks the previous boot's system journal. The recovery window
starts when logind initiates shutdown and ends when the system journal stops
after `shutdown.target`, or at `shutdown.target` if no later stop is recorded.
Shutdown evidence applies to the recorded interruption time. If the same workflow
is interrupted again after a replay, ACC checks the new end independently.
For Local, OpenRouter, NVIDIA, API, Grok, and OpenCode, ACC can also use the
matching native turn's abort time if it missed the end event. Grok's native
shutdown event can confirm the interruption on its own. ACC saves the
effective `GROK_HOME` at launch and checks the same store after reboot.
Grok turns with a recorded completion, a manual cancellation, or an
outstanding permission prompt stay idle. ACC reopens Vibe interactively with the recorded conversation ID. It
replaces saved session selectors and removes the original positional prompt,
`-p` or `--prompt` value, or `--prompt-file` option. It also removes the original
`--worktree` request so Vibe can reopen the checkout saved with that conversation.
ACC verifies the transcript directory reported by Vibe and uses its saved
storage location when reopening at login. Managed launches preserve
`VIBE_SESSION_LOGGING__SAVE_DIR` across tmux. If a bookmark has no reported path,
ACC checks the saved override or the default directory under `VIBE_HOME`.
A relative `VIBE_HOME` is resolved from the saved launch project.
Vibe gets the first chance to resume an open turn. When Vibe confirms that it
resumed the saved turn, ACC marks it active under the existing workflow so its
completion can be tracked. If the recovery receipt arrives after the startup
hook, the tracker picks it up on a subsequent scan and binds the live wrapper
to the same conversation and turn.
If the same turn resumes after a confirmed system shutdown, ACC clears its
old interruption so the original workflow can show the turn as active again.
If ACC missed the live finish, the exact completed turn in Vibe's saved
journal can close the workflow during login or native reopen.
Vibe finish hooks use the native turn ID when available so a delayed finish
can only close its own turn.
If Vibe ends the same turn during login reopen because there is no work left
to replay or the app server retired the turn on restart, ACC waits briefly for
an empty composer in the new detached pane and submits a continuation there.
Blank rows in Vibe's multiline composer count as empty.
ACC can also continue work after a saved retryable provider failure. For a
truncated stream, a connection failure without an HTTP response, or an
interruption without a recognized restart reason, ACC can confirm shutdown
using Vibe's saved end time and the system journal. Turns stopped by a token
or price limit stay idle.
Vibe's ACC hook confirms the native conversation ID before recording the
continuation and letting the prompt reach the model. A refused resume leaves the
workflow checkpoint as it was. Completed work and canceled Vibe turns reopen
without an added prompt. ACC checks OpenCode's saved messages before continuing
the latest turn. A completed reply or an unanswered question or plan confirmation
keeps the session idle. A recorded abort requires evidence of system shutdown.
ACC saves OpenCode's effective `XDG_DATA_HOME` at launch and uses the same
database to find, verify and recover the conversation.
Interactive OpenCode continuations open in mini mode so the saved session
receives the prompt on OpenCode 1.x.
ACC saves Cline's storage environment, including `CLINE_DIR` and
`CLINE_DATA_DIR`, so history lookup and reopening use the launch settings.
For local Cline sessions, ACC checks the exact conversation in the saved
session index or manifest, including sessions outside the recent history list.
The resume command keeps Cline's original `--config`, `--data-dir`, and
`--cwd` options so the lookup and resume use the same local store. Remote
backends use Cline's history command. ACC also preserves the exact conversation
selected by `clr`, including for older bookmarks with the ID in their saved
launch command. At login, when no matching pane is already live, the newest
explicit bookmark takes precedence if several point to the same conversation
in the same project.
Cline 3 discards positional prompts when resuming by ID. ACC waits up to ten
seconds for an empty chat composer in the newly restored, detached pane before
sending the continuation. If the composer stays unavailable or a client
attaches first, the session stays open for manual input.
ACC records the effective Claude Code configuration directory at launch.
At login, it uses that directory to verify and reopen the saved conversation,
including launches with a custom `CLAUDE_CONFIG_DIR`. A saved successful
final reply keeps the session idle even if Claude did not save its turn-duration
record. An unanswered question or a pending plan approval also keeps it idle. Automatic continuation reuses the saved Claude
conversation ID even when the original launch used `--fork-session`.
The `ccra` picker saves the exact selected conversation for login recovery.
When several Claude bookmarks in a project refer to that conversation, the
newest explicit resume takes precedence if no matching pane is already live.
For Claude Code, Grok, and OpenCode, ACC records the continuation when the
native prompt hook reports that the CLI received it.
Ordinary manual attachment reopens the session without the login continuation.

Finished tasks keep their unread state across reboot. Once a session's CLI
window reopens, its flashing outline and bottom-bar completion indicator
resume with the same finish. Focusing that terminal acknowledges the completion,
and acknowledged completions stay cleared after a reboot.

The tracker samples attached terminals every five seconds and waits ten
seconds after opening a session for launch placement to settle before saving.
Leave a moved terminal open for a polling interval before closing it. Display
observation and placement require the GNOME session bus and an X11 window
accessible through `xdotool` or ACC’s current-boot published terminal geometry;
older-boot geometry is ignored. Unavailable probes preserve the last saved
preference and never prevent attaching the agent.

Phrase-owned In Progress windows use Phrase
Automation's equivalent placement path, and the
two paths are drift-guarded by
`tests/test_workspace_placement_parity.py`. Projects without a workspace tag
use workspace **6** by default, editable with `acc dws N` (workspace numbers 1–10).
Linux Keyboard Workflows shows inherited assignments as `W6 (default)`. `acc dws`
shows the effective choice; `ACC_DEFAULT_WORKSPACE=N` overrides it for a process.
Settings live in `~/.config/agent-command-center/projects.json`, or the path
selected by `ACC_PROJECTS_FILE`. Explicit project assignments take priority.

Use `acc ws N` from a registered repository (or any subdirectory/linked
worktree) to assign it to workspace N. `acc ws` reports its effective assignment;
`acc ws --clear` returns it to the default. Unknown repositories are rejected; register them with `acc projects add [path]` first.
`acc projects` / `acc projects list` prints the catalog as JSON. `acc projects
add [path]` registers the current repository by default, with optional
`--name "Project Name"`, `--label TAG`, and `--color R,G,B`. Repeated registration
keeps the existing id and metadata. Subdirectories and linked worktrees resolve
to the primary checkout. The existing 50-project limit applies.

ACC owns the shared catalog independently of Linux Keyboard Workflows. Existing
Phrase project ids, colors, ordering, and extra fields are adopted on the first
project edit, and its menus keep managing the same metadata. Listing and ACC
registration never rewrite the notes document. The catalog records its original
notes path so unrelated exported notes documents keep their own project metadata.

Terminal assignments and Linux Keyboard Workflows's existing workspace menu share
ACC metadata; reading or assigning from ACC does not rewrite notes. If such a session later gains
its first linked worktree, the title monitor places its attached terminal using
that project's assignment. Later title updates leave manual window moves alone.

Placement always applies the workspace first (`xdotool
set_desktop_for_window`), then the monitor, then the tile — the same order
Linux Keyboard Workflows uses. Monitor and tile moves go through the active
`monitor-window-hotkeys@local` GNOME Shell extension over `gdbus`. A launch
that opens a new terminal is identified by that terminal's process id; a launch
that attaches in place — a Phrase-branded notes window, or an ACC provider
window of the same kind — is identified by the launching window's own
`WINDOWID`. Both paths use the project's assigned workspace, monitor, and tile.
Once a new terminal is on its destination desktop, ACC asks
`automatic-window-tiling@local` to apply the Super+T application grid on that
window's workspace and monitor without changing the active workspace or focus.
New terminals with an inherited assignment use the configured default workspace
and are gridded there. The detached placement runner does this for `ca1` and
the other provider commands; in-place attaches use the same assignment.
Use `acc help ws` for the routing rules and assignment examples. Updating an
assignment with `acc ws N` affects future launches without moving existing
windows.
A command-line launch from a generic Kitty still opens a new
`kitty-acc-agent-<kind>` window even when the project has Phrase notes env
vars, so every provider — Grok, Codex, Claude, Mistral Vibe, and the rest —
keeps its own taskbar icon. Vibe windows use the mistral mark that the ACC
taskbar already shows for vibe CLI sessions. If that Kitty process
exits before its window maps — for example when GLX cannot create a context —
ACC tries the next installed emulator, starting with GNOME Terminal, and
closes the console you typed in only after a replacement stays up. When every
emulator fails, the original console stays open and the tmux session remains
available from Super+S. The installer supplies both
command-line dependencies and routing soft-fails without disrupting the agent
launch if the extension is unavailable.

Linux Keyboard Workflows's live monitor can also record a model selected after launch
from any ACC runtime status row (Codex, Claude, OpenRouter, NVIDIA, Local/Qwen,
Cline, Grok, or OpenCode). ACC stores that observed id in the registry and
reuses the runtime's native model flag when recreating the tmux session. Codex
display labels from the status row (for example, `GPT-6.1-Sol`) are resolved to
their catalog model IDs (`gpt-6.1-sol`) before storage and on restore of older
session records.

Numbered `qwen1..qwen10` and `codex1..codex10` wrappers are retired.

`ca` and `cr` launches announce as Codex Agent while using the Codex runtime.
`ga`, `gr`, `gra`, and `gac` use Grok's distinct `g` prefix. `ga` seeds the
interactive TUI with a positional prompt, `gr`/`gra` use `--continue`, and the
automated commit command `gac` uses headless `--single` mode. `ga`, `gr`, and
`gra` auto-prefix `/goal` by default (suppress with `-ng/--no-goal` or the
`goal-default` setting); all four still accept `-g/--goal` to force the prefix.
`qa`/`qr` launches keep Local/Qwen queue behavior.
Queued Local runs restore terminal modes after Codex exits, then show a
`qwen follow-up>` prompt in the invoking terminal. Entering text resumes the
latest Local session through `qr`; empty input exits. Follow-up-launched `qr`
turns are marked as the same prompt chain, so the wrapper regains control and
shows the next `qwen follow-up>` prompt after each completed Local turn. The
prompt waits indefinitely for user input (no timeout), allowing arbitrarily long prompts to be entered. Direct follow-up turns also watch the selected
session log for a new `task_complete` event, so the prompt chain continues even
if the external monitor is restarted or unavailable.

Running `qr` without a prompt opens Qwen's full `resume --all` picker in the
current terminal. After a session is selected, the wrapper detects the new
Qwen shell snapshot, interrupts the Codex TUI, and returns to the normal
`qwen follow-up>` prompt for that selected thread. If no selection is detected
within `QWEN_CODEX_PICKER_HANDOFF_TIMEOUT`, Qwen remains in control.

Agent window statuses are sampled independently of process scanning, log watching,
and announcements, with a 200 ms target polling interval. After a login or
monitor restart, the first status tick runs before scanning and the optional
collectors start, so the taskbar refreshes first; a blocked first tick holds them
back for at most 15 seconds. Slow external probes can extend a tick. Saved sessions are checked against one live tmux inventory;
closed bookmarks do not add individual tmux probes. Draft status appears on its
own console once the live composer contains one non-whitespace character;
untouched placeholders and whitespace-only input do not count. The account
rate-limit poller cannot hide a typed draft, while active in-flight work and
other blocked or queued-reset states keep their existing phase. Both compact
and full Codex status footers, including standalone warning hints, are excluded
from draft text even when a blank line separates them from the composer. Draft
status is per console, so typing in one terminal does not change sibling windows
in the same workspace.

## Development

### Function Documentation

Every Python function, including test helpers, must have a concise docstring
that states its responsibility. Every shell function must have a concise
responsibility comment immediately above its definition. The test suite
enforces both requirements in `tests/test_function_documentation.py`.

### Release checks

Run the locked test environment with `uv run --locked --extra test pytest -q`.
On Ubuntu, the AFK dashboard tests also need `python3-tk` for the Python
interpreter used by pytest, and the Cairo and Pango runtime libraries.

Run `python3 -m pytest -q -s tests/test_harness_startup.py` to time launch
through the shared dispatcher into a dummy runtime. The check uses isolated
tmux sessions and a simulated slow title helper. It exercises all nine
launcher families with zero model calls. The Codex case selects GPT-6 Luna
and low reasoning.

```bash
python3 tests/check_standalone_support.py
bash tests/check_mt_stack_install.sh /path/to/mt_stack /path/to/programming_prompts
```

The second check uses the real installers with a temporary home and fixture
providers. It exercises workstation preview, installation, reconfiguration,
and installed CLI help and session listing.

The native workstation check ran on Ubuntu 24.04.5 with GNOME on X11. It
verified Node.js 22 provisioning, the tracker service and monitor tmux session,
and version commands for Codex, Claude Code, Cline, Grok, opencode, and Vibe.
It exercised package installation without provider credentials. The local
Codex fork builds from source by default. Allow time and memory for Cargo,
or consult Linux CLI Setup for the prebuilt npm option.

### Logging And Debugging

- Tracker lifecycle and diagnostic events go through `append_log()` and are
  written to `.log/events.log` with timestamps.
- TTS generation and playback diagnostics go through `append_voice_log()` and
  are written to `.log/voice.log`.
- Python setup tools use their leveled `log()` or `_log()` helper for
  diagnostics; normal command output remains on stdout and warnings/errors go
  to stderr.
- Shell installation code uses the shared `log`, `msg`, `timed_start`, and
  `timed_end` helpers instead of ad hoc debug output.
- Log messages should identify the operation and include relevant identifiers,
  status codes, paths, or exception text. Do not log credentials, tokens, or
  complete environment payloads.

### TTS Development Overlay

Run tests:

```bash
python3 -m pytest -q
python3 tests/test_activation_module.py
python3 tests/test_standalone_install.py
bash -n scripts/install_standalone.sh lib/codex_agent_tracker.sh scripts/agent-command-center
```

The Grok goal-clock regression and retained timer checks can be run with
`.venv/bin/python -m pytest -q tests/test_grok_goal_clock.py tests/test_active_task_clock.py tests/test_agent_status_publisher.py tests/test_padded_pane_status.py tests/test_agent_run_start.py tests/test_acc_model_status_bar.py`.
The cases and expected observations are recorded in
[Grok goal-clock coverage](tests/grok_goal_clock_coverage.md).

The compact-pane regression checks cover Grok subagent waits, taskbar counts,
running timers, completed output, and historical markers:

```bash
env -u ACC_CODEX_INSTANCE .venv/bin/python -m pytest -q tests/test_padded_pane_status.py
```

Saved image-session resumes, the native argument-parser reproducer, and related
session behavior are checked with:

```bash
.venv/bin/python -m pytest -q tests/test_session_image_resume.py tests/test_agent_sessions.py tests/test_padded_pane_status.py
```

Grok launches through `ga`, `gr`, `gra`, `gac`, or bare `grok` retain ACC's
registered run token through the generated wrapper. Native `UserPromptSubmit`
and parent `Stop` hooks forward to `agent-command-center turn-start` and
`turn-complete`, producing one start/finish pair per turn, including follow-up
prompts. A one-use wrapper ownership marker is consumed before native Grok
runs, so nested agents stay suppressed and cannot complete their parent.
Informational commands remain silent. Existing Grok processes keep their
inherited environment until the conversation is resumed under the updated
wrapper; updating the installer does not change that live environment.

Run the isolated generated-wrapper regression with:

```bash
env -u ACC_CODEX_INSTANCE .venv/bin/python -m pytest -q tests/test_grok_wrapper_lifecycle.py
```

It executes the real generated launcher and public tracker hook commands with
an isolated native CLI stand-in and captured TTS calls. Cases and retained
checks are recorded in [Grok wrapper lifecycle coverage](tests/grok_wrapper_lifecycle_coverage.md).
After changes to the wrapper, rerun the installer to regenerate it and restart
`agent-command-center-tmux.service`.

The pytest session hook mutes tracker announcements and disconnects tests
from the invoking desktop. It clears inherited window IDs, Kitty control
settings and display connections so a simulated launch cannot move the
terminal you are typing in. Normal ACC launches still follow project
workspace and monitor assignments.

Run the placement isolation checks from the project root with

```bash
.venv/bin/python -m pytest -q tests/test_test_environment.py tests/test_agent_sessions_create_wrap.py
```

Tests that start their own Xvfb server can set `DISPLAY` in a fixture.
For GUI checks that need an existing window manager, set the pytest-only
`ACC_TEST_X11_DISPLAY` to a disposable X11 display for that command.
For example, if a private GNOME test session runs on Xvfb display `:199`,
use `ACC_TEST_X11_DISPLAY=:199 .venv/bin/python -m pytest -q tests/test_help_overlay_window.py`.
Never point this variable at your working desktop.

After editing `scripts/codex-agent-tracker` or imported runtime modules, update the installed copy and restart the user tracker service:

```bash
cp scripts/codex-agent-tracker "$HOME/.local/bin/codex-agent-tracker"
cp scripts/agent_command_center_activation.py "$HOME/.local/bin/agent_command_center_activation.py"
chmod +x "$HOME/.local/bin/codex-agent-tracker"
systemctl --user restart agent-command-center-tmux.service
```

Verify:

```bash
grep 'agent_command_center_activation' "$HOME/.local/bin/codex-agent-tracker"
ps aux | grep codex-agent-tracker | grep -v grep
```

## Troubleshooting

- Runtime logs are stored under the repository-local `.log/` directory.
- Logs: `cat ~/projects/linux_agent_command_center/.log/events.log`
- Global plugins: `codex plugin list` and `claude plugin list`
- Voice logs: `cat ~/projects/linux_agent_command_center/.log/voice.log`
- Service status: `systemctl --user status agent-command-center-tmux.service`
- Restart monitor: `systemctl --user restart agent-command-center-tmux.service`
- If an AI title request is rate-limited, the agent starts with the neutral
  `Task` title, which also appears in its taskbar entry. The monitor adopts a
  successful title cached later for that same session and updates the session
  browser, terminal title, and taskbar together. It preserves custom titles,
  including concurrent F2 renames, and keeps the running conversation and
  workspace. Long descriptions use the same shortening on both surfaces.
- If `agent_status_publisher.log` repeatedly reports a Kitty border color
  error, refresh the `agent_tracker` component with
  `bash install.sh --select agent_tracker` and restart the monitor service.
- Terminal outlines pause while GNOME Shell restarts in place on X11 and resume
  about five seconds after its window list returns. Updates received meanwhile
  are applied afterwards. Without the pause, outline work slowed the restart.
- Attach monitor: `tmux attach -t agent_command_center`
- The monitor service should show `active (running)` and `tmux list-sessions`
  should include `agent_command_center`; the service runner recreates that tmux
  session if it disappears.
- If a terminal is already stuck printing `;...u` key fragments after a Local
  run, start a fresh shell or run `reset`; new `qwen` runs restore the terminal
  before returning.

## Frequently asked questions

### Can I install ACC without Linux Keyboard Workflows?

Yes. The installer, launcher commands, tracker, and session browser work on
their own. Install Linux Keyboard Workflows if you also want to launch or revisit ACC
sessions from Notes.

### Can I preview the install before making changes?

Run `bash install.sh --list-components` from the ACC checkout to see the available
components. In the Mt_stack checkout, use `--dry-run` with your workstation
selection to preview checkout and installer commands.

### Which project installs the native provider CLIs?

Linux CLI Setup owns the native command installations. ACC installs the
tracking-aware launchers and hands off authentication to the provider.

### How do I cancel a run and keep the agent open?

In an ACC tmux session started with `ca`, `cx`, or another tracked launcher,
press **Ctrl+C** once to cancel the current run. ACC checks the live progress
indicator and recent tracker status. If neither shows an active turn, ACC
ignores Ctrl+C. It also ignores repeats in that pane for 1.5 seconds after
forwarding an interrupt.

To leave Codex intentionally, enter `/exit`. Other agents keep their own quit
commands. Ctrl+C works normally in the shell after the agent exits and in
ordinary terminals outside ACC.

### How do I move console sessions between computers?

Install ACC on both computers with `bash install.sh --select agent_tracker`.
Connect and mount a USB stick. The enabled `acc-usb-backup.service` checks
every five seconds and makes an encrypted backup on each newly seen USB
volume, including volumes present when the service starts. Wait for the
finished `ACC-….acc` file before ejecting. Backups accumulate until you remove
them. Inspect failures with `journalctl --user -u acc-usb-backup.service`.

1. On the source, run `acc save` for an immediate extra snapshot. Both commands
   require exactly one mounted USB volume. See `acc help save`, `acc help load`
   or `acc help env`.
2. Keep the recovery code separately. Read it privately on the source with
   `cat ~/.local/state/codex-agent-tracker/transfer.key`. Losing it prevents
   recovery. Console histories can contain sensitive text and tool output.
3. On the destination, prepare the same projects and provider accounts.
   Initialize OpenCode first if the save includes its database records.
   Run `acc load`. Choose a number from the newest-first UTC list. A single
   save is selected automatically. Enter the source recovery code when asked.
   Only import saves you trust.
4. Reopen imported sessions from the normal session browser. ACC keeps existing
   files and session IDs, so loading a later save does not replace local work.
   Each import keeps the encrypted file as `incoming.acc` and the previous
   `registry.json` in a private timestamped directory under
   `~/.local/state/codex-agent-tracker/backups/transfers/`. The tracker state
   directory follows `ACC_TRACKER_STATE_DIR`.

The export includes ACC console metadata, workflow files and matching native
history in standard provider locations. It excludes project checkouts, sign-in
files, Notes documents and running processes. Entries lacking a captured
runtime ID or native history may have only metadata. Pause active writes for a
consistent snapshot. Both computers need enough temporary space for the archive.

ACC checks the installed transfer modules against the local checkout and
checks known upstream session changes without fetching. Compatible code
differences produce a warning. A stale installation or incompatible format
stops transfer. Update the older checkout with `git pull --ff-only` when
appropriate and rerun the installer before retrying.

### How do I find and reopen a tracked session?

Use `acc sessions list` to see the saved sessions or `acc sessions browse` to
open the picker. If you already know the ID, run `acc sessions attach ID`.

### What do I need for the desktop features?

The supported desktop setup is Ubuntu 24.04 LTS with GNOME. The monitor runs in
tmux. Desktop menus use GTK, and X11-specific placement and overlay features
also require their corresponding setup components.

## Contributing

Keep runtime behavior in this repository and cross-repository installer orchestration in MT Stack. Add tests before moving tracker behavior into a new module, and update this README when setup, commands, or module boundaries change.

## MT Stack membership

[MT Stack](https://github.com/mikaeltorni/mt_stack) lists this repository in its [public installer manifest](https://github.com/mikaeltorni/mt_stack/blob/master/repositories.json). You can select it from the hub or run its component installer from this checkout.

## Component selection

Run this repository's `install.sh` directly for an interactive component menu. MT Stack also passes component selections to the same installer.

```bash
bash install.sh                 # interactive component selection (TTY), else defaults
bash install.sh --default       # install all default-on components, no prompts
bash install.sh --all           # install every component, no prompts
bash install.sh --select a,b    # install exactly these component ids
bash install.sh --select qwen3_8_27b_model  # opt in to the LM Studio Qwen model
bash install.sh --list-components  # print: id<TAB>label<TAB>default
```

In the interactive menu, **space** toggles a component, `a`/`n` select all
or none, and **Enter** installs the selection. Components:

| Component id | Description | Default |
|---|---|---|
| `codex_wrapper` | Tracking-aware Codex wrapper | on |
| `grok_wrapper` | Tracking-aware Grok wrapper | on |
| `lm_studio` | LM Studio local-agent serving (optional delegated install; the master installer exposes `linux_lmstudio_local_agents` directly) | off |
| `qwen3_8_27b_model` | Local LM Studio Qwen3.8-27B model and catalog configurator | off |
| `qwen_notify_hook` | Qwen notify hook refresh | on |
| `openrouter_notify_hook` | OpenRouter Codex (`oa`/`openr`) CLI install/refresh | on |
| `nvidia_notify_hook` | NVIDIA Codex (`na`/`nvi`) CLI install/refresh | on |
| `claude_integration` | Claude Code ACC project-instruction hook | on |
| `agent_tracker` | Codex agent tracker tmux service | on |
| `kitty_command_help` | Kitty Ctrl+F1 ACC command reference (requires `agent_tracker`) | on |
| `agent_sessions` | Agent tmux session list (Super+S; requires `agent_tracker`) | on |
| `afk_indicator` | AFK agent status display (idle dashboard + Super+letter hotkey; requires `agent_tracker`) | on |
| `rate_limit_startup` | Codex account boot rate-limit probes (`acc s`) | off |
| `pxpipe_proxy` | pxpipe Claude proxy (significantly reduces Fable 5 usage) | off |
| `kitty_titles` | Linked Kitty prompt-title summaries (OpenRouter, optional) | on |
| `git_identity` | Git/Claude/Codex/Vibe author identity & attribution | on |
| `tts_announcements` | Linked TTS engine + hooks; right arrow configures voices | off |
| `graphify` | graphify knowledge-graph CLI for Claude Code | on |

The mandatory core (`ISC_CORE`) delegates base CLI installation to
`linux_codex_claude_code_setup`.

### ACC-owned gsettings bindings

ACC registers GNOME custom keybindings under
`/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/` (added to
the `custom-keybindings` list) and adjusts two window-manager keys:

| Slot path | Binding | Command |
| --- | --- | --- |
| `…/custom-keybindings/acc-agent-sessions/` | `<Super>s` | `acc-agent-sessions` (session list, the Super+S entry point) |
| `…/custom-keybindings/acc-afk-status/` | `ACC_AFK_STATUS_HOTKEY` (e.g. `<Super>t`, friendly form accepted) | `acc-afk-status` (AFK status window) |

`org.gnome.desktop.wm.keybindings panel-main-menu` is cleared while
`kitty_command_help` runs (Kitty owns Ctrl+F1 for the ACC command reference) and
restored on uninstall; `switch-group` is temporarily taken for the
Super+Above_Tab (`Super+§`) next-unviewed-task accelerator and restored when
the selection extension is disabled. Ctrl+Super+1–0 / Shift+Ctrl+Super+1–0
focus ACC window badges 1–10 / 11–20 (disabling GNOME's own dock shortcuts for
those chords).

Per-skill registrations and enablement are stored in
`~/.local/state/codex-agent-tracker/settings.json` (or below
`ACC_TRACKER_STATE_DIR`). Skills under the three managed source roots
are discovered automatically. To register a skill elsewhere, add an entry
like this; `source` is relative to `PROGRAMMING_PROMPTS_DIR` unless absolute:

```json
{
  "programming_prompts": {
    "skills": {
      "v2": {
        "review": {
          "source": "custom/review/SKILL.md",
          "title": "Review checklist",
          "enabled": {"ca": true, "cca": false}
        }
      }
    }
  }
}
```

Use `config_names` (or `aliases`) in that entry when a provider exposes the
skill under additional catalog names. Each launch reports enabled skill names
as separate provider-native references after the user prompt; no skill names
are embedded in the ACC source.

The `graphify` component installs the [`graphifyy`](https://pypi.org/project/graphifyy/)
CLI pinned to `graphifyy==0.9.124` as an isolated `uv` tool (`~/.local/bin/graphify`) and registers the graphify
skill with Claude Code only. Re-running the installer removes leftover
non-Claude skill/plugin/rule copies — including `~/.codex/skills/graphify`,
the shared `~/.agents/skills/graphify` directory Codex still loads, Cursor
(`~/.cursor/rules/graphify.mdc`, `~/.cursor/skills/graphify`), and other
per-CLI leftover folders — while preserving the shared CLI and Claude
registration. It also registers the user-level Claude Code `PreToolUse`
hook-guard, so every project consults the knowledge graph before raw search/read
sweeps. The guard is a silent no-op in repositories that have no `graphify-out/`
graph.

Confirm it is active with:

```bash
graphify --version                                    # CLI present
ls ~/.claude/skills/graphify                          # skill registered
grep -c 'graphify hook-guard' ~/.claude/settings.json # 2 = hooks active
```

Inside Claude Code, `/graphify .` builds the graph for the current repo and the
skill appears in `/help` skill listings.

The default-off `pxpipe_proxy` tweak installs the public npm package
[`pxpipe-proxy`](https://www.npmjs.com/package/pxpipe-proxy)
([teamchong/pxpipe](https://github.com/teamchong/pxpipe)) into an isolated npm
prefix (`~/.local/pxpipe-proxy`) and runs its loopback service on
`127.0.0.1:47821`. Published 0.11.x+ includes `claude-opus-5` in the default
model scope alongside `claude-fable-5`. When the package is detected, the
installer enables the user service so it starts with Linux; Claude commands also
start it on demand as a fallback. An existing global install or package
previously fetched with `npx pxpipe-proxy` is still detected as installed without
downloading anything during detection. When detected, the Claude family (`cca`,
`ccr`, `ccra`, and `ccc`) receives `ANTHROPIC_BASE_URL=http://127.0.0.1:47821`;
the Codex family (`ca`, `cx`, `cr`, `cra`, and `cac`) continues through Codex unchanged.
This significantly reduces Fable 5 / Opus usage when those models are enabled in
the proxy dashboard.

The `git_identity` component re-applies your existing public Git author
identity (read only from `git config --global user.name`/`user.email` — never
from Claude, OpenAI, GitHub, SSH, or token credentials), disables Claude's
commit co-author trailer in `~/.claude/settings.json`, removes
deprecated `commit_attribution` entries and disables `codex_git_commit` across
`~/.codex/config.toml` and any `~/.codex-*/config.toml`, disables
Mistral Vibe commit attribution (`include_commit_signature = false`) across
`~/.vibe/config.toml` and any `~/.vibe-*/config.toml`, disables Cursor commit
attribution in an existing `~/.cursor/cli-config.json`, and installs a global
`commit-msg` sanitizer hook (`~/.git-hooks/`) that strips co-author trailers
from every agent (Claude, Codex, Vibe, Cursor, Grok, Cline, OpenCode, Qwen,
OpenRouter and others) while keeping human co-authors. It never creates
a commit or rewrites history. If a global `core.hooksPath` is already set
elsewhere it is preserved, and a missing global identity is reported and
skipped rather than invented.

Uninstalling `git_identity` removes the sanitizer hook and the `core.hooksPath`
pointer this installer set (a hooks path you redirected elsewhere, and any other
file in `~/.git-hooks/`, is left alone). Your author identity and the
Claude/Codex/Vibe/Cursor attribution settings are deliberately **not** reverted:
putting them back would re-enable AI co-author trailers and private-email
attribution you never asked for.

## Detect, reconfigure, and uninstall

This installer tracks what it has installed and can re-apply or remove it, so you
can refresh configuration after a repo update or cleanly back a feature out.

```bash
bash install.sh --detect            # show each component as installed|absent
bash install.sh --reconfigure a,b   # re-apply (idempotent) these component ids
bash install.sh --uninstall a,b     # uninstall these component ids
```

In the interactive menu (run `bash install.sh` on a terminal, or via the master
installer), already-installed components show a green `✓`. Select one with
**space** to **reconfigure** it (`~`), press **`u`** to mark it for **uninstall**
(`✗`), or press **`r`** to reconfigure every installed component at once. Detection
uses a live check where deterministic and otherwise an install receipt under
`${XDG_STATE_HOME:-~/.local/state}/isc/receipts/`; a component without a reversal
step simply clears that receipt on uninstall.

## Disclaimer

Agent Command Center is distributed under the [MIT License](LICENSE).
See the [project disclaimer](DISCLAIMER.md) for suitability and warranty information.

## Desktop placement and workflow checks

Automatic project workspace/monitor placement from terminal commands runs in the
background: it moves and tiles the terminal without activating its workspace.
Monitor/tiling requires the current MonitorWindowHotkeys extension, whose
`PerformWindowAction` API targets the terminal XID directly. An unavailable API
logs a placement failure without falling back to a workspace-changing activation.

`acc pp status --skill worktree --check -ca` verifies current instruction blocks
and native skill files in every registered Codex account. A saved enabled
selection alone does not pass: missing files, broken links, and stale copies
require reapplication with `acc pp enable --skill v2:worktree`.

## Global instruction snapshots

`scripts/programming_prompts.py` exposes `save_instruction_snapshot` for
assembling the persisted harness selection into its native global instruction
file. Codex snapshots cover every account registered with ACC. The canonical
assembler is owned by `programming_prompts/scripts/global_instructions.py`.

Fresh and queued launch prompts now retain the user text without automatic
skill lists or read-first preambles. Global instruction loading supplies
selected policies independently of the launch directory.

`bash install.sh --instructions-only` installs the shared `acc-build-instructions`
tool and ACC runtime modules, reapplies persisted selections to every harness
and registered Codex instance, and restarts the ACC tracker service. It performs
no provider CLI build and launches no agent. Normal installs package the same
tool. Codex homes receive a document budget of at least 1 MiB; custom
`CLAUDE_CONFIG_DIR`, `CODEX_HOME`, and `GROK_HOME` are included when configured.
Start a fresh session to load the regenerated files; an existing conversation
may retain its earlier startup context.

Use `acc pp configure` for the menu, `acc pp enable -v2 --skill commits,docs`
or `acc pp disable -v2 --skill docs` to change selections, and `acc pp rebuild`
to regenerate all snapshots without changing any selection. Harness selectors
(such as `-ca -cca`) narrow these operations. Defaults and selections are
persisted in `~/.local/state/codex-agent-tracker/settings.json` under
`programming_prompts`; `default_skills` records the installation baseline from
`ACC_PP_DEFAULT_SKILLS`. Reinstallation preserves configured choices.

Original and V2 policies can share a native skill name. For a policy with no
saved selection, ACC checks its managed instruction block or matches the
installed skill to its source. When a source has been retired, `acc pp disable`
can remove a managed copy whose contents match its saved instruction snapshot.
Edited skill copies are kept.

Fresh installs enable only real V2 policies with positive archived evaluation
evidence. `debug_logs` stays selectable but outside the default until its
focused positive run is scored. `logging-vague` is an evaluation control and
is never a runtime default.

For an explicit instance destination, the standalone builder accepts the same
policy names, for example:

```bash
acc-build-instructions --skills v2:commits,v2:worktree,v2:docs --runtime claude --config-home ~/.claude
```

Use `acc pp` to keep ACC's saved selection and generated files in sync. The
standalone builder writes only the requested destination.

## GPT Reserve automatic-switch default

ACC's Qwen, OpenRouter and NVIDIA config writers set
`[features] luna_reserve_auto_switch = false`, including the separate Qwen
profile. Regenerating provider configuration keeps automatic Reserve switching
disabled. The native CLI installer also disables the flag in every existing
Codex account home; the runtime needs the patched 0.160.1 fork.

Reapply ACC wrappers/configuration with `bash install.sh --select
codex_wrapper,openrouter_notify_hook,qwen_notify_hook,nvidia_notify_hook,agent_tracker`,
then run `systemctl --user restart agent-command-center-tmux.service`. Resume
existing conversations using `agent-command-center sessions reload <id>`.
The saved template checks run with
`python3 -m unittest discover -s tests -p test_reserve_provider_defaults.py -v`.

## Installer lifecycle

Run these commands from this checkout. The component IDs printed by discovery
are the same IDs used by the terminal menu and programmatic actions.

| Command | Behavior |
| --- | --- |
| `bash install.sh` | Open component selection on a terminal; use the default/config selection otherwise. |
| `bash install.sh --help` | Show accepted options (`-h` is equivalent). |
| `bash install.sh --list-components` | Print component IDs, labels and defaults. |
| `bash install.sh --default` | Apply default-on components. |
| `bash install.sh --all` | Apply every component. |
| `bash install.sh --select ID,...` | Apply exactly the named components. |
| `bash install.sh --reconfigure ID,...` | Reapply those components through the same install operations. |
| `bash install.sh --uninstall ID,...` | Run the selected removal operations. |
| `bash install.sh --detect` | Print `ID<TAB>installed` or `ID<TAB>absent`. |
| `bash install.sh --export-selection` | Print selection JSON without applying it. |

The shared interface also accepts `--config NAME` (an installation JSON name
or path) and `--auth` (explicit permission for authenticated component actions).
`--config=NAME`, `--select=ID,...`, `--reconfigure=ID,...`,
`--uninstall=ID,...` and `--configure-component=ID` are equivalent forms.
Advanced discovery is available through `--list-configurable-components`,
`--list-select-configure-components` and `--list-component-config-values`;
`--configure-component ID` opens an available nested screen. Atomic owners
return empty advanced listings and reject unavailable nested configuration.

Explicit `--select ""` selects no optional components; a defined mandatory core
or installation preflight still runs. `--uninstall ""` is a no-op. Unknown or
duplicate IDs, missing operands and conflicting modes reject before component
installation/removal. Help, discovery, detection and export perform no installation.
Cancelling the component menu performs no install/removal. Configuration screens
may save their own settings when explicitly accepted.

The shared terminal screen uses arrows to move, Space to toggle, Enter to
apply and `q`/Escape to cancel; installed components support `u` for removal.
A right-arrow detail action appears where the owner provides configuration.
Removal-only selections skip core installation.

The licensed `.installer-support/` package is generated by
`linux_installation_scripts_functions`; `manifest.json` records provenance and
SHA-256 hashes, and `LICENSE.md` retains the MIT grant. It is a shared library
subset, not an application checkout. The default bootstrap requires no private
download or sibling repository. Explicit `ISC_COMPONENT_LIB_DIR` /
`ISC_FUNCTIONS_DIR` overrides remain available for development and the old setup
chain. Regenerate support from its owner rather than editing copies. Bash and
Python 3 are needed for this library; project build/runtime requirements above
still apply.

Components without a reversible uninstall callback clear their installation
receipt only; they do not undo installed packages, downloaded models or settings.
Live detection can therefore continue to report an installed resource afterward.
This applies to: `qwen3_8_27b_model`.

For example, inspect IDs first, then use the same ID with either interface:

```bash
bash install.sh --list-components
bash install.sh --select codex_wrapper
bash install.sh --detect
bash install.sh --uninstall codex_wrapper
```

### AFK agent status display (prototype)

The `afk_indicator` installer component puts X11 monitors in standby after the
configured monitor standby delay. Keyboard or pointer activity wakes the
monitors. On GNOME X11, ACC checks the display layout after wake. If the same
monitors are connected but any of them stayed off or now mirrors another one, ACC
restores the pre-standby layout, including refresh rates and screen positions. A
waking monitor can drop its connection again, so ACC tries up to six times, at
least five seconds apart. It does not change the saved GNOME layout in
`~/.config/monitors.xml`.
On multi-monitor GNOME X11 desktops, `acc-afk-indicator --watch` also remembers
window positions before standby and refreshes them every minute while all
monitors remain connected. After wake it watches for display changes for 20
seconds, or up to 10 minutes while a monitor is still missing. Once the original
monitors and layout are stable again, it returns surviving windows that moved,
resized or changed maximized or fullscreen state to their saved placement.
Each terminal window is tracked separately, even when several run the same CLI.
Unchanged and newly opened windows stay put. The pending positions are kept in
`afk-window-recovery.json` in the tracker state directory, so a watcher restart
or a second standby does not lose them. They are discarded after recovery and
are not reused after a reboot.

The watcher also returns windows to their exact positions after a reboot. While
you work it saves the workspace, monitor, frame and maximized or fullscreen state
of ordinary application windows every minute in `afk-window-positions.json`. For
10 minutes after login, each window that reopens returns to its saved position
once it has stayed still for about 8 seconds; later moves are left alone. ACC
terminals are matched by session. Other windows are matched by application and
title, then by order after about 20 seconds, so several windows of one app whose
titles changed may swap places. Only a hash of each title is stored. ACC does not
reopen other applications itself; they must start at login or be opened within
those 10 minutes.

Positions are not saved while a known monitor is missing. If a monitor drops out
without ACC standby, windows that moved return when it reconnects. After 30
minutes of active use without it, the new layout becomes the saved one.

Window recovery uses system Python with `python3-gi` and `gir1.2-wnck-3.0`.
If these are missing, standby still works. Run
`sudo apt install python3-gi gir1.2-wnck-3.0` to enable recovery.

ACC also provides a dashboard with published agent statuses as color-coded cards.
Antigravity sessions appear in the working agents view while the native CLI
reports an active turn. A pending Antigravity tool approval appears in
**Awaiting answers**.
Each card shows its task category in ALL CAPS in its top-right corner, such as `BUGFIX`,
colored with the same category palette that tints the bottom taskbar logo
(green `feature`, red `bugfix`, blue `docs`, sky `performance`, and so on). Uncategorized
sessions show no badge.
Cards still follow workspace order within each group and can share a row
across workspaces. Sessions that need a reply flash in an **Awaiting answers** group
above the running sessions, with vertical space between the groups. Sessions
with a future auto-continue deadline sit below running sessions and show a
countdown such as `-4:12`. Sessions blocked by model capacity also appear below
running sessions with a red `! Model at capacity` notice, even without a retry
countdown. The elapsed clock holds at the time the session entered the wait
and resumes when work continues. The dashboard opens after **60 seconds of
desktop idle** when an agent is running, awaiting an answer, scheduled to resume,
or blocked by model capacity. Monitor standby has its own delay.
Opening the same dashboard manually with the status hotkey paints it in a
slightly green-shifted background shade, so the two triggers stay distinguishable.
The dashboard stays hidden while ACC has the monitors in standby.
Vibe sessions with a live activity spinner stay visible during quiet generation
and long tool calls. Claude Code sessions do too, including builds that draw the
spinner as `●`. The dashboard keeps all running, waiting and
scheduled cards visible together, with **Awaiting answers** at the top.
It adjusts the number of columns and card size to fit the space above the
activity grid. Scheduled sessions, including OpenCode retries, keep their
countdowns visible until the scheduled time.
While the automatic dashboard is visible, it checks for pointer movement
and keyboard input every 16 ms, independently of the one-second data refresh.
The first movement or ordinary keypress dismisses it. Playback and volume
keys keep controlling media without closing the dashboard. A dashboard
opened with **Super+F** stays open through movement and typing. Press
**Super+F** again to close it immediately.
On X11, display standby uses DPMS through `xset`, and media-key detection
uses `xinput` and `xmodmap`. The `xinput` and `x11-xserver-utils` packages
provide these tools. The installer reports missing packages.
Each compact card uses its whole background as a segmented workflow progress
bar, with the phase and progress details on the right. Muted phase colors and
a brighter lower edge distinguish completed phases, the current step, and
pending steps. The card shows the same teal block per feature, with the same
small sections, as Kitty. An unavailable plan has a neutral background. Cards keep a uniform height without listing individual
workflow plan lines below their details. Cards show provider logos, the observed or selected
model, a color-coded reasoning effort beside it, and elapsed running time when
the run start is known. The five maintained harnesses (Claude Code, Codex,
Google Antigravity, Mistral Vibe, and OpenCode) draw their card logo in the
original brand color — the same colors as the window and taskbar icons — while
all other harnesses keep the neutral monochrome dashboard tint. A running
dashboard picks up replaced logo files on its next redraw. In-session Codex reasoning changes appear when the
tracker next reads the terminal footer. ACC uses the saved launch effort when
the footer does not expose a recognizable reasoning label. When multiple Codex
accounts are registered, their `CX1`, `CX2`, and other tags use the same colors
as the status bar. A running card shows remaining active work such as
`~4m left` once ACC has enough timing data. It shows `~est` while learning.
When available, a short active
goal or latest human prompt appears below the session details for running,
rate-limit queued, capacity-blocked, and unanswered-question cards; goal text is
purple and prompt text is gray, without a separate label. AFK cards replace
Codex image references — `image file:` paths (Codex goals), `<image …>…</image>`
tags (Codex/Vibe attachments), and `[Image #N]` placeholders (Codex prompts) —
and Vibe `@`-mentioned image files with numbered markers such as `🖼 1`;
adjacent images share a marker. Native Vibe attachments appear at the start of
the context as `🖼 1` or `🖼 1,2` for two images. The marker also appears for
an image-only prompt. The status-bar hover and workspace menu show session
context for running sessions. At the top, the heading shows a music-note
icon and the Spotify artist and track when its MPRIS player reports playback. If artist
metadata is unavailable, it shows the track alone. When playback is idle it
shows “No song playing” without the icon. The watcher polls playback in the
background every few seconds and re-queries immediately when a media key is
pressed, so the window opens on the current song. At the
bottom, a pinned twelve-week activity grid uses ACC’s shared daily commit, star and
token snapshot, the same source used by Linux Keyboard Workflows Notes. Weeks run
newest first. Each header shows total tokens and active agent time for that
week through the latest elapsed day, with a smaller centered `day.month`
date (no year) for the column's Sunday — the first day shown — directly below it. The muted violet time meter on the left and
the teal token meter on the right are equally wide. Each fills from the
bottom relative to the busiest visible week for its metric. A time total that
includes estimated days starts with `~`. Token
totals of one billion or more use two decimal places (for example, `1.50B`);
million totals below 100 million use one decimal (for example, `99.9M`),
while totals from 100 million to below one billion use whole millions (for
example, `999M`).
Daily cells show stars, commits, tokens, and active agent time by local date.
The top-left heading is the same trailing-24h summary line the Discord rich
presence overlay publishes: `N running | N commits | N tokens | N total
runtime | Model (effort) as favourite model`. A `RUNNING` session counts as soon
as ACC reports an active turn or run clock, even while the card says
**Awaiting plan** or **Estimating time**. An active workflow or a valid
time estimate also counts for a `RUNNING` session without active flags.
`acc-afk-status` uses the same session list for cards and the running count.
It includes taskbar starts while the tracker catches up and respects a
newer finish. Scheduled retries keep their countdown cards and stay out
of the running count.

The heading aggregates the shared state
files (`daily_token_usage.json`, `daily_activity.json`,
`daily_agent_runtime.json`, `agent_status_snapshot.json`,
`model_status_bar.json`) that the
Discord overlay also reads. ACC supplies the running count. The token-counter
dependency supplies usage totals. The commit count can include work from the
previous date. When no activity data exists at all, the footer falls back to
the rolling **COMMITS (24H)** heading. The tracker refreshes
`daily_activity.json` in the background every five minutes.

Both displays use the shared collector and the same `commit_roots` list.
It includes visible ACC projects and local Git checkouts directly under
`~/projects`, excluding hidden projects and the separate notes sync checkout
unless explicitly registered. Discovery for commit counts does not register
projects or enable GitHub polling. The collector reads all local branches
and HEAD, including unpushed work, and counts each hash once by committer
time when the author or committer matches the configured Git email. It
does not fetch or count remote-only history.

ACC itself is the source of GitHub star activity: the tracker monitor polls
every registered project's origin stargazers through `gh` and records each
`starred`, `unstarred`, and `forked` event — including the username of who
removed a star — in
`$ACC_TRACKER_STATE_DIR/github_activity.json`. The snapshot nets star
changes per local day and user, so a user who stars and unstars on the same day
cancels out, while a different remover keeps both visible: `daily.stars` counts
gainers and `daily.minus_stars` counts removals, with `daily.star_actors`
naming the `added` and `removed` usernames per day. The AFK grid and
Linux Keyboard Workflows Notes calendars use a yellow `★N` for star gains and a
red `★N` for removals. In AFK, commits, tokens and agent time stay centered
in the day cell. Stars are centered vertically near the quarter point on
the left, with the red star first when both colors appear.
Linux Keyboard Workflows Notes reads the same ACC document for its activity log and
-REDSTAR notifications; the notes file's legacy `github_activity` is unioned
into ACC's source (deduped by event key), so removals that happened before
ACC's poller started — the GitHub API cannot report those retroactively —
stay visible as -REDSTAR.

The installer and login refresh update the installed AFK program when its
service is configured. To apply a checkout update manually, run
`bash install.sh --refresh-harnesses` and then
`systemctl --user restart acc-afk-indicator.service` if you use the AFK display.

### Daily agent time

Both calendars read `daily.runtime` from
`$ACC_TRACKER_STATE_DIR/daily_activity.json`. Each local date has
`seconds`, a display `label`, its `color`, and an `estimated` flag.
The calendars show the most recent twelve weeks where space allows. ACC
adds the time of concurrent agents together and splits runs at local
midnight. The duration ranges from soft orange to bright green at eight
agent-hours. Labels show seconds below a minute (`18s`), minutes and
seconds below an hour (`59:59`), and total hours and minutes from one
hour onward (`1h00m`, `1h23m`, `74h01m`). A gray label prefixed
with `~` includes estimated time.

The tracker records active time during live sessions. The console and AFK
elapsed clocks hold during an answer or rate-limit wait and resume for the
same turn when work starts again. The quota reset countdown still shows the
time until an available reset deadline.

For older dates and gaps in tracker coverage, ACC reads retained native
timing and subtracts waits when the records supply the evidence. Remaining
token-only days use the harness's median processed-token rate from up to 28
completed dates with both runtime and token totals. ACC uses a workspace
rate for a harness without its own samples and seeds the estimate at 2,000
processed tokens per second before any matching data exists. Estimates are
recomputed as the shared snapshot refreshes.

| Harness | Historical source |
| --- | --- |
| Codex and direct OpenAI API | Local Codex rollout lifecycle events and dated aborts. OpenAI's usage API provides bucketed requests and token totals. [Codex lifecycle](https://github.com/openai/codex/blob/main/codex-rs/docs/protocol_v1.md), [OpenAI usage API](https://platform.openai.com/docs/api-reference/usage/completions) |
| Local Qwen, OpenRouter, NVIDIA | ACC launches these with the Codex runtime and reads their separate local rollouts. Backend request timing describes individual generations. [LM Studio REST stats](https://lmstudio.ai/docs/developer/rest/endpoints), [OpenRouter generation metadata](https://openrouter.ai/docs/api/api-reference/generations/get-generation), [NVIDIA NIM latency](https://docs.nvidia.com/nim/benchmarking/llm/metrics) |
| Claude Code | Dated `turn_duration` records from local transcripts. Anthropic documents a separate active-time telemetry counter for sessions that export it. [Claude Code monitoring](https://code.claude.com/docs/en/monitoring-usage#active-time-counter) |
| Grok | Locally retained Build session turn and phase events, including explicit permission waits. [Grok Build](https://docs.x.ai/build/overview) |
| Mistral Vibe | Turn outcomes in saved session projections and input waits with journal timestamps. [Vibe session storage](https://github.com/mistralai/mistral-vibe/blob/main/vibe/plugins/builtins/vibe/skills/vibe/SKILL.md) |
| OpenCode | Completed assistant message spans from the local database. [OpenCode message schema](https://github.com/anomalyco/opencode/blob/v1.17.13/packages/opencode/src/session/message-v2.ts) |
| Cline | Dated assistant token counters. The retained interactive sessions lack reliable active-turn boundaries for this calculation. [Cline task history](https://docs.cline.bot/core-workflows/task-management), [Cline hooks](https://docs.cline.bot/customization/hooks) |

The scanner opens history read-only and caches timing from unchanged sources.
Incomplete histories can leave unrecorded work or waits. Days without
recorded durations or token counts have no duration label.

Directly below the heading, the Codex usage section shows each account on one
single-line row, with its 5h and weekly
windows side by side. Each available window shows its local reset time and a
live hours:minutes:seconds countdown; an elapsed reset is labeled “reset due”.
An account with any running Codex session also gets its estimated rate time on
the same row, right after the window's allowance, including when the session is
waiting on a background terminal.
The projection shows the time to depletion at the observed rate. If the
reported percentage pauses after an increase, the poller continues to measure
the elapsed time and moves the projection later as the observed rate slows.
Fresh readings with no measured consumption show `Observed rate · 0%/h · no
depletion`. `Observed rate · estimating` appears only until the poller has
measured a first rate for the window. After that the last measured rate stays
on screen for as long as a session runs, including across new turns, quota
resets, late polls and stale readings. A stale account that was never measured
shows `unavailable`. No rate is shown when no session runs on the account.
Idle accounts still show their allowance and reset countdown. A window with
0% remaining omits the rate detail. Weekly rate details appear for Pro
accounts only: [OpenAI's
pricing documentation](https://learn.chatgpt.com/docs/pricing#what-are-the-usage-limits-for-my-plan)
says Pro currently has no five-hour limit, while Plus and Standard Business do.
Unknown plans do not show a weekly forecast; their weekly usage and reset remain
visible. Enterprise/Edu flexible pricing has no fixed limits, but the account
plan label alone does not identify whether flexible pricing applies.

When Claude Code monitoring is enabled in the taskbar poller, `acc-afk-status`
and the automatic dashboard show a `CC` row after the Codex accounts. It shows
the remaining percentage, countdown and local reset time for the five-hour
and weekly limits, even with no Claude Code session running. While waiting
for fresh data, the row shows a refresh or retry message.
While Claude Code is running, each window also shows its projected limit time
once two usage readings show an increase, and `Observed rate · estimating`
until then.
Antigravity’s
Claude/GPT quota stays in its own row.

When the sibling taskbar poller has a current Mistral Vibe reading, the AFK
display also shows a `Mistral Vibe` row styled like the Codex account rows:
the monthly window's remaining percentage, a live countdown and the local
reset time on one line, with the rate detail on the same line. While a Vibe session
is running, the poller estimates when the monthly allowance will run out and
the detail shows the projected limit (red when it falls before reset) or the
observed rate, the same as the Codex windows. Sign in with `va`, then run
`bash ../linux_taskbar_agentic_coding_cli_status_bar/install.sh --select vibe_monitor`
from the ACC checkout and restart the poller with
`systemctl --user restart agentic-cli-status.service`. The AFK display uses
the same status file as the taskbar. No browser cookie is required.

When the taskbar poller has Antigravity monitoring enabled, `acc-afk-status`
and the automatic AFK dashboard show an `Antigravity` row. At login it says
`Waiting for quota refresh` until the poller has fresh usage, or
`Quota unavailable · retrying` after an unsuccessful read. With a current
reading it displays the five-hour and weekly windows for both Gemini and
Claude/GPT, including remaining percentage, countdown and local reset time.
The quota row also appears with no Antigravity session running. While a
session runs, each window with remaining allowance shows the poller's
projected limit or `Observed rate · estimating` on the same row.

Forecasts show the projected limit time and its hours-and-minutes difference
from reset. Red means the projection is before reset. Green means the current
rate would exhaust the allowance at or after reset. A large local clock
updates once per second at the right of the header. The window is
centered at 90% of the primary monitor size with 80% opacity on X11. It hides
when keyboard or mouse activity resumes and refreshes the displayed status while
visible. Linux Keyboard Workflows also reports keyboard and pointer input it captures
for menus, so interacting with Notes resets the delay even when GNOME does not
receive those events. The default
idle delay is 300 seconds. On X11 the prototype uses `xrandr` to place the
window on the primary monitor. It uses the GNOME Mutter idle monitor and Tk;
if Tk is missing, the installer reports the `python3-tk` package needed by the
system Python. Dashboard text uses Cairo and Pango for antialiased rendering;
if their runtime libraries are missing, the installer reports the required
packages. Other desktops and primary-monitor placement on Wayland have not
been verified. When cards exceed the available space, the display automatically
cycles through overlapping views of them while the activity grid stays fixed.

The Agent Usage panel uses minutes and seconds below one hour (`59:59`), hours
and minutes from one hour to under 36 hours (`35h59m`), and days and hours
from 36 hours onward (`1d13h`).
This applies to reset countdowns and projected offsets before or after reset.

The component is selected by default. The service runs
`acc-afk-indicator --watch` for the automatic dashboard and monitor standby.
Running `acc-afk-indicator` with no arguments prints the current status
snapshot to the terminal. ACC timeout commands manage monitor standby.

```bash
bash install.sh --select afk_indicator
bash install.sh --uninstall afk_indicator
at                    # show the monitor standby delay in seconds
at 10800              # put X11 displays in standby after three hours idle
acc at --clear        # restore the 300-second default
acc help at           # describe the short command
acc afk-time          # long form: show the delay in seconds
acc afk-time 60       # put X11 displays in standby after one minute idle
acc afk-time --clear  # restore the 300-second base delay
acc afk-time --muted           # show the idle delay used while muted
acc afk-time --muted 300       # use five minutes while muted
acc at --muted --clear        # make the muted profile inherit the base delay
acc help afk-time
acc help env          # includes registered environment commands
```

The optional muted delay follows the mute state of the default audio output,
as reported by `pactl`. An unset override or unavailable audio output uses
the base delay. If the desktop also has an idle-blanking timer, set that timer
later than the corresponding ACC delay so ACC can save the layout before
putting the displays in standby.

To change the automatic dashboard delay, use
`systemctl --user edit acc-afk-indicator.service` to set the service environment.
`ACC_AFK_SCREENSAVER_SECONDS` accepts a positive whole number of seconds and
defaults to 60.

```ini
[Service]
Environment=ACC_AFK_SCREENSAVER_SECONDS=20
```

Apply the dashboard override with
`systemctl --user restart acc-afk-indicator.service`.

The same component installs a custom hotkey for on-demand agent status.
Press **Super+F** (or your configured shortcut) to open the dashboard.
Press it again to hide it. The shortcut runs `acc-afk-status`.
A manually opened dashboard uses a slightly green-shifted background shade
(`#0c2422` instead of the automatic `#0a1421`), so a Super+F open is
distinguishable from the automatic idle appearance without looking unrelated.
While the display is awake, `acc-afk-indicator.service` keeps a dashboard
ready and refreshes its data about once a second, even when hidden.
Opening or closing it reuses the same window.

If the watcher is unavailable, `acc-afk-status` falls back to
`acc-afk-indicator --show`. This opens a standalone window that loads
on demand and stays open until you click away or select an agent.

The first frame uses the
display's dimensions for readable text, with the window centered on the
primary monitor when available. Click outside the window to dismiss it or
click an agent card to focus that agent's terminal. Hovering a day cell in
the bottom activity grid instantly opens a semi-transparent (50% opacity)
popup above the cell with that day's details: per-repository star and unstar
actors (`★ owner/repo +user`, `✖ owner/repo -user`), the day's totals, and a
per-harness breakdown of runtime, tokens and commits (commit counts are
attributed by each harness's runtime share and marked with `~`). The default
binding is the letter key physically closest to the left Super key that no
existing `<Super>` combo uses (`<Super>f` on a typical setup, scanned live
from `gsettings` at install time; `<Super>d` is reserved for the system
hide-all-windows hotkey and is never chosen). Configure it during setup with the
`ACC_AFK_STATUS_HOTKEY` environment variable (GTK form `<Super>t` or friendly
`super+t`); the resolved binding is stored as `afk_status_hotkey` in the
tracker settings and reused by later installs:

```bash
ACC_AFK_STATUS_HOTKEY='<Super>t' bash install.sh --select afk_indicator
bash install.sh --select afk_indicator   # scans and binds the closest free letter
acc-afk-status                           # toggle the prepared dashboard
acc-afk-indicator --show                 # open a standalone window
```

The `at` executable is an ACC shortcut and can shadow the system job-scheduling
command of the same name; invoke that command by its full path if needed. Other
setting shortcuts include `sp` (speech speed), `vol` (speech volume), `sil`
(announcement mute), and `gd` (automatic goal prefix). Each also works as an
`acc` subcommand and has detailed help with `acc help <name>`.

Standby settings are persistent and changes apply to the running indicator on
its next poll. The dashboard depends on ACC's tracker publishing its agent
snapshot and model-status document. The quota projections use
readings from the same account and carry the last measured rate forward while a
session runs. They disappear when the account's last session finishes.
