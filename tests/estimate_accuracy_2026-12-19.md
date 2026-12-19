# Estimate accuracy audit — 2026-12-19 11:13 UTC

Read-only source: the live ACC `task_time_history.sqlite3` under
`~/.local/state/codex-agent-tracker/`. The database was not reset, trimmed or
relabelled; `scripts/evaluate_task_estimation.py` opens it with SQLite
`mode=ro` and reproduces every number below.

## What was measured

Stored `forecasts` rows that carry both the displayed `predicted_seconds` and a
completed `actual_seconds` outcome are compared as remaining **active work**.
`task_key` identifies one independent task; repeated progress transitions of the
same task are not independent votes. "First forecast" is the lowest `done` row
per task. Relative error is `|actual - predicted| / actual`; ratio is
`predicted / actual`.

Snapshot: 677 task samples, 463 observations, 1,759 forecast outcomes, 944
stage-action records (939 verified). 1,733 rows had positive predicted and actual seconds over
458 independent tasks; 26 finished rows had zero measured remaining seconds and
are counted but excluded from ratio metrics.

## Recorded forecasts before the repair

| Cohort | Points | Median predicted/actual | Median relative error | Median abs error | Overestimated | Within 2m | Within 5m |
| --- | --- | --- | --- | --- | --- | --- | --- |
| All forecasts | 1733 | 1.47 | 65% | 1.4m | 70% | 60% | 84% |
| First forecast per task | 458 | 1.67 | 78% | 2.4m | 74% | 42% | 74% |
| `workflow stages` | 1474 | 1.53 | 68% | 1.4m | 71% | 60% | 85% |
| `microsteps` | 259 | 1.21 | 53% | 1.4m | 62% | 60% | 81% |
| Bucket `early` | 8 | 2.10 | 110% | 1.5m | 88% | 75% | 88% |
| Bucket `first third` | 270 | 1.63 | 74% | 4.0m | 77% | 27% | 61% |
| Bucket `middle` | 597 | 1.39 | 61% | 2.1m | 69% | 48% | 83% |
| Bucket `last third` | 577 | 1.49 | 68% | 1.0m | 69% | 71% | 90% |
| Bucket `last` | 281 | 1.30 | 59% | 0.2m | 67% | 95% | 99% |

The mismatch is general rather than concentrated in one progress bucket: every
bucket overestimates most often, and stage forecasts are about 1.5x the actual
remaining work at the median. The bias survives across projects because it is
structural.

## Cause

`_stage_remaining` summed a per-owner **upper quartile** (Q3) cost for every
remaining action. The per-owner Q3/median ratios in the verified stage cohort
(311 tasks, 939 verified actions) are 1.50-1.89:

| Owner | Actions | Median | Upper quartile | Q3/median |
| --- | --- | --- | --- | --- |
| Write documentation | 372 | 0.3m | 0.6m | 1.74 |
| Write code/3.2 | 195 | 1.3m | 2.5m | 1.89 |
| Write code/3.3 | 195 | 0.9m | 1.3m | 1.53 |
| Write code/3.1 | 167 | 0.6m | 0.9m | 1.50 |

A conservative quantile belongs on the total, not on each summand: summing
per-action Q3s compounds the conservatism for every pending action instead of
covering one 75% outcome. Across the 311 verified stage tasks, the sum of Q3
targets versus actual task time had median 1.48, while the sum of per-owner
medians had median 0.87.

Leave-one-out replay through the recorded stage targets on 939 progress points
confirms the source:

| Replay target | Median predicted/actual | Median relative error | Overestimated | Within 2m |
| --- | --- | --- | --- | --- |
| Per-owner upper quartile (old) | 1.53 | 62% | 76% | 76% |
| Per-owner typical median (new) | 0.91 | 40% | 44% | 84% |

The microstep fallback (1.21x) keeps its separately learned upper-quartile
calibration and is unchanged; it is guarded by its own audit-trail tests.

## Repair and verification

`scripts/agent_task_estimation.py` now uses the median of each owner's
per-task medians as the point forecast in `_stage_remaining` and
`_adaptive_remaining`, while `upper_seconds` keeps the upper-quartile/maximum
historical spread. The `conservative` point branch of `_adaptive_remaining`
had no remaining callers and was removed.

`tests/test_stage_task_estimation.py` now trains variable implementation
durations (300, 600, 1500 seconds) and requires an initial forecast of 720
seconds (`30 + median 600 + 60 + 30`), a feature horizon of 690 seconds, and an
upper bound of at least 1,170 seconds (`30 + Q3 1050 + 60 + 30`). The same
regression failed at baseline with `1170 == 720`.

Checks run after the change: the stage, accuracy, adaptive, reasoning-effort
and feature-estimate suite passed 66 tests; the cumulative estimation suite
passed 134 tests; the consumer suite passed 499 tests. The only failures were
pre-existing environment issues unrelated to this change:
`tests/test_task_time_estimation.py::test_isolated_installed_estimator_import`
(`install_codex_token_counter_dependency: command not found` in its extracted
installer fixture) and
`tests/test_agent_status_publisher.py::test_provider_retry_pauses_runtime_accumulation_and_preserves_quota_countdown`
(missing `linux_codex_token_counter` module). Both fail on the pre-change
`master` checkout as well.

## Limits

- Recorded forecasts are pre-repair; prospective confirmation needs new
  completed tasks. The replay measures the stage-target term offline, without
  live pace or residual calibration.
- Summing per-owner medians stays slightly optimistic (0.91) because stage
  costs correlate within a task; the upper bound stays conservative.
- 93% of completed tasks use under 15 active minutes, so the median task is
  3.2 minutes and small absolute errors still look large in ratio terms. Idle
  time and human review are excluded from the active clock.

## Reproduce

```bash
python3 scripts/evaluate_task_estimation.py \
  --state-dir ~/.local/state/codex-agent-tracker
python3 scripts/evaluate_task_estimation.py --json \
  --state-dir ~/.local/state/codex-agent-tracker
```
