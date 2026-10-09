# `acc silent` coverage inventory

## Capability ledger

| Feature | Verbatim capability sentence | Allowed command and behavior | Checkpoint |
| --- | --- | --- | --- |
| 1 | `make sure the acc silent command works for all of the harnesses, including the cx1 to cx3 nowadays.` | Public `agent-command-center silent` / `acc silent`; ensure the engine uses ACC's shared state directory for every supported harness and Codex account shortcut, including `cx1`–`cx3`. | Baseline was 15 expected state-path failures and 2 passed rejection checks; saved suite now passes 17/17. |

## Runnable public checks

| Rule | Case | Expected public result | Assertion location |
| --- | --- | --- | --- |
| Harness-wide mute | `test_silent_on_uses_shared_tracker_state_for_each_harness` for `ca`, `cx1`, `cx2`, `cx3`, `cca`, `cla`, `qa`, `oa`, `na`, `ga`, `oca`, and `api` | Exit code is zero; the delegated action is `silent on`; each runtime's `CODEX_HOME` is preserved; `CODEX_AGENT_TRACKER_STATE_DIR` points to ACC's shared tracker state path. | Assertions in the parameterized test body. |
| Default and accepted actions | `test_silent_default_and_other_actions_remain_available` for no action, `off`, and `status` | Exit code is zero; no action maps to `toggle`; explicit actions reach the engine unchanged; the shared state path is passed. | Assertions in the parameterized test body. |
| Invalid action and extra operand | `test_silent_rejects_unknown_and_extra_actions_without_delegating` for `quiet` and `on extra` | Exit code is 2; `quiet` reports an invalid choice; `on extra` reports unrecognized arguments; the fake engine is not invoked. | Assertions in the parameterized test body. |

The fake engine records the real subprocess arguments and environment without
playing audio or touching the user's TTS state. The mismatch was in direct
`agent-command-center silent` calls: harness wrappers pass
`CODEX_AGENT_TRACKER_STATE_DIR`, while the dispatcher did not propagate it.
The generated `acc` shell front end already sets this variable; the dispatcher
now also supplies its own shared state path when invoked directly.

After the fix, the saved public suite passed with 17 checks. A separate isolated
query with the real `agent-tts` engine read the same preseeded mute flag through
both the ACC command and a harness environment.
