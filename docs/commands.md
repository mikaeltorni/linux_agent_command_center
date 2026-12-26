# ACC command reference: launch, resume, and control agents

Commands, launch shortcuts, and model selectors. `acc help` prints the same reference for your installed version.

[Back to the README](../README.md)

- [Command overview](#command-overview)
- [CLI window ids and `acc w`](#cli-window-ids-and-acc-w)
- [Combined model and effort selectors](#combined-model-and-effort-selectors)
- [Configured model aliases](#configured-model-aliases)
- [Launch and resume shortcuts](#launch-and-resume-shortcuts)
- [Claude and Grok models, goals, and skills](#claude-and-grok-models-goals-and-skills)
- [Goals, commits, and project research](#goals-commits-and-project-research)
- [Status and shutdown commands](#status-and-shutdown-commands)

## Command overview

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
| `sessions browse` / `sessions list` / `sessions attach` / `sessions rename` / `sessions close-transfer-source` | List, browse, attach to, or rename wrapped agent tmux sessions, or close an authorized transfer source. |
| `sessions worktrees` / `sessions reload` / `sessions prune` / `sessions prune-greeting` | Linked-worktree listing, session reload, and session pruning. |
| `w` | Window-id readiness probe (exit 0 when the given CLI window ids are done). |
| `projects` | List/add registered project usage with name/label/color options. |
| `ws` / `dws` | Current-repository workspace assignment / default-workspace query and override. |
| `transfer` / `transfer-menu` / `transfer-window` / `transfer-stopped` / `copy-window` | Session and window transfer workflows between agents. |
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

## CLI window ids and `acc w`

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

## Combined model and effort selectors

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

## Configured model aliases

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
See [the coverage inventory](../tests/chained_selectors_coverage.md) for the
installed-runtime invocation and fixture-isolation repeat.

Codex-family resumes scoped to the current repository (`cr`, `qr`, and the
OpenRouter/NVIDIA equivalents) explicitly use that repository's primary
checkout. A saved session cwd from an older linked worktree is ignored, so the
native session/current-directory chooser does not reopen and restored ACC tmux
sessions do not become pinned to an old task branch. Cross-repository `--all`
pickers remain interactive because the selected session may belong to another
project.

## Launch and resume shortcuts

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

## Claude and Grok models, goals, and skills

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

## Goals, commits, and project research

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

## Status and shutdown commands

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
