# Agent Command Center — AGENTS.md

## Required workflow startup when selected globally

Check the selected policies in the injected global instructions at task startup.
When `v2:workflow` is selected there, it is already invoked, even when the user
does not type `$workflow`. Follow the selected policy's startup order.
Investigate the request and relevant project guidance, then save and read back
the evidence-based workflow plan. Establish an editing worktree for each feature after planning
when the task calls for codebase edits and the selected worktree policy applies.

ACC launches provide an absolute `ACC_WORKFLOW_FILE` in the tracker state
directory outside the launch repository. Retain that exact path before entering
the task worktree and use it for every phase, microstep and ledger update.
Create its parent directory if needed. Keep the selected workflow's three-row initial
`## Tasks` table and concrete `## Microsteps` table; do not create a substitute
plan in the linked worktree. Without a valid assigned path, follow the selected
workflow's launch-project fallback. Read back the same plan after each update
and at handoff. Investigation and clarification are still task work: update
their evidence in that plan rather than silently omitting it.

The terminal shows `Investigate · Awaiting plan` for a tracked new task until
the agent saves its workflow tables. The agent reports Investigate before
drafting Plan, then updates those rows as work advances. A source assignment
without a tracked request shows `Awaiting plan`.

When an idle prompt starts a new turn, ACC archives the previous plan and
opens a fresh file at the same assigned path. Save the initial tables with
Investigate active and Plan pending. Draft and read back the plan after
investigation and before implementation checks or edits.
For an explicit request to resume, bring relevant evidence and checkout
details from the archive into the new plan. Automatic continuations use the
current file. Verify the checkout again when a follow-up changes the task.
When a prompt arrives during active work, read and update the current file
before acting on it. ACC records the incoming prompt as a follow-up in an
existing plan. Add changed requirements to the queue and record questions or
clarifications in the relevant row's evidence. Preserve completed work and
the current checkout. Read the authoritative plan at the start of every turn, including
continue/resume, reboot recovery, questions, status and approval replies.
Continue from its first unfinished microstep in the retained checkout; never
restart or archive an unfinished task because a response ended.
Questions use a separate interaction indicator and preserve task progress
when they arrive during active work. Ending a response does not complete
pending task steps.

When investigating instruction activation, verify both delivery and use:
run `acc pp status --skill v2:workflow --check` (all harnesses and registered
Codex accounts), inspect the affected runtime's received instructions, and
check its assigned plan. A source `SKILL.md`, enabled setting, or visible
indicator alone is insufficient. If native content is missing or stale, use
`acc pp rebuild` and repeat the status check; start a fresh agent to load the
new context. Preserve existing user sessions.

Whenever the workflow prompt changes its phase names, order, or table structure,
update this repository's parser, Kitty progress strip, and published workflow
status together. Update affected status consumers, including the GNOME
taskbar. Apply the prompt to the configured harnesses and deploy the display
changes in the same delivery. Verify the first tracked frame and a real plan
as it advances, including a second session in the same project and retained
plans. Compare installed files with the merged source and restart the tracker
through the service below.

## Environment commands

Register environment setting commands through `EnvironmentCommands` in the shared dispatcher. Its parser metadata automatically adds each command to `acc help env`; include normal command help and focused public checks too.

## Keep terminal help current

Every added or changed user-facing ACC command, operand, flag, default, or
runtime environment variable must be documented in `acc help` in the same
working revision. Update `scripts/acc_help.py` alongside the shared dispatcher:
maintain `MANAGEMENT_COMMANDS`, command examples in `MANAGEMENT_EXAMPLES`, and
`GLOBAL_ENVIRONMENT` as applicable. Detailed workspace/project help derives
operands and nested options from the real argparse parsers; extend that shared
rendering path rather than copying a separate command parser into help.

Keep both `acc help` and `acc help <command>` useful, including query/set/clear
forms, prerequisites, defaults, and representative examples. Verify the public
help output with saved checks in `tests/test_acc_help.py` or a focused help test
such as `tests/test_workspace_help.py`; run checks without launching agents,
opening windows, or modifying user metadata. After delivery, refresh installed
harnesses and verify the installed `acc help` matches the merged source.
Update the matching `docs/` page after the feature cycles finish, and the root
README when a common command, requirement, or setting changes.

## Taskbar hover and console shortcuts

