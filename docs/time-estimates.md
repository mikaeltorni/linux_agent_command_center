# Workflow time estimates: calibration and accuracy

How ACC estimates remaining active work, and how to audit the estimates.

[Back to the README](../README.md)

## Estimate remaining work

The workflow caption also shows approximate remaining **active agent work**,
for example `3.2 Write code · 1 out of 6 · ~13m left`. This runs
automatically in the ACC monitor (`agent-command-center monitor`), through
`scripts/agent_status_publisher.py`. The Rust code in `src/task_time` owns
history and calculation; `scripts/agent_task_estimation.py` sends it the plans. It starts with median measured seconds per actionable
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
(`Write code/debug`), docs (`Write code/docs`), commit (`Write code/3.3`),
integration (`Write code/resolver`) and standalone documentation.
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

When a parent session delegates work to parallel subagents (via
`<plan>.agents/S<n>-*.md` or runtime-reported active subagent counts), ACC
schedules each worker lane (`S1`, `S2`, …) concurrently with the parent (`A1`)
instead of summing all remaining actions sequentially. Setup phases run first on
`A1`, delegated features run in parallel across their assigned workers, each
feature's `Resolver` integration step is serialized on `A1` after its worker
finishes, and standalone closing documentation runs last. Runtime-reported
subagents without worker plans yet map onto open parent features without
double-counting explicit worker plans or fabricating speedup on a single
feature. Live observation tracks each active agent's elapsed step time
independently (so one subagent finishing a step does not reset another's timer),
compares combined agent-work seconds against single-agent historical costs for
unbiased pace and per-action sample training, keeps wall-clock active seconds
for forecast accuracy audits, and skips parent-only historical backfill for
completed plans that used parallel subagents.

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

Completed Antigravity workflows are imported from their active status-journal
spans (`$ACC_TRACKER_STATE_DIR/antigravity/<conversation>.jsonl`) and the
native model slug and split effort tier recorded on their `PLANNER_RESPONSE`
transcript entries. Mixed-model tasks and unfinished turns are excluded. Live
Antigravity sessions match against the latest planner reply's native model and
effort (falling back to launch selectors before the first reply), and legacy
pre-split Antigravity stage samples without an effort tier are normalized on
backfill.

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
The [2026-10-13 history audit](../tests/estimate_accuracy_audit.md) records the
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

The [October 15 displayed-estimate audit](../tests/estimate_accuracy_2026-10-15.md)
scores 21 ordinary completed workflow scopes from the latest completed day:
20/21 last predictions were within five minutes and 15/21 within two minutes;
first predictions were within five minutes in 13/21. The exceptional ongoing
programming-prompts task had no completed outcome and did not enter these
scores. There were no completed October 15 forecasts at the audit cutoff.
Early estimates remain rough, and most stage profiles still need more
independent tasks. The audit supports keeping the current coefficients;
display cleanup changes only labels, preserving learning, tail renewal and
structured status/confidence/sample counts.

The [December 19 recorded-forecast audit](../tests/estimate_accuracy_2026-12-19.md)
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

`acc-estimate-accuracy` re-scores recorded forecasts read-only
and prints the cohort metrics and the stage replay, as text or JSON:

```bash
cargo run --release --bin acc-estimate-accuracy -- \
  --state-dir ~/.local/state/codex-agent-tracker
cargo run --release --bin acc-estimate-accuracy -- --json \
  --state-dir ~/.local/state/codex-agent-tracker
```

Estimation regression checks, legacy-history checks, consumer checks and
isolated installation checks use the existing test environment:

```bash
env -u ACC_CODEX_INSTANCE \
  ISC_COMPONENT_LIB_DIR="$HOME/projects/linux_installation_scripts_functions" \
  PROGRAMMING_PROMPTS_DIR="$PWD/tmp/pytest-uninstalled-prompts" \
  .venv/bin/python -m pytest \
  tests/test_task_backfill_windows.py tests/test_sparse_task_estimation.py \
  tests/test_claude_task_estimation.py tests/test_antigravity_task_estimation.py \
  tests/test_quiet_task_estimates.py tests/test_stage_task_estimation.py \
  tests/test_subagent_task_estimation.py \
  tests/test_evaluate_task_estimation.py \
  tests/test_estimate_accuracy.py tests/test_workflow_feature_estimates.py \
  tests/test_adaptive_task_estimation.py tests/test_reasoning_effort_estimation.py \
  tests/test_task_time_estimation.py tests/test_timer_estimates.py \
  tests/test_workflow_feature_cycle.py tests/test_workflow_progress.py \
  tests/test_workflow_bootstrap_indicator.py tests/test_workflow_launch_indicator.py \
  tests/test_workflow_instruction_delivery.py \
  tests/test_agent_status_publisher.py tests/test_acc_model_status_bar.py \
  tests/test_kitty_outline_commands.py tests/test_kitty_outline_draft_indicator.py \
  tests/test_kitty_outline_workflow.py tests/test_session_prompt_history.py \
  tests/test_standalone_install.py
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

## Taskbar workflow segments

The optional ACC taskbar menu uses the same plan to put colored segments
behind each task's text, matching the terminal workflow bar. Completed
phases retain their color, the active phase flashes toward white, and
pending phases appear dimmed. Legacy plans keep their original phase order.
`agent-command-center model-status --json` exposes one entry per phase or feature in
`workflow.segments` with `phase`, `status`, `label` and `description`. The
code description includes the individual step markers for numbered plans.
Its optional `steps` object maps each measured step ID to its status,
for example `{"3.0":"complete","3.1":"complete","3.2":"complete","3.3":"complete","3.4":"in_progress","3.5":"pending","3.6":"pending"}`.
A debug loop adds `3.7` and later IDs. order them by number, not as text.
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
separate low-priority program (`acc-harness-rates`), which ends with the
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
