# Displayed task-estimate audit — 2026-10-15, 16:14 EEST

Read-only sources: the live ACC `task_time_history.sqlite3`, lifecycle snapshot
and session registry under `~/.local/state/codex-agent-tracker/`. A consistent
SQLite backup and matching snapshot/registry copies were retained under the
editing checkout's ignored `tmp/estimate-audit-20261015*` paths. Live history
was not reset, trimmed or relabelled. The database contained 205 task samples,
492 forecast rows, 18 stage records and 86 observation rows.

## What was measured

Use forecast rows with positive `predicted_seconds` and positive confirmed
`actual_seconds`. Compare the prediction actually displayed at that progress
transition with the measured remaining **active work**. Group by `task_key`
before selecting the first and last recorded forecasts: polling frames are
not independent tasks. These are remaining-time estimates at the first
available observation, not necessarily launch-to-finish predictions.

The exceptional running session is provisionally identified as
`acc-codex-e00f3367ffba`, runtime `01a139ff-1230-7350-97f8-c844c286c941`, in
`programming_prompts`. Its current plan has 72 actions, with 66 complete at
inspection. It has no completed forecast outcome anywhere in this sample.
It therefore contributes zero observations to either the full or ordinary-task
accuracy score. Its open forecast is not counted as a failure or a success.
User clarification of this identification was requested; no other bad result
was removed from the ordinary cohort.

There were no completed forecasts dated October 15 at inspection. The latest
completed cohort is October 14 (Europe/Helsinki), with 83 measured forecasts
from 21 workflow scopes across 12 native sessions. All scored rows in that
cohort used the average-action (`microsteps`) model. Across all dates with
stored displayed predictions, there are 105 outcomes from 23 scopes.
Legacy records without `predicted_seconds` cannot score the displayed forecast.

## Ordinary completed tasks: October 14

| Measure | First recorded forecast | Last recorded forecast |
| --- | --- | --- |
| Independently scored workflow scopes | 21 | 21 |
| Median absolute error | 180.7 seconds | 35.7 seconds |
| Error at most 2 minutes | 8/21 | 15/21 |
| Error at most 5 minutes | 13/21 | 20/21 |
| Prediction within 25% of actual remaining work | 7/21 | 4/21 |
| Underestimates | 11/21 | 8/21 |
| Median predicted/actual ratio | 0.94 | 1.27 |

Across all 83 progress forecasts, median absolute error was 115.9 seconds;
65/83 were within five minutes. First forecasts were within a factor of two
in 14/21 scopes. Median actual remaining work was 7.66 minutes at the first
forecast and 1.17 minutes at the last. Smaller absolute error late in a task
partly reflects its shorter remaining horizon; it does not prove a precise
percentage estimate. First observations occurred by one-third progress in
15/21 scopes; six were already further into their plans.

Two substantial completed misses remain in the ordinary scores: an
`installation_scripts` task predicted 460 seconds versus 3,151 seconds of
remaining active work, and a later ACC task predicted 707 versus 2,606 seconds.
These are not the currently running exceptional session and were not excluded.

## Is it adjusting or slipping?

For the October 14 cohort, displayed predictions had 21,385.8 seconds of summed
absolute error versus 24,253.1 for the corresponding raw baselines: an 11.8%
reduction. This is a paired diagnostic within today's model, not a comparison
against yesterday's algorithm or a count of independent 83 tasks.

In the smaller subset first recorded after the stage rollout at 13:35 EEST,
there were seven completed scopes and 29 forecasts. Corrected absolute error
was 9,953.8 seconds versus 9,167.3 raw (8.6% worse); median first-forecast error
was 157.6 seconds. That subset includes the 43-minute ordinary miss. It is too
small and heterogeneous to justify globally increasing or decreasing the
multiplier: across all October 14 scopes the median initial ratio is 0.94,
and recent first predictions also overestimated five of seven tasks.

The stage collector is active: all 18 saved stage records were verified on
completed workflows. High-effort Sol has only two independent implementation,
delivery and documentation scopes, and one test scope. Medium-effort Sol has
three documentation scopes, with two implementation and delivery scopes.
Luna/xhigh has one implementation and one delivery scope. Only the medium
Sol documentation owner has reached its three-independent-task threshold;
there are no completed `workflow stages` forecasts to evaluate yet. Multiple
actions in one scope did not become extra independent votes.

## Assessment and action

The estimate is useful as a rough live guide for most ordinary tasks, especially
near completion. The evidence does not support treating early estimates as
reliable deadlines, or claiming the exceptional ongoing job is its only major
miss. Keep the conservative stage learner and collect new outcomes; do not
retune global coefficients merely to improve seven recent examples.

The requested display cleanup can proceed independently of calibration:
show numeric remaining estimates, omit learning/recalibration chatter, and
retain status, uncertainty and sample counts in structured diagnostics.
Removing display text must not disable learning, tail renewal or timers.

Direct checks recomputed the denominators and 13/21, 20/21 and 15/21 headline
counts from the frozen SQLite snapshot, verified units and session identity,
and checked that this report separates active forecasts, legacy rows and
completed independent scopes. This is a static evidence deliverable; no
application code or user history changed in this audit Feature.

## Post-audit repair and display delivery

The later source audit confirmed a historical-import attribution defect in
resumed conversations. Backfill previously used conversation creation as its
start, so an earlier completed task could be imported under a later plan while
the current native interval was still unconfirmed. Earlier model/effort contexts
could also wrongly disqualify a valid later task. The repair uses the existing
current-request checkpoint for both dimension matching and interval clipping,
with the original launch fallback only when no checkpoint exists. Existing
measurements were retained; their older provenance cannot safely distinguish
correct live samples from faulty imports. This repair prevents new contamination
rather than claiming to reconstruct all historical errors.

Saved public regressions showed an initial 1,080-second forecast where 180 was
independently required (three tasks each with 120 current seconds, excluding
600 earlier seconds), an erroneous old-only import, rejected current dimensions
and a 90-versus-60-second clipping error. All now pass, including exact and
excluded task-window endpoints, prior/no-current work, legacy fallback and
existing-record deduplication. The cumulative suite passes 740 checks. These
checks establish the correction; the frozen empirical scores above remain the
original pre-repair observations.

Visible labels now contain numeric remaining time only. Learning status, sample
counts, tail renewal and uncertainty remain in metadata, while shared display
formatting removes legacy chatter from timers, captions and feature rows.
