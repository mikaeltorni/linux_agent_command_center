# Task time estimation coverage

Runner (existing ACC environment, no dependency installation):
`env -u ACC_CODEX_INSTANCE ISC_COMPONENT_LIB_DIR="$HOME/projects/linux_installation_scripts_functions" PROGRAMMING_PROMPTS_DIR="$PWD/tmp/pytest-uninstalled-prompts" /home/mk/projects/agent_command_center/.venv/bin/python -m pytest tests/test_adaptive_task_estimation.py tests/test_task_time_estimation.py tests/test_reasoning_effort_estimation.py tests/test_timer_estimates.py tests/test_workflow_progress.py tests/test_agent_status_publisher.py tests/test_acc_model_status_bar.py tests/test_kitty_outline.py tests/test_standalone_install.py tests/test_session_prompt_history.py tests/test_agent_work_history.py -q`

No CLI operand parser is introduced. APIs accept structured plans, registry rows,
status snapshots and numeric measured seconds. Missing/malformed plans use the
existing reader's validation tests. No notes store writer is used.

| Public operation | Success/boundary/rejection | Executable assertion and expected observation |
| --- | --- | --- |
| record_completed / estimate | 3 historical tasks with different counts | test_history_normalizes_complexity_and_persists: 60,120,180 seconds per action yield median 120; 3 remaining actions yield 360 seconds after restart |
| record_completed / estimate | sparse history, duplicate samples | test_sparse_and_duplicate_history: fewer than 3 unique samples stays learning; repeat same key does not increase count |
| record_completed | nonfinite, zero, negative seconds, empty id or count | test_invalid_samples_preserve_calibration: each rejection immediately followed by estimate of independently seeded 3 samples; remaining stays 360 seconds |
| estimate | matched project/kind/model; fallback and outlier | test_matching_and_robust_median: exact matched cohort wins over unrelated projects; median resists long outlier |
| estimate | complete, skipped, legacy, missing plan | test_finished_and_unavailable_plans: complete is 0 seconds; missing/legacy/all skipped offers no invented count-based estimate |
| backfill | completed private plan, confirmed native lifecycle intervals | test_backfill_reads_confirmed_intervals_once: temporary rollout sums two runs excluding idle gaps; duplicate import unchanged |
| backfill | wrong session path, incomplete plan, unknown transcript | test_backfill_rejects_unowned_or_unfinished_plans: no sample, seeded calibration remains unchanged |
| observe | active time, idle/rate-limit wait, restart, session separation | test_live_history_excludes_waits_and_survives_restart: known active intervals add once; pause not charged; unrelated task unchanged |
| observe | polling gap, partial initial progress, revised plan | test_partial_observations_do_not_train: insufficient coverage never becomes a calibration sample |
| publisher | additive snapshot by session and plan, live plan edits | test_publisher_attaches_local_estimates: by_tmux metadata matches plan; by-plan view used by caption |
| panel | history range, cold start, overdue, finished | test_caption_uses_estimate: caption shows approximate remaining time; old default captions preserved. test_overrun_recalibrates_with_visible_uncertainty now expects a numeric positive estimate (840s from censored elapsed time and the two-action prior), with uncertainty retained in metadata and no visible diagnostic phrase |
| installation | two manifests, installed import path | test_install_manifests_ship_estimator and test_isolated_installed_estimator_import: both install paths copy new module; real preinstall into temporary home imports estimator under isolated Python |

All inputs live under pytest temporary directories. Native transcript lookups
and external publisher calls are injected/mocked. Rejection checks use estimate
as the immediate public observation of unchanged historical calibration.

Additional cases: test_backfill_clips_idle_overlap_and_followup_time independently
expects 250 active seconds from clipped/merged intervals, excluding a later turn;
test_backfill_uses_real_temporary_transcript expects 100 seconds from one confirmed
turn and ignores an unclosed second turn; test_scope_edits_reset_observation_without_losing_history
preserves 3 samples after a changed plan; test_slow_backfill_does_not_block_status_publisher
proves the status worker polls while transcript calibration is blocked.

Historical phase-only plans: test_phase_only_history_estimates_whole_task_until_microsteps_are_calibrated
expects 900 seconds remaining (three quarters of a 1200-second task median),
then 360 seconds when independently measured action-level history is sufficient.
Older task totals are stored with their own units and never mixed with per-action rates.

Historical execution evidence before adaptive calibration: 488 passing cases.
The current cumulative runner executes 534 passing cases, including adaptive
calibration and timer consumers. Clear the
inherited ACC_CODEX_INSTANCE only for tests: isolated registry fixtures contain
account 1, while an ACC agent shell may pin account 3. Expanded tracker-runtime
checks have two existing skill-injection expectation failures, reproduced on the
unchanged live master: test_launch_agent_appends_selected_skills_after_user_prompt
and test_qr_direct_launch_appends_selected_skills_in_prompt. They expect retired
prompt injection and are outside the estimator's code paths.

Concurrency regression: test_history_import_can_commit_while_estimate_reader_holds_snapshot
seeds 3 measurements, keeps a database reader transaction open, imports a fourth
through record_completed and immediately expects 4 samples / 360 seconds via
estimate while the original reader still sees 3. It reproduced the live
sqlite3.OperationalError (database is locked) before the repair.

The current numeric-only display is verified by `tests/test_quiet_task_estimates.py`.
Sample rejections share `tests/task_estimation_cases.py`: its public fixture
records three independent timings and its observation factory checks remaining
seconds, sample cardinality and stage counts immediately after each rejection.
The dated accuracy audit is `tests/estimate_accuracy_2026-10-15.md`; it scores
actual stored displayed predictions and retains ordinary completed outliers.
