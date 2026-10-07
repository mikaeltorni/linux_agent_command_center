# Responsive model publication coverage

Run from the ACC project root:

```sh
PYTHONPATH=scripts .venv/bin/python -m pytest -q tests/test_responsive_model_publication.py tests/test_agent_status_publisher.py tests/test_acc_model_status_bar.py tests/test_acc_token_usage.py tests/test_active_task_clock.py tests/test_task_time_estimation.py tests/test_workflow_progress.py
```

| Public observation | Executable case and independent expectation |
| --- | --- |
| Native task starts while history collector is blocked | `test_native_start_updates_menu_while_usage_scan_is_blocked`: seeded menu DONE must change to RUNNING, clear completion, and retain native start clock within one second, before collector release; subsequent native end must publish DONE. |
| Optional history collection fails | Same case with `collector_fails=True`: lifecycle/menu publication completes while scan is held; after collector release, a native completion updates the same menu to DONE even when collection raises. |
| Cached rates bypass synchronous scans | `test_supplied_rate_cache_bypasses_history_collection`: scanner raises if invoked; exact supplied rows reach saved public model JSON. |
| Standalone synchronous token publication retained | `test_acc_token_usage.py::test_publish_payload_includes_independent_tokens_per_second` retains reported 100-token fixture expectations and daily aggregation checks. |
| Restored idle session cannot activate without native start | Cumulative `test_active_task_clock.py` and status publisher tests retain hookless startup, restored history, completed turns, blocked states and stable timer cases. |

Every case has fresh temporary state. Public commands have no new parser or operand rules. Existing lifecycle gating remains unchanged.
