# Prompt history popup size coverage

## Capability and implementation owner

| Behavior | Public path | Saved case | Independently expected result |
| --- | --- | --- | --- |
| ACC dialog uses at most three quarters of the focused window | `show_prompt_history_popup(title, prompts)` → `_run_history_popup` → `_popup_geometry` | `tests/test_session_prompt_history.py::test_popup_size_tracks_focused_window_geometry` | Focused frame 1000×600 at (200,100) on a 2400×1600 monitor yields 750×450 at (325,175): 75% of the frame, centered with a 12.5% inset on every edge. |
| Popup never exceeds 3/4 of the screen and centers within the reference rect | Same public popup path | `tests/test_session_prompt_history.py::test_popup_geometry_never_exceeds_three_quarters_of_the_screen` | Full-screen 2400×1600 rect yields 1800×1200 at (300,200); tiled 1000×600 rect at (200,100) on the 2400×1600 work area yields 750×450 at (325,175); `POPUP_SCREEN_SHARE` is 0.75. |
| Popup is hard-capped at 75% of the monitor work area even when the window frame is larger than the screen | Same public popup path | `tests/test_session_prompt_history.py::test_popup_geometry_caps_at_three_quarters_of_the_screen_workarea` | Frame 2432×1648 at (-16,-8) on a 2400×1600 work area yields 1800×1200 at (300,216) — height never above 1200 (75% of the screen), not 1236 (75% of the frame); `_screen_cap` returns (1800,1200). |
| Window geometry hints enforce the 3/4-of-screen maximum | Same public popup path | `tests/test_session_prompt_history.py::test_popup_size_tracks_focused_window_geometry` | `set_geometry_hints` receives max 1800×1200 on the 2400×1600 monitor and 900×600 on the 1200×800 primary fallback, so the WM/content can never enlarge the popup past the cap. |
| Popup falls back to the primary monitor when there is no active GDK window | Same public popup path | `tests/test_session_prompt_history.py::test_popup_size_tracks_focused_window_geometry` | Primary work area 1200×800 yields 900×600 at (150,100). |
| Vertical scrollbar is always visible on the right edge like a web page | Same public popup path | `tests/test_session_prompt_history.py::test_popup_size_tracks_focused_window_geometry` | The scrolled window policy is set to (ALWAYS, AUTOMATIC): a right-side vertical scrollbar, horizontal automatic. |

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

The previous 80% monitor sizing expectation last applied at c5f1c4c and was superseded by focused-window dimensions. The previous 90% share (5% inset) is now superseded by the `POPUP_SCREEN_SHARE = 0.75` cap: the popup never takes more than 3/4 of the screen and taller content scrolls behind the always-visible right-edge scrollbar. The cap is measured against the monitor work area (`_screen_cap`) and enforced with window geometry hints, so a focused window whose frame extents exceed the screen still yields at most 75% of the screen. The focused-frame regression uses a much larger 2400×1600 monitor to prove the window controls the result.