The `acc-model-status@local` extension in
`linux_taskbar_agentic_coding_cli_status_bar` owns the hovered tile, its Super
preview, and the Shell-owned F2/F3 shortcuts. The Super preview reads
`prompt-history --session-id ID --json`, the same source as console history.
Keep the first and latest prompts complete and in chronological order, with
the intervening count when applicable. Retain the tile anchor, wheel scrolling,
and cleanup on Super release or hover exit. Keep provider provenance and
launch-context filtering in `scripts/session_prompt_history.py` so console
history and Super-hover share the same user turns. Use native turn indexes
for Vibe history, and verify any new launcher annotation or harness against
the public history JSON before it reaches either view.

When modifying a console hotkey, keep the same action available for the
hovered registered tile, including while Super is held. Linux Keyboard Workflows's
`console_function_key_action` owns its console key mapping and passes the
hovered identity through the same handlers as focused use. Keep exact ACC IDs
or tmux names through command and confirmation boundaries, including when two
tiles have identical titles. F7 is the desktop-wide STOPPED batch action.
Check the taskbar hover probe and Linux Keyboard Workflows router checks along with
any affected ACC command tests.

## Restarting the agent tracker after code changes

If you modify `scripts/codex-agent-tracker` (or any file it sources), restart the tracker so changes take effect:

```bash
systemctl --user restart agent-command-center-tmux.service
```

This is required for TTS announcements, session watching, queue management, and all other tracker features to pick up your edits.

## Always re-run the installer after changes

Whenever you modify wrapper generation, shell helper commands, or anything in
`lib/codex_agent_tracker.sh` / `scripts/install_standalone.sh`, you must re-run
the installer so the generated wrappers and config are regenerated on this
machine:

```bash
bash install.sh
```

The installer is root-optional: run it without sudo. Root-only steps (apt
packages) are skipped and reported; only if one of those reported steps is
actually needed should you ask the user to run `! sudo bash install.sh` in the
session. Always do
this as the final step of any change that touches install/wrapper logic — do not
consider the change complete until the installer has been re-run.

## Launcher/command architecture — route through the shared dispatcher

Every user-facing agent command (`ca`, `ca1`–`ca9`, `cx`, `cx1`–`cx9`, `cap`, `cr`, `cr1`–`cr9`, `cra`, `cac`,
`cac1`–`cac9`, `cca`, `ccr`, `ccra`,
`ccc`, `cla`, `clr`, `clra`, `clac`, `qa`, `qr`, `qra`, `qac`, `ga`, `gr`, `gra`,
`gac`, `oa`, `ora`, `oac`, `na`, `nr`, `nra`, `nac`, `oca`, `ocr`, and `ocac`) is
a **thin front-end** generated by the command loop in
`lib/codex_agent_tracker.sh`, which execs `agent-command-center <cmd> "$@"`. The
`scripts/codex-agent-tracker` dispatcher owns all the shared launch behavior:
multi-word prompt joining, the default `/goal` prefix, `-l/-m/-h/-xh` reasoning
selection, model flags, title summarization, and dispatch to the runtime via
`launch_agent` / `AGENT_TYPES[kind]["command"]`.

When adding a new agent kind or launcher variant, **extend this shared path** —
add the front-end to the command loop, add an argparse subparser (mirror an
existing one such as `parser_ca`), reuse the existing `cmd_launch_*` handler with
a `kind` default where possible, and point `AGENT_TYPES[kind]["command"]` at an
**isolated tracked launcher installed under its own command name** (e.g. the
`openrouter` launcher for the `oa` front-end, mirroring `qwen` for `qa`) so the
front-end never recurses into itself.

Do **not** write a standalone wrapper that execs the runtime directly and
re-implements argument parsing/prompt handling. That was the original `oa` bug:
it bypassed the dispatcher, so multi-word prompts became codex subcommands
(`oa test test` → "unrecognized subcommand"), the default `/goal` never fired,
and `-l/-m/-h` did nothing. A standalone copy looks similar but silently drops
the shared behaviors and breaks the moment input is non-trivial. Always verify a
new command with multi-word input, every accepted flag, and the no-argument path.

## Provider ownership and runtime variables

The sibling `linux_codex_claude_code_setup` repository installs the native
provider commands `codex`, `qwen`, `openr`, `grok`, `claude`, `cline`, and
`opencode`. This repository installs the ACC harness families listed above,
the tracking-aware `codex` and `grok` wrappers, and the isolated tracked
`openrouter`/`nvidia` launchers consumed by `oa`/`na`. Keep one implementation per
layer: raw CLI installation belongs to the sibling setup repository; prompt
parsing, model forwarding, lifecycle tracking, and tmux/worktree routing belong
here.

