# Running instance detection coverage

Run from the repository root using its existing environment:

```sh
mkdir -p tmp/test-tmux
env -u ACC_CODEX_INSTANCE -u CLAUDE_CODE_OAUTH_TOKEN TMUX_TMPDIR="$PWD/tmp/test-tmux" \
  /home/mk/projects/agent_command_center/.venv/bin/python -m pytest -q \
  tests/test_running_instance_detection.py tests/test_agent_tracker_runtime.py \
  tests/test_agent_status_publisher.py
```

The fixture creates a fresh account home, rollout, registry, and tracker state
per case. Pane capture, registry reads, speech, and session discovery are mocked.

| Public path | Input or condition | Independently expected result | Saved case |
| --- | --- | --- | --- |
| watch_session_logs_once → status snapshot | Terminal-closures native turn cleared by quota polling; version-2 binding | RUNNING, original start preserved, exact conversation recovered | test_recovers_quota_cleared_native_turn |
| same recovery path | Matching native task_complete or turn_aborted | DONE, no active run; sibling conversation unchanged | test_recovers_quota_cleared_native_turn |
| stop_rate_limited_turns → status snapshot | Bound native turn with an exhausted account, live working footer | RUNNING; native turn identity and original start preserved | test_native_turn_survives_account_quota |
| same path | Visible auto-continue countdown | RATE with no running timer; native turn identity preserved | test_native_turn_survives_account_quota |
| same path after countdown | Working footer resumes without another task_started, poller still exhausted | RUNNING, original native turn retained | test_native_turn_survives_account_quota |
| legacy quota stop | Unbound hook-only exhausted account | Existing quota stop and deduplication retained | test_rate_limit_stops_only_the_blocked_codex_account |
| historical restore | Open task began before new wrapper registration | No inferred new run | test_reopened_historical_unfinished_turn_does_not_restart_timer |

Shared validation: these are existing lifecycle interfaces, not new command
parsers. Missing/extra operands and token conversion are inapplicable to this
repair. Existing CLI parsing checks remain in test_agent_tracker_runtime.py.
Native end events, historical restore rejection, same-project conversation
ownership, stale end rejection, draft, blocked and provider reset behavior stay
covered in the cumulative runtime and publisher suites.

Baseline comparison: the cumulative suites retain two pre-existing failures
(test_launch_agent_appends_selected_skills_after_user_prompt and
test_qr_direct_launch_appends_selected_skills_in_prompt). Both expect the retired
prompt preamble; the unchanged live checkout produces the same failures.
The lifecycle and new detection checks pass. Isolated TMUX_TMPDIR prevents
unmocked read-only tmux probes from reaching the active desktop server.

The standalone installation checks and lifecycle publisher checks pass (277
checks with the new detection cases). Repository-wide documentation checks
report the same two pre-existing omissions in both trees: the constructor in
agent_task_estimation.py and configure_codex_agent_tracker in the shell library.
All functions edited for this repair have complete inline parameter/return
documentation and entry/exit prints. The detection cases also pass twice in
the same pytest process with fresh fixtures.
