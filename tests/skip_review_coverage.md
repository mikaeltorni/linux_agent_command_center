# Skip-review shortcut coverage

Runner: `python3 -m pytest -q tests/test_acc_skip_review.py tests/test_acc_unviewed_tasks.py tests/test_acc_hotkeys.py` from the project root.

| Operation | Scenario | Saved assertion |
| --- | --- | --- |
| Skip review | Queue has an unread completed task | `test_next_unviewed_task_is_acknowledged_without_focus` marks the next queued completion viewed without running focus or pointer commands. |
| Skip review | Queue has no completed unread task | `test_empty_queue_preserves_ack_state` returns failure and leaves the viewed-task state unchanged. |
| Skip review | Current workspace lookup is unavailable | `test_unknown_workspace_preserves_unread_completion` returns failure and preserves the taskbar acknowledgement. |
| Skip review | Completion has no timestamp | `test_legacy_completion_can_be_skipped_and_new_timestamp_rearms` saves the empty timestamp marker, suppresses that completion, and admits a later timestamp. |
| Public CLI | No-operand invocation | `test_next_unviewed_task_is_acknowledged_without_focus` invokes `main([])` and checks its result. |
| Public CLI | Extra operand / unknown option | `test_extra_arguments_are_rejected_without_state_change` expects argparse status 2 and checks that viewed-task state is unchanged. |
| Hotkey | Install and uninstall | `test_skip_review_binding_install_and_uninstall` expects `<Control>Return`, the installed command, and slot removal. |
| Installer | Clean-home module copy and launch | `test_installed_skip_review_module_is_copied` confirms the tracker installer copies the module, the standalone installer reaches that shared configuration path, and the installed no-argument CLI acknowledges a queued completion with stubbed X11. |

Shared validation: the command accepts no operands; argparse owns unexpected positional arguments and options. It has no operation selector or command variants. The existing unread-task picker keeps its current success, empty-queue, corrupt-state, and taskbar-acknowledgement checks in `tests/test_acc_unviewed_tasks.py`.
