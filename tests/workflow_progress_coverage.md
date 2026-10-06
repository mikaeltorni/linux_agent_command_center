# Workflow progress checks

Runner: `uv run --extra test pytest tests/test_kitty_outline.py`.

| Contract | Executable case and independently expected result |
| --- | --- |
| Absolute project and per-session plan sources | Existing workflow parser/protocol tests; correct source, no missing-plan stage. |
| Colored phase bar replaces checkboxes | test_workflow_progress_colors_completed_active_and_pending_phases: four rectangles; bright phase colors, amber active, dark pending. |
| Same top-right position and compact height | test_workflow_stage_panel_is_below_the_titlebar_controls and test_workflow_bar_has_compact_height_instead_of_a_checklist: right edge 896, y 246, 8px bar plus padding. |
| Actual drawing, no steady-tick remap | test_workflow_progress_paints_real_colored_rectangles: colored rectangle painting, no repaint at unchanged next tick. |
| Live edits | test_workflow_panel_reloads_the_agents_edited_plan: active row becomes complete without a protocol resend. |

Rendering uses existing mock X11 displays; no desktop actions run in tests.
No command operands or numeric-token conversions are added in this revision.
