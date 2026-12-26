# Workflow progress checks

Runner: `uv run --extra test pytest tests/test_kitty_outline_commands.py tests/test_kitty_outline_draft_indicator.py tests/test_kitty_outline_workflow.py tests/test_workflow_progress.py tests/test_standalone_install.py`.

| Contract | Executable case and independently expected result |
| --- | --- |
| Absolute project and per-session plan sources | Existing workflow parser/protocol tests; correct source, no missing-plan stage. |
| Colored phase bar replaces checkboxes | test_workflow_progress_colors_completed_active_and_pending_phases: four rectangles; every state keeps its phase hue (teal active, dimmed amber pending). |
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

Feature-cycle display revision (seven-column agent plans): run
`env -u ACC_CODEX_INSTANCE ISC_COMPONENT_LIB_DIR=/home/mk/projects/linux_installation_scripts_functions /home/mk/projects/agent_command_center/.venv/bin/python -m pytest tests/test_workflow_feature_cycle.py tests/test_workflow_progress.py tests/test_acc_model_status_bar.py tests/test_kitty_outline_commands.py tests/test_kitty_outline_draft_indicator.py tests/test_kitty_outline_workflow.py tests/test_workflow_bootstrap_indicator.py tests/test_workflow_launch_indicator.py tests/test_standalone_install.py`.

| Public contract | Saved case and independently expected observation |
| --- | --- |
| 3.1 tests, 3.2 code, 3.3 commit for the current feature | `test_numbered_caption_and_feature_fields`: parser caption with 0/6, 1/6, 2/6 completed code actions; overall 2/9, 3/9, 4/9. |
| Repeat the cycle for the next feature; live session isolation | `test_next_feature_and_live_session_isolation`: integration 4.1 at 3/6 then 4.2 at 4/6; other session unchanged. |
| Pending fallback, documentation after code and complete handoff | `test_pending_substep_then_documentation_and_complete`: next 3.2, then 5 documentation at 0/1, then Complete. |
| Invalid new shape, stage, feature, action, phase, status, non-code fields, duplicate/zero step | `test_invalid_cycle_rows_preserve_valid_progress`: each added malformed row leaves seven valid rows, the 3.2 caption and the file unchanged. Numeric step conversion and unreadable inputs retain earlier public checks. |
| Teal code cells in every state, separated feature groups | `test_feature_groups_and_teal_code_blocks`: nine cells, gaps 7/7/2/2/5/2/2/7, active cell keeps teal; `test_cycle_blocks_stay_inside_available_pixels`: bounded disjoint cells at 1/20/120/280 pixels. |
| Same measured identity in task menu and below the bar | `test_menu_payload_retains_substep_identity`: active parser 3.2 segment; `test_numbered_caption_is_painted_below_bar`: exact UTF-8 caption and existing below-bar text baseline through mock X11. |

Each pytest case receives an isolated temporary project. These read-only public
interfaces never mutate the plan. Existing five-column captions, startup states,
installed copy lists and live refresh checks remain in the cumulative runner.
No public command operands or application domain restrictions are introduced.

The existing standalone installer fixture requires `ISC_COMPONENT_LIB_DIR` to locate its shared `tmux_background_output.py`; its bare baseline fails on that missing environment variable and passes with the real dependency directory supplied.


Sequential numbering repair: authoritative capability ledger and checkpoints are
in `/home/mk/projects/agent_command_center/tmp/workflow/f59457793cb041dab3e3f462bb589255.md`.
Original screenshot is a 43/45 code-action caption for `concise-testing-gates`.
Saved pre-repair public checks:

| Operation | Rejection class | Rejected public input | Validation owner | Expected rejection | Test and immediate public observations |
| --- | --- | --- | --- | --- | --- |
| Read/render feature captions | Success and ordinal boundaries | N/A | Planned caption operation in agent_workflow_status.py | N/A | test_later_feature_numbers_reach_terminal_and_menu: nine active and pending fixtures cover first/second/fifteenth cycles and all three substeps; fifteenth code caption is 17.2 at 43/45, terminal estimate retained, menu caption agrees, plan unchanged. Sparse step IDs and setup rows cannot influence feature ordinals. |
| Read/render next cycle | Session isolation/live edits | N/A | Same caption operation | N/A | test_next_feature_and_live_session_isolation: first parser 3.3, second integration 4.1; first refresh to integration 4.2 leaves second at 4.1. |
| Read/render skipped cycle and docs | Skipped actions | N/A | Same caption operation | N/A | test_skipped_cycle_keeps_later_number_and_documentation_order: skipped earlier cycle keeps later major 4; docs become 5. Existing pending/docs test also expects 5 after two cycles. |
| Parse seven-column rows | Shape/stage/feature/action/phase/status/duplicate/zero | Nine parameterized malformed rows in test_invalid_cycle_rows_preserve_valid_progress | _parse_microstep | Ignore malformed row | Immediately after public read, len(progress.microsteps)==7, then correct caption and unchanged plan content. Existing first-cycle fixture remains populated. |
| Read legacy/unavailable plans | Path/content/encoding/size/step conversion | Existing test_workflow_progress.py parametrized inputs | _plan_path/read_workflow_progress/_parse_microstep | Empty progress or ignore invalid row | Retained tests observe empty progress or valid unaffected rows; no new read interface or mutable operation is added. |

No new command operands, numeric conversion policy, domain validation, or resource
mutations: corresponding rejection classes are inapplicable to this caption-only
repair. Existing malformed-row checks cover actual shared parser owners. No
expected-exception blocks are added or upgraded because this change introduces no
query API. X11 painting tests mock displays and never open windows.
