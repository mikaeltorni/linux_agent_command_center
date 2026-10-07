# Raw historical effort calibration

| Public interface | Saved cases | Expected result |
| --- | --- | --- |
| record_completed / estimate | test_model_effort_and_remaining_steps_determine_raw_estimate | High 120s/action vs low 30s/action vs other model 300s/action; 3 remaining => 360/90/900 seconds; 1 remaining =>120 |
| sparse matching | test_sparse_effort_does_not_mix_foreign_or_unknown_effort | Learning with 1 matching sample; foreign/unknown effort and model excluded |
| old database | test_legacy_history_migration_preserves_measured_values | Existing model cohort still returns120s; new effort samples coexist; no notes writes |
| raw launcher metadata | test_launch_selectors_supply_dimensions | Native model/effort flags and config accepted; malformed/missing metadata returns blank; prompt text is not parsed as flags |
| observe / attach_task_estimates | test_effort_metadata_flows_through_live_observation_and_publisher | Recorded high samples match exact effort on public snapshot; changed effort updates cached result immediately |
| backfill | test_backfill_enriches_old_samples_from_exact_turn_context | Existing duration remains intact and sample count stable; raw model/effort updated from exact clipped transcript; later followup ignored |
| dimension changes | test_changed_effort_discards_partial_training | Partial work under different effort cannot train new effort cohort |

No AI calls or new CLI parsing. Native launch metadata is read as structured argv; selectors belong to existing launch validation. All database/transcript tests use temporary state. Runner: `env -u ACC_CODEX_INSTANCE /home/mk/projects/agent_command_center/.venv/bin/python -m pytest tests/test_reasoning_effort_estimation.py tests/test_task_time_estimation.py tests/test_timer_estimates.py tests/test_agent_status_publisher.py tests/test_acc_model_status_bar.py tests/test_agent_activity_age.py tests/test_kitty_outline.py tests/test_standalone_install.py -q`.

Superseded rule: commit 0f47bee still allowed harness/all-task fallback across different known models. This request replaces that with learning for unmatched model/effort; retained median and timing tests now seed explicit same-model metadata rather than relying on unrelated cohorts. Whole-task and per-action cohorts remain separate.

`test_estimator_uses_no_network_or_ai_client` disables socket construction for estimation and backfill; local results remain valid. `test_mixed_transcript_efforts_cannot_train_a_single_effort` rejects mixed turn contexts and immediately observes empty high/low cohorts. `test_effort_switch_cannot_relabel_prior_elapsed_time` covers a switch both before and after microstep completion. Late followup turn contexts fall outside the completed task window.
