# Padded pane status coverage

Run from the project root with the existing ACC test environment:

```sh
env -u ACC_CODEX_INSTANCE /home/mk/projects/agent_command_center/.venv/bin/python -m pytest -q tests/test_padded_pane_status.py
```

All cases use independent inputs and temporary publisher history. Pane capture,
tmux liveness, and session start probes are injected; no GUI, agent, network,
or audio is launched.

| Public observation | Input and boundary | Independently expected result | Executable case |
| --- | --- | --- | --- |
| Spinner and lifecycle | Screenshot's `Waiting for subagent… 1m31s` with 0, 15, or 80 whitespace-only trailing rows | RUNNING / in-flight-footer despite five minutes of quiet | test_padded_live_footer_stays_running |
| Retained providers | Grok thinking/responding/tool/child, Claude and Codex live footers with identical padding | RUNNING | test_padded_live_footer_stays_running |
| Publisher, Notes snapshot, dock and clock | Quiet unhooked Grok waiting pane, repeated after 3 minutes, then idle | Running count 1, run_active true, stable ticking clock; idle count 0 and clock stopped | test_waiting_grok_publishes_running_count_and_clock |
| Finished/old output | Idle Grok, transcript-only thinking, historic spinner above 15 content rows | DONE, no in-flight marker | test_old_or_finished_footer_does_not_fake_a_run |
| Marker precedence | New Codex completion after old spinner, new spinner after old completion, blank padding | Latest marker wins, clock 123s only when working | test_padded_footer_readers_agree_on_latest_marker |
| Retained interruptions/drafts | Padded idle prompt with typed draft or model-capacity failure | DRAFT or STOPPED respectively | test_padded_idle_draft_and_blocked_statuses |

## Shared validation

This repair accepts pane text through existing public functions and adds no CLI
operands or numeric/domain rules. Missing/extra command operands and numeric
conversion are inapplicable. Empty and whitespace-only captures must not
produce running/completed evidence or elapsed clocks; covered by
test_old_or_finished_footer_does_not_fake_a_run. Historical markers beyond the
bounded footer and finished summaries remain excluded. The publisher's public
snapshot, model payload and activity banner immediately observe the active and
idle states in the same multi-call test, without relying on private state.