The model selectors consumed by the shared dispatcher are:

| Harness family | Runtime model variable |
| --- | --- |
| `ca` / Codex | GPT-6.3 Astra with medium reasoning by default, or explicit `--model` |
| `qa` / Local | `QWEN_CODEX_LMSTUDIO_MODEL` |
| `oa` / OpenRouter | `OPENROUTER_CODEX_MODEL` |
| `ga` / Grok and bare `grok` | `GROK_CODEX_MODEL` |
| `na` / NVIDIA | `NVIDIA_CODEX_MODEL` |
| `oca` / opencode | `OPENCODE_MODEL` and `OPENCODE_VARIANT` |
| `cca` / Claude | `CLAUDE_MODEL` |
| `cla` / Cline | `CLINE_MODEL` when supported by Cline |

For Claude, `CLAUDE_MODEL` overrides `~/.claude/settings.json`, is copied into
the persistent session environment, and is materialized as `--model` so tmux
cannot drop a shell-local selection. For Grok, `GROK_CODEX_MODEL` is read at
launch, copied into the ACC session environment, and forwarded as `--model`
when the user did not supply a model flag. The installed bare-`grok` wrapper
follows the same contract. The setup
repository's `GROK_MODEL_NAME`, `GROK_MODEL_ID`, and `GROK_MODEL_BASE_URL` are a
different, install-time native-config merge interface; do not confuse them with
the ACC runtime selector.

