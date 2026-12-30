# Workflow progress strip and programming prompts

How ACC shows an agent's plan, stage, and task counts, and how programming skills are enabled.

[Back to the README](../README.md)

- [Workflow stages and task progress](#workflow-stages-and-task-progress)
- [Enable and inspect programming skills](#enable-and-inspect-programming-skills)
- [Register additional skills](#register-additional-skills)

## Workflow stages and task progress

V2 `commits`, `worktree`, `workflow`, `docs`, and `testing` are enabled by
default after installation. Installer postflight disables the retired generic
programming prompt across all harnesses and registered Codex accounts. Selecting
`workflow` in the generated global instructions explicitly enables its ordered
workflow; `docs` guides the documentation step in each feature.
For ACC agent terminals using X11 (including XWayland), a slim segmented
progress bar sits beneath the window controls at the upper right, with the
current phase below it. Completed blocks use green, blue, teal and amber
phase colors in every state: the current action keeps its phase color and only
flashes toward white on the three-second cycle, and remaining actions show the
same phase hue dimmed toward the bar background.
The flashing step shows `A1` for the main agent, including planning and integration.
Parallel workers show `S1`, `S2` and so on inside their own active steps. ACC
reads the assigned number from plan names such as `S2-export.md`. Older worker
plans receive unused numbers in filename order. Finished steps lose their labels.
When a worker only inspects files, its check turns bright teal and appears
under **Completed** even while the parent is planning. Skipped steps such as
editing and committing stay dim and do not count toward the total.

Below the progress caption, both the compact and expanded terminal views
show the parent and active workers, for example
`A1 Astra high · S1 Luna low`. This works across all five maintained
harnesses. For Codex, ACC uses the current session’s model and effort for
A1 when available. It matches the session by ID, so two windows in the same
project can show different models. The panel shows the family name without
the release number. A worker disappears when its step finishes or the
parent takes over integration.

The parent plan lists model families and effort separately from progress.

```markdown
## Agent models
- A1 | Astra | high
- S1 | Luna | low
```

Each worker keeps its own entry in its plan. ACC uses the worker’s reported
family and effort and fills missing values from the parent’s entry for that
worker number. For example, a generic GPT label and an `unknown` effort
preserve a confirmed `Luna | low` assignment. Use `unknown` for settings
you cannot confirm. Older plans without these entries keep their existing
caption.

Wider gaps separate phases, medium gaps separate features, and each feature's
seven actions get separate cells. They are 3.0 worktree, 3.1 tests, 3.2 code,
3.3 testing, 3.4 docs, 3.5 commit and 3.6 Resolver. The agent checks the
README and affected guides before committing. Resolver merges the changes,
resolves conflicts and tests the combined result, including interactions
between modules.

A failed test adds Debug, Code and Testing before Docs. A failed Resolver
adds those three steps followed by Docs, Commit and another Resolver.
Retries extend the same teal block. The panel marks failed attempts
`✗ Testing` or `✗ Resolver`. Use consecutive numeric stages and begin
each Docs, Debug or Resolver action with that word so ACC can tell a
repair from an integration attempt. The caption
identifies the current numbered substep, for example
`3.2 Write code · 2 out of 10`. Internal feature identifiers such as `F1`
stay in the plan. Feature numbers advance after the startup phases.
The second feature uses `4.0`, `4.1`, and so on. Numbers follow each feature's
first appearance in the plan, including skipped features, and standalone documentation
uses the next number after the last feature. Counts measure completed code
actions across the planned features; skipped actions are excluded.
ACC gives each wrapped session its own workflow plan under
`~/.local/state/codex-agent-tracker/workflow/`, or the configured tracker
state directory. Request, lock and completion files stay beside that plan. The initial
plan has a three-row `## Tasks` table and `## Microsteps` with
`Step`, `Phase`, `Feature`, `Stage`, `Action`, `Status`, and `Evidence`.
The order is Investigate, Plan and Write code. Add a fourth task,
Write documentation, for separately requested documentation features.
Independent features can run in parallel. While a worker reports progress,
its parent's Resolver stays pending. When the parent starts integration,
its rows show the result and any retries under the same key.
Older plans keep their separate worktree and closing documentation rows
where present, including their original captions and skip explanations.
The `3.0`, `3.1`, ... stage IDs
stay the same for every feature; the UI derives sequential display numbers
without rewriting the plan. Other rows use `-` for Feature and Stage; a feature
label on such a row is accepted and ignored, so the step stays visible.

When the requested work is documentation, its features use the same `3.0` to
`3.6` rows with `Write documentation` as Phase, in the parent plan or in subagent
plans. They stay in the documentation phase, and the caption numbers them, for
example `5.2 Write documentation · Rewrite README.md · 5 out of 12`. Agents update
this same file at every transition. Retained four-phase plans, legacy five-column
microsteps, and phase-only plans retain their earlier captions.
When ACC has an assigned source and is waiting for a tracked request, it shows
a charcoal strip and `Awaiting plan`.
Actual agent-written rows replace it with measured progress as soon as they
are readable. If a saved plan keeps `## Microsteps` without `## Tasks`, ACC
still merges sibling subagent plans and derives the phase rows instead of
falling back to `Awaiting plan`; multi-repository plans up to 1 MiB are read
in full. Switching session sources refreshes the display immediately.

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

Use a unique whole number for each `Step` and put numbers like `3.6` in
`Stage`. If Antigravity puts `3.6` in `Step` and `Resolver` in `Stage`,
ACC still shows the individual steps. It reads the stage name and number
together and leaves the saved plan unchanged.

Some Antigravity sessions save a shorter plan with three columns per table.
ACC reads `done` as complete and shows `Execute` as `Write code`. During
execution the count covers the entire checklist, including any planning
steps the agent listed there. The bar shows the active phase without
inventing feature numbers. Progress reflects the last saved rows, so it
can lag behind commands in the terminal.

Submitting a follow-up during active work keeps the current file and
displays `Updating plan` with the existing task counts. ACC records the
incoming text in the existing file, and the agent updates the relevant rows.
The Kitty overlay and taskbar read those updates as they are saved. Questions
can also show `Question` or `Question answered` without changing measured
task counts. Left-click anywhere in a Kitty workflow box with details to
hide its Todo and Completed lists, skipped stages, and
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
`python3 -m pytest tests/test_workflow_turn_plans.py tests/test_native_workflow_start.py tests/test_workflow_feature_cycle.py tests/test_workflow_debug_loop.py tests/test_workflow_resolver.py -q`.
The progress strip uses equal-width blocks: one for each phase, and one teal
Write code block for each requested feature. A new code plan with one feature has
three blocks. Two features give four blocks, two of them teal. All steps
and repair attempts share their feature's block.
Kitty divides that block into one small section per listed step. The gaps fit inside
the block width. Each section follows its feature's own step status, and only
the active section pulses. Plans without numbered steps keep a solid
block. Skipped actions appear dimmed and do not count toward progress.
Documentation features get the same treatment in amber: one block per feature,
divided by step, plus a closing block for legacy README rows without a feature.

While a stage is `in_progress`, its phase-colored segment flashes toward
white on a three-second wave. The overlay animates it automatically; the
caption and other segments stay steady. Completed stages keep the full phase
hue, and pending or skipped stages keep a dimmed phase hue. Initial
`Awaiting plan` indicators do not pulse. A follow-up awaiting its plan update
uses the active pulse.

Once the agent has finished writing its plan (the outer `Plan` phase is
`complete` and each feature has its full set of rows), the panel
adds a short description for every code step. It uses the same
`kitty-terminal-description describe` service and model as the whole-goal
title summary, including its existing `OPENROUTER_SUMMARY_MODEL` setting.
Requests run in the background. Test and commit rows do not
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
right. This approximates remaining active work through that feature's Resolver,
excluding later features. It sums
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
3.1 Write tests · 1 out of 14 · ~7m left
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
`python3 -m pytest tests/test_session_skills.py -q`.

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
Offline checks: `python3 -m pytest tests/test_outline_native.py
tests/test_workflow_restored_summaries.py -q` and
`cargo test --locked outline::summaries`.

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
planning when codebase edits require isolation. See [AGENTS.md](../AGENTS.md).
An unfinished plan for an active turn shows `Plan update overdue` after
15 minutes without a plan update. The caption keeps the last reported
counts and clears the notice when the plan is saved or the turn ends.
Check native delivery with `acc pp status --skill v2:workflow --check`, then
check that the affected agent's assigned plan exists and advances. Use
`acc pp rebuild` for missing or stale native content, and start a fresh agent
to load the refreshed instructions.

Terminal rendering is owned by `acc-outline-helper`, a native program
built from `src/outline/`. `acc-outline-helper --panel PLAN` prints a plan's
panel as JSON and needs no display. After changing the program, deploy with
`bash install.sh --instructions-only`; this installs the runtime and restarts `agent-command-center-tmux.service` in place.
Regression checks and exact runners are documented in
[workflow launch indicator coverage](../tests/workflow_launch_indicator_coverage.md)
and [native instruction coverage](../tests/workflow_instruction_delivery_coverage.md).
[Feature-cycle display coverage](../tests/workflow_progress_coverage.md) records
the exact reader, caption, feature-grouping, menu and mocked X11 checks and
their runner. Fixtures use temporary homes and mocked displays.
Launch indicator and split outline regressions:
`python -m pytest tests/test_workflow_launch_indicator.py tests/test_workflow_bootstrap_indicator.py tests/test_kitty_outline_commands.py tests/test_kitty_outline_draft_indicator.py tests/test_kitty_outline_workflow.py -q`.
Native pulse timing remains owned by `src/outline/panel.rs`; no standalone pulse test is currently documented.

## Enable and inspect programming skills

The optional `v2:cheap-model-delegation` policy chooses a suitable low-cost worker
from the newest available generation. Google uses Neon low for simple settings,
medium for implementation, high for complex work and xhigh for the hardest tasks.
For example, Codex uses Luna on low for simple
insertions. The workflow table covers larger assignments across all five
maintained harnesses. Vibe and OpenCode use registered workers. OpenCode free
models require a verified public repository.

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
hook (`~/.claude/load-project-agents`) reads the managed global policy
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

## Register additional skills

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
