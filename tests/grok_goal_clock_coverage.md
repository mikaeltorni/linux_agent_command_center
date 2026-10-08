# Grok goal elapsed-clock regression

Runner from the task or live repository root:
`/home/mk/projects/agent_command_center/.venv/bin/python -m pytest -q tests/test_grok_goal_clock.py tests/test_active_task_clock.py tests/test_agent_status_publisher.py tests/test_padded_pane_status.py tests/test_agent_run_start.py tests/test_acc_model_status_bar.py`

| Behavior / validation path | Saved case and independent expected observation |
| --- | --- |
| Exact reported mismatch | `test_grok_native_goal_clock_repairs_late_observation`: late six-minute display start with native goal created 28 minutes ago; snapshot and phase label must use 28:00. |
| Homes and exact session isolation | Same case, three home-selection fixtures; GROK_HOME before CODEX_HOME, native default, foreign account/session cannot supply goal clock. |
| Restart and subagent spinner | Same case republishes with fresh activity dictionary at +10s; goal stays 28:10, task clock remains first observed NOW. |
| Goal replacement | Same case writes new goal start at NOW; label at +20s is 0:20. |
| Idle boundary | Same case leaves active native goal but idle pane at +60s; DONE with no active run timestamp. |
| Missing file / malformed JSON / wrong shape | `test_grok_unavailable_goal_keeps_task_fallback`: None, broken and list fixtures; RUNNING task retains NOW start and no exception. |
| Inactive / invalid creation time | Same fallback case: paused, complete and active with malformed timestamp retain task clock. |
| Existing Codex and pane validation | Retained active-task, publisher, padded-pane, run-start and status-bar suites; no new command operands or command parsing path. |

Native evidence is saved unmodified in task scratch `tmp/grok-elapsed/evidence.json` (not committed). The live Grok goal starts 2026-10-08T08:28:40.646801483+00:00; ACC instead published 08:50:34.767500+00:00. No hook supplied an active start; durable work history captured a later observation. Grok goal JSON is a distinct native owner from Codex's SQLite store.
