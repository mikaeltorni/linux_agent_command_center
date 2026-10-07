# Workflow progress checks

Runner: `uv run --extra test pytest tests/test_kitty_outline.py tests/test_workflow_progress.py tests/test_standalone_install.py`.

| Contract | Executable case and independently expected result |
| --- | --- |
| Absolute project and per-session plan sources | Existing workflow parser/protocol tests; correct source, no missing-plan stage. |
| Colored phase bar replaces checkboxes | test_workflow_progress_colors_completed_active_and_pending_phases: four rectangles; bright phase colors, amber active, dark pending. |
| Same top-right position and compact height | test_workflow_stage_panel_is_below_the_titlebar_controls and test_workflow_bar_has_compact_height_instead_of_a_checklist: right edge 896, y 246, 8px bar, label and padding. |
| Actual drawing, no steady-tick remap | test_workflow_progress_paints_real_colored_rectangles: colored rectangle painting, no repaint at unchanged next tick. |
| Live edits | test_workflow_panel_reloads_the_agents_edited_plan: active row becomes complete without a protocol resend. |

Rendering uses existing mock X11 displays; no desktop actions run in tests.
No command operands or numeric-token conversions are added in this revision.

Caption and plan reader revision: include `tests/test_workflow_progress.py` in the runner.

| Plan input / contract | Saved assertion |
| --- | --- |
| Four code actions, two complete, one active, one pending, one skipped | test_current_phase_counts_and_caption: `Write code 2 out of 4`; skipped excluded. |
| Escaped pipes and quoted action names | Same case: `Test quoted \| input` is read as `Test quoted | input`. |
| Legacy phase-only plans | test_legacy_plan_retains_phase_without_invented_counts: phase label, no fabricated count. |
| Missing/empty/relative source; malformed/oversized/non-UTF8 document | Parameterized rejection tests: no displayed progress, no file writes. |
| Invalid step number, phase, status, missing cells, duplicate number | test_invalid_microstep_rows_do_not_corrupt_phase_table: only two valid rows counted. |
| Per-session isolation and live edits | test_session_files_and_live_edits_stay_independent: independent 2/4 and 1/4; edit changes only first to 3/4. |
| Complete and skipped phase fallback | test_all_complete_and_all_skipped_phases: Complete or hidden respectively. |

Caption pixels: test_caption_is_painted_below_the_bar asserts the Xft text baseline lies below the bar. Invalid decimal conversion: test_invalid_step_conversion_is_ignored covers Unicode nondecimal and excessive digits without crashing the reader.

Subdivision revision: `test_code_microsteps_expand_between_phase_boundaries`
checks two completed code actions among four, seven total blocks and wide phase
separators. `test_segments_resize_safely_with_many_actions` checks 1/20/120/280px
widths and 100 code actions for bounded, disjoint rectangles.
`test_microstep_changes_refresh_bar_even_when_caption_is_unchanged` checks a
status-only live edit with the same 2/4 count repaints the active block.

Menu payload revision adds `tests/test_acc_model_status_bar.py` to the runner.
`test_task_progress_uses_each_sessions_launch_plan` verifies independent fractions
4/7 and 3/7 in one project, repeated reads and updates. Confirmed finish removes
workflow in the same payload as `ready_completed_at`; a quiet DONE estimate
retains it and the next running turn reuses live progress. Invalid relative,
outside-project and other-session paths fall back to the launch project's legacy
plan. Missing plans produce null progress, never an estimate.


Task menu segment revision: `test_task_menu_segments_follow_measured_phase_actions`
checks complete, active, pending, skipped phases and actionable microstep subdivision.
Existing payload checks retain per-session isolation, invalid source fallback,
live updates, missing plans and confirmed-finish removal. No CLI operands change.
Runner from task checkout: `env -u ACC_CODEX_INSTANCE /home/mk/projects/agent_command_center/.venv/bin/python -m pytest tests/test_workflow_progress.py tests/test_acc_model_status_bar.py tests/test_standalone_install.py`.


Compact task badge revision: `test_task_menu_count_matches_phase_caption_without_phase_name`
checks active code 2/4, legacy enabled phases 2/4 and active worktree action 0/1.
The desktop consumer validates integers, nonzero totals and completed bounds;
its saved GJS checks cover timer updates, rate-limit clock, missing/invalid counts
and confirmed completion. Public commands and timer calculation are unchanged.
