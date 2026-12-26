# Startup INIT coverage

Run from the project root with the existing environment:
`env -u ACC_CODEX_INSTANCE /home/mk/projects/agent_command_center/.venv/bin/python -m pytest -q tests/test_startup_init.py tests/test_agent_status_publisher.py tests/test_kitty_outline_commands.py tests/test_kitty_outline_draft_indicator.py tests/test_kitty_outline_workflow.py tests/test_acc_model_status_bar.py`

| Behavior / input | Public check and independent expected result |
| --- | --- |
| Fresh Codex blank pane, transcript repaint, empty prompt, or unconfirmed spinner | test_startup_waits_for_native_start: INIT, no active timer or completion marker; outline receives INIT; model label is INIT, running count zero. |
| Repeated pre-hook samples beyond idle grace | Same case: remain INIT until native task-start. |
| Native start with timestamp | Same case: RUNNING with native start, running count one. |
| Native completion | Same case: DONE with completion identity, no active timer. |
| Later pane redraw after completion | Same case: DONE, preserves completion and no active timer. |
| Startup palette and precedence | test_init_color: muted blue-gray #7f8ea3; focus remains teal, blocked remains pink. |
| Restored historical transcript/spinner | Existing test_a_restored_transcript_repaint_is_not_recorded_as_work and test_a_codex_restore_stays_idle_until_task_start: INIT without recording new work. |
| Confirmed restored footer, RATE, draft, attention, stopped, interrupted | Existing publisher suite retains these states and completion contracts. |

The startup DONE expectations from c9b67be are replaced by INIT in the saved
startup and restored-pane cases. Finished-instance fixtures now include a native
completion event; they continue to check DONE persistence.

This change introduces no commands, operand parsers or numeric validation.
The public interface accepts tracker/registry documents; existing saved suites
cover their validation and no-live-session paths. External processes and outline
application are injected/mocked; every independent case has a fresh tmp_path.
