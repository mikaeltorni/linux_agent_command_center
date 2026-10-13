# Estimate accuracy audit — 2026-10-13

Read-only source: `~/.local/state/codex-agent-tracker/task_time_history.sqlite3`.
The original database was not reset or rewritten during investigation. Replay
used a SQLite backup under the task checkout's ignored `tmp/audit-state/`.

At inspection: 184 samples, 381 forecast rows, 77 observation rows. Completed
forecast outcomes cover 79 independent tasks. Middle: 295 rows, 79 tasks,
79 raw underestimates, median actual/raw 0.640. Final action: 76 rows,
76 tasks, 14 raw underestimates, median actual/raw 0.411. There were no
completed `early` (zero completed steps) outcomes: normal workflow startup
has already completed worktree/plan rows before the first forecast.

These ratios compare the **uncorrected** forecast with measured remaining
active time. Legacy rows did not save the corrected prediction shown to the
user, so they cannot establish the historical displayed estimate's error or
wall-clock completion accuracy. Interrupted tasks have no outcome. Observed
pauses are excluded. Samples distinguish model, effort, project and harness.

The active high-effort Sol project cohort had 54 microstep samples and 35
independent middle-stage calibration votes; its displayed multiplier was
0.5954. This is evidence that learning is active, including downward correction.
Beginning, middle and ending records shared that broad bucket. For high-effort
Sol records joinable to completed microstep samples, beginning/middle/ending
median actual/raw ratios were 0.665/0.640/0.503 (55/111/79 rows). Applying the
single 0.5954 multiplier to those raw forecasts would underestimate 34/63/33
rows respectively. That is a diagnostic illustration, not a reconstruction
of the historical displayed predictions.

Changes: independent task votes now use their upper quartile; progress groups
separate zero progress, first third, middle, last third and final action.
Existing outcomes are regrouped only when their original plan size is known
from the same completed microstep sample. Unknown legacy middle rows are
retained but do not contaminate new buckets. New forecasts preserve the
original corrected prediction and plan size at each progress transition,
without overwriting them on subsequent timer frames. Existing gap, pause,
selector-isolation and independent-vote protections remain.

Replay of the saved cohort (high-effort Sol, ACC project, ten-action plan,
no live pace supplied): at 2/10 complete the new estimate is 825s vs ~624s
with the old pooled multiplier; at 6/10 it is 424s; at 8/10 it is 171s.
This verifies adjustment and a less optimistic early estimate, not prospective
accuracy. The upper quartile is an empirical planning preference, not a
75% confidence guarantee. Future displayed-forecast outcomes are needed to
measure that accuracy.

Saved regression baseline: three failures, including median 480s vs required
conservative 600s and late-work correction contaminating an early forecast.
The updated cumulative estimator/publisher/timer/workflow/installer/history
suite passes 539 checks. `tests/test_estimate_accuracy.py` covers independent
variable outcomes, early/late isolation, immutable displayed-forecast records
and additive legacy-schema migration. Installation checks use temporary homes;
no agent launch, user history edits, network estimation or GUI reset is needed.