The provider credentials remain with their native owners: `OPENROUTER_API_KEY`
for `oa`/`openr`, `NVIDIA_API_KEY` for `na`, native Grok authentication (or the
setup repository's `GROK_API_KEY_ENV`) for Grok, and native Claude/Cline/opencode
authentication. Never put credential values in `AGENTS.md`, generated logs, or
launcher metadata.

ChatGPT Codex can run several logins at once. `acc ca instance create` provisions
`~/.codex-account-N` and opens `codex login` there. `ca1` / `cx1` / `ca2` / `cx2`
(and `ca3`…`ca9` / `cx3`…`cx9`)
launch on that instance and remember it; a following `ca` / `cx` / `cr` / `cac` reuses
the last selection. Matching `crN` / `cacN` commands override one launch without
changing that selection. `cat1` / `cat2` (and `cat3`…`cat9`) only switch the
persisted login — no flags, no prompt, no agent — so a script or benchmark that
calls bare `codex` afterwards runs on that account. `codex1`…`codex9` pin the
raw CLI for one invocation instead (`ACC_CODEX_INSTANCE` export, no
persistence); they are generated with the `codex` wrapper by
`install_tracking_codex_wrapper`. `acc ca instance retarget N
--tmux acc-*` (or `--session ID`) points one already-wrapped pane at another
login and reloads it with `codex resume` under that `CODEX_HOME`; `--no-reload`
updates `launch_env` only; retargeting never changes the default.
Account retargeting must preserve the attached tmux session and pane using
`respawn-pane`, never `kill-session`. Validate and link the exact conversation
rollout into the selected account before interrupting its process; retain its
runtime id instead of resuming an unrelated latest thread. Missing/conflicting
transcripts must leave the running pane unchanged, and reload failures must
restore the previous account metadata. Test an attached client on an isolated
tmux server, not a live user session.
`ACC_CODEX_INSTANCE=N` still overrides one launch. Instance `1` is always
`~/.codex`. The status-bar poller reads
`$ACC_TRACKER_STATE_DIR/codex-instances.json` rather than globbing
`.codex-*` (those extra globs include Local/OpenRouter/NVIDIA homes).
`cx` / `cx1`…`cx9` are aliases for the corresponding `ca` / `ca1`…`ca9`
fresh-launch path, including model and reasoning flags; bare `cx` reuses the
same persisted account as bare `ca`.

`cat1`…`cat9` are a protected compatibility surface for programming-prompts
evaluations: those evaluations deliberately select a persisted login and then
invoke the bare `codex` command. Never remove these wrappers, make them
non-persistent, or turn them into agent launchers. A requirement that only a
numbered `caN` launch should change the instance used by agent launch commands
does not supersede this evaluation-only selector contract.

## Changing the OpenRouter (`oa`) model — all repos

The OpenRouter Codex model id is duplicated across four repositories. When
instructed to change the OpenRouter model, update **every** location below in
the same change set, and keep the slug plus its short display label in sync:

1. `linux_agent_command_center`
   - `configs/lmstudio/defaults.sh` — `OPENROUTER_CODEX_MODEL` default.
   - `lib/openrouter_codex.sh` — documentation comment of the default slug.
   - `scripts/generate_model_catalog.py` — `_KNOWN_DISPLAY_NAMES` short label
     used by the status bar / model catalog.
   - `docs/installation.md` — documented default.
   - `tests/test_openrouter_codex_lib.py`, `tests/test_model_catalog.py`,
     `tests/test_agent_sessions.py` — expected slug/label assertions.
2. `linux_codex_claude_code_setup`
   - `configs/codex_instances/defaults.sh` — `OPENROUTER_CODEX_MODEL` default.
   - `scripts/generate_model_catalog.py` — `_KNOWN_DISPLAY_NAMES`.
   - `tests/test_status_bar_ownership.py` — expected status-bar model line.
3. `phrase_automation` (Notes mode)
   - `src/hotkey/notes_mode_agent_config.py` — `oa` default preset, cycling
     default, and the harness-switch default assignment.
   - `src/hotkey/notes_mode_agent_launch.py` — legacy `oa` send-path default.
   - `src/hotkey/notes_mode_rendering.py`, `src/hotkey/notes_mode_scheduling.py`
     — per-entry `oa` model defaults.
   - `src/hotkey/model_catalog.py` — first `oa` catalog row + label.
   - `tests/test_notes_mode.py` — expected badges/presets.
4. `linux_taskbar_agentic_coding_cli_status_bar` (OpenRouter usage tile)
   - `src/config.rs` — `OPENROUTER_MODEL_SLUG_DEFAULT`.
   - `src/test_support.rs` — fixture model slug.
   - `lib/status_setup.sh` — interactive default/prompt example slug.
   - `tests/test_install.sh` — expected `clis.openrouter.model_slug`.
   - `README.md` — documented default slug.

After editing, run each repo's tests, then follow the install/reload order
below (ACC and setup installers, service restart, Linux Keyboard Workflows respawn).

## Changing the GPT-6 Sol model — ACC and Linux Keyboard Workflows

The GPT-6 Sol choice appears in both the Agent Command Center transfer menu
and Linux Keyboard Workflows Notes model picker. Upgrade both catalogs together so
they expose the same model id (`gpt-6.1-sol`), launcher flag
(`-gpt-6.1-sol`), and display label (`GPT-6.1 Sol`). Keep the supported
reasoning ceiling at `max`; legacy saved Notes assignments using `ultra` must
be clamped when launched. Preserve GPT-6 Luna's xhigh default slot.

Update these locations in the same change:

1. `linux_agent_command_center`
   - `scripts/agent_model_catalog.py` — canonical model id, flag, label,
     supported effort, and legacy alias used by the transfer menu.
   - `scripts/tracker_sessions.py` — normalize previously observed Sol model
     labels to the canonical id.
   - `docs/commands.md` and `tests/test_agent_models.py`,
     `tests/test_agent_sessions.py`, `tests/test_agent_status_publisher.py`,
     `tests/test_phrase_automation_commit_integration.py`, and
     `tests/test_session_prompt_history.py` — public model names and fixtures.
2. `phrase_automation` (Notes mode)
   - `src/hotkey/model_catalog.py` — Notes picker id, flag, label, supported
     efforts, and aliases.
   - `src/hotkey/notes_mode_agent_config.py` — launch effort compatibility for
     saved assignments.
   - `src/notes/worktree_transfer.py` — context-window metadata for transcript
     compaction (`272_000` tokens for the Codex runtime).
   - `README.md` and `tests/test_model_catalog.py`, `tests/test_notes_mode.py`,
     and `tests/test_worktree_transfer.py` — public names and fixtures.

Keep `gpt-6-sol` as a compatibility alias so existing commands and saved Notes
assignments resolve to GPT-6.1 Sol. Normalize old observed session labels when
reading them, and do not rewrite the user's saved `notes.json` as part of a
model upgrade. The Linux Keyboard Workflows app must be reloaded from the merged live
checkout; follow its `AGENTS.md` **Runtime Verification** procedure to respawn
`phrase_automation:app`, then check the pane and `.log/phrase_automation.log`.

## Cross-repository install and reload order

When changing a raw CLI, its setup-time model configuration, or the ACC wrapper
that invokes it, install both owners before restarting the runtime:

```bash
bash /home/mk/projects/linux_codex_claude_code_setup/install.sh --select grok_cli,openrouter_cli,codex_cli
bash ~/projects/linux_agent_command_center/install.sh --select codex_wrapper,grok_wrapper,openrouter_notify_hook,agent_tracker
systemctl --user restart agent-command-center-tmux.service
```

The first command refreshes native CLIs/configuration; the second regenerates
all ACC harnesses and tracker modules. Verify the installed `~/.local/bin/grok`,
`codex`, and `openrouter` wrappers contain the expected `raw-launch` kind and
`GROK_CODEX_MODEL` forwarding before testing. If a change also touches
Linux Keyboard Workflows runtime code, follow its separate `app`-window respawn rule
after the ACC service is healthy.

### Mandatory post-change verification (generated wrappers go stale)

`~/.local/bin/openrouter` (and the other wrappers) are **generated copies** of
`lib/openrouter_codex.sh`. Editing the repo source alone changes nothing at
runtime: the installed launcher keeps hardcoding the old slug in
`ACC_MODEL_NAME` and in the `-m "<slug>"` exec line, and that stale
value is what the tracker records and what the status bar and Linux Keyboard Workflows
Notes mode display. A model change is not done until the installer has been
re-run and this grep is clean:

```bash
grep -rn '<old-slug>' ~/.local/bin/ ~/.config/codex-agent-tracker/ \
  ~/.config/agentic-cli-status/ ~/.codex-openrouter/config.toml
grep -n 'ACC_MODEL_NAME\|-m "' ~/.local/bin/openrouter   # both = new slug
```

If only `install.sh --select codex_wrapper` is available/desired, that alone is
enough to regenerate the provider wrappers. Note that tracker session records
written before the change keep the old model name; only new launches update.

## Wrapped agent tmux sessions (boot-inactive, menu-activated)

When the `agent_sessions` installer component is enabled, fresh launches from
`ca`/`ga`/`oca`/etc. are wrapped in dedicated `acc-*` tmux panes and recorded in
`$ACC_TRACKER_STATE_DIR/sessions/registry.json`.

**Boot behavior (default):** `ACC_SESSIONS_RESTORE_ON_BOOT=0`.
After login the `acc-agent-sessions-restore.service` unit runs
`agent-command-center sessions restore`, which exits immediately without
recreating panes. Registry rows persist as inactive bookmarks.

**Activate a session:** open the picker with Super+S (`acc-agent-sessions`) or
`agent-command-center sessions browse`, select a row, and ACC resumes that
conversation in tmux. Use `agent-command-center sessions attach <id>` from a
shell when you already know the registry id.

**Opt-in auto-restore:** set `ACC_SESSIONS_RESTORE_ON_BOOT=1` in
`~/.config/codex-agent-tracker/env` and re-run the installer (or restart the
restore service) to recreate missing `acc-*` panes on every graphical login.

**Console attach:** launching `ca`/`ga`/`oca` from a normal terminal (not already
inside tmux) attaches in that same window. Nested launches from the ACC monitor
tmux pane still spawn a separate terminal so the monitor stays visible.

## Codex, Claude Code, Cline, and Grok installation ownership

Global Codex/Claude/Cline/Grok CLI installation, generated programming-prompts
marketplaces, and plugin installation belong to the sibling
`linux_codex_claude_code_setup` repository. Agent Command Center owns the
tracking-aware Codex and Grok wrappers, all `ca`/`qa`/`ga`/`oa`/`na`/`cca`/`cla`/
`oca` harnesses and their resume/commit variants, tracker runtime behavior,
Local/Qwen/OpenRouter/NVIDIA integration, and optional runtime hooks; do not
reintroduce global agent CLI installers here.


## Programming-prompt lifecycle

When agent defaults conflict with this file or selected `commits`, `worktree`,
`testing`, or `docs` skills, follow this file and those selected skills. Finished work is committed,
merged into the default branch with `git merge --no-ff`, and reloaded without
waiting to be asked. Never push to a remote and never rewrite history unless the
user explicitly requests it.

Also load `linux-configuration` for any systemd user unit, gsettings, or
`install.sh` change; it owns the clean-install and root-optional installer
rules this repository no longer restates.

The independent programming skills supply the selected engineering policies.
The retired generic prompt is removed; installer postflight cleans up its
managed native instruction blocks and enables the V2 baseline including testing.
Agent Command Center compiles the selected policies into each harness's native
global instruction file using the shared `programming_prompts/scripts/global_instructions.py`
builder. Dispatched prompts contain the user task without an automatic skill list
or read-first preamble. It discovers current `SKILL.md` files, supports independent
per-skill selection with `acc pp enable --skill`, and can enable ORIGINAL plus V2
together with `acc pp enable --both`. Use `acc pp enable`, `acc pp disable`,
`acc pp configure`, or `acc pp rebuild` to regenerate native files; `rebuild`
preserves every saved selection. Use `acc pp status` to inspect them and `-ca`,
`-cca`, or another harness selector to limit the operation. Selecting workflow
in the generated global instruction file explicitly invokes that policy.
Manual skill registrations live in the persistent tracker settings. Feature commits belong to the selected `commits` skill; isolation and branch
policy belong to the selected `worktree` skill. The general programming
guidelines retain engineering checks without duplicating those policies.

## Skills apply only when the command runs

Skill files and consolidated instructions are refreshed when `acc pp enable`,
`disable`, menu configuration, or `rebuild` runs. Nothing re-reads the checkout
afterwards: there is no watcher, timer, or per-launch refresh. The command
assembles the saved selection into the native global document and maintains
owned native skill registrations; the harness keeps that snapshot until the
command runs again. So editing a `SKILL.md` in `PROGRAMMING_PROMPTS_DIR` changes what
*would* be installed, never what a live agent is currently reading. After
improving a skill, reapply it — `acc pp enable -v2 --skill <name>` — or the
change stays invisible to every running harness.

Never assume a skill is live because it exists in the checkout. Check it:

```sh
acc pp status --skill commits --check          # every harness
acc pp status --skill commits,srp --check -ca  # narrowed to Codex
```

`--check` prints one machine-readable line per skill on stdout
(`commits in-use harnesses=ca,cca`) and answers through the exit status: `0`
when every selected skill is applied, `1` when at least one is idle, and `2`
for an invalid or missing selector. An unknown skill name is an error, never a
silent "not in use", so a typo cannot be misread as "safe to skip". Branch on
the exit status in scripts rather than parsing the human `acc pp status`
report:

```sh
if ! acc pp status --skill commits --check >/dev/null; then
    acc pp enable -v2 --skill commits
fi
```

Which skills a fresh machine gets is data, not code: `ACC_PP_DEFAULT_SKILLS` in
the installer baseline owns that list. Add a skill there when it should be
enabled by default after installation, and reapply on this machine with the
same `acc pp enable` command. The installer saves the baseline as
`programming_prompts.default_skills` in tracker settings and preserves configured
selections on subsequent installs.

## Mirroring one harness's skill set onto another

"Give <harness> the skills <other harness> has" is a standing procedure, not a
one-off: whenever it is requested — for any pair of harnesses, in any wording —
replicate it with these steps instead of hand-linking files.

1. Diff the two harnesses' native skill directories, because that is what a
   running agent actually loads:

   ```sh
   diff <(ls ~/.codex/skills/) <(ls ~/.grok/skills/)
   ```

   Resolve each harness home from its `HARNESS_SPECS` row in
   `scripts/programming_prompts.py` (`ca` → `~/.codex`, `ga` → `~/.grok`, …)
   rather than guessing a path.
2. Enable every missing skill on the target harness through the selector,
   narrowed to that harness so no other harness changes:

   ```sh
   acc pp enable -ga --skill setup-repository-guidelines
   ```

   Never create the skill symlink or copy by hand. A hand-made link is invisible
   to the persistent tracker settings, so `acc pp status` keeps reporting the
   skill disabled and the next selector run does not own it — that is exactly
   the drift this procedure repairs.
3. Verify both surfaces afterwards: the directory diff is empty, and
   `acc pp status --skill <names> --check -ga` exits `0` with the target
   harness listed.

A skill the source harness carries only as unmanaged drift still gets enabled
properly on the target; do not reproduce the drift. Skills outside the `acc pp`
catalog (the `dispatch-skills` entries such as `github-seo`) are not selectable,
so report them instead of silently skipping the difference.

## Installer performance

For targeted ACC component updates, use `bash install.sh --detect`
and verify prerequisite versions before reuse. If detection fails or a
prerequisite is missing, stale or uncertain, run its setup and verify again.
Honor explicit updates and reinstalls. Skip unrelated setup.

Batch compatible targets per Cargo workspace and profile in
one `cargo build --locked` invocation. Let Cargo schedule jobs and reuse
its cache. Show progress and lock waits on stderr, keeping stdout clean.
Measure link-time optimization costs before changing release settings.

Verify clean, repeated and overlapping installs in isolation. Inspect shared
build directories and final outputs. Simulate detection and build failures
to confirm stale artifacts cannot mask errors.
