# Active task clock coverage

Run from the ACC task checkout with `PYTHONPATH=scripts /home/mk/projects/agent_command_center/.venv/bin/python -m pytest tests/test_active_task_clock.py tests/test_agent_status_publisher.py tests/test_agent_activity_age.py tests/test_acc_model_status_bar.py tests/test_agent_run_start.py`.

| Public interface | Input / rule | Saved assertion |
| --- | --- | --- |
| build_agent_status_entries | Confirmed Codex task start without a timestamp | test_missing_timestamp_starts_a_stable_task_clock: start equals first observation; subsequent poll retains start |
| build_status_snapshot / activity_ages_for_entries | Goal and ordinary active rows | Same case: active clock ticks from 0:00 to 0:07; purple goal/yellow ordinary; RUNNING border remains yellow |
| build_agent_status_entries | Idle prompt after active run, then new run | Same case: idle has no timer; next run starts a fresh clock |
| format_agent_phase_label | Older payload with false run_active but valid start | test_active_label_never_falls_back_to_running: known clock advances |
| format_agent_phase_label | Missing / malformed start and false run_active | Same case: --:-- clock placeholder, never RUNNING; idle DONE/ATTN unchanged |

No new commands or operand validation paths. Existing resolver tests retain the rule that process/checkout/session creation must not establish a task clock. Provisional starts are presentation metadata, not evidence of work history. Each independent case uses fresh dictionaries and injected tmux/pane probes; no GUI launches or live writes.

Publisher restart: `test_task_clock_survives_publisher_restart` restores the first observation start from the saved snapshot with fresh activity state, while last-worked and readiness remain empty. `test_a_restored_transcript_repaint_is_not_recorded_as_work` retains its durable-history assertion and now checks idle status without a clock. Frozen footer display retains its clock while lifecycle remains active; completed stale footers resolve DONE. These missing-start display expectations supersede the pre-fix behavior at be1b8cc.

## Task-start activation gate

`test_codex_project_stays_idle_without_task_start` covers restored output and a spinner whose counter advances, with an inactive hook record: every published row remains DONE, without a task clock, work history or completion evidence. This supersedes row-1 speculative active clocks for Codex; a missing timestamp is still supported after an actual start flag.

## Goal-owned clock

`test_goal_clock_survives_working_turn_resets` uses isolated native SQLite state with an independently earlier goal and a foreign thread. Active goals retain their own creation timestamp across two confirmed Working turns; paused/completed goals use each task start. A dormant project with an active goal stays idle without a start event, and a replaced goal gets its new start. `task_started_at` remains the real turn timestamp for workflow estimates. Run the cumulative command above.
