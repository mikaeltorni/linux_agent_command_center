# RATE verification inventory
Runner: env -u ACC_CODEX_INSTANCE /home/mk/projects/agent_command_center/.venv/bin/python -m pytest -q tests/test_rate_phase.py tests/test_agent_status_publisher.py tests/test_rate_limit_timer.py tests/test_acc_model_status_bar.py

| Public behavior | Executable check | Expected |
| --- | --- | --- |
| Account budget exhausted, including account pin | test_rate_limit_stops_the_timer_before_the_hook_finalizes | RATE, run inactive |
| Actual capacity/status block | test_provider_phase | RATE |
| HTTP/API terminal error | test_provider_phase | RATE |
| Ordinary stop, interrupted, draft, narration | test_provider_phase | STOPPED / INTERRUPTED / DRAFT / DONE respectively |
| Frozen reset deadline, before/equal/after deadline | test_frozen_reset_expires | RATE before, DONE at/after; cleared output deadline |
| Available account after quota reset | test_account_reset_clears_rate | RATE then DONE |
| Queued resume label | test_codex_auto_continue_publishes_reset_countdown_without_note | RATE and existing countdown |

No new commands or operand parsers are introduced. Existing dispatcher validation checks remain unchanged.

RATE palette and account-limit border use f472b6: test_rate_outline_color.

Account reset also releases its stale capacity notice; plain API Error notices
are supported. Saved checks: test_account_reset_clears_rate and test_provider_phase.
