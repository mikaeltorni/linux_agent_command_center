# Automatic goal continuation regression

The November 7 Phrase Automation rollout asked for reload approval because its
notes-protection guidance did not distinguish ordinary startup sync from an
agent-authored notes edit. The corresponding Phrase Automation guidance repair
keeps notes-edit protection and explicitly authorizes normal runtime delivery.

Its progress display independently reset at each `task_started` whose native
`turn_attribution.turn_trigger` was `goal`. The existing plan predated that
internal continuation, so the reader hid measured progress as `Awaiting plan`.

`tests/test_workflow_goal_continuation.py` exercises the public scanner,
independent native observer, observer restart with the start outside its tail,
and scanner recovery. Each path retains the same measured plan across repeated
goal turns, shows it in the terminal and complete taskbar payload, rejects a
stale completion, finishes normally, and resets for the next real user request.
The other session and plan bytes remain unchanged.

The request checkpoint now stores current-turn `requested_at_ns` and the user
request's `plan_requested_at_ns`. Automatic goal continuations advance only the
former. Legacy checkpoint files remain readable. Missing/malformed attribution
continues to require a fresh plan. Tests also cover malformed checkpoint fields
and ensure continuation cannot bypass an outstanding user-plan update.

Run:

```sh
python3 -m pytest -q tests/test_workflow_goal_continuation.py \
  tests/test_workflow_followup_reset.py tests/test_native_workflow_start.py \
  tests/test_workflow_skipped_stages.py
```

A broader retained run found two existing reasoning-default assertions in
`tests/test_agent_tracker_runtime.py` expecting `xhigh` while the default is
`high`. Both fail unchanged on live master as well. They are excluded from the
cumulative verification for this unrelated lifecycle repair:
`test_tracker_parser_accepts_goal_and_supergoal_shortcuts` and
`test_ca_supergoal_also_uses_goal_prefix`.
