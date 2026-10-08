# Confirmed completion window-cycle coverage

Run from the project root using the existing environment:

```sh
/home/mk/projects/agent_command_center/.venv/bin/python -m pytest -q tests/test_acc_unviewed_confirmed.py tests/test_acc_unviewed_tasks.py tests/test_acc_window_select.py
```

All checks call `acc_window_select.main`; X11 calls are simulated and each case
uses fresh pytest state. The confirmed completion fixtures reflect the taskbar
`unreadCompletionCount` contract; work history is not a turn identity.

| Rule | Saved case and independently expected observation |
| --- | --- |
| Read confirmed completion with later work history | `test_read_confirmed_turn_ignores_work_history`: status 1, only workspace/focus probes, no viewed ledger. Equal and earlier ready markers use observed live timestamps. |
| Missing acknowledgement with old, invalid, empty or future marker | `test_missing_taskbar_state_does_not_rearm_historical_or_invalid_turns`: status 1, no activation. |
| Recent finish with missing, confirmed or legacy acknowledgement | `test_new_confirmed_completion_is_selected_once`: status 0, activation 101, ledger stores the ready marker; accepted boundaries are 30 seconds old and 1 second future; work-history redraw then status 1 without another activation. |
| New confirmed turn after local acknowledgement | `test_later_confirmed_turn_rearms_cycle_ledger`: status 0 then 1; a later ready marker yields status 0, second activation 101 and ledger RECENT. |
| Saved unread finish remains eligible irrespective of age/prior phase | `test_saved_unread_finish_survives_age_and_phase_redraw`: status 0, activation 101, ledger stores OLD. |
| Legacy timestamp-only payloads, failed activation, corruption, active window, new turn, badge order and workspace wrap | Retained `test_acc_unviewed_tasks.py` public CLI checks. |
| No Notes id; publisher uses tmux name or tracker key | `test_completion_without_notes_id_uses_published_identity`: unread status 0, activation 101, then status 1; read status 1 and no activation on either call. Covers both fallback paths. |
| Assigned Notes id outranks fallback identities | `test_notes_id_remains_primary_over_tmux_fallback`: status 1 and only focus/workspace probes for a mismatched window identity. |
| Shared argument validation and direct number/grid selection | Retained `test_acc_window_select.py` and conflicting-mode checks; no new parser or operands. |

No GUI windows are opened and real taskbar acknowledgement files are never written.
