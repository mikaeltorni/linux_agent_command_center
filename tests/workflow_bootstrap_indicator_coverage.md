# Workflow startup indicator coverage

Run from the ACC task checkout with `PYTHONPATH=scripts /home/mk/projects/agent_command_center/.venv/bin/python -m pytest tests/test_workflow_bootstrap_indicator.py tests/test_acc_model_status_bar.py tests/test_workflow_progress.py tests/test_task_time_estimation.py`.

| Public interface | Input / observation | Saved assertion |
| --- | --- | --- |
| build_model_status_payload | No private plan, empty plan, malformed text, invalid phase status; with and without a discovered worktree | test_missing_plan_retains_indicator_without_invented_counts: awaiting track, zero unknown counts, no fabricated file or advancement |
| agent_workflow_payload | Plan appears before checkout exists, with worktree-first phase order | test_plan_replaces_awaiting_indicator_before_worktree_creation: actual phase and 0/4 count replace placeholder |
| agent_workflow_payload | Older registry lacks an absolute project | test_unknown_project_retains_awaiting_indicator: stable unknown track |
| agent_workflow_payload and read_workflow_progress | Compact Antigravity tables from startup through planning, execution and completion, plus an unrelated header | test_antigravity_compact_progress checks labels, ownership and read-only recovery |
| Existing model-status suite | Real microsteps, private plan boundaries, legacy plans and confirmed completion glow | tests/test_acc_model_status_bar.py: retain measured fractions and completion behavior |

No new commands or numeric operand parsers. Read-only file lookup belongs to the shared workflow_source resolver. Fixtures are isolated temporary projects; model status publishing launches no GUI and does not write plans. Unknown counters deliberately have total 0 so the consumer omits fabricated [0/N] counts while its pending background remains visible.
