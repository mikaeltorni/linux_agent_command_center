# Adaptive task timing coverage

Run from the ACC project root with:

```
env -u ACC_CODEX_INSTANCE ISC_COMPONENT_LIB_DIR="$HOME/projects/linux_installation_scripts_functions" PROGRAMMING_PROMPTS_DIR="$PWD/tmp/pytest-uninstalled-prompts" /home/mk/projects/agent_command_center/.venv/bin/python -m pytest tests/test_adaptive_task_estimation.py tests/test_task_time_estimation.py tests/test_reasoning_effort_estimation.py tests/test_timer_estimates.py tests/test_workflow_progress.py tests/test_agent_status_publisher.py tests/test_acc_model_status_bar.py tests/test_kitty_outline.py tests/test_standalone_install.py tests/test_session_prompt_history.py tests/test_agent_work_history.py -q
```

Every case has fresh `tmp_path` state and deterministic clocks. No network, AI,
notes data, GUI launch or real session manipulation is required.

| Public operation / rule | Inputs and independently expected observation | Saved case |
| --- | --- | --- |
| observe, measured slow progress | 60s/action seed; two actions take 360s; two-action prior gives 120s/action and 240s left | test_slow_completed_steps_raise_remaining_time |
| estimate, history exhausted | Last action elapsed 600s against 60s history; censored 600s action yields 240s renewed residual; 1200s yields 440s, low confidence, wider upper bound | test_long_current_action_revises_instead_of_expiring |
| estimate, empirical surviving durations | Durations 30/40/50/60/120/180/240; elapsed 100; median residual 80 | test_empirical_survivors_supply_long_action_residual |
| observe, completed residual calibration | Three 480s tasks after three 240s seeds: raw median 360s, corrected 480s, three task votes after restart and repeated polling | test_completed_forecast_errors_calibrate_future_tasks_without_double_counting |
| observe, missed intervals rejection | Three 480s unobserved gaps leave three original samples and zero outcome votes; estimate 240s immediately afterward | test_forecasts_from_missed_intervals_do_not_calibrate |
| estimate, selector isolation | slow high/model calibration cannot affect low/model or high/other; 240s and zero outcome votes | test_forecast_calibration_is_model_effort_specific |
| estimate, independent outcome threshold | Two tasks each emit four middle-stage forecasts: two votes, multiplier 1, 240s estimate | test_many_progress_updates_still_give_one_calibration_vote_per_task |
| estimate, legacy timing-unit transition | Three live completions replace whole-task fallback with microsteps; 480s and zero microstep bias votes | test_whole_task_forecast_bias_does_not_mix_with_microstep_calibration |
| estimate, progress-stage isolation | Three early-stage corrections cannot calibrate an unobserved final action: zero votes, 90s | test_early_calibration_does_not_supply_unmeasured_final_action_bias |
| observe, partial monitor coverage | One newly observed action takes 120s after two unknown actions; 80s residual from two-action prior, no completed training | test_late_monitor_uses_newly_observed_steps_without_training_incomplete_history |
| observe, prefix/remaining distinction | Unknown prefix leaves three full-task samples; observed suffix after scope change (60s) or late join (80s) earns three outcome votes; changed effort never trains high | test_only_known_remaining_intervals_train_forecast_bias |
| observe, active-gap suffix | Discard initial 240s forecast before 600s gap; three newly observed 60s suffixes yield three votes and 60s remaining, rather than learning missed time | test_remaining_time_after_an_active_gap_can_learn_only_the_new_suffix |
| observe, idle boundary | 20s active then 3580s known idle, restart: active remains 20 and remaining 220 | test_pauses_freeze_pace_and_remaining_prediction |
| attach_task_estimates, public consumers | revised 240s shared by entry and exact plan path after two 180s steps | test_publisher_updates_all_consumers_after_progress_changes |

Existing shared validation stays in `test_task_time_estimation.py`: invalid id,
nonfinite/nonpositive seconds and nonpositive action count reject without changing
public sample count or estimate; duplicate task ids count once. No new command
or operand parser is introduced. Selector parsing remains covered by
`test_reasoning_effort_estimation.py`, including absent selectors and missing flag
values. Sparse or absent plan history remains unavailable/learning; completion
still returns zero. The old `past estimate` expectation is replaced intentionally
by a qualified, positive adaptive forecast (last valid source b671ce9).

Execution: cumulative runner passes 534 checks. All 60 mutable estimation cases
pass twice in one Python process using fresh per-case fixtures. The controlled
slow-task replay reduces the next task's absolute initial error from 120 seconds
(360-second baseline versus measured 480 seconds) to zero (480-second adaptive
forecast). This validates the learning mechanism, not future real-world accuracy.
New live forecast outcomes must accumulate before their correction is available.
Remaining-interval repair: known late-join or post-gap suffixes train their own
remaining time, while unknown earlier intervals never train whole-task totals.
