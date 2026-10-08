# Prompt history popup size coverage

## Capability and implementation owner

| Behavior | Public path | Saved case | Independently expected result |
| --- | --- | --- | --- |
| ACC dialog uses the focused window dimensions | `show_prompt_history_popup(title, prompts)` → `_run_history_popup` | `tests/test_session_prompt_history.py::test_popup_size_tracks_focused_window_geometry` | Focused frame 1000×600 at (200,100) on a 2400×1600 monitor yields 900×540 at (250,130): a 5% inset on every edge. |
| Popup falls back when there is no active GDK window | Same public popup path | `tests/test_session_prompt_history.py::test_popup_size_tracks_focused_window_geometry` | Primary work area 1200×800 yields 1080×720 at (60,40). |

## Retained behavior

| Behavior | Saved case | Expected result |
| --- | --- | --- |
| The popup receives formatted prompt text and message offsets | `test_popup_passes_formatted_history_and_message_offsets_to_dialog` | Exact title, body, and offsets reach the dialog runner. |
| User and agent turns remain ordered and formatted | `test_popup_displays_agent_and_user_turns_in_order` | Expected body and message offsets remain unchanged. |
| Message navigation preserves message boundaries and stops at the edges | `test_popup_message_layout_keeps_multiline_turns_as_one_navigation_unit`, `test_ctrl_arrows_jump_to_adjacent_messages_and_stop_at_boundaries` | Multiline messages remain one navigation item; Ctrl+Up/Down move only to adjacent turns. |
| Close and Escape dismissals remain successful | `test_escape_and_close_responses_dismiss_the_history_popup_successfully` | GTK close responses map to exit status 0. |
| Scroll indicators still reflect visible lines | `test_prompt_history_scroll_indicators_count_lines_outside_visible_region`, `test_prompt_history_scroll_indicators_report_zero_at_both_edges`, `test_prompt_history_scroll_indicators_pluralize_single_remaining_line`, `test_prompt_history_popup_refreshes_indicators_from_scroll_position` | Counts and singular/plural labels remain unchanged. |
| The desktop title hotkey path still selects only the matching session | `tests/test_agent_sessions.py::test_prompt_history_title_selects_only_matching_registered_session` | Matching title opens that session's history; a different title is refused. |

## Shared validation and state observations

| Validation class | Applicability | Coverage |
| --- | --- | --- |
| Empty command, unknown command, missing/extra arguments, or token conversion | Not applicable: this change does not add or alter command parsing. | Existing CLI dispatch tests remain covered by `tests/test_agent_sessions.py`. |
| Rejection without mutation and public state observation | Not applicable: popup sizing reads focused window geometry and does not mutate session state. | Existing mismatched-title refusal remains covered by `test_prompt_history_title_selects_only_matching_registered_session`. |

## Runner

From the task worktree, run with fresh pytest state and the instance selector unset:

```sh
env -u ACC_CODEX_INSTANCE python3 -m pytest -q tests/test_session_prompt_history.py tests/test_agent_sessions.py
```

Pytest 9.0.3 is available as `python3 -m pytest`; this task worktree has no `.venv` interpreter.

The previous 80% monitor sizing expectation last applied at c5f1c4c and is superseded by focused-window dimensions. The focused-frame regression uses a much larger 2400×1600 monitor to prove the window controls the result.
